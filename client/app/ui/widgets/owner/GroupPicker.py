from typing import Any

from app.core.constants import NO_GROUP
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QMenu, QToolButton


class GroupPicker(QToolButton):
    changed = pyqtSignal(object, object)

    def __init__(
        self, schedules: dict[str, Any],
        schedule_id: str | None,
        group_id: str | None,
    ):
        super().__init__()
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.schedules = schedules
        self._labels: dict[tuple[str | None, str | None], str] = {
            (None, None): NO_GROUP
        }

        self._menu = QMenu(self)
        self._menu.setObjectName("group-picker")
        self._menu.addAction(NO_GROUP).setData((None, None))
        text = NO_GROUP
        for id, schedule in self.schedules.items():
            if schedule.get("_state") == "delete":
                continue
            name = schedule["name"]
            groups = schedule.get("groups", [])

            if len(groups) == 0: continue

            sub = self._menu.addMenu(name)
            sub.setObjectName("group")
            for gid, gname in groups:
                label = f"{name} / {gname}"
                self._labels[(id, gid)] = label
                sub.addAction(gname).setData((id, gid))
                if (id, gid) == (schedule_id, group_id):
                    text = label

        self.setText(text)
        self.setMenu(self._menu)
        self._menu.triggered.connect(self._on_triggered)

    def _on_triggered(self, action) -> None:
        sid, gid = action.data()
        self.setText(self._labels.get((sid, gid), NO_GROUP))
        self.changed.emit(sid, gid)
