"""Draws the analysed plan as a graph: the final result on the left, table reads on the right.

It only shows what the Parsed view already holds. Parent links, times, buffers,
shares, loops and rows are PlanNode values; nothing is parsed, moved or recalculated.
"""

from dataclasses import dataclass, field
from math import sqrt
from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QGraphicsItem, QGraphicsScene, QGraphicsView, QHBoxLayout, QPushButton,
    QToolTip, QVBoxLayout, QWidget,
)

from common.ui_fonts import font_for_role, font_manager
from common.ui_icons import svg_icon
from common.ui_theme import on_theme_changed, theme_color, themed_style
from common.ui_view_selector import ViewSelector
from ..models import AnalysisResult, NodeKind, PlanNode
from .i18n import tr
from .plan_operation_details import show_operation_details
from .plan_models import is_low_coverage
from .plan_metrics import raw_metric_tooltips


ROW_GAP = 22
MARGIN = 12
ZOOM_RANGE = (0.3, 2.0)
ICON_SIZE = 16
BUTTON_WIDTH = 24
ICON_DIRECTORY = Path(__file__).resolve().parents[1] / 'resources' / 'tabler'
# Only the common operations have an icon. The first matching start of the name wins.
ICONS = (
    ('Seq Scan', 'table'), ('Index Only Scan', 'triangle-filled'), ('Index Scan', 'triangle'),
    ('Bitmap', 'grid-dots'), ('Nested Loop', 'repeat'), ('Hash', 'hash'), ('Merge Append', 'stack-2'),
    ('Merge', 'arrows-join'), ('Sort', 'sort-descending'), ('Incremental Sort', 'sort-descending'),
    ('Aggregate', 'sum'), ('GroupAggregate', 'sum'), ('MixedAggregate', 'sum'), ('WindowAgg', 'sum'),
    ('Materialize', 'stack-2'), ('Memoize', 'stack-2'), ('Append', 'stack-2'),
)


def operation_icon(node: PlanNode) -> str | None:
    if node.kind != NodeKind.OPERATION:
        return None
    name = node.op_name
    for prefix in ('Parallel ', 'Partial ', 'Finalize '):
        name = name.removeprefix(prefix)
    if name.startswith('HashAggregate'):
        return 'sum'
    return next((icon for start, icon in ICONS if name.startswith(start)), None)


def _blend(base: str, over: str, amount: float) -> QColor:
    a, b = QColor(base), QColor(over)
    return QColor(*(round(x + (y - x) * amount) for x, y in
                    zip((a.red(), a.green(), a.blue()), (b.red(), b.green(), b.blue()))))


def _fill(share: float | None) -> QColor:
    share = share or 0
    amount = 0.38 if share >= 0.6 else 0.25 if share >= 0.3 else 0.12 if share >= 0.1 else 0
    return _blend(theme_color('panel'), theme_color('accent'), amount)


def _time(value: float | None) -> str:
    return '—' if value is None else f'{value:,.1f} ms' if value >= 1 else f'{value:.3f} ms'


def _count(value) -> str:
    return '—' if value is None else f'{value:,.0f}'


def _percent(value: float | None) -> str:
    return '—' if value is None else f'{value * 100:.1f}%'


@dataclass
class _Box:
    """One drawn box: a plan step."""
    node: PlanNode
    children: list['_Box'] = field(default_factory=list)
    folded: int = 0          # number of steps below this one that are folded away
    column: int = 0
    y: float = 0
    height: float = 0


