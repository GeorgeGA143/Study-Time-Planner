import json
import sqlite3
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import quote

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from app.core.constants import (
    ALWAYS_EDITABLE,
    APP_DIR,
    AUTH_LEVEL,
    DAYS,
    DEFAULT_SCHEDULE_JSON_PATH,
    HTTP,
    MAIN_ROUTES,
)
from app.core.settings import settings
from app.database.dataclasses import User
from app.database.main import connection
from app.database.repositories import LessonRepository
from app.database.service import ScheduleService, current_mark_week
from app.database.sync import (
    SyncConflict,
    apply_local_schedule_json,
    apply_schedule_json,
    merge_server_group_json,
    reconcile_remote_schedules,
)
from app.network.workers import NetworkWorker, worker_manager
from app.utility.other import parse_error


class DataLoader(QObject):
    loaded = pyqtSignal(list)
    marksLoaded = pyqtSignal()
    failed = pyqtSignal(str)
    authenticationFailed = pyqtSignal(str)
    needsLocal = pyqtSignal(str, bool)
    conflictsDetected = pyqtSignal(list)

    USER_URL = MAIN_ROUTES[1] + "/my"
    MARKS_URL = "/attendance"

    def __init__(self, parent=None, conn: sqlite3.Connection | None = None):
        super().__init__(parent)
        self._conn = conn
        self._role = AUTH_LEVEL.NONE
        self._token = ""
        self._user_schedule_ids: list[str] = []
        self._marks_loaded_date = None
        self._date_timer = QTimer(self)
        self._date_timer.setInterval(60_000)
        self._date_timer.timeout.connect(self._reload_marks_after_date_change)
        self._date_timer.start()
        self._generation = 0
        self._batch: dict[str, Any] | None = None

    def reset(self) -> None:
        self._generation += 1
        self._batch = None
        self._role = AUTH_LEVEL.NONE
        self._token = ""
        self._user_schedule_ids = []
        self._marks_loaded_date = None

    def _auth_headers(self) -> dict[str, str]:
        token = settings.access_token or self._token
        return {"Authorization": f"Bearer {token}"}

    def load(self, role: AUTH_LEVEL | int | str, token: str = ""):
        level = self._auth_level(role)
        self._generation += 1
        self._batch = None
        self._user_schedule_ids = []
        self._marks_loaded_date = None
        self._role = level
        self._token = token
        gen = self._generation
        if level == AUTH_LEVEL.NONE:
            self.load_local_only()
            return
        if level == AUTH_LEVEL.OWNER:
            if not (settings.access_token or token):
                self.authenticationFailed.emit(
                    "Для загрузки данных владельца отсутствует токен авторизации."
                )
                return
            worker = NetworkWorker(
                MAIN_ROUTES[0],
                HTTP.GET,
                headers=self._auth_headers()
            )
            worker_manager.run(
                worker,
                lambda resp, g=gen: self._on_owner_loaded(resp, g),
                lambda err, g=gen: self._on_error(err, g),
            )
            return

        if not token:
            self.authenticationFailed.emit(
                "Для загрузки расписания отсутствует токен авторизации."
            )
            return

        if level == AUTH_LEVEL.USER:
            self.load_local_only()

        worker = NetworkWorker(
            self.USER_URL if level == AUTH_LEVEL.USER else MAIN_ROUTES[1],
            HTTP.GET, headers=self._auth_headers()
        )
        worker_manager.run(
            worker,
            lambda resp, g=gen: self._on_server_data(resp, g),
            lambda err, g=gen: self._on_error(err, g),
        )

    @property
    def _db(self) -> sqlite3.Connection:
        return connection if self._conn is None else self._conn

    def _has_local_schedule_in_db(self) -> bool:
        try:
            row = self._db.execute(
                "SELECT 1 FROM schedules WHERE id=? AND deleted=0 LIMIT 1",
                (ALWAYS_EDITABLE,),
            ).fetchone()
            return row is not None
        except sqlite3.OperationalError:
            return False

    def load_local_only(self, safe: bool = False):
        raw_path = str(settings.schedule_json_path).strip()
        path = Path(raw_path).expanduser() if raw_path else DEFAULT_SCHEDULE_JSON_PATH
        if not path.is_absolute():
            path = APP_DIR / path

        if safe:
            try:
                if path.is_dir():
                    path = path / "schedule.json"
                ScheduleService(self._db).save_local_schedule_json(path)
                settings.schedule_json_path = str(path)
            except Exception as e:
                self.failed.emit(f"Не удалось создать файл расписания: {e}")
                return
            self.loaded.emit([ALWAYS_EDITABLE])
            return

        if not path.is_file():
            self.needsLocal.emit("missing", self._has_local_schedule_in_db())
            return

        try:
            with path.open("r", encoding="utf-8") as file:
                payload = json.load(file)
            if (
                isinstance(payload, dict)
                and not any(
                    key in payload
                    for key in ("schedule_id", "id", "schedules", "schedule")
                )
            ):
                payload["schedule_id"] = ALWAYS_EDITABLE
            schedules = self._extract_schedules(payload)
            if len(schedules) != 1:
                raise ValueError("локальный JSON должен содержать одно расписание")
            payload = schedules[0]
            payload["schedule_id"] = ALWAYS_EDITABLE
            stale_marks_reset = self._reset_stale_local_marks(payload)
            schedule_ids = self._save_payload(payload, local_schedule=True)
            settings.schedule_json_path = str(path)
        except (
            OSError,
            UnicodeDecodeError,
            json.JSONDecodeError,
            ValueError,
            TypeError,
            KeyError,
        ):
            self.needsLocal.emit("corrupted", self._has_local_schedule_in_db())
            return
        except Exception as e:
            self.failed.emit(f"Не удалось загрузить расписание из JSON: {e}")
            return

        if stale_marks_reset:
            temporary = path.with_name(path.name + ".tmp")
            try:
                with temporary.open("w", encoding="utf-8") as file:
                    json.dump(payload, file, ensure_ascii=False, indent=2)
                    file.write("\n")
                temporary.replace(path)
            except Exception as e:
                temporary.unlink(missing_ok=True)
                self.failed.emit(
                    f"Не удалось обновить отметки в файле расписания: {e}"
                )
                return

        self.loaded.emit(schedule_ids)

    def _on_server_data(self, response: Any, gen: int | None = None):
        if gen is not None and gen != self._generation:
            return
        if self._role == AUTH_LEVEL.ADMIN:
            self._on_admin_list(response, gen)
            return
        if not isinstance(response, dict):
            self.failed.emit("Не удалось применить расписание с сервера: ожидался JSON-объект")
            return
        try:
            schedule_ids = self._save_payload(response, full_collection=True)
        except Exception as e:
            self.failed.emit(f"Не удалось применить расписание с сервера: {e}")
            return

        semester_start = response.get("semester_start")
        if isinstance(semester_start, str):
            try:
                semester_start = date.fromisoformat(semester_start)
            except ValueError:
                semester_start = None
        settings.semester_params = {
            "tz": response.get("timezone", ""),
            "start": semester_start or date.today().replace(month=9, day=1),
        }
        self.loaded.emit(schedule_ids)
        if self._role == AUTH_LEVEL.USER:
            self._user_schedule_ids = schedule_ids
            self._load_server_marks()

    # ADMIN
    def _on_admin_list(self, response: Any, gen: int | None = None) -> None:
        if gen is not None and gen != self._generation:
            return
        current_gen = self._generation if gen is None else gen
        try:
            if isinstance(response, dict):
                response = response.get("schedules", [])
            ids = [
                str(meta.get("schedule_id", meta.get("id")))
                for meta in response
            ]
        except (AttributeError, TypeError) as e:
            self.failed.emit(f"Некорректный список расписаний: {e}")
            return

        ids = [i for i in dict.fromkeys(ids) if i != "None" and i != ALWAYS_EDITABLE]
        self._batch = {
            "gen": current_gen,
            "pending": len(ids),
            "schedules": [],
            "errors": [],
            "auth_failed": False,
        }
        if not ids:
            self._finish_admin_batch()
            return
        for schedule_id in ids:
            self._fetch_schedule(schedule_id, current_gen)

    def _fetch_schedule(self, schedule_id: str, gen: int) -> None:
        worker = NetworkWorker(
            f"{MAIN_ROUTES[1]}/{quote(schedule_id, safe='')}",  
            HTTP.GET,
            headers=self._auth_headers(),
        )
        worker_manager.run(
            worker,
            lambda data, g=gen: self._on_schedule_fetched(g, data),
            lambda err, g=gen, sid=schedule_id: self._on_schedule_error(g, sid, err),
        )

    def _batch_active(self, gen: int) -> bool:
        return self._batch is not None and self._batch["gen"] == gen == self._generation

    def _on_schedule_fetched(self, gen: int, data: Any) -> None:
        if not self._batch_active(gen):
            return
        self._batch["schedules"].append(data)
        self._batch_step()

    def _on_schedule_error(self, gen: int, schedule_id: str, error: Any) -> None:
        if not self._batch_active(gen):
            return
        message, _ = parse_error(error)
        if isinstance(error, dict) and error.get("status_code") == 401:
            self._batch["auth_failed"] = True
        self._batch["errors"].append(f"{schedule_id}: {message}")
        self._batch_step()

    def _batch_step(self) -> None:
        self._batch["pending"] -= 1
        if self._batch["pending"] == 0:
            self._finish_admin_batch()

    def _finish_admin_batch(self) -> None:
        batch, self._batch = self._batch, None
        errors = batch["errors"]
        if batch["auth_failed"]:
            self.authenticationFailed.emit("Сессия истекла, войдите снова.")
            return
        try:
            # reconcile (удаление пропавших локально) только если загрузили всё
            schedule_ids = self._save_payload(
                batch["schedules"], full_collection=not errors
            )
        except Exception as e:
            self.failed.emit(f"Не удалось применить расписания с сервера: {e}")
            return
        if errors:
            cached_rows = self._db.execute(
                "SELECT id FROM schedules WHERE id<>? AND deleted=0 ORDER BY id",
                (ALWAYS_EDITABLE,),
            ).fetchall()
            cached_ids = [str(row[0]) for row in cached_rows]
            schedule_ids = list(dict.fromkeys([*schedule_ids, *cached_ids]))
            self.failed.emit("Не загружены расписания:\n" + "\n".join(errors))
        self.loaded.emit(schedule_ids)

    def _on_owner_loaded(self, response, gen: int | None = None):
        if gen is not None and gen != self._generation:
            return
        if not isinstance(response, list):
            self.failed.emit("Некорректный формат ответа сервера")
            return

        current_gen = self._generation if gen is None else gen
        worker = NetworkWorker(MAIN_ROUTES[1], HTTP.GET, headers=self._auth_headers())
        worker_manager.run(
            worker,
            lambda resp, us=response, g=current_gen: self._on_schedules_fetched_for_owner(resp, us, g),
            lambda err, g=current_gen: self._on_error(err, g),
        )

    def _on_schedules_fetched_for_owner(self, response, pass_on, gen: int | None = None):
        if gen is not None and gen != self._generation:
            return
        if not isinstance(response, list):
            self.failed.emit("Некоректный ответ сервера")
            return

        schedules: dict[str, dict[str, Any]] = {}
        for meta in response:
            if not isinstance(meta, dict):
                self.failed.emit("Некорректный элемент списка расписаний")
                return
            schedule_id = meta.get("schedule_id", meta.get("id"))
            if not schedule_id:
                self.failed.emit("У расписания отсутствует id")
                return
            schedule = dict(meta)
            schedule["schedule_id"] = str(schedule_id)
            group_ids = schedule.get("group_ids", {})
            schedule["groups"] = (
                list(group_ids.items()) if isinstance(group_ids, dict) else []
            )
            schedules[str(schedule_id)] = schedule

        payload = [schedules, self._users_to_dataclass(pass_on)]

        # owner_data.save_schedule_metas(payload)
        self.loaded.emit(payload)

    # MARKS
    def _load_server_marks(self) -> None:
        token = settings.access_token
        if not token or self._role != AUTH_LEVEL.USER:
            return
        self._token = token
        gen = self._generation
        self._marks_loaded_date = date.today()
        worker = NetworkWorker(
            f"{self.MARKS_URL}/me?day={date.today()!s}",
            HTTP.GET,
            headers=self._auth_headers(),
        )
        worker_manager.run(
            worker,
            lambda resp, g=gen: self._on_server_marks(resp, g),
            lambda err, g=gen: self._on_server_marks_error(err, g),
        )

    def _reload_marks_after_date_change(self) -> None:
        if (
            self._role == AUTH_LEVEL.USER
            and settings.access_token
            and self._user_schedule_ids
            and self._marks_loaded_date != date.today()
        ):
            self._load_server_marks()

    def _on_server_marks(self, response: Any, gen: int | None = None) -> None:
        if gen is not None and gen != self._generation:
            return
        day = DAYS[date.today().weekday()][0]
        repository = LessonRepository(self._db)
        lessons = repository.list_for_day(day, schedule_ids=self._user_schedule_ids)
        try:
            updates = self._extract_mark_updates(response, lessons)
        except TypeError as e:
            self.failed.emit(f"Некорректный ответ сервера с отметками: {e}")
            return
        for lesson_id, marked in updates.items():
            repository.mark_visited(lesson_id, marked)
        self.marksLoaded.emit()

    def _on_server_marks_error(self, error: Any, gen: int | None = None) -> None:
        if gen is not None and gen != self._generation:
            return
        message, _ = parse_error(error)
        if isinstance(error, dict) and error.get("status_code") == 401:
            self.authenticationFailed.emit(message)
            return
        self.failed.emit(f"Не удалось загрузить отметки: {message}")

    # MAIN
    def _save_payload(
        self, payload: Any, *, full_collection: bool = False,
        local_schedule: bool = False, admin_list: bool = False
    ) -> list[str]:
        schedules = self._extract_schedules(payload)
        if local_schedule:
            if len(schedules) != 1:
                raise ValueError("Локальный JSON должен содержать одно расписание")
            result = apply_local_schedule_json(self._db, schedules[0])
            self._db.commit()
            if result.conflicts:
                self.conflictsDetected.emit(result.conflicts)
            return [ALWAYS_EDITABLE]

        server_schedules = [
            schedule for schedule in schedules
            if str(schedule["schedule_id"]) != ALWAYS_EDITABLE
        ]
        server_returned_local_id = len(server_schedules) != len(schedules)
        conflicts: list[SyncConflict] = []
        for schedule in server_schedules:
            sid = str(schedule["schedule_id"])
            dirty_group_rows = self._db.execute(
                """SELECT DISTINCT g.id
                   FROM groups g
                   LEFT JOIN lessons l ON l.group_id=g.id
                   WHERE g.schedule_id=? AND (g.dirty=1 OR l.dirty=1)""",
                (sid,),
            ).fetchall()
            dirty_group_ids = {str(row[0]) for row in dirty_group_rows}
            if dirty_group_ids and isinstance(schedule.get("groups"), list):
                clean_groups = []
                dirty_payloads = []
                for group_item in schedule["groups"]:
                    if (
                        isinstance(group_item, dict)
                        and str(group_item.get("id")) in dirty_group_ids
                    ):
                        dirty_payloads.append(group_item)
                    else:
                        clean_groups.append(group_item)
                clean_schedule = {**schedule, "groups": clean_groups}
                result = apply_schedule_json(
                    self._db, clean_schedule, full_snapshot=False
                )
                conflicts.extend(result.conflicts)
                for group_item in dirty_payloads:
                    merged = merge_server_group_json(self._db, sid, group_item)
                    conflicts.extend(merged.conflicts)
            else:
                result = apply_schedule_json(
                    self._db, schedule, full_snapshot=True
                )
                conflicts.extend(result.conflicts)
        schedule_ids = [str(schedule["schedule_id"]) for schedule in server_schedules]
        if full_collection and not server_returned_local_id:
            conflicts.extend(
                reconcile_remote_schedules(self._db, set(schedule_ids))
            )
        self._db.commit()
        if conflicts:
            self.conflictsDetected.emit(conflicts)
        if server_returned_local_id:
            self.failed.emit(
                "Сервер вернул зарезервированный id *my*. "
                "Эта запись проигнорирована, локальное расписание не изменено."
            )
        return schedule_ids

    def _on_error(self, error: Any, gen: int | None = None):
        if gen is not None and gen != self._generation:
            return
        message, _ = parse_error(error)
        if isinstance(error, dict) and error.get("status_code") == 401:
            self.authenticationFailed.emit(message)
            return
        self.failed.emit(message)

    @staticmethod
    def _auth_level(role: AUTH_LEVEL | int | str) -> AUTH_LEVEL:
        if isinstance(role, AUTH_LEVEL):
            return role
        if isinstance(role, int):
            try:
                return AUTH_LEVEL(role)
            except ValueError as e:
                raise ValueError(f"неизвестная роль: {role}") from e

        role_name = str(role).strip().lower()
        named_roles = {
            "none": AUTH_LEVEL.NONE,
            "user": AUTH_LEVEL.USER,
            "admin": AUTH_LEVEL.ADMIN,
            "owner": AUTH_LEVEL.OWNER,
        }
        if role_name in named_roles:
            return named_roles[role_name]
        try:
            return AUTH_LEVEL(int(role_name))
        except (ValueError, TypeError) as e:
            raise ValueError(f"неизвестная роль: {role}") from e

    @staticmethod
    def _reset_stale_local_marks(payload: Any) -> bool:
        if isinstance(payload, list):
            schedules = payload
        elif isinstance(payload, dict) and isinstance(payload.get("schedules"), list):
            schedules = payload["schedules"]
        elif isinstance(payload, dict) and isinstance(payload.get("schedule"), dict):
            schedules = [payload["schedule"]]
        elif isinstance(payload, dict) and ("schedule_id" in payload or "id" in payload):
            schedules = [payload]
        else:
            return False

        changed = False
        week = current_mark_week()
        for schedule in schedules:
            if not isinstance(schedule, dict):
                continue
            schedule_id = schedule.get("schedule_id", schedule.get("id"))
            if str(schedule_id) != ALWAYS_EDITABLE:
                continue
            if schedule.get("mark_week") == week:
                continue
            for group in schedule.get("groups", []):
                if not isinstance(group, dict):
                    continue
                days = group.get("days", {})
                if not isinstance(days, dict):
                    continue
                for lessons in days.values():
                    if not isinstance(lessons, list):
                        continue
                    for lesson in lessons:
                        if isinstance(lesson, dict):
                            lesson["marked"] = False
            schedule["mark_week"] = week
            changed = True
        return changed

    @staticmethod
    def _extract_mark_updates(
        response: Any, lessons
    ) -> dict[Any, bool]:
        if not isinstance(response, list) or not all(
            isinstance(item, str) for item in response
        ):
            raise TypeError("ожидался список lesson_id (list[str])")

        marked_ids = set(response)
        return {
            lesson.id: (
                str(lesson.server_id) in marked_ids
                if lesson.server_id is not None
                else False
            )
            for lesson in lessons
        }

    @staticmethod
    def _extract_schedules(payload: Any) -> list[dict[str, Any]]:
        if isinstance(payload, list):
            schedules = payload
        elif not isinstance(payload, dict):
            raise TypeError("ожидался JSON-объект")
        else:
            if "schedules" in payload:
                schedules = payload["schedules"]
                if not isinstance(schedules, list):
                    raise TypeError("поле schedules должно быть списком")
            elif isinstance(payload.get("schedule"), dict):
                schedules = [payload["schedule"]]
            elif "schedule_id" in payload or "id" in payload:
                schedules = [payload]
            else:
                raise ValueError("в ответе нет расписания или списка schedules")

        normalized = []
        for schedule in schedules:
            if not isinstance(schedule, dict):
                raise TypeError("элемент schedules должен быть JSON-объектом")
            item = dict(schedule)
            if "schedule_id" not in item and "id" in item:
                item["schedule_id"] = item["id"]
            if "schedule_id" not in item:
                raise ValueError("у расписания отсутствует schedule_id")
            normalized.append(item)
        return normalized

    @staticmethod
    def _users_to_dataclass(users: list):
        result = {}
        for user in users:
            if not isinstance(user, dict) or not user.get("id"):
                continue
            result[user.get("id")] = User(
                user["id"], user["username"],
                "", user.get("role", "user"), user.get("schedule_id"),
                user.get("group_id"), bool(user.get("is_active", True))
            )
        return result
