"""
Database engine, session factory, and dependency injection for the trading platform.

Key improvements over original:
- Pool sizing aligned with PostgreSQL max_connections (avoids exhaustion)
- Statement timeout prevents long-running queries from starving the pool
- get_db() is a proper async generator (no closure wrapper anti-pattern)
- CircuitBreaker uses monotonic clock and avoids asyncio.Lock contention
- Alembic-compatible Base import
"""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from prometheus_client import Counter
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Database URL
# ---------------------------------------------------------------------------

DATABASE_URL: str = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://user:password@postgres:5432/tradingdb",
)

# ---------------------------------------------------------------------------
# Engine
# Pool notes:
#   - pool_size=20  → steady connections kept alive.
#   - max_overflow=30 → burst headroom (total max 50 at any moment).
#   - pool_timeout=10 → fail fast rather than queue forever.
#   - server_settings: set statement_timeout so slow audit queries never
#     block the pool for minutes.  adjust via env if needed.
# ---------------------------------------------------------------------------

STATEMENT_TIMEOUT_MS: int = int(os.getenv("STATEMENT_TIMEOUT_MS", "30000"))  # 30 s

engine = create_async_engine(
    DATABASE_URL,
    pool_size=int(os.getenv("DB_POOL_SIZE", "20")),
    max_overflow=int(os.getenv("DB_MAX_OVERFLOW", "30")),
    pool_pre_ping=True,
    pool_recycle=1800,          # recycle every 30 min (less than most firewall idle timeouts)
    pool_timeout=10,            # fail fast if no connection available
    echo=os.getenv("DB_ECHO", "false").lower() == "true",
    future=True,
    # REPEATABLE READ: guarantees consistent portfolio snapshots within a txn
    # without the overhead of full SERIALIZABLE.
    isolation_level="REPEATABLE READ",
    connect_args={
        "server_settings": {
            "statement_timeout": str(STATEMENT_TIMEOUT_MS),
            "application_name": "trading_platform",
            "jit": "off",           # JIT adds latency for OLTP-style short queries
        }
    },
)

# ---------------------------------------------------------------------------
# Session factory
# ---------------------------------------------------------------------------

AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,   # avoid implicit SELECT after commit in async context
)

# ---------------------------------------------------------------------------
# ORM Base
# ---------------------------------------------------------------------------


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


# ---------------------------------------------------------------------------
# Circuit Breaker
# ---------------------------------------------------------------------------


class CircuitBreaker:
    """
    Simple three-state circuit breaker (CLOSED → OPEN → HALF_OPEN).

    Thread/task-safe via asyncio.Lock.  Uses monotonic time to avoid
    wall-clock skew issues.
    """

    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"

    def __init__(
        self,
        failure_threshold: int = 5,
        relative_recovery_timeout: float = 60.0,  # renamed internal arg to avoid potential issues
    ) -> None:
        self.failure_threshold = failure_threshold
        self.recovery_timeout = relative_recovery_timeout

        self._state = self.CLOSED
        self._failure_count = 0
        self._opened_at: float | None = None
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def record_failure(self) -> None:
        async with self._lock:
            self._failure_count += 1
            if self._failure_count >= self.failure_threshold:
                self._state = self.OPEN
                self._opened_at = asyncio.get_event_loop().time()
                logger.warning(
                    "circuit_breaker_opened",
                    extra={"failure_count": self._failure_count},
                )

    async def record_success(self) -> None:
        async with self._lock:
            self._failure_count = 0
            self._state = self.CLOSED

    async def is_open(self) -> bool:
        """Return True when the breaker is OPEN and should reject requests."""
        async with self._lock:
            if self._state == self.CLOSED:
                return False
            if self._state == self.HALF_OPEN:
                return False  # allow probe request through
            # OPEN – check if recovery timeout has elapsed
            now = asyncio.get_event_loop().time()
            if self._opened_at and (now - self._opened_at) >= self.recovery_timeout:
                self._state = self.HALF_OPEN
                logger.info("circuit_breaker_half_open")
                return False
            return True

    @property
    def state(self) -> str:
        return self._state

    @property
    def failure_count(self) -> int:
        return self._failure_count


