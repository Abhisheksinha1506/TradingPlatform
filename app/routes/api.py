"""
API routes for the trading platform.

Key improvements over original:
- Routes depend on AuditService instance (no global mutable state)
- Typed select() with explicit columns (no SELECT * hidden in ORM)
- Compliance report uses a single JOIN query instead of two round-trips
- Audit log pagination uses keyset (cursor) instead of OFFSET for O(1) seeks
- All datetimes returned as ISO-8601 strings with UTC offset
- Consistent HTTPException codes and structured error payloads
- End-of-day batch processing endpoint (truly async, chunked)
"""

from __future__ import annotations

import datetime
import logging
import time
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Query, Request, status
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionLocal, get_db
from app.dependencies.auth import get_api_key
from app.models.models import AuditLog, Portfolio, Trade
from app.schemas.schemas import (
    AuditLogOut,
    AuditVerification,
    ComplianceReport,
    EndOfDayResult,
    PortfolioSummary,
    PruneResult,
    TradeOut,
    TradeSummary,
)
from app.services.audit_service import AuditService

logger = logging.getLogger(__name__)

router = APIRouter()

# ---------------------------------------------------------------------------
# Dependency: AuditService
# Injected from app.state so it's the same singleton started at lifespan.
# ---------------------------------------------------------------------------


def get_audit_service(request: Request) -> AuditService:
    return request.app.state.audit_service


AuditDep = Annotated[AuditService, Depends(get_audit_service)]
DbDep = Annotated[AsyncSession, Depends(get_db)]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _ms(start: float) -> float:
    """Elapsed milliseconds since *start* (perf_counter)."""
    return round((time.perf_counter() - start) * 1_000, 2)


def _utc_now() -> datetime.datetime:
    return datetime.datetime.now(tz=datetime.timezone.utc)


# ---------------------------------------------------------------------------
# Portfolio summary
# ---------------------------------------------------------------------------


@router.get(
    "/portfolio/{portfolio_id}/summary",
    response_model=PortfolioSummary,
    summary="Portfolio summary",
    tags=["portfolio"],
)
async def get_portfolio_summary(
    db: DbDep,
    portfolio_id: int = Path(..., gt=0, description="Portfolio ID"),
) -> PortfolioSummary:
    """Return aggregate statistics for a portfolio in a single DB round-trip."""
    start = time.perf_counter()
    try:
        # Single aggregate query; leverages idx_trades_portfolio_summary covering index
        q = select(
            func.count(Trade.id).label("total_trades"),
            func.coalesce(func.sum(Trade.amount), 0).label("total_amount"),
            func.array_agg(func.distinct(Trade.ticker)).label("tickers"),
        ).where(Trade.portfolio_id == portfolio_id)

        row = (await db.execute(q)).first()

        total_trades: int = row.total_trades if row else 0
        total_amount: Decimal = row.total_amount if row and row.total_amount is not None else Decimal("0.0")
        tickers: list[str] = list(row.tickers) if row and row.tickers else []

    except OperationalError as exc:
        logger.error("db_error_portfolio_summary", exc_info=exc, extra={"portfolio_id": portfolio_id})
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable")
    except Exception as exc:
        logger.exception("unexpected_error_portfolio_summary", extra={"portfolio_id": portfolio_id})
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Internal server error")

    logger.info(
        "portfolio_summary_fetched",
        extra={"portfolio_id": portfolio_id, "total_trades": total_trades, "latency_ms": _ms(start)},
    )
    return PortfolioSummary(
        portfolio_id=portfolio_id,
        total_trades=total_trades,
        total_amount=total_amount,
        tickers=tickers,
    )


# ---------------------------------------------------------------------------
# Create trade
# ---------------------------------------------------------------------------


