"""분석 노드를 원문 순서의 읽기 전용 Qt 트리로 제공한다."""

from .i18n import tr, action as ui_action

from dataclasses import dataclass

from PySide6.QtCore import QAbstractItemModel, QModelIndex, Qt
from PySide6.QtGui import QColor, QFont
from common.ui_theme import theme_color
from common.ui_fonts import font_for_role

from ..models import AnalysisResult, PlanNode
from .plan_metrics import gap_notes


NODE_ID_ROLE = Qt.ItemDataRole.UserRole.value + 1
RAW_VALUE_ROLE = Qt.ItemDataRole.UserRole.value + 2
SOURCE_LINES_ROLE = Qt.ItemDataRole.UserRole.value + 3
RATIO_ROLE = Qt.ItemDataRole.UserRole.value + 4
METRIC_RATIOS = {
    "exclusive_end_ms": ("exclusive_share", "Execution Time"),
    "exclusive_share": ("exclusive_share", "Execution Time"),
    "cum_end_ms": ("cum_end_share", "Execution Time"),
    "rows_x_loops": ("rows_x_loops_ratio_max", tr('ui.plan_models.maximum_observed_processed_rows_cc8fcad1')),
    "buffers_total": ("buffers_share", tr('ui.plan_models.root_shared_hit_read_8232065d')),
    "exclusive_buffers": ("exclusive_buffers_share", tr('ui.plan_models.root_shared_hit_read_8232065d')),
    "exclusive_buffers_share": ("exclusive_buffers_share", tr('ui.plan_models.root_shared_hit_read_8232065d')),
    "exclusive_buffers_hit": ("exclusive_buffers_hit_share", tr('ui.plan_models.root_shared_hit_7aa7fde8')),
    "exclusive_buffers_read": ("exclusive_buffers_read_share", tr('ui.plan_models.root_shared_read_2c80bec2')),
    "remove_filter_x_loops": ("filter_rm_ratio", tr('ui.plan_models.total_observed_rows_removed_by_filters_5cd6c329')),
    "join_filter_x_loops": ("join_rm_ratio", tr('ui.plan_models.total_observed_rows_removed_by_join_filters_19b1a704')),
    "loops": ("loops_ratio_max", tr('ui.plan_models.maximum_observed_loops_18532736')),
}


def is_low_coverage(node: PlanNode) -> bool:
    return bool(node.index_key_count and node.index_prefix_count is not None
                and node.index_prefix_count / node.index_key_count < 0.5)


@dataclass(frozen=True)
class PlanColumn:
    field: str
    title: str
    description: str


COLUMNS = (
    PlanColumn("id", tr('plan.column.id.title'), tr('ui.plan_models.node_id_within_the_analysis_a5fd1d6e')),
    PlanColumn("start_line", tr('plan.column.start_line.title'), tr('ui.plan_models.operator_source_line_starting_at_1_and_including_e392cb71')),
    PlanColumn("parent_id", tr('plan.column.parent_id.title'), tr('ui.plan_models.the_root_has_no_parent_c7eb60f3')),
    PlanColumn("depth", tr('plan.column.depth.title'), tr('ui.plan_models.root_depth_is_0_a9ef8d25')),
    PlanColumn("op_name", tr('plan.column.op_name.title'), tr('ui.plan_models.plan_operation_or_cte_subplan_initplan_label_4e3a8b3d')),
    PlanColumn('index_coverage', 'Index Coverage', tr('plan.index_coverage.hint')),
    PlanColumn("estimated_rows", tr('plan.column.estimated_rows.title'), tr('ui.plan_models.estimated_rows_from_explain_9c49591e')),
    PlanColumn("actual_rows", tr('plan.column.actual_rows.title'), tr('ui.plan_models.average_actual_rows_per_loop_a67fb130')),
    PlanColumn("actual_time_start_ms", tr('plan.column.actual_time_start_ms.title'), tr('ui.plan_models.actual_start_time_per_loop_b5a34a5f')),
    PlanColumn("actual_time_end_ms", tr('plan.column.actual_time_end_ms.title'), tr('ui.plan_models.actual_end_time_per_loop_f8babeb8')),
    PlanColumn("exclusive_end_ms", tr('plan.column.exclusive_end_ms.title'), tr('ui.plan_models.cumulative_time_minus_the_sum_of_direct_child_cu_99c4facc')),
    PlanColumn("exclusive_share", 'Time %', tr('plan.column.exclusive_share.description')),
    PlanColumn("exclusive_buffers", tr('plan.column.exclusive_buffers.title'), tr('ui.plan_models.shared_buffers_minus_the_sum_of_direct_child_sha_47306cb8')),
    PlanColumn("exclusive_buffers_share", 'Buffers %', tr('plan.column.exclusive_buffers_share.description')),
    PlanColumn("loops", tr('plan.column.loops.title'), tr('ui.plan_models.actual_loop_count_ee2d9551')),
    PlanColumn("cum_end_ms", tr('plan.column.cum_end_ms.title'), tr('ui.plan_models.actual_end_time_loops_containers_use_the_sum_of__dbee37bb')),
    PlanColumn("rows_x_loops", tr('plan.column.rows_x_loops.title'), tr('ui.plan_models.actual_rows_loops_32fa0c9d')),
    PlanColumn("buffers_total", tr('plan.column.buffers_total.title'), tr('ui.plan_models.shared_hit_read_measured_in_block_accesses_f3910c01')),
    PlanColumn("buffers_hit", tr('plan.column.buffers_hit.title'), tr('ui.plan_models.shared_hit_block_accesses_including_child_operat_11ff529d')),
    PlanColumn("buffers_read", tr('plan.column.buffers_read.title'), tr('ui.plan_models.shared_read_block_accesses_including_child_opera_cb3eff7b')),
    PlanColumn("exclusive_buffers_hit", tr('plan.column.exclusive_buffers_hit.title'), tr('ui.plan_models.shared_hit_minus_the_sum_of_direct_child_shared__105aec9b')),
    PlanColumn("exclusive_buffers_read", tr('plan.column.exclusive_buffers_read.title'), tr('ui.plan_models.shared_read_minus_the_sum_of_direct_child_shared_2a34fe9a')),
    PlanColumn("remove_filter_x_loops", tr('plan.column.remove_filter_x_loops.title'), tr('plan.column.remove_filter_x_loops.description')),
    PlanColumn("join_filter_x_loops", tr('plan.column.join_filter_x_loops.title'), tr('plan.column.join_filter_x_loops.description')),
)
OPERATION_COLUMN = next(index for index, column in enumerate(COLUMNS) if column.field == "op_name")


def display_value(value) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.8g}"
    return str(value)


def display_metric_value(field: str, value, ratio: float | None) -> str:
    if value is None and field in ('actual_time_start_ms', 'actual_time_end_ms',
                                  'cum_end_ms', 'exclusive_end_ms'):
        return tr('explain.settings.not_measured')
    if field in ('exclusive_share', 'exclusive_buffers_share'):
        return '—' if value is None else f'{value * 100:.1f}%'
    return display_value(value)


def ratio_tooltip(ratio: float | None, denominator: str) -> str:
    share = tr('ui.plan_models.not_observed_unavailable_eceebca8') if ratio is None else f"{ratio:.6%}"
    return tr('ui.plan_models.ratio_denominator_only_the_bar_length_is_capped__6c7eeb51', p0=share, p1=denominator)


class PlanTreeModel(QAbstractItemModel):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._nodes: dict[int, PlanNode] = {}
        self._children: dict[int | None, list[int]] = {None: []}
        self._rows: dict[int, int] = {}

    def set_result(self, result: AnalysisResult | None) -> None:
        self.beginResetModel()
        self._nodes = {}
        self._children = {None: []}
        self._rows = {}
        if result is not None:
            for node in result.nodes:
                self._nodes[node.id] = node
                siblings = self._children.setdefault(node.parent_id, [])
                self._rows[node.id] = len(siblings)
                siblings.append(node.id)
                self._children.setdefault(node.id, [])
        self.endResetModel()

    def node_for_index(self, index: QModelIndex) -> PlanNode | None:
        if not index.isValid() or index.model() is not self:
            return None
        node = index.internalPointer()
        return node if isinstance(node, PlanNode) and self._nodes.get(node.id) is node else None

    def index_for_node(self, node_id: int) -> QModelIndex:
        node = self._nodes.get(node_id)
        if node is None:
            return QModelIndex()
        return self.createIndex(self._rows[node_id], 0, node)

    def index(self, row: int, column: int, parent: QModelIndex = QModelIndex()) -> QModelIndex:
        if row < 0 or column < 0 or column >= len(COLUMNS):
            return QModelIndex()
        if parent.isValid() and (parent.model() is not self or parent.column() != 0):
            return QModelIndex()
        parent_node = self.node_for_index(parent)
        if parent.isValid() and parent_node is None:
            return QModelIndex()
        siblings = self._children.get(parent_node.id if parent_node else None, [])
        if row >= len(siblings):
            return QModelIndex()
        return self.createIndex(row, column, self._nodes[siblings[row]])

    def parent(self, index: QModelIndex) -> QModelIndex:
        node = self.node_for_index(index)
        if node is None or node.parent_id is None:
            return QModelIndex()
        return self.createIndex(self._rows[node.parent_id], 0, self._nodes[node.parent_id])

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid() and (parent.model() is not self or parent.column() != 0):
            return 0
        parent_node = self.node_for_index(parent)
        if parent.isValid() and parent_node is None:
            return 0
        return len(self._children.get(parent_node.id if parent_node else None, []))

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(COLUMNS)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        node = self.node_for_index(index)
        if node is None or not 0 <= index.column() < len(COLUMNS):
            return None
        column = COLUMNS[index.column()]
        value = getattr(node, column.field)
        ratio_field, denominator = METRIC_RATIOS.get(column.field, (None, ""))
        ratio = getattr(node, ratio_field) if ratio_field else None
        if role == NODE_ID_ROLE:
            return node.id
        if role == RAW_VALUE_ROLE:
            return value
        if role == SOURCE_LINES_ROLE:
            return node.source_line_numbers
        if role == RATIO_ROLE:
            return ratio
        low_coverage = is_low_coverage(node)
        if role == Qt.ItemDataRole.ForegroundRole and column.field == 'index_coverage' and low_coverage:
            return QColor(theme_color('danger'))
        if role == Qt.ItemDataRole.FontRole and column.field == 'index_coverage' and low_coverage:
            font = font_for_role('ui')
            font.setBold(True)
            return font
        if role == Qt.ItemDataRole.DisplayRole:
            if column.field == "parent_id" and value is None:
                return tr('ui.plan_models.root_8f4c7bc5')
            return display_metric_value(column.field, value, ratio)
        if role == Qt.ItemDataRole.ToolTipRole:
            detail = tr('ui.plan_models.not_observed_unavailable_eceebca8') if value is None else str(value)
            if column.field == "parent_id" and value is None:
                detail = tr('ui.plan_models.no_parent_root_356f776f')
            text = f"{column.description}\n{detail}"
            if column.field in ('op_name', 'index_coverage') and node.index_scan_note:
                text += '\n' + node.index_scan_note
                if node.index_key_definitions:
                    text += '\nIndex keys: ' + ', '.join(node.index_key_definitions)
            if ratio_field:
                text += ratio_tooltip(ratio, denominator)
            if column.field in ('cum_end_ms', 'exclusive_end_ms', 'exclusive_share') and value is not None:
                text = '\n'.join([text, *gap_notes(node)])
            return text
        if role == Qt.ItemDataRole.TextAlignmentRole:
            horizontal = Qt.AlignmentFlag.AlignLeft if column.field == "op_name" else Qt.AlignmentFlag.AlignRight
            return (horizontal | Qt.AlignmentFlag.AlignVCenter).value
        return None

    def headerData(self, section: int, orientation, role: int = Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and 0 <= section < len(COLUMNS):
            if role == Qt.ItemDataRole.DisplayRole:
                return COLUMNS[section].title
            if role == Qt.ItemDataRole.ToolTipRole:
                column = COLUMNS[section]
                description = column.description
                if column.field in METRIC_RATIOS:
                    description += tr('ui.plan_models.denominator_for_the_bar_ratio_c26ac554', p0=METRIC_RATIOS[column.field][1])
                return description + tr('ui.plan_models.not_observed_unavailable_401aaf4d')
        return None

    def flags(self, index: QModelIndex):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
