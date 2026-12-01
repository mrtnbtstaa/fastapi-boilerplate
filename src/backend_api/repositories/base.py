from datetime import UTC, datetime
from typing import Any, ClassVar, Generic, TypeVar

from sqlalchemy import Select, and_, asc, desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute, selectinload

from backend_api.core.database import Base
from backend_api.utils.pagination import decode_cursor, encode_cursor

ModelT = TypeVar("ModelT", bound=Base)


class BaseRepository(Generic[ModelT]):
    """Generic async repository with filtering, search, sorting and pagination."""

    model: type[ModelT]
    soft_delete: bool = False

    filterable_fields: ClassVar[tuple[str, ...]] = ()
    searchable_fields: ClassVar[tuple[str, ...]] = ()
    sortable_fields: ClassVar[tuple[str, ...]] = ("id",)
    default_sort: ClassVar[str] = "id"
    cursor_field: ClassVar[str] = "id"

    # Relations to eager-load, e.g. ("user", "user.account").
    eager_load: ClassVar[tuple[str, ...]] = ()
    # Declarative joins: {"roles": "outer"}; enables dotted filters like "roles.name".
    joins: ClassVar[dict[str, str]] = {}

    def __init__(self, db: AsyncSession):
        self.db = db

    # ---------- helpers ----------
    def _resolve_column(self, path: str) -> InstrumentedAttribute:
        """Resolve "user.email" -> User.email, "id" -> Model.id."""
        model = self.model
        attr: InstrumentedAttribute | None = None
        for index, part in enumerate(path.split(".")):
            if not hasattr(model, part):
                raise ValueError(f"Unknown column path: {path!r}")
            attr = getattr(model, part)
            if index < len(path.split(".")) - 1:
                prop = getattr(attr, "property", None)
                mapper = getattr(prop, "mapper", None)
                if mapper is None:
                    raise ValueError(f"{path!r} is not a relationship path")
                model = mapper.class_
        assert attr is not None
        return attr

    def _apply_joins(self, stmt: Select) -> Select:
        for relation, join_type in self.joins.items():
            if not hasattr(self.model, relation):
                raise ValueError(f"Unknown relationship in joins: {relation!r}")
            rel_attr = getattr(self.model, relation)
            stmt = stmt.outerjoin(rel_attr) if join_type == "outer" else stmt.join(rel_attr)
        return stmt

    def _apply_eager_loads(self, stmt: Select) -> Select:
        for path in self.eager_load:
            parts = path.split(".")
            attr = getattr(self.model, parts[0], None)
            if attr is None:
                raise ValueError(f"Unknown eager_load relationship: {parts[0]!r}")
            option = selectinload(attr)
            current_model = attr.property.mapper.class_
            for part in parts[1:]:
                nested = getattr(current_model, part, None)
                if nested is None:
                    raise ValueError(f"Unknown eager_load relationship: {path!r}")
                option = option.selectinload(nested)
                current_model = nested.property.mapper.class_
            stmt = stmt.options(option)
        return stmt

    def _field_allowed(self, field: str) -> bool:
        if field in self.filterable_fields:
            return True
        return "." in field and field.split(".")[0] in self.joins

    def _apply_filters(self, stmt: Select, filters: dict[str, Any] | None) -> Select:
        for field, value in (filters or {}).items():
            if value is None or not self._field_allowed(field):
                continue
            stmt = stmt.where(self._resolve_column(field) == value)
        return stmt

    def _apply_search(self, stmt: Select, search: str | None) -> Select:
        if not search or not self.searchable_fields:
            return stmt
        pattern = f"%{search}%"
        fields = [
            field
            for field in self.searchable_fields
            if "." not in field or field.split(".")[0] in self.joins
        ]
        if not fields:
            return stmt
        clauses = [self._resolve_column(field).ilike(pattern) for field in fields]
        return stmt.where(or_(*clauses))

    def _sort_column(self, sort_by: str | None) -> InstrumentedAttribute:
        if sort_by and sort_by in self.sortable_fields:
            return self._resolve_column(sort_by)
        return self._resolve_column(self.default_sort)

    def _apply_sort(self, stmt: Select, sort_by: str | None, order: str) -> Select:
        direction = desc if order.lower() == "desc" else asc
        column = self._sort_column(sort_by)
        stmt = stmt.order_by(direction(column))
        # Stable ordering: pagination must never skip/duplicate rows.
        if (sort_by or self.default_sort) != "id":
            stmt = stmt.order_by(direction(self.model.id))
        return stmt

    def _apply_soft_delete_filter(self, stmt: Select) -> Select:
        if self.soft_delete and hasattr(self.model, "deleted_at"):
            stmt = stmt.where(self.model.deleted_at.is_(None))
        return stmt

    # ---------- CRUD ----------
    async def get_by_id(self, obj_id: int | str) -> ModelT | None:
        stmt = select(self.model).where(self.model.id == obj_id)
        stmt = self._apply_soft_delete_filter(stmt)
        stmt = self._apply_eager_loads(stmt)
        return (await self.db.execute(stmt)).unique().scalar_one_or_none()

    async def get_one(self, **kwargs) -> ModelT | None:
        stmt = select(self.model).filter_by(**kwargs)
        stmt = self._apply_soft_delete_filter(stmt)
        stmt = self._apply_eager_loads(stmt)
        return (await self.db.execute(stmt)).unique().scalar_one_or_none()

    async def create(self, **values) -> ModelT:
        obj = self.model(**values)
        self.db.add(obj)
        await self.db.flush()
        await self.db.refresh(obj)
        return obj

    async def update(self, obj: ModelT, **values) -> ModelT:
        for key, value in values.items():
            setattr(obj, key, value)
        self.db.add(obj)
        await self.db.flush()
        await self.db.refresh(obj)
        return obj

    async def delete(self, obj: ModelT) -> None:
        if self.soft_delete and hasattr(obj, "deleted_at"):
            obj.deleted_at = datetime.now(UTC)
            self.db.add(obj)
            await self.db.flush()
            return
        await self.db.delete(obj)
        await self.db.flush()

    # ---------- offset pagination ----------
    async def paginate_offset(
        self,
        *,
        page: int = 1,
        size: int = 20,
        filters: dict[str, Any] | None = None,
        search: str | None = None,
        sort_by: str | None = None,
        order: str = "desc",
    ) -> tuple[list[ModelT], int]:
        page = max(1, page)
        size = max(1, min(size, 100))

        base = select(self.model)
        base = self._apply_joins(base)
        base = self._apply_filters(base, filters)
        base = self._apply_search(base, search)
        base = self._apply_soft_delete_filter(base)
        if self.joins:
            # A join can multiply rows; count and return distinct entities.
            base = base.distinct()

        count_stmt = select(func.count()).select_from(base.order_by(None).subquery())
        total = (await self.db.execute(count_stmt)).scalar_one()

        stmt = self._apply_eager_loads(base)
        stmt = self._apply_sort(stmt, sort_by, order)
        stmt = stmt.offset((page - 1) * size).limit(size)
        items = (await self.db.execute(stmt)).unique().scalars().all()
        return list(items), int(total)

    # ---------- cursor pagination ----------
    @staticmethod
    def _coerce_cursor_value(column: InstrumentedAttribute, value: Any) -> Any:
        try:
            python_type = column.type.python_type
        except NotImplementedError:
            return value
        if python_type is datetime and isinstance(value, str):
            return datetime.fromisoformat(value)
        if python_type is bool and isinstance(value, str):
            return value.lower() in {"1", "true", "yes"}
        if python_type in (int, float) and isinstance(value, str):
            return python_type(value)
        return value

    async def paginate_cursor(
        self,
        *,
        cursor: str | None = None,
        size: int = 20,
        filters: dict[str, Any] | None = None,
        search: str | None = None,
        order: str = "desc",
    ) -> tuple[list[ModelT], str | None]:
        """Keyset pagination.

        ``cursor_field`` should be unique and stable (the primary key by
        default). Non-unique fields are supported via an ``id`` tiebreaker,
        but timestamp precision differences across databases can make tuple
        seeks unreliable; prefer the primary key.
        """
        size = max(1, min(size, 100))
        descending = order.lower() == "desc"

        stmt = select(self.model)
        stmt = self._apply_joins(stmt)
        stmt = self._apply_filters(stmt, filters)
        stmt = self._apply_search(stmt, search)
        stmt = self._apply_soft_delete_filter(stmt)
        if self.joins:
            stmt = stmt.distinct()

        cursor_col = self._resolve_column(self.cursor_field)
        tie_col = self.model.id
        use_tiebreaker = self.cursor_field != "id"

        if cursor:
            payload = decode_cursor(cursor)
            if self.cursor_field not in payload:
                raise ValueError("Cursor does not match the requested ordering")
            last_value = self._coerce_cursor_value(cursor_col, payload[self.cursor_field])
            if use_tiebreaker:
                if "id" not in payload:
                    raise ValueError("Cursor does not match the requested ordering")
                last_id = int(payload["id"])
                if descending:
                    stmt = stmt.where(
                        or_(
                            cursor_col < last_value,
                            and_(cursor_col == last_value, tie_col < last_id),
                        )
                    )
                else:
                    stmt = stmt.where(
                        or_(
                            cursor_col > last_value,
                            and_(cursor_col == last_value, tie_col > last_id),
                        )
                    )
            else:
                stmt = stmt.where(
                    cursor_col < last_value if descending else cursor_col > last_value
                )

        direction = desc if descending else asc
        stmt = stmt.order_by(direction(cursor_col))
        if use_tiebreaker:
            stmt = stmt.order_by(direction(tie_col))
        stmt = self._apply_eager_loads(stmt).limit(size + 1)

        rows = list((await self.db.execute(stmt)).unique().scalars().all())
        next_cursor = None
        if len(rows) > size:
            rows = rows[:size]
            last = rows[-1]
            payload = {self.cursor_field: getattr(last, self.cursor_field)}
            if use_tiebreaker:
                payload["id"] = last.id
            next_cursor = encode_cursor(payload)
        return rows, next_cursor
