"""Regression tests for the boundary between offline and server schedules.

Run from ``client/`` with:
``.venv/bin/python -m unittest discover -s tests -v``.
"""

from __future__ import annotations

import sqlite3
import unittest

from app.core.constants import ALWAYS_EDITABLE
from app.database.main import init_db
from app.database.sync import apply_local_schedule_json, apply_schedule_json


def _lesson(lesson_id: str, subject: str, *, version: int = 1) -> dict:
    return {
        "id": lesson_id,
        "subject": subject,
        "from_time": "09:00",
        "to_time": "10:00",
        "week_parity": "all",
        "version": version,
    }


def _schedule(
    schedule_id: str, name: str, group_name: str, lesson_subject: str,
    *, version: int = 1,
) -> dict:
    return {
        "schedule_id": schedule_id,
        "name": name,
        "version": version,
        "groups": [{
            "id": "shared-group",
            "name": group_name,
            "version": version,
            "days": {"monday": [_lesson("shared-lesson", lesson_subject, version=version)]},
        }],
    }


class ScheduleSyncTests(unittest.TestCase):
    def setUp(self) -> None:
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        init_db(self.connection)

    def tearDown(self) -> None:
        self.connection.close()

    def test_server_ids_cannot_replace_offline_schedule(self) -> None:
        local = _schedule(
            ALWAYS_EDITABLE, "Локальное", "Локальная группа", "Локальная пара"
        )
        local["groups"][0]["id"] = "shared-group"
        local["groups"][0]["days"]["monday"][0]["id"] = "shared-lesson"
        apply_local_schedule_json(self.connection, local)

        apply_schedule_json(
            self.connection,
            _schedule("server-1", "Серверное", "Серверная группа", "Серверная пара"),
        )

        local_group = self.connection.execute(
            "SELECT id, name, schedule_id FROM groups WHERE schedule_id=?",
            (ALWAYS_EDITABLE,),
        ).fetchone()
        local_lesson = self.connection.execute(
            "SELECT subject FROM lessons WHERE group_id=?", (local_group["id"],)
        ).fetchone()
        server_group = self.connection.execute(
            "SELECT name FROM groups WHERE id='shared-group'"
        ).fetchone()

        self.assertTrue(local_group["id"].startswith("local-group:"))
        self.assertEqual(local_group["name"], "Локальная группа")
        self.assertEqual(local_lesson["subject"], "Локальная пара")
        self.assertEqual(server_group["name"], "Серверная группа")

    def test_new_server_snapshot_overwrites_diverged_server_cache(self) -> None:
        apply_schedule_json(
            self.connection,
            _schedule("server-1", "Серверное", "Группа", "Математика"),
        )
        self.connection.execute(
            "UPDATE schedules SET name='Старое локальное имя', dirty=1 WHERE id='server-1'"
        )
        self.connection.execute(
            "UPDATE groups SET name='Старая локальная группа', dirty=1 WHERE id='shared-group'"
        )
        self.connection.execute(
            "UPDATE lessons SET subject='Старая локальная пара', dirty=1 WHERE id='shared-lesson'"
        )
        self.connection.commit()

        result = apply_schedule_json(
            self.connection,
            _schedule("server-1", "Новое серверное", "Новая группа", "Физика"),
        )

        schedule = self.connection.execute(
            "SELECT name, dirty FROM schedules WHERE id='server-1'"
        ).fetchone()
        group = self.connection.execute(
            "SELECT name, dirty FROM groups WHERE id='shared-group'"
        ).fetchone()
        lesson = self.connection.execute(
            "SELECT subject, dirty FROM lessons WHERE id='shared-lesson'"
        ).fetchone()
        self.assertEqual((schedule["name"], schedule["dirty"]), ("Новое серверное", 0))
        self.assertEqual((group["name"], group["dirty"]), ("Новая группа", 0))
        self.assertEqual((lesson["subject"], lesson["dirty"]), ("Физика", 0))
        self.assertEqual({conflict.entity_type for conflict in result.conflicts}, {
            "schedule", "group", "lesson",
        })


if __name__ == "__main__":
    unittest.main()
