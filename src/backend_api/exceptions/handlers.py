import logging
from collections.abc import Callable
from typing import Any, cast

from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend_api.core.config import settings
from backend_api.exceptions.http_exceptions import AppException
from backend_api.utils.response import error

logger = logging.getLogger(__name__)

ExceptionHandler = Callable[[Request, Exception], JSONResponse]


def _validation_errors(exc: RequestValidationError) -> list[dict[str, Any]]:
    """Drop non-serializable context objects from Pydantic error details."""
    cleaned = []
    for item in exc.errors():
        cleaned.append({key: value for key, value in item.items() if key not in {"ctx", "url"}})
    return jsonable_encoder(cleaned)


async def app_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    app_exc = cast(AppException, exc)
    headers = {"WWW-Authenticate": "Bearer"} if app_exc.status_code == 401 else None
    return JSONResponse(
        status_code=app_exc.status_code,
        content=error(
            app_exc.message,
            errors={"code": app_exc.code, "detail": app_exc.errors},
        ),
        headers=headers,
    )


async def http_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    http_exc = cast(StarletteHTTPException, exc)
    return JSONResponse(
        status_code=http_exc.status_code,
        content=error(str(http_exc.detail)),
        headers=getattr(http_exc, "headers", None),
    )


async def validation_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    validation_exc = cast(RequestValidationError, exc)
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=error("Validation failed", errors=_validation_errors(validation_exc)),
    )


async def integrity_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.warning("IntegrityError on %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=error("Database constraint violation"),
    )


async def sqlalchemy_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.error("Database error on %s %s", request.method, request.url.path, exc_info=exc)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content=error("Database error"),
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.error("Unhandled error on %s %s", request.method, request.url.path, exc_info=exc)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content=error("Internal server error"),
    )


_HANDLERS: dict[type[Exception], ExceptionHandler] = {
    AppException: app_exception_handler,
    RequestValidationError: validation_exception_handler,
    IntegrityError: integrity_exception_handler,
    SQLAlchemyError: sqlalchemy_exception_handler,
    StarletteHTTPException: http_exception_handler,
}


def register_exception_handlers(app: FastAPI) -> None:
    """Register all centralized exception handlers. Call once from create_app()."""
    for exc_cls, handler in _HANDLERS.items():
        app.add_exception_handler(exc_cls, handler)

    # Handlers are resolved most-specific-first, so this only catches unknowns.
    if not settings.DEBUG:
        app.add_exception_handler(Exception, unhandled_exception_handler)
