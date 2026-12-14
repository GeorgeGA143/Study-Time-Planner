import logging
import re
import shutil
import tempfile
from enum import Enum, auto
from pathlib import Path
from typing import NamedTuple

from app.core.constants import STYLES_PATH, THEMES_PATH

log = logging.getLogger(__name__)


# --------------------------------------------------------------------------
# Генерация тегов
# --------------------------------------------------------------------------
def _pseudo(selector: str, pseudo: str) -> str:
    """Добавляет псевдокласс к КАЖДОМУ селектору из списка через запятую."""
    return ",".join(f"{s.strip()}{pseudo}" for s in selector.split(","))


def _expand(base: dict[str, str], states: dict[str, str]) -> dict[str, str]:
    """{'name': sel} + {'hover': ':hover'} -> name, name-hover."""
    out = {}
    for name, sel in base.items():
        out[name] = sel
        for suffix, pseudo in states.items():
            out[f"{name}-{suffix}"] = _pseudo(sel, pseudo)
    return out


def _focus(selector: str) -> str:
    return ",".join(_pseudo(selector, p) for p in (":hover", ":selected"))


_HOVER = {"hover": ":hover"}
_BTN = {**_HOVER, "click": ":pressed"}
_CHECKABLE = {**_BTN, "check": ":checked"}
_TAB = {**_HOVER, "select": ":selected"}
_MENU_ITEM = {"hover": ":selected", "select": ":selected"}
_CHECKBOX = {
    "checked": ":checked",
    "unchecked": ":unchecked",
    "checked-hover": ":checked:hover",
    "unchecked-hover": ":unchecked:hover",
}

