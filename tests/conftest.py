import os
import tempfile
from pathlib import Path

# Environment must be configured before importing the application/settings.
_TMP_DIR = Path(tempfile.mkdtemp(prefix="fixflow-tests-"))
os.environ.update(
    {
        "APP_ENV": "test",
        "DEBUG": "true",
        "SECRET_KEY": "test-secret-key-that-is-long-enough-for-tests",
        "DATABASE_URL": f"sqlite+aiosqlite:///{_TMP_DIR.as_posix()}/test.db",
        "DATABASE_ECHO": "false",
        "REDIS_URL": "redis://localhost:6379/15",
        "RATE_LIMIT_ENABLED": "false",
        "AUTH_RATE_LIMIT_ENABLED": "false",
        "IDEMPOTENCY_ENABLED": "true",
        "BCRYPT_ROUNDS": "4",
        "SMTP_USER": "",
        "SMTP_PASSWORD": "",
        "CORS_ORIGINS": '["http://testserver"]',
        "TRUSTED_HOSTS": '["localhost", "127.0.0.1", "testserver"]',
        "JWT_AUDIENCE": "fixflow-api",
    }
)

import fnmatch  # noqa: E402
from typing import Any  # noqa: E402

import httpx  # noqa: E402
import pytest  # noqa: E402

from backend_api.core.database import AsyncSessionLocal, Base, engine  # noqa: E402
from backend_api.core.redis import get_cache  # noqa: E402
from backend_api.main import app  # noqa: E402


class FakeCache:
    """In-memory stand-in for Redis so tests never need a server."""

    def __init__(self) -> None:
        self.store: dict[str, Any] = {}

    async def get(self, key: str) -> Any | None:
        return self.store.get(key)

    async def set(self, key: str, value: Any, ttl: int = 300) -> None:
        self.store[key] = value

    async def delete(self, key: str) -> None:
        self.store.pop(key, None)

    async def delete_pattern(self, pattern: str) -> None:
        for key in [k for k in self.store if fnmatch.fnmatch(k, pattern)]:
            self.store.pop(key, None)

    async def exists(self, key: str) -> bool:
        return key in self.store


@pytest.fixture(autouse=True)
async def reset_database():
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    yield


@pytest.fixture
def cache() -> FakeCache:
    return FakeCache()


@pytest.fixture
async def db():
    async with AsyncSessionLocal() as session:
        yield session


@pytest.fixture
async def client(cache: FakeCache):
    app.dependency_overrides[get_cache] = lambda: cache
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac
    app.dependency_overrides.pop(get_cache, None)
