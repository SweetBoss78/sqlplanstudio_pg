"""SQL 화면에 삽입하는 공유 Raw·Parsed 및 Top Operation 패널."""

from .i18n import tr, action as ui_action

from PySide6.QtCore import QItemSelectionModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QColor, QFont, QTextCursor, QTextFormat
from .plan_coverage_text import set_coverage_text
from common.ui_theme import theme_color
from common.ui_fonts import apply_code_font, font_manager, set_font_role
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QHeaderView, QHBoxLayout, QLabel, QMenu, QPushButton,
    QSplitter, QStackedWidget, QTableView, QTextEdit, QTreeView, QVBoxLayout, QWidget,
)

from ..models import AnalysisResult, NodeKind
from common.ui_switches import SlideSwitch
from common.ui_view_selector import ViewSelector
from .object_lookup_controls import ObjectLookupControls
from .plan_metrics import PlanMetricsSummary,raw_metric_tooltips
from .plan_input import LineNumberEditor
from .plan_graph import PlanGraph
from .plan_models import COLUMNS, NODE_ID_ROLE, OPERATION_COLUMN, PlanTreeModel, display_value
from .top_operations import TOP_COLUMNS, TOP_OPERATION_COLUMN, TOP_TIME_COLUMN, RatioBarDelegate, TopOperationsModel
from .plan_operation_details import OperationDetailsDelegate, show_operation_details


OPERATION_AUTO_MAX_WIDTH = 400


