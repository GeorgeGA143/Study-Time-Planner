from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Optional

from app.utility.other import get_day_index

WEEK_PARITY = {"all", "odd", "even"}



@dataclass
class Schedule:
    id: str
    name: str
    version: int = 0
    synced_at: Optional[str] = None
    dirty: bool = False
    deleted: bool = False   


@dataclass
class Group:
    id: str
    schedule_id: str
    name: str
    has_week_parity: bool = False
    version: int = 0
    dirty: bool = False
    deleted: bool = False   


@dataclass
class Lesson:
    id: str
    group_id: str
    day_of_week: str
    from_time: str
    to_time: str
    subject: str
    classroom: Optional[str] = None
    teacher: Optional[str] = None
    week_parity: str = "all"
    server_id: Optional[str] = None
    base_version: int = 0
    marked: bool = False
    dirty: bool = False
    deleted: bool = False
    updated_at: Optional[str] = None

    def __post_init__(self):
        if get_day_index(self.day_of_week) == -1:
            raise ValueError(f"invalid day_of_week: {self.day_of_week!r}")
        if self.week_parity not in WEEK_PARITY:
            raise ValueError(f"invalid week_parity: {self.week_parity!r}")


class ServerRoles(StrEnum):
    USER = "user"
    ADMIN = "admin"
    OWNER = "owner"


@dataclass
class User:
    id: str
    username: str
    password: str
    role: ServerRoles
    schedule_id: str | None
    group_id: str | None
    is_active: bool
