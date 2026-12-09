from collections.abc import Callable
from pathlib import Path
from shutil import rmtree
from weakref import WeakKeyDictionary

from app.assets import dynamic_svg as di
from app.core.constants import BASE_THEME, THEMES_PATH
from app.core.settings import settings
from app.ui.widgets.minor import Button
from app.utility.qss import check_integrity, parse, qsstheme_parse
from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtGui import QColor, QPixmap
from PyQt6.QtWidgets import QWidget

DrawFunc = Callable[[QColor, int], QPixmap]


class ThemeManager(QObject):
    themeChanged = pyqtSignal()
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
            cls.ICONS: dict[str, DrawFunc] = {
                "settings": di.Gear,
                "save": di.Disket,
                "refresh": di.Refresh,
                "add": di.Plus,
                "rename": di.EditPencil,
                "delete": di.Cross,
                "edit-off": di.Circle,
                "edit-on": di.RadioCircle,
                "pending": di.Circle,
                "marked": di.Check,
                "unmarked": di.Cross,
                "light-theme": di.Sun,
                "dark-theme": di.Moon,
                "accept": di.Check,
            }
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        super().__init__()
        self._initialized = True
        # виджет -> базовый стиль (слабые ссылки, мёртвые уходят сами)
        self.themed: WeakKeyDictionary[QWidget, str] = WeakKeyDictionary()

    def _theme_qss(self, theme_name: str) -> str:
        base_theme = parse(BASE_THEME)
        kind = "dark-" if settings.dark_bit else "light-"
        path = THEMES_PATH / theme_name / f"{kind}{theme_name}.qss"
        try:
            return base_theme + parse(path)
        except Exception:
            return base_theme

    def _apply(self, widget: QWidget, base_style: str, theme_qss: str):
        try:
            widget.setStyleSheet(theme_qss + parse(base_style))
        except Exception:
            widget.setStyleSheet(theme_qss)

    def _set_theme(self, theme_name: str):
        theme_qss = self._theme_qss(theme_name)
        for widget, style in list(self.themed.items()):
            self._apply(widget, style, theme_qss)
        # кнопки сами перекрасят иконки на StyleChange
        self.themeChanged.emit()

    def update(self):
        self._set_theme(settings.theme)

    def set_thematic(self, base_style: str, widget: QWidget):
        self.themed[widget] = base_style
        self._apply(widget, base_style, self._theme_qss(settings.theme))

    def draw_func(self, name: str) -> DrawFunc:
        try:
            return self.ICONS[name]
        except KeyError:
            raise KeyError(f"Unknown icon: {name!r}") from None

    def implant(self, icon_name: str, button: Button):
        button.set_dynamic_icon(self.draw_func(icon_name))
        draw = self.ICONS.get(icon_name)
        if draw is None:
            raise KeyError(f"Unknown icon: {icon_name!r}")
        # button.set_dynamic_icon(draw)

    def implant_all(self, mapping: dict[Button, str]):
        for button, name in mapping.items():
            self.implant(name, button)

    @staticmethod
    def add(path: Path | str):
        if path is None:
            return
        qsstheme_parse(path)

    @staticmethod
    def list() -> list[str]:
        return [p.name for p in THEMES_PATH.iterdir() if p.is_dir()]

    @classmethod
    def delete(cls, names: list[str]):
        if not names:
            return
        for name in names:
            rmtree(THEMES_PATH / name, ignore_errors=True)
        for name in cls.list():
            if not check_integrity(name):
                rmtree(THEMES_PATH / name, ignore_errors=True)

        Theme.update()


Theme = ThemeManager()