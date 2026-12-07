"""EthanAI's geometric mark and small interface icons."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap, QPolygonF


def brand_image(size, ink="#8bb8ff", tiled=False):
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 32, size / 32)
    painter.setPen(Qt.PenStyle.NoPen)
    if tiled:
        painter.setBrush(QColor("#121821"))
        painter.drawRoundedRect(QRectF(1, 1, 30, 30), 7, 7)
        painter.translate(4, 4)
        painter.scale(.75, .75)
    painter.setBrush(QColor(ink))
    points = [(5, 6), (27, 6), (27, 10), (10, 10), (10, 14), (19, 14),
              (19, 18), (10, 18), (10, 22), (27, 22), (27, 26), (5, 26)]
    painter.drawPolygon(QPolygonF([QPointF(x, y) for x, y in points]))
    painter.drawRect(QRectF(23, 14, 4, 4))
    painter.end()
    return image


def brand_pixmap(size, color):
    pixmap = QPixmap.fromImage(brand_image(size * 2, color))
    pixmap.setDevicePixelRatio(2)
    return pixmap


def line_image(name, color, size=32):
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 16, size / 16)
    painter.setPen(QPen(QColor(color), 1.35, Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))

    def line(*points):
        painter.drawPolyline(QPolygonF([QPointF(x, y) for x, y in points]))

    if name in {"history", "details"}:
        painter.drawRoundedRect(QRectF(2, 3, 12, 10), 1.5, 1.5)
        x = 6 if name == "history" else 10
        line((x, 3), (x, 13))
    elif name == "terminal":
        line((3, 5), (6, 8), (3, 11))
        line((8, 11), (13, 11))
    elif name == "plus":
        line((4, 8), (12, 8))
        line((8, 4), (8, 12))
    elif name == "more":
        for x in (4, 8, 12):
            painter.drawPoint(QPointF(x, 8))
    elif name == "settings":
        for y, x in ((4, 6), (8, 10), (12, 6)):
            line((2, y), (x - 1.6, y))
            line((x + 1.6, y), (14, y))
            painter.drawEllipse(QRectF(x - 1.6, y - 1.6, 3.2, 3.2))
    elif name == "attach":
        line((6, 10), (10, 6), (11.5, 7.5), (6, 13), (3, 10), (10, 3), (13.5, 6.5))
    elif name == "send":
        line((8, 12), (8, 3))
        line((4, 7), (8, 3), (12, 7))
    elif name == "chevron":
        line((5, 6.5), (8, 9.5), (11, 6.5))
    elif name == "prompt":
        line((5, 4), (9, 8), (5, 12))
    elif name == "close":
        line((4.5, 4.5), (11.5, 11.5))
        line((11.5, 4.5), (4.5, 11.5))
    painter.end()
    return image


def line_icon(name, color):
    pixmap = QPixmap.fromImage(line_image(name, color))
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)