class PlanResult(QWidget):
    operation_double_clicked = Signal(str)

    def __init__(self, raw_plan: LineNumberEditor, parent=None) -> None:
        super().__init__(parent)
        self._result: AnalysisResult | None = None
        self._syncing = False
        self._line_owners: dict[int, int] = {}
        self._coverage_positions = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.info_label = PlanMetricsSummary()
        self.info_label.setToolTip(tr('ui.plan_result.not_observed_unavailable_time_sec_buffers_shared_e2ac21ee'))
        self.views = QStackedWidget()
        self.result_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.result_splitter.setHandleWidth(7)
        self.result_splitter.setChildrenCollapsible(False)
        self.views.setMinimumWidth(200)
        self.result_splitter.addWidget(self.views)
        layout.addWidget(self.result_splitter, 1)
        tree_page = QWidget()
        tree_layout = QVBoxLayout(tree_page)
        tree_layout.setContentsMargins(0, 0, 0, 0)
        tree_actions = QHBoxLayout()
        self.expand_button = QPushButton(ui_action('action.expand_all'))
        self.collapse_button = QPushButton(ui_action('action.collapse_all'))
        for button in (self.expand_button, self.collapse_button):
            button.setProperty("textAction", True)
            button.setFlat(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            font = button.font()
            font.setUnderline(True)
            button.setFont(font)
        tree_actions.addWidget(self.expand_button)
        tree_actions.addWidget(self.collapse_button)
        tree_actions.addStretch()
        tree_layout.addLayout(tree_actions)
        self.tree = QTreeView()
        self.model = PlanTreeModel(self)
        self.tree.setModel(self.model)
        self.tree.doubleClicked.connect(self._operation_double_clicked)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._show_parsed_menu)
        self.tree.setTreePosition(OPERATION_COLUMN)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.setItemDelegate(RatioBarDelegate(self.tree))
        self.operation_details = OperationDetailsDelegate(self.tree)
        self.operation_details.details_requested.connect(self._show_operation_details)
        self.tree.setItemDelegateForColumn(OPERATION_COLUMN, self.operation_details)
        self.tree.setSortingEnabled(False)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setResizeContentsPrecision(-1)
        self.tree.header().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.raw_plan = raw_plan
        tree_layout.addWidget(self.tree, 1)
        self.top_model = TopOperationsModel(self)
        self.top_table = QTableView()
        self.top_table.setModel(self.top_model)
        self.top_table.doubleClicked.connect(self._top_operation_double_clicked)
        self.top_table.verticalHeader().hide()
        header_font = self.font()
        header_font.setBold(True)
        for header in (self.tree.header(), self.top_table.horizontalHeader()):
            header.setFont(header_font)
            set_font_role(header, 'header')
            header.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
        for view in (self.tree, self.top_table):
            apply_code_font(view)
        self._refresh_code_font_layout()
        manager = font_manager()
        if manager is not None:
            manager.changed.connect(self._refresh_code_font_layout)
        self.top_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.top_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.top_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.top_table.setItemDelegate(RatioBarDelegate(self.top_table))
        self.top_table.setSortingEnabled(True)
        self.top_table.sortByColumn(TOP_TIME_COLUMN, Qt.SortOrder.DescendingOrder)
        self.top_table.horizontalHeader().setStretchLastSection(False)
        self.top_table.horizontalHeader().setResizeContentsPrecision(-1)
        self.top_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.top_table.horizontalHeader().setMinimumSectionSize(20)
        self.top_table.horizontalHeader().setStyleSheet("QHeaderView::section { padding: 7px 2px; }")
        self.views.addWidget(self.raw_plan)
        self.views.addWidget(tree_page)
        self.graph = PlanGraph()
        self.graph.node_selected.connect(self.select_node)
        self.graph.node_activated.connect(self.operation_double_clicked)
        self.graph.menu_requested.connect(
            lambda node_id, popup: self._show_node_menu(self.model.index_for_node(node_id), popup))
        self.views.addWidget(self.graph)
        self.views.setCurrentIndex(0)
        top_page = QWidget()
        top_page.setMinimumWidth(200)
        top_layout = QVBoxLayout(top_page)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.addWidget(self.top_table, 1)
        self.result_splitter.addWidget(top_page)
        self.result_splitter.setStretchFactor(0, 3)
        self.result_splitter.setStretchFactor(1, 2)
        self.result_splitter.setSizes([780, 520])
        self.top_page = top_page
        self.header_controls = QWidget()
        controls = QHBoxLayout(self.header_controls)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(4)
        self.view_switch = ViewSelector(tr('ui.plan_result.raw_da433cd4'),
                                        tr('ui.plan_result.parsed_ca262ffe'), tr('plan.graph.title'))
        self.view_switch.buttons[2].setToolTip(tr('plan.graph.hint_more'))
        self.view_switch.setAccessibleName(tr('ui.plan_result.execution_plan_view_raw_parsed_29d8bed4'))
        self.view_switch.setToolTip(tr('ui.plan_result.left_raw_right_parsed_2d28ddae'))
        self.view_switch.selected.connect(self.views.setCurrentIndex)
        self.views.currentChanged.connect(self.view_switch.setCurrentIndex)
        controls.addWidget(self.view_switch)
        self.object_controls=ObjectLookupControls(show_list=True)
        self.object_input=self.object_controls.input
        self.object_search_button=self.object_controls.search_button
        self.object_list_button=self.object_controls.list_button
        self.top_controls = QWidget()
        top_controls = QHBoxLayout(self.top_controls)
        top_controls.setContentsMargins(0, 0, 0, 0)
        top_controls.setSpacing(4)
        top_controls.addWidget(QLabel(tr('ui.plan_result.top_op_63bc3b23')))
        self.top_switch = SlideSwitch(checked=False)
        self.top_switch.setAccessibleName(tr('ui.plan_result.show_top_op_9c87a108'))
        self.top_switch.setToolTip(tr('ui.plan_result.left_on_show_top_op_ranking_right_off_hide_ranki_17de1c7b'))
        top_controls.addWidget(self.top_switch)
        self.top_switch.toggled.connect(self._sync_top_visibility)
        self.views.currentChanged.connect(self._sync_top_visibility)
        self.top_page.setVisible(False)
        self.expand_button.clicked.connect(self.tree.expandAll)
        self.collapse_button.clicked.connect(self.tree.collapseAll)
        self.tree.selectionModel().currentChanged.connect(self._tree_changed)
        self.top_table.selectionModel().currentChanged.connect(self._top_changed)
        self.raw_plan.cursorPositionChanged.connect(self._raw_changed)
        self.raw_plan.gutter_line_clicked.connect(self._raw_gutter_clicked)
        from .plan_index_tooltips import PlanIndexTooltips
        self._index_tooltips = PlanIndexTooltips(self)
        self.clear_result()

    def _show_operation_details(self, index, position):
        node = self.model.node_for_index(index)
        if node is not None:
            show_operation_details(node, position, self.tree.viewport())

    def _show_parsed_menu(self, position):
        self._show_node_menu(self.tree.indexAt(position), self.tree.viewport().mapToGlobal(position))

    def _show_node_menu(self, index, popup):
        node = self.model.node_for_index(index)
        in_tree = self.views.currentWidget() is not self.graph
        viewport = self.tree.viewport() if in_tree else self.graph.view.viewport()
        menu = QMenu(self.tree if in_tree else self.graph)
        menu.setToolTipsVisible(True)
        if node is not None:
            self.tree.setCurrentIndex(index)
            details = menu.addAction(tr('plan.operation_details'))
            details.triggered.connect(lambda: show_operation_details(node, popup, viewport))
            copy = menu.addAction(tr('plan.copy_operation'))
            copy.triggered.connect(lambda: QApplication.clipboard().setText(node.raw_text))
            # Bitmap Index Scan identifies its table through the Bitmap Heap Scan.
            identifier = node.relation_name
            parent = index.parent()
            while node.index_name and not identifier and parent.isValid():
                ancestor = self.model.node_for_index(parent)
                identifier = ancestor.relation_name if ancestor else None
                parent = parent.parent()
            self.raw_plan.add_object_actions(menu, identifier or '', popup)
        self.raw_plan.add_snapshot_registration_actions(menu)
        if in_tree:
            if menu.actions():
                menu.addSeparator()
            menu.addAction(ui_action('action.expand_all'), self.tree.expandAll)
            menu.addAction(ui_action('action.collapse_all'), self.tree.collapseAll)
        try:
            menu.exec(popup)
        finally:
            menu.deleteLater()

    def _sync_top_visibility(self, *_args):
        self.top_page.setVisible(self.views.currentIndex() == 0 and self.top_switch.isChecked())

    def clear_result(self) -> None:
        self._syncing = True
        self._coverage_positions = set_coverage_text(self.raw_plan)
        self._result = None
        self._line_owners.clear()
        self.model.set_result(None)
        self.graph.set_result(None)
        self.top_model.set_result(None)
        self.tree.clearSelection()
        self.raw_plan.setExtraSelections([])
        self.raw_plan.set_selected_operation_lines()
        self.raw_plan.set_line_metrics({})
        self.info_label.clear()
        self.expand_button.setEnabled(False)
        self.collapse_button.setEnabled(False)
        self._syncing = False

    def show_execution_error(self, message: str) -> None:
        self.clear_result()
        self.raw_plan.setPlainText(message)
        self.raw_plan.moveCursor(QTextCursor.MoveOperation.Start)
        self.view_switch.setChecked(False)
        self.views.setCurrentWidget(self.raw_plan)

    def _refresh_code_font_layout(self):
        self.top_table.verticalHeader().setDefaultSectionSize(
            max(24, self.top_table.fontMetrics().height() + 10))
        if self._result is not None:
            self._fit_result_columns(expand=False)

    def _fit_result_columns(self, *, expand=True) -> None:
        """새 결과에서만 전체 행에 맞추고 Operation의 초기 너비를 제한한다."""
        if expand:
            self.tree.expandAll()
        for header, operation_column in (
            (self.tree.header(), OPERATION_COLUMN),
            (self.top_table.horizontalHeader(), TOP_OPERATION_COLUMN),
        ):
            header.setResizeContentsPrecision(100)
            header.resizeSections(QHeaderView.ResizeMode.ResizeToContents)
            if header.sectionSize(operation_column) > OPERATION_AUTO_MAX_WIDTH:
                header.resizeSection(operation_column, OPERATION_AUTO_MAX_WIDTH)
        # Sampled fitting can miss a larger ID/line later in a partitioned plan.
        # Compute only these integer maxima; avoid measuring every table cell.
        for view, definitions in ((self.tree, COLUMNS), (self.top_table, TOP_COLUMNS)):
            for column, definition in enumerate(definitions):
                field = definition.field if view is self.tree else definition[0]
                if field not in ('id', 'start_line', 'end_line'):
                    continue
                maximum = max((getattr(node, field) or 0 for node in self._result.nodes), default=0)
                width = view.fontMetrics().horizontalAdvance(str(maximum)) + 28
                if view is self.tree and column == self.tree.treePosition():
                    width += (max((node.depth for node in self._result.nodes), default=0) + 1) * self.tree.indentation()
                if view is self.tree:
                    self.tree.setColumnWidth(column, max(self.tree.columnWidth(column), width))
                else:
                    self.top_table.setColumnWidth(column, max(self.top_table.columnWidth(column), width))
        # Keep the content-fitted ID/Line widths. Halving them after fitting
        # can hide values even though the shorter column title still fits.

    def set_result(self, result: AnalysisResult) -> None:
        if result is self._result:
            return
        self.clear_result()
        self._result = result
        self._syncing = True
        self._coverage_positions = set_coverage_text(self.raw_plan, result)
        self.model.set_result(result)
        self.graph.set_result(result)
        self.top_model.set_result(result)
        self._fit_result_columns()
        self._line_owners = {line: node.id for node in result.nodes for line in node.source_line_numbers}
        self.raw_plan.set_line_metrics({
            node.start_line: (node.exclusive_share, node.exclusive_buffers_share)
            for node in result.nodes if node.kind == NodeKind.OPERATION
        },tooltips={node.start_line:raw_metric_tooltips(node)
                    for node in result.nodes if node.kind==NodeKind.OPERATION})
        self._syncing = False
        self.expand_button.setEnabled(bool(result.nodes))
        self.collapse_button.setEnabled(bool(result.nodes))
        meta = result.meta
        execution_seconds = "—" if meta.execution_time_ms is None else f"{meta.execution_time_ms / 1000:.3f}"
        self.info_label.set_metrics(execution_seconds,display_value(meta.total_buffers),
                                   display_value(meta.total_buffers_hit),display_value(meta.total_buffers_read))
        highest_buffers = max(
            (node for node in result.nodes
             if node.kind == NodeKind.OPERATION and node.exclusive_buffers is not None),
            key=lambda node: node.exclusive_buffers,
            default=None,
        )
        if highest_buffers is not None:
            self.select_node(highest_buffers.id)
            # Use the gutter's temporary line selection after auto-navigation,
            # retaining the horizontal alignment at the operation's first text.
            horizontal = self.raw_plan.horizontalScrollBar()
            offset = horizontal.value()
            self._raw_gutter_clicked(highest_buffers.start_line)
            horizontal.setValue(offset)
        else:
            self.select_node(None, move_raw=False)

    def _tree_changed(self, current: QModelIndex, _previous: QModelIndex) -> None:
        if not self._syncing:
            self.select_node(current.data(NODE_ID_ROLE) if current.isValid() else None)

    def _operation_double_clicked(self, index):
        node = self.model.node_for_index(index)
        if node is not None:
            self.operation_double_clicked.emit(node.op_name)

    def _top_operation_double_clicked(self, index):
        node_id = index.data(NODE_ID_ROLE)
        node = self.model.node_for_index(self.model.index_for_node(node_id)) if node_id is not None else None
        if node is not None:
            self.operation_double_clicked.emit(node.op_name)

    def _top_changed(self, current: QModelIndex, _previous: QModelIndex) -> None:
        if not self._syncing:
            self.select_node(current.data(NODE_ID_ROLE) if current.isValid() else None)

    def _raw_changed(self) -> None:
        if not self._syncing:
            line = self.raw_plan.textCursor().blockNumber() + 1
            self.select_node(self._line_owners.get(line), move_raw=False)

    def _raw_gutter_clicked(self, line: int) -> None:
        if self._syncing:
            return
        block = self.raw_plan.document().findBlockByNumber(line - 1)
        if not block.isValid():
            return
        self._syncing = True
        try:
            cursor = QTextCursor(block)
            cursor.select(QTextCursor.SelectionType.LineUnderCursor)
            self.raw_plan.setTextCursor(cursor)
            self.raw_plan.setFocus(Qt.FocusReason.MouseFocusReason)
        finally:
            self._syncing = False
        # Refresh even when the caret was already on this line, without
        # centering the operation as a Top Op. selection would do.
        self.select_node(self._line_owners.get(line), move_raw=False)

    def select_node(self, node_id: int | None, *, move_raw: bool = True) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            index = self.model.index_for_node(node_id) if node_id is not None else QModelIndex()
            node = self.model.node_for_index(index)
            flags = QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows
            if node is not None:
                parent = index.parent()
                while parent.isValid():
                    self.tree.expand(parent)
                    parent = parent.parent()
                self.tree.selectionModel().setCurrentIndex(index, flags)
                self.tree.scrollTo(index)
                top_index = self.top_model.index_for_node(node.id)
            else:
                self.tree.selectionModel().clear()
                top_index = QModelIndex()
            if top_index.isValid():
                self.top_table.selectionModel().setCurrentIndex(top_index, flags)
                self.top_table.scrollTo(top_index)
            else:
                self.top_table.selectionModel().clear()
            self.graph.select(node.id if node is not None else None)
            selections = []
            self.raw_plan.set_selected_operation_lines(
                node.source_line_numbers if node is not None else ())
            if node is not None:
                if move_raw:
                    block = self.raw_plan.document().findBlockByNumber(node.start_line - 1)
                    if block.isValid():
                        cursor = QTextCursor(block)
                        text = block.text()
                        leading = text[:len(text) - len(text.lstrip())]
                        cursor.setPosition(block.position() + len(leading.encode('utf-16-le')) // 2)
                        self.raw_plan.setTextCursor(cursor)
                        self.raw_plan.centerCursor()
                        # Align the first visible text, rather than the deeply
                        # indented block start or the previous horizontal offset.
                        horizontal = self.raw_plan.horizontalScrollBar()
                        margin = max(4, int(self.raw_plan.document().documentMargin()))
                        horizontal.setValue(horizontal.value() + self.raw_plan.cursorRect().left() - margin)
            # Warn only on the coverage tag, never on the operation name.
            for line, (offset, length, low) in self._coverage_positions.items():
                if not low:
                    continue
                block = self.raw_plan.document().findBlockByNumber(line)
                if not block.isValid():
                    continue
                warning = QTextEdit.ExtraSelection()
                warning.cursor = QTextCursor(block)
                start = block.position() + offset
                warning.cursor.setPosition(start)
                warning.cursor.setPosition(start + length,
                                           QTextCursor.MoveMode.KeepAnchor)
                warning.format.setForeground(QColor(theme_color('danger')))
                warning.format.setFontWeight(QFont.Weight.Bold)
                warning.format.setProperty(self.raw_plan._OPERATION_WARNING_MARKER, True)
                selections.append(warning)
            self.raw_plan.setExtraSelections(selections)
        finally:
            self._syncing = False
