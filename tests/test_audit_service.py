"""
Unit tests for AuditService.
"""

import pytest
import asyncio
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch, MagicMock

from app.services.audit_service import AuditService
from app.models.models import AuditLog


class TestAuditService:
    """Test AuditService functionality."""

    @pytest.fixture
    def audit_service(self):
        """Create an audit service instance for testing."""
        return AuditService(
            batch_size=3,
            flush_interval=1.0,
            max_queue_size=10
        )

    @pytest.mark.asyncio
    async def test_service_lifecycle(self, audit_service):
        """Test service start and stop lifecycle."""
        assert not audit_service._running
        
        await audit_service.start()
        assert audit_service._running
        assert audit_service._flush_task is not None
        
        await audit_service.stop()
        assert not audit_service._running

    @pytest.mark.asyncio
    async def test_enqueue_event(self, audit_service):
        """Test enqueuing an audit event."""
        await audit_service.start()
        
        await audit_service.enqueue(
            trade_id=1,
            event_type="TRADE_EXECUTED",
            event_data={"ticker": "AAPL"}
        )
        
        assert audit_service._enqueued == 1
        assert audit_service._queue.qsize() == 1
        
        await audit_service.stop()

    @pytest.mark.asyncio
    async def test_enqueue_multiple_events(self, audit_service):
        """Test enqueuing multiple audit events."""
        await audit_service.start()
        
        for i in range(5):
            await audit_service.enqueue(
                trade_id=i,
                event_type="TRADE_EXECUTED",
                event_data={"ticker": "AAPL"}
            )
        
        assert audit_service._enqueued == 5
        assert audit_service._queue.qsize() == 5
        
        await audit_service.stop()

    @pytest.mark.asyncio
    async def test_queue_full_handling(self, audit_service):
        """Test handling when queue is full."""
        await audit_service.start()
        
        # Fill the queue to capacity
        for i in range(10):
            await audit_service.enqueue(
                trade_id=i,
                event_type="TRADE_EXECUTED",
                event_data={"ticker": "AAPL"}
            )
        
        assert audit_service._queue.qsize() == 10
        
        # Try to enqueue one more (should be dropped)
        await audit_service.enqueue(
            trade_id=999,
            event_type="TRADE_EXECUTED",
            event_data={"ticker": "AAPL"}
        )
        
        # Should still have 10 items, the 11th was dropped
        assert audit_service._queue.qsize() == 10
        assert audit_service._enqueued == 11  # But enqueue count includes the dropped one
        
        await audit_service.stop()

    @pytest.mark.asyncio
    async def test_flush_on_batch_size(self, audit_service):
        """Test flushing when batch size is reached."""
        await audit_service.start()
        
        # Mock the database session
        with patch('app.services.audit_service.AsyncSessionLocal') as mock_session:
            mock_session.return_value.__aenter__.return_value = MagicMock()
            mock_session.return_value.__aenter__.return_value.commit = AsyncMock()
            
            # Enqueue exactly batch_size events
            for i in range(3):
                await audit_service.enqueue(
                    trade_id=i,
                    event_type="TRADE_EXECUTED",
                    event_data={"ticker": "AAPL"}
                )
            
            # Wait for flush to occur
            await asyncio.sleep(0.2)
            
            # Queue should be empty after flush
            assert audit_service._queue.qsize() == 0
            assert audit_service._flushed == 3
        
        await audit_service.stop()

    @pytest.mark.asyncio
    async def test_flush_on_timer(self, audit_service):
        """Test flushing on timer interval."""
        await audit_service.start()
        
        # Mock the database session
        with patch('app.services.audit_service.AsyncSessionLocal') as mock_session:
            mock_session.return_value.__aenter__.return_value = MagicMock()
            mock_session.return_value.__aenter__.return_value.commit = AsyncMock()
            
            # Enqueue one event (less than batch size)
            await audit_service.enqueue(
                trade_id=1,
                event_type="TRADE_EXECUTED",
                event_data={"ticker": "AAPL"}
            )
            
            # Wait for flush interval (1 second)
            await asyncio.sleep(1.2)
            
            # Queue should be empty after timer-based flush
            assert audit_service._queue.qsize() == 0
            assert audit_service._flushed == 1
        
        await audit_service.stop()

    @pytest.mark.asyncio
    async def test_flush_failure_requeue(self, audit_service):
        """Test that failed flushes re-queue events."""
        await audit_service.start()
        
        # Mock database session to raise exception
        with patch('app.services.audit_service.AsyncSessionLocal') as mock_session:
            mock_session.return_value.__aenter__.return_value = MagicMock()
            mock_session.return_value.__aenter__.return_value.commit = AsyncMock(
                side_effect=Exception("Database error")
            )
            
            # Enqueue events
            for i in range(2):
                await audit_service.enqueue(
                    trade_id=i,
                    event_type="TRADE_EXECUTED",
                    event_data={"ticker": "AAPL"}
                )
            
            # Wait for flush attempt
            await asyncio.sleep(0.2)
            
            # Events should be re-queued
            assert audit_service._queue.qsize() == 2
            assert audit_service._flush_errors > 0
        
        await audit_service.stop()

    @pytest.mark.asyncio
    async def test_graceful_shutdown_drain(self, audit_service):
        """Test graceful shutdown drains the queue."""
        await audit_service.start()
        
        # Mock the database session
        with patch('app.services.audit_service.AsyncSessionLocal') as mock_session:
            mock_session.return_value.__aenter__.return_value = MagicMock()
            mock_session.return_value.__aenter__.return_value.commit = AsyncMock()
            
            # Enqueue events
            for i in range(5):
                await audit_service.enqueue(
                    trade_id=i,
                    event_type="TRADE_EXECUTED",
                    event_data={"ticker": "AAPL"}
                )
            
            # Stop the service (should drain queue)
            await audit_service.stop()
            
            # All events should be flushed
            assert audit_service._queue.qsize() == 0
            assert audit_service._flushed == 5

    @pytest.mark.asyncio
    async def test_enqueue_immediate(self, audit_service):
        """Test immediate write bypassing buffer."""
        await audit_service.start()
        
        # Mock the database session
        with patch('app.services.audit_service.AsyncSessionLocal') as mock_session:
            mock_session.return_value.__aenter__.return_value = MagicMock()
            mock_session.return_value.__aenter__.return_value.commit = AsyncMock()
            
            await audit_service.enqueue_immediate(
                trade_id=1,
                event_type="TRADE_EXECUTED",
                event_data={"ticker": "AAPL"}
            )
            
            # Should not go through queue
            assert audit_service._queue.qsize() == 0
            assert audit_service._flushed == 1
        
        await audit_service.stop()

    @pytest.mark.asyncio
    async def test_metrics(self, audit_service):
        """Test metrics reporting."""
        await audit_service.start()
        
        # Enqueue some events
        for i in range(3):
            await audit_service.enqueue(
                trade_id=i,
                event_type="TRADE_EXECUTED",
                event_data={"ticker": "AAPL"}
            )
        
        metrics = audit_service.metrics
        
        assert metrics["queue_size"] == 3
        assert metrics["total_enqueued"] == 3
        assert metrics["total_flushed"] == 0
        assert metrics["total_flush_errors"] == 0
        
        await audit_service.stop()

    @pytest.mark.asyncio
    async def test_double_start_protection(self, audit_service):
        """Test that starting twice doesn't create duplicate tasks."""
        await audit_service.start()
        first_task = audit_service._flush_task
        
        await audit_service.start()
        second_task = audit_service._flush_task
        
        # Should be the same task
        assert first_task == second_task
        
        await audit_service.stop()

    @pytest.mark.asyncio
    async def test_requeue_and_dropped_metrics_and_dlq(self, audit_service):
        """Test requeue, dropped, and DLQ handling on queue overflow."""
        import os
        import tempfile
        
        # Override the DLQ directory for test isolation
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.dict(os.environ, {"AUDIT_DLQ_DIR": tmpdir}):
                await audit_service.start()
                
                # Fill queue and then trigger requeue drops
                with patch('app.services.audit_service.AsyncSessionLocal') as mock_session:
                    mock_session.return_value.__aenter__.return_value = MagicMock()
                    mock_session.return_value.__aenter__.return_value.commit = AsyncMock(
                        side_effect=Exception("Database error")
                    )
                    
                    # Fill the queue completely
                    for i in range(10):
                        await audit_service.enqueue(
                            trade_id=i,
                            event_type="TRADE_EXECUTED",
                            event_data={"ticker": "AAPL"}
                        )
                    
                    # Trigger manual flush to run _flush_batch and cause failure requeue
                    await audit_service._flush_batch()
                    
                    # Since the queue is full (size 10) and it tries to requeue items (batch size 3),
                    # they should be dropped and logged to DLQ.
                    metrics = audit_service.metrics
                    assert metrics["total_dropped"] > 0
                    
                    # Check if DLQ file was created and contains records
                    dlq_path = os.path.join(tmpdir, "audit_dlq.jsonl")
                    assert os.path.exists(dlq_path)
                    with open(dlq_path, "r") as f:
                        lines = f.readlines()
                        assert len(lines) > 0
                
                await audit_service.stop()
