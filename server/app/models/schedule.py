from datetime import date
from enum import Enum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

TimeStr = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]


class WeekParity(str, Enum):
    ALL = "all"
    ODD = "odd"
    EVEN = "even"


class Weekday(str, Enum):
    MONDAY = "monday"
    TUESDAY = "tuesday"
    WEDNESDAY = "wednesday"
    THURSDAY = "thursday"
    FRIDAY = "friday"
    SATURDAY = "saturday"
    SUNDAY = "sunday"


class Lesson(BaseModel):
    # extra="ignore": лишние поля клиента (например, marked) отбрасываются
    model_config = ConfigDict(extra="ignore")

    id: str
    subject: str
    classroom: str = ""
    teacher: str = ""
    from_time: TimeStr
    to_time: TimeStr
    week_parity: WeekParity = WeekParity.ALL
    version: int = 0


class Group(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    name: str
    has_week_parity: bool = False
    version: int = 0
    name_version: int = 0
    days: dict[Weekday, list[Lesson]] = Field(default_factory=dict)


class ScheduleMeta(BaseModel):
    """database/schedules/<id>/meta.json"""
    schedule_id: str
    name: str
    version: int = 0
    group_ids: dict[str, str] = Field(default_factory=dict)
    timezone: str = "Europe/Moscow"
    semester_start: date | None = None  # опорная дата для чётности недель


class Schedule(BaseModel):
    """Полное расписание, которое отдаём клиенту."""
    schedule_id: str
    name: str
    version: int = 0
    timezone: str
    semester_start: date | None = None
    groups: list[Group] = Field(default_factory=list)

