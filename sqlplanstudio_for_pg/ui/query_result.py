"""Read-only, resizable tabular SQL query results."""

from .i18n import tr, action as ui_action

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor, QKeySequence
from common.ui_theme import theme_color, themed_style
from common.ui_fonts import apply_code_font
from common.ui_view_selector import ViewSelector
from common.ui_panels import configure_result_body
from common.text_tables import format_text_table
from common.pg_value_text import query_cell_text
from PySide6.QtWidgets import (QApplication, QComboBox, QHeaderView, QHBoxLayout, QLabel,
                            QPlainTextEdit, QStackedWidget, QTableView, QVBoxLayout, QWidget)


class QueryTableModel(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.result = None

    def set_result(self, result):
        self.beginResetModel()
        self.result = result
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return len(self.result.rows) if self.result is not None and not parent.isValid() else 0

    def columnCount(self, parent=QModelIndex()):
        return len(self.result.columns) if self.result is not None and not parent.isValid() else 0

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or self.result is None:
            return None
        value = self.result.rows[index.row()][index.column()]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            text = query_cell_text(self.result, index.row(), index.column())
            return text[:500] if role == Qt.ItemDataRole.DisplayRole else text[:4000]
        if role == Qt.ItemDataRole.ForegroundRole and value is None:
            return QColor(theme_color('secondary'))
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole:
            return self.result.columns[section] if orientation == Qt.Orientation.Horizontal and self.result else str(section + 1)
        return None


class QueryTableView(QTableView):
    def keyPressEvent(self, event):
        if event.matches(QKeySequence.StandardKey.Copy):
            indexes = self.selectionModel().selectedIndexes()
            result = self.model().result
            if indexes and result is not None:
                selected = {(index.row(), index.column()) for index in indexes}
                rows = sorted({row for row, _column in selected})
                columns = sorted({column for _row, column in selected})
                text = '\n'.join('\t'.join(
                    query_cell_text(result, row, column)
                    if (row, column) in selected else '' for column in columns) for row in rows)
                QApplication.clipboard().setText(text)
            event.accept()
            return
        super().keyPressEvent(event)


class QueryResultView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        configure_result_body(self, layout)
        self.info = QLabel(tr('ui.query_result.click_execute_to_display_query_results_42530e19'))
        self.info.setWordWrap(True)
        self.info.setTextFormat(Qt.TextFormat.PlainText)
        header = QHBoxLayout()
        self.view_switch = ViewSelector('Grid', 'Text')
        self.view_switch.setAccessibleName('Result view: Grid / Text')
        self.view_switch.setToolTip('Grid / Text')
        header.addWidget(self.view_switch)
        header.addSpacing(12)
        header.addWidget(QLabel(tr('ui.query_result.row_limit')))
        self.row_limit_combo = QComboBox()
        for count in (100, 200, 300, 500, 1000, 5000, 10000):
            self.row_limit_combo.addItem(f'{count:,}', count)
        self.row_limit_combo.setToolTip(tr('ui.query_result.row_limit_hint'))
        header.addWidget(self.row_limit_combo)
        header.addSpacing(12)
        # The grid can look complete, so a capped result needs a visible warning.
        self.limit_notice = QLabel()
        self.limit_notice.setTextFormat(Qt.TextFormat.PlainText)
        self.limit_notice.setToolTip(tr('ui.query_result.partial_timing_hint'))
        themed_style(self.limit_notice, 'QLabel {color:@warning_text@;background:@warning_bg@;'
                     'border:1px solid @warning@;border-radius:4px;padding:3px 8px;font-weight:600;}')
        self.limit_notice.hide()
        header.addWidget(self.limit_notice)
        header.addWidget(self.info, 1)
        layout.addLayout(header)
        self.model = QueryTableModel(self)
        self.table = QueryTableView()
        self.table.setModel(self.model)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        apply_code_font(self.table)
        # Column names come from the database, like the values below them.
        header_font = self.table.horizontalHeader().font()
        header_font.setBold(True)
        self.table.horizontalHeader().setFont(header_font)
        apply_code_font(self.table.horizontalHeader())
        apply_code_font(self.table.verticalHeader())
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        apply_code_font(self.text)
        self.views = QStackedWidget()
        self.views.addWidget(self.table)
        self.views.addWidget(self.text)
        self.error_text = QPlainTextEdit()
        self.error_text.setReadOnly(True)
        apply_code_font(self.error_text)
        self.views.addWidget(self.error_text)
        self._has_error = False
        layout.addWidget(self.views, 1)
        self._text_ready = False
        self.view_switch.toggled.connect(self._change_view)

    def _change_view(self, show_text):
        if self._has_error:
            self.views.setCurrentWidget(self.error_text)
            return
        if show_text and not self._text_ready and self.model.result is not None:
            result = self.model.result
            self.text.setPlainText(format_text_table(
                result.columns,
                (tuple(query_cell_text(result, row, column) for column in range(len(result.columns)))
                 for row in range(len(result.rows))),
            ))
            self._text_ready = True
        self.views.setCurrentWidget(self.text if show_text else self.table)

    def row_limit(self):
        return self.row_limit_combo.currentData()

    def clear(self, message=None):
        if message is None:
            message = tr('ui.query_result.click_execute_to_display_query_results_42530e19')
        self.model.set_result(None)
        self._has_error = False
        self.error_text.clear()
        self.text.clear()
        self._text_ready = False
        self.limit_notice.hide()
        self.info.setText(message)
        self.info.setToolTip('')
        self._change_view(self.view_switch.isChecked())

    def show_error(self, message):
        self.clear('')
        self._has_error = True
        self.error_text.setPlainText(message)
        self.views.setCurrentWidget(self.error_text)

    def set_result(self, result, elapsed):
        self._has_error = False
        self.error_text.clear()
        self.model.set_result(result)
        self.text.clear()
        self._text_ready = False
        self._change_view(self.view_switch.isChecked())
        self.limit_notice.setText(tr('ui.query_result.truncated_rows', p0=f'{len(result.rows):,}'))
        self.limit_notice.setVisible(result.truncated)
        key = 'ui.query_result.rows_time_sec_14bae05b' if result.truncated else 'ui.query_result.all_rows_time'
        self.info.setText(tr(key, p0=len(result.rows), p1=elapsed, p2=''))
        self.info.setToolTip(tr('ui.query_result.partial_timing_hint') if result.truncated else '')
        self.table.resizeColumnsToContents()
        for column in range(self.model.columnCount()):
            self.table.setColumnWidth(column, min(400, max(60, self.table.columnWidth(column))))
