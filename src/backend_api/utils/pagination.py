import base64
import binascii
import json
from typing import Any

from pydantic import BaseModel


class OffsetPageParams(BaseModel):
    page: int = 1
    size: int = 20

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.size


class CursorPageParams(BaseModel):
    cursor: str | None = None
    size: int = 20


def encode_cursor(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":"), default=str).encode()
    return base64.urlsafe_b64encode(raw).decode()


def decode_cursor(cursor: str) -> dict[str, Any]:
    """Decode an opaque cursor. Raises ``ValueError`` for malformed input."""
    try:
        raw = base64.urlsafe_b64decode(cursor.encode())
        payload = json.loads(raw)
    except (binascii.Error, ValueError, UnicodeDecodeError) as exc:
        raise ValueError("Invalid pagination cursor") from exc
    if not isinstance(payload, dict):
        raise ValueError("Invalid pagination cursor")
    return payload


def build_offset_meta(page: int, size: int, total: int) -> dict[str, Any]:
    pages = (total + size - 1) // size if size else 0
    return {
        "type": "offset",
        "page": page,
        "size": size,
        "total": total,
        "pages": pages,
        "has_next": page < pages,
        "has_prev": page > 1,
    }


def build_cursor_meta(next_cursor: str | None, size: int, count: int) -> dict[str, Any]:
    return {
        "type": "cursor",
        "size": size,
        "count": count,
        "next_cursor": next_cursor,
        "has_next": next_cursor is not None,
    }