TAGS_MAP: dict[str, str] = {
    # --- без состояний ---
    "all": "*",
    "all-buttons": "Button,QToolButton",
    "all-texts": "Label,Input,BookmarkInput,QListWidget,QTabBar::tab",
    "login-window": "LoginWindow",
    "login-message": "Label#enter",
    "server-connect": "QDialog#server-link-input",
    "server-connect-header": "QDialog#server-link-input Label",
    "main-window": "#main",
    "path-dialog": "EnterPath",
    "message-widget": "QMessageBox",
    "message-text": "QMessageBox QLabel",
    "message-btn": "QMessageBox QAbstractButton",
    "refresh-btn": "Button#refresh",
    "owner-header": "OwnerWindow Label#header",
    "users-data-header": "UsersControl Label#header",
    "owner-dialogs": "QDialog#owner",
    "password-dialog": "PasswordDialog",
    "add-user-dialog": "AddUserDialog",
    "schedule-dialog": "ScheduleDialog",
    "owner-delete-dialog": "ConfirmDelete#owner",
    "warning": "Label[warn=\"yes\"]",
    "group-list": "QListWidget#groups",
    "schedule-tabs": "QTabBar#schedules",
    "top": "Frame#topper",
    "tab-bars": "QTabBar",
    "left-list": "QMainWindow QListWidget",
    "schedule-list": "OwnerWindow QListWidget",
    "right-widget": "UsersControl QScrollArea, #lessons",
    "users-data": "UsersControl QScrollArea",
    "owner-schedules-header": "#owner-left Label#header",
    "lessons": "#lessons",
    "no-lessons": "Label#nolessons",
    "divider": "Frame#divider",
    "time": "TimeRangeInput",
    "from-time": "QTimeEdit#time-from",
    "to-time": "QTimeEdit#time-to",
    "time-separator": "Label#separator",
    "settings": "SettingsMenu",
    "settings-group": "SettingsMenu QGroupBox",
    "group-weekends": "QGroupBox#weekends",
    "group-themes": "QGroupBox#themes",
    "group-account": "QGroupBox#auth",
    "weekends-header": "Label#weekends-header",
    "themes-header": "Label#themes-header",
    "account-header": "Label#auth-header",
    "username-status": "Label#username-status",
    "confirm-dialog": "Confirm",
    "confirm-delete-dialog": "ConfirmDelete",
    "logout-dialog": "QDialog#logout",
    "dialogs": "QDialog",
    "logout-header": "Label#logout-ensure",
    "input-label": "Label#name-enter",
    "delete-header": "Label#group-delete",
    "path-label": "Label#enter-path",
    "set-parity-list": "QComboBox#lesson-parity QAbstractItemView",
    "set-parity-elem": "QComboBox#lesson-parity QAbstractItemView::item",
    "set-parity-elem-focus": _focus("QComboBox#lesson-parity QAbstractItemView::item"),
    "parity-list": "QComboBox#parity QAbstractItemView",
    "parity-elem": "QComboBox#parity QAbstractItemView::item",
    "parity-elem-focus": _focus("QComboBox#parity QAbstractItemView::item"),
    "theme-select-list": "QComboBox#theme QAbstractItemView",
    "theme-select-elem": "QComboBox#theme QAbstractItemView::item",
    "theme-select-elem-focus": _focus("QComboBox#theme QAbstractItemView::item"),
    "user-roles-list": "UserCard QComboBox QAbstractItemView",
    "user-role": "UserCard QComboBox QAbstractItemView::item",
    "user-role-focus": _focus("UserCard QComboBox QAbstractItemView::item"),
    "new-password-dialog": "PasswordDialog",
    "new-password-header": "PasswordDialog Label#header",
    "new-password-message": "PasswordDialog Label#msg",
    "user-params-names": "AddUserDialog Label",
    "user-add-message": "AddUserDialog Label#message",
    "schedule-add-header": "ScheduleDialog Label",
    "schedule-message": "ScheduleDialog Label#msg",
    "requests-dialog": "RenameRequests",
    "request-content": "RenameRequests Label#content",
    "no-requests": "RenameRequests Label#no-requests",
    "group-picker": "QMenu#group-picker",
    "group-menu": "QMenu#group",
    "theme-picker": "QMenu#theme-picker",
    "conflict-dialog": "ConflictDialog",
    "scrollbar": "QScrollBar",
    "scrollbar-corner": "QAbstractScrollArea::corner",
    # --- hover --- 
    **_expand({
        "greeting": "Label#greeting",
        "lesson": "LessonWidget[editing=\"no\"]",
        "lesson-edit": "LessonWidget[editing=\"yes\"]",
        "lesson-input": "BookmarkInput",
        "path-text-line": "EnterPath Input",
        "server-connect-input": "QDialog#server-link-input Input",
        "lesson-name": "BookmarkInput#lesson",
        "classroom": "BookmarkInput#classroom",
        "teacher": "BookmarkInput#teacher",
        "confirm-name-input": "Confirm Input",
        "parity": "QComboBox#parity",
        "set-parity": "QComboBox#lesson-parity",
        "theme-select": "QComboBox#theme",
        "user-roles": "UserCard QComboBox",
        "theme-pick": "CheckBox#theme-delete",
        "username": "Input#username",
        "password": "LoginWindow Input#password",
        "right-input": "Input[right=\"yes\"]",
        "wrong-input": "Input[right=\"no\"]",
        "user-card": "UserCard",
        "user-name": "UserCard Input",
        "new-password": "PasswordDialog Input",
        "new-user-name": "AddUserDialog Input",
        "password-input": "AddUserDialog Input#password",
        "schedule-name": "ScheduleDialog Input#name",
        "schedule-timezone": "ScheduleDialog Input#timezone",
        "semester-start": "ScheduleDialog QDateEdit",
    }, _HOVER),
    # --- hover + select ---
    **_expand({
        "tabs": "QTabBar::tab",
        "schedule": "QTabBar#schedules::tab, OwnerWindow QListWidget::item",
        "day": "QTabBar#days::tab",
        "group": "QListWidget#groups::item",
    }, _TAB),
    # --- пункты меню (в Qt QMenu::item использует :selected вместо :hover) ---
    **_expand({
        "schedule-pick": "QMenu#group-picker::item",
        "group-pick": "QMenu#group::item",
    }, _MENU_ITEM),
    # --- hover + click ---
    **_expand({
        "login-btn": "Button#login",
        "guest-btn": "Button#no-login",
        "add": "Button#add",
        "rename": "Button#rename",
        "delete": "Button#delete",
        "big-add": "Button#big-add",
        "lesson-add": "DayWidget Button#big-add",
        "user-add": "UsersControl Button#big-add",
        "server-link": "Button#server-link",
        "lesson-delete": "Button#lesson-delete",
        "mark": "Mark",
        "settings-btn": "Button#settings",
        "save-btn": "Button#save",
        "add-theme": "Button#theme-add",
        "username-send": "Button#username-send",
        "logout-btn": "Button#logout",
        "submit-btn": "Button#submit",
        "view-files": "Button#files",
        "accept": "Button#accept",
        "accept2": "Button#accept2",
        "cancel": "Button#cancel",
        "delete-themes": "ThemePicker",
        "group-picker-btn": "GroupPicker",
        "requests": "Button#rename-requests",
        "change-password-btn": "Button#password",
        "user-delete-btn": "Button#user-delete",
        "request-accept": "Button#rename-accept",
        "requests-close": "RenameRequests Button#close",
        "scrollbar-handle": "QScrollBar::handle",
    }, _BTN),
    # --- hover + click + check ---
    **_expand({
        "edit-mode": "Button#lesson-edit",
        "mode-btn": "Button#theme",
    }, _CHECKABLE),
    # --- чекбоксы ---
    **_expand({
        "sunday": "CheckBox#sunday,CheckBox#sunday::indicator",
        "saturday": "CheckBox#saturday,CheckBox#saturday::indicator",
        "theme-delete-select": "CheckBox#theme-delete::indicator",
        "user-activity": "UserCard CheckBox,UserCard CheckBox::indicator",
    }, _CHECKBOX),
    "sunday-check": "CheckBox#sunday,CheckBox#sunday::indicator",
    "saturday-check": "CheckBox#saturday,CheckBox#saturday::indicator",
    # "theme-delete-select": "QCheckBox#theme-delete::indicator",
}