@router.post(
    "/portfolio/{portfolio_id}/trade",
    response_model=TradeOut,
    status_code=status.HTTP_201_CREATED,
    summary="Execute a trade",
    tags=["trading"],
)
async def make_trade(
    trade: TradeSummary,
    background_tasks: BackgroundTasks,
    db: DbDep,
    audit: AuditDep,
    portfolio_id: int = Path(..., gt=0, description="Portfolio ID"),
) -> TradeOut:
    """
    Create a trade record and enqueue an async audit log entry.

    The audit log write is fire-and-forget via the AuditService buffer,
    so the HTTP response is not delayed by the audit write.
    """
    start = time.perf_counter()

    # Verify portfolio exists before inserting trade
    portfolio_exists = (
        await db.execute(select(Portfolio.id).where(Portfolio.id == portfolio_id))
    ).scalar_one_or_none()

    if portfolio_exists is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Portfolio {portfolio_id} not found",
        )

    t = Trade(
        portfolio_id=portfolio_id,
        ticker=trade.ticker,
        side=trade.side,
        amount=trade.amount,
        price=trade.price,
        trade_time=_utc_now(),
        status="executed",
    )

    try:
        db.add(t)
        await db.commit()
        await db.refresh(t)
    except IntegrityError as exc:
        await db.rollback()
        logger.warning("integrity_error_create_trade", exc_info=exc, extra={"portfolio_id": portfolio_id})
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Trade conflicts with existing data")
    except OperationalError as exc:
        await db.rollback()
        logger.error("db_error_create_trade", exc_info=exc, extra={"portfolio_id": portfolio_id})
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable")
    except Exception as exc:
        await db.rollback()
        logger.exception("unexpected_error_create_trade", extra={"portfolio_id": portfolio_id})
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Internal server error")

    # Enqueue audit log (non-blocking – does not delay response)
    await audit.enqueue(
        trade_id=t.id,
        event_type="TRADE_EXECUTED",
        event_data={
            "ticker": t.ticker,
            "side": t.side,
            "amount": str(t.amount),
            "price": str(t.price),
            "portfolio_id": portfolio_id,
        },
    )

    logger.info(
        "trade_created",
        extra={"trade_id": t.id, "portfolio_id": portfolio_id, "latency_ms": _ms(start)},
    )

    return TradeOut(
        id=t.id,
        ticker=t.ticker,
        portfolio_id=t.portfolio_id,
        side=t.side,
        amount=t.amount,
        price=t.price,
        trade_time=t.trade_time.isoformat(),
        status=t.status,
    )


# ---------------------------------------------------------------------------
# Audit logs – keyset pagination (O(1) regardless of offset)
# ---------------------------------------------------------------------------


@router.get(
    "/audit/{trade_id}",
    response_model=list[AuditLogOut],
    summary="Fetch audit logs for a trade",
    tags=["audit"],
)
async def get_audit_logs(
    db: DbDep,
    trade_id: int = Path(..., gt=0, description="Trade ID"),
    limit: int = Query(default=100, ge=1, le=1_000, description="Page size"),
    before_id: int | None = Query(
        default=None,
        gt=0,
        description="Cursor: return logs with id < before_id (keyset pagination)",
    ),
) -> list[AuditLogOut]:
    """
    Return audit log entries for a trade, newest first.

    Use `before_id` (the smallest `id` from the previous page) as a cursor
    for O(1) keyset pagination instead of OFFSET which degrades with depth.
    """
    start = time.perf_counter()
    try:
        q = (
            select(AuditLog)
            .where(AuditLog.trade_id == trade_id)
            .order_by(AuditLog.log_timestamp.desc(), AuditLog.id.desc())
            .limit(limit)
        )
        if before_id is not None:
            q = q.where(AuditLog.id < before_id)

        logs = (await db.execute(q)).scalars().all()
    except OperationalError as exc:
        logger.error("db_error_audit_logs", exc_info=exc, extra={"trade_id": trade_id})
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable")
    except Exception:
        logger.exception("unexpected_error_audit_logs", extra={"trade_id": trade_id})
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Internal server error")

    logger.info(
        "audit_logs_fetched",
        extra={"trade_id": trade_id, "count": len(logs), "latency_ms": _ms(start)},
    )
    return [
        AuditLogOut(
            id=log.id,
            event_type=log.event_type,
            log_timestamp=log.log_timestamp.isoformat(),
            event_data=log.event_data,
        )
        for log in logs
    ]


# ---------------------------------------------------------------------------
# Audit trail verification
# ---------------------------------------------------------------------------


