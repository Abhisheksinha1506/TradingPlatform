"""
Request tracing middleware.

Uses the canonical trace_id_var from logging_config so trace IDs are
correctly injected into every log line emitted during the request.
"""

from __future__ import annotations

import uuid

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.logging_config import trace_id_var


class TracingMiddleware(BaseHTTPMiddleware):
    """Assign a UUID trace ID to each request and propagate it via ContextVar."""

    async def dispatch(self, request: Request, call_next):
        # Honour an upstream trace ID if provided (e.g. from an API gateway)
        trace_id = request.headers.get("X-Trace-Id") or str(uuid.uuid4())
        token = trace_id_var.set(trace_id)
        try:
            response = await call_next(request)
            response.headers["X-Trace-Id"] = trace_id
            return response
        finally:
            trace_id_var.reset(token)
