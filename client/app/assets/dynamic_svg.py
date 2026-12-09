from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)


def Gear(color: QColor | str = "#333333", size: int = 32) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    qcolor = QColor(color)
    center = QPointF(size / 2, size / 2)
    
    # Рисуем зубцы
    num_teeth = 8
    tooth_length = size * 0.14
    tooth_width = size * 0.14
    outer_radius = size * 0.34
    
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(qcolor))

    for i in range(num_teeth):
        angle = i * (360 / num_teeth)
        painter.save()
        painter.translate(center)
        painter.rotate(angle)
        painter.drawRoundedRect(
            int(-tooth_width / 2),
            int(-outer_radius - tooth_length / 2),
            int(tooth_width),
            int(tooth_length),
            2, 2
        )
        painter.restore()

    # Рисуем основное кольцо шестерёнки
    pen = QPen(qcolor, size * 0.12)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    ring_radius = size * 0.27
    painter.drawEllipse(center, ring_radius, ring_radius)

    painter.end()
    return pixmap


def Plus(color: QColor | str = "#00ff00", size: int = 32) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    pen_width = max(1.5, size * 0.1)
    pen = QPen(QColor(color))
    pen.setWidthF(pen_width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)

    center = size / 2.0
    padding = size * 0.22

    painter.drawLine(
        QPointF(padding, center), QPointF(size - padding, center)
    )
    painter.drawLine(
        QPointF(center, padding), QPointF(center, size - padding)
    )

    painter.end()
    return pixmap


def Cross(color: QColor | str = "#ff0000", size: int = 32) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    pen_width = max(1.5, size * 0.1)
    pen = QPen(QColor(color))
    pen.setWidthF(pen_width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)

    padding = size * 0.26

    painter.drawLine(
        QPointF(padding, padding), QPointF(size - padding, size - padding)
    )
    painter.drawLine(
        QPointF(size - padding, padding), QPointF(padding, size - padding)
    )

    painter.end()
    return pixmap


def Circle(color: QColor | str = "#ffffff", size: int = 32) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    qcolor = QColor(color)
    center = QPointF(size / 2, size / 2)

    pen = QPen(qcolor, size * 0.12)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    ring_radius = size * 0.36
    painter.drawEllipse(center, ring_radius, ring_radius)

    return pixmap


def RadioCircle(color: QColor | str = "#ffffff", size: int = 32) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    q_color = QColor(color)
    center = QPointF(size / 2.0, size / 2.0)

    pen_width = max(1.5, size * 0.08)
    pen = QPen(q_color)
    pen.setWidthF(pen_width)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    outer_radius = (size / 2.0) - pen_width
    painter.drawEllipse(center, outer_radius, outer_radius)

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(q_color))

    inner_radius = size * 0.22
    painter.drawEllipse(center, inner_radius, inner_radius)

    painter.end()

    return pixmap


def EditPencil(color: QColor | str = "#333333", size: int = 24) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    main_color = QColor(color)
    pen_width = max(1.5, size * 0.08)
    pen = QPen(main_color, pen_width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)

    # Переносим центр координат в середину холста и поворачиваем на -45 градусов
    painter.translate(size / 2, size / 2)
    painter.rotate(-45)

    # Масштабируем координаты под базовую сетку 24x24 для сохранения пропорций
    scale = size / 24.0
    painter.scale(scale, scale)

    # 1. Корпус карандаша (прямоугольник без левого края под грифель)
    body_rect = QRectF(-5.0, -2.5, 11.0, 5.0)
    painter.drawRect(body_rect)

    # 2. Ластик на правом конце
    eraser_rect = QRectF(6.0, -2.5, 2.5, 5.0)
    painter.setBrush(QBrush(main_color))
    painter.drawRect(eraser_rect)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    # 3. Конус грифеля (треугольник слева)
    tip_polygon = QPolygonF([
        QPointF(-5.0, -2.5),
        QPointF(-9.5, 0.0),
        QPointF(-5.0, 2.5)
    ])
    painter.drawPolygon(tip_polygon)

    # 4. Заполненный кончик стержня
    lead_polygon = QPolygonF([
        QPointF(-7.8, -0.9),
        QPointF(-9.5, 0.0),
        QPointF(-7.8, 0.9)
    ])
    painter.setBrush(QBrush(main_color))
    painter.drawPolygon(lead_polygon)

    painter.end()
    return pixmap


