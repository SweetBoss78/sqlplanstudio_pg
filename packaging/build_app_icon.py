"""Draw the speed gauge into sqlplanstudio.ico. Run again after changing the gauge."""
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter

from sqlplanstudio_for_pg.ui.booster_gauge import BOOSTER_ORANGE, draw_gauge

SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
TARGET = ROOT / 'sqlplanstudio_for_pg/resources/sqlplanstudio.ico'


def icon_image(size):
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(BOOSTER_ORANGE))
    painter.drawRoundedRect(QRectF(0, 0, size, size), size * .2, size * .2)
    stroke = 22. if size <= 24 else 18. if size <= 48 else 14.
    # The arc is open at the bottom, so its center sits below the middle.
    draw_gauge(painter, QPointF(size * .5, size * .59), size / 220, stroke=stroke, ticks=size > 48)
    painter.end()
    return image


def png_bytes(image):
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, 'PNG')
    return bytes(buffer.data())


def main():
    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841
    images = [(size, png_bytes(icon_image(size))) for size in SIZES]
    offset = 6 + 16 * len(images)
    header, body = struct.pack('<HHH', 0, 1, len(images)), b''
    for size, data in images:
        header += struct.pack('<BBBBHHII', size % 256, size % 256, 0, 0, 1, 32, len(data), offset + len(body))
        body += data
    TARGET.write_bytes(header + body)


if __name__ == '__main__':
    main()
