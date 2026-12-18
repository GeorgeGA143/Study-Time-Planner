from __future__ import annotations

import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from app.database.dataclasses import User
from app.ui.widgets.owner.dialogs import RenameRequests
from app.ui.windows.OwnerWindow import OwnerWindow
from app.ui.widgets.owner.UserCard import UserCard


class OwnerWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def test_rename_accept_keeps_other_pending_edits(self):
        window = OwnerWindow("owner")
        self.addCleanup(window.deleteLater)
        user = User("u1", "before", "", "user", None, None, True)
        with patch("app.ui.windows.OwnerWindow.worker_manager.run"):
            window.reload_data([{}, {"u1": user}])
        self.assertTrue(window._rename_request_timer.isActive())
        panel = window.users_panel
        for requests in (
            [{"user_id": "u1", "username": "after"}],
            {"u1": {"username": "after"}},
        ):
            panel.set_rename_request(requests)
            self.assertEqual(panel._rename_requests, {"u1": "after"})
        window._on_user_changed("u1", "role", "admin")
        window._rename_accepted({"id": "u1", "username": "after"})
        self.assertEqual(user.username, "after")
        self.assertEqual(window._user_changes["u1"], {"role": "admin"})
        self.assertEqual(panel._rename_requests, {})

    def test_expired_session_on_save(self):
        window = OwnerWindow("owner")
        self.addCleanup(window.deleteLater)
        window._saving = True
        with patch("app.ui.windows.OwnerWindow.auth_manager.expire") as expire:
            window._save_failed({"status_code": 401, "detail": "Expired"})
            expire.assert_called_once_with("Expired")
        self.assertFalse(window._saving)

    def test_rename_buttons_are_independent(self):
        dialog = RenameRequests({"a": ("Ann", "Anna"), "b": ("Tom", "Tomas")})
        self.addCleanup(dialog.deleteLater)
        dialog.buttons["a"].click()
        self.assertEqual(dialog.selected_users(), ["a"])

    def test_metadata_and_users_are_staged_before_network_save(self) -> None:
        window = OwnerWindow("owner")
        self.addCleanup(window.deleteLater)
        window.reload_data([
            {
                "schedule-1": {
                    "schedule_id": "schedule-1",
                    "name": "Осень",
                    "timezone": "Asia/Bishkek",
                    "semester_start": "2026-09-01",
                    "groups": [("group-1", "A-1")],
                }
            },
            {
                "user-1": User(
                    "user-1", "student", "", "user",
                    "schedule-1", "group-1", True,
                ),
                "owner-1": User(
                    "owner-1", "owner", "", "owner",
                    None, None, True,
                ),
            },
        ])

        self.assertEqual(window.schedule_selected, "schedule-1")
        self.assertEqual(window.schedule_list.count(), 1)
        owner_card = next(
            card for card in window.users_panel.list_box.findChildren(UserCard)
            if card.user_id == "owner-1"
        )
        self.assertFalse(owner_card.isEnabled())
        self.assertFalse(window._has_pending_changes())

        # An account is detached before its schedule reaches DELETE.  This
        # prevents a saved account from retaining a dangling schedule_id.
        window._on_schedule_delete()
        user = window.users["user-1"]
        self.assertIsNone(user.schedule_id)
        self.assertIsNone(user.group_id)
        self.assertEqual(window._user_changes["user-1"], {
            "schedule_id": None,
            "group_id": None,
        })

        window._on_schedule_add({
            "name": "Весна",
            "timezone": "Europe/Moscow",
            "semester_start": "2027-02-01",
        })

        created = next(
            schedule for schedule in window.schedules.values()
            if schedule.get("_state") == "create"
        )
        self.assertEqual(created["timezone"], "Europe/Moscow")
        self.assertEqual(created["semester_start"], "2027-02-01")
        self.assertTrue(window._has_pending_changes())


if __name__ == "__main__":
    unittest.main()
