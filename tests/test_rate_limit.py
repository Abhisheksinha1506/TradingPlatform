"""
Unit tests for the RateLimitMiddleware.
"""

import asyncio
import time
import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient
from app.middleware.rate_limit import RateLimitMiddleware


def test_rate_limiter_eviction():
    """Test that RateLimitMiddleware evicts oldest IP state when max_ips limit is reached."""
    app = FastAPI()
    
    # Configure with rate=1, per_seconds=60, max_ips=2
    app.add_middleware(RateLimitMiddleware, rate=1, per_seconds=60, max_ips=2)
    
    @app.get("/")
    def read_root():
        return {"status": "ok"}
        
    client = TestClient(app)
    
    # 1. IP 1 makes 1st request -> success (tokens left: 0)
    response = client.get("/", headers={"X-Forwarded-For": "1.1.1.1"})
    assert response.status_code == 200
    
    # IP 1 makes 2nd request -> 429 Rate limit exceeded
    response = client.get("/", headers={"X-Forwarded-For": "1.1.1.1"})
    assert response.status_code == 429
    
    # 2. IP 2 makes request -> success (tokens left: 0)
    response = client.get("/", headers={"X-Forwarded-For": "2.2.2.2"})
    assert response.status_code == 200
    
    # IP 2 makes 2nd request -> 429 Rate limit exceeded
    response = client.get("/", headers={"X-Forwarded-For": "2.2.2.2"})
    assert response.status_code == 429
    
    # At this point, the rate limiter cache contains: ["1.1.1.1", "2.2.2.2"]
    
    # 3. IP 3 makes request -> success. This forces eviction of the oldest (IP 1).
    response = client.get("/", headers={"X-Forwarded-For": "3.3.3.3"})
    assert response.status_code == 200
    
    # Now, cache contains: ["2.2.2.2", "3.3.3.3"] (IP 1 has been evicted).
    
    # 4. IP 1 makes a request again -> should be treated as a new IP and succeed (since it was evicted)!
    response = client.get("/", headers={"X-Forwarded-For": "1.1.1.1"})
    assert response.status_code == 200
