from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import QEvent, pyqtProperty
from PyQt6.QtGui import QColor, QIcon, QPalette, QPixmap
from PyQt6.QtWidgets import QPushButton, QWidget

DrawFunc = Callable[[QColor, int], QPixmap]


def color_property(key: str):
    def getter(self) -> QColor:
        return self._colors.get(key, QColor())

    def setter(self, value) -> None:
        self._colors[key] = QColor(value)
        self._refresh_icon()

    return pyqtProperty(QColor, getter, setter)


class Button(QPushButton):
    iconColor = color_property("normal")
    iconColorHover = color_property("hover")
    iconColorChecked = color_property("checked")
    iconColorDisabled = color_property("disabled")

    def __init__(
        self, text: str = "",
        click_handler: Callable[[bool], Any] | None = None,
        name: str | None = None,
        icon: QIcon | None = None,
        parent: QWidget | None = None
    ):
        self._REFRESH = {
            QEvent.Type.StyleChange, QEvent.Type.PaletteChange,
            QEvent.Type.EnabledChange, QEvent.Type.Polish,
            QEvent.Type.Enter, QEvent.Type.Leave,
        }
        super().__init__(text, parent=parent)
        self._icon_func: DrawFunc | None = None
        self._icon_color: QColor | None = None
        self._colors: dict[str, QColor] = {}

        if callable(click_handler):
            self.clicked.connect(click_handler)
        if name is not None:
            self.setObjectName(name)
        if icon is not None:
            self.setIcon(icon)
        self.toggled.connect(lambda _: self._refresh_icon())

    def set_dynamic_icon(self, draw_func: DrawFunc | None) -> None:
        if draw_func is self._icon_func and self._icon_color is not None:
            return
        self._icon_func = draw_func
        self._icon_color = None
        self._refresh_icon()

    def _color_keys(self) -> list[str]:
        """Приоритет состояний, от высшего к низшему."""
        keys = []
        if not self.isEnabled():
            keys.append("disabled")
        else:
            if self.underMouse():
                keys.append("hover")
            if self.isChecked():
                keys.append("checked")
        keys.append("normal")
        return keys

    def _resolve_color(self) -> QColor:
        for key in self._color_keys():
            c = self._colors.get(key)
            if c is not None and c.isValid():
                return c
        group = (QPalette.ColorGroup.Active if self.isEnabled()
                 else QPalette.ColorGroup.Disabled)
        return self.palette().color(group, QPalette.ColorRole.ButtonText)

    def _refresh_icon(self) -> None:
        if self._icon_func is None:
            return
        color = self._resolve_color()
        if color == self._icon_color:
            return
        self._icon_color = color
        s = self.iconSize()
        self.setIcon(QIcon(self._icon_func(color, max(s.width(), s.height(), 16))))

    def event(self, e: QEvent) -> bool:
        result = super().event(e)
        if e.type() in self._REFRESH:
            self._refresh_icon()
        return result