def Sun(color: QColor | str = "#f39c12", size: int = 24) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    main_color = QColor(color)
    pen_width = max(1.5, size * 0.08)
    pen = QPen(main_color, pen_width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)

    # Переносим центр координат в середину и масштабируем под сетку 24x24
    painter.translate(size / 2, size / 2)
    scale = size / 24.0
    painter.scale(scale, scale)

    # 1. Центральный диск солнца
    painter.setBrush(QBrush(main_color))
    painter.drawEllipse(QPointF(0.0, 0.0), 4.5, 4.5)

    # 2. Восемь лучей вокруг центра (поворачиваем холст на 45 градусов 8 раз)
    for _ in range(8):
        painter.drawLine(QPointF(0.0, -7.2), QPointF(0.0, -9.5))
        painter.rotate(45)

    painter.end()
    return pixmap


def Moon(color: QColor | str = "#34495e", size: int = 24) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    main_color = QColor(color)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(main_color))

    painter.translate(size / 2, size / 2)
    scale = size / 24.0
    painter.scale(scale, scale)

    # Создаем полумесяц вычитанием одного круга из другого через QPainterPath
    outer_circle = QPainterPath()
    outer_circle.addEllipse(QPointF(0.0, 0.0), 8.5, 8.5)

    inner_circle = QPainterPath()
    inner_circle.addEllipse(QPointF(4.0, -3.5), 7.5, 7.5)

    crescent_path = outer_circle.subtracted(inner_circle)
    painter.drawPath(crescent_path)

    painter.end()
    return pixmap


def Check(color: QColor | str = "#28a745", size: int = 24) -> QPixmap:
    # Создаем прозрачный холст
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    # Включаем сглаживание для плавных краев
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    # Настраиваем перо (скругленные концы и углы делают иконку аккуратнее)
    pen = QPen(QColor(color))
    pen.setWidthF(2.5)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)

    # Строим путь галочки в относительных координатах (масштабируется под любой size)
    path = QPainterPath()
    path.moveTo(QPointF(size * 0.22, size * 0.52))  # Левая верхняя точка
    path.lineTo(QPointF(size * 0.42, size * 0.72))  # Нижний изгиб
    path.lineTo(QPointF(size * 0.79, size * 0.28))  # Правая верхняя точка

    painter.drawPath(path)
    painter.end()

    return pixmap


def Disket(color: QColor | str = "#0078D7", size: int = 24) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    pen = QPen(QColor(color))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)

    # Учитываем толщину линии, чтобы края не обрезались
    margin = size * 0.16
    left = margin
    top = margin
    right = size - margin
    bottom = size - margin
    cut = size * 0.18  # Размер скошенного правого верхнего угла

    # 1. Внешний корпус дискеты со скошенным углом
    body = QPainterPath()
    body.moveTo(QPointF(left, top))
    body.lineTo(QPointF(right - cut, top))
    body.lineTo(QPointF(right, top + cut))
    body.lineTo(QPointF(right, bottom))
    body.lineTo(QPointF(left, bottom))
    body.closeSubpath()
    painter.drawPath(body)

    # 2. Верхний прямоугольник (металлическая шторка)
    shutter_rect = QRectF(
        left + size * 0.14,
        top,
        size * 0.34,
        size * 0.22,
    )
    painter.drawRect(shutter_rect)

    # 3. Нижний прямоугольник (область для этикетки)
    label_rect = QRectF(
        left + size * 0.12,
        bottom - size * 0.28,
        (right - left) - size * 0.24,
        size * 0.28,
    )
    painter.drawRect(label_rect)

    painter.end()
    return pixmap


def Refresh(color: QColor | str = "#0078D7", size: int = 24) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    pen = QPen(QColor(color))
    pen.setWidthF(2.2)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)

    painter.translate(size / 2, size / 2)
    scale = size / 24.0
    painter.scale(scale, scale)

    arc_rect = QRectF(-7.5, -7.5, 15.0, 15.0)
    painter.drawArc(arc_rect, 45 * 16, 290 * 16)

    arrow = QPainterPath()
    arrow.moveTo(QPointF(4.0, -7.8))
    arrow.lineTo(QPointF(7.6, -4.6))
    arrow.lineTo(QPointF(3.6, -3.4))
    painter.drawPath(arrow)

    painter.end()
    return pixmap