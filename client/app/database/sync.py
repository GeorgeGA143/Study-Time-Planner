import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from app.core.constants import ALWAYS_EDITABLE
from app.database.dataclasses import WEEK_PARITY
from app.utility.other import get_day_index


@dataclass
class SyncConflict:
    entity_type: str
    entity_id: str
    name: str
    server_payload: dict[str, Any]
    schedule_id: str = ""
    group_id: str = ""
    local_payload: dict[str, Any] | None = None
    kind: str = "edit_vs_edit"


@dataclass
class SyncResult:
    schedule_id: str
    groups_applied: int
    lessons_applied: int
    conflicts: list[SyncConflict]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _local_id(kind: str, value: Any) -> str:
    value = str(value)
    prefix = f"local-{kind}:"
    return value if value.startswith(prefix) else prefix + value


@contextmanager
def _savepoint(conn: sqlite3.Connection, name: str) -> Iterator[None]:
    conn.execute(f"SAVEPOINT {name}")
    try:
        yield
    except Exception:
        conn.execute(f"ROLLBACK TO SAVEPOINT {name}")
        conn.execute(f"RELEASE SAVEPOINT {name}")
        raise
    else:
        conn.execute(f"RELEASE SAVEPOINT {name}")


def _lesson_row_payload(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "server_id": row["server_id"],
        "day_of_week": row["day_of_week"],
        "week_parity": row["week_parity"],
        "subject": row["subject"],
        "classroom": row["classroom"] or "",
        "from_time": row["from_time"],
        "to_time": row["to_time"],
        "teacher": row["teacher"] or "",
        "deleted": bool(row["deleted"]),
    }


def _add_conflict(
    conflicts: list[SyncConflict],
    entity_type: str,
    entity_id: str,
    name: str,
    server_payload: dict[str, Any],
    *,
    schedule_id: str = "",
    group_id: str = "",
    local_payload: dict[str, Any] | None = None,
    kind: str = "edit_vs_edit",
) -> None:
    if any(
        conflict.entity_type == entity_type
        and conflict.entity_id == entity_id
        for conflict in conflicts
    ):
        return
    conflicts.append(SyncConflict(
        entity_type=entity_type,
        entity_id=entity_id,
        name=name,
        server_payload=server_payload,
        schedule_id=schedule_id,
        group_id=group_id,
        local_payload=local_payload,
        kind=kind,
    ))


def _has_dirty_schedule_data(conn: sqlite3.Connection, schedule_id: str) -> bool:
    row = conn.execute(
        """SELECT 1
           FROM schedules s
           LEFT JOIN groups g ON g.schedule_id=s.id
           LEFT JOIN lessons l ON l.group_id=g.id
           WHERE s.id=? AND (s.dirty=1 OR g.dirty=1 OR l.dirty=1)
           LIMIT 1""",
        (schedule_id,),
    ).fetchone()
    return row is not None


def _has_dirty_group_data(conn: sqlite3.Connection, group_id: str) -> bool:
    row = conn.execute(
        """SELECT 1 FROM groups g
           LEFT JOIN lessons l ON l.group_id=g.id
           WHERE g.id=? AND (g.dirty=1 OR l.dirty=1)
           LIMIT 1""",
        (group_id,),
    ).fetchone()
    return row is not None


def _find_lesson(
    conn: sqlite3.Connection, lesson_id: str, server_id: str
) -> sqlite3.Row | None:
    return conn.execute(
        """SELECT * FROM lessons
           WHERE id=? OR server_id=?
           ORDER BY CASE WHEN id=? THEN 0 ELSE 1 END
           LIMIT 1""",
        (lesson_id, server_id, lesson_id),
    ).fetchone()


def _available_local_id(
    conn: sqlite3.Connection, kind: str, value: str
) -> str:
    table = "groups" if kind == "group" else "lessons"
    candidate = _local_id(kind, value)
    while conn.execute(
        f"SELECT 1 FROM {table} WHERE id=?", (candidate,)
    ).fetchone():
        candidate += ":offline"
    return candidate


