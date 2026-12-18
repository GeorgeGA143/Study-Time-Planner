from __future__ import annotations

import importlib.util
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QDialog

from app.controller import AppController
from app.core.constants import ALWAYS_EDITABLE
from app.core.settings import settings
from app.database.main import init_db
from app.database.service import ScheduleService
from app.database.sync import apply_local_schedule_json
from app.network.data_loader import DataLoader
from app.ui.widgets.EnterPath import EnterPath


def _load_start_module():
    start_path = Path(__file__).resolve().parents[2] / "start.py"
    spec = importlib.util.spec_from_file_location("root_start_module", start_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _seed_local_schedule(conn: sqlite3.Connection) -> None:
    apply_local_schedule_json(
        conn,
        {
            "schedule_id": ALWAYS_EDITABLE,
            "name": "Мои",
            "groups": [
                {
                    "id": "g-local-1",
                    "name": "Курсы",
                    "has_week_parity": True,
                    "days": {
                        "monday": [
                            {
                                "id": "l-local-1",
                                "subject": "Английский",
                                "classroom": "204",
                                "teacher": "Петрова",
                                "from_time": "18:00",
                                "to_time": "19:30",
                                "week_parity": "odd",
                                "marked": True,
                            }
                        ]
                    },
                }
            ],
        },
    )
    conn.commit()


class LocalScheduleRecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        init_db(self.conn)
        self._orig_had_path = settings.contains("data/schedule_json_path")
        self._orig_path = settings.get("data/schedule_json_path")

    def tearDown(self) -> None:
        self.conn.close()
        if self._orig_had_path:
            settings.set("data/schedule_json_path", self._orig_path)
        else:
            settings.remove("data/schedule_json_path")

    def test_missing_file_detects_sqlite_backup_and_restores_on_create(self) -> None:
        _seed_local_schedule(self.conn)
        loader = DataLoader(conn=self.conn)
        self.addCleanup(loader.deleteLater)

        needs_events: list[tuple[str, bool]] = []
        loaded_events: list[list[str]] = []
        loader.needsLocal.connect(lambda reason, has_db: needs_events.append((reason, has_db)))
        loader.loaded.connect(loaded_events.append)

        with tempfile.TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "missing.json"
            settings.schedule_json_path = target

            loader.load_local_only(safe=False)
            self.assertEqual(needs_events, [("missing", True)])
            self.assertEqual(loaded_events, [])

            loader.load_local_only(safe=True)
            self.assertEqual(loaded_events, [[ALWAYS_EDITABLE]])
            self.assertTrue(target.is_file())

            restored = json.loads(target.read_text("utf-8"))
            self.assertEqual(restored["schedule_id"], ALWAYS_EDITABLE)
            self.assertEqual(restored["name"], "Мои")
            self.assertEqual(len(restored["groups"]), 1)
            self.assertEqual(restored["groups"][0]["name"], "Курсы")
            monday = restored["groups"][0]["days"]["monday"]
            self.assertEqual(len(monday), 1)
            self.assertEqual(monday[0]["subject"], "Английский")
            self.assertEqual(monday[0]["classroom"], "204")
            self.assertEqual(monday[0]["teacher"], "Петрова")
            self.assertTrue(monday[0]["marked"])

    def test_corrupted_json_preserves_sqlite_and_restores_on_create(self) -> None:
        _seed_local_schedule(self.conn)
        loader = DataLoader(conn=self.conn)
        self.addCleanup(loader.deleteLater)

        needs_events: list[tuple[str, bool]] = []
        loaded_events: list[list[str]] = []
        failed_events: list[str] = []
        loader.needsLocal.connect(lambda reason, has_db: needs_events.append((reason, has_db)))
        loader.loaded.connect(loaded_events.append)
        loader.failed.connect(failed_events.append)

        with tempfile.TemporaryDirectory() as tmpdir:
            corrupted_syntax = Path(tmpdir) / "broken_syntax.json"
            corrupted_syntax.write_text("{not valid json", encoding="utf-8")
            settings.schedule_json_path = corrupted_syntax

            loader.load_local_only(safe=False)
            self.assertEqual(needs_events, [("corrupted", True)])
            self.assertEqual(failed_events, [])

            # Also test structurally corrupted JSON (valid JSON, broken lesson schema)
            corrupted_schema = Path(tmpdir) / "broken_schema.json"
            corrupted_schema.write_text(
                json.dumps(
                    {
                        "schedule_id": ALWAYS_EDITABLE,
                        "name": "Сломанное",
                        "groups": [
                            {
                                "id": "bad-g",
                                "name": "Bad",
                                "days": {"monday": [{"id": "missing-subject"}]},
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            settings.schedule_json_path = corrupted_schema
            needs_events.clear()

            loader.load_local_only(safe=False)
            self.assertEqual(needs_events, [("corrupted", True)])
            # SQLite data must remain rolled back and intact
            service = ScheduleService(self.conn)
            self.assertTrue(service.has_local_schedule())
            self.assertEqual(
                service.groups.list_for_schedule(ALWAYS_EDITABLE)[0].name, "Курсы"
            )

            # Selecting "Создать и подтвердить" overwrites the corrupted file with SQLite data
            loader.load_local_only(safe=True)
            self.assertEqual(loaded_events, [[ALWAYS_EDITABLE]])
            restored = json.loads(corrupted_schema.read_text("utf-8"))
            self.assertEqual(restored["groups"][0]["name"], "Курсы")
            self.assertEqual(
                restored["groups"][0]["days"]["monday"][0]["subject"], "Английский"
            )

    def test_missing_file_without_sqlite_backup_creates_empty_schedule(self) -> None:
        loader = DataLoader(conn=self.conn)
        self.addCleanup(loader.deleteLater)

        needs_events: list[tuple[str, bool]] = []
        loaded_events: list[list[str]] = []
        loader.needsLocal.connect(lambda reason, has_db: needs_events.append((reason, has_db)))
        loader.loaded.connect(loaded_events.append)

        with tempfile.TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "fresh.json"
            settings.schedule_json_path = target

            loader.load_local_only(safe=False)
            self.assertEqual(needs_events, [("missing", False)])

            loader.load_local_only(safe=True)
            self.assertEqual(loaded_events, [[ALWAYS_EDITABLE]])
            created = json.loads(target.read_text("utf-8"))
            self.assertEqual(created["schedule_id"], ALWAYS_EDITABLE)
            self.assertEqual(created["groups"], [])

    def test_controller_enter_path_create_and_confirm_writes_sqlite_data(self) -> None:
        _seed_local_schedule(self.conn)
        controller = AppController()
        self.addCleanup(controller._close_main_window)
        self.addCleanup(controller.deleteLater)
        controller.loader._conn = self.conn

        loaded_events: list[list[str]] = []
        controller.loader.loaded.connect(loaded_events.append)

        with tempfile.TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "restored.json"
            settings.schedule_json_path = target

            captured_notes: list[str] = []

            def fake_exec(dialog_self: EnterPath) -> int:
                captured_notes.append(dialog_self.findChild(object, "enter-path").text())
                dialog_self._on_accept_2(False)
                return QDialog.DialogCode.Accepted

            with patch.object(EnterPath, "exec", fake_exec):
                controller.loader.load_local_only(safe=False)

            self.assertEqual(len(captured_notes), 1)
            self.assertIn("локальной базы", captured_notes[0])
            self.assertEqual(loaded_events, [[ALWAYS_EDITABLE]])
            self.assertTrue(target.is_file())
            restored = json.loads(target.read_text("utf-8"))
            self.assertEqual(restored["groups"][0]["name"], "Курсы")
            self.assertEqual(
                restored["groups"][0]["days"]["monday"][0]["subject"], "Английский"
            )


class StartScriptTests(unittest.TestCase):
    def setUp(self) -> None:
        self.start = _load_start_module()

    def test_ask_client_action_supports_compile_run_and_cancel(self) -> None:
        with patch("builtins.input", side_effect=["invalid", "1"]):
            self.assertEqual(self.start._ask_client_action(), "compile")
        with patch("builtins.input", side_effect=["2"]):
            self.assertEqual(self.start._ask_client_action(), "run")
        with patch("builtins.input", side_effect=["3"]):
            self.assertEqual(self.start._ask_client_action(), "cancel")
        with patch("builtins.input", side_effect=[""]):
            self.assertEqual(self.start._ask_client_action(), "cancel")

    def test_both_waits_for_health_and_stops_server_on_client_exit(self):
        with (
            patch.object(self.start, "launch_server", return_value=0) as setup,
            patch.object(self.start.subprocess, "Popen") as spawn,
            patch.object(self.start, "_ready", side_effect=[False, False, True]),
            patch.object(self.start.time, "sleep"),
            patch.object(self.start, "launch_client", return_value=7) as client,
        ):
            server = spawn.return_value
            server.poll.return_value = None
            self.assertEqual(self.start.main(["both", "--port", "9876", "--host", "0.0.0.0"]), 7)
            self.assertIn("--init-only", setup.call_args.args[0])
            client.assert_called_once_with("http://127.0.0.1:9876")
            server.wait.assert_called_once()

    def test_both_does_not_open_client_after_server_failure(self):
        with (
            patch.object(self.start, "launch_server", return_value=0),
            patch.object(self.start.subprocess, "Popen") as spawn,
            patch.object(self.start, "_ready", return_value=False),
            patch.object(self.start, "launch_client") as client,
            patch("builtins.input", return_value="4"),
        ):
            server = spawn.return_value
            server.poll.return_value = server.returncode = 3
            self.assertEqual(self.start.main([]), 3)
            client.assert_not_called()

    def test_both_does_not_reuse_another_server(self):
        with (
            patch.object(self.start, "launch_server", return_value=0),
            patch.object(self.start.subprocess, "Popen") as spawn,
            patch.object(self.start, "_ready", return_value=True),
            patch.object(self.start, "launch_client") as client,
        ):
            self.assertEqual(self.start.main(["both"]), 1)
            spawn.assert_not_called()
            client.assert_not_called()

    def test_both_times_out_and_reaps_unresponsive_server(self):
        with (
            patch.object(self.start, "launch_server", return_value=0),
            patch.object(self.start.subprocess, "Popen") as spawn,
            patch.object(self.start, "_ready", return_value=False),
            patch.object(self.start.time, "monotonic", side_effect=[0, 31]),
        ):
            server = spawn.return_value
            server.poll.return_value = None
            server.wait.side_effect = [self.start.subprocess.TimeoutExpired("test", 5), 0]
            self.assertEqual(self.start.main(["both"]), 1)
            server.kill.assert_called_once()
            self.assertEqual(server.wait.call_count, 2)

    def test_main_dispatches_three_client_options(self) -> None:
        # 1: compile client, then skip server
        with (
            patch.object(self.start, "_ask_client_action", return_value="compile"),
            patch.object(self.start, "compile_client", return_value=True) as compile_mock,
            patch.object(self.start, "launch_client") as run_client_mock,
            patch.object(self.start, "_ask_yes_no", return_value=False),
        ):
            self.assertEqual(self.start.main([]), 0)
            compile_mock.assert_called_once()
            run_client_mock.assert_not_called()

        # 2: launch client directly
        with (
            patch.object(self.start, "_ask_client_action", return_value="run"),
            patch.object(self.start, "compile_client") as compile_mock,
            patch.object(self.start, "launch_client", return_value=0) as run_client_mock,
            patch.object(self.start, "_ask_yes_no") as server_prompt_mock,
        ):
            self.assertEqual(self.start.main([]), 0)
            compile_mock.assert_not_called()
            run_client_mock.assert_called_once()
            server_prompt_mock.assert_not_called()

        # 3: cancel client, launch server
        with (
            patch.object(self.start, "_ask_client_action", return_value="cancel"),
            patch.object(self.start, "compile_client") as compile_mock,
            patch.object(self.start, "launch_client") as run_client_mock,
            patch.object(self.start, "_ask_yes_no", return_value=True),
            patch.object(self.start, "launch_server", return_value=0) as server_mock,
        ):
            self.assertEqual(self.start.main(["--port", "9000"]), 0)
            compile_mock.assert_not_called()
            run_client_mock.assert_not_called()
            server_mock.assert_called_once_with(["--port", "9000"])


if __name__ == "__main__":
    unittest.main()