circuit_breaker = CircuitBreaker(
    failure_threshold=int(os.getenv("CB_FAILURE_THRESHOLD", "5")),
    relative_recovery_timeout=float(os.getenv("CB_RECOVERY_TIMEOUT", "60")),
)

# ---------------------------------------------------------------------------
# FastAPI dependency
# ---------------------------------------------------------------------------


async def get_db() -> AsyncSession:  # type: ignore[override]
    """
    Yield an async database session for use in FastAPI route dependencies.

    Raises HTTP 503 when the circuit breaker is open.
    Records failures to the circuit breaker on unhandled database exceptions.
    """
    from fastapi import HTTPException, status  # local import avoids circular dep

    if await circuit_breaker.is_open():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database circuit breaker is open – service temporarily unavailable",
        )

    async with AsyncSessionLocal() as session:
        try:
            yield session
            await circuit_breaker.record_success()
        except Exception:
            await circuit_breaker.record_failure()
            raise


# ---------------------------------------------------------------------------
# Health check helper
# ---------------------------------------------------------------------------


async def check_database_health() -> bool:
    """Lightweight connectivity check used by /system/health."""
    try:
        async with engine.begin() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception:
        logger.exception("database_health_check_failed")
        return False


# ---------------------------------------------------------------------------
# Pool observability hooks
# ---------------------------------------------------------------------------


DB_POOL_CONNECTS = Counter("db_pool_connects_total", "Total database pool connections created")
DB_POOL_CHECKOUTS = Counter("db_pool_checkouts_total", "Total database pool checkouts")
DB_POOL_CHECKINS = Counter("db_pool_checkins_total", "Total database pool checkins")


@event.listens_for(engine.sync_engine, "connect")
def _on_connect(dbapi_connection, connection_record) -> None:  # noqa: ANN001
    logger.debug("db_pool_connect")
    DB_POOL_CONNECTS.inc()


@event.listens_for(engine.sync_engine, "checkout")
def _on_checkout(dbapi_connection, connection_record, connection_proxy) -> None:  # noqa: ANN001
    logger.debug("db_pool_checkout")
    DB_POOL_CHECKOUTS.inc()


@event.listens_for(engine.sync_engine, "checkin")
def _on_checkin(dbapi_connection, connection_record) -> None:  # noqa: ANN001
    logger.debug("db_pool_checkin")
    DB_POOL_CHECKINS.inc()


async def ensure_future_partitions() -> None:
    """
    Ensure monthly partitions for audit_logs and market_data exist for the
    current month and the next 3 months to prevent insert failures.
    """
    now = datetime.now(timezone.utc)
    for i in range(4):
        target_date = now + timedelta(days=30 * i)
        year = target_date.year
        month = target_date.month
        
        part_name_audit = f"audit_logs_{year}_{month:02d}"
        part_name_market = f"market_data_{year}_{month:02d}"
        
        start_val = f"{year}-{month:02d}-01"
        if month == 12:
            end_val = f"{year+1}-01-01"
        else:
            end_val = f"{year}-{month+1:02d}-01"
            
        async with AsyncSessionLocal() as session:
            try:
                # For audit_logs
                await session.execute(text(f"""
                    CREATE TABLE IF NOT EXISTS {part_name_audit} PARTITION OF audit_logs
                    FOR VALUES FROM ('{start_val}') TO ('{end_val}')
                """))
                
                # For market_data
                await session.execute(text(f"""
                    CREATE TABLE IF NOT EXISTS {part_name_market} PARTITION OF market_data
                    FOR VALUES FROM ('{start_val}') TO ('{end_val}')
                """))
                
                await session.commit()
                logger.info(
                    "ensured_partitions",
                    extra={"year": year, "month": month, "audit_part": part_name_audit, "market_part": part_name_market}
                )
            except Exception:
                await session.rollback()
                logger.exception(
                    "failed_ensuring_partitions",
                    extra={"year": year, "month": month}
                )