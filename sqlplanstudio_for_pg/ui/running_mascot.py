"""Procedural mascot face hopping along the execution overlay floor."""

import math
import random

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget

from common.ui_theme import theme_color, on_theme_changed
from .mascot_graphics import mascot_pixmap


class RunningMascot(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._seconds = 0.0
        self._jump_phase = 0.0
        self._jump_duration = 0.85
        self._jump_strength = 0.7
        self._running = False
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._advance)
        self._refresh_face()
        on_theme_changed(self, self._refresh_face)

    def _refresh_face(self):
        self._face = mascot_pixmap()
        self.update()

    def set_running(self, running):
        if running and not self._running:
            self._seconds = 0.0
            self._jump_phase = 0.0
        self._running = running
        if running and self.isVisible():
            self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        if self._running:
            self._timer.start()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def _advance(self):
        elapsed = self._timer.interval() / 1000
        self._seconds += elapsed
        self._jump_phase += elapsed / self._jump_duration
        if self._jump_phase >= 1:
            self._jump_phase %= 1
            self._jump_strength = random.uniform(0.35, 1.0)
            self._jump_duration = random.uniform(0.65, 1.05)
        self.update()

    def _scene(self):
        margin = min(16.0, self.width() / 8, self.height() / 8)
        scale = max(0.01, min(1.45, (self.width() - margin * 2) / self._face.width(),
                              (self.height() - margin * 2) / self._face.height()))
        width, height = self._face.width() * scale, self._face.height() * scale
        travel = max(0.0, self.width() - margin * 2 - width)
        distance = self._seconds * 75
        position = distance % (2 * travel) if travel else 0
        x = margin + (position if position <= travel else 2 * travel - position)
        # Recompute bounds on every frame, including while resizing the panel.
        stretch = 1 + 0.06 * math.sin(self._jump_phase * math.pi * 2)
        height = min(height * stretch, max(0.0, self.height() - margin * 2))
        jump_height = min(110.0, max(0.0, self.height() - margin * 2 - height))
        jump = jump_height * self._jump_strength * 4 * self._jump_phase * (1 - self._jump_phase)
        floor = self.height() - margin
        return QRectF(x, floor - height - jump, width, height), floor, jump / max(1, jump_height)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        face, floor, jump_ratio = self._scene()
        shadow = QColor(theme_color('accent'))
        shadow.setAlpha(65)
        shadow_width = face.width() * (0.65 - 0.2 * jump_ratio)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(shadow)
        painter.drawEllipse(QRectF(face.x() + (face.width() - shadow_width) / 2, floor - 2, shadow_width, 3))
        painter.drawPixmap(face, self._face, QRectF(self._face.rect()))
