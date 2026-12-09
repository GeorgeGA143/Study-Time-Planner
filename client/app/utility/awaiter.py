from PyQt6.QtCore import QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget


class VectorSpinner(QWidget):
    def __init__(self, size=56, color="#3daee9", parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.angle = 0
        self.color = QColor(color)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._rotate)

    def _rotate(self):
        self.angle = (self.angle + 10) % 360
        self.update()

    def start(self):
        self.timer.start(16)  # ~60 кадров в секунду

    def stop(self):
        self.timer.stop()

    def paintEvent(self, a0):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        pen = QPen(self.color, 5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)

        rect = QRectF(6, 6, self.width() - 12, self.height() - 12)
        # Рисуем дугу длиной 270 градусов (16 единиц = 1 градус в Qt)
        painter.drawArc(rect, -self.angle * 16, 270 * 16)


class LoadingOverlay(QWidget):
    def __init__(self, parent=None, size=56, color="#3daee9"):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
"""LoadingOverlay{
    background-color: rgba(0, 0, 0, 160);
}

QLabel{
    color: white;
    font-size: 15px;
    font-weight: bold;
    background: transparent;
}"""
)

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(15)

        self.spinner = VectorSpinner(size=size, color=color)

        self.text_label = QLabel("Загрузка данных...")

        layout.addWidget(self.spinner, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.text_label, alignment=Qt.AlignmentFlag.AlignCenter)
        self.hide()

    def start_loading(self):
       if self.parent():
            self.resize(self.parent().size())
            self.raise_()
            self.spinner.start()
            self.show()

    def stop_loading(self):
        self.spinner.stop()
        self.hide()