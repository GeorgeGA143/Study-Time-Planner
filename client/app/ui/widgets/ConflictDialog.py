from __future__ import annotations

from typing import Any

from app.core.constants import DAYS, WEEK_PARITY
from app.database.sync import SyncConflict
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFrame,
    QGroupBox,
    QRadioButton,
    QScrollArea,
    QWidget,
)

from .minor import Button, HBox, Label, VBox

_DAY_LABELS = dict(DAYS)
_PARITY_LABELS = dict(WEEK_PARITY)


def _format_lesson(payload: dict[str, Any] | None) -> str:
    if not payload:
        return "—"
    if payload.get("deleted"):
        return "Удалено"
    parts: list[str] = []
    subject = str(payload.get("subject", "")).strip() or "(без названия)"
    parts.append(subject)

    day_key = payload.get("day_of_week")
    day_label = _DAY_LABELS.get(str(day_key), str(day_key)) if day_key else ""
    from_time = str(payload.get("from_time", "")).strip()
    to_time = str(payload.get("to_time", "")).strip()
    time_part = f"{from_time}–{to_time}" if from_time or to_time else ""
    when = ", ".join(p for p in (day_label, time_part) if p)
    if when:
        parts.append(when)

    parity = str(payload.get("week_parity", "all"))
    if parity and parity != "all":
        parts.append(_PARITY_LABELS.get(parity, parity))

    classroom = str(payload.get("classroom") or "").strip()
    if classroom:
        parts.append(f"ауд. {classroom}")

    teacher = str(payload.get("teacher") or "").strip()
    if teacher:
        parts.append(f"преп. {teacher}")

    return " · ".join(parts)


def _format_local_summary(conflict: SyncConflict) -> str:
    if conflict.kind == "delete_vs_edit":
        return "Удалено вами локально"
    if conflict.entity_type == "lesson":
        return _format_lesson(conflict.local_payload)
    if conflict.entity_type == "group":
        name = (
            (conflict.local_payload or {}).get("name")
            or conflict.name
            or conflict.entity_id
        )
        return f"Группа «{name}»"
    return conflict.name or conflict.entity_id


def _format_server_summary(conflict: SyncConflict) -> str:
    sp = conflict.server_payload
    if sp.get("deleted"):
        return "Удалено другим администратором на сервере"
    if conflict.entity_type == "lesson":
        text = _format_lesson(sp)
        if sp.get("version") is not None:
            text += f" (версия {sp['version']})"
        return text
    if conflict.entity_type == "group":
        name = sp.get("name") or conflict.name or conflict.entity_id
        ver = f" (версия {sp['version']})" if sp.get("version") is not None else ""
        return f"Группа «{name}»{ver}"
    name = sp.get("name") or conflict.name or conflict.entity_id
    ver = f" (версия {sp['version']})" if sp.get("version") is not None else ""
    return f"{name}{ver}"


def _choice_labels(conflict: SyncConflict) -> tuple[str, str, str]:
    """Return (local_label, server_label, default_choice)."""
    if conflict.kind == "delete_vs_edit":
        return (
            "Всё равно удалить (моя версия)",
            "Восстановить версию сервера",
            "server",
        )
    if conflict.kind == "edit_vs_delete" or conflict.server_payload.get("deleted"):
        return (
            "Оставить и воссоздать мою версию",
            "Принять удаление с сервера",
            "local",
        )
    return (
        "Оставить мою версию",
        "Взять версию сервера",
        "local",
    )


class ConflictDialog(QDialog):
    def __init__(
        self,
        conflicts: list[SyncConflict],
        *,
        from_push: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("conflict-dialog")
        self.setWindowTitle("Конфликт одновременного редактирования")
        self.setMinimumSize(580, 380)
        self.resize(680, 480)

        self._conflicts = list(conflicts)
        self._from_push = from_push
        self._choices: list[tuple[SyncConflict, QRadioButton, QRadioButton]] = []

        intro = Label(
            "Другой администратор изменил те же записи на сервере. "
            "Неконфликтующие изменения уже объединены автоматически.\n"
            "Выберите, какую версию оставить для каждой конфликтной записи:",
            "conflict-intro",
        )
        intro.setWordWrap(True)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        content = QWidget()
        cards_layout = VBox(parent=content)
        cards_layout.setSpacing(12)
        cards_layout.setContentsMargins(4, 4, 4, 4)

        type_labels = {
            "schedule": "Расписание",
            "group": "Группа",
            "lesson": "Занятие",
        }

        for conflict in self._conflicts:
            kind_title = type_labels.get(conflict.entity_type, "Запись")
            name = conflict.name or conflict.entity_id
            group_name = conflict.server_payload.get("group_name")
            if conflict.entity_type == "lesson" and group_name:
                title = f"{kind_title}: {name} ({group_name})"
            else:
                title = f"{kind_title}: {name}"

            box = QGroupBox(title)
            box_layout = VBox(parent=box)
            box_layout.setSpacing(6)

            local_lbl = Label(f"Ваша версия: {_format_local_summary(conflict)}")
            local_lbl.setWordWrap(True)
            server_lbl = Label(f"На сервере: {_format_server_summary(conflict)}")
            server_lbl.setWordWrap(True)
            box_layout.addWidget(local_lbl)
            box_layout.addWidget(server_lbl)

            if conflict.entity_type in {"group", "lesson"}:
                local_text, server_text, default_choice = _choice_labels(conflict)
                local_radio = QRadioButton(local_text)
                server_radio = QRadioButton(server_text)
                btn_group = QButtonGroup(box)
                btn_group.addButton(local_radio)
                btn_group.addButton(server_radio)
                if default_choice == "server":
                    server_radio.setChecked(True)
                else:
                    local_radio.setChecked(True)

                radio_row = HBox(local_radio, server_radio)
                radio_row.setSpacing(16)
                box_layout.addLayout(radio_row)
                self._choices.append((conflict, local_radio, server_radio))
            else:
                info_lbl = Label("Применена актуальная версия с сервера.")
                info_lbl.setWordWrap(True)
                box_layout.addWidget(info_lbl)

            cards_layout.addWidget(box)

        cards_layout.addStretch(1)
        scroll.setWidget(content)

        buttons = HBox()
        buttons.setSpacing(10)
        if len(self._choices) > 1:
            buttons.addWidget(
                Button("Все мои", lambda _: self.select_all("local"), "all-local")
            )
            buttons.addWidget(
                Button("Все с сервера", lambda _: self.select_all("server"), "all-server")
            )
        buttons.addStretch(1)
        buttons.addWidget(
            Button("Отмена", lambda _: self.reject(), "cancel")
        )
        apply_label = (
            "Применить и сохранить"
            if from_push and self._choices
            else "Применить"
        )
        self.apply_button = Button(apply_label, lambda _: self.accept(), "accept")
        buttons.addWidget(self.apply_button)

        root = VBox(intro, scroll, buttons, parent=self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(14)
        self.apply_button.setFocus(Qt.FocusReason.OtherFocusReason)

    def select_all(self, choice: str) -> None:
        for _conflict, local_radio, server_radio in self._choices:
            if choice == "server":
                server_radio.setChecked(True)
            else:
                local_radio.setChecked(True)

    def resolutions(self) -> list[tuple[SyncConflict, str]]:
        return [
            (conflict, "server" if server_radio.isChecked() else "local")
            for conflict, _local_radio, server_radio in self._choices
        ]
