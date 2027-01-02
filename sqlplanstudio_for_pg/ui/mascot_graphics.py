"""One theme-aware mascot palette and renderer for all application surfaces."""

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap

from common.ui_theme import theme_manager
from ..mascot import THEME_PALETTES, mascot_pixels


def themed_mascot_pixels():
    manager = theme_manager()
    theme = manager.theme_id if manager is not None else 'white'
    return mascot_pixels(THEME_PALETTES[theme])


def mascot_pixmap():
    pixels = themed_mascot_pixels()
    left = min(x for x, _, _ in pixels)
    top = min(y for _, y, _ in pixels)
    width = max(x for x, _, _ in pixels) - left + 1
    height = max(y for _, y, _ in pixels) - top + 1
    pixmap = QPixmap(width, height)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    for x, y, color in pixels:
        painter.fillRect(x - left, y - top, 1, 1, QColor(color))
    painter.end()
    return pixmap


def mascot_icon():
    source = mascot_pixmap()
    icon = QIcon()
    for size in (32, 64, 128):
        canvas = QPixmap(size, size)
        canvas.fill(Qt.GlobalColor.transparent)
        face = source.scaled(QSize(size - 2, size - 2), Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.FastTransformation)
        painter = QPainter(canvas)
        painter.drawPixmap((size - face.width()) // 2, (size - face.height()) // 2, face)
        painter.end()
        icon.addPixmap(canvas)
    return icon
