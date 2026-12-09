from datetime import date, datetime

from pydantic import BaseModel


class AttendanceRecord(BaseModel):
    user_id: str
    schedule_id: str
    group_id: str
    lesson_id: str
    date: date
    marked_at: datetime


class MarkRequest(BaseModel):
    lesson_id: str
