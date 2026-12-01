from datetime import datetime

from pydantic import BaseModel, ConfigDict

from backend_api.schemas.user import UserRead


class AccountRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    status: str
    created_at: datetime
    user: UserRead | None = None  # ← joined relation surfaces here
