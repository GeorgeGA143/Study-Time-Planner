from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo  # на Windows: pip install tzdata

from app.core.constants import ATTENDANCE_DIR
from app.models.account import Account
from app.models.attendance import AttendanceRecord
from app.models.schedule import Weekday, WeekParity
from app.services import schedules
from app.services.errors import ConflictError, ForbiddenError, NotFoundError
from app.services.storage import read_json, safe_name, update_json

_DAYS = list(Weekday)  # monday..sunday, индекс = datetime.weekday()


def _file(schedule_id: str, day: date):
    return ATTENDANCE_DIR / safe_name(schedule_id) / f"{day.isoformat()}.json"


async def mark(acc: Account, lesson_id: str) -> AttendanceRecord:
    if not acc.schedule_id or not acc.group_id:
        raise ForbiddenError("No schedule/group assigned")

    meta = await schedules.get_meta(acc.schedule_id)
    group = await schedules.get_group(acc.schedule_id, acc.group_id)
    now = datetime.now(ZoneInfo(meta.timezone))
    today = now.date()

    if meta.semester_start and today < meta.semester_start:
        raise ForbiddenError("Semester has not started")

    lesson = next((l for l in group.days.get(_DAYS[now.weekday()], [])
                   if l.id == lesson_id), None)
    if lesson is None:
        raise NotFoundError("No such lesson today")

    if group.has_week_parity and lesson.week_parity != WeekParity.ALL \
            and meta.semester_start:
        first_monday = meta.semester_start - timedelta(days=meta.semester_start.weekday())
        week = (today - first_monday).days // 7
        current = WeekParity.ODD if week % 2 == 0 else WeekParity.EVEN
        if lesson.week_parity != current:
            raise NotFoundError("Lesson is not on this week")

    start, end = time.fromisoformat(lesson.from_time), time.fromisoformat(lesson.to_time)
    if not (start <= now.time().replace(tzinfo=None) <= end):
        raise ForbiddenError("Outside lesson time")

    rec = AttendanceRecord(user_id=acc.id, schedule_id=acc.schedule_id,
                           group_id=acc.group_id, lesson_id=lesson_id,
                           date=today, marked_at=now)

    def op(rows: list) -> None:
        if any(r["user_id"] == acc.id and r["lesson_id"] == lesson_id for r in rows):
            raise ConflictError("Already marked")
        rows.append(rec.model_dump(mode="json"))

    await update_json(_file(acc.schedule_id, today), op, [])
    return rec


async def get_marked_ids(acc: Account, day: date) -> list[str]:
    if not acc.schedule_id:
        return []
    rows = await read_json(_file(acc.schedule_id, day), [])
    return [r["lesson_id"] for r in rows if r["user_id"] == acc.id]


async def get_day_records(schedule_id: str, day: date) -> list[AttendanceRecord]:
    """Для админов: все отметки расписания за день."""
    return [AttendanceRecord(**r) for r in await read_json(_file(schedule_id, day), [])]