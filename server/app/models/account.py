from datetime import datetime, timezone

from pydantic import BaseModel, Field

from app.core.constants import Role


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
    username: str = Field(min_length=3, max_length=32, pattern=r"^[ A-Za-zА-Яа-я0-9_.-]+$")
    password: str = Field(min_length=8, max_length=128)
    role: Role = Role.USER           # OWNER через API запрещён в сервисе
    schedule_id: str | None = None
    group_id: str | None = None


class AccountUpdate(BaseModel):
    username: str | None = Field(default=None, min_length=3, max_length=32, pattern=r"^[ A-Za-zА-Яа-я0-9_.-]+$")
    role: Role | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)
    schedule_id: str | None = None
    group_id: str | None = None
    is_active: bool | None = None


class RenameRequest(BaseModel):
    username: str = Field(min_length=3, max_length=32, pattern=r"^[ A-Za-zА-Яа-я0-9_.-]+$")