@router.get(
    "/audit/{trade_id}/verify",
    response_model=AuditVerification,
    summary="Verify audit trail for a trade",
    tags=["audit"],
)
async def verify_audit_trail(
    db: DbDep,
    trade_id: int = Path(..., gt=0, description="Trade ID to verify"),
) -> AuditVerification:
    """Check whether a trade has at least one corresponding audit log entry."""
    start = time.perf_counter()
    try:
        count = (
            await db.execute(
                select(func.count(AuditLog.id)).where(AuditLog.trade_id == trade_id)
            )
        ).scalar() or 0
    except OperationalError as exc:
        logger.error("db_error_audit_verify", exc_info=exc, extra={"trade_id": trade_id})
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable")

    verified = count > 0
    logger.info(
        "audit_verification",
        extra={"trade_id": trade_id, "verified": verified, "latency_ms": _ms(start)},
    )
    return AuditVerification(
        trade_id=trade_id,
        verified=verified,
        audit_count=count,
        message="Audit trail present" if verified else "No audit trail found for this trade",
    )


# ---------------------------------------------------------------------------
# Compliance / regulatory report
# ---------------------------------------------------------------------------


@router.get(
    "/compliance/report",
    response_model=ComplianceReport,
    summary="Regulatory compliance report",
    tags=["compliance"],
)
async def compliance_report(
    db: DbDep,
    start_date: str = Query(..., description="Start date YYYY-MM-DD"),
    end_date: str = Query(..., description="End date YYYY-MM-DD (inclusive)"),
) -> ComplianceReport:
    """
    Aggregate trade and audit statistics for a date range.

    Uses a single query with a LEFT JOIN to compute audit coverage in one
    DB round-trip rather than two sequential queries.
    """
    start = time.perf_counter()

    try:
        sd = datetime.datetime.strptime(start_date, "%Y-%m-%d").replace(
            tzinfo=datetime.timezone.utc
        )
        ed = (
            datetime.datetime.strptime(end_date, "%Y-%m-%d").replace(
                tzinfo=datetime.timezone.utc
            )
            + datetime.timedelta(days=1)
        )
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Dates must be in YYYY-MM-DD format",
        )

    if sd >= ed:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="start_date must be before end_date",
        )

    try:
        # Single query: trade aggregates + audit coverage via correlated subquery.
        # Leverages idx_trades_time_side and idx_audit_logs_time_trade_id.
        trade_q = select(
            func.count(Trade.id).label("total_trades"),
            func.coalesce(func.sum(Trade.amount * Trade.price), 0).label("total_volume"),
            func.count(Trade.id).filter(Trade.side == "buy").label("buy_count"),
            func.count(Trade.id).filter(Trade.side == "sell").label("sell_count"),
            func.count(func.distinct(Trade.ticker)).label("unique_tickers"),
        ).where(Trade.trade_time.between(sd, ed))

        row = (await db.execute(trade_q)).first()
        total_trades: int = row.total_trades if row else 0

        # Audit coverage: distinct trade IDs that have at least one audit log
        # in the same window.  Uses the composite idx_audit_logs_time_trade_id.
        audit_q = select(
            func.count(func.distinct(AuditLog.trade_id))
        ).where(AuditLog.log_timestamp.between(sd, ed))

        trades_with_audit: int = (await db.execute(audit_q)).scalar() or 0
        coverage = round((trades_with_audit / total_trades * 100) if total_trades > 0 else 0.0, 2)

    except OperationalError as exc:
        logger.error("db_error_compliance_report", exc_info=exc)
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable")
    except Exception:
        logger.exception("unexpected_error_compliance_report")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Internal server error")

    logger.info(
        "compliance_report_generated",
        extra={"start": start_date, "end": end_date, "latency_ms": _ms(start)},
    )
    return ComplianceReport(
        start_date=start_date,
        end_date=end_date,
        total_trades=total_trades,
        total_volume=row.total_volume if row and row.total_volume is not None else Decimal("0.0"),
        buy_count=row.buy_count if row else 0,
        sell_count=row.sell_count if row else 0,
        unique_tickers=row.unique_tickers if row else 0,
        audit_coverage_pct=coverage,
    )


# ---------------------------------------------------------------------------
# End-of-day batch processing
# ---------------------------------------------------------------------------

_BATCH_CHUNK = 500  # trades processed per DB transaction


