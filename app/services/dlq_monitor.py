"""
DLQ Monitor – Background service to monitor and re-process dead-letter queue entries.

This service periodically checks the DLQ directory for audit events that failed
to be written to the database, attempts to re-process them, and removes successfully
re-processed entries from the DLQ files.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from typing import Final

from app.database import AsyncSessionLocal
from app.models.models import AuditLog

logger = logging.getLogger(__name__)

# Default configuration (can be overridden via constructor or environment)
DEFAULT_CHECK_INTERVAL: Final[float] = 300.0  # 5 minutes
DEFAULT_DLQ_DIR: Final[str] = "./logs"


class DLQMonitor:
    """
    Background service that monitors DLQ files and attempts to re-process failed audit events.
    
    Usage (FastAPI lifespan)::
    
        dlq_monitor = DLQMonitor()
        
        @asynccontextmanager
        async def lifespan(app):
            await dlq_monitor.start()
            yield
            await dlq_monitor.stop()
    """

    def __init__(
        self,
        check_interval: float = DEFAULT_CHECK_INTERVAL,
        dlq_dir: str | None = None,
    ) -> None:
        self._check_interval = check_interval
        self._dlq_dir = dlq_dir or os.getenv("AUDIT_DLQ_DIR", DEFAULT_DLQ_DIR)
        self._monitor_task: asyncio.Task | None = None
        self._running = False

        # Metrics
        self._entries_processed: int = 0
        self._reprocess_success: int = 0
        self._reprocess_failure: int = 0

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        """Start the background DLQ monitor. Call once at app startup."""
        if self._running:
            return
        self._running = True
        self._monitor_task = asyncio.create_task(
            self._monitor_loop(), name="dlq_monitor_loop"
        )
        logger.info(
            "dlq_monitor_started",
            extra={
                "check_interval": self._check_interval,
                "dlq_dir": self._dlq_dir,
            },
        )

    async def stop(self) -> None:
        """Stop the DLQ monitor. Call during app shutdown."""
        self._running = False
        if self._monitor_task:
            self._monitor_task.cancel()
            try:
                await self._monitor_task
            except asyncio.CancelledError:
                pass

        logger.info(
            "dlq_monitor_stopped",
            extra={
                "total_processed": self._entries_processed,
                "total_success": self._reprocess_success,
                "total_failure": self._reprocess_failure,
            },
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @property
    def metrics(self) -> dict:
        return {
            "entries_processed": self._entries_processed,
            "reprocess_success": self._reprocess_success,
            "reprocess_failure": self._reprocess_failure,
        }

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    async def _monitor_loop(self) -> None:
        """Periodically check and re-process DLQ entries."""
        while self._running:
            try:
                await self._process_dlq_files()
            except Exception:
                logger.exception("dlq_monitor_cycle_failed")
            
            await asyncio.sleep(self._check_interval)

    async def _process_dlq_files(self) -> None:
        """Process all DLQ files in the configured directory."""
        if not os.path.exists(self._dlq_dir):
            logger.debug("dlq_directory_not_found", extra={"dlq_dir": self._dlq_dir})
            return

        for filename in os.listdir(self._dlq_dir):
            if filename.startswith("audit_dlq") and filename.endswith(".jsonl"):
                filepath = os.path.join(self._dlq_dir, filename)
                await self._process_dlq_file(filepath)

    async def _process_dlq_file(self, filepath: str) -> None:
        """Process a single DLQ file, attempting to re-process each entry."""
        try:
            # Read all entries from the file
            entries_to_reprocess = []
            with open(filepath, "r") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            entry = json.loads(line)
                            entries_to_reprocess.append(entry)
                        except json.JSONDecodeError:
                            logger.warning(
                                "dlq_invalid_json",
                                extra={"filepath": filepath, "line": line[:100]}
                            )

            if not entries_to_reprocess:
                # Empty file, remove it
                os.remove(filepath)
                logger.info("dlq_empty_file_removed", extra={"filepath": filepath})
                return

            # Attempt to re-process each entry
            successful_entries = []
            for entry in entries_to_reprocess:
                try:
                    await self._reprocess_entry(entry)
                    successful_entries.append(entry)
                    self._reprocess_success += 1
                except Exception:
                    self._reprocess_failure += 1
                    logger.exception(
                        "dlq_reprocess_failed",
                        extra={"trade_id": entry.get("trade_id"), "event_type": entry.get("event_type")}
                    )

            self._entries_processed += len(entries_to_reprocess)

            # If all entries were successfully re-processed, remove the file
            if len(successful_entries) == len(entries_to_reprocess):
                os.remove(filepath)
                logger.info(
                    "dlq_file_processed_and_removed",
                    extra={"filepath": filepath, "entries_count": len(entries_to_reprocess)}
                )
            else:
                # Rewrite file with only failed entries
                failed_entries = [
                    e for e in entries_to_reprocess if e not in successful_entries
                ]
                with open(filepath, "w") as f:
                    for entry in failed_entries:
                        f.write(json.dumps(entry) + "\n")
                logger.info(
                    "dlq_file_partial_success",
                    extra={
                        "filepath": filepath,
                        "total": len(entries_to_reprocess),
                        "successful": len(successful_entries),
                        "failed": len(failed_entries),
                    },
                )

        except Exception:
            logger.exception("dlq_file_processing_failed", extra={"filepath": filepath})

    async def _reprocess_entry(self, entry: dict) -> None:
        """Attempt to write a single DLQ entry back to the database."""
        async with AsyncSessionLocal() as session:
            try:
                log = AuditLog(
                    trade_id=entry["trade_id"],
                    event_type=entry["event_type"],
                    event_data=entry.get("event_data", {}),
                    log_timestamp=datetime.fromisoformat(entry["log_timestamp"]) if entry.get("log_timestamp") else datetime.now(tz=timezone.utc),
                )
                session.add(log)
                await session.commit()
                logger.info(
                    "dlq_entry_reprocessed",
                    extra={"trade_id": entry["trade_id"], "event_type": entry["event_type"]},
                )
            except Exception:
                await session.rollback()
                raise


# ---------------------------------------------------------------------------
# Module-level singleton – can be started in main.py lifespan
# ---------------------------------------------------------------------------

dlq_monitor = DLQMonitor(
    check_interval=float(os.getenv("DLQ_CHECK_INTERVAL", "300")),
    dlq_dir=os.getenv("AUDIT_DLQ_DIR", DEFAULT_DLQ_DIR),
)
