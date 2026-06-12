"""
FastAPI application entry point.

Changes from original:
- Uses modern @asynccontextmanager lifespan instead of deprecated on_event hooks.
- AuditService is created once and stored on app.state (dependency-injectable).
- Middleware list uses explicit Middleware() wrappers for clarity.
- Graceful shutdown: audit buffer is drained before the DB engine is disposed.
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from prometheus_fastapi_instrumentator import Instrumentator
from starlette.middleware import Middleware

from app.core.logging_config import configure_logging
from app.middleware.rate_limit import RateLimitMiddleware
from app.middleware.security_headers import SecurityHeadersMiddleware
from app.middleware.tracing import TracingMiddleware
from app.routes import api, system
from app.services.audit_service import audit_service
from app.services.dlq_monitor import dlq_monitor

configure_logging()

RATE_LIMIT: int = int(os.getenv("RATE_LIMIT", "100"))
RATE_LIMIT_WINDOW: int = int(os.getenv("RATE_LIMIT_WINDOW", "60"))

# CORS Configuration
CORS_ORIGINS = os.getenv("CORS_ORIGINS", "*").split(",")
CORS_ALLOW_CREDENTIALS = os.getenv("CORS_ALLOW_CREDENTIALS", "false").lower() == "true"
CORS_ALLOW_METHODS = os.getenv("CORS_ALLOW_METHODS", "*").split(",")
CORS_ALLOW_HEADERS = os.getenv("CORS_ALLOW_HEADERS", "*").split(",")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Application lifespan context manager.
    
    Startup sequence:
    1. Initialize and start audit service for buffered audit log writes
    2. Ensure future partitions exist for audit_logs and market_data tables
    3. Start DLQ monitor to re-process failed audit events
    
    Shutdown sequence:
    1. Stop DLQ monitor (graceful shutdown of background task)
    2. Stop audit service (drains queue before shutdown)
    3. Dispose database engine (clean connection pool shutdown)
    """
    # ---- startup ----
    app.state.audit_service = audit_service
    await audit_service.start()
    
    # Ensure monthly partitions exist for current month + next 3 months
    # This prevents insert failures when crossing month boundaries
    from app.database import ensure_future_partitions
    await ensure_future_partitions()
    
    # Start DLQ monitor to re-process failed audit events from dead-letter queue
    # This runs as a background task and periodically checks for DLQ files
    app.state.dlq_monitor = dlq_monitor
    await dlq_monitor.start()

    yield

    # ---- shutdown ----
    await dlq_monitor.stop()
    await audit_service.stop()
    from app.database import engine
    await engine.dispose()


middleware = [
    Middleware(SecurityHeadersMiddleware, enabled=True),
    Middleware(RateLimitMiddleware, rate=RATE_LIMIT, per_seconds=RATE_LIMIT_WINDOW),
    Middleware(TracingMiddleware),
]

app = FastAPI(
    title="Async Portfolio Audit",
    version="2.0.0",
    description="High-performance async trading & compliance platform",
    lifespan=lifespan,
    middleware=middleware,
)

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=CORS_ALLOW_CREDENTIALS,
    allow_methods=CORS_ALLOW_METHODS,
    allow_headers=CORS_ALLOW_HEADERS,
)

# Configure Prometheus metrics
instrumentator = Instrumentator(
    should_group_status_codes=False,
    should_ignore_untemplated=True,
    should_group_untemplated=True,
    should_instrument_requests_inprogress=True,
    should_instrument_requests_duration=True,
    excluded_handlers=["/metrics"],
    env_var_name="METRICS_ENABLED",
    ininstrument_name="async_portfolio_audit",
)

instrumentator.instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)

app.include_router(api.router, prefix="/api")
app.include_router(system.router, prefix="/system")