class _Step(QGraphicsItem):
    def __init__(self, graph: 'PlanGraph', box: _Box, rect: QRectF):
        super().__init__()
        self.graph, self.box, self.node, self.rect = graph, box, box.node, rect
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setZValue(1)
        self.setAcceptHoverEvents(True)
        self._pressed: QRectF | None = None
        # The same '…' button as in the Parsed view, at the end of the title line.
        self.button = QRectF()
        if self.node.kind == NodeKind.OPERATION:
            self.button = QRectF(rect.right() - BUTTON_WIDTH - 6, rect.top() + 7,
                                 BUTTON_WIDTH, graph.line_height - 2)
        # '−' folds the steps below this one, '+' opens them again.
        self.fold_button = QRectF()
        if box.children or box.folded:
            right = self.button.left() - 4 if self.node.kind == NodeKind.OPERATION else rect.right() - 6
            self.fold_button = QRectF(right - BUTTON_WIDTH, rect.top() + 7, BUTTON_WIDTH, graph.line_height - 2)
        shown = [button.left() for button in (self.button, self.fold_button) if not button.isNull()]
        self.buttons_width = rect.right() - 9 - min(shown) if shown else 0
        tips = raw_metric_tooltips(self.node) if self.node.kind == NodeKind.OPERATION else ()
        rows = tr('plan.graph.rows', p0=_count(self.node.estimated_rows), p1=_count(self.node.actual_rows))
        index = [self.node.index_scan_note] if self.node.index_scan_note else []
        if index and self.node.index_key_definitions:
            index[0] += '\nIndex keys: ' + ', '.join(self.node.index_key_definitions)
        self.setToolTip('\n\n'.join([self.node.op_name + '\n' + rows, *index, *tips]))
        if self.node.never_executed:
            self.setOpacity(0.55)

    def boundingRect(self):
        return self.rect.adjusted(-2, -2, 2, 2)

    def paint(self, painter, _option, _widget=None):
        graph, node, rect = self.graph, self.node, self.rect
        text, secondary, accent = (QColor(theme_color(role)) for role in ('text', 'secondary', 'accent'))
        share = graph.share(node)
        operation = node.kind == NodeKind.OPERATION
        selected = node.id == graph.selected_id
        hot = operation and (share or 0) >= 0.3
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(text if selected else accent if hot else QColor(theme_color('button_border')),
                   2.4 if selected else 1.2)
        painter.setPen(pen)
        painter.setBrush(_fill(share) if operation else QColor(theme_color('header')))
        painter.drawRoundedRect(rect, 5, 5)
        line = graph.line_height
        left, width = rect.left() + 9, rect.width() - 18
        area = QRectF(left, rect.top() + 6, width, line)

        def write(value, *, bold=False, color=text, right=False, inset=0.0, indent=0.0):
            font = graph.bold_font if bold else graph.base_font
            painter.setFont(font)
            painter.setPen(color)
            space = area.adjusted(indent, 0, -inset, 0)
            value = QFontMetricsF(font).elidedText(value, Qt.TextElideMode.ElideRight, space.width())
            painter.drawText(space, (Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft)
                             | Qt.AlignmentFlag.AlignVCenter, value)

        def button(place, sign):
            if place.isNull():
                return
            painter.setPen(QPen(QColor(theme_color('button_border')), 1))
            painter.setBrush(QColor(theme_color('header')))
            painter.drawRoundedRect(place, 3, 3)
            painter.setPen(text)
            painter.setFont(graph.bold_font)
            painter.drawText(place, Qt.AlignmentFlag.AlignCenter, sign)

        button(self.button, '…')
        button(self.fold_button, '+' if self.box.folded else '−')
        if self.box.folded:
            area.moveTop(rect.bottom() - 6 - line)
            write(tr('plan.graph.folded', p0=self.box.folded), color=secondary)
            area.moveTop(rect.top() + 6)
        title, target = graph.title(node)
        if not operation:
            write(title, bold=True, inset=self.buttons_width + 6)
            return
        percent = '' if share is None else _percent(share)
        name = operation_icon(node)
        if name:
            icon = svg_icon(ICON_DIRECTORY / f'{name}.svg', {'#52647b': theme_color('text')})
            icon.paint(painter, QRect(round(left), round(area.center().y() - ICON_SIZE / 2), ICON_SIZE, ICON_SIZE))
        write(title, bold=True, indent=ICON_SIZE + 5 if name else 0,
              inset=QFontMetricsF(graph.bold_font).horizontalAdvance(percent) + self.buttons_width + 17)
        write(percent, bold=True, right=True, inset=self.buttons_width + 6)
        coverage = node.index_coverage or ''
        for value in filter(None, (target, graph.index_line(node))):
            area.translate(0, line)
            last = value == (graph.index_line(node) or target)
            write(value, inset=QFontMetricsF(graph.bold_font).horizontalAdvance(coverage) + 8 if last and coverage else 0)
            if last and coverage:
                low = is_low_coverage(node)
                write(coverage, bold=low, color=QColor(theme_color('danger')) if low else text, right=True)
        if node.never_executed:
            area.translate(0, line)
            write('never executed', color=secondary)
            return
        for name, value, ratio, main in (
                ('Time', _time(node.exclusive_end_ms), node.exclusive_share, graph.by_time),
                ('Buffers', _count(node.exclusive_buffers), node.exclusive_buffers_share, not graph.by_time)):
            if ratio is None and value == '—':
                continue
            area.translate(0, line)
            write(name, bold=main, color=text if main else secondary)
            write(value, bold=main, right=True)
            bar = QRectF(left + graph.name_width, area.center().y() - 3, graph.bar_width, 6)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme_color('border')))
            painter.drawRoundedRect(bar, 2, 2)
            if ratio:
                bar.setWidth(max(1.5, bar.width() * min(ratio, 1)))
                painter.setBrush(accent if main else secondary)
                painter.drawRoundedRect(bar, 2, 2)
        if (node.loops or 0) > 1:
            area.translate(0, line)
            write(f'{node.actual_time_end_ms:g} ms × {node.loops:,} loops'
                  if node.actual_time_end_ms is not None else f'{node.loops:,} loops', bold=node.loops >= 1000)
        elif node.loops is None and node.estimated_rows is not None:
            area.translate(0, line)
            write(tr('plan.graph.estimated', p0=_count(node.estimated_rows)), color=secondary)

    def button_at(self, pos) -> QRectF | None:
        return next((button for button in (self.button, self.fold_button) if button.contains(pos)), None)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            self._pressed = self.button_at(event.pos())
            if self._pressed is not None:
                return
            self.graph.later(lambda: self.graph.node_selected.emit(self.node.id))

    def mouseReleaseEvent(self, event):
        # A tooltip shown on press would be closed by the release of the same click.
        if self._pressed is not None and self._pressed.contains(event.pos()):
            if self._pressed is self.fold_button:
                self.graph.later(lambda: self.graph.toggle_fold(self.node.id))
                event.accept()
                return
            self.graph.details_id = self.node.id
            show_operation_details(self.node, event.screenPos(), self.graph.view.viewport())
        self._pressed = None
        event.accept()

    def hoverLeaveEvent(self, event):
        self.graph.details_id = None
        super().hoverLeaveEvent(event)

    def mouseDoubleClickEvent(self, event):
        self._pressed = self.button_at(event.pos())
        if self._pressed is None:
            self.graph.node_activated.emit(self.node.op_name)
        event.accept()

    def contextMenuEvent(self, event):
        self.graph.menu_requested.emit(self.node.id, event.screenPos())
        event.accept()


