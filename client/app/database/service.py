import json
import sqlite3
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import quote

from PyQt6.QtCore import QObject, pyqtSignal

from app.core.constants import ALWAYS_EDITABLE, AUTH_LEVEL, HTTP
from app.core.settings import settings
from app.network.workers import NetworkWorker, worker_manager
from app.utility.other import parse_error

from .main import connection, init_db
from .repositories import (
    GroupRepository,
    LessonRepository,
    ScheduleRepository,
)
from .sync import SyncConflict, merge_server_group_json


class ScheduleService(QObject):
    schedulesChanged = pyqtSignal()
    groupsChanged = pyqtSignal(str)                 # schedule_id
    lessonsChanged = pyqtSignal(str, str)            # group_id, day_of_week
    personalLessonsChanged = pyqtSignal(str)         # day_of_week
    lessonSaved = pyqtSignal(str)                    # lesson_id
    saveFailed = pyqtSignal(str, str)                # lesson_id, error text
    markRequestFailed = pyqtSignal(str)
    syncFinished = pyqtSignal(bool, str)             # success, message
    authenticationFailed = pyqtSignal(str)
    conflictsDetected = pyqtSignal(list)

    MAX_CONFLICT_RETRIES = 3

    def __init__(self, conn: sqlite3.Connection):
        super().__init__()
        init_db(conn)
        self._conn = conn
        self.schedules = ScheduleRepository(conn)
        self.groups = GroupRepository(conn)
        self.lessons = LessonRepository(conn)
        self._push_context: dict[str, list[str]] | None = None
        self._push_map: dict[tuple[str, str], bool] = {}
        self._push_versions: dict[str, int] = {}
        self._push_errors: list[str] = []
        self._push_non_conflict_errors: list[str] = []
        self._push_conflicts: list[SyncConflict] = []
        self._push_retries: dict[tuple[str, str], int] = {}
        self._push_auth_failed = False
        self._push_workers_last = 0
        self.last_push_conflicts_only = False

    def is_pushing(self) -> bool:
        return self._push_context is not None

    def _sync_group_week_parity(self, group_id: str) -> None:
        row = self._conn.execute(
            """SELECT 1 FROM lessons
               WHERE group_id=? AND deleted=0 AND week_parity<>'all'
               LIMIT 1""",
            (group_id,),
        ).fetchone()
        self.groups.set_week_parity(group_id, row is not None)

    #  lessons
    def update_lesson_field(self, lesson_id: str, field: str, value: str):
        try:
            if self.lessons.update(lesson_id, **{field: value}):
                if field == "week_parity":
                    lesson = self.lessons.get(lesson_id)
                    if lesson is not None:
                        self._sync_group_week_parity(lesson.group_id)
                self.lessonSaved.emit(lesson_id)
        except Exception as e:
            self.saveFailed.emit(lesson_id, str(e))

    def add_lesson(self, group_id: str, day: str, **fields):
        if group_id is None or day is None: return
        lesson = self.lessons.add(group_id=group_id, day_of_week=day, **fields)
        self._sync_group_week_parity(group_id)
        self.lessonsChanged.emit(group_id, day)
        return lesson

    def delete_lesson(self, lesson_id: str, group_id: str, day: str):
        self.lessons.soft_delete(lesson_id)
        if group_id is not None:
            self._sync_group_week_parity(group_id)
        self.lessonsChanged.emit(group_id, day)

    def mark_lesson(
        self, group_id: str, day: str, lesson_id: str,
        role: AUTH_LEVEL = AUTH_LEVEL.NONE,
    ) -> None:
        lesson = self.lessons.get(lesson_id)
        if lesson is None or lesson.marked:
            return

        is_local = self.is_local_lesson(lesson_id)
        if not is_local and role != AUTH_LEVEL.USER:
            return

        # if not can_mark_lesson_now(
        #     lesson.day_of_week, lesson.from_time, lesson.to_time
        # ):
        #     self.lessonsChanged.emit(group_id, day)
        #     return

        token = settings.access_token
        if not is_local and not token:
            self.markRequestFailed.emit("Для отметки отсутствует токен авторизации.")
            return

        self.lessons.mark_visited(lesson_id)
        self.lessonsChanged.emit(group_id, day)

        if is_local:
            return

        worker = NetworkWorker(
            "/attendance/mark",
            HTTP.POST,
            { "lesson_id": lesson.server_id or lesson.id },
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
        )
        worker_manager.run(
            worker,
            on_error=lambda error: self._on_mark_error(
                error, lesson_id, group_id, day
            ),
        )

    def _on_mark_error(
        self, error: Any, lesson_id: str, group_id: str, day: str
    ) -> None:
        if isinstance(error, dict) and error.get("status_code") == 409:
            # Повторная отметка уже записана на сервере.
            return
        lesson = self.lessons.get(lesson_id)
        if lesson is not None and lesson.marked:
            self.lessons.mark_visited(lesson_id, False)
            self.lessonsChanged.emit(group_id, day)
        if isinstance(error, dict):
            message = error.get("detail") or error.get("message") or str(error)
        else:
            message = str(error)
        if isinstance(error, dict) and error.get("status_code") == 401:
            self.authenticationFailed.emit(str(message))
            return
        self.markRequestFailed.emit(str(message))

    def reset_local_marks(self) -> bool:
        count = self._conn.execute(
            """SELECT COUNT(*) AS count FROM lessons l
               JOIN groups g ON g.id=l.group_id
               WHERE g.schedule_id=? AND l.marked=1""",
            (ALWAYS_EDITABLE,),
        ).fetchone()["count"]
        if not count:
            return False
        self.lessons.reset_local_marks(ALWAYS_EDITABLE)
        return True

    #  groups
    def add_group(self, schedule_id: str, name: str):
        if not schedule_id:
            return None
        group = self.groups.create_local(schedule_id, name)
        self.groupsChanged.emit(schedule_id)
        return group

    def delete_group(self, group_id: str, schedule_id: str):
        if not group_id or not schedule_id:
            return
        self.groups.soft_delete(group_id)
        self.groupsChanged.emit(schedule_id)

    def rename_group(self, schedule_id: str, group_id: str, name: str):
        if not group_id or not schedule_id:
            return
        if self.groups.rename(group_id, name):
            self.groupsChanged.emit(schedule_id)

    def clear_server_cache(self) -> None:
        """Drop cached server schedules/groups/lessons without touching `*my*`."""
        self._conn.execute(
            """DELETE FROM lessons
               WHERE group_id IN (
                   SELECT id FROM groups WHERE schedule_id<>?
               )""",
            (ALWAYS_EDITABLE,),
        )
        self._conn.execute(
            "DELETE FROM groups WHERE schedule_id<>?", (ALWAYS_EDITABLE,)
        )
        self._conn.execute(
            "DELETE FROM schedules WHERE id<>?", (ALWAYS_EDITABLE,)
        )
        self._conn.commit()

    #  aggregate check for MainWindow.closeEvent
    def has_any_unsynced(self) -> bool:
        return bool(self.schedules._dirty_server_schedule_ids())

    def is_local_group(self, group_id: str) -> bool:
        row = self._conn.execute(
            "SELECT schedule_id FROM groups WHERE id=?", (group_id,)
        ).fetchone()
        return row is not None and row["schedule_id"] == ALWAYS_EDITABLE

    def is_local_lesson(self, lesson_id: str) -> bool:
        row = self._conn.execute(
            """SELECT g.schedule_id
               FROM lessons l JOIN groups g ON g.id=l.group_id
               WHERE l.id=?""",
            (lesson_id,),
        ).fetchone()
        return row is not None and row["schedule_id"] == ALWAYS_EDITABLE

    def has_local_schedule(self) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM schedules WHERE id=? AND deleted=0 LIMIT 1",
            (ALWAYS_EDITABLE,),
        ).fetchone()
        return row is not None

    def save_local_schedule_json(self, path: str | Path) -> None:
        schedule = self.schedules.get(ALWAYS_EDITABLE)
        if schedule is not None and not schedule.deleted:
            payload = self._schedule_payload(
                ALWAYS_EDITABLE, include_deleted=False, include_marks=True
            )
        else:
            payload = {
                "schedule_id": ALWAYS_EDITABLE,
                "name": "Мои",
                "version": 0,
                "groups": [],
            }
            self._conn.execute(
                """DELETE FROM lessons
                   WHERE group_id IN (SELECT id FROM groups WHERE schedule_id=?)""",
                (ALWAYS_EDITABLE,),
            )
            self._conn.execute(
                "DELETE FROM groups WHERE schedule_id=?", (ALWAYS_EDITABLE,)
            )
            self._conn.execute(
                """INSERT INTO schedules (id, name, version, dirty, deleted)
                   VALUES (?, ?, 0, 0, 0)
                   ON CONFLICT(id) DO UPDATE SET
                       name=excluded.name,
                       version=0,
                       dirty=0,
                       deleted=0""",
                (payload["schedule_id"], payload["name"]),
            )
            self._conn.commit()
        payload["mark_week"] = current_mark_week()
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_name(destination.name + ".tmp")
        try:
            with temporary.open("w", encoding="utf-8") as file:
                json.dump(payload, file, ensure_ascii=False, indent=2)
                file.write("\n")
            temporary.replace(destination)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise

    def _schedule_payload(
        self, schedule_id: str, include_deleted: bool,
        include_marks: bool = False,
    ) -> dict[str, Any]:
        schedule = self.schedules.get(schedule_id)
        if schedule is None:
            raise ValueError(f"Расписание {schedule_id!r} не найдено")

        groups_query = "SELECT * FROM groups WHERE schedule_id=?"
        if not include_deleted:
            groups_query += " AND deleted=0"
        groups_query += " ORDER BY name"
        group_rows = self._conn.execute(groups_query, (schedule_id,)).fetchall()

        group_payloads = []
        for group in group_rows:
            lesson_query = "SELECT * FROM lessons WHERE group_id=?"
            if not include_deleted:
                lesson_query += " AND deleted=0"
            lesson_query += " ORDER BY day_of_week, from_time"
            lesson_rows = self._conn.execute(lesson_query, (group["id"],)).fetchall()
            days: dict[str, list[dict[str, Any]]] = {}
            for lesson in lesson_rows:
                lesson_id = (
                    lesson["server_id"] or lesson["id"]
                    if schedule.id != ALWAYS_EDITABLE
                    else lesson["id"]
                )
                item = {
                    "id": lesson_id,
                    "subject": lesson["subject"],
                    "classroom": lesson["classroom"] or "",
                    "from_time": lesson["from_time"],
                    "to_time": lesson["to_time"],
                    "teacher": lesson["teacher"] or "",
                    "week_parity": lesson["week_parity"],
                    "version": lesson["base_version"],
                }
                if (
                    schedule.id != ALWAYS_EDITABLE
                    and lesson["server_id"] is not None
                ):
                    item["server_id"] = lesson["server_id"]
                if include_marks:
                    item["marked"] = bool(lesson["marked"])
                if include_deleted:
                    item["deleted"] = bool(lesson["deleted"])
                days.setdefault(lesson["day_of_week"], []).append(item)

            group_item = {
                "id": group["id"],
                "name": group["name"],
                "has_week_parity": bool(group["has_week_parity"]),
                "version": group["version"],
                "days": days,
            }
            if include_deleted:
                group_item["deleted"] = bool(group["deleted"])
            group_payloads.append(group_item)

        payload = {
            "schedule_id": schedule.id,
            "version": schedule.version,
            "name": schedule.name,
            "groups": group_payloads,
        }
        if include_deleted:
            payload["deleted"] = schedule.deleted
        return payload

    def _has_dirty_groups_in_schedule(self, schedule_id: str) -> bool:
        row = self._conn.execute(
            """SELECT 1
               FROM groups g
               LEFT JOIN lessons l ON l.group_id=g.id
               WHERE g.schedule_id=? AND (g.dirty=1 OR l.dirty=1)
               LIMIT 1""",
            (schedule_id,),
        ).fetchone()
        return row is not None

    def _build_push_worker(
        self,
        schedule_id: str,
        group_id: str,
        *,
        is_delete: bool,
        expected_version: int,
        token: str,
    ) -> NetworkWorker:
        url = (
            f"/schedules/{quote(schedule_id, safe='')}"
            f"/groups/{quote(group_id, safe='')}"
        )
        headers = {
            "Authorization": f"Bearer {token}",
            "X-Expected-Version": str(expected_version),
        }
        if is_delete:
            return NetworkWorker(url, HTTP.DELETE, headers=headers)
        headers["Content-Type"] = "application/json"
        return NetworkWorker(
            url,
            HTTP.PUT,
            self._group_payload(schedule_id, group_id),
            headers=headers,
        )

    def push_all_to_server(self):
        if self._push_context is not None:
            return

        schedule_ids = self.schedules._dirty_server_schedule_ids()

        if not schedule_ids:
            self.syncFinished.emit(True, "Нет изменений для сохранения.")
            return

        token = settings.access_token
        if not token:
            self.syncFinished.emit(False, "Нет токена авторизации для сохранения изменений.")
            return

        try:
            group_ids = self.groups.list_dirty_or_with_dirty_lessons()
            jobs: list[tuple[tuple[str, str], bool, list[str], NetworkWorker]] = []
            for group_id in group_ids:
                group = self.groups.get(group_id)
                if group is None:
                    continue
                key = (group.schedule_id, group.id)
                is_delete = group.deleted
                dirty_lesson_ids = [
                    lesson.id for lesson in self.lessons.list_dirty_for_group(group_id)
                ]
                worker = self._build_push_worker(
                    group.schedule_id,
                    group_id,
                    is_delete=is_delete,
                    expected_version=group.version,
                    token=token,
                )
                jobs.append((key, is_delete, dirty_lesson_ids, worker))

            if not jobs:
                for schedule_id in schedule_ids:
                    self.schedules.mark_synced(schedule_id)
                self.syncFinished.emit(True, "Нет изменений для сохранения.")
                return

            self._push_context = {}
            self._push_map = {}
            self._push_versions = {}
            self._push_errors = []
            self._push_non_conflict_errors = []
            self._push_conflicts = []
            self._push_retries = {}
            self._push_auth_failed = False
            self.last_push_conflicts_only = False
            self._push_workers_last = len(jobs)

            for key, is_delete, dirty_lesson_ids, worker in jobs:
                self._push_context[key[1]] = dirty_lesson_ids
                self._push_map[key] = False
                worker_manager.run(
                    worker,
                    lambda response, key=key, deleted=is_delete: self._on_push_success(
                        response, key, deleted
                    ),
                    lambda error, key=key, deleted=is_delete: self._on_push_error(
                        error, key, deleted
                    ),
                )
        except Exception as e:
            self._push_context = None
            self._push_versions.clear()
            self._push_errors.clear()
            self._push_non_conflict_errors.clear()
            self._push_conflicts.clear()
            self._push_retries.clear()
            self._push_auth_failed = False
            self._push_workers_last = 0
            self.last_push_conflicts_only = False
            self.syncFinished.emit(False, str(e))

    @staticmethod
    def _extract_response_lesson_versions(response: dict[str, Any]) -> dict[str, int]:
        versions: dict[str, int] = {}
        days = response.get("days")
        if not isinstance(days, dict):
            return versions
        for lessons in days.values():
            if not isinstance(lessons, list):
                continue
            for item in lessons:
                if isinstance(item, dict) and item.get("id") is not None:
                    try:
                        versions[str(item["id"])] = int(item.get("version", 0))
                    except (TypeError, ValueError):
                        continue
        return versions

    def _on_push_success(self, response: Any, key: tuple[str, str], deleted: bool = False):
        schedule_id, group_id = key
        self._push_map[key] = True
        self._push_workers_last -= 1

        try:
            if deleted:
                self.groups.delete(group_id)
                if not self._has_dirty_groups_in_schedule(schedule_id):
                    schedule = self.schedules.get(schedule_id)
                    max_version = self._push_versions.get(schedule_id)
                    if schedule is not None and max_version is not None:
                        self.schedules.mark_synced(
                            schedule_id, max(schedule.version, max_version)
                        )
                    else:
                        self.schedules.mark_synced(schedule_id)
            else:
                if not isinstance(response, dict):
                    raise ValueError(
                        "Сервер вернул некорректный ответ при сохранении группы."
                    )
                base_version = int(response.get("version", 0))
                lesson_versions = self._extract_response_lesson_versions(response)
                self._push_versions[schedule_id] = max(
                    self._push_versions.get(schedule_id, 0), base_version
                )
                self.groups.mark_synced(group_id, base_version)
                lesson_ids = (
                    self._push_context.get(group_id, [])
                    if self._push_context is not None
                    else []
                )
                for lesson_id in lesson_ids:
                    lesson = self.lessons.get(lesson_id)
                    if lesson is None:
                        continue
                    server_id = lesson.server_id or lesson_id
                    l_ver = lesson_versions.get(server_id, base_version) or base_version
                    self.lessons.mark_synced(lesson_id, server_id, l_ver)
                self.lessons.purge_deleted_synced(group_id)
                schedule = self.schedules.get(schedule_id)
                if schedule is not None and not self._has_dirty_groups_in_schedule(schedule_id):
                    self.schedules.mark_synced(
                        schedule_id,
                        max(schedule.version, self._push_versions.get(schedule_id, base_version)),
                    )
        except Exception as e:
            self._push_errors.append(str(e))
            self._push_non_conflict_errors.append(str(e))
        finally:
            if self._push_context is not None:
                self._push_context.pop(group_id, None)
            self._finish_push_if_done()

    def _on_push_error(self, error: Any, key: tuple[str, str], deleted: bool = False):
        schedule_id, group_id = key
        if (
            deleted
            and isinstance(error, dict)
            and error.get("status_code") == 404
            and "group not found" in str(error.get("detail", "")).lower()
        ):
            self._on_push_success({}, key, deleted=True)
            return

        if isinstance(error, dict) and error.get("status_code") == 409:
            if self._handle_push_conflict(error, key, deleted):
                return

        self._push_workers_last -= 1
        if self._push_context is not None:
            self._push_context.pop(group_id, None)
        self._push_map.pop(key, None)

        if isinstance(error, dict) and error.get("status_code") == 401:
            self._push_auth_failed = True
        message, _ = parse_error(error)
        self._push_errors.append(message)
        self._push_non_conflict_errors.append(message)
        self._finish_push_if_done()

    def _handle_push_conflict(
        self, error: dict[str, Any], key: tuple[str, str], deleted: bool
    ) -> bool:
        """Handle HTTP 409 from server by merging non-overlapping edits.

        Returns True if the conflict was fully handled (either via automatic
        retry or by recording conflicts and finishing the worker slot).
        """
        schedule_id, group_id = key
        group = self.groups.get(group_id)
        if error.get("duplicate_name"):
            self._push_workers_last -= 1
            if self._push_context is not None:
                self._push_context.pop(group_id, None)
            self._push_map.pop(key, None)
            name_label = error.get("current_name") or (
                group.name if group is not None else group_id
            )
            msg = (
                f"Группа «{name_label}» уже существует в этом расписании. "
                "Переименуйте её или обновите расписание."
            )
            self._push_errors.append(msg)
            self._push_non_conflict_errors.append(msg)
            self._finish_push_if_done()
            return True

        if error.get("deleted"):
            # Group was deleted on the server while this admin edited it.
            # Keep local edits intact (version=0, dirty=1) and alert the admin.
            if group is not None:
                self._conn.execute(
                    "UPDATE groups SET version=0, dirty=1 WHERE id=?",
                    (group_id,),
                )
                self._conn.execute(
                    "UPDATE lessons SET server_id=NULL, base_version=0, dirty=1 WHERE group_id=? AND deleted=0",
                    (group_id,),
                )
                self._conn.commit()
                self._push_conflicts.append(
                    SyncConflict(
                        entity_type="group",
                        entity_id=group_id,
                        name=group.name,
                        server_payload={"id": group_id, "deleted": True},
                        schedule_id=schedule_id,
                        group_id=group_id,
                        local_payload={"id": group_id, "name": group.name},
                        kind="edit_vs_delete",
                    )
                )
            self._push_workers_last -= 1
            if self._push_context is not None:
                self._push_context.pop(group_id, None)
            self._push_map.pop(key, None)
            self._push_errors.append(
                "Группа была удалена другим администратором на сервере. "
                "Выберите в окне конфликтов, воссоздать её или принять удаление."
            )
            self.groupsChanged.emit(schedule_id)
            self._finish_push_if_done()
            return True

        current_group = error.get("current_group")
        if not isinstance(current_group, dict):
            return False

        try:
            merge_result = merge_server_group_json(
                self._conn, schedule_id, current_group
            )
            self._conn.commit()
        except Exception as e:
            self._push_workers_last -= 1
            if self._push_context is not None:
                self._push_context.pop(group_id, None)
            self._push_map.pop(key, None)
            msg = f"Ошибка слияния изменений: {e}"
            self._push_errors.append(msg)
            self._push_non_conflict_errors.append(msg)
            self._finish_push_if_done()
            return True

        self.groupsChanged.emit(schedule_id)

        retries = self._push_retries.get(key, 0)
        if not merge_result.conflicts and not deleted and retries < self.MAX_CONFLICT_RETRIES:
            token = settings.access_token
            updated_group = self.groups.get(group_id)
            if token and updated_group is not None:
                self._push_retries[key] = retries + 1
                dirty_lesson_ids = [
                    lesson.id for lesson in self.lessons.list_dirty_for_group(group_id)
                ]
                if self._push_context is not None:
                    self._push_context[group_id] = dirty_lesson_ids
                retry_worker = self._build_push_worker(
                    schedule_id,
                    group_id,
                    is_delete=False,
                    expected_version=updated_group.version,
                    token=token,
                )
                worker_manager.run(
                    retry_worker,
                    lambda response, key=key: self._on_push_success(
                        response, key, False
                    ),
                    lambda err, key=key: self._on_push_error(
                        err, key, False
                    ),
                )
                return True

        if merge_result.conflicts:
            self._push_conflicts.extend(merge_result.conflicts)
        self._push_workers_last -= 1
        if self._push_context is not None:
            self._push_context.pop(group_id, None)
        self._push_map.pop(key, None)
        if merge_result.conflicts:
            self._push_errors.append(
                "Обнаружен конфликт одновременного редактирования с другим администратором. "
                "Неконфликтующие изменения объединены."
            )
        else:
            message, _ = parse_error(error)
            self._push_errors.append(message)
            self._push_non_conflict_errors.append(message)
        self._finish_push_if_done()
        return True

    def resolve_conflicts(
        self, resolutions: list[tuple[SyncConflict, str]]
    ) -> bool:
        """Apply per-conflict user choices ('local' or 'server').

        Returns True if any server schedule still has unsynced local changes.
        """
        affected_schedules: set[str] = set()
        affected_groups: set[str] = set()

        for conflict, choice in resolutions:
            if choice not in {"local", "server"}:
                continue
            schedule_id = conflict.schedule_id
            group_id = conflict.group_id or (
                conflict.entity_id if conflict.entity_type == "group" else ""
            )
            if not schedule_id and group_id:
                row = self._conn.execute(
                    "SELECT schedule_id FROM groups WHERE id=?", (group_id,)
                ).fetchone()
                if row is not None:
                    schedule_id = str(row["schedule_id"])
            if schedule_id:
                affected_schedules.add(schedule_id)

            if conflict.entity_type == "group":
                gid = conflict.entity_id
                if choice == "server":
                    if conflict.server_payload.get("deleted"):
                        self._conn.execute("DELETE FROM groups WHERE id=?", (gid,))
                    else:
                        server_name = str(conflict.server_payload.get("name", ""))
                        self._conn.execute(
                            "UPDATE groups SET name=?, dirty=0, deleted=0 WHERE id=?",
                            (server_name, gid),
                        )
                else:
                    if conflict.kind == "delete_vs_edit":
                        server_ver = conflict.server_payload.get("version")
                        if server_ver is not None:
                            self._conn.execute(
                                "UPDATE groups SET deleted=1, dirty=1, version=? WHERE id=?",
                                (int(server_ver), gid),
                            )
                        else:
                            self._conn.execute(
                                "UPDATE groups SET deleted=1, dirty=1 WHERE id=?",
                                (gid,),
                            )
                    elif conflict.server_payload.get("deleted"):
                        self._conn.execute(
                            "UPDATE groups SET version=0, dirty=1, deleted=0 WHERE id=?",
                            (gid,),
                        )
                        self._conn.execute(
                            """UPDATE lessons
                               SET server_id=NULL, base_version=0, dirty=1
                               WHERE group_id=? AND deleted=0""",
                            (gid,),
                        )
                    else:
                        self._conn.execute(
                            "UPDATE groups SET dirty=1, deleted=0 WHERE id=?",
                            (gid,),
                        )

            elif conflict.entity_type == "lesson":
                lid = conflict.entity_id
                if not group_id:
                    row = self._conn.execute(
                        "SELECT group_id FROM lessons WHERE id=?", (lid,)
                    ).fetchone()
                    if row is not None:
                        group_id = str(row["group_id"])
                if group_id:
                    affected_groups.add(group_id)

                if choice == "server":
                    if conflict.server_payload.get("deleted"):
                        self._conn.execute("DELETE FROM lessons WHERE id=?", (lid,))
                    else:
                        sp = conflict.server_payload
                        server_id = str(sp.get("server_id") or sp.get("id") or lid)
                        server_ver = int(sp.get("version", 0))
                        day_of_week = sp.get("day_of_week")
                        if day_of_week is None:
                            row = self._conn.execute(
                                "SELECT day_of_week FROM lessons WHERE id=?", (lid,)
                            ).fetchone()
                            day_of_week = (
                                row["day_of_week"] if row is not None else "monday"
                            )
                        self._conn.execute(
                            """UPDATE lessons SET
                               server_id=?, day_of_week=?, week_parity=?,
                               subject=?, classroom=?, from_time=?, to_time=?,
                               teacher=?, base_version=?, dirty=0, deleted=0
                               WHERE id=?""",
                            (
                                server_id,
                                str(day_of_week),
                                str(sp.get("week_parity", "all")),
                                str(sp.get("subject", "")),
                                sp.get("classroom"),
                                str(sp.get("from_time", "00:00")),
                                str(sp.get("to_time", "01:00")),
                                sp.get("teacher"),
                                server_ver,
                                lid,
                            ),
                        )
                else:
                    if conflict.kind == "delete_vs_edit":
                        server_ver = int(conflict.server_payload.get("version", 0))
                        self._conn.execute(
                            """UPDATE lessons
                               SET deleted=1, dirty=1, base_version=?
                               WHERE id=?""",
                            (server_ver, lid),
                        )
                    elif conflict.server_payload.get("deleted"):
                        self._conn.execute(
                            """UPDATE lessons
                               SET server_id=NULL, dirty=1, deleted=0
                               WHERE id=?""",
                            (lid,),
                        )
                    else:
                        self._conn.execute(
                            "UPDATE lessons SET dirty=1, deleted=0 WHERE id=?",
                            (lid,),
                        )

        for gid in affected_groups:
            group = self.groups.get(gid)
            if group is not None and not group.deleted:
                row = self._conn.execute(
                    """SELECT 1 FROM lessons
                       WHERE group_id=? AND deleted=0 AND week_parity<>'all'
                       LIMIT 1""",
                    (gid,),
                ).fetchone()
                self._conn.execute(
                    "UPDATE groups SET has_week_parity=? WHERE id=?",
                    (int(row is not None), gid),
                )

        self._conn.commit()

        for sid in affected_schedules:
            if not self._has_dirty_groups_in_schedule(sid):
                self.schedules.mark_synced(sid)
            self.groupsChanged.emit(sid)

        return self.has_any_unsynced()

    def _finish_push_if_done(self) -> None:
        if self._push_workers_last > 0:
            return
        errors = list(self._push_errors)
        non_conflict_errors = list(self._push_non_conflict_errors)
        conflicts = list(self._push_conflicts)
        auth_failed = self._push_auth_failed
        self.last_push_conflicts_only = bool(conflicts) and not non_conflict_errors
        self._push_context = None
        self._push_versions.clear()
        self._push_errors.clear()
        self._push_non_conflict_errors.clear()
        self._push_conflicts.clear()
        self._push_retries.clear()
        self._push_auth_failed = False
        self._push_workers_last = 0
        if errors:
            message = "\n".join(errors)
            self.syncFinished.emit(False, message)
            if auth_failed:
                self.authenticationFailed.emit(message)
        else:
            self.syncFinished.emit(True, "Изменения сохранены на сервере.")
        if conflicts:
            self.conflictsDetected.emit(conflicts)

    def _group_payload(self, schedule_id: str, group_id: str) -> dict[str, Any]:
        """Return a complete server Group document, omitting local deletions."""
        schedule = self._schedule_payload(
            schedule_id, include_deleted=False, include_marks=False
        )
        group = next(
            (item for item in schedule["groups"] if item["id"] == group_id),
            None,
        )
        if group is None:
            raise ValueError(f"Группа {group_id!r} не найдена для отправки")
        return group

    @staticmethod
    def _returned_schedules(response: Any) -> dict[str, dict[str, Any]]:
        if isinstance(response, list):
            schedules = response
        elif isinstance(response, dict):
            schedules = response.get("schedules")
            if schedules is None and (
                "schedule_id" in response or "id" in response
            ):
                schedules = [response]
        else:
            return {}
        if not isinstance(schedules, list):
            return {}
        return {
            str(schedule.get("schedule_id", schedule.get("id"))): schedule
            for schedule in schedules
            if isinstance(schedule, dict)
            and schedule.get("schedule_id", schedule.get("id")) is not None
        }


schedule_service = ScheduleService(connection)


def current_mark_week() -> str:
    iso = date.today().isocalendar()
    return f"{iso.year}-W{iso.week:02d}"
