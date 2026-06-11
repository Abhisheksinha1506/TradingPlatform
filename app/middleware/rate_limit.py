"""
Token-bucket rate limiter middleware.

The original used a single global asyncio.Lock, serialising ALL requests
through one critical section – a severe throughput bottleneck.

This version uses per-IP locks so concurrent requests from different
clients don't block each other.
"""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Per-IP token-bucket rate limiter with per-IP locking."""

    def __init__(self, app, rate: int = 100, per_seconds: int = 60) -> None:
        super().__init__(app)
        self.rate = rate
        self.per_seconds = per_seconds
        self._tokens: dict[str, float] = defaultdict(lambda: float(rate))
        self._last: dict[str, float] = defaultdict(time.monotonic)
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def dispatch(self, request: Request, call_next):
        client_ip: str = (
            request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            or (request.client.host if request.client else "anonymous")
        )

        async with self._locks[client_ip]:
            now = time.monotonic()
            elapsed = now - self._last[client_ip]
            # Refill tokens proportional to elapsed time
            refill = (elapsed / self.per_seconds) * self.rate
            self._tokens[client_ip] = min(
                float(self.rate),
                self._tokens[client_ip] + refill,
            )
            self._last[client_ip] = now

            if self._tokens[client_ip] < 1.0:
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Rate limit exceeded"},
                    headers={"Retry-After": str(self.per_seconds)},
                )
            self._tokens[client_ip] -= 1.0

        return await call_next(request)