def _detach_local_group_collision(
    conn: sqlite3.Connection, group_id: str
) -> None:
    group = conn.execute(
        "SELECT * FROM groups WHERE id=?", (group_id,)
    ).fetchone()
    if group is None or group["schedule_id"] != ALWAYS_EDITABLE:
        return

    local_id = _available_local_id(conn, "group", group_id)
    conn.execute(
        """INSERT INTO groups
           (id, schedule_id, name, has_week_parity, version, dirty, deleted)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (local_id, group["schedule_id"], group["name"],
         group["has_week_parity"], group["version"],
         group["dirty"], group["deleted"]),
    )
    conn.execute(
        "UPDATE lessons SET group_id=? WHERE group_id=?",
        (local_id, group_id),
    )
    conn.execute("DELETE FROM groups WHERE id=?", (group_id,))


def _detach_local_lesson_collision(
    conn: sqlite3.Connection, lesson_id: str, server_id: str
) -> None:
    lesson = _find_lesson(conn, lesson_id, server_id)
    if lesson is None:
        return
    group = conn.execute(
        "SELECT schedule_id FROM groups WHERE id=?", (lesson["group_id"],)
    ).fetchone()
    if group is None or group["schedule_id"] != ALWAYS_EDITABLE:
        return

    local_id = _available_local_id(conn, "lesson", str(lesson["id"]))
    conn.execute(
        "UPDATE lessons SET id=?, server_id=NULL WHERE id=?",
        (local_id, lesson["id"]),
    )


def _lesson_matches_server(row: sqlite3.Row, values: dict[str, Any]) -> bool:
    text_fields = ("classroom", "teacher")
    for field, value in values.items():
        current = row[field]
        if field in text_fields:
            if (current or "") != (value or ""):
                return False
        elif current != value:
            return False
    return not bool(row["deleted"])


def _mark_schedule_deleted(conn: sqlite3.Connection, schedule_id: str) -> None:
    conn.execute(
        "UPDATE schedules SET deleted=1, dirty=0, synced_at=? WHERE id=?",
        (_now_iso(), schedule_id),
    )
    conn.execute(
        """UPDATE groups SET deleted=1, dirty=0
           WHERE schedule_id=?""",
        (schedule_id,),
    )
    conn.execute(
        """UPDATE lessons SET deleted=1, dirty=0
           WHERE group_id IN (SELECT id FROM groups WHERE schedule_id=?)""",
        (schedule_id,),
    )


def apply_schedule_json(
    conn: sqlite3.Connection,
    payload: dict[str, Any],
    *,
    full_snapshot: bool = True,
    prune_missing_groups: bool | None = None,
) -> SyncResult:
    if not isinstance(payload, dict):
        raise TypeError("ожидался JSON-объект расписания")
    if "schedule_id" not in payload:
        raise ValueError("у расписания отсутствует schedule_id")

    conn.row_factory = sqlite3.Row
    schedule_id = str(payload["schedule_id"])
    if schedule_id == ALWAYS_EDITABLE:
        raise ValueError("локальное расписание нужно загружать из JSON отдельно")
    schedule_name = str(payload.get("name", ""))
    schedule_version = int(payload.get("version", 0))
    conflicts: list[SyncConflict] = []
    groups_applied = 0
    lessons_applied = 0

    with _savepoint(conn, "apply_schedule_json"):
        schedule = conn.execute(
            "SELECT * FROM schedules WHERE id=?", (schedule_id,)
        ).fetchone()
        incoming_schedule_deleted = bool(payload.get("deleted", False))

        if incoming_schedule_deleted:
            if schedule is not None and _has_dirty_schedule_data(conn, schedule_id):
                _add_conflict(
                    conflicts, "schedule", schedule_id, schedule_name,
                    {"schedule_id": schedule_id, "deleted": True,
                       "version": schedule_version},
                )
            if schedule is not None:
                _mark_schedule_deleted(conn, schedule_id)
            return SyncResult(schedule_id, 0, 0, conflicts)

        if schedule is None:
            conn.execute(
                """INSERT INTO schedules
                   (id, name, version, synced_at, dirty, deleted)
                   VALUES (?, ?, ?, ?, 0, 0)""",
                (schedule_id, schedule_name, schedule_version, _now_iso()),
            )
        elif schedule["dirty"] and schedule["name"] != schedule_name:
            _add_conflict(
                conflicts, "schedule", schedule_id, schedule["name"],
                {"schedule_id": schedule_id, "name": schedule_name,
                   "version": schedule_version},
            )
            conn.execute(
                """UPDATE schedules
                   SET name=?, version=?, synced_at=?, dirty=0, deleted=0
                   WHERE id=?""",
                (schedule_name, schedule_version, _now_iso(), schedule_id),
            )
        else:
            conn.execute(
                """UPDATE schedules
                   SET name=?, version=?, synced_at=?, dirty=0, deleted=0
                   WHERE id=?""",
                (schedule_name, schedule_version, _now_iso(), schedule_id),
            )

        group_payloads = payload.get("groups", [])
        if not isinstance(group_payloads, list):
            raise TypeError("поле groups должно быть списком")

        seen_group_ids: set[str] = set()
        for group_payload in group_payloads:
            if not isinstance(group_payload, dict) or "id" not in group_payload:
                raise TypeError("каждая группа должна быть объектом с полем id")

            group_id = str(group_payload["id"])
            group_name = str(group_payload.get("name", ""))
            group_version = int(group_payload.get("version", 0))
            group_deleted = bool(group_payload.get("deleted", False))
            seen_group_ids.add(group_id)
            _detach_local_group_collision(conn, group_id)
            group = conn.execute(
                "SELECT * FROM groups WHERE id=?", (group_id,)
            ).fetchone()

            if group_deleted:
                if group is not None and _has_dirty_group_data(conn, group_id):
                    _add_conflict(
                        conflicts, "group", group_id,
                        group["name"],
                        {"id": group_id, "name": group_name,
                           "deleted": True, "version": group_version},
                    )
                if group is not None:
                    conn.execute(
                        "UPDATE groups SET deleted=1, dirty=0, version=? WHERE id=?",
                        (group_version, group_id),
                    )
                    conn.execute(
                        """UPDATE lessons SET deleted=1, dirty=0
                           WHERE group_id=?""",
                        (group_id,),
                    )
                continue

            has_week_parity = int(bool(group_payload.get("has_week_parity", False)))
            if group is None:
                conn.execute(
                    """INSERT INTO groups
                       (id, schedule_id, name, has_week_parity, version,
                        dirty, deleted)
                       VALUES (?, ?, ?, ?, ?, 0, 0)""",
                    (group_id, schedule_id, group_name, has_week_parity,
                     group_version),
                )
            elif group["dirty"]:
                group_matches = (
                    group["name"] == group_name
                    and bool(group["has_week_parity"]) == bool(has_week_parity)
                    and not bool(group["deleted"])
                )
                if group_matches:
                    conn.execute(
                        """UPDATE groups SET version=?, dirty=0, deleted=0
                           WHERE id=?""",
                        (group_version, group_id),
                    )
                else:
                    _add_conflict(
                        conflicts, "group", group_id, group["name"],
                        {"id": group_id, "name": group_name,
                           "has_week_parity": bool(has_week_parity),
                           "version": group_version},
                    )
                conn.execute(
                    """UPDATE groups
                       SET schedule_id=?, name=?, has_week_parity=?,
                           version=?, dirty=0, deleted=0
                       WHERE id=?""",
                    (schedule_id, group_name, has_week_parity,
                     group_version, group_id),
                )
            else:
                conn.execute(
                    """UPDATE groups
                       SET schedule_id=?, name=?, has_week_parity=?,
                           version=?, dirty=0, deleted=0
                       WHERE id=?""",
                    (schedule_id, group_name, has_week_parity,
                     group_version, group_id),
                )
            groups_applied += 1

            days = group_payload.get("days", {})
            if not isinstance(days, dict):
                raise TypeError("поле days должно быть объектом")
            seen_lesson_ids: set[str] = set()

            for day, day_lessons in days.items():
                if get_day_index(day) == -1 or not isinstance(day_lessons, list):
                    raise ValueError(f"некорректный список занятий для дня {day!r}")

                for lesson_payload in day_lessons:
                    if not isinstance(lesson_payload, dict) or "id" not in lesson_payload:
                        raise TypeError("каждое занятие должно быть объектом с полем id")

                    lesson_id = str(lesson_payload["id"])
                    server_id = str(lesson_payload.get("server_id") or lesson_id)
                    lesson_version = int(
                        lesson_payload.get("version", group_version)
                    )
                    lesson_deleted = bool(lesson_payload.get("deleted", False))
                    _detach_local_lesson_collision(conn, lesson_id, server_id)
                    lesson = _find_lesson(conn, lesson_id, server_id)
                    local_id = str(lesson["id"]) if lesson is not None else lesson_id
                    seen_lesson_ids.add(local_id)

                    if lesson_deleted:
                        if lesson is not None and lesson["dirty"] and not lesson["deleted"]:
                            _add_conflict(
                                conflicts, "lesson", local_id,
                                lesson["subject"],
                                {"id": lesson_id, "server_id": server_id,
                                   "deleted": True, "version": lesson_version,
                                   "group_name": group_name},
                            )
                        if lesson is not None:
                            conn.execute(
                                """UPDATE lessons
                                   SET server_id=?, base_version=?,
                                       dirty=0, deleted=1, updated_at=?
                                   WHERE id=?""",
                                (server_id, lesson_version, _now_iso(), local_id),
                            )
                        continue

                    subject = str(lesson_payload["subject"])
                    from_time = str(lesson_payload["from_time"])
                    to_time = str(lesson_payload["to_time"])
                    classroom = lesson_payload.get("classroom")
                    teacher = lesson_payload.get("teacher")
                    week_parity = str(lesson_payload.get("week_parity", "all"))
                    if week_parity not in WEEK_PARITY:
                        raise ValueError(f"некорректная чётность недели: {week_parity!r}")

                    server_values = {
                        "group_id": group_id,
                        "day_of_week": day,
                        "week_parity": week_parity,
                        "subject": subject,
                        "classroom": classroom,
                        "from_time": from_time,
                        "to_time": to_time,
                        "teacher": teacher,
                    }

                    if lesson is not None and lesson["dirty"]:
                        local_matches = _lesson_matches_server(lesson, server_values)
                        if not local_matches:
                            _add_conflict(
                                conflicts, "lesson", local_id,
                                lesson["subject"],
                                {**lesson_payload, "group_name": group_name},
                            )
                    if lesson is None:
                        conn.execute(
                            """INSERT INTO lessons
                               (id, server_id, group_id, day_of_week, week_parity,
                                subject, classroom, from_time, to_time, teacher,
                                base_version, marked, dirty, deleted, updated_at)
                               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 0, ?)""",
                            (lesson_id, server_id, group_id, day, week_parity,
                             subject, classroom, from_time, to_time, teacher,
                             lesson_version,
                             _now_iso()),
                        )
                    else:
                        conn.execute(
                            """UPDATE lessons SET
                               server_id=?, group_id=?, day_of_week=?,
                               week_parity=?, subject=?, classroom=?,
                               from_time=?, to_time=?, teacher=?, base_version=?,
                               dirty=0, deleted=0, updated_at=? WHERE id=?""",
                            (server_id, group_id, day, week_parity, subject,
                             classroom, from_time, to_time, teacher,
                             lesson_version,
                             _now_iso(), local_id),
                        )
                    lessons_applied += 1

            if full_snapshot:
                local_lessons = conn.execute(
                    """SELECT * FROM lessons
                       WHERE group_id=? AND deleted=0""",
                    (group_id,),
                ).fetchall()
                for local_lesson in local_lessons:
                    local_id = str(local_lesson["id"])
                    if local_id in seen_lesson_ids:
                        continue
                    if local_lesson["dirty"]:
                        if (
                            local_lesson["server_id"] is None
                        ):
                            # New local lessons have no server counterpart yet.
                            # Keep them queued for the next push.
                            continue
                        _add_conflict(
                            conflicts, "lesson", local_id,
                            local_lesson["subject"],
                            {"id": local_lesson["server_id"],
                               "deleted": True, "group_name": group_name},
                        )
                    conn.execute(
                        "UPDATE lessons SET deleted=1, dirty=0 WHERE id=?",
                        (local_id,),
                    )

        if (full_snapshot if prune_missing_groups is None else prune_missing_groups):
            local_groups = conn.execute(
                """SELECT * FROM groups
                   WHERE schedule_id=? AND deleted=0""",
                (schedule_id,),
            ).fetchall()
            for local_group in local_groups:
                group_id = str(local_group["id"])
                if group_id in seen_group_ids:
                    continue
                if _has_dirty_group_data(conn, group_id):
                    if local_group["dirty"] and local_group["version"] == 0:
                        # A newly created group has no remote counterpart.
                        continue
                    _add_conflict(
                        conflicts, "group", group_id, local_group["name"],
                        {"id": group_id, "deleted": True},
                    )
                conn.execute(
                    "UPDATE groups SET deleted=1, dirty=0 WHERE id=?",
                    (group_id,),
                )
                conn.execute(
                    """UPDATE lessons SET deleted=1, dirty=0
                       WHERE group_id=?""",
                    (group_id,),
                )

    return SyncResult(
        schedule_id=schedule_id,
        groups_applied=groups_applied,
        lessons_applied=lessons_applied,
        conflicts=conflicts,
    )


def apply_local_schedule_json(
    conn: sqlite3.Connection, payload: dict[str, Any]
) -> SyncResult:
    """Replace only the offline `*my*` schedule from its local JSON file."""
    if not isinstance(payload, dict):
        raise TypeError("ожидался JSON-объект локального расписания")

    groups_payload = payload.get("groups", [])
    if not isinstance(groups_payload, list):
        raise TypeError("поле groups должно быть списком")

    conn.row_factory = sqlite3.Row
    schedule_id = ALWAYS_EDITABLE
    schedule_name = str(payload.get("name", "Мои"))
    groups_applied = 0
    lessons_applied = 0

    with _savepoint(conn, "apply_local_schedule_json"):
        conn.execute(
            """DELETE FROM lessons
               WHERE group_id IN (SELECT id FROM groups WHERE schedule_id=?)""",
            (schedule_id,),
        )
        conn.execute("DELETE FROM groups WHERE schedule_id=?", (schedule_id,))
        conn.execute("DELETE FROM schedules WHERE id=?", (schedule_id,))
        conn.execute(
            """INSERT INTO schedules (id, name, version, dirty, deleted)
               VALUES (?, ?, 0, 0, 0)""",
            (schedule_id, schedule_name),
        )

        for group_payload in groups_payload:
            if not isinstance(group_payload, dict) or "id" not in group_payload:
                raise TypeError("каждая локальная группа должна содержать id")
            if group_payload.get("deleted", False):
                continue

            group_id = _available_local_id(
                conn, "group", str(group_payload["id"])
            )
            group_name = str(group_payload.get("name", ""))
            has_week_parity = int(bool(group_payload.get("has_week_parity", False)))
            conn.execute(
                """INSERT INTO groups
                   (id, schedule_id, name, has_week_parity, version, dirty, deleted)
                   VALUES (?, ?, ?, ?, 0, 0, 0)""",
                (group_id, schedule_id, group_name, has_week_parity),
            )
            groups_applied += 1

            days = group_payload.get("days", {})
            if not isinstance(days, dict):
                raise TypeError("поле days должно быть объектом")
            for day, day_lessons in days.items():
                if get_day_index(day) == -1 or not isinstance(day_lessons, list):
                    raise ValueError(f"некорректный список занятий для дня {day!r}")
                for lesson_payload in day_lessons:
                    if not isinstance(lesson_payload, dict) or "id" not in lesson_payload:
                        raise TypeError("каждое локальное занятие должно содержать id")
                    if lesson_payload.get("deleted", False):
                        continue

                    week_parity = str(lesson_payload.get("week_parity", "all"))
                    if week_parity not in WEEK_PARITY:
                        raise ValueError(
                            f"некорректная чётность недели: {week_parity!r}"
                        )
                    conn.execute(
                        """INSERT INTO lessons
                           (id, server_id, group_id, day_of_week, week_parity,
                            subject, classroom, from_time, to_time, teacher,
                            base_version, marked, dirty, deleted, updated_at)
                           VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, 0, 0, ?)""",
                        (
                            _available_local_id(
                                conn, "lesson", str(lesson_payload["id"])
                            ),
                            group_id,
                            day,
                            week_parity,
                            str(lesson_payload["subject"]),
                            lesson_payload.get("classroom"),
                            str(lesson_payload["from_time"]),
                            str(lesson_payload["to_time"]),
                            lesson_payload.get("teacher"),
                            int(bool(lesson_payload.get("marked", False))),
                            _now_iso(),
                        ),
                    )
                    lessons_applied += 1

    return SyncResult(
        schedule_id=schedule_id,
        groups_applied=groups_applied,
        lessons_applied=lessons_applied,
        conflicts=[],
    )


def merge_server_group_json(
    conn: sqlite3.Connection,
    schedule_id: str,
    group_payload: dict[str, Any],
) -> SyncResult:
    """Three-way merge a server Group snapshot with local dirty changes.

    Non-overlapping edits by two admins (e.g. different lessons in the same
    group, or added lessons on both sides) are merged automatically without
    conflicts so the client can safely retry its push. True overlapping edits
    on the same lesson/group are reported in ``SyncResult.conflicts`` without
    silently discarding local work.
    """
    if not isinstance(group_payload, dict) or "id" not in group_payload:
        raise TypeError("ожидался JSON-объект группы с полем id")

    conn.row_factory = sqlite3.Row
    group_id = str(group_payload["id"])
    server_name = str(group_payload.get("name", ""))
    server_group_version = int(group_payload.get("version", 0))
    server_name_version = int(
        group_payload.get("name_version", server_group_version)
    )
    server_has_parity = int(bool(group_payload.get("has_week_parity", False)))
    days = group_payload.get("days", {})
    if not isinstance(days, dict):
        raise TypeError("поле days должно быть объектом")

    conflicts: list[SyncConflict] = []
    lessons_applied = 0

    with _savepoint(conn, "merge_server_group_json"):
        _detach_local_group_collision(conn, group_id)
        group = conn.execute(
            "SELECT * FROM groups WHERE id=?", (group_id,)
        ).fetchone()

        if group is None:
            conn.execute(
                """INSERT INTO groups
                   (id, schedule_id, name, has_week_parity, version, dirty, deleted)
                   VALUES (?, ?, ?, ?, ?, 0, 0)""",
                (
                    group_id,
                    schedule_id,
                    server_name,
                    server_has_parity,
                    server_group_version,
                ),
            )
            local_group_deleted = False
            local_group_version = 0
        else:
            local_group_deleted = bool(group["deleted"])
            local_group_version = int(group["version"])
            if local_group_deleted:
                _add_conflict(
                    conflicts,
                    "group",
                    group_id,
                    group["name"],
                    {
                        "id": group_id,
                        "name": server_name,
                        "version": server_group_version,
                    },
                    schedule_id=schedule_id,
                    group_id=group_id,
                    local_payload={
                        "id": group_id,
                        "name": group["name"],
                        "deleted": True,
                    },
                    kind="delete_vs_edit",
                )
                conn.execute(
                    """UPDATE groups
                       SET schedule_id=?, name=?, has_week_parity=?,
                           version=?, dirty=0, deleted=0
                       WHERE id=?""",
                    (
                        schedule_id,
                        server_name,
                        server_has_parity,
                        server_group_version,
                        group_id,
                    ),
                )
            elif group["dirty"] and group["name"] != server_name:
                if server_name_version > local_group_version:
                    _add_conflict(
                        conflicts,
                        "group",
                        group_id,
                        group["name"],
                        {
                            "id": group_id,
                            "name": server_name,
                            "version": server_group_version,
                        },
                        schedule_id=schedule_id,
                        group_id=group_id,
                        local_payload={
                            "id": group_id,
                            "name": group["name"],
                        },
                        kind="edit_vs_edit",
                    )
                conn.execute(
                    "UPDATE groups SET version=? WHERE id=?",
                    (server_group_version, group_id),
                )
            else:
                conn.execute(
                    """UPDATE groups
                       SET schedule_id=?, name=?, version=?, dirty=0, deleted=0
                       WHERE id=?""",
                    (schedule_id, server_name, server_group_version, group_id),
                )

        seen_lesson_ids: set[str] = set()
        for day, day_lessons in days.items():
            if get_day_index(day) == -1 or not isinstance(day_lessons, list):
                raise ValueError(f"некорректный список занятий для дня {day!r}")

            for lesson_payload in day_lessons:
                if not isinstance(lesson_payload, dict) or "id" not in lesson_payload:
                    raise TypeError("каждое занятие должно быть объектом с полем id")

                lesson_id = str(lesson_payload["id"])
                server_id = str(lesson_payload.get("server_id") or lesson_id)
                server_lesson_version = int(
                    lesson_payload.get("version", server_group_version)
                )
                subject = str(lesson_payload["subject"])
                from_time = str(lesson_payload["from_time"])
                to_time = str(lesson_payload["to_time"])
                classroom = lesson_payload.get("classroom")
                teacher = lesson_payload.get("teacher")
                week_parity = str(lesson_payload.get("week_parity", "all"))
                if week_parity not in WEEK_PARITY:
                    raise ValueError(f"некорректная чётность недели: {week_parity!r}")

                _detach_local_lesson_collision(conn, lesson_id, server_id)
                lesson = _find_lesson(conn, lesson_id, server_id)
                local_id = str(lesson["id"]) if lesson is not None else lesson_id
                seen_lesson_ids.add(local_id)

                server_values = {
                    "group_id": group_id,
                    "day_of_week": day,
                    "week_parity": week_parity,
                    "subject": subject,
                    "classroom": classroom,
                    "from_time": from_time,
                    "to_time": to_time,
                    "teacher": teacher,
                }

                if lesson is None:
                    conn.execute(
                        """INSERT INTO lessons
                           (id, server_id, group_id, day_of_week, week_parity,
                            subject, classroom, from_time, to_time, teacher,
                            base_version, marked, dirty, deleted, updated_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 0, ?)""",
                        (
                            lesson_id,
                            server_id,
                            group_id,
                            day,
                            week_parity,
                            subject,
                            classroom,
                            from_time,
                            to_time,
                            teacher,
                            server_lesson_version,
                            _now_iso(),
                        ),
                    )
                    lessons_applied += 1
                    continue

                if local_group_deleted or not lesson["dirty"]:
                    conn.execute(
                        """UPDATE lessons SET
                           server_id=?, group_id=?, day_of_week=?,
                           week_parity=?, subject=?, classroom=?,
                           from_time=?, to_time=?, teacher=?, base_version=?,
                           dirty=0, deleted=0, updated_at=? WHERE id=?""",
                        (
                            server_id,
                            group_id,
                            day,
                            week_parity,
                            subject,
                            classroom,
                            from_time,
                            to_time,
                            teacher,
                            server_lesson_version,
                            _now_iso(),
                            local_id,
                        ),
                    )
                    lessons_applied += 1
                    continue

                local_base = int(lesson["base_version"])
                if lesson["deleted"]:
                    if server_lesson_version <= local_base:
                        conn.execute(
                            "UPDATE lessons SET base_version=? WHERE id=?",
                            (server_group_version, local_id),
                        )
                    else:
                        _add_conflict(
                            conflicts,
                            "lesson",
                            local_id,
                            lesson["subject"],
                            {
                                **lesson_payload,
                                "day_of_week": day,
                                "group_name": server_name,
                            },
                            schedule_id=schedule_id,
                            group_id=group_id,
                            local_payload=_lesson_row_payload(lesson),
                            kind="delete_vs_edit",
                        )
                        conn.execute(
                            """UPDATE lessons SET
                               server_id=?, group_id=?, day_of_week=?,
                               week_parity=?, subject=?, classroom=?,
                               from_time=?, to_time=?, teacher=?, base_version=?,
                               dirty=0, deleted=0, updated_at=? WHERE id=?""",
                            (
                                server_id,
                                group_id,
                                day,
                                week_parity,
                                subject,
                                classroom,
                                from_time,
                                to_time,
                                teacher,
                                server_lesson_version,
                                _now_iso(),
                                local_id,
                            ),
                        )
                        lessons_applied += 1
                    continue

                if _lesson_matches_server(lesson, server_values):
                    conn.execute(
                        """UPDATE lessons
                           SET server_id=?, base_version=?, dirty=0, deleted=0, updated_at=?
                           WHERE id=?""",
                        (server_id, server_lesson_version, _now_iso(), local_id),
                    )
                    lessons_applied += 1
                elif server_lesson_version <= local_base:
                    # Server did not modify this lesson; preserve local edit.
                    conn.execute(
                        "UPDATE lessons SET base_version=? WHERE id=?",
                        (server_group_version, local_id),
                    )
                else:
                    # Both admins edited the exact same lesson differently.
                    # Keep local edit intact so nothing is silently lost.
                    _add_conflict(
                        conflicts,
                        "lesson",
                        local_id,
                        lesson["subject"],
                        {
                            **lesson_payload,
                            "day_of_week": day,
                            "group_name": server_name,
                        },
                        schedule_id=schedule_id,
                        group_id=group_id,
                        local_payload=_lesson_row_payload(lesson),
                        kind="edit_vs_edit",
                    )
                    conn.execute(
                        "UPDATE lessons SET base_version=? WHERE id=?",
                        (server_lesson_version, local_id),
                    )

        local_lessons = conn.execute(
            "SELECT * FROM lessons WHERE group_id=?", (group_id,)
        ).fetchall()
        for local_lesson in local_lessons:
            local_id = str(local_lesson["id"])
            if local_id in seen_lesson_ids:
                continue
            if local_lesson["deleted"]:
                conn.execute("DELETE FROM lessons WHERE id=?", (local_id,))
            elif local_group_deleted or not local_lesson["dirty"]:
                conn.execute(
                    "UPDATE lessons SET deleted=1, dirty=0 WHERE id=?",
                    (local_id,),
                )
            elif local_lesson["server_id"] is None:
                # Brand-new local lesson; keep queued for push.
                continue
            else:
                # Another admin deleted this lesson while we edited it locally.
                _add_conflict(
                    conflicts,
                    "lesson",
                    local_id,
                    local_lesson["subject"],
                    {
                        "id": local_lesson["server_id"],
                        "deleted": True,
                        "group_name": server_name,
                    },
                    schedule_id=schedule_id,
                    group_id=group_id,
                    local_payload=_lesson_row_payload(local_lesson),
                    kind="edit_vs_delete",
                )
                conn.execute(
                    "UPDATE lessons SET server_id=NULL, dirty=1, deleted=0 WHERE id=?",
                    (local_id,),
                )

        has_parity = (
            conn.execute(
                """SELECT 1 FROM lessons
                   WHERE group_id=? AND deleted=0 AND week_parity<>'all'
                   LIMIT 1""",
                (group_id,),
            ).fetchone()
            is not None
        )
        conn.execute(
            "UPDATE groups SET has_week_parity=? WHERE id=?",
            (int(has_parity), group_id),
        )

    return SyncResult(
        schedule_id=schedule_id,
        groups_applied=1,
        lessons_applied=lessons_applied,
        conflicts=conflicts,
    )


def sync_schedule_snapshot(
    conn: sqlite3.Connection,
    payload: dict[str, Any],
) -> SyncResult:
    """Apply a full server schedule snapshot while three-way merging dirty groups.

    Unlike ``apply_schedule_json(..., full_snapshot=False)``, clean groups still
    prune lessons deleted on the server, and groups deleted on the server are
    reconciled even when other groups have unsaved local edits.
    """
    if not isinstance(payload, dict):
        raise TypeError("ожидался JSON-объект расписания")
    if "schedule_id" not in payload:
        raise ValueError("у расписания отсутствует schedule_id")

    conn.row_factory = sqlite3.Row
    schedule_id = str(payload["schedule_id"])
    dirty_group_rows = conn.execute(
        """SELECT DISTINCT g.id
           FROM groups g
           LEFT JOIN lessons l ON l.group_id=g.id
           WHERE g.schedule_id=? AND (g.dirty=1 OR l.dirty=1)""",
        (schedule_id,),
    ).fetchall()
    dirty_group_ids = {str(row[0]) for row in dirty_group_rows}

    if (
        not dirty_group_ids
        or bool(payload.get("deleted", False))
        or not isinstance(payload.get("groups"), list)
    ):
        return apply_schedule_json(conn, payload, full_snapshot=True)

    conflicts: list[SyncConflict] = []
    groups_applied = 0
    lessons_applied = 0

    with _savepoint(conn, "sync_schedule_snapshot"):
        clean_groups: list[dict[str, Any]] = []
        dirty_payloads: list[dict[str, Any]] = []
        seen_group_ids: set[str] = set()
        for group_item in payload["groups"]:
            if not isinstance(group_item, dict) or "id" not in group_item:
                raise TypeError("каждая группа должна быть объектом с полем id")
            gid = str(group_item["id"])
            seen_group_ids.add(gid)
            if gid in dirty_group_ids and not bool(group_item.get("deleted", False)):
                dirty_payloads.append(group_item)
            else:
                clean_groups.append(group_item)

        clean_result = apply_schedule_json(
            conn,
            {**payload, "groups": clean_groups},
            full_snapshot=True,
            prune_missing_groups=False,
        )
        groups_applied += clean_result.groups_applied
        lessons_applied += clean_result.lessons_applied
        conflicts.extend(clean_result.conflicts)

        for group_item in dirty_payloads:
            merged = merge_server_group_json(conn, schedule_id, group_item)
            groups_applied += merged.groups_applied
            lessons_applied += merged.lessons_applied
            conflicts.extend(merged.conflicts)

        local_groups = conn.execute(
            "SELECT * FROM groups WHERE schedule_id=?",
            (schedule_id,),
        ).fetchall()
        for local_group in local_groups:
            group_id = str(local_group["id"])
            if group_id in seen_group_ids:
                continue
            if local_group["deleted"]:
                # Deleted both locally and on the server -> clean up completely.
                conn.execute("DELETE FROM groups WHERE id=?", (group_id,))
                continue
            if not _has_dirty_group_data(conn, group_id):
                conn.execute(
                    "UPDATE groups SET deleted=1, dirty=0 WHERE id=?",
                    (group_id,),
                )
                conn.execute(
                    "UPDATE lessons SET deleted=1, dirty=0 WHERE group_id=?",
                    (group_id,),
                )
                continue
            if local_group["dirty"] and int(local_group["version"]) == 0:
                # Newly created local group (or already queued for recreation).
                continue
            # Existing server group was deleted by another admin while edited locally.
            conn.execute(
                "UPDATE groups SET version=0, dirty=1 WHERE id=?",
                (group_id,),
            )
            conn.execute(
                """UPDATE lessons
                   SET server_id=NULL, base_version=0, dirty=1
                   WHERE group_id=? AND deleted=0""",
                (group_id,),
            )
            _add_conflict(
                conflicts,
                "group",
                group_id,
                local_group["name"],
                {"id": group_id, "deleted": True},
                schedule_id=schedule_id,
                group_id=group_id,
                local_payload={
                    "id": group_id,
                    "name": local_group["name"],
                },
                kind="edit_vs_delete",
            )

    return SyncResult(
        schedule_id=schedule_id,
        groups_applied=groups_applied,
        lessons_applied=lessons_applied,
        conflicts=conflicts,
    )


def reconcile_remote_schedules(
    conn: sqlite3.Connection, incoming_schedule_ids: set[str]
) -> list[SyncConflict]:
    """Reconcile a complete `/schedules/my` or `/schedules/all` response."""
    conn.row_factory = sqlite3.Row
    conflicts: list[SyncConflict] = []
    incoming_schedule_ids = {str(schedule_id) for schedule_id in incoming_schedule_ids}

    with _savepoint(conn, "reconcile_remote_schedules"):
        schedules = conn.execute(
            "SELECT * FROM schedules WHERE id<>? AND deleted=0",
            (ALWAYS_EDITABLE,),
        ).fetchall()
        for schedule in schedules:
            schedule_id = str(schedule["id"])
            if schedule_id in incoming_schedule_ids:
                continue
            if _has_dirty_schedule_data(conn, schedule_id):
                _add_conflict(
                    conflicts, "schedule", schedule_id, schedule["name"],
                    {"schedule_id": schedule_id, "deleted": True},
                )
            _mark_schedule_deleted(conn, schedule_id)

    return conflicts
