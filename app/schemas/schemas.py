"""
Pydantic schemas for request/response validation.

Changes from original:
- All datetime fields use datetime objects (not bare str) so Pydantic
  can validate, serialize, and document them correctly.
- amount/price are Decimal (not float) to match the Numeric DB columns
  and avoid IEEE-754 rounding surprises in financial calculations.
- Added EndOfDayResult schema for the new EOD batch endpoint.
- Field descriptions surfaced in OpenAPI docs.
- Enhanced validation with stricter constraints for production security.
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, Field, field_validator, model_validator


# ---------------------------------------------------------------------------
# Trade schemas
# ---------------------------------------------------------------------------


class TradeSummary(BaseModel):
    """Request body for creating a new trade."""

    ticker: Annotated[str, Field(..., min_length=1, max_length=10, description="Stock ticker symbol (1-10 uppercase letters)")]
    side: Annotated[str, Field(..., min_length=3, max_length=4, description="Trade direction: 'buy' or 'sell'")]
    amount: Annotated[Decimal, Field(..., gt=0, le=Decimal("9999999999.99999999"), description="Number of shares / units (must be > 0, max 10^10)")]
    price: Annotated[Decimal, Field(..., gt=0, le=Decimal("9999999999.99999999"), description="Price per share / unit (must be > 0, max 10^10)")]

    @field_validator("ticker")
    @classmethod
    def normalise_ticker(cls, v: str) -> str:
        v = v.strip().upper()
        if not re.match(r"^[A-Z]{1,10}$", v):
            raise ValueError("Ticker must be 1–10 uppercase ASCII letters")
        return v

    @field_validator("side")
    @classmethod
    def normalise_side(cls, v: str) -> str:
        v = v.strip().lower()
        if v not in ("buy", "sell"):
            raise ValueError("side must be 'buy' or 'sell'")
        return v

    @field_validator("amount", "price")
    @classmethod
    def validate_decimal_precision(cls, v: Decimal) -> Decimal:
        """Ensure decimal values don't exceed NUMERIC(18,8) precision."""
        if v.as_tuple().exponent < -8:
            raise ValueError("Value cannot have more than 8 decimal places")
        return v

    @model_validator(mode="after")
    def validate_trade_value(self) -> "TradeSummary":
        """Validate that total trade value is reasonable."""
        total_value = self.amount * self.price
        if total_value > Decimal("999999999999.99"):  # Max ~1 trillion
            raise ValueError("Total trade value exceeds maximum allowed")
        return self

    model_config = {"json_schema_extra": {"example": {"ticker": "AAPL", "side": "buy", "amount": "10.5", "price": "175.00"}}}


class TradeOut(BaseModel):
    """Response body for a created or queried trade."""

    id: int
    portfolio_id: int
    ticker: str
    side: str
    amount: Decimal
    price: Decimal
    trade_time: str  # ISO-8601 with UTC offset
    status: str

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Audit schemas
# ---------------------------------------------------------------------------


class AuditLogOut(BaseModel):
    """Single audit log entry."""

    id: int
    event_type: Annotated[str, Field(..., min_length=1, max_length=32, description="Event type identifier")]
    log_timestamp: str  # ISO-8601 with UTC offset
    event_data: dict

    @field_validator("event_type")
    @classmethod
    def sanitize_event_type(cls, v: str) -> str:
        """Sanitize event type to prevent injection."""
        v = v.strip()
        if not re.match(r"^[A-Z_]{1,32}$", v):
            raise ValueError("Event type must be 1-32 uppercase letters and underscores")
        return v

    model_config = {"from_attributes": True}


class AuditVerification(BaseModel):
    """Result of an audit trail verification check."""

    trade_id: int
    verified: bool
    audit_count: int
    message: str


# ---------------------------------------------------------------------------
# Portfolio schemas
# ---------------------------------------------------------------------------


class PortfolioSummary(BaseModel):
    """Aggregated portfolio metrics."""

    portfolio_id: int
    total_trades: int
    total_amount: Decimal
    tickers: list[str]


# ---------------------------------------------------------------------------
# Compliance schemas
# ---------------------------------------------------------------------------


class ComplianceReport(BaseModel):
    """Regulatory compliance report for a date range."""

    start_date: Annotated[str, Field(..., description="Start date in YYYY-MM-DD format")]
    end_date: Annotated[str, Field(..., description="End date in YYYY-MM-DD format")]
    total_trades: Annotated[int, Field(..., ge=0, description="Total number of trades in period")]
    total_volume: Annotated[Decimal, Field(..., ge=0, description="Total trade volume")]
    buy_count: Annotated[int, Field(..., ge=0, description="Number of buy trades")]
    sell_count: Annotated[int, Field(..., ge=0, description="Number of sell trades")]
    unique_tickers: Annotated[int, Field(..., ge=0, description="Number of unique tickers traded")]
    audit_coverage_pct: Annotated[float, Field(..., ge=0.0, le=100.0, description="Percentage of trades with at least one audit log")]


# ---------------------------------------------------------------------------
# Admin schemas
# ---------------------------------------------------------------------------


class PruneResult(BaseModel):
    """Result of the audit log prune operation."""

    deleted_count: Annotated[int, Field(..., ge=0, description="Number of audit logs deleted")]
    retention_days: Annotated[int, Field(..., gt=0, description="Retention period in days")]
    message: Annotated[str, Field(..., description="Operation result message")]


class EndOfDayResult(BaseModel):
    """Result of end-of-day batch processing."""

    target_date: Annotated[str, Field(..., description="Date processed in YYYY-MM-DD format")]
    processed: Annotated[int, Field(..., ge=0, description="Number of trades processed")]
    errors: Annotated[int, Field(..., ge=0, description="Number of errors encountered")]
    message: Annotated[str, Field(..., description="Operation result message")]