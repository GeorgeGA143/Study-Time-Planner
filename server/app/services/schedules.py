import asyncio
import shutil
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.core.constants import META_FILENAME, SCHEDULES_DIR
from app.models.schedule import Group, Schedule, ScheduleMeta
from app.services.errors import ConflictError, NotFoundError
from app.services.storage import (
    drop_lock,
    ensure_within,
    file_lock,
    read_json,
    safe_name,
    write_json,
    write_json_nolock,
)


def _dir(schedule_id: str) -> Path:
    return ensure_within(SCHEDULES_DIR, SCHEDULES_DIR / safe_name(schedule_id))


def _meta_path(schedule_id: str) -> Path:
    return _dir(schedule_id) / META_FILENAME


def _group_path(schedule_id: str, group_id: str) -> Path:
    return _dir(schedule_id) / "groups" / f"{safe_name(group_id)}.json"


def _lock(schedule_id: str):
    return file_lock(_dir(schedule_id))


def _lesson_signature(day_key: str, data: dict) -> tuple[str, str, str, str, str, str, str]:
    return (
        day_key,
        str(data.get("subject", "")),
        str(data.get("classroom") or ""),
        str(data.get("teacher") or ""),
        str(data.get("from_time", "")),
        str(data.get("to_time", "")),
        str(data.get("week_parity", "all")),
    )


def _stamp_lesson_versions(
    group: Group, existing_raw: dict | None, next_version: int
) -> None:
    prev_lessons: dict[str, tuple[tuple[str, ...], int]] = {}
    if isinstance(existing_raw, dict):
        fallback_version = int(existing_raw.get("version", 0))
        prev_days = existing_raw.get("days", {})
        if isinstance(prev_days, dict):
            for day_key, lessons in prev_days.items():
                if not isinstance(lessons, list):
                    continue
                for item in lessons:
                    if not isinstance(item, dict) or "id" not in item:
                        continue
                    prev_ver = int(item.get("version") or fallback_version)
                    prev_lessons[str(item["id"])] = (
                        _lesson_signature(str(day_key), item),
                        prev_ver,
                    )

    for day, lessons in group.days.items():
        day_key = day.value if hasattr(day, "value") else str(day)
        for lesson in lessons:
            sig = _lesson_signature(
                day_key,
                {
                    "subject": lesson.subject,
                    "classroom": lesson.classroom,
                    "teacher": lesson.teacher,
                    "from_time": lesson.from_time,
                    "to_time": lesson.to_time,
                    "week_parity": (
                        lesson.week_parity.value
                        if hasattr(lesson.week_parity, "value")
                        else str(lesson.week_parity)
                    ),
                },
            )
            prev = prev_lessons.get(lesson.id)
            if prev is not None and prev[0] == sig:
                lesson.version = prev[1]
            else:
                lesson.version = next_version


async def get_meta(schedule_id: str) -> ScheduleMeta:
    raw = await read_json(_meta_path(schedule_id))
    if raw is None:
        raise NotFoundError("Schedule not found")
    return ScheduleMeta(**raw)


async def list_metas() -> list[ScheduleMeta]:
    if not SCHEDULES_DIR.exists():
        return []
    ids = [p.name for p in SCHEDULES_DIR.iterdir() if p.is_dir()]
    metas: list[ScheduleMeta] = []
    for i in ids:
        try:
            metas.append(await get_meta(i))
        except (NotFoundError, ValueError):
            continue
    return metas


async def create_schedule(name: str, tz: str = "Europe/Moscow",
                          semester_start=None) -> ScheduleMeta:
    try:
        await asyncio.to_thread(ZoneInfo, tz)
    except (KeyError, ValueError, OSError):
        raise ValueError(f"Unknown timezone: {tz!r}")

    meta = ScheduleMeta(schedule_id=uuid4().hex, name=name,
                        timezone=tz, semester_start=semester_start)
    await write_json(_meta_path(meta.schedule_id), meta.model_dump(mode="json"))
    return meta


async def update_schedule(
    schedule_id: str,
    *,
    name: str | None = None,
    tz: str | None = None,
    semester_start=None,
) -> ScheduleMeta:
    """Update only schedule metadata while preserving its groups."""
    meta_path = _meta_path(schedule_id)
    async with _lock(schedule_id):
        raw = await read_json(meta_path)
        if raw is None:
            raise NotFoundError("Schedule not found")

        timezone = tz if tz is not None else raw.get("timezone", "Europe/Moscow")
        try:
            await asyncio.to_thread(ZoneInfo, timezone)
        except (KeyError, ValueError, OSError):
            raise ValueError(f"Unknown timezone: {timezone!r}")

        if name is not None:
            raw["name"] = name
        raw["timezone"] = timezone
        if semester_start is not None:
            raw["semester_start"] = semester_start.isoformat()
        raw["version"] = int(raw.get("version", 0)) + 1
        await write_json_nolock(meta_path, raw)
    return ScheduleMeta(**raw)