class _Link(QGraphicsItem):
    """The line from a step (right) to the step that receives its rows (left)."""

    def __init__(self, graph: 'PlanGraph', start: QPointF, end: QPointF, box: _Box, caption=''):
        super().__init__()
        self.graph, self.start, self.end, self.box, self.caption = graph, start, end, box, caption
        ratio = box.node.rows_x_loops_ratio_max
        self.width = 1.5 + 11 * sqrt(max(0.0, min(ratio or 0, 1)))
        self.separate = box.node.kind != NodeKind.OPERATION

    def boundingRect(self):
        top, bottom = min(self.start.y(), self.end.y()), max(self.start.y(), self.end.y())
        height = self.graph.line_height + 14
        return QRectF(self.end.x(), top - height, self.start.x() - self.end.x(), bottom - top + 2 * height + 12)

    def shape(self):
        return QPainterPath()   # not clickable: dragging on a line moves the graph

    def paint(self, painter, _option, _widget=None):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(theme_color('accent' if self.separate else 'button_border'))
        start, end = self.start, self.end
        turn = start.x() if start.y() == end.y() else start.x() - (start.x() - end.x()) * 0.62
        middle = (turn + end.x()) / 2
        path = QPainterPath(start)
        path.lineTo(turn, start.y())
        path.cubicTo(middle, start.y(), middle, end.y(), end.x() + 9, end.y())
        pen = QPen(color, self.width, Qt.PenStyle.DashLine if self.separate else Qt.PenStyle.SolidLine,
                   Qt.PenCapStyle.FlatCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        half = 5 + self.width / 3
        arrow = QPainterPath(end)
        arrow.lineTo(end.x() + 11, end.y() - half)
        arrow.lineTo(end.x() + 11, end.y() + half)
        arrow.closeSubpath()
        painter.fillPath(arrow, color)
        painter.setFont(self.graph.base_font)
        node = self.box.node
        rows = node.rows_x_loops
        painter.setPen(QColor(theme_color('text')))
        line = self.graph.line_height
        width = start.x() - end.x() - 8
        if rows is not None:
            painter.drawText(QRectF(end.x(), start.y() - self.width / 2 - line - 1, width, line),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                             tr('plan.graph.row_count', p0=_count(rows)))
        if self.caption:
            painter.drawText(QRectF(end.x(), start.y() + self.width / 2 + 3, width, line),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self.caption)


class _View(QGraphicsView):
    zoom_requested = Signal(float)

    def __init__(self, scene, parent=None):
        super().__init__(scene, parent)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)

    def viewportEvent(self, event):
        # Keep the clicked step's plan text open: its hover text must not replace it.
        if event.type() == QEvent.Type.ToolTip:
            item = self.itemAt(event.pos())
            if isinstance(item, _Step) and item.graph.details_id == item.node.id:
                return True
            if isinstance(item, _Step) and item.button.contains(self.mapToScene(event.pos())):
                QToolTip.showText(event.globalPos(), tr('plan.operation_details'), self.viewport())
                return True
            if isinstance(item, _Step) and item.fold_button.contains(self.mapToScene(event.pos())):
                QToolTip.showText(event.globalPos(), tr('plan.graph.unfold' if item.box.folded else 'plan.graph.fold'),
                                  self.viewport())
                return True
        return super().viewportEvent(event)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.zoom_requested.emit(1.15 if event.angleDelta().y() > 0 else 1 / 1.15)
            event.accept()
        else:
            super().wheelEvent(event)


