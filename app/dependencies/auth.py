import os
from fastapi import Depends, HTTPException, Header
from starlette.status import HTTP_401_UNAUTHORIZED

API_KEY_HEADER = "X-API-Key"

def get_api_key(x_api_key: str = Header(None, description="API key for protected endpoints")):
    expected_key = os.getenv("API_KEY")
    if expected_key is None:
        # If no key set, consider auth disabled (development)
        return
    if x_api_key != expected_key:
        raise HTTPException(
            status_code=HTTP_401_UNAUTHORIZED,
            detail="Invalid API key",
        )
    return x_api_key
