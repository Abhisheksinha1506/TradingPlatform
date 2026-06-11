"""
Unit tests for Pydantic schemas.
"""

import pytest
from decimal import Decimal
from pydantic import ValidationError

from app.schemas.schemas import TradeSummary, AuditLogOut, ComplianceReport, PruneResult, EndOfDayResult


class TestTradeSummary:
    """Test TradeSummary schema validation."""

    def test_valid_trade(self):
        """Test valid trade creation."""
        trade = TradeSummary(
            ticker="AAPL",
            side="buy",
            amount=Decimal("10.5"),
            price=Decimal("175.00")
        )
        assert trade.ticker == "AAPL"
        assert trade.side == "buy"
        assert trade.amount == Decimal("10.5")
        assert trade.price == Decimal("175.00")

    def test_ticker_normalization(self):
        """Test ticker is normalized to uppercase."""
        trade = TradeSummary(
            ticker="aapl",
            side="buy",
            amount=Decimal("10.5"),
            price=Decimal("175.00")
        )
        assert trade.ticker == "AAPL"

    def test_side_normalization(self):
        """Test side is normalized to lowercase."""
        trade = TradeSummary(
            ticker="AAPL",
            side="BUY",
            amount=Decimal("10.5"),
            price=Decimal("175.00")
        )
        assert trade.side == "buy"

    def test_invalid_ticker(self):
        """Test invalid ticker raises validation error."""
        with pytest.raises(ValidationError) as exc_info:
            TradeSummary(
                ticker="AAPL123",  # Invalid characters
                side="buy",
                amount=Decimal("10.5"),
                price=Decimal("175.00")
            )
        assert "Ticker must be 1–10 uppercase ASCII letters" in str(exc_info.value)

    def test_invalid_side(self):
        """Test invalid side raises validation error."""
        with pytest.raises(ValidationError) as exc_info:
            TradeSummary(
                ticker="AAPL",
                side="hold",  # Invalid side
                amount=Decimal("10.5"),
                price=Decimal("175.00")
            )
        assert "side must be 'buy' or 'sell'" in str(exc_info.value)

    def test_negative_amount(self):
        """Test negative amount raises validation error."""
        with pytest.raises(ValidationError) as exc_info:
            TradeSummary(
                ticker="AAPL",
                side="buy",
                amount=Decimal("-10.5"),
                price=Decimal("175.00")
            )
        assert "greater than 0" in str(exc_info.value).lower()

    def test_negative_price(self):
        """Test negative price raises validation error."""
        with pytest.raises(ValidationError) as exc_info:
            TradeSummary(
                ticker="AAPL",
                side="buy",
                amount=Decimal("10.5"),
                price=Decimal("-175.00")
            )
        assert "greater than 0" in str(exc_info.value).lower()

    def test_decimal_precision_validation(self):
        """Test decimal precision validation."""
        with pytest.raises(ValidationError) as exc_info:
            TradeSummary(
                ticker="AAPL",
                side="buy",
                amount=Decimal("10.123456789"),  # Too many decimal places
                price=Decimal("175.00")
            )
        assert "8 decimal places" in str(exc_info.value)

    def test_trade_value_limit(self):
        """Test trade value limit validation."""
        with pytest.raises(ValidationError) as exc_info:
            TradeSummary(
                ticker="AAPL",
                side="buy",
                amount=Decimal("10000000000"),  # Very large amount
                price=Decimal("100000")  # Very large price
            )
        assert "Total trade value exceeds maximum allowed" in str(exc_info.value)


class TestAuditLogOut:
    """Test AuditLogOut schema validation."""

    def test_valid_audit_log(self):
        """Test valid audit log creation."""
        audit_log = AuditLogOut(
            id=1,
            event_type="TRADE_EXECUTED",
            log_timestamp="2025-01-01T00:00:00+00:00",
            event_data={"ticker": "AAPL", "side": "buy"}
        )
        assert audit_log.id == 1
        assert audit_log.event_type == "TRADE_EXECUTED"

    def test_event_type_sanitization(self):
        """Test event type sanitization."""
        audit_log = AuditLogOut(
            id=1,
            event_type="trade_executed",  # lowercase
            log_timestamp="2025-01-01T00:00:00+00:00",
            event_data={}
        )
        # Event type should be validated but not necessarily transformed in output
        assert audit_log.event_type == "trade_executed"

    def test_invalid_event_type(self):
        """Test invalid event type raises validation error."""
        with pytest.raises(ValidationError) as exc_info:
            AuditLogOut(
                id=1,
                event_type="TRADE-EXECUTED",  # Invalid characters
                log_timestamp="2025-01-01T00:00:00+00:00",
                event_data={}
            )
        assert "uppercase letters and underscores" in str(exc_info.value)