async def get_group(schedule_id: str, group_id: str) -> Group:
    raw = await read_json(_group_path(schedule_id, group_id))
    if raw is None:
        raise NotFoundError("Group not found")
    return Group(**raw)


async def get_schedule(schedule_id: str) -> Schedule:
    async with _lock(schedule_id):
        meta = await get_meta(schedule_id)
        groups = await asyncio.gather(*(get_group(schedule_id, g) for g in meta.group_ids))
    return Schedule(
        schedule_id=meta.schedule_id, name=meta.name,
        version=meta.version, groups=list(groups),
        timezone=meta.timezone, semester_start=meta.semester_start,
    )


async def save_group(
    schedule_id: str,
    group: Group,
    *,
    expected_version: int | None = None,
) -> Group:
    gpath = _group_path(schedule_id, group.id)  # валидация id до любого IO
    meta_path = _meta_path(schedule_id)

    async with _lock(schedule_id):
        raw = await read_json(meta_path)
        if raw is None:
            raise NotFoundError("Schedule not found")

        existing_raw = await read_json(gpath)
        if expected_version is not None:
            if existing_raw is None:
                if expected_version > 0:
                    raise ConflictError(
                        "Group was deleted on server",
                        payload={
                            "current_version": int(raw.get("version", 0)),
                            "current_group": None,
                            "deleted": True,
                        },
                    )
            else:
                current_version = int(existing_raw.get("version", 0))
                if expected_version != current_version:
                    raise ConflictError(
                        "Group version conflict",
                        payload={
                            "current_version": current_version,
                            "current_group": existing_raw,
                            "deleted": False,
                        },
                    )

        normalized_name = group.name.strip().casefold()
        if normalized_name:
            for other_id, other_name in raw.get("group_ids", {}).items():
                if (
                    other_id != group.id
                    and isinstance(other_name, str)
                    and other_name.strip().casefold() == normalized_name
                ):
                    raise ConflictError(
                        "Group with this name already exists",
                        payload={
                            "duplicate_name": True,
                            "existing_group_id": other_id,
                            "current_name": other_name,
                        },
                    )

        next_version = int(raw.get("version", 0)) + 1
        group.version = next_version
        if existing_raw is None or existing_raw.get("name") != group.name:
            group.name_version = next_version
        else:
            group.name_version = int(
                existing_raw.get("name_version") or existing_raw.get("version", 0)
            )
        _stamp_lesson_versions(group, existing_raw, next_version)
        await write_json_nolock(gpath, group.model_dump(mode="json"))
        raw["group_ids"][group.id] = group.name
        raw["version"] = next_version
        await write_json_nolock(meta_path, raw)
    return group


async def delete_group(
    schedule_id: str,
    group_id: str,
    *,
    expected_version: int | None = None,
) -> None:
    gpath = _group_path(schedule_id, group_id)
    meta_path = _meta_path(schedule_id)

    async with _lock(schedule_id):
        raw = await read_json(meta_path)
        if raw is None:
            raise NotFoundError("Schedule not found")
        if group_id not in raw.get("group_ids", {}):
            raise NotFoundError("Group not found")
        if expected_version is not None:
            existing_raw = await read_json(gpath)
            if existing_raw is not None:
                current_version = int(existing_raw.get("version", 0))
                if expected_version != current_version:
                    raise ConflictError(
                        "Group was modified on server",
                        payload={
                            "current_version": current_version,
                            "current_group": existing_raw,
                            "deleted": False,
                        },
                    )
        del raw["group_ids"][group_id]
        raw["version"] += 1
        await write_json_nolock(meta_path, raw)
        await asyncio.to_thread(gpath.unlink, missing_ok=True)


async def delete_schedule(schedule_id: str) -> None:
    d = _dir(schedule_id)
    if d.resolve() == SCHEDULES_DIR.resolve():
        raise ValueError("Invalid id")
    async with _lock(schedule_id):
        if not d.is_dir():
            raise NotFoundError("Schedule not found")
        await asyncio.to_thread(shutil.rmtree, d)
    await asyncio.to_thread((d.parent / f".{d.name}.lock").unlink, missing_ok=True)
    drop_lock(d)
