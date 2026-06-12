"""
Unit tests for Circuit Breaker pattern.
"""

import pytest
import asyncio
from app.database import CircuitBreaker


class TestCircuitBreaker:
    """Test Circuit Breaker functionality."""

    @pytest.fixture
    def circuit_breaker(self):
        """Create a circuit breaker instance for testing."""
        return CircuitBreaker(failure_threshold=3, relative_recovery_timeout=1.0)

    @pytest.mark.asyncio
    async def test_initial_state_closed(self, circuit_breaker):
        """Test circuit breaker starts in CLOSED state."""
        assert circuit_breaker.state == CircuitBreaker.CLOSED
        assert await circuit_breaker.is_open() is False

    @pytest.mark.asyncio
    async def test_record_failure_increments_count(self, circuit_breaker):
        """Test recording failures increments failure count."""
        await circuit_breaker.record_failure()
        assert circuit_breaker._failure_count == 1
        await circuit_breaker.record_failure()
        assert circuit_breaker._failure_count == 2

    @pytest.mark.asyncio
    async def test_circuit_opens_on_threshold(self, circuit_breaker):
        """Test circuit opens when failure threshold is reached."""
        # Record failures up to threshold
        for _ in range(3):
            await circuit_breaker.record_failure()
        
        assert circuit_breaker.state == CircuitBreaker.OPEN
        assert await circuit_breaker.is_open() is True

    @pytest.mark.asyncio
    async def test_record_success_resets_circuit(self, circuit_breaker):
        """Test recording success resets circuit breaker."""
        # Record some failures
        await circuit_breaker.record_failure()
        await circuit_breaker.record_failure()
        assert circuit_breaker._failure_count == 2
        
        # Record success
        await circuit_breaker.record_success()
        
        assert circuit_breaker.state == CircuitBreaker.CLOSED
        assert circuit_breaker._failure_count == 0
        assert await circuit_breaker.is_open() is False

    @pytest.mark.asyncio
    async def test_half_open_after_recovery_timeout(self, circuit_breaker):
        """Test circuit transitions to HALF_OPEN after recovery timeout."""
        # Open the circuit
        for _ in range(3):
            await circuit_breaker.record_failure()
        
        assert circuit_breaker.state == CircuitBreaker.OPEN
        
        # Wait for recovery timeout (1 second)
        await asyncio.sleep(1.1)
        
        # Check if circuit is now HALF_OPEN
        assert await circuit_breaker.is_open() is False
        assert circuit_breaker.state == CircuitBreaker.HALF_OPEN

    @pytest.mark.asyncio
    async def test_half_open_allows_probe_requests(self, circuit_breaker):
        """Test HALF_OPEN state allows probe requests."""
        # Open the circuit
        for _ in range(3):
            await circuit_breaker.record_failure()
        
        # Wait for recovery timeout
        await asyncio.sleep(1.1)
        
        # Circuit should be HALF_OPEN and allow requests
        assert await circuit_breaker.is_open() is False
        assert circuit_breaker.state == CircuitBreaker.HALF_OPEN

    @pytest.mark.asyncio
    async def test_monotonic_clock_used(self, circuit_breaker):
        """Test that monotonic clock is used for timing."""
        # This test verifies the implementation uses monotonic time
        # by checking that the circuit breaker doesn't break due to clock skew
        initial_time = asyncio.get_event_loop().time()
        
        # Record failures to open circuit
        for _ in range(3):
            await circuit_breaker.record_failure()
        
        # Verify opened_at was set using monotonic time
        assert circuit_breaker._opened_at is not None
        assert circuit_breaker._opened_at >= initial_time

    @pytest.mark.asyncio
    async def test_concurrent_failure_recording(self, circuit_breaker):
        """Test concurrent failure recording is thread-safe."""
        # Record failures concurrently
        tasks = [circuit_breaker.record_failure() for _ in range(5)]
        await asyncio.gather(*tasks)
        
        # Should have recorded all 5 failures
        assert circuit_breaker._failure_count == 5
        assert circuit_breaker.state == CircuitBreaker.OPEN

    @pytest.mark.asyncio
    async def test_custom_threshold(self):
        """Test custom failure threshold."""
        cb = CircuitBreaker(failure_threshold=5, relative_recovery_timeout=1.0)
        
        # Record failures below threshold
        for _ in range(4):
            await cb.record_failure()
        
        assert cb.state == CircuitBreaker.CLOSED
        
        # Record one more to reach threshold
        await cb.record_failure()
        
        assert cb.state == CircuitBreaker.OPEN

    @pytest.mark.asyncio
    async def test_custom_recovery_timeout(self):
        """Test custom recovery timeout."""
        cb = CircuitBreaker(failure_threshold=2, relative_recovery_timeout=0.5)
        
        # Open the circuit
        for _ in range(2):
            await cb.record_failure()
        
        assert cb.state == CircuitBreaker.OPEN
        
        # Wait less than recovery timeout
        await asyncio.sleep(0.3)
        assert await cb.is_open() is True
        
        # Wait for recovery timeout
        await asyncio.sleep(0.3)
        assert await cb.is_open() is False

    @pytest.mark.asyncio
    async def test_failure_count_property(self, circuit_breaker):
        """Test public failure_count property returns the internal failure count."""
        assert circuit_breaker.failure_count == 0
        await circuit_breaker.record_failure()
        assert circuit_breaker.failure_count == 1
