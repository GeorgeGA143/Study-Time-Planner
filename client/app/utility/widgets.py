from typing import Any

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QAbstractButton, QWidget


def style_property_update(obj: QWidget, name: str, value: Any, switch_if: Any = None):
    if switch_if is None or switch_if == obj.property(name):
        obj.setProperty(name, value)
    else: return

    style = obj.style()

    if style is None: return

    style.unpolish(obj)
    style.polish(obj)
    obj.update()


def disable_as_timer(obj: QAbstractButton, duration: int, on_timeout = lambda: None):
    text = obj.text()

    def update():
        nonlocal duration
        nonlocal obj
        duration = int(duration)
        m_bit = (duration / 60 < 10) and '0' or ''
        s_bit = (duration % 60 < 10) and '0' or ''
        obj.setText(f"{m_bit}{duration // 60}:{s_bit}{duration % 60}")
        if obj.isEnabled(): obj.setDisabled(True)
        
        if duration > 0:
            duration -= 1
        else:
            timer.stop()
            obj.setText(text)
            obj.setDisabled(False)
            on_timeout()

    timer = QTimer(obj)
    timer.timeout.connect(update)
    obj.setDisabled(True)
    timer.start(1000)