class PlanGraph(QWidget):
    node_selected = Signal(int)
    node_activated = Signal(str)
    menu_requested = Signal(int, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._result: AnalysisResult | None = None
        self._nodes: dict[int, PlanNode] = {}
        self._children: dict[int, list[PlanNode]] = {}
        self._items: dict[int, _Step] = {}
        self._folded: set[int] = set()         # steps whose lower steps are folded away
        self._stale = False
        self.selected_id: int | None = None
        self.details_id: int | None = None     # the step whose plan text was opened with '…'
        self.by_time = True
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        # Shown in the plan header, like the Raw view's own controls.
        self.measure = ViewSelector('Time', 'Buffers')
        self.measure.setAccessibleName(tr('plan.graph.measure'))
        self.measure.setToolTip(tr('plan.graph.measure'))
        self.measure.selected.connect(self._set_measure)
        self.scene = QGraphicsScene(self)
        self.view = _View(self.scene)
        self.view.zoom_requested.connect(self._zoom)
        layout.addWidget(self.view)
        self.zoom_panel = QWidget(self)
        self.zoom_panel.setObjectName('graphZoom')
        self.zoom_panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        zoom = QHBoxLayout(self.zoom_panel)
        zoom.setContentsMargins(3, 3, 3, 3)
        zoom.setSpacing(3)
        for title, tip, action in (('−', tr('plan.graph.zoom_out'), lambda: self._zoom(1 / 1.15)),
                                   ('+', tr('plan.graph.zoom_in'), lambda: self._zoom(1.15)),
                                   ('100%', tr('plan.graph.actual_size'), lambda: self._set_zoom(1.0)),
                                   (tr('plan.graph.fit'), tr('plan.graph.fit_hint'), self._fit)):
            button = QPushButton(title)
            button.setToolTip(tip)
            button.setAccessibleName(tip)
            button.setAutoDefault(False)
            button.clicked.connect(lambda _checked=False, run=action: run())
            zoom.addWidget(button)
        themed_style(self.zoom_panel, '''
            QWidget#graphZoom { background: @header@; border: 1px solid @button_border@; border-radius: 6px; }
            QWidget#graphZoom QPushButton { background: transparent; color: @text@;
                border: 1px solid transparent; border-radius: 4px; padding: 2px 8px; }
            QWidget#graphZoom QPushButton:hover { background: @hover@; }
            QWidget#graphZoom QPushButton:focus { border-color: @accent@; }
        ''')
        self.view.viewport().installEventFilter(self)
        on_theme_changed(self, self._refresh_theme)
        self._refresh_theme()
        manager = font_manager()
        if manager is not None:
            manager.changed.connect(self._refresh)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize:
            self._place_zoom_panel()
        return super().eventFilter(watched, event)

    def _place_zoom_panel(self) -> None:
        self.zoom_panel.adjustSize()
        area = self.view.viewport().geometry()
        self.zoom_panel.move(max(0, area.right() - self.zoom_panel.width() - 8),
                             max(0, area.bottom() - self.zoom_panel.height() - 8))
        self.zoom_panel.raise_()

    # Data -----------------------------------------------------------------

    def set_result(self, result: AnalysisResult | None) -> None:
        self._result = result
        self._folded.clear()
        self.selected_id = None
        self._nodes = {node.id: node for node in result.nodes} if result else {}
        self._children = {node_id: [] for node_id in self._nodes}
        for node in self._nodes.values():
            if node.parent_id is not None:
                self._children[node.parent_id].append(node)
        self._refresh()

    def select(self, node_id: int | None) -> None:
        if node_id == self.selected_id and (node_id is None or self._stale or node_id in self._items):
            return
        self.selected_id = node_id
        above = self._nodes.get(node_id)
        while above is not None and above.parent_id is not None:   # a folded step opens when it is selected
            self._folded.discard(above.parent_id)
            above = self._nodes[above.parent_id]
        if self._stale:
            return
        if node_id is not None and node_id not in self._items:
            self._rebuild()
        self.scene.update()
        self._show_selected()

    def share(self, node: PlanNode) -> float | None:
        return node.exclusive_share if self.by_time else node.exclusive_buffers_share

    @staticmethod
    def title(node: PlanNode) -> tuple[str, str]:
        """The operation and the object it reads, from the operation text of the Parsed view."""
        for mark in (' using ', ' on '):
            if node.kind == NodeKind.OPERATION and mark in node.op_name:
                name, rest = node.op_name.split(mark, 1)
                return name, node.relation_name or rest
        return node.op_name, ''

    @classmethod
    def index_line(cls, node: PlanNode) -> str:
        """The index name, unless the line above already is the index."""
        return node.index_name if node.index_name and node.index_name != cls.title(node)[1] else ''

    def _boxes(self) -> _Box:
        def count(node: PlanNode) -> int:
            return sum(1 + count(child) for child in self._children[node.id])

        def build(node: PlanNode) -> _Box:
            if node.id in self._folded:
                return _Box(node, folded=count(node))
            return _Box(node, [build(child) for child in self._children[node.id]])
        return build(next(node for node in self._nodes.values() if node.parent_id is None))

    def toggle_fold(self, node_id: int) -> None:
        """Fold or open the steps below a step. The clicked step stays where it is on the screen."""
        if node_id not in self._items:
            return
        before = self.view.mapFromScene(self._items[node_id].rect.topLeft())
        self._folded ^= {node_id}
        self._rebuild()
        moved = self.view.mapFromScene(self._items[node_id].rect.topLeft()) - before
        for bar, distance in ((self.view.horizontalScrollBar(), moved.x()), (self.view.verticalScrollBar(), moved.y())):
            bar.setValue(bar.value() + distance)

    def later(self, action) -> None:
        """Run after the current mouse event: the action may delete the clicked item."""
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self, action)

    # Drawing --------------------------------------------------------------

    def _refresh(self, *_args) -> None:
        if self.isVisible():
            self._rebuild()
        else:
            self._stale = True

    def showEvent(self, event):
        super().showEvent(event)
        if self._stale:
            self._rebuild()
            self.later(self._show_selected)
        self._place_zoom_panel()

    def _measure_fonts(self) -> None:
        self.base_font = QFont(font_for_role('ui'))
        self.bold_font = QFont(self.base_font)
        self.bold_font.setBold(True)
        metrics, bold = QFontMetricsF(self.base_font), QFontMetricsF(self.bold_font)
        self.line_height = metrics.height() + 2
        self.name_width = bold.horizontalAdvance('Buffers') + 8
        self.bar_width = metrics.horizontalAdvance('0') * 8
        value = bold.horizontalAdvance('9,999,999.9 ms')
        self.box_width = max(18 + self.name_width + self.bar_width + 8 + value,
                             bold.horizontalAdvance('Parallel Index Only Scan 00.0%') + 44 + ICON_SIZE + 2 * BUTTON_WIDTH)
        self.column_gap = max(96.0, metrics.horizontalAdvance(tr('plan.graph.row_count', p0='99,999,999')) + 22)

    def _height(self, box: _Box) -> float:
        node, lines = box.node, 1
        if node.kind == NodeKind.OPERATION:
            lines += bool(self.title(node)[1]) + bool(self.index_line(node))
            if node.never_executed:
                lines += 1
            else:
                lines += node.exclusive_end_ms is not None or node.exclusive_share is not None
                lines += node.exclusive_buffers is not None or node.exclusive_buffers_share is not None
                lines += (node.loops or 0) > 1 or (node.loops is None and node.estimated_rows is not None)
        lines += bool(box.folded)
        return 12 + lines * self.line_height

    def _place(self, root: _Box) -> list[_Box]:
        order: list[_Box] = []

        def move(box: _Box, distance: float) -> None:
            box.y += distance
            for child in box.children:
                move(child, distance)

        def place(box: _Box, column: int) -> tuple[dict[int, float], dict[int, float]]:
            """Return the top and bottom edge of the branch in each column."""
            box.column, box.height, box.y = column, self._height(box), MARGIN + self.line_height
            order.append(box)
            top, bottom = {column: box.y}, {column: box.y + box.height}
            for number, child in enumerate(box.children):
                child_top, child_bottom = place(child, column + 1)
                distance = max((bottom[key] + ROW_GAP + self.line_height * 0.5 - edge
                                for key, edge in child_top.items() if key in bottom), default=0) if number else 0
                move(child, distance)
                for key, edge in child_bottom.items():
                    bottom[key] = max(bottom.get(key, 0), edge + distance)
                for key, edge in child_top.items():
                    top[key] = min(top.get(key, edge + distance), edge + distance)
            return top, bottom
        place(root, 0)
        return order

    def _rebuild(self) -> None:
        self._stale = False
        self.scene.clear()
        self._items = {}
        if not self._nodes:
            self.scene.setSceneRect(QRectF())
            return
        self._measure_fonts()
        root = self._boxes()
        order = self._place(root)
        first = MARGIN + self.column_gap * 0.8
        step = self.box_width + self.column_gap
        inlet = 6 + self.line_height / 2

        def left(box):
            return first + box.column * step
        for box in order:
            rect = QRectF(left(box), box.y, self.box_width, box.height)
            item = _Step(self, box, rect)
            self.scene.addItem(item)
            self._items[box.node.id] = item
            for number, child in enumerate(box.children):
                target = box.y + min(inlet + number * self.line_height * 0.8, box.height - 7)
                self.scene.addItem(_Link(self, QPointF(left(child), child.y + inlet),
                                         QPointF(rect.right(), target), child))
        self.scene.addItem(_Link(self, QPointF(left(root), root.y + inlet), QPointF(MARGIN, root.y + inlet),
                                 _Box(root.node), tr('plan.graph.result')))
        right = max(left(box) for box in order) + self.box_width + MARGIN
        bottom = max(box.y + box.height for box in order) + MARGIN + 34
        self.scene.setSceneRect(QRectF(0, 0, right, bottom))

    def _refresh_theme(self) -> None:
        self.view.setBackgroundBrush(QBrush(QColor(theme_color('panel'))))
        self.scene.update()

    def _set_measure(self, index: int) -> None:
        self.by_time = index == 0
        self.scene.update()

    # Zoom -----------------------------------------------------------------

    def _set_zoom(self, scale: float) -> None:
        scale = min(max(scale, ZOOM_RANGE[0]), ZOOM_RANGE[1])
        now = self.view.transform().m11()
        self.view.scale(scale / now, scale / now)

    def _zoom(self, factor: float) -> None:
        self._set_zoom(self.view.transform().m11() * factor)

    def _fit(self) -> None:
        area, scene = self.view.viewport().size(), self.scene.sceneRect()
        if scene.isEmpty():
            return
        self._set_zoom(min(1.0, (area.width() - 4) / scene.width(), (area.height() - 4) / scene.height()))
        self._show_selected()

    def _show_selected(self) -> None:
        item = self._items.get(self.selected_id)
        if item is not None and self.isVisible():
            self.view.ensureVisible(item.rect, 60, self.zoom_panel.height() + 14)
