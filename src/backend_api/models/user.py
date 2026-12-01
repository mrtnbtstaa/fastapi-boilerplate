from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend_api.core.database import Base
from backend_api.models.mixins import SoftDeleteMixin
from backend_api.models.role import Role, user_roles


class User(Base, SoftDeleteMixin):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    full_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_superuser: Mapped[bool] = mapped_column(Boolean, default=False)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # RBAC relation (M2M)
    roles: Mapped[list["Role"]] = relationship(
        secondary=user_roles, lazy="selectin", back_populates="users"
    )

    @property
    def permissions(self) -> set[str]:
        """Flatten all permissions across this user's roles."""
        perms: set[str] = set()
        for role in self.roles:
            perms.update(rp.permission for rp in role.permissions)
        return perms
