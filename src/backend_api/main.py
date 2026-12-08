import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from backend_api.api.router import api_router
from backend_api.core.config import settings
from backend_api.core.database import engine
from backend_api.core.logging import setup_logging
from backend_api.core.redis import RedisClient
from backend_api.exceptions.handlers import register_exception_handlers
from backend_api.middleware.auth_rate_limit import AuthRateLimitMiddleware
from backend_api.middleware.idempotency import IdempotencyMiddleware
from backend_api.middleware.rate_limit import RateLimitMiddleware
from backend_api.middleware.request_id import RequestContextMiddleware
from backend_api.middleware.request_size_limit import RequestSizeLimitMiddleware
from backend_api.middleware.security_headers import SecurityHeadersMiddleware

setup_logging(settings.LOG_LEVEL.upper())
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting %s (%s)", settings.APP_NAME, settings.APP_ENV)
    yield
    await engine.dispose()
    await RedisClient.close()
    logger.info("Shutdown complete")


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        debug=settings.DEBUG,
        lifespan=lifespan,
        docs_url="/docs" if settings.DOCS_ENABLED else None,
        redoc_url="/redoc" if settings.DOCS_ENABLED else None,
        openapi_url="/openapi.json" if settings.DOCS_ENABLED else None,
    )

    # Middleware runs outermost-first, so the last one added wraps everything.
    app.add_middleware(IdempotencyMiddleware)
    app.add_middleware(
        RateLimitMiddleware,
        limit=settings.RATE_LIMIT_LIMIT,
        window=settings.RATE_LIMIT_WINDOW,
    )
    app.add_middleware(AuthRateLimitMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(
        RequestSizeLimitMiddleware,
        max_size=settings.MAX_REQUEST_BODY_SIZE,
    )
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=settings.TRUSTED_HOSTS,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        # Browsers reject "*" combined with credentials.
        allow_credentials="*" not in settings.CORS_ORIGINS,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )
    app.add_middleware(RequestContextMiddleware)

    register_exception_handlers(app)
    app.include_router(api_router, prefix=settings.API_V1_PREFIX)

    @app.get("/", include_in_schema=False)
    async def root():
        return {
            "name": settings.APP_NAME,
            "version": settings.APP_VERSION,
            "docs": "/docs" if settings.DOCS_ENABLED else None,
        }

    @app.get("/health", tags=["Health"])
    async def health():
        return {"status": "ok", "version": settings.APP_VERSION}

    @app.get("/health/ready", tags=["Health"])
    async def readiness(response: Response):
        checks: dict[str, str] = {}
        healthy = True

        try:
            async with engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
            checks["database"] = "ok"
        except Exception:
            logger.warning("Readiness check failed: database", exc_info=True)
            checks["database"] = "error"
            healthy = False

        try:
            await RedisClient.get_client().ping()
            checks["redis"] = "ok"
        except Exception:
            logger.warning("Readiness check failed: redis", exc_info=True)
            checks["redis"] = "error"
            healthy = False

        payload = {
            "status": "ready" if healthy else "degraded",
            "checks": checks,
        }
        if not healthy:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
            return JSONResponse(status_code=response.status_code, content=payload)
        return payload

    return app


app = create_app()
