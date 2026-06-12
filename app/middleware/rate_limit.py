"""
Token-bucket rate limiter middleware.

The original used a single global asyncio.Lock, serialising ALL requests
through one critical section – a severe throughput bottleneck.

This version uses per-IP locks so concurrent requests from different
clients don't block each other, with LRU eviction to prevent unbounded memory growth.
"""

from __future__ import annotations

import asyncio
import os
import time
from collections import OrderedDict

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Per-IP token-bucket rate limiter with per-IP locking and LRU eviction."""

    def __init__(self, app, rate: int = 100, per_seconds: int = 60, max_ips: int | None = None) -> None:
        super().__init__(app)
        self.rate = rate
        self.per_seconds = per_seconds
        self.max_ips = max_ips or int(os.getenv("RATE_LIMIT_MAX_IPS", "50000"))
        
        self._tokens: OrderedDict[str, float] = OrderedDict()
        self._last: OrderedDict[str, float] = OrderedDict()
        self._locks: OrderedDict[str, asyncio.Lock] = OrderedDict()

    async def dispatch(self, request: Request, call_next):
        client_ip: str = (
            request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            or (request.client.host if request.client else "anonymous")
        )

        # LRU maintenance and state initialization
        if client_ip not in self._locks:
            # Evict oldest if limit is exceeded
            if len(self._locks) >= self.max_ips:
                try:
                    # Pop oldest (first item in OrderedDict)
                    oldest_ip = next(iter(self._locks))
                    self._locks.pop(oldest_ip, None)
                    self._tokens.pop(oldest_ip, None)
                    self._last.pop(oldest_ip, None)
                except StopIteration:
                    pass
            
            self._locks[client_ip] = asyncio.Lock()
            self._tokens[client_ip] = float(self.rate)
            self._last[client_ip] = time.monotonic()
        else:
            # Move to end to mark as recently used
            self._locks.move_to_end(client_ip)
            if client_ip in self._tokens:
                self._tokens.move_to_end(client_ip)
            if client_ip in self._last:
                self._last.move_to_end(client_ip)

        lock = self._locks[client_ip]
        async with lock:
            now = time.monotonic()
            last_time = self._last.get(client_ip, now)
            elapsed = now - last_time
            # Refill tokens proportional to elapsed time
            refill = (elapsed / self.per_seconds) * self.rate
            current_tokens = self._tokens.get(client_ip, float(self.rate))
            new_tokens = min(float(self.rate), current_tokens + refill)
            
            self._tokens[client_ip] = new_tokens
            self._last[client_ip] = now

            if new_tokens < 1.0:
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Rate limit exceeded"},
                    headers={"Retry-After": str(self.per_seconds)},
                )
            self._tokens[client_ip] = new_tokens - 1.0

        return await call_next(request)
