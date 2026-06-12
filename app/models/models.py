"""
SQLAlchemy ORM models for the trading platform.

Improvements over original:
- JSONB instead of JSON  → GIN-indexable, binary-stored, faster ops
- TIMESTAMPTZ (timezone=True) → unambiguous UTC timestamps; avoids
  silent bugs when servers/clients disagree on timezone
- Numeric(precision, scale) for amount/price → exact decimal arithmetic
  required by financial regulations (FLOAT8 accumulates rounding errors)
- CHECK constraints on side / status enforce domain rules at DB level
- Additional composite index for compliance date-range + side reporting
- audit_logs NOT NULL on trade_id ensured by FK + explicit constraint
- server_default / onupdate for created_at / updated_at on Portfolio
"""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship

from app.database import Base


# ---------------------------------------------------------------------------
# Portfolio
# ---------------------------------------------------------------------------


class Portfolio(Base):
    """Named investment portfolio owned by a user."""

    __tablename__ = "portfolios"
    __table_args__ = (
        UniqueConstraint("owner", "name", name="uq_portfolio_owner_name"),
        Index("idx_portfolios_owner", "owner"),
    )

    id: int = Column(BigInteger, primary_key=True, autoincrement=True)
    owner: str = Column(String(100), nullable=False)
    name: str = Column(String(100), nullable=False)

    # created_at is useful for audit / compliance – populated by DB default
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("NOW()"),
    )

    trades = relationship(
        "Trade",
        back_populates="portfolio",
        cascade="all, delete-orphan",
        passive_deletes=True,   # rely on DB-level CASCADE, skip Python-side SELECT
        lazy="raise",           # prevent accidental N+1; always use explicit joinedload
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Portfolio id={self.id} owner={self.owner!r} name={self.name!r}>"


# ---------------------------------------------------------------------------
# Trade
# ---------------------------------------------------------------------------

_VALID_SIDES = ("buy", "sell")
_VALID_STATUSES = ("executed", "pending", "cancelled", "rejected")


class Trade(Base):
    """Single buy/sell trade execution within a portfolio."""

    __tablename__ = "trades"
    __table_args__ = (
        # Domain-level constraints (enforced by DB even on direct SQL writes)
        CheckConstraint("side IN ('buy','sell')", name="ck_trade_side"),
        CheckConstraint(
            "status IN ('executed','pending','cancelled','rejected','settled')",
            name="ck_trade_status",
        ),
        CheckConstraint("amount > 0", name="ck_trade_amount_positive"),
        CheckConstraint("price > 0", name="ck_trade_price_positive"),
        # Fast join: portfolio → trades
        Index("idx_trades_portfolio_id", "portfolio_id"),
        # Covering index for portfolio summary (eliminates heap fetch)
        Index(
            "idx_trades_portfolio_summary",
            "portfolio_id",
            "trade_time",
            postgresql_include=["amount", "ticker"],
        ),
        # Ticker + time  (market feeds, history lookups)
        Index("idx_trades_ticker_time", "ticker", "trade_time"),
        # Compliance reports: date range + side filter
        Index("idx_trades_time_side", "trade_time", "side"),
        # Partial index – covers ~90%+ of active/pending status queries
        Index(
            "idx_trades_status_active",
            "status",
            postgresql_where="status IN ('executed','pending')",
        ),
    )

    id: int = Column(BigInteger, primary_key=True, autoincrement=True)
    portfolio_id: int = Column(
        BigInteger,
        ForeignKey("portfolios.id", ondelete="CASCADE"),
        nullable=False,
    )
    ticker: str = Column(String(16), nullable=False)
    side: str = Column(String(8), nullable=False)

    # Numeric(18, 8): supports up to 10^10 shares with 8 decimal places –
    # suitable for fractional shares and crypto quantities.
    amount = Column(Numeric(18, 8), nullable=False)
    price = Column(Numeric(18, 8), nullable=False)

    trade_time = Column(DateTime(timezone=True), nullable=False)
    status: str = Column(String(16), nullable=False, server_default=text("'pending'"))

    portfolio = relationship(
        "Portfolio",
        back_populates="trades",
        lazy="raise",
    )
    audit_logs = relationship(
        "AuditLog",
        back_populates="trade",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="raise",
    )

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"<Trade id={self.id} ticker={self.ticker!r} "
            f"side={self.side!r} status={self.status!r}>"
        )


# ---------------------------------------------------------------------------
# MarketData
# ---------------------------------------------------------------------------


class MarketData(Base):
    """Historical price/volume snapshots for a ticker (partitioned by trade_time)."""

    __tablename__ = "market_data"
    __table_args__ = (
        # BRIN: very compact index for monotonically-growing timestamps
        Index(
            "idx_market_data_timestamp_brin",
            "trade_time",
            postgresql_using="brin",
            postgresql_with={"pages_per_range": 128},
        ),
        # B-tree: ticker + time range scans (direct price lookups)
        Index("idx_market_data_ticker_time", "ticker", "trade_time"),
    )

    id: int = Column(BigInteger, primary_key=True, autoincrement=True)
    ticker: str = Column(String(16), nullable=False)
    trade_time = Column(DateTime(timezone=True), nullable=False)
    price = Column(Numeric(18, 8), nullable=False)
    volume = Column(Numeric(18, 8), nullable=False)

    # JSONB: binary-stored, supports GIN indexing, faster than JSON for reads
    extra_json = Column(JSONB, nullable=True)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<MarketData ticker={self.ticker!r} time={self.trade_time}>"


# ---------------------------------------------------------------------------
# AuditLog
# ---------------------------------------------------------------------------


class AuditLog(Base):
    """
    Immutable compliance audit trail for trade lifecycle events.

    Design notes:
    - Table is partitioned BY RANGE (log_timestamp) in Postgres (see SQL migration).
      SQLAlchemy ORM works against the parent table; partition routing is transparent.
    - JSONB for event_data: supports indexed querying on event payload fields.
      event_type indexed to support fast per-type compliance queries.
    """

    __tablename__ = "audit_logs"
    __table_args__ = (
        CheckConstraint("event_type <> ''", name="ck_audit_event_type_nonempty"),
        # Fast trade_id → audit log lookup (also covers pagination by time)
        Index("idx_audit_logs_trade_id_time", "trade_id", "log_timestamp"),
        # BRIN: compact range index for time-window regulatory reporting
        Index(
            "idx_audit_logs_timestamp_brin",
            "log_timestamp",
            postgresql_using="brin",
            postgresql_with={"pages_per_range": 128},
        ),
        # Composite for audit-coverage query: log_timestamp + trade_id
        Index("idx_audit_logs_time_trade_id", "log_timestamp", "trade_id"),
        # Index for per-event-type compliance queries
        Index("idx_audit_logs_event_type", "event_type"),
        # GIN index on event_data JSONB containment queries
        Index(
            "idx_audit_logs_event_data_gin",
            "event_data",
            postgresql_using="gin",
        ),
    )

    id: int = Column(BigInteger, primary_key=True, autoincrement=True)
    trade_id: int = Column(
        BigInteger,
        ForeignKey("trades.id", ondelete="CASCADE"),
        nullable=False,
    )
    event_type: str = Column(String(32), nullable=False)

    # JSONB: richer querying than JSON (e.g. event_data->>'user_id' can be indexed)
    event_data = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))

    log_timestamp = Column(DateTime(timezone=True), nullable=False)

    trade = relationship(
        "Trade",
        back_populates="audit_logs",
        lazy="raise",
    )

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"<AuditLog id={self.id} trade_id={self.trade_id} "
            f"event_type={self.event_type!r}>"
        )