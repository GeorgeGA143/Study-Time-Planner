from __future__ import annotations

import os
import sqlite3
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from platformdirs import user_desktop_path
from PyQt6.QtWidgets import QApplication

from app.core.constants import AUTH_LEVEL, DEFAULT_SCHEDULE_JSON_PATH, HTTP
from app.core.settings import settings
from app.database.dataclasses import ServerRoles, User
from app.database.service import ScheduleService
from app.database.sync import apply_schedule_json
from app.managers.auth_manager import auth_manager
from app.ui.widgets.SettingsMenu import SettingsMenu
from app.ui.windows.OwnerWindow import OwnerWindow


class ScheduleServicePushTests(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.service = ScheduleService(self.conn)
        apply_schedule_json(
            self.conn,
            {
                "schedule_id": "sched-1",
                "name": "Основное",
                "version": 1,
                "groups": [
                    {
                        "id": "group-1",
                        "name": "A-1",
                        "version": 1,
                        "days": {
                            "monday": [
                                {
                                    "id": "lesson-1",
                                    "subject": "Математика",
                                    "classroom": "101",
                                    "teacher": "Иванов",
                                    "from_time": "09:00",
                                    "to_time": "10:00",
                                    "week_parity": "all",
                                    "version": 1,
                                }
                            ]
                        },
                    }
                ],
            },
        )

    def tearDown(self) -> None:
        self.conn.close()

    def test_push_marks_lessons_synced_and_purges_deleted(self) -> None:
        new_lesson = self.service.add_lesson("group-1", "monday", subject="Физика")
        self.service.update_lesson_field("lesson-1", "subject", "Алгебра")
        to_delete = self.service.add_lesson("group-1", "tuesday", subject="Удалить")
        self.service.delete_lesson(to_delete.id, "group-1", "tuesday")

        self.assertTrue(self.service.has_any_unsynced())

        payload = self.service._group_payload("sched-1", "group-1")
        monday_new = next(
            item for item in payload["days"]["monday"] if item["id"] == new_lesson.id
        )
        self.assertEqual(monday_new["classroom"], "")
        self.assertEqual(monday_new["teacher"], "")
        self.assertNotIn("tuesday", payload["days"])

        captured: list[tuple] = []
        results: list[tuple[bool, str]] = []
        self.service.syncFinished.connect(lambda ok, msg: results.append((ok, msg)))

        def fake_run(worker, on_ok=None, on_err=None):
            captured.append((worker, on_ok, on_err))
            return worker

        with (
            patch.object(type(settings), "access_token", property(lambda _self: "tok")),
            patch("app.database.service.worker_manager.run", side_effect=fake_run),
        ):
            self.service.push_all_to_server()

        self.assertEqual(len(captured), 1)
        worker, on_ok, _ = captured[0]
        self.assertEqual(worker.method, HTTP.PUT)
        on_ok({"id": "group-1", "version": 2})

        self.assertEqual(results, [(True, "Изменения сохранены на сервере.")])
        self.assertFalse(self.service.has_any_unsynced())

        saved_new = self.service.lessons.get(new_lesson.id)
        self.assertIsNotNone(saved_new)
        self.assertFalse(saved_new.dirty)
        self.assertEqual(saved_new.server_id, new_lesson.id)
        self.assertEqual(saved_new.base_version, 2)
        self.assertIsNone(self.service.lessons.get(to_delete.id))

    def test_push_reports_failure_when_one_of_two_groups_fails(self) -> None:
        group2 = self.service.add_group("sched-1", "B-2")
        self.service.update_lesson_field("lesson-1", "subject", "Геометрия")

        captured: list[tuple] = []
        results: list[tuple[bool, str]] = []
        self.service.syncFinished.connect(lambda ok, msg: results.append((ok, msg)))

        def fake_run(worker, on_ok=None, on_err=None):
            captured.append((worker, on_ok, on_err))
            return worker

        with (
            patch.object(type(settings), "access_token", property(lambda _self: "tok")),
            patch("app.database.service.worker_manager.run", side_effect=fake_run),
        ):
            self.service.push_all_to_server()

        self.assertEqual(len(captured), 2)
        for worker, on_ok, on_err in captured:
            if worker.url.endswith(group2.id):
                on_err({"detail": "Server error", "status_code": 500})
            else:
                on_ok({"id": "group-1", "version": 2})

        self.assertEqual(len(results), 1)
        self.assertFalse(results[0][0])
        self.assertIn("Server error", results[0][1])
        self.assertFalse(self.service.lessons.get("lesson-1").dirty)
        self.assertTrue(self.service.groups.get(group2.id).dirty)

    def test_delete_group_404_group_not_found_cleans_up_locally(self) -> None:
        local_group = self.service.add_group("sched-1", "Temp")
        self.service.delete_group(local_group.id, "sched-1")

        captured: list[tuple] = []
        results: list[tuple[bool, str]] = []
        self.service.syncFinished.connect(lambda ok, msg: results.append((ok, msg)))

        def fake_run(worker, on_ok=None, on_err=None):
            captured.append((worker, on_ok, on_err))
            return worker

        with (
            patch.object(type(settings), "access_token", property(lambda _self: "tok")),
            patch("app.database.service.worker_manager.run", side_effect=fake_run),
        ):
            self.service.push_all_to_server()

        self.assertEqual(len(captured), 1)
        worker, _, on_err = captured[0]
        self.assertEqual(worker.method, HTTP.DELETE)
        on_err({"detail": "Group not found", "status_code": 404})

        self.assertEqual(results, [(True, "Изменения сохранены на сервере.")])
        self.assertIsNone(self.service.groups.get(local_group.id))
        self.assertFalse(self.service.has_any_unsynced())


class DefaultPathAndRenameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self._orig_username = settings.username
        self._orig_timeout = settings.rename_request_timeout
        self._orig_had_path = settings.contains("data/schedule_json_path")
        self._orig_path = settings.get("data/schedule_json_path")
        self._orig_user = auth_manager._user

    def tearDown(self) -> None:
        settings.username = self._orig_username
        settings.rename_request_timeout = self._orig_timeout
        if self._orig_had_path:
            settings.set("data/schedule_json_path", self._orig_path)
        else:
            settings.remove("data/schedule_json_path")
        auth_manager._user = self._orig_user

    def test_default_schedule_path_points_to_desktop(self) -> None:
        expected = user_desktop_path().expanduser().resolve() / "schedule.json"
        self.assertTrue(DEFAULT_SCHEDULE_JSON_PATH.is_absolute())
        self.assertEqual(DEFAULT_SCHEDULE_JSON_PATH, expected)

        settings.remove("data/schedule_json_path")
        self.assertEqual(settings.schedule_json_path, expected)

        custom = Path("/tmp/custom_schedule.json")
        settings.schedule_json_path = custom
        self.assertEqual(settings.schedule_json_path, custom)

    def test_guest_can_rename_locally_ignoring_timeout(self) -> None:
        settings.username = "old_guest"
        future = time.time() + 5000
        settings.rename_request_timeout = future

        dialog = SettingsMenu(AUTH_LEVEL.NONE)
        self.addCleanup(dialog.deleteLater)
        self.assertTrue(dialog.send_new_username_button.isEnabled())

        emitted: list[str] = []
        dialog.usernameChanged.connect(emitted.append)
        dialog.new_username_input.setText("new_guest")
        dialog._on_rename_submit()

        self.assertEqual(settings.username, "new_guest")
        self.assertEqual(emitted, ["new_guest"])
        self.assertTrue(dialog.send_new_username_button.isEnabled())
        self.assertEqual(float(settings.rename_request_timeout), future)

    def test_owner_renames_via_server_ignoring_timeout(self) -> None:
        settings.username = "owner_old"
        future = time.time() + 5000
        settings.rename_request_timeout = future
        auth_manager._user = {"id": "owner-1", "username": "owner_old", "role": "owner"}

        dialog = SettingsMenu(AUTH_LEVEL.OWNER)
        self.addCleanup(dialog.deleteLater)
        self.assertTrue(dialog.send_new_username_button.isEnabled())

        emitted: list[str] = []
        dialog.usernameChanged.connect(emitted.append)

        captured: list[tuple] = []

        def fake_run(worker, on_ok=None, on_err=None):
            captured.append((worker, on_ok, on_err))
            return worker

        with (
            patch.object(type(settings), "access_token", property(lambda _self: "tok")),
            patch("app.managers.auth_manager.worker_manager.run", side_effect=fake_run),
        ):
            dialog.new_username_input.setText("owner_new")
            dialog._on_rename_submit()

        self.assertEqual(len(captured), 1)
        worker, on_ok, _ = captured[0]
        self.assertEqual(worker.method, HTTP.PATCH)
        self.assertEqual(worker.url, "/accounts/owner-1")
        self.assertEqual(worker.data, {"username": "owner_new"})

        on_ok({"id": "owner-1", "username": "owner_new", "role": "owner"})

        self.assertEqual(settings.username, "owner_new")
        self.assertEqual(emitted, ["owner_new"])
        self.assertTrue(dialog.send_new_username_button.isEnabled())
        self.assertEqual(float(settings.rename_request_timeout), future)

        owner_window = OwnerWindow("owner_old")
        self.addCleanup(owner_window.deleteLater)
        owner_window.reload_data([
            {},
            {"owner-1": User("owner-1", "owner_old", "", ServerRoles.OWNER, None, None, True)},
        ])
        owner_window._on_owner_username_changed("owner_new")
        self.assertEqual(owner_window.greeting.text(), "Добро пожаловать owner_new!")
        self.assertEqual(owner_window.users["owner-1"].username, "owner_new")

    def test_regular_user_still_respects_timeout(self) -> None:
        settings.username = "student"
        settings.rename_request_timeout = time.time() + 5000

        dialog = SettingsMenu(AUTH_LEVEL.USER)
        self.addCleanup(dialog.deleteLater)
        self.assertFalse(dialog.send_new_username_button.isEnabled())


if __name__ == "__main__":
    unittest.main()
