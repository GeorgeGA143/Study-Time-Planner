from __future__ import annotations

import os
import sqlite3
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from app.controller import AppController
from app.core.constants import ALWAYS_EDITABLE, AUTH_LEVEL, HTTP
from app.core.settings import settings
from app.database.dataclasses import ServerRoles, User
from app.database.service import ScheduleService
from app.database.sync import apply_schedule_json, merge_server_group_json
from app.network.workers import NetworkWorker, WorkerManager
from app.ui.windows.MainWindow import MainWindow
from app.ui.windows.OwnerWindow import OwnerWindow


def _base_schedule() -> dict:
    return {
        "schedule_id": "sched-1",
        "name": "Осень",
        "version": 1,
        "groups": [
            {
                "id": "group-1",
                "name": "ИВТ-21",
                "has_week_parity": False,
                "version": 1,
                "name_version": 1,
                "days": {
                    "monday": [
                        {
                            "id": "lesson-1",
                            "subject": "Математика",
                            "classroom": "101",
                            "teacher": "Иванов",
                            "from_time": "09:00",
                            "to_time": "10:30",
                            "week_parity": "all",
                            "version": 1,
                        },
                        {
                            "id": "lesson-2",
                            "subject": "Физика",
                            "classroom": "102",
                            "teacher": "Петров",
                            "from_time": "10:45",
                            "to_time": "12:15",
                            "week_parity": "all",
                            "version": 1,
                        },
                    ]
                },
            }
        ],
    }


class ConcurrentAdminMergeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.service = ScheduleService(self.conn)
        apply_schedule_json(self.conn, _base_schedule())
        self.conn.commit()

    def tearDown(self) -> None:
        self.conn.close()

    def test_non_overlapping_409_auto_merges_and_retries_without_data_loss(self) -> None:
        # Admin B edits lesson-2 and adds a new lesson-3 locally
        self.service.update_lesson_field("lesson-2", "subject", "Химия")
        added = self.service.add_lesson(
            "group-1", "tuesday", subject="История", from_time="13:00", to_time="14:30"
        )

        # Meanwhile Admin A saved version 2 on server: edited lesson-1 and added lesson-4
        server_group_v2 = {
            "id": "group-1",
            "name": "ИВТ-21",
            "has_week_parity": False,
            "version": 2,
            "name_version": 1,
            "days": {
                "monday": [
                    {
                        "id": "lesson-1",
                        "subject": "Алгебра",
                        "classroom": "101",
                        "teacher": "Иванов",
                        "from_time": "09:00",
                        "to_time": "10:30",
                        "week_parity": "all",
                        "version": 2,
                    },
                    {
                        "id": "lesson-2",
                        "subject": "Физика",
                        "classroom": "102",
                        "teacher": "Петров",
                        "from_time": "10:45",
                        "to_time": "12:15",
                        "week_parity": "all",
                        "version": 1,
                    },
                ],
                "wednesday": [
                    {
                        "id": "lesson-4",
                        "subject": "Английский",
                        "classroom": "305",
                        "teacher": "Сидорова",
                        "from_time": "09:00",
                        "to_time": "10:30",
                        "week_parity": "all",
                        "version": 2,
                    }
                ],
            },
        }

        captured: list[tuple] = []
        results: list[tuple[bool, str]] = []
        conflicts: list = []
        self.service.syncFinished.connect(lambda ok, msg: results.append((ok, msg)))
        self.service.conflictsDetected.connect(conflicts.append)

        def fake_run(worker, on_ok=None, on_err=None):
            captured.append((worker, on_ok, on_err))
            return worker

        with (
            patch.object(type(settings), "access_token", property(lambda _self: "tok")),
            patch("app.database.service.worker_manager.run", side_effect=fake_run),
        ):
            self.service.push_all_to_server()
            self.assertEqual(len(captured), 1)
            first_worker, _, first_err = captured[0]
            self.assertEqual(first_worker.request_headers["X-Expected-Version"], "1")

            # Server returns 409 with current_group (version 2)
            first_err({
                "status_code": 409,
                "detail": "Group version conflict",
                "current_version": 2,
                "current_group": server_group_v2,
                "deleted": False,
            })

            # Service must automatically merge and enqueue a retry PUT with version 2!
            self.assertEqual(len(captured), 2)
            retry_worker, retry_ok, _ = captured[1]
            self.assertEqual(retry_worker.method, HTTP.PUT)
            self.assertEqual(retry_worker.request_headers["X-Expected-Version"], "2")

            # Verify merged payload preserves BOTH admins' edits
            monday = {item["id"]: item["subject"] for item in retry_worker.data["days"]["monday"]}
            self.assertEqual(monday, {"lesson-1": "Алгебра", "lesson-2": "Химия"})
            self.assertEqual(
                [item["subject"] for item in retry_worker.data["days"]["tuesday"]],
                ["История"],
            )
            self.assertEqual(
                [item["subject"] for item in retry_worker.data["days"]["wednesday"]],
                ["Английский"],
            )

            # Retry succeeds on server -> version 3
            retry_ok({**retry_worker.data, "version": 3})

        self.assertEqual(conflicts, [])
        self.assertEqual(results, [(True, "Изменения сохранены на сервере.")])
        self.assertFalse(self.service.has_any_unsynced())
        self.assertEqual(self.service.lessons.get("lesson-1").subject, "Алгебра")
        self.assertEqual(self.service.lessons.get("lesson-2").subject, "Химия")
        self.assertEqual(self.service.lessons.get(added.id).subject, "История")
        self.assertEqual(self.service.lessons.get("lesson-4").subject, "Английский")

    def test_true_conflict_on_same_lesson_preserves_local_edit_and_notifies(self) -> None:
        # Admin B edits lesson-1 locally
        self.service.update_lesson_field("lesson-1", "subject", "Высшая математика")

        # Admin A also edited lesson-1 on server (version 2)
        server_group_v2 = {
            "id": "group-1",
            "name": "ИВТ-21",
            "has_week_parity": False,
            "version": 2,
            "name_version": 1,
            "days": {
                "monday": [
                    {
                        "id": "lesson-1",
                        "subject": "Матан",
                        "classroom": "101",
                        "teacher": "Иванов",
                        "from_time": "09:00",
                        "to_time": "10:30",
                        "week_parity": "all",
                        "version": 2,
                    },
                    {
                        "id": "lesson-2",
                        "subject": "Физика",
                        "classroom": "102",
                        "teacher": "Петров",
                        "from_time": "10:45",
                        "to_time": "12:15",
                        "week_parity": "all",
                        "version": 1,
                    },
                ]
            },
        }

        captured: list[tuple] = []
        results: list[tuple[bool, str]] = []
        conflicts: list = []
        self.service.syncFinished.connect(lambda ok, msg: results.append((ok, msg)))
        self.service.conflictsDetected.connect(conflicts.append)

        def fake_run(worker, on_ok=None, on_err=None):
            captured.append((worker, on_ok, on_err))
            return worker

        with (
            patch.object(type(settings), "access_token", property(lambda _self: "tok")),
            patch("app.database.service.worker_manager.run", side_effect=fake_run),
        ):
            self.service.push_all_to_server()
            captured[0][2]({
                "status_code": 409,
                "detail": "Group version conflict",
                "current_version": 2,
                "current_group": server_group_v2,
                "deleted": False,
            })

        # Must NOT blindly auto-retry over Admin A's edit, and must NOT lose Admin B's edit
        self.assertEqual(len(captured), 1)
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0][0].entity_id, "lesson-1")
        self.assertFalse(results[0][0])
        lesson_1 = self.service.lessons.get("lesson-1")
        self.assertEqual(lesson_1.subject, "Высшая математика")
        self.assertTrue(lesson_1.dirty)
        self.assertEqual(self.service.groups.get("group-1").version, 2)

    def test_deleted_group_409_preserves_local_edits(self) -> None:
        self.service.update_lesson_field("lesson-1", "subject", "Новая пара")

        captured: list[tuple] = []
        results: list[tuple[bool, str]] = []
        conflicts: list = []
        self.service.syncFinished.connect(lambda ok, msg: results.append((ok, msg)))
        self.service.conflictsDetected.connect(conflicts.append)

        def fake_run(worker, on_ok=None, on_err=None):
            captured.append((worker, on_ok, on_err))
            return worker

        with (
            patch.object(type(settings), "access_token", property(lambda _self: "tok")),
            patch("app.database.service.worker_manager.run", side_effect=fake_run),
        ):
            self.service.push_all_to_server()
            captured[0][2]({
                "status_code": 409,
                "detail": "Group was deleted on server",
                "current_version": 3,
                "current_group": None,
                "deleted": True,
            })

        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0][0].entity_type, "group")
        self.assertFalse(results[0][0])
        self.assertEqual(self.service.groups.get("group-1").version, 0)
        self.assertTrue(self.service.groups.get("group-1").dirty)
        self.assertEqual(self.service.lessons.get("lesson-1").subject, "Новая пара")


class NetworkRecoveryAndUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self._orig_access = settings.access_token
        self._orig_refresh = settings.refresh_token
        self._orig_url = settings.base_url

    def tearDown(self) -> None:
        settings.access_token = self._orig_access
        settings.refresh_token = self._orig_refresh
        settings.base_url = self._orig_url

    def test_worker_manager_single_flight_auto_refresh_on_401(self) -> None:
        settings.access_token = "expired-access"
        settings.refresh_token = "valid-refresh"

        manager = WorkerManager()
        self.addCleanup(manager.deleteLater)

        started_workers: list[NetworkWorker] = []

        def fake_start(worker_self: NetworkWorker):
            started_workers.append(worker_self)

        ok_1: list = []
        ok_2: list = []
        err_1: list = []
        err_2: list = []

        with patch.object(NetworkWorker, "start", fake_start):
            w1 = NetworkWorker("/schedules/1", HTTP.GET, headers={"Authorization": "Bearer expired-access"})
            w2 = NetworkWorker("/schedules/2", HTTP.GET, headers={"Authorization": "Bearer expired-access"})
            manager.run(w1, ok_1.append, err_1.append)
            manager.run(w2, ok_2.append, err_2.append)

            # Both fail with 401 -> only ONE /auth/refresh must be launched
            w1.failed.emit({"status_code": 401, "detail": "Expired"})
            w2.failed.emit({"status_code": 401, "detail": "Expired"})
            self.assertEqual(len(started_workers), 3)
            refresh_worker = started_workers[2]
            self.assertEqual(refresh_worker.url, "/auth/refresh")
            self.assertEqual(err_1, [])
            self.assertEqual(err_2, [])

            # Refresh succeeds -> both original requests are retried with fresh token
            refresh_worker.succeeded.emit({
                "access_token": "fresh-access",
                "refresh_token": "fresh-refresh",
            })
            self.assertEqual(settings.access_token, "fresh-access")
            self.assertEqual(settings.refresh_token, "fresh-refresh")
            self.assertEqual(len(started_workers), 5)
            retry_1, retry_2 = started_workers[3], started_workers[4]
            self.assertEqual(retry_1.request_headers["Authorization"], "Bearer fresh-access")
            self.assertEqual(retry_2.request_headers["Authorization"], "Bearer fresh-access")

            retry_1.succeeded.emit({"schedule_id": "1"})
            retry_2.succeeded.emit({"schedule_id": "2"})

        self.assertEqual(ok_1, [{"schedule_id": "1"}])
        self.assertEqual(ok_2, [{"schedule_id": "2"}])
        self.assertEqual(err_1, [])
        self.assertEqual(err_2, [])

    def test_worker_manager_network_error_during_refresh_does_not_emit_401(self) -> None:
        settings.access_token = "expired-access"
        settings.refresh_token = "valid-refresh"

        manager = WorkerManager()
        self.addCleanup(manager.deleteLater)
        started: list[NetworkWorker] = []
        errors: list = []

        with patch.object(NetworkWorker, "start", lambda s: started.append(s)):
            w = NetworkWorker("/schedules/1", HTTP.GET, headers={"Authorization": "Bearer expired-access"})
            manager.run(w, on_error=errors.append)
            w.failed.emit({"status_code": 401, "detail": "Expired"})
            refresh_worker = started[1]
            # Network drop during refresh (no status_code)
            refresh_worker.failed.emit({"message": "ConnectionError"})

        self.assertEqual(len(errors), 1)
        self.assertNotEqual(errors[0].get("status_code"), 401)
        self.assertEqual(errors[0].get("message"), "ConnectionError")

    def test_refresh_buttons_and_controller_offline_recovery(self) -> None:
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        self.addCleanup(conn.close)
        service = ScheduleService(conn)
        apply_schedule_json(conn, _base_schedule())
        conn.commit()

        admin_win = MainWindow(service, AUTH_LEVEL.ADMIN, "admin")
        self.addCleanup(admin_win.cleanup)
        self.addCleanup(admin_win.deleteLater)
        self.assertFalse(admin_win.refresh_button.isHidden())

        guest_win = MainWindow(service, AUTH_LEVEL.NONE, "guest")
        self.addCleanup(guest_win.cleanup)
        self.addCleanup(guest_win.deleteLater)
        self.assertTrue(guest_win.refresh_button.isHidden())

        refreshed: list[bool] = []
        admin_win.refreshRequested.connect(lambda: refreshed.append(True))
        admin_win._on_refresh_clicked()
        self.assertEqual(refreshed, [True])

        # OwnerWindow refresh button and _save_failed UI sync
        owner_win = OwnerWindow("owner")
        self.addCleanup(owner_win.deleteLater)
        owner_win.reload_data([
            {"s1": {"schedule_id": "s1", "name": "Осень", "groups": []}},
            {"u1": User("u1", "owner", "", ServerRoles.OWNER, None, None, True)},
        ])
        owner_refreshed: list[bool] = []
        owner_win.refreshRequested.connect(lambda: owner_refreshed.append(True))
        owner_win._on_refresh_clicked()
        self.assertEqual(owner_refreshed, [True])
        with patch("app.ui.windows.OwnerWindow.QMessageBox.warning"):
            owner_win._save_failed({"message": "Network down"})

        # Controller offline fallback & reconnect probe
        settings.base_url = "http://localhost:8000"
        controller = AppController()
        self.addCleanup(controller.shutdown)
        self.addCleanup(controller._close_main_window)
        self.addCleanup(controller.deleteLater)
        controller._active_role = AUTH_LEVEL.ADMIN
        controller.main_window = admin_win

        with (
            patch("app.controller.schedule_service", service),
            patch("app.controller.QMessageBox.warning"),
        ):
            controller._on_data_failed("Connection refused")

        # Offline cache should be displayed instead of blank screen, and reconnect timer started
        self.assertEqual(admin_win._visible_schedule_ids, ["sched-1"])
        self.assertTrue(controller._offline)
        self.assertTrue(controller._reconnect_timer.isActive())

        # Health probe succeeds -> reconnect stops timer and reloads data
        with patch.object(controller, "_load_active_data") as reload_mock:
            controller._on_health_ok({"status": "ok"})
            reload_mock.assert_called_once()
        self.assertFalse(controller._offline)
        self.assertFalse(controller._reconnect_timer.isActive())

    def test_client_pyproject_packaging_config(self) -> None:
        from pathlib import Path
        from setuptools.config.pyprojecttoml import apply_configuration
        from setuptools.dist import Distribution

        client_dir = Path(__file__).resolve().parents[1]
        orig_cwd = os.getcwd()
        try:
            os.chdir(client_dir)
            dist = Distribution()
            apply_configuration(dist, "pyproject.toml")
            cmd = dist.get_command_obj("build_py")
            cmd.ensure_finalized()
            data_files = {pkg: files for pkg, _src, _dst, files in cmd.data_files}
        finally:
            os.chdir(orig_cwd)

        self.assertEqual(str(dist.python_requires), ">=3.11")
        self.assertIn("main", dist.py_modules)
        self.assertEqual(
            dist.entry_points.get("gui_scripts"),
            ["study-time-planner = main:main"],
        )
        self.assertTrue(any(dep.startswith("tzdata") for dep in dist.install_requires))
        self.assertIn("sql.schema", data_files.get("app.database", []))
        self.assertNotIn("data.db", data_files.get("app.database", []))
        self.assertIn("styles/main.qss", data_files.get("app", []))


if __name__ == "__main__":
    unittest.main()
