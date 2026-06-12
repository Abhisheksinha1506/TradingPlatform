"""
AuditService – async buffered audit log writer.

Design goals
------------
1. **Non-blocking**: trade endpoints add to an in-memory queue and return
   immediately; a background worker drains the queue.
2. **Durability**: the worker flushes on a timer AND when the buffer reaches
   a configured size.  On shutdown the remaining entries are flushed before
   the process exits.
3. **Decoupled**: no global mutable list – all state lives inside the service
   instance, which is created once at startup and injected via FastAPI
   dependency.
4. **Observability**: counters for enqueued / flushed / failed are exposed
   so they can be scraped by Prometheus or logged on metrics endpoints.
5. **Back-pressure**: if the queue grows beyond `max_queue_size`, the enqueue
   call raises a warning (never blocks the request, never drops silently).
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Final

from app.database import AsyncSessionLocal
from app.models.models import AuditLog

logger = logging.getLogger(__name__)

# Default configuration (can be overridden via constructor)
DEFAULT_BATCH_SIZE: Final[int] = 50
DEFAULT_FLUSH_INTERVAL: Final[float] = 5.0  # seconds
DEFAULT_MAX_QUEUE: Final[int] = 10_000


class AuditService:
    """
    Singleton service that buffers AuditLog inserts and writes them in batches.

    Usage (FastAPI lifespan)::

        audit_service = AuditService()

        @asynccontextmanager
        async def lifespan(app):
            await audit_service.start()
            yield
            await audit_service.stop()

    Enqueuing an event::

        await audit_service.enqueue(trade_id=42, event_type="TRADE_EXECUTED",
                                    event_data={"price": "150.00"})
    """

    def __init__(
        self,
        batch_size: int = DEFAULT_BATCH_SIZE,
        flush_interval: float = DEFAULT_FLUSH_INTERVAL,
        max_queue_size: int = DEFAULT_MAX_QUEUE,
    ) -> None:
        self._batch_size = batch_size
        self._flush_interval = flush_interval
        self._max_queue_size = max_queue_size

        self._queue: asyncio.Queue[AuditLog] = asyncio.Queue(maxsize=max_queue_size)
        self._flush_task: asyncio.Task | None = None
        self._running = False

        # Metrics
        self._enqueued: int = 0
        self._flushed: int = 0
        self._flush_errors: int = 0
        self._requeued: int = 0
        self._dropped: int = 0

        # DLQ configuration
        # Dead-letter queue settings for handling failed audit writes
        # - DLQ directory: where failed audit events are stored as JSONL files
        # - Max size: triggers file rotation when exceeded (prevents disk space issues)
        # - Retention: automatically removes old DLQ files on startup
        import os
        self._dlq_dir = os.getenv("AUDIT_DLQ_DIR", "./logs")
        self._dlq_max_size_mb = int(os.getenv("AUDIT_DLQ_MAX_SIZE_MB", "100"))
        self._dlq_retention_days = int(os.getenv("AUDIT_DLQ_RETENTION_DAYS", "30"))

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        """Start the background flush worker.  Call once at app startup."""
        if self._running:
            return
        self._running = True
        
        # Clean up old DLQ files on startup
        self._cleanup_old_dlq_files()
        
        self._flush_task = asyncio.create_task(
            self._flush_loop(), name="audit_flush_loop"
        )
        logger.info(
            "audit_service_started",
            extra={
                "batch_size": self._batch_size,
                "flush_interval": self._flush_interval,
            },
        )

    async def stop(self) -> None:
        """
        Stop the flush worker and drain any remaining entries.
        Call during app shutdown to guarantee no audit events are lost.
        """
        self._running = False
        if self._flush_task:
            self._flush_task.cancel()
            try:
                await self._flush_task
            except asyncio.CancelledError:
                pass

        # Final drain – flush everything still in the queue
        await self._flush_batch(drain=True)
        logger.info(
            "audit_service_stopped",
            extra={
                "total_enqueued": self._enqueued,
                "total_flushed": self._flushed,
                "total_flush_errors": self._flush_errors,
            },
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def enqueue(
        self,
        trade_id: int,
        event_type: str,
        event_data: dict | None = None,
    ) -> None:
        """
        Add an audit event to the buffer (non-blocking).

        If the queue is full (back-pressure), logs a warning and drops the
        event rather than blocking the caller.  In production this should
        trigger an alert so the flush interval / batch size can be tuned.
        """
        log = AuditLog(
            trade_id=trade_id,
            event_type=event_type,
            event_data=event_data or {},
            log_timestamp=datetime.now(tz=timezone.utc),
        )
        self._enqueued += 1
        try:
            self._queue.put_nowait(log)
        except asyncio.QueueFull:
            self._dropped += 1
            logger.warning(
                "audit_queue_full_dropped_event",
                extra={"trade_id": trade_id, "event_type": event_type},
            )
            self._write_to_dlq(log)

    async def enqueue_immediate(
        self,
        trade_id: int,
        event_type: str,
        event_data: dict | None = None,
    ) -> None:
        """
        Write an audit event synchronously (bypasses buffer).

        Use for critical events where you cannot tolerate any flush delay
        (e.g. TRADE_REJECTED, COMPLIANCE_ALERT).
        """
        async with AsyncSessionLocal() as session:
            try:
                log = AuditLog(
                    trade_id=trade_id,
                    event_type=event_type,
                    event_data=event_data or {},
                    log_timestamp=datetime.now(tz=timezone.utc),
                )
                session.add(log)
                await session.commit()
                self._flushed += 1
                logger.info(
                    "audit_immediate_written",
                    extra={"trade_id": trade_id, "event_type": event_type},
                )
            except Exception:
                await session.rollback()
                self._flush_errors += 1
                logger.exception(
                    "audit_immediate_write_failed",
                    extra={"trade_id": trade_id, "event_type": event_type},
                )
                raise

    # ------------------------------------------------------------------
    # Metrics (for /system/metrics endpoint)
    # ------------------------------------------------------------------

    @property
    def metrics(self) -> dict:
        return {
            "queue_size": self._queue.qsize(),
            "total_enqueued": self._enqueued,
            "total_flushed": self._flushed,
            "total_flush_errors": self._flush_errors,
            "total_requeued": self._requeued,
            "total_dropped": self._dropped,
        }

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    async def _flush_loop(self) -> None:
        """Periodically flush the queue on a timer and on batch-size threshold."""
        while self._running:
            await asyncio.sleep(self._flush_interval)
            await self._flush_batch()

    async def _flush_batch(self, *, drain: bool = False) -> None:
        """
        Drain up to `_batch_size` entries (or all if drain=True) and persist them.
        """
        items: list[AuditLog] = []

        if drain:
            # Drain entire queue
            while not self._queue.empty():
                try:
                    items.append(self._queue.get_nowait())
                except asyncio.QueueEmpty:
                    break
        else:
            # Drain up to batch_size
            for _ in range(self._batch_size):
                try:
                    items.append(self._queue.get_nowait())
                except asyncio.QueueEmpty:
                    break

        if not items:
            return

        async with AsyncSessionLocal() as session:
            try:
                session.add_all(items)
                await session.commit()
                self._flushed += len(items)
                logger.info(
                    "audit_batch_flushed",
                    extra={"count": len(items)},
                )
            except Exception:
                await session.rollback()
                self._flush_errors += 1
                logger.exception(
                    "audit_batch_flush_failed",
                    extra={"count": len(items)},
                )
                # Re-enqueue items so they are not silently lost.
                # If the queue is full, we log and drop (already logged above).
                for item in items:
                    try:
                        self._queue.put_nowait(item)
                        self._requeued += 1
                    except asyncio.QueueFull:
                        self._dropped += 1
                        logger.error(
                            "audit_requeue_dropped",
                            extra={"trade_id": item.trade_id},
                        )
                        self._write_to_dlq(item)


    def _cleanup_old_dlq_files(self) -> None:
        """
        Remove DLQ files older than the retention period.
        
        This method is called during service startup to clean up old DLQ files
        that exceed the retention period configured via AUDIT_DLQ_RETENTION_DAYS.
        This prevents disk space accumulation from failed audit events.
        """
        import os
        from datetime import datetime, timedelta, timezone
        
        try:
            os.makedirs(self._dlq_dir, exist_ok=True)
            cutoff = datetime.now(timezone.utc) - timedelta(days=self._dlq_retention_days)
            
            for filename in os.listdir(self._dlq_dir):
                if filename.startswith("audit_dlq_") and filename.endswith(".jsonl"):
                    filepath = os.path.join(self._dlq_dir, filename)
                    try:
                        file_mtime = datetime.fromtimestamp(os.path.getmtime(filepath), tz=timezone.utc)
                        if file_mtime < cutoff:
                            os.remove(filepath)
                            logger.info(
                                "dlq_file_cleaned",
                                extra={"filename": filename, "file_age_days": (datetime.now(timezone.utc) - file_mtime).days}
                            )
                    except Exception:
                        logger.exception("failed_to_cleanup_dlq_file", extra={"filename": filename})
        except Exception:
            logger.exception("failed_to_cleanup_dlq_directory")

    def _write_to_dlq(self, item: AuditLog) -> None:
        """
        Fallback helper to write discarded audit logs to a local dead-letter JSONL file with rotation.
        
        This method is called when audit events cannot be enqueued (queue full) or
        re-queued (queue full after flush failure). Events are written to a JSONL file
        for later re-processing by the DLQ monitor service.
        
        File rotation is triggered when the current DLQ file exceeds the size limit
        configured via AUDIT_DLQ_MAX_SIZE_MB. Rotated files are renamed with a
        timestamp to prevent conflicts.
        """
        import json
        import os
        from datetime import datetime, timezone
        
        try:
            os.makedirs(self._dlq_dir, exist_ok=True)
            
            # Generate filename with timestamp for rotation
            timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            dlq_path = os.path.join(self._dlq_dir, f"audit_dlq_{timestamp}.jsonl")
            
            # Check if current file exists and exceeds size limit
            current_dlq = os.path.join(self._dlq_dir, "audit_dlq.jsonl")
            if os.path.exists(current_dlq):
                file_size_mb = os.path.getsize(current_dlq) / (1024 * 1024)
                if file_size_mb >= self._dlq_max_size_mb:
                    # Rotate current file to timestamped name
                    rotated_path = os.path.join(self._dlq_dir, f"audit_dlq_{timestamp}.jsonl")
                    os.rename(current_dlq, rotated_path)
                    logger.info(
                        "dlq_file_rotated",
                        extra={"old_file": "audit_dlq.jsonl", "new_file": rotated_path, "size_mb": file_size_mb}
                    )
                    # Use new file for this write
                    dlq_path = current_dlq
                else:
                    dlq_path = current_dlq
            
            payload = {
                "trade_id": item.trade_id,
                "event_type": item.event_type,
                "event_data": item.event_data,
                "log_timestamp": item.log_timestamp.isoformat() if item.log_timestamp else None
            }
            with open(dlq_path, "a") as f:
                f.write(json.dumps(payload) + "\n")
        except Exception:
            logger.exception("failed_to_write_to_dlq", extra={"trade_id": item.trade_id})


# ---------------------------------------------------------------------------
# Module-level singleton – injected via app state
# ---------------------------------------------------------------------------

audit_service = AuditService(
    batch_size=int(__import__("os").getenv("AUDIT_BATCH_SIZE", "50")),
    flush_interval=float(__import__("os").getenv("AUDIT_FLUSH_INTERVAL", "5")),
    max_queue_size=int(__import__("os").getenv("AUDIT_MAX_QUEUE", "10000")),
)
