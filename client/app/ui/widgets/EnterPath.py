from enum import IntEnum
from pathlib import Path

from app.core.constants import APP_DIR
from PyQt6.QtWidgets import QDialog, QFileDialog, QMessageBox, QWidget

from .minor import Button, HBox, Input, Label, VBox


class Mode(IntEnum):
    DIR = 0
    FILE = 1
    NEW_FILE = 2


class EnterPath(QDialog):
    def __init__(
        self,
        note: str,
        mode: Mode = Mode.DIR,
        second_accept_label: str | None = None,
        caption: str = "Выбор пути",
        default_path: Path | str = APP_DIR,
        filter: str = "JSON-файлы (*.json)",
        parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setObjectName("dialog-path")

        self.mode = mode
        self.caption = caption
        self.default_path = Path(default_path).expanduser()
        self.filter = filter
        self.path: Path | None = self.default_path
        # FIX: везде Path, а не смесь str/Path
        self.to_return: dict = {"path": self.default_path, "from": 1}

        self.input = Input(str(self.default_path), "Путь...", self._enter_path)
        self.accept_button = Button(
            "Подтвердить", self._on_accept_1, "accept")

        buttons = HBox(
            Button("Отмена", lambda _: self.reject(), "cancel"))
        if second_accept_label:
            buttons.addWidget(
                Button(second_accept_label, self._on_accept_2, "accept2"))
        buttons.addWidget(self.accept_button)

        layout = VBox(
            Label(note, "enter-path"),
            HBox(self.input, Button("Обзор..", self.select_with_gui, "files")),
            buttons,
            parent=self,
        )
        layout.setContentsMargins(40, 40, 40, 40)
        layout.setSpacing(20)
        self.accept_button.setFocus()

    def _enter_path(self, value: str):
        value = value.strip()
        # FIX: expanduser и для ручного ввода, пустой ввод -> None
        self.path = Path(value).expanduser() if value else None

    def _is_valid(self, path: Path) -> bool:
        match self.mode:
            case Mode.DIR:
                return path.is_dir()
            case Mode.FILE:
                return path.is_file()
            case Mode.NEW_FILE:  # FIX: файла ещё нет, проверяем папку
                return path.parent.is_dir() and not path.is_dir()
        return False

    def _on_accept_1(self, _):
        if self.path is None:
            QMessageBox.warning(self, "Ошибка пути", "Путь не указан")
            return
        if not self._is_valid(self.path):
            QMessageBox.warning(
                self, "Ошибка пути", "Введённый путь не существует или не подходит"
            )
            return
        self.to_return.update(path=self.path, **{"from": 1})
        self.accept()

    def _on_accept_2(self, _):
        self.to_return.update(path=self.path or self.default_path, **{"from": 2})
        self.accept()

    def select_with_gui(self, _):
        start = str(self.default_path)
        match self.mode:
            case Mode.DIR:
                chosen = QFileDialog.getExistingDirectory(
                    self, self.caption, start)
            case Mode.FILE:
                chosen, _flt = QFileDialog.getOpenFileName(
                    self, self.caption, start, self.filter)
            case Mode.NEW_FILE:
                chosen, _flt = QFileDialog.getSaveFileName(
                    self, self.caption, start, self.filter)
            case _:
                chosen = ""

        if not chosen:
            return

        self.path = Path(chosen).expanduser()
        self.input.blockSignals(True)
        self.input.setText(str(self.path))
        self.input.blockSignals(False)

    def get(self) -> dict:
        return self.to_return