class TestComplianceReport:
    """Test ComplianceReport schema validation."""

    def test_valid_compliance_report(self):
        """Test valid compliance report creation."""
        report = ComplianceReport(
            start_date="2025-01-01",
            end_date="2025-01-31",
            total_trades=100,
            total_volume=Decimal("1000000.00"),
            buy_count=50,
            sell_count=50,
            unique_tickers=10,
            audit_coverage_pct=95.5
        )
        assert report.total_trades == 100
        assert report.audit_coverage_pct == 95.5

    def test_negative_trades(self):
        """Test negative trades raises validation error."""
        with pytest.raises(ValidationError) as exc_info:
            ComplianceReport(
                start_date="2025-01-01",
                end_date="2025-01-31",
                total_trades=-100,  # Invalid
                total_volume=Decimal("1000000.00"),
                buy_count=50,
                sell_count=50,
                unique_tickers=10,
                audit_coverage_pct=95.5
            )
        assert "greater than or equal to 0" in str(exc_info.value).lower()

    def test_audit_coverage_percentage_bounds(self):
        """Test audit coverage percentage bounds."""
        # Test upper bound
        with pytest.raises(ValidationError) as exc_info:
            ComplianceReport(
                start_date="2025-01-01",
                end_date="2025-01-31",
                total_trades=100,
                total_volume=Decimal("1000000.00"),
                buy_count=50,
                sell_count=50,
                unique_tickers=10,
                audit_coverage_pct=150.0  # Exceeds 100%
            )
        assert "less than or equal to 100" in str(exc_info.value).lower()

        # Test lower bound
        with pytest.raises(ValidationError) as exc_info:
            ComplianceReport(
                start_date="2025-01-01",
                end_date="2025-01-31",
                total_trades=100,
                total_volume=Decimal("1000000.00"),
                buy_count=50,
                sell_count=50,
                unique_tickers=10,
                audit_coverage_pct=-10.0  # Below 0%
            )
        assert "greater than or equal to 0" in str(exc_info.value).lower()


class TestPruneResult:
    """Test PruneResult schema validation."""

    def test_valid_prune_result(self):
        """Test valid prune result creation."""
        result = PruneResult(
            deleted_count=1000,
            retention_days=2555,
            message="Pruned 1000 audit logs"
        )
        assert result.deleted_count == 1000
        assert result.retention_days == 2555

    def test_negative_deleted_count(self):
        """Test negative deleted count raises validation error."""
        with pytest.raises(ValidationError) as exc_info:
            PruneResult(
                deleted_count=-100,  # Invalid
                retention_days=2555,
                message="Pruned 100 audit logs"
            )
        assert "greater than or equal to 0" in str(exc_info.value).lower()


class TestEndOfDayResult:
    """Test EndOfDayResult schema validation."""

    def test_valid_eod_result(self):
        """Test valid EOD result creation."""
        result = EndOfDayResult(
            target_date="2025-01-01",
            processed=500,
            errors=0,
            message="Settled 500 trades"
        )
        assert result.processed == 500
        assert result.errors == 0

    def test_negative_processed(self):
        """Test negative processed count raises validation error."""
        with pytest.raises(ValidationError) as exc_info:
            EndOfDayResult(
                target_date="2025-01-01",
                processed=-100,  # Invalid
                errors=0,
                message="Settled 100 trades"
            )
        assert "greater than or equal to 0" in str(exc_info.value).lower()

    def test_negative_errors(self):
        """Test negative error count raises validation error."""
        with pytest.raises(ValidationError) as exc_info:
            EndOfDayResult(
                target_date="2025-01-01",
                processed=500,
                errors=-10,  # Invalid
                message="Settled 500 trades"
            )
        assert "greater than or equal to 0" in str(exc_info.value).lower()
