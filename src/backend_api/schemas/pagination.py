from typing import Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class OffsetPage(BaseModel, Generic[T]):
    items: list[T]
    page: int
    size: int
    total: int
    pages: int
    has_next: bool
    has_prev: bool


class CursorPage(BaseModel, Generic[T]):
    items: list[T]
    next_cursor: str | None
    size: int
    count: int
    has_next: bool
