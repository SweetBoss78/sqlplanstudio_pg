"""Brand cubes of the startup logo and the timeline that stacks them once."""
import math

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient

# Front face start and end, top face, right face.
_ROWS = (('#309AFD', '#0552BB', '#83CEFF', '#003782'),
         ('#187DEA', '#05439F', '#55B3FF', '#002B70'),
         ('#0F65CE', '#062D76', '#3896EF', '#001F54'))
_GREEN = ('#25E4AA', '#00845E', '#84FFCF', '#005941')

# The stack uses a 104-unit grid: an 80-unit front face plus a 12-unit depth.
GRID = 104
# Falling order: bottom row first, each row from the left.
_BLUE = tuple((row, col) for row in (2, 1, 0) for col in range(2 if row == 0 else 3))

# Seconds from the start.
BLUE_START, BLUE_END, BLUE_FALL = .2, .8, .24
GREEN_START, GREEN_LAND, GREEN_SETTLED = 1., 1.65, 1.9
GREEN_LIFT, FINISHED = 2.1, 2.9

# Center x, center y and rotation of the green cube.
_SLOT = (2 * GRID + 40, 52, 0)
_HOME = (271, 9, -18)
_smooth = QEasingCurve(QEasingCurve.Type.InOutCubic)
_land = QEasingCurve(QEasingCurve.Type.InOutQuad)


def _part(now, start, end):
    return min(1., max(0., (now - start) / (end - start)))


def _between(first, last, ratio):
    return tuple(a + (b - a) * ratio for a, b in zip(first, last))


def _green_pose(now, above):
    if now < GREEN_LAND:
        start = (_SLOT[0], above - 60, -40)
        return _between(start, _SLOT, _land.valueForProgress(_part(now, GREEN_START, GREEN_LAND)))
    if now < GREEN_SETTLED:
        ratio = _part(now, GREEN_LAND, GREEN_SETTLED)
        hop = 16 * (1 - ratio) * abs(math.sin(2 * math.pi * ratio))
        return _SLOT[0], _SLOT[1] - hop, 0
    return _between(_SLOT, _HOME, _smooth.valueForProgress(_part(now, GREEN_LIFT, FINISHED)))


def _draw_cube(p, x, y, colors):
    start, end, top, side = colors
    front = QLinearGradient(x, y, x + 80, y + 80)
    front.setColorAt(0, QColor(start))
    front.setColorAt(1, QColor(end))
    p.fillRect(QRectF(x, y, 80, 80), front)
    p.setBrush(QColor(top))
    p.drawPolygon([QPointF(x, y), QPointF(x + 12, y - 12), QPointF(x + 92, y - 12), QPointF(x + 80, y)])
    p.setBrush(QColor(side))
    p.drawPolygon([QPointF(x + 80, y), QPointF(x + 92, y - 12), QPointF(x + 92, y + 68), QPointF(x + 80, y + 80)])


def draw_cubes(p, now, above):
    """Draw the stack at `now` seconds; cubes start hidden above the line `above`."""
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.setClipRect(QRectF(-GRID, above, GRID * 6, GRID * 6), Qt.ClipOperation.IntersectClip)
    step = (BLUE_END - BLUE_START - BLUE_FALL) / (len(_BLUE) - 1)
    for index, (row, col) in enumerate(_BLUE):
        begin = BLUE_START + index * step
        if now > begin:
            rest = 12 + row * GRID
            fallen = _part(now, begin, begin + BLUE_FALL) ** 2  # Gravity: speeds up while falling.
            _draw_cube(p, col * GRID, above - 80 + (rest - above + 80) * fallen, _ROWS[row])
    if now > GREEN_START:
        x, y, angle = _green_pose(now, above)
        p.translate(x, y)
        p.rotate(angle)
        _draw_cube(p, -40, -40, _GREEN)
    p.restore()
