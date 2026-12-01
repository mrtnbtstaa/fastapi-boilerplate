from pydantic import BaseModel, ConfigDict, field_validator


class RoleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    permissions: list[str] = []

    @field_validator("permissions", mode="before")
    @classmethod
    def flatten_permissions(cls, value):
        """Accept either ``["users:read"]`` or ``[RolePermission(...)]``."""
        if not value:
            return []
        return [getattr(item, "permission", item) for item in value]
