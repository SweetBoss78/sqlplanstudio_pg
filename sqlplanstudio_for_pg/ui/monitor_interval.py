"""Small native countdown indicator for the execution monitor."""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget
from common.ui_fonts import set_font_role
from common.ui_theme import theme_color


class MonitorInterval(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(38, 38)
        self.progress, self.paused, self.busy = 0, False, False
        set_font_role(self, 'secondary')
        self.setAccessibleName('Refresh interval: 2 Sec')

    def set_state(self, progress, *, paused=False, busy=False):
        self.progress = min(1, max(0, progress))
        self.paused, self.busy = paused, busy
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(4, 4, self.width() - 8, self.height() - 8)
        painter.setPen(QPen(QColor(theme_color('border')), 3))
        painter.drawEllipse(rect)
        painter.setPen(QPen(QColor(theme_color('accent')), 3))
        if not self.paused:
            painter.drawArc(rect, 90 * 16, -int(360 * 16 * self.progress))
        painter.setPen(QColor(theme_color('secondary' if self.paused else 'text')))
        painter.setFont(self.font())
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                         '…' if self.busy else 'Ⅱ' if self.paused else '2s')
