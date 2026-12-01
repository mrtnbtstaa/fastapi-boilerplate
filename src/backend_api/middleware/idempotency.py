import hashlib
import json
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.datastructures import Headers

from backend_api.core.config import settings
from backend_api.core.database import AsyncSessionLocal
from backend_api.models.idempotency import IdempotencyKey
from backend_api.utils.response import error

logger = logging.getLogger(__name__)

IDEMPOTENT_METHODS = {"POST", "PATCH", "PUT", "DELETE"}
IDEMPOTENCY_HEADER = "Idempotency-Key"
MAX_KEY_LENGTH = 255


class IdempotencyMiddleware:
    """ASGI middleware that replays stored responses for repeated mutations.

    Implemented as pure ASGI (not ``BaseHTTPMiddleware``) so the request's
    database transaction is guaranteed to be committed before the response is
    persisted here. Using a second connection earlier would deadlock SQLite.

    Requests are scoped by caller (Authorization), method, path and body so two
    users can never replay each other's responses.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if (
            scope["type"] != "http"
            or not settings.IDEMPOTENCY_ENABLED
            or scope["method"] not in IDEMPOTENT_METHODS
        ):
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        key = headers.get(IDEMPOTENCY_HEADER)
        if not key:
            await self.app(scope, receive, send)
            return

        if len(key) > MAX_KEY_LENGTH:
            await self._send_json(
                send,
                400,
                error(f"Idempotency-Key must be at most {MAX_KEY_LENGTH} characters"),
            )
            return

        # Buffer and replay the request body: the endpoint still needs to read it.
        messages: list[dict] = []
        body = bytearray()
        while True:
            message = await receive()
            messages.append(message)
            if message["type"] != "http.request":
                break
            body.extend(message.get("body", b""))
            if not message.get("more_body", False):
                break

        index = 0

        async def replay_receive():
            nonlocal index
            if index < len(messages):
                message = messages[index]
                index += 1
                return message
            return {"type": "http.disconnect"}

        authorization = headers.get("authorization", "")
        # Scope the stored key to the caller so one user can never occupy
        # another user's idempotency key namespace.
        storage_key = hashlib.sha256(f"{authorization}\n{key}".encode()).hexdigest()
        request_hash = hashlib.sha256(
            "\n".join(
                [
                    scope["method"],
                    scope["path"],
                    hashlib.sha256(authorization.encode()).hexdigest(),
                    body.decode(errors="ignore"),
                ]
            ).encode()
        ).hexdigest()

        existing = await self._lookup(storage_key)
        if existing is not None:
            if existing.request_hash != request_hash:
                await self._send_json(
                    send,
                    422,
                    error("Idempotency key reused with a different request"),
                )
                return
            logger.info("Idempotency replay for key=%s", key)
            await self._send_json(
                send,
                existing.response_status,
                raw_body=existing.response_body.encode(),
                extra_headers=[(b"idempotency-replayed", b"true")],
            )
            return

        status_code = 500
        response_body = bytearray()

        async def send_wrapper(message):
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
            elif message["type"] == "http.response.body":
                response_body.extend(message.get("body", b""))
            await send(message)

        await self.app(scope, replay_receive, send_wrapper)

        if 200 <= status_code < 300:
            await self._store(storage_key, request_hash, status_code, response_body)

    @staticmethod
    async def _send_json(
        send,
        status_code: int,
        payload: dict | None = None,
        *,
        raw_body: bytes | None = None,
        extra_headers: list[tuple[bytes, bytes]] | None = None,
    ) -> None:
        body = raw_body if raw_body is not None else json.dumps(payload or {}).encode()
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
        ]
        headers.extend(extra_headers or [])
        await send(
            {
                "type": "http.response.start",
                "status": status_code,
                "headers": headers,
            }
        )
        await send({"type": "http.response.body", "body": body})

    @staticmethod
    async def _lookup(key: str) -> IdempotencyKey | None:
        try:
            async with AsyncSessionLocal() as db:
                return (
                    await db.execute(select(IdempotencyKey).where(IdempotencyKey.key == key))
                ).scalar_one_or_none()
        except SQLAlchemyError:
            logger.warning("Idempotency lookup failed; continuing without replay", exc_info=True)
            return None

    @staticmethod
    async def _store(key: str, request_hash: str, status_code: int, body: bytes) -> None:
        try:
            async with AsyncSessionLocal() as db:
                db.add(
                    IdempotencyKey(
                        key=key,
                        request_hash=request_hash,
                        response_status=status_code,
                        response_body=body.decode(errors="ignore"),
                    )
                )
                await db.commit()
        except IntegrityError:
            # A concurrent request stored the same key first; that's fine.
            logger.info("Concurrent idempotent write for key=%s", key)
        except SQLAlchemyError:
            logger.warning("Failed to persist idempotency response", exc_info=True)
            return

        cutoff = datetime.now(UTC) - timedelta(hours=settings.IDEMPOTENCY_TTL_HOURS)
        try:
            async with AsyncSessionLocal() as db:
                await db.execute(delete(IdempotencyKey).where(IdempotencyKey.created_at < cutoff))
                await db.commit()
        except SQLAlchemyError:
            logger.warning("Idempotency cleanup failed", exc_info=True)
