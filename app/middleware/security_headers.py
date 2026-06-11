"""
Security headers middleware for production hardening.

Implements OWASP recommended security headers:
- Content-Security-Policy (CSP)
- X-Frame-Options (clickjacking protection)
- X-Content-Type-Options (MIME sniffing protection)
- X-XSS-Protection (XSS filter)
- Strict-Transport-Security (HSTS)
- Referrer-Policy
- Permissions-Policy
"""

from __future__ import annotations

import os
from typing import Literal

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """
    Add security headers to all HTTP responses.
    
    Headers can be configured via environment variables for flexibility.
    """

    def __init__(self, app, *, enabled: bool = True) -> None:
        super().__init__(app)
        self.enabled = enabled
        
        # Content Security Policy
        self.csp = os.getenv(
            "SECURITY_CSP",
            "default-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; "
            "font-src 'self'; connect-src 'self'; frame-ancestors 'none';"
        )
        
        # HSTS (HTTP Strict Transport Security)
        # Only enable in production with HTTPS
        self.hsts_enabled = os.getenv("SECURITY_HSTS_ENABLED", "false").lower() == "true"
        self.hsts_max_age = os.getenv("SECURITY_HSTS_MAX_AGE", "31536000")  # 1 year
        self.hsts_include_subdomains = os.getenv(
            "SECURITY_HSTS_INCLUDE_SUBDOMAINS", "true"
        ).lower() == "true"
        self.hsts_preload = os.getenv("SECURITY_HSTS_PRELOAD", "true").lower() == "true"
        
        # Frame options (clickjacking protection)
        self.frame_options = os.getenv("SECURITY_FRAME_OPTIONS", "DENY")
        
        # Content type options
        self.content_type_options = "nosniff"
        
        # XSS protection
        self.xss_protection = os.getenv("SECURITY_XSS_PROTECTION", "1; mode=block")
        
        # Referrer policy
        self.referrer_policy = os.getenv("SECURITY_REFERRER_POLICY", "strict-origin-when-cross-origin")
        
        # Permissions policy (formerly Feature Policy)
        self.permissions_policy = os.getenv(
            "SECURITY_PERMISSIONS_POLICY",
            "geolocation=(), microphone=(), camera=(), payment=(), usb=(), "
            "magnetometer=(), gyroscope=(), accelerometer=()"
        )

    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        
        if not self.enabled:
            return response
        
        # Content Security Policy
        response.headers["Content-Security-Policy"] = self.csp
        
        # X-Frame-Options (legacy but still supported)
        response.headers["X-Frame-Options"] = self.frame_options
        
        # X-Content-Type-Options
        response.headers["X-Content-Type-Options"] = self.content_type_options
        
        # X-XSS-Protection (legacy but still supported)
        response.headers["X-XSS-Protection"] = self.xss_protection
        
        # Referrer-Policy
        response.headers["Referrer-Policy"] = self.referrer_policy
        
        # Permissions-Policy
        response.headers["Permissions-Policy"] = self.permissions_policy
        
        # HSTS (only if enabled and using HTTPS)
        if self.hsts_enabled and request.url.scheme == "https":
            hsts_value = f"max-age={self.hsts_max_age}"
            if self.hsts_include_subdomains:
                hsts_value += "; includeSubDomains"
            if self.hsts_preload:
                hsts_value += "; preload"
            response.headers["Strict-Transport-Security"] = hsts_value
        
        # Remove server information
        response.headers.pop("Server", None)
        
        return response
