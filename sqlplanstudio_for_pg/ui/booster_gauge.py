"""Speed gauge shared by the startup logo and the Windows icon."""
from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPen

BOOSTER_ORANGE = '#FF4F00'
NEEDLE_COLOR = '#FFF2AC'
RADIUS = 77
_TICKS = ((0, -65, 0, -57), (-38, -49, -32, -43), (-54, -11, -47, -11))


def draw_gauge(painter, center, scale=1., *, stroke=12., ticks=True):
    """Draw around the arc's center; small icons use thicker lines and no ticks."""
    painter.save()
    painter.translate(center)
    painter.scale(scale, scale)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    def pen(color):
        painter.setPen(QPen(QColor(color), stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))

    pen('white')
    # Qt counts 1/16 degree steps, counter-clockwise from three o'clock.
    painter.drawArc(QRectF(-RADIUS, -RADIUS, RADIUS * 2, RADIUS * 2), round(-24.5 * 16), 229 * 16)
    if ticks:
        for tick in _TICKS:
            painter.drawLine(QLineF(*tick))
    pen(NEEDLE_COLOR)
    painter.drawLine(QLineF(0, 10, 43, -42))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(NEEDLE_COLOR))
    hub = 13 + stroke / 2
    painter.drawEllipse(QPointF(0, 10), hub, hub)
    painter.restore()