PROPS_MAP = {
    "text": "color",
    "bg": "background-color",
    "background": "background-color",
    "border": "border-color",
    "select-bg": "selection-background-color",
    "select": "selection-color",
    "placeholder": "placeholder-text-color",
    # цвета иконок Button (см. Button.py)
    "icon": "qproperty-iconColor",
    "icon-hover": "qproperty-iconColorHover",
    "icon-checked": "qproperty-iconColorChecked",
    "icon-disabled": "qproperty-iconColorDisabled",
    # состояния Mark
    "pending": "qproperty-pendingColor",
    "marked": "qproperty-markedColor",
    "unmarked": "qproperty-unmarkedColor",
}

# Свойства, которым разрешены градиенты (qproperty-* принимают только QColor)
GRADIENT_PROPS = {"background-color", "border-color"}

_PSEUDO_RE = re.compile(r"^[a-z\-]+(:[a-z\-]+)*$")
_COLOR_RE = re.compile(r"^#(?:[0-9a-f]{3}|[0-9a-f]{6}|[0-9a-f]{8})$")
_GRAD_RE = re.compile(r"^(linear|radial|conical)\((.*)\)$")
_STOP_RE = re.compile(r"^(#[0-9a-f]+)(?:\s+(\d{1,3}(?:\.\d+)?)%)?$")
_SPREADS = {"pad", "reflect", "repeat"}
_DIRS = {
    "to-right": (0, 0, 1, 0),
    "to-left": (1, 0, 0, 0),
    "to-bottom": (0, 0, 0, 1),
    "to-top": (0, 1, 0, 0),
    "diag": (0, 0, 1, 1),
}


class Kind(Enum):
    SKIP = auto()
    SECTION = auto()
    TAG = auto()
    PROP = auto()


class Token(NamedTuple):
    kind: Kind
    data: object = None


_SKIP = Token(Kind.SKIP)


# --------------------------------------------------------------------------
# Файлы
# --------------------------------------------------------------------------
def theme_files(theme_name: str) -> tuple[Path, Path]:
    base = THEMES_PATH / theme_name
    return (
        base / f"light-{theme_name}.qss",
        base / f"dark-{theme_name}.qss",
    )


def check_integrity(theme_name: str) -> bool:
    light, dark = theme_files(theme_name)
    return light.is_file() and dark.is_file()


def parse(path: Path | str) -> str:
    if isinstance(path, str):
        path = STYLES_PATH / (path + ".qss")
    path = Path(path)
    if not path.is_absolute():
        path = path.resolve()
    return path.read_text(encoding="utf-8")


# --------------------------------------------------------------------------
# Цвета и градиенты
# --------------------------------------------------------------------------
def rgba(color: str) -> str | None:
    """'#RGB' / '#RRGGBB' / '#RRGGBBAA' -> 'rgba(r, g, b, a)'. Невалидное -> None."""
    color = color.strip().lower()
    if not _COLOR_RE.match(color):
        return None
    h = color[1:]
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    a = int(h[6:8], 16) if len(h) == 8 else 255
    return f"rgba({r}, {g}, {b}, {a})"


def _nums(s: str, n: int) -> list[float]:
    vals = [float(x) for x in s.replace(";", " ").split()]
    if len(vals) != n:
        raise ValueError(s)
    return vals


def _stops(items: list[str]) -> str | None:
    """Цвета с необязательными процентами -> 'stop:0 rgba(...), stop:1 ...'."""
    parsed = []
    for item in items:
        m = _STOP_RE.match(item)
        color = m and rgba(m[1])
        if not color:
            return None
        parsed.append((color, float(m[2]) / 100 if m[2] else None))
    if len(parsed) < 2:
        return None
    last = len(parsed) - 1
    return ", ".join(
        f"stop:{pos if pos is not None else i / last:.3g} {c}"
        for i, (c, pos) in enumerate(parsed)
    )


