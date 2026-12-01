from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, computed_field

from backend_api.schemas.role import RoleRead


class UserBase(BaseModel):
    email: EmailStr
    full_name: str | None = Field(default=None, max_length=255)


class UserCreate(UserBase):
    password: str = Field(min_length=8, max_length=128)


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    full_name: str | None = None
    is_active: bool
    is_verified: bool
    is_superuser: bool = False
    created_at: datetime
    roles: list[RoleRead] = Field(default_factory=list)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def permissions(self) -> list[str]:
        return sorted({perm for role in self.roles for perm in role.permissions})


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, max_length=255)
    is_active: bool | None = None
