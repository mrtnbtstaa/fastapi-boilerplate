from typing import Any, Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class APIResponse(BaseModel, Generic[T]):
    success: bool = True
    message: str = "OK"
    data: T | None = None
    meta: dict | None = None
    errors: Any | None = None


def success(data: Any = None, message: str = "OK", meta: dict | None = None) -> dict:
    return {"success": True, "message": message, "data": data, "meta": meta, "errors": None}


def error(message: str, errors: Any = None, meta: dict | None = None) -> dict:
    return {"success": False, "message": message, "data": None, "meta": meta, "errors": errors}
