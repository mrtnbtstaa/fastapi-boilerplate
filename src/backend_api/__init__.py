def main() -> None:
    """Run the API with uvicorn (``backend-api`` console script)."""
    import uvicorn

    from backend_api.core.config import settings

    uvicorn.run(
        "backend_api.main:app",
        host=settings.HOST,
        port=settings.PORT,
        reload=settings.DEBUG,
        log_level=settings.LOG_LEVEL.lower(),
    )


__all__ = ["main"]
