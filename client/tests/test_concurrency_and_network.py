from __future__ import annotations

import os
import sqlite3
import unittest
from datetime import datetime
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from app.controller import AppController
from app.core.constants import ALWAYS_EDITABLE, AUTH_LEVEL, HTTP
from app.core.settings import settings
from app.database.dataclasses import ServerRoles, User
from app.database.service import ScheduleService
from app.database.sync import (
    SyncConflict,
    apply_schedule_json,
    merge_server_group_json,
    sync_schedule_snapshot,
)
from app.network.data_loader import DataLoader
from app.network.workers import NetworkWorker, WorkerManager
from app.ui.widgets.ConflictDialog import ConflictDialog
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
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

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

    def test_refresh_with_dirty_group_prunes_clean_deletions_and_detects_deleted_dirty_group(self) -> None:
        # Add group-2 (clean) and group-3 (clean) via initial snapshot
        initial = _base_schedule()
        initial["groups"].extend([
            {
                "id": "group-2",
                "name": "ИВТ-22",
                "has_week_parity": False,
                "version": 1,
                "name_version": 1,
                "days": {
                    "monday": [
                        {
                            "id": "lesson-3",
                            "subject": "История",
                            "from_time": "09:00",
                            "to_time": "10:30",
                            "week_parity": "all",
                            "version": 1,
                        },
                        {
                            "id": "lesson-4",
                            "subject": "Химия",
                            "from_time": "10:45",
                            "to_time": "12:15",
                            "week_parity": "all",
                            "version": 1,
                        },
                    ]
                },
            },
            {
                "id": "group-3",
                "name": "ИВТ-23",
                "has_week_parity": False,
                "version": 1,
                "name_version": 1,
                "days": {},
            },
        ])
        apply_schedule_json(self.conn, initial)
        self.conn.commit()

        # Admin B edits group-1 locally; group-2 and group-3 stay clean
        self.service.update_lesson_field("lesson-1", "subject", "Линал")

        # Server snapshot: lesson-4 deleted in group-2, group-3 deleted completely
        server_v2 = {
            "schedule_id": "sched-1",
            "name": "Осень",
            "version": 2,
            "groups": [
                initial["groups"][0],
                {
                    "id": "group-2",
                    "name": "ИВТ-22",
                    "has_week_parity": False,
                    "version": 2,
                    "name_version": 1,
                    "days": {
                        "monday": [
                            {
                                "id": "lesson-3",
                                "subject": "История",
                                "from_time": "09:00",
                                "to_time": "10:30",
                                "week_parity": "all",
                                "version": 1,
                            }
                        ]
                    },
                },
            ],
        }
        loader = DataLoader(conn=self.conn)
        res = sync_schedule_snapshot(self.conn, server_v2)
        self.conn.commit()
        loader.deleteLater()

        self.assertEqual(res.conflicts, [])
        self.assertEqual(self.service.lessons.get("lesson-1").subject, "Линал")
        self.assertTrue(self.service.lessons.get("lesson-1").dirty)
        self.assertTrue(self.service.lessons.get("lesson-4").deleted)
        self.assertTrue(self.service.groups.get("group-3").deleted)

        # Now server ALSO deletes group-1 while Admin B has local edits in it
        server_v3 = {
            "schedule_id": "sched-1",
            "name": "Осень",
            "version": 3,
            "groups": [server_v2["groups"][1]],
        }
        res_del = sync_schedule_snapshot(self.conn, server_v3)
        self.conn.commit()
        self.assertEqual(len(res_del.conflicts), 1)
        conflict = res_del.conflicts[0]
        self.assertEqual(conflict.entity_type, "group")
        self.assertEqual(conflict.entity_id, "group-1")
        self.assertEqual(conflict.kind, "edit_vs_delete")
        self.assertEqual(self.service.groups.get("group-1").version, 0)

        # Choosing "server" removes the deleted group cleanly
        has_unsynced = self.service.resolve_conflicts([(conflict, "server")])
        self.assertFalse(has_unsynced)
        self.assertIsNone(self.service.groups.get("group-1"))

    def test_resolve_conflicts_supports_server_rollback_and_local_delete_override(self) -> None:
        # Admin B edits lesson-1 locally and deletes lesson-2 locally
        self.service.update_lesson_field("lesson-1", "subject", "Высшая математика")
        self.service.delete_lesson("lesson-2", "group-1", "monday")

        # Server has edits to BOTH lesson-1 (odd parity) and lesson-2
        server_group_v2 = {
            "id": "group-1",
            "name": "ИВТ-21",
            "has_week_parity": True,
            "version": 2,
            "name_version": 1,
            "days": {
                "monday": [
                    {
                        "id": "lesson-1",
                        "subject": "Матан",
                        "classroom": "202",
                        "teacher": "Сидоров",
                        "from_time": "09:00",
                        "to_time": "10:30",
                        "week_parity": "odd",
                        "version": 2,
                    },
                    {
                        "id": "lesson-2",
                        "subject": "Квантовая физика",
                        "classroom": "102",
                        "teacher": "Петров",
                        "from_time": "10:45",
                        "to_time": "12:15",
                        "week_parity": "all",
                        "version": 2,
                    },
                ]
            },
        }
        merged = merge_server_group_json(self.conn, "sched-1", server_group_v2)
        self.conn.commit()
        self.assertEqual(len(merged.conflicts), 2)
        by_id = {c.entity_id: c for c in merged.conflicts}
        self.assertEqual(by_id["lesson-1"].kind, "edit_vs_edit")
        self.assertEqual(by_id["lesson-2"].kind, "delete_vs_edit")
        self.assertEqual(by_id["lesson-1"].local_payload["subject"], "Высшая математика")
        self.assertEqual(by_id["lesson-1"].server_payload["subject"], "Матан")

        # Choose server for lesson-1, and local (keep deleting) for lesson-2
        has_unsynced = self.service.resolve_conflicts([
            (by_id["lesson-1"], "server"),
            (by_id["lesson-2"], "local"),
        ])
        self.assertTrue(has_unsynced)
        l1 = self.service.lessons.get("lesson-1")
        l2 = self.service.lessons.get("lesson-2")
        self.assertEqual(l1.subject, "Матан")
        self.assertEqual(l1.classroom, "202")
        self.assertEqual(l1.week_parity, "odd")
        self.assertFalse(l1.dirty)
        self.assertTrue(self.service.groups.get("group-1").has_week_parity)
        self.assertTrue(l2.deleted)
        self.assertTrue(l2.dirty)
        self.assertEqual(l2.base_version, 2)

    def test_duplicate_name_409_reports_clear_error_without_conflict_only_flag(self) -> None:
        g2 = self.service.add_group("sched-1", "ИВТ-21")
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
            captured[0][2]({
                "status_code": 409,
                "detail": "Group with this name already exists",
                "duplicate_name": True,
                "existing_group_id": "group-1",
                "current_name": "ИВТ-21",
            })

        self.assertEqual(len(results), 1)
        self.assertFalse(results[0][0])
        self.assertIn("уже существует", results[0][1])
        self.assertFalse(self.service.last_push_conflicts_only)
        self.assertIsNotNone(self.service.groups.get(g2.id))

    def test_conflict_dialog_and_single_modal_on_push_conflict(self) -> None:
        c1 = SyncConflict(
            entity_type="lesson",
            entity_id="lesson-1",
            name="Математика",
            server_payload={
                "id": "lesson-1",
                "subject": "Матан",
                "from_time": "09:00",
                "to_time": "10:30",
                "day_of_week": "monday",
                "week_parity": "all",
                "version": 2,
                "group_name": "ИВТ-21",
            },
            schedule_id="sched-1",
            group_id="group-1",
            local_payload={
                "id": "lesson-1",
                "subject": "Алгебра",
                "from_time": "09:00",
                "to_time": "10:30",
                "day_of_week": "monday",
                "week_parity": "all",
            },
            kind="edit_vs_edit",
        )
        c2 = SyncConflict(
            entity_type="lesson",
            entity_id="lesson-2",
            name="Физика",
            server_payload={
                "id": "lesson-2",
                "subject": "Квантовая физика",
                "from_time": "10:45",
                "to_time": "12:15",
                "day_of_week": "monday",
                "week_parity": "all",
                "version": 2,
                "group_name": "ИВТ-21",
            },
            schedule_id="sched-1",
            group_id="group-1",
            local_payload={"id": "lesson-2", "subject": "Физика", "deleted": True},
            kind="delete_vs_edit",
        )
        dlg = ConflictDialog([c1, c2], from_push=True)
        self.addCleanup(dlg.deleteLater)
        # Defaults: edit_vs_edit -> local, delete_vs_edit -> server
        self.assertEqual(
            [(c.entity_id, ch) for c, ch in dlg.resolutions()],
            [("lesson-1", "local"), ("lesson-2", "server")],
        )
        dlg.select_all("server")
        self.assertEqual(
            [(c.entity_id, ch) for c, ch in dlg.resolutions()],
            [("lesson-1", "server"), ("lesson-2", "server")],
        )

        # Verify MainWindow does not show duplicate QMessageBox when conflictsDetected has a receiver
        win = MainWindow(self.service, AUTH_LEVEL.ADMIN, "admin")
        self.addCleanup(win.cleanup)
        self.addCleanup(win.deleteLater)
        self.service.conflictsDetected.connect(lambda _c: None)
        self.service.last_push_conflicts_only = True
        with patch("app.ui.windows.MainWindow.QMessageBox.warning") as warn_mock:
            win._on_sync_finished(False, "Конфликт")
        warn_mock.assert_not_called()

        # Verify AppController._on_sync_conflicts applies chosen server version and triggers push only if unsynced
        controller = AppController()
        self.addCleanup(controller.shutdown)
        self.addCleanup(controller._close_main_window)
        self.addCleanup(controller.deleteLater)
        controller._active_role = AUTH_LEVEL.ADMIN
        controller.main_window = win

        self.service.update_lesson_field("lesson-1", "subject", "Алгебра")
        with (
            patch("app.controller.schedule_service", self.service),
            patch("app.controller.ConflictDialog.exec", return_value=ConflictDialog.DialogCode.Accepted),
            patch("app.controller.ConflictDialog.resolutions", return_value=[(c1, "server")]),
            patch("app.controller.QMessageBox.information") as info_mock,
            patch.object(win, "_save_request") as save_mock,
        ):
            controller._on_sync_conflicts([c1], from_push=True)
        self.assertEqual(self.service.lessons.get("lesson-1").subject, "Матан")
        self.assertFalse(self.service.has_any_unsynced())
        save_mock.assert_not_called()
        info_mock.assert_called_once()

        # Now choose "local" -> controller must trigger follow-up save when from_push=True
        self.service.update_lesson_field("lesson-1", "subject", "Высшая математика")
        with (
            patch("app.controller.schedule_service", self.service),
            patch("app.controller.ConflictDialog.exec", return_value=ConflictDialog.DialogCode.Accepted),
            patch("app.controller.ConflictDialog.resolutions", return_value=[(c1, "local")]),
            patch.object(win, "_save_request") as save_mock,
        ):
            controller._on_sync_conflicts([c1], from_push=True)
        save_mock.assert_called_once_with(None)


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

    def test_logout_discards_pending_token_refresh(self):
        settings.refresh_token = "previous"
        manager = WorkerManager()
        self.addCleanup(manager.deleteLater)
        pending = []
        with patch.object(NetworkWorker, "start", lambda worker: pending.append(worker)):
            worker = NetworkWorker("/accounts", headers={"Authorization": "Bearer previous"})
            manager.run(worker)
            worker.failed.emit({"status_code": 401})
            manager.reset_session()
            settings.access_token = "other-user"
            pending[1].succeeded.emit({"access_token": "stale"})
        self.assertEqual(settings.access_token, "other-user")
        self.assertEqual(len(pending), 2)

    def test_mark_date_uses_schedule_clock_and_ignores_previous_day(self):
        settings.access_token = "token"
        loader = DataLoader()
        self.addCleanup(loader.deleteLater)
        loader._role = AUTH_LEVEL.USER
        loader._user_schedule_ids = ["sched-1"]
        with (
            patch("app.network.data_loader.worker_manager.run") as run,
            patch("app.network.data_loader._get_current_time") as clock,
        ):
            clock.return_value = datetime(2026, 9, 6, 23, 59)
            loader._load_server_marks()
            worker, success, _ = run.call_args.args
            self.assertEqual(worker.url, "/attendance/me?day=2026-09-06")
            clock.return_value = datetime(2026, 9, 7, 0, 0)
            loader._reload_marks_after_date_change()
            self.assertEqual(run.call_args.args[0].url, "/attendance/me?day=2026-09-07")
            with patch("app.network.data_loader.LessonRepository") as repository:
                success([])
                repository.assert_not_called()

    def test_user_offline_sees_only_assigned_schedule(self):
        controller = AppController()
        self.addCleanup(controller.deleteLater)
        window = Mock(owner=False, _visible_schedule_ids=[ALWAYS_EDITABLE])
        controller.main_window = window
        controller._active_role = AUTH_LEVEL.USER
        with (
            patch("app.controller.schedule_service") as service,
            patch("app.controller.auth_manager") as auth,
        ):
            service.schedules.list_all.return_value = [Mock(id="old"), Mock(id="current")]
            auth.user = {"schedule_id": "current"}
            controller._load_cached_schedules_offline()
            window.reload_data.assert_called_once_with([ALWAYS_EDITABLE, "current"])

    def test_unassigned_user_does_not_start_reconnect_loop(self):
        loader = DataLoader()
        self.addCleanup(loader.deleteLater)
        loader._role = AUTH_LEVEL.USER
        loaded, errors = [], []
        loader.loaded.connect(loaded.append)
        loader.failed.connect(errors.append)
        with patch("app.network.data_loader.settings"):
            loader._on_error({"status_code": 404, "detail": "No schedule assigned"})
        self.assertEqual(loaded, [[]])
        self.assertFalse(errors)

    def test_malformed_admin_list_does_not_remove_cache(self):
        loader = DataLoader()
        self.addCleanup(loader.deleteLater)
        with patch.object(loader, "_save_payload") as save:
            loader._on_admin_list({})
            loader._on_admin_list([{}])
            save.assert_not_called()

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
