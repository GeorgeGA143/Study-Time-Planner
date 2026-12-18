from datetime import datetime, timezone
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints, field_validator

from app.core.constants import Role


Username = Annotated[str, StringConstraints(
    strip_whitespace=True, min_length=3, max_length=32, pattern=r"^[ A-Za-zА-Яа-яЁё0-9_.-]+$"
)]


class Account(BaseModel):
    """Как хранится в БД."""
    id: str
    username: str
    password_hash: str
    role: Role = Role.USER
    schedule_id: str | None = None
    group_id: str | None = None      # только для отметок
    is_active: bool = True
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class AccountPublic(BaseModel):
    id: str
    username: str
    role: Role
    schedule_id: str | None
    group_id: str | None
    is_active: bool


class AccountCreate(BaseModel):
    username: Username
    password: str = Field(min_length=8, max_length=128)
    role: Role = Role.USER           # OWNER через API запрещён в сервисе
    schedule_id: str | None = None
    group_id: str | None = None


class AccountUpdate(BaseModel):
    username: Username | None = None
    role: Role | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)
    schedule_id: str | None = None
    group_id: str | None = None
    is_active: bool | None = None

    @field_validator("username", "role", "is_active")
    @classmethod
    def reject_explicit_null(cls, value):
        if value is None:
            raise ValueError("Field cannot be null")
        return value


class RenameRequest(BaseModel):
    username: Username