def parse_gradient(value: str) -> str | None:
    """linear(...) / radial(...) / conical(...) -> q*gradient(...). Невалидное -> None."""
    m = _GRAD_RE.match(value.strip())
    if not m:
        return None
    kind, body = m[1], m[2]

    params: dict[str, str] = {}
    colors: list[str] = []
    head: str | None = None
    for i, arg in enumerate(a.strip() for a in body.split(",") if a.strip()):
        key, sep, val = arg.partition(":")
        if sep and key.strip().isalpha():  # center: / radius: / focus: / spread:
            params[key.strip()] = val.strip()
        elif arg.startswith("#"):
            colors.append(arg)
        elif i == 0 and kind != "radial":
            head = arg
        else:
            return None

    stops = _stops(colors)
    spread = params.get("spread", "pad")
    if stops is None or spread not in _SPREADS:
        return None

    try:
        cx, cy = _nums(params.get("center", "0.5;0.5"), 2)
        if kind == "linear":
            x1, y1, x2, y2 = _DIRS.get(head or "to-right") or _nums(head, 4)
            geo = f"x1:{x1}, y1:{y1}, x2:{x2}, y2:{y2}"
        elif kind == "radial":
            r = float(params.get("radius", 0.5))
            fx, fy = _nums(params["focus"], 2) if "focus" in params else (cx, cy)
            geo = f"cx:{cx}, cy:{cy}, radius:{r}, fx:{fx}, fy:{fy}"
        else:  # conical: spread не поддерживается Qt
            angle = float(head or 0)
            return f"qconicalgradient(cx:{cx}, cy:{cy}, angle:{angle}, {stops})"
    except (ValueError, TypeError):
        return None
    return f"q{kind}gradient({geo}, {stops}, spread:{spread})"


# --------------------------------------------------------------------------
# Парсер .qsstheme
# --------------------------------------------------------------------------
def _parse_line(line: str, lineno: int) -> Token:
    norm = line.strip().lower()
    if not norm or norm.startswith("#"):
        return _SKIP  # пустая строка / комментарий

    if norm in ("light", "dark"):
        return Token(Kind.SECTION, norm)

    if norm.startswith("@"):
        name, _, pseudo = norm[1:].partition(":")
        selector = TAGS_MAP.get(name.strip())
        pseudo = pseudo.strip()
        if selector is None or (pseudo and not _PSEUDO_RE.match(pseudo)):
            log.warning("qsstheme:%d unknown tag %r", lineno, norm)
            return Token(Kind.TAG, None)  # невалидный тег: его свойства игнорируются
        return Token(Kind.TAG, _pseudo(selector, f":{pseudo}") if pseudo else selector)

    key, sep, value = norm.partition(":")
    if sep:
        prop = PROPS_MAP.get(key.strip())
        color = rgba(value)
        if color is None and prop in GRADIENT_PROPS:
            color = parse_gradient(value)
        if prop is None or color is None:
            log.warning("qsstheme:%d bad property %r", lineno, norm)
            return _SKIP
        return Token(Kind.PROP, (prop, color))

    log.warning("qsstheme:%d unrecognized line %r", lineno, norm)
    return _SKIP


def qsstheme_parse(file_path: Path | str) -> bool:
    source = Path(file_path)
    name = source.stem

    if source.suffix != ".qsstheme" or check_integrity(name):
        return False

    final_dir = THEMES_PATH / name
    THEMES_PATH.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(tempfile.mkdtemp(prefix=f".{name}-", dir=THEMES_PATH))
    light_name, dark_name = (p.name for p in theme_files(name))

    try:
        with (
            source.open("r", encoding="utf-8-sig") as src,
            (tmp_dir / light_name).open("w", encoding="utf-8") as light,
            (tmp_dir / dark_name).open("w", encoding="utf-8") as dark,
        ):
            outs = {"light": light, "dark": dark}
            target: str | None = None
            is_open = False

            def close() -> None:
                nonlocal is_open
                if is_open and target:
                    outs[target].write("}\n")
                is_open = False

            for lineno, line in enumerate(src, start=1):
                tok = _parse_line(line, lineno)
                if tok.kind is Kind.SECTION:
                    close()
                    target = tok.data
                elif tok.kind is Kind.TAG:
                    close()
                    if target and tok.data:
                        outs[target].write(f"{tok.data} {{\n")
                        is_open = True
                elif tok.kind is Kind.PROP and is_open:
                    prop, value = tok.data
                    outs[target].write(f"  {prop}: {value};\n")
            close()

        shutil.rmtree(final_dir, ignore_errors=True)
        tmp_dir.replace(final_dir)
        return True
    except Exception:
        log.exception("Failed to parse %s", source)
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise
