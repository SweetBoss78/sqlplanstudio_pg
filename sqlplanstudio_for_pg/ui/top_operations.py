"""일반 연산자의 수치 정렬, 지표 설명 및 비율 표시."""

from .i18n import tr, action as ui_action

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QRect, Qt
from PySide6.QtGui import QColor
from common.ui_theme import theme_color
from PySide6.QtWidgets import QStyledItemDelegate

from ..models import AnalysisResult, NodeKind
from .plan_models import COLUMNS, METRIC_RATIOS, NODE_ID_ROLE, RATIO_ROLE, RAW_VALUE_ROLE, display_metric_value, ratio_tooltip


_COLUMN_DEFINITIONS = {column.field: column for column in COLUMNS}


def _top_column(field: str):
    column = _COLUMN_DEFINITIONS[field]
    return (field, column.title, *METRIC_RATIOS.get(field, (None, "")), column.description)


# Top Op. chooses a subset/order; names, descriptions and ratios come from Parsed.
TOP_COLUMNS = tuple(_top_column(field) for field in (
    "id", "start_line", "exclusive_end_ms", "exclusive_buffers", "loops",
    "cum_end_ms", "rows_x_loops", "buffers_total", "buffers_hit", "buffers_read",
    "exclusive_buffers_hit", "exclusive_buffers_read", "remove_filter_x_loops",
    "join_filter_x_loops", "op_name",
))
TOP_TIME_COLUMN = next(index for index, column in enumerate(TOP_COLUMNS) if column[0] == "exclusive_end_ms")
TOP_OPERATION_COLUMN = next(index for index, column in enumerate(TOP_COLUMNS) if column[0] == "op_name")


class TopOperationsModel(QAbstractTableModel):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._nodes = []
        self._rows: dict[int, int] = {}
        self._sort_column = TOP_TIME_COLUMN
        self._sort_order = Qt.SortOrder.DescendingOrder

    def _order_nodes(self) -> None:
        field = TOP_COLUMNS[self._sort_column][0]
        known = [n for n in self._nodes if getattr(n, field) is not None]
        missing = [n for n in self._nodes if getattr(n, field) is None]
        known.sort(key=lambda n: n.id)
        known.sort(key=lambda n: getattr(n, field), reverse=self._sort_order == Qt.SortOrder.DescendingOrder)
        self._nodes = known + sorted(missing, key=lambda n: n.id)
        self._rows = {node.id: row for row, node in enumerate(self._nodes)}

    def set_result(self, result: AnalysisResult | None) -> None:
        self.beginResetModel()
        self._nodes = [] if result is None else [n for n in result.nodes if n.kind == NodeKind.OPERATION]
        self._order_nodes()
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._nodes)

    def columnCount(self, parent=QModelIndex()) -> int:
        return len(TOP_COLUMNS)

    def index_for_node(self, node_id: int) -> QModelIndex:
        row = self._rows.get(node_id)
        return QModelIndex() if row is None else self.index(row, 0)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._nodes) or not 0 <= index.column() < len(TOP_COLUMNS):
            return None
        node = self._nodes[index.row()]
        field, _title, ratio_field, denominator, _description = TOP_COLUMNS[index.column()]
        value = getattr(node, field)
        ratio = getattr(node, ratio_field) if ratio_field else None
        if role == NODE_ID_ROLE:
            return node.id
        if role == RAW_VALUE_ROLE:
            return value
        if role == RATIO_ROLE:
            return ratio
        if role == Qt.ItemDataRole.DisplayRole:
            return display_metric_value(field, value, ratio)
        if role == Qt.ItemDataRole.ToolTipRole:
            text = tr('ui.plan_models.not_observed_unavailable_eceebca8') if value is None else str(value)
            if ratio_field:
                text += ratio_tooltip(ratio, denominator)
            if field == 'op_name' and node.index_scan_note:
                text += '\n' + node.index_scan_note
                if node.index_key_definitions:
                    text += '\nIndex keys: ' + ', '.join(node.index_key_definitions)
            return text
        if role == Qt.ItemDataRole.TextAlignmentRole:
            side = Qt.AlignmentFlag.AlignLeft if field == "op_name" else Qt.AlignmentFlag.AlignRight
            return (side | Qt.AlignmentFlag.AlignVCenter).value
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and 0 <= section < len(TOP_COLUMNS):
            if role == Qt.ItemDataRole.DisplayRole:
                return TOP_COLUMNS[section][1]
            if role == Qt.ItemDataRole.ToolTipRole:
                _field, _title, ratio_field, denominator, description = TOP_COLUMNS[section]
                if ratio_field:
                    description += tr('ui.plan_models.denominator_for_the_bar_ratio_c26ac554', p0=denominator)
                return description + tr('ui.plan_models.not_observed_unavailable_401aaf4d')
        return None

    def sort(self, column, order=Qt.SortOrder.AscendingOrder) -> None:
        if not 0 <= column < len(TOP_COLUMNS):
            return
        self.layoutAboutToBeChanged.emit()
        old_indexes = self.persistentIndexList()
        targets = [(self._nodes[i.row()].id, i.column()) for i in old_indexes]
        self._sort_column, self._sort_order = column, order
        self._order_nodes()
        self.changePersistentIndexList(old_indexes, [self.index(self._rows[nid], col) for nid, col in targets])
        self.layoutChanged.emit()

class RatioBarDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index) -> None:
        super().paint(painter, option, index)
        ratio = index.data(RATIO_ROLE)
        if ratio is None:
            return
        painter.save()
        painter.setClipRect(option.rect)
        width = int(max(0, option.rect.width() - 6) * min(max(ratio, 0), 1))
        painter.fillRect(QRect(option.rect.left() + 3, option.rect.bottom() - 3, width, 3), QColor(theme_color('accent')))
        painter.restore()
