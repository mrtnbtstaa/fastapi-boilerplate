import logging

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from backend_api.core.config import settings

logger = logging.getLogger(__name__)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Add security headers to all responses.

    Headers added:
    - X-Content-Type-Options: nosniff
    - X-Frame-Options: DENY (or SAMEORIGIN if configured)
    - Referrer-Policy: strict-origin-when-cross-origin
    - Permissions-Policy: restrictive default
    - Strict-Transport-Security: max-age=31536000; includeSubDomains (HTTPS only)
    - Content-Security-Policy: restrictive default for API
    """

    def __init__(self, app):
        super().__init__(app)
        self.hsts_enabled = not settings.DEBUG  # Only enable HSTS in production
        self.csp_policy = self._build_csp_policy()

    def _build_csp_policy(self) -> str:
        """Build a restrictive CSP for API endpoints."""
        # For API-only responses, we don't need inline scripts/styles
        # This policy allows the API to be embedded in same-origin pages
        return (
            "default-src 'none'; "
            "frame-ancestors 'none'; "
            "base-uri 'none'; "
            "form-action 'none'"
        )

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)

        # X-Content-Type-Options: Prevent MIME type sniffing
        response.headers["X-Content-Type-Options"] = "nosniff"

        # X-Frame-Options: Prevent clickjacking
        response.headers["X-Frame-Options"] = "DENY"

        # Referrer-Policy: Control referrer information
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"

        # Permissions-Policy: Restrict browser features
        response.headers["Permissions-Policy"] = (
            "accelerometer=(), camera=(), geolocation=(), gyroscope=(), "
            "magnetometer=(), microphone=(), payment=(), usb=()"
        )

        # Strict-Transport-Security: Enforce HTTPS (only in production)
        if self.hsts_enabled:
            # 1 year, include subdomains, preload-ready
            response.headers["Strict-Transport-Security"] = (
                "max-age=31536000; includeSubDomains; preload"
            )

        # Content-Security-Policy: Restrict resource loading
        # Only apply to HTML responses; APIs return JSON
        content_type = response.headers.get("content-type", "")
        if "text/html" in content_type:
            response.headers["Content-Security-Policy"] = self.csp_policy

        # Cache-Control for sensitive endpoints
        # Don't cache authentication responses
        if request.url.path.startswith("/api/v1/auth/"):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"

        return response