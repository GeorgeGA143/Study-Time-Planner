from PyQt6.QtCore import QPointF, QRect, Qt, pyqtProperty
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import (
    QCheckBox,
    QStyle,
    QStyleOptionButton,
)


class CheckBox(QCheckBox):
    def __init__(self, text: str, name: str | None  = None, on_check = None):
        super().__init__(text)
        self._check_color = QColor("#555555")
        if not name is None:
            self.setObjectName(name)
        if not on_check is None:
            self.checkStateChanged.connect(on_check)

    @pyqtProperty(QColor)
    def iconColor(self) -> QColor:
        return self._check_color

    @iconColor.setter
    def iconColor(self, color: QColor):
        if self._check_color != color:
            self._check_color = color
            self.update()

    def paintEvent(self, event):
        opt = QStyleOptionButton()
        self.initStyleOption(opt)

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Рисуем стандартный виджет (рамку, фон индикатора, текст)
        self.style().drawControl(
            QStyle.ControlElement.CE_CheckBox, opt, painter, self
        )

        # Если чекбокс отмечен, рисуем галочку цветом из self._check_color
        if opt.state & QStyle.StateFlag.State_On:
            indicator_rect = self.style().subElementRect(
                QStyle.SubElement.SE_CheckBoxIndicator, opt, self
            )
            self._draw_checkmark(painter, indicator_rect, self._check_color)

    def _draw_checkmark(self, painter: QPainter, rect: QRect, color: QColor):
        pen = QPen(color)
        pen.setWidthF(2.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)

        w, h = rect.width(), rect.height()
        x, y = rect.x(), rect.y()

        p1 = QPointF(x + w * 0.22, y + h * 0.52)
        p2 = QPointF(x + w * 0.42, y + h * 0.72)
        p3 = QPointF(x + w * 0.78, y + h * 0.28)

        painter.drawPolyline([p1, p2, p3])