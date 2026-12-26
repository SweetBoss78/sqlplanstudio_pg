"""Editable checklist items with application-defined check groups."""

from .i18n import tr, action as ui_action

from copy import deepcopy

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QHBoxLayout, QHeaderView, QLabel, QPlainTextEdit,
                             QStyledItemDelegate, QTableWidget, QTableWidgetItem,
                             QVBoxLayout, QWidget)

from ..services.sql_checklist import CHECK_LEVELS, IMPACT_TYPES


class ChecklistTextDelegate(QStyledItemDelegate):
    def createEditor(self, parent, option, index):
        editor = QPlainTextEdit(parent)
        editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        return editor

    def setEditorData(self, editor, index):
        editor.setPlainText(str(index.data(Qt.ItemDataRole.EditRole) or ''))

    def setModelData(self, editor, model, index):
        model.setData(index, editor.toPlainText(), Qt.ItemDataRole.EditRole)


def _cell(value, *, editable=True):
    item = QTableWidgetItem(str(value))
    item.setToolTip(str(value))
    if not editable:
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
    return item


def _table(headers, parent):
    table = QTableWidget(0, len(headers), parent)
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().hide()
    table.setAlternatingRowColors(True)
    table.setWordWrap(True)
    table.setSortingEnabled(False)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setItemDelegate(ChecklistTextDelegate(table))
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    table.horizontalHeader().setStretchLastSection(True)
    table.verticalHeader().setDefaultSectionSize(72)
    return table


class QuestionChecklistTableView(QWidget):
    """Version 5 questions: fixed IDs/options, editable per-rule descriptions."""
    changed = pyqtSignal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._loading = False
        self._data = {}
        self._rows = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        headers = [tr('ui.checklist_table.internal_id_d904ed2a'),
                   tr('ui.checklist_table.check_group_f5361cbf'), tr('checklist.impact'),
                   tr('ui.checklist_table.auto_check_e829d9bc'), tr('ui.checklist_table.item_653cb21e'),
                   tr('checklist.required_input'), tr('ui.checklist_table.question_2ab096e7')]
        for key in ('review_needed', 'passed', 'not_applicable', 'insufficient_information'):
            headers.append(tr('checklist.option_description', option=tr('check.choice.' + key)))
        headers.append(tr('ui.checklist_table.exclusion_reason_d77af76c'))
        headers.append(tr('checker.learning_resources'))
        self.items = _table(headers, self)
        self.items.horizontalHeader().setStretchLastSection(False)
        for column, width in enumerate((80, 100, 160, 85, 220, 200, 440, 300, 300, 300, 300, 220, 360)):
            self.items.setColumnWidth(column, width)
        impact_width = self.fontMetrics().horizontalAdvance(
            tr('checklist.performance') + tr('checklist.correctness')) + 80
        self.items.setColumnWidth(2, max(160, impact_width))
        self.items.verticalHeader().setDefaultSectionSize(130)
        layout.addWidget(self.items, 1)
        self.items.cellChanged.connect(self._item_changed)

    def set_data(self, data):
        self._loading = True
        try:
            self._data = deepcopy(data)
            self._rows = list(self._data['questions'].items())
            self.items.setRowCount(len(self._rows))
            for row, (identifier, item) in enumerate(self._rows):
                self.items.setItem(row, 0, _cell(identifier, editable=False))
                group = QComboBox()
                for value, key in zip(CHECK_LEVELS, ('required', 'recommended')):
                    group.addItem(tr('check.group.' + key), value)
                group.setCurrentIndex(group.findData(item['check_level']))
                group.currentIndexChanged.connect(lambda _index, r=row, combo=group: self._set_value(r, 'check_level', combo.currentData()))
                self.items.setCellWidget(row, 1, group)
                holder = QWidget()
                boxes = QHBoxLayout(holder)
                boxes.setContentsMargins(4, 0, 4, 0)
                for impact, key in zip(IMPACT_TYPES, ('performance', 'correctness')):
                    box = QCheckBox(tr('checklist.' + key))
                    box.setChecked(impact in item['impact_types'])
                    box.setToolTip(tr('checklist.impact_required'))
                    box.toggled.connect(lambda checked, r=row, value=impact, widget=box: self._set_impact(r, value, checked, widget))
                    boxes.addWidget(box)
                self.items.setCellWidget(row, 2, holder)
                enabled = _cell('', editable=False)
                enabled.setFlags(enabled.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                enabled.setCheckState(Qt.CheckState.Checked if item.get('auto_check', True) else Qt.CheckState.Unchecked)
                self.items.setItem(row, 3, enabled)
                for column, field in ((4, 'title'), (5, 'required_input'), (6, 'question'), (11, 'skip_reason'), (12, 'learning_url')):
                    self.items.setItem(row, column, _cell(item.get(field, '')))
                for index, option in enumerate(item['options']):
                    self.items.setItem(row, 7 + index, _cell(option['description']))
        finally:
            self._loading = False

    def _set_value(self, row, field, value):
        if not self._loading:
            self._rows[row][1][field] = value
            self.changed.emit(self._data)

    def _set_impact(self, row, value, checked, box):
        if self._loading:
            return
        item = self._rows[row][1]
        selected = set(item['impact_types'])
        selected.add(value) if checked else selected.discard(value)
        if not selected:
            box.blockSignals(True)
            box.setChecked(True)
            box.blockSignals(False)
            return
        item['impact_types'] = [impact for impact in IMPACT_TYPES if impact in selected]
        self.changed.emit(self._data)

    def _item_changed(self, row, column):
        if self._loading:
            return
        item = self._rows[row][1]
        cell = self.items.item(row, column)
        if column == 3:
            item['auto_check'] = cell.checkState() == Qt.CheckState.Checked
            if not item['auto_check'] and not item.get('skip_reason', '').strip():
                item['skip_reason'] = tr('ui.checklist_table.excluded_from_automatic_checking_by_the_user_e8a37194')
                self._loading = True
                self.items.item(row, 11).setText(item['skip_reason'])
                self._loading = False
        elif column in (4, 5, 6, 11, 12):
            item[{4: 'title', 5: 'required_input', 6: 'question', 11: 'skip_reason', 12: 'learning_url'}[column]] = cell.text()
        elif 7 <= column <= 10:
            item['options'][column - 7]['description'] = cell.text()
        else:
            return
        self._loading = True
        cell.setToolTip(cell.text())
        self._loading = False
        self.changed.emit(self._data)

    def finish_editing(self):
        focused = QApplication.focusWidget()
        if focused is not None and self.isAncestorOf(focused):
            focused.clearFocus()
        if self.isVisible():
            self.setFocus(Qt.FocusReason.OtherFocusReason)

