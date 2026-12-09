from __future__ import annotations

import os
import sqlite3
import unittest
from datetime import date
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QMessageBox

from app.controller import AppController
from app.core.constants import ALWAYS_EDITABLE, AUTH_LEVEL, DAYS, HTTP, WEEK_PARITY
from app.core.settings import settings
from app.database.service import ScheduleService
from app.database.sync import apply_local_schedule_json, apply_schedule_json
from app.managers.auth_manager import AuthManager, auth_manager
from app.network.data_loader import DataLoader
from app.network.workers import NetworkWorker
from app.ui.widgets.DayWidget import DayWidget
from app.ui.widgets.owner.GroupPicker import GroupPicker
from app.ui.windows.MainWindow import MainWindow
from app.utility.other import get_day_index


def _sample_schedule(
    schedule_id: str = "sched-1",
    group_id: str = "group-1",
    *,
    has_week_parity: bool = False,
    day: str = "thursday",
    week_parity: str = "all",
) -> dict:
    return {
        "schedule_id": schedule_id,
        "name": "Основное",
        "version": 1,
        "groups": [
            {
                "id": group_id,
                "name": "ИВТ-21",
                "has_week_parity": has_week_parity,
                "version": 1,
                "days": {
                    day: [
                        {
                            "id": "lesson-1",
                            "subject": "Математика",
                            "classroom": "101",
                            "teacher": "Иванов",
                            "from_time": "09:00",
                            "to_time": "10:30",
                            "week_parity": week_parity,
                            "version": 1,
                        }
                    ]
                },
            }
        ],
    }


class UtilityAndNetworkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_get_day_index_handles_all_days_including_thursday(self) -> None:
        for expected_idx, (day_key, _) in enumerate(DAYS):
            self.assertEqual(get_day_index(day_key), expected_idx)
        self.assertEqual(get_day_index("thursday"), 3)
        self.assertEqual(get_day_index("invalid"), -1)

    def test_sync_accepts_thursday_lessons(self) -> None:
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        try:
            service = ScheduleService(conn)
            result = apply_schedule_json(conn, _sample_schedule(day="thursday"))
            self.assertEqual(result.lessons_applied, 1)
            lessons = service.lessons.list_for_week("group-1", "thursday", "all")
            self.assertEqual(len(lessons), 1)
            self.assertEqual(lessons[0].day_of_week, "thursday")
        finally:
            conn.close()

    def test_network_worker_omits_json_when_params_true(self) -> None:
        captured: dict = {}

        class FakeResponse:
            ok = True
            status_code = 200
            content = b'{"ok": true}'
            reason = "OK"
            headers: dict = {}

            def json(self):
                return {"ok": True}

        def fake_request(method, url, **kwargs):
            captured["method"] = method
            captured["url"] = url
            captured.update(kwargs)
            return FakeResponse()

        worker = NetworkWorker(
            "https://example.com/schedules",
            HTTP.POST,
            {"name": "Осень", "tz": "Europe/Moscow"},
            params=True,
        )
        with patch("app.network.workers.requests.request", side_effect=fake_request):
            worker.run()

        self.assertIsNone(captured["json"])
        self.assertEqual(captured["params"], {"name": "Осень", "tz": "Europe/Moscow"})

    def test_group_picker_emits_none_and_updates_text(self) -> None:
        schedules = {
            "s1": {"name": "Осень", "groups": [("g1", "ИВТ-21")]},
            "s2": {"name": "Удалённое", "groups": [("g2", "ИВТ-22")], "_state": "delete"},
        }
        picker = GroupPicker(schedules, "s1", "g1")
        self.addCleanup(picker.deleteLater)
        self.assertEqual(picker.text(), "Осень / ИВТ-21")
        # Deleted schedule must not appear in menu
        sub_titles = [a.text() for a in picker.menu().actions()]
        self.assertNotIn("Удалённое", sub_titles)

        emitted: list[tuple] = []
        picker.changed.connect(lambda sid, gid: emitted.append((sid, gid)))
        no_group_action = picker.menu().actions()[0]
        picker._on_triggered(no_group_action)

        self.assertEqual(emitted, [(None, None)])
        self.assertEqual(picker.text(), "Не привязан")


class AdminPushAndCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.service = ScheduleService(self.conn)
        apply_schedule_json(self.conn, _sample_schedule(has_week_parity=False))

    def tearDown(self) -> None:
        self.conn.close()

    def test_has_week_parity_auto_updates_on_lesson_mutations(self) -> None:
        self.assertFalse(self.service.groups.get("group-1").has_week_parity)

        self.service.update_lesson_field("lesson-1", "week_parity", "odd")
        self.assertTrue(self.service.groups.get("group-1").has_week_parity)
        payload = self.service._group_payload("sched-1", "group-1")
        self.assertTrue(payload["has_week_parity"])

        self.service.update_lesson_field("lesson-1", "week_parity", "all")
        self.assertFalse(self.service.groups.get("group-1").has_week_parity)

        odd_lesson = self.service.add_lesson(
            "group-1", "monday", subject="Физика", week_parity="even"
        )
        self.assertTrue(self.service.groups.get("group-1").has_week_parity)

        self.service.delete_lesson(odd_lesson.id, "group-1", "monday")
        self.assertFalse(self.service.groups.get("group-1").has_week_parity)

    def test_push_tracks_max_version_and_handles_401(self) -> None:
        group2 = self.service.add_group("sched-1", "ИВТ-22")
        self.service.update_lesson_field("lesson-1", "subject", "Алгебра")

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

        # Finish higher version first, lower version second
        self.assertEqual(len(captured), 2)
        captured[0][1]({"id": "group-1", "version": 5})
        captured[1][1]({"id": group2.id, "version": 3})

        self.assertEqual(self.service.schedules.get("sched-1").version, 5)
        self.assertEqual(results, [(True, "Изменения сохранены на сервере.")])

        # Now verify 401 emits both syncFinished(False) and authenticationFailed
        self.service.update_lesson_field("lesson-1", "subject", "Геометрия")
        captured.clear()
        results.clear()
        auth_errors: list[str] = []
        self.service.authenticationFailed.connect(auth_errors.append)

        with (
            patch.object(type(settings), "access_token", property(lambda _self: "tok")),
            patch("app.database.service.worker_manager.run", side_effect=fake_run),
        ):
            self.service.push_all_to_server()

        captured[0][2]({"detail": "Token expired", "status_code": 401})
        self.assertEqual(len(results), 1)
        self.assertFalse(results[0][0])
        self.assertEqual(auth_errors, ["Token expired"])

    def test_clear_server_cache_preserves_local_schedule(self) -> None:
        apply_local_schedule_json(
            self.conn,
            {
                "schedule_id": ALWAYS_EDITABLE,
                "name": "Мои",
                "groups": [
                    {
                        "id": "local-g",
                        "name": "Курсы",
                        "days": {
                            "monday": [
                                {
                                    "id": "local-l",
                                    "subject": "Рисование",
                                    "from_time": "10:00",
                                    "to_time": "11:00",
                                }
                            ]
                        },
                    }
                ],
            },
        )
        self.service.add_group("sched-1", "UnsavedGroup")
        self.assertTrue(self.service.has_any_unsynced())

        self.service.clear_server_cache()

        self.assertFalse(self.service.has_any_unsynced())
        self.assertIsNone(self.service.schedules.get("sched-1"))
        self.assertIsNotNone(self.service.schedules.get(ALWAYS_EDITABLE))
        self.assertEqual(len(self.service.groups.list_for_schedule(ALWAYS_EDITABLE)), 1)


class MainWindowAndAccountSwitchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.service = ScheduleService(self.conn)
        self._orig_weekend = settings.weekend_hide
        self._orig_role = settings.get("auth/role")
        self._orig_user = settings.username
        self._orig_token = settings.access_token
        self._orig_refresh = settings.refresh_token
        self._orig_remember = settings.remember_me
        self._orig_url = settings.base_url
        self._orig_sem = settings.get("data/semester_params")
        self._orig_auth_user = auth_manager._user

    def tearDown(self) -> None:
        self.conn.close()
        settings.weekend_hide = self._orig_weekend
        if self._orig_role is None:
            settings.remove("auth/role")
        else:
            settings.set("auth/role", self._orig_role)
        settings.username = self._orig_user
        settings.access_token = self._orig_token
        settings.refresh_token = self._orig_refresh
        settings.remember_me = self._orig_remember
        settings.base_url = self._orig_url
        if self._orig_sem is None:
            settings.remove("data/semester_params")
        else:
            settings.set("data/semester_params", self._orig_sem)
        auth_manager._user = self._orig_auth_user

    def test_user_window_sets_valid_week_parity_not_day_name(self) -> None:
        apply_schedule_json(
            self.conn,
            _sample_schedule(has_week_parity=True, day="monday", week_parity="odd"),
        )
        window = MainWindow(self.service, AUTH_LEVEL.USER, "student")
        self.addCleanup(window.cleanup)
        self.addCleanup(window.deleteLater)

        with patch("app.ui.windows.MainWindow.get_parity", return_value=False):
            window.reload_data(["sched-1"])

        self.assertIn(window.state.parity, {key for key, _ in WEEK_PARITY})
        self.assertEqual(window.state.parity, "odd")
        self.assertEqual(window.parity_selector.currentIndex(), 1)

        with patch("app.ui.windows.MainWindow.get_parity", return_value=True):
            window.reload_data(["sched-1"])

        self.assertEqual(window.state.parity, "even")
        self.assertEqual(window.parity_selector.currentIndex(), 2)

    def test_day_widget_edit_mode_stays_synced_on_empty_days(self) -> None:
        widget = DayWidget(allow_edit=True, mark=False)
        self.addCleanup(widget.deleteLater)

        widget.control_panel.setChecked(True)
        self.assertTrue(widget.edit_mode)
        self.assertFalse(widget.add_lesson_button.isHidden())

        # Switching to an empty day must NOT desync control_panel vs edit_mode
        widget.update_data([])
        self.assertTrue(widget.control_panel.isChecked())
        self.assertTrue(widget.edit_mode)
        self.assertFalse(widget.add_lesson_button.isHidden())

        # Disabling editing must uncheck control_panel and exit edit_mode
        widget.set_editable(False)
        self.assertFalse(widget.control_panel.isChecked())
        self.assertFalse(widget.edit_mode)
        self.assertTrue(widget.add_lesson_button.isHidden())

    def test_admin_group_panel_visibility_and_cleanup_disconnects_signals(self) -> None:
        apply_schedule_json(self.conn, _sample_schedule())
        win1 = MainWindow(self.service, AUTH_LEVEL.ADMIN, "admin1")
        self.addCleanup(win1.deleteLater)
        win1.reload_data(["sched-1"])
        self.assertFalse(win1.group_control.isHidden())

        # Empty schedules hides group_control and day edit controls
        win1.reload_data([])
        self.assertTrue(win1.group_control.isHidden())

        win1.cleanup()
        win2 = MainWindow(self.service, AUTH_LEVEL.ADMIN, "admin2")
        self.addCleanup(win2.cleanup)
        self.addCleanup(win2.deleteLater)

        with patch("app.ui.windows.MainWindow.QMessageBox.information") as info_mock:
            self.service.syncFinished.emit(True, "ok")
        self.assertEqual(info_mock.call_count, 1)

    def test_admin_logout_prompts_before_clearing_token_and_supports_cancel(self) -> None:
        apply_schedule_json(self.conn, _sample_schedule())
        self.service.update_lesson_field("lesson-1", "subject", "Изменено")
        settings.access_token = "valid-token"

        window = MainWindow(self.service, AUTH_LEVEL.ADMIN, "admin")
        self.addCleanup(window.cleanup)
        self.addCleanup(window.deleteLater)
        window.reload_data(["sched-1"])

        # Cancel keeps token & unsaved edits
        with (
            patch(
                "app.ui.windows.MainWindow.QMessageBox.question",
                return_value=QMessageBox.StandardButton.Cancel,
            ),
            patch.object(auth_manager, "logout") as logout_mock,
        ):
            window._request_logout()
        logout_mock.assert_not_called()
        self.assertEqual(settings.access_token, "valid-token")
        self.assertTrue(self.service.has_any_unsynced())

        # Yes pushes while token is still valid, then logs out on syncFinished
        pushed: list[tuple] = []

        def fake_run(worker, on_ok=None, on_err=None):
            pushed.append((worker, on_ok, on_err))
            return worker

        with (
            patch(
                "app.ui.windows.MainWindow.QMessageBox.question",
                return_value=QMessageBox.StandardButton.Yes,
            ),
            patch("app.database.service.worker_manager.run", side_effect=fake_run),
            patch.object(auth_manager, "logout") as logout_mock,
        ):
            window._request_logout()
            self.assertEqual(len(pushed), 1)
            self.assertEqual(
                pushed[0][0].request_headers["Authorization"], "Bearer valid-token"
            )
            logout_mock.assert_not_called()
            pushed[0][1]({"id": "group-1", "version": 2})
            logout_mock.assert_called_once()

    def test_hidden_weekend_fallback_on_load_and_toggle(self) -> None:
        settings.weekend_hide = {"saturday": True, "sunday": True}
        with patch("app.ui.windows.MainWindow.date") as mock_date:
            mock_date.today.return_value = date(2026, 12, 13)  # Sunday
            window = MainWindow(self.service, AUTH_LEVEL.NONE, "guest")
        self.addCleanup(window.cleanup)
        self.addCleanup(window.deleteLater)

        self.assertTrue(window.day_tabs.isTabVisible(window.day_tabs.currentIndex()))
        self.assertEqual(window.state.day, "monday")

        # Toggling hide on Monday (index 0) must not crash with index - 1
        window._hide_weekend_days(force_update=True)
        self.assertEqual(window.day_tabs.currentIndex(), 0)

    def test_data_loader_ignores_stale_responses_after_reset(self) -> None:
        loader = DataLoader()
        self.addCleanup(loader.deleteLater)
        loaded_events: list = []
        loader.loaded.connect(loaded_events.append)

        captured: list[tuple] = []

        def fake_run(worker, on_ok=None, on_err=None):
            captured.append((worker, on_ok, on_err))
            return worker

        with patch("app.network.data_loader.worker_manager.run", side_effect=fake_run):
            loader.load(AUTH_LEVEL.OWNER, "tok-owner")
            self.assertEqual(len(captured), 1)
            old_owner_cb = captured[0][1]

            loader.reset()
            # Late response from previous owner session must be ignored
            old_owner_cb([{"id": "u1", "username": "owner", "role": "owner"}])

        self.assertEqual(len(captured), 1)
        self.assertEqual(loaded_events, [])

    def test_auth_manager_resets_busy_and_fetches_me_on_refresh(self) -> None:
        mgr = AuthManager()
        self.addCleanup(mgr.deleteLater)
        failed: list[str] = []
        mgr.request_failed.connect(failed.append)

        mgr._busy = True
        mgr._on_login_ok("not-a-dict")
        self.assertFalse(mgr._busy)
        self.assertEqual(len(failed), 1)

        # Refresh must call /auth/me to fetch up-to-date role and id
        captured: list[tuple] = []
        logged_in: list[dict] = []
        mgr.login_success.connect(logged_in.append)

        def fake_run(worker, on_ok=None, on_err=None):
            captured.append((worker, on_ok, on_err))
            return worker

        with patch("app.managers.auth_manager.worker_manager.run", side_effect=fake_run):
            settings.refresh_token = "ref-1"
            mgr.refresh()
            self.assertEqual(len(captured), 1)
            captured[0][1]({"access_token": "acc-2", "refresh_token": "ref-2"})
            self.assertEqual(len(captured), 2)
            self.assertEqual(captured[1][0].url, "/auth/me")
            captured[1][1]({"id": "u-42", "username": "promoted", "role": "admin"})

        self.assertEqual(logged_in, [{"id": "u-42", "username": "promoted", "role": "admin"}])
        self.assertEqual(settings.role, "admin")
        self.assertEqual(settings.username, "promoted")

    def test_controller_start_skips_auto_login_when_no_url_and_resets_login_form(self) -> None:
        settings.base_url = ""
        settings.remember_me = True
        settings.refresh_token = "ref-token"

        controller = AppController()
        self.addCleanup(controller._close_main_window)
        self.addCleanup(controller.deleteLater)

        with (
            patch.object(auth_manager, "try_auto_login") as auto_mock,
            patch("app.ui.windows.LoginWindow.LoginWindow.show_server_link_input") as link_mock,
        ):
            controller.start()

        auto_mock.assert_not_called()
        link_mock.assert_called_once()

        # Verify show_login clears credentials in reused LoginWindow
        controller.login_window.input1.setText("alice")
        controller.login_window.input2.setText("secret123")
        controller.show_login()
        self.assertEqual(controller.login_window.login, "")
        self.assertEqual(controller.login_window.password, "")
        self.assertEqual(controller.login_window.input1.text(), "")
        self.assertEqual(controller.login_window.input2.text(), "")
        controller.login_window.close()
        controller.login_window.deleteLater()


if __name__ == "__main__":
    unittest.main()
