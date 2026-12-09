from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.core.settings import settings
from app.utility.other import get_day_index


def _get_current_time(now: datetime | None = None) -> datetime:
    """Helper to get the current time with the correct semester timezone."""
    if now is not None:
        return now

    tz_str = settings.semester_params.get("tz", "")
    if tz_str:
        try:
            return datetime.now(ZoneInfo(tz_str))
        except (KeyError, ValueError, OSError):
            pass
    return datetime.now()


def get_parity() -> bool:
    start_date = settings.semester_params["start"]
    target_date = _get_current_time().date()
    start_monday = start_date - timedelta(days=start_date.weekday())
    target_monday = target_date - timedelta(days=target_date.weekday())

    week_number = (target_monday - start_monday).days // 7 + 1

    return week_number % 2 == 0


def lesson_time_range(
    day_of_week: str,
    from_time: str,
    to_time: str,
    *,
    now: datetime | None = None,
) -> tuple[datetime, datetime]:
    """Return a lesson's start and end datetimes in the current week."""
    day_index = get_day_index(day_of_week)
    instant = _get_current_time(now)
    
    monday = instant.date() - timedelta(days=instant.weekday())
    lesson_date = monday + timedelta(days=day_index)

    from_hour, from_minute = map(int, from_time.split(":"))
    to_hour, to_minute = map(int, to_time.split(":"))

    # Сохраняем часовой пояс (tzinfo), если он присутствует в instant
    start = datetime.combine(lesson_date, time(from_hour, from_minute), tzinfo=instant.tzinfo)
    end = datetime.combine(lesson_date, time(to_hour, to_minute), tzinfo=instant.tzinfo)
    
    return start, end


def can_mark_lesson_now(
    day_of_week: str,
    from_time: str,
    to_time: str,
    *,
    now: datetime | None = None,
) -> bool:
    """A lesson can be marked from its start up to, but not including, its end."""
    instant = _get_current_time(now)
    
    # Проверка, что семестр уже начался
    semester_start = settings.semester_params.get("start")
    if semester_start and instant.date() < semester_start:
        return False

    try:
        day_index = get_day_index(day_of_week)
        start, end = lesson_time_range(
            day_of_week, from_time, to_time, now=instant
        )
    except (AttributeError, TypeError, ValueError):
        return False

    return instant.weekday() == day_index and start <= instant <= end