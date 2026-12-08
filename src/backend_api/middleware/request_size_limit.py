import logging

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from backend_api.utils.response import error

logger = logging.getLogger(__name__)


class RequestSizeLimitMiddleware(BaseHTTPMiddleware):
    """Limit the maximum request body size."""

    def __init__(self, app, max_size: int = 1048576):  # 1 MB default
        super().__init__(app)
        self.max_size = max_size

    async def dispatch(self, request: Request, call_next):
        # Skip for health checks and docs
        if request.url.path in {"/health", "/health/ready", "/docs", "/redoc", "/openapi.json"}:
            return await call_next(request)

        content_length = request.headers.get("content-length")
        if content_length:
            try:
                length = int(content_length)
                if length > self.max_size:
                    msg = f"Request body too large. Maximum size is {self.max_size} bytes"
                    return JSONResponse(status_code=413, content=error(msg))
            except ValueError:
                pass

        # For streaming requests without content-length, we rely on Starlette's
        # internal limits which are configurable via server config (uvicorn --limit-request-body)
        return await call_next(request)