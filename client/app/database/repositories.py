"""
SQLite + sqlite3, no ORM — explicit, typed, easy to unit-test and to
swap later if needed (e.g. for a different backend).

Design notes
------------
- Each repository owns one table and returns/accepts dataclasses.
- `dirty` marks local changes not yet pushed to the server.
- `base_version` on a lesson row snapshots the group's version at the
  moment the lesson was created/edited locally — used for optimistic
  concurrency control when pushing.
- Soft delete (`deleted` flag) on `lessons` so deletions can be
  synced too; personal_lessons uses hard delete (no sync needed).
- All repositories take a `sqlite3.Connection`, no hidden global state.
  Create the connection once (e.g. in main.py / DI container) and pass
  it around. Enables easy testing with an in-memory DB.
"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Optional

from app.core.constants import ALWAYS_EDITABLE

from .dataclasses import Group, Lesson, Schedule


def new_uuid() -> str:
    return str(uuid.uuid4())


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ScheduleRepository:
    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn
        self._conn.row_factory = sqlite3.Row

    def upsert_from_server(self, id_: str, name: str, version: int) -> Schedule:
        """Overwrite local copy with server's authoritative state (no conflict,
        used right after a successful pull)."""
        self._conn.execute(
            """INSERT INTO schedules (id, name, version, synced_at, dirty)
               VALUES (?, ?, ?, ?, 0)
               ON CONFLICT(id) DO UPDATE SET
                   name=excluded.name, version=excluded.version,
                   synced_at=excluded.synced_at, dirty=0""",
            (id_, name, version, now_iso()),
        )
        self._conn.commit()
        return self.get(id_)

    def get(self, id_: str) -> Optional[Schedule]:
        row = self._conn.execute(
            "SELECT * FROM schedules WHERE id=?", (id_,)
        ).fetchone()
        return self._row_to_schedule(row) if row else None

    def list_all(self) -> list[Schedule]:
        rows = self._conn.execute(
            "SELECT * FROM schedules WHERE deleted=0"
        ).fetchall()
        return [self._row_to_schedule(r) for r in rows]

    def list_dirty_ids(self) -> list[str]:
        rows = self._conn.execute(
            "SELECT id FROM schedules WHERE dirty=1"
        ).fetchall()
        return [r["id"] for r in rows]

    def mark_dirty(self, id_: str, dirty: bool = True) -> None:
        self._conn.execute(
            "UPDATE schedules SET dirty=? WHERE id=?", (int(dirty), id_)
        )
        self._conn.commit()

    def bump_version_after_push(self, id_: str, new_version: int) -> None:
        self._conn.execute(
            "UPDATE schedules SET version=?, dirty=0, synced_at=? WHERE id=?",
            (new_version, now_iso(), id_),
        )
        self._conn.commit()

    def mark_synced(self, id_: str, version: Optional[int] = None) -> None:
        if version is None:
            self._conn.execute(
                "UPDATE schedules SET dirty=0, synced_at=? WHERE id=?",
                (now_iso(), id_),
            )
        else:
            self._conn.execute(
                "UPDATE schedules SET version=?, dirty=0, synced_at=? WHERE id=?",
                (version, now_iso(), id_),
            )
        self._conn.commit()

    def soft_delete(self, id_: str) -> None:
        self._conn.execute(
            "UPDATE schedules SET deleted=1, dirty=1 WHERE id=?", (id_,)
        )
        self._conn.commit()

    def delete(self, id_: str) -> None:
        self._conn.execute("DELETE FROM schedules WHERE id=?", (id_,))
        self._conn.commit()

    def _dirty_server_schedule_ids(self) -> list[str]:
        rows = self._conn.execute(
            """SELECT DISTINCT s.id
               FROM schedules s
               LEFT JOIN groups g ON g.schedule_id=s.id
               LEFT JOIN lessons l ON l.group_id=g.id
               WHERE s.id<>? AND s.deleted=0
                 AND (s.dirty=1 OR g.dirty=1 OR l.dirty=1)
               ORDER BY s.id""",
            (ALWAYS_EDITABLE,),
        ).fetchall()
        return [row["id"] for row in rows]

    @staticmethod
    def _row_to_schedule(row: sqlite3.Row) -> Schedule:
        return Schedule(
            id=row["id"], name=row["name"], version=row["version"],
            synced_at=row["synced_at"], dirty=bool(row["dirty"]),
            deleted=bool(row["deleted"])
        )


class GroupRepository:
    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn
        self._conn.row_factory = sqlite3.Row

    def create_local(self, schedule_id: str, name: str, has_week_parity: bool = False) -> Group:
        is_offline = schedule_id == ALWAYS_EDITABLE
        g = Group(id=new_uuid(), schedule_id=schedule_id, name=name,
                   has_week_parity=has_week_parity, dirty=not is_offline)
        if is_offline:
            g.id = f"local-group:{g.id}"
            while self._conn.execute(
                "SELECT 1 FROM groups WHERE id=?", (g.id,)
            ).fetchone():
                g.id = f"local-group:{new_uuid()}"
        self._conn.execute(
            """INSERT INTO groups (id, schedule_id, name, has_week_parity,
                                    version, dirty)
               VALUES (?, ?, ?, ?, 0, ?)""",
            (g.id, g.schedule_id, g.name, int(g.has_week_parity),
             int(not is_offline)),
        )
        self._conn.commit()
        return g

    def upsert_from_server(
        self, id_: str, schedule_id: str,
        name: str, has_week_parity: bool,
        version: int
    ) -> Group:
        self._conn.execute(
            """INSERT INTO groups (id, schedule_id, name, has_week_parity,
                                    version, dirty)
               VALUES (?, ?, ?, ?, ?, 0)
               ON CONFLICT(id) DO UPDATE SET
                   schedule_id=excluded.schedule_id, name=excluded.name,
                   has_week_parity=excluded.has_week_parity,
                   version=excluded.version, dirty=0""",
            (id_, schedule_id, name, int(has_week_parity), version),
        )
        self._conn.commit()
        return self.get(id_)

    def get(self, id_: str) -> Optional[Group]:
        row = self._conn.execute(
            "SELECT * FROM groups WHERE id=?", (id_,)
        ).fetchone()
        return self._row_to_group(row) if row else None

    def list_for_schedule(self, schedule_id: str) -> list[Group]:
        rows = self._conn.execute(
            "SELECT * FROM groups WHERE schedule_id=? AND deleted=0 ORDER BY name",
            (schedule_id,),
        ).fetchall()
        return [self._row_to_group(r) for r in rows]

    def rename(self, id_: str, name: str) -> bool:
        row = self._conn.execute(
            "SELECT name, schedule_id FROM groups WHERE id=?", (id_,)
        ).fetchone()
        if row is None or row["name"] == name:
            return False
        self._conn.execute(
            "UPDATE groups SET name=?, dirty=? WHERE id=?",
            (name, int(row["schedule_id"] != ALWAYS_EDITABLE), id_),
        )
        self._conn.commit()
        return True

    def set_week_parity(self, id_: str, has_week_parity: bool) -> bool:
        row = self._conn.execute(
            "SELECT has_week_parity, schedule_id FROM groups WHERE id=?", (id_,)
        ).fetchone()
        if row is None or bool(row["has_week_parity"]) == has_week_parity:
            return False
        self._conn.execute(
            "UPDATE groups SET has_week_parity=?, dirty=? WHERE id=?",
            (int(has_week_parity), int(row["schedule_id"] != ALWAYS_EDITABLE), id_),
        )
        self._conn.commit()
        return True

    def soft_delete(self, id_: str) -> None:
        row = self._conn.execute(
            "SELECT schedule_id FROM groups WHERE id=?", (id_,)
        ).fetchone()
        if row is None:
            return
        self._conn.execute(
            "UPDATE groups SET deleted=1, dirty=? WHERE id=?",
            (int(row["schedule_id"] != ALWAYS_EDITABLE), id_),
        )
        self._conn.commit()

    def delete(self, id_: str) -> None:
        self._conn.execute("DELETE FROM groups WHERE id=?", (id_,))
        self._conn.commit()

    def has_unsaved_changes(self, id_: str) -> bool:
        """Used to prompt 'save before switching group/week'."""
        row = self._conn.execute(
            """SELECT COUNT(*) AS c FROM lessons
               WHERE group_id=? AND dirty=1""",
            (id_,),
        ).fetchone()
        return row["c"] > 0

    def list_dirty_ids(self) -> list[str]:
        rows = self._conn.execute(
            "SELECT id FROM groups WHERE dirty=1"
        ).fetchall()
        return [r["id"] for r in rows]

    def list_dirty_or_with_dirty_lessons(self) -> list[str]:
        """Groups that must be sent because either they or a lesson changed."""
        rows = self._conn.execute(
            """SELECT DISTINCT g.id
               FROM groups g
               JOIN schedules s ON s.id=g.schedule_id
               LEFT JOIN lessons l ON l.group_id=g.id
               WHERE g.schedule_id<>? AND s.deleted=0 AND (g.dirty=1 OR l.dirty=1)
               ORDER BY g.id""",
            (ALWAYS_EDITABLE,),
        ).fetchall()
        return [row["id"] for row in rows]

    def mark_synced(self, id_: str, version: Optional[int] = None) -> None:
        if version is None:
            self._conn.execute(
                "UPDATE groups SET dirty=0 WHERE id=?", (id_,)
            )
        else:
            self._conn.execute(
                "UPDATE groups SET version=?, dirty=0 WHERE id=?",
                (version, id_),
            )
        self._conn.commit()

    @staticmethod
    def _row_to_group(row: sqlite3.Row) -> Group:
        return Group(
            id=row["id"], schedule_id=row["schedule_id"], name=row["name"],
            has_week_parity=bool(row["has_week_parity"]),
            version=row["version"], dirty=bool(row["dirty"]),
            deleted=bool(row["deleted"])
        )


class LessonRepository:
    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn
        self._conn.row_factory = sqlite3.Row

    def upsert_from_server(
        self, id_: str, server_id: str, group_id: str,
        day_of_week: str, from_time: str, to_time: str,
        subject: str, classroom: Optional[str] = None,
        teacher: Optional[str] = None, week_parity: str = "all",
        base_version: int = 0, marked: bool | None = None,
    ) -> Optional[Lesson]:
        self._conn.execute(
            """INSERT INTO lessons 
               (id, server_id, group_id, day_of_week, week_parity, subject,
                classroom, from_time, to_time, teacher, base_version,
                marked, dirty, deleted, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?)
               ON CONFLICT(id) DO UPDATE SET
                   server_id=excluded.server_id,
                   group_id=excluded.group_id,
                   day_of_week=excluded.day_of_week,
                   week_parity=excluded.week_parity,
                   subject=excluded.subject,
                   classroom=excluded.classroom,
                   from_time=excluded.from_time,
                   to_time=excluded.to_time,
                   teacher=excluded.teacher,
                   base_version=excluded.base_version,
                   marked=CASE WHEN ? IS NULL THEN lessons.marked
                               ELSE excluded.marked END,
                   dirty=0,
                   deleted=0,
                   updated_at=excluded.updated_at""",
            (id_, server_id, group_id, day_of_week, week_parity, subject,
             classroom, from_time, to_time, teacher, base_version,
             int(bool(marked)) if marked is not None else 0, now_iso(),
             int(bool(marked)) if marked is not None else None),
        )
        self._conn.commit()
        return self.get(id_)

    def add(self, group_id: str, day_of_week: str, from_time: str = "00:00",
            to_time: str = "01:00", subject: str = "", classroom: Optional[str] = None,
            teacher: Optional[str] = None, week_parity: str = "all",
            base_version: int | None = None) -> Lesson:
        group = self._conn.execute(
            "SELECT schedule_id, version FROM groups WHERE id=?", (group_id,)
        ).fetchone()
        is_offline = (
            group is not None and group["schedule_id"] == ALWAYS_EDITABLE
        )
        if base_version is None:
            row = self._conn.execute(
                "SELECT version FROM groups WHERE id=?", (group_id,)
            ).fetchone()
            base_version = row["version"] if row is not None else 0
        if is_offline:
            base_version = 0
        l = Lesson(
            id=new_uuid(), group_id=group_id, day_of_week=day_of_week,
            from_time=from_time, to_time=to_time, subject=subject,
            classroom=classroom, teacher=teacher, week_parity=week_parity,
            base_version=base_version, dirty=True, updated_at=now_iso(),
        )
        if is_offline:
            l.id = f"local-lesson:{l.id}"
            while self._conn.execute(
                "SELECT 1 FROM lessons WHERE id=?", (l.id,)
            ).fetchone():
                l.id = f"local-lesson:{new_uuid()}"
            l.dirty = False
        self._conn.execute(
            """INSERT INTO lessons
               (id, server_id, group_id, day_of_week, week_parity, subject,
                classroom, from_time, to_time, teacher, base_version,
                marked, dirty, deleted, updated_at)
               VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, 0, ?)""",
            (l.id, l.group_id, l.day_of_week, l.week_parity, l.subject,
             l.classroom, l.from_time, l.to_time, l.teacher,
             l.base_version, int(not is_offline), l.updated_at),
        )
        self._conn.commit()
        return l

    def update(self, id_: str, **fields) -> bool:
        allowed = {"day_of_week", "week_parity", "subject", "classroom",
                   "from_time", "to_time", "teacher"}
        changes = {k: v for k, v in fields.items() if k in allowed}
        if not changes:
            return False
        row = self._conn.execute(
            """SELECT l.*, g.version AS current_group_version,
                      g.schedule_id AS schedule_id
               FROM lessons l JOIN groups g ON g.id=l.group_id
               WHERE l.id=?""",
            (id_,),
        ).fetchone()
        if row is None:
            return False

        changed = {}
        for key, value in changes.items():
            current = row[key]
            if key in {"classroom", "teacher"} and value == "" and current is None:
                continue
            if current != value:
                changed[key] = value
        if not changed:
            return False

        set_clause = ", ".join(f"{k}=?" for k in changed)
        values = list(changed.values())
        is_offline = row["schedule_id"] == ALWAYS_EDITABLE
        values += [0 if is_offline else row["current_group_version"],
                   int(not is_offline), now_iso(), id_]
        self._conn.execute(
            f"UPDATE lessons SET {set_clause}, base_version=?, dirty=?, updated_at=? WHERE id=?",
            values,
        )
        self._conn.commit()
        return True

    def soft_delete(self, id_: str) -> None:
        row = self._conn.execute(
            """SELECT g.schedule_id FROM lessons l
               JOIN groups g ON g.id=l.group_id WHERE l.id=?""",
            (id_,),
        ).fetchone()
        if row is None:
            return
        self._conn.execute(
            "UPDATE lessons SET deleted=1, dirty=?, updated_at=? WHERE id=?",
            (int(row["schedule_id"] != ALWAYS_EDITABLE), now_iso(), id_),
        )
        self._conn.commit()

    def mark_visited(self, id_: str, marked: bool = True) -> None:
        """Update the attendance flag without dirtying the schedule for sync."""
        self._conn.execute(
            "UPDATE lessons SET marked=? WHERE id=?",
            (int(marked), id_),
        )
        self._conn.commit()

    def reset_local_marks(self, schedule_id: str) -> None:
        self._conn.execute(
            """UPDATE lessons SET marked=0
               WHERE group_id IN (SELECT id FROM groups WHERE schedule_id=?)""",
            (schedule_id,),
        )
        self._conn.commit()

    def list_for_day(
        self, day_of_week: str, *, local: bool = False,
        schedule_ids: list[str] | None = None,
    ) -> list[Lesson]:
        if schedule_ids is not None and not schedule_ids:
            return []
        comparison = "=" if local else "<>"
        params: list[str] = [day_of_week, ALWAYS_EDITABLE]
        schedule_filter = ""
        if schedule_ids is not None:
            placeholders = ", ".join("?" for _ in schedule_ids)
            schedule_filter = f" AND g.schedule_id IN ({placeholders})"
            params.extend(schedule_ids)
        rows = self._conn.execute(
            f"""SELECT l.* FROM lessons l
                JOIN groups g ON g.id=l.group_id
                JOIN schedules s ON s.id=g.schedule_id
                WHERE l.day_of_week=? AND l.deleted=0
                  AND g.deleted=0 AND s.deleted=0
                  AND g.schedule_id {comparison} ?{schedule_filter}
                ORDER BY l.from_time, g.name, l.id""",
            params,
        ).fetchall()
        return [self._row_to_lesson(row) for row in rows]

    def get(self, id_: str) -> Optional[Lesson]:
        row = self._conn.execute(
            "SELECT * FROM lessons WHERE id=?", (id_,)
        ).fetchone()
        return self._row_to_lesson(row) if row else None

    def list_for_week(self, group_id: str, day_of_week: str, parity: str = "all") -> list[Lesson]:
        """
        parity: 'odd' or 'even' for the currently viewed week, 'all' if the
        group has no alternation. Returns lessons valid for that week,
        i.e. week_parity == 'all' OR matches requested parity. Sorted by
        start time (no manual ordering field, per spec).
        """
        if parity == "all":
            rows = self._conn.execute(
                """SELECT * FROM lessons
                   WHERE group_id=? AND day_of_week=? AND deleted=0
                   ORDER BY from_time""",
                (group_id, day_of_week),
            ).fetchall()
        else:
            rows = self._conn.execute(
                """SELECT * FROM lessons
                   WHERE group_id=? AND day_of_week=? AND deleted=0
                     AND week_parity IN ('all', ?)
                   ORDER BY from_time""",
                (group_id, day_of_week, parity),
            ).fetchall()
        return [self._row_to_lesson(r) for r in rows]

    def list_dirty_for_group(self, group_id: str) -> list[Lesson]:
        rows = self._conn.execute(
            "SELECT * FROM lessons WHERE group_id=? AND dirty=1",
            (group_id,),
        ).fetchall()
        return [self._row_to_lesson(r) for r in rows]

    def mark_synced(
        self, id_: str, server_id: str, base_version: int | None = None
    ) -> None:
        """Call after a successful push: clear dirty, store server id if new."""
        if base_version is None:
            self._conn.execute(
                "UPDATE lessons SET server_id=?, dirty=0 WHERE id=?",
                (server_id, id_),
            )
        else:
            self._conn.execute(
                "UPDATE lessons SET server_id=?, base_version=?, dirty=0 WHERE id=?",
                (server_id, base_version, id_),
            )
        self._conn.commit()

    def purge_deleted_synced(self, group_id: str) -> None:
        """Hard-remove rows that were soft-deleted and already pushed."""
        self._conn.execute(
            "DELETE FROM lessons WHERE group_id=? AND deleted=1 AND dirty=0",
            (group_id,),
        )
        self._conn.commit()

    @staticmethod
    def _row_to_lesson(row: sqlite3.Row) -> Lesson:
        return Lesson(
            id=row["id"], server_id=row["server_id"], group_id=row["group_id"],
            day_of_week=row["day_of_week"], week_parity=row["week_parity"],
            subject=row["subject"], classroom=row["classroom"],
            from_time=row["from_time"], to_time=row["to_time"],
            teacher=row["teacher"], base_version=row["base_version"],
            marked=bool(row["marked"]),
            dirty=bool(row["dirty"]), deleted=bool(row["deleted"]),
            updated_at=row["updated_at"],
        )