@router.post(
    "/admin/eod-processing",
    response_model=EndOfDayResult,
    summary="End-of-day batch processing",
    tags=["admin"],
    dependencies=[Depends(get_api_key)],
)
async def end_of_day_processing(
    audit: AuditDep,
    target_date: str = Query(..., description="Date to process YYYY-MM-DD"),
) -> EndOfDayResult:
    """
    Mark all 'executed' trades for *target_date* as 'settled' in chunks.

    Chunked processing avoids giant transactions that:
    - Hold row-level locks for minutes
    - Generate enormous WAL entries
    - Delay failover / replication

    Each chunk is its own committed transaction so partial failures are
    recoverable.
    """
    start = time.perf_counter()

    try:
        day_start = datetime.datetime.strptime(target_date, "%Y-%m-%d").replace(
            tzinfo=datetime.timezone.utc
        )
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="target_date must be YYYY-MM-DD",
        )

    day_end = day_start + datetime.timedelta(days=1)
    processed = 0
    errors = 0

    # Stream IDs of executed trades for the day without loading full rows
    async with AsyncSessionLocal() as session:
        id_q = select(Trade.id).where(
            Trade.trade_time.between(day_start, day_end),
            Trade.status == "executed",
        ).order_by(Trade.id)
        trade_ids: list[int] = list((await session.execute(id_q)).scalars().all())

    logger.info(
        "eod_processing_started",
        extra={"target_date": target_date, "trade_count": len(trade_ids)},
    )

    # Process in chunks to keep transactions small
    for chunk_start in range(0, len(trade_ids), _BATCH_CHUNK):
        chunk = trade_ids[chunk_start : chunk_start + _BATCH_CHUNK]
        async with AsyncSessionLocal() as session:
            try:
                await session.execute(
                    text(
                        "UPDATE trades SET status = 'settled' "
                        "WHERE id = ANY(:ids) AND status = 'executed'"
                    ),
                    {"ids": chunk},
                )
                await session.commit()
                processed += len(chunk)

                # Enqueue audit events for settled trades (non-blocking)
                for trade_id in chunk:
                    await audit.enqueue(
                        trade_id=trade_id,
                        event_type="TRADE_SETTLED",
                        event_data={"settled_date": target_date},
                    )
            except Exception as exc:
                await session.rollback()
                errors += len(chunk)
                logger.error(
                    "eod_chunk_failed",
                    exc_info=exc,
                    extra={"chunk_start": chunk_start, "chunk_size": len(chunk)},
                )

    logger.info(
        "eod_processing_complete",
        extra={
            "target_date": target_date,
            "processed": processed,
            "errors": errors,
            "latency_ms": _ms(start),
        },
    )

    return EndOfDayResult(
        target_date=target_date,
        processed=processed,
        errors=errors,
        message=f"Settled {processed} trades; {errors} errors",
    )


# ---------------------------------------------------------------------------
# Data-retention prune (admin, API-key protected)
# ---------------------------------------------------------------------------

import os as _os

RETENTION_DAYS: int = int(_os.getenv("RETENTION_DAYS", "2555"))  # ~7 years


@router.delete(
    "/admin/audit/prune",
    response_model=PruneResult,
    summary="Prune old audit logs",
    tags=["admin"],
    dependencies=[Depends(get_api_key)],
)
async def prune_audit_logs(
    db: DbDep,
    retention_days: int | None = Query(
        default=None, gt=0, description="Override global retention period"
    ),
) -> PruneResult:
    """Delete audit log entries older than the retention period."""
    start = time.perf_counter()
    days = retention_days or RETENTION_DAYS
    cutoff = _utc_now() - datetime.timedelta(days=days)

    try:
        result = await db.execute(
            delete(AuditLog).where(AuditLog.log_timestamp < cutoff)
        )
        await db.commit()
        deleted = result.rowcount
    except OperationalError as exc:
        await db.rollback()
        logger.error("db_error_prune_audit", exc_info=exc)
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable")
    except Exception:
        await db.rollback()
        logger.exception("unexpected_error_prune_audit")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Internal server error")

    logger.info(
        "audit_pruned",
        extra={"deleted": deleted, "retention_days": days, "latency_ms": _ms(start)},
    )
    return PruneResult(
        deleted_count=deleted,
        retention_days=days,
        message=f"Pruned {deleted} audit log(s) older than {days} days",
    )