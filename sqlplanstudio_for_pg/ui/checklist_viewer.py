"""Built-in SQL Checker rules: read each one, and choose which are checked."""

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton,
                               QSplitter, QTextBrowser, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from common.i18n import msg
from common.ui_theme import theme_color

from ..services.sql_checklist import (ChecklistError, IMPACT_TYPES, load_checklist_common, load_checklist_config,
                                      save_disabled_rules)
from .i18n import action as ui_action, tr
from .icons import DialogFooter
from .sql_check_detail import detail_html
from .sql_check_fonts import bind_document_fonts


RULE = Qt.ItemDataRole.UserRole
CHECKED, UNCHECKED = Qt.CheckState.Checked, Qt.CheckState.Unchecked


class ChecklistViewer(QDialog):
    """Turning a rule on or off is saved at once; the rule texts are fixed."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.setWindowTitle(tr('ui.checklist_editor.sql_check_list_c6861945'))
        self.resize(1250, 800)
        self._choices = load_checklist_common()['choices']
        self._selected = None
        layout = QVBoxLayout(self)
        hint = QLabel(msg('체크한 규칙만 점검합니다. 바꾸면 바로 저장되고 다음 점검부터 적용됩니다.'))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self._build_list())
        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(True)
        splitter.addWidget(self.browser)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([560, 690])
        layout.addWidget(splitter, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.enable_all_button = QPushButton(msg('모두 켜기'))
        self.enable_all_button.setAutoDefault(False)
        self.enable_all_button.clicked.connect(self._enable_all)
        footer = DialogFooter()
        footer.add_left_widget(self.enable_all_button)
        footer.add_left_widget(self.status, stretch=1)
        footer.add_button(ui_action('action.close'), self.reject)
        layout.addWidget(footer)
        self._fill()
        bind_document_fonts(self.browser, self._detail)
        self.rules.currentItemChanged.connect(self._show_rule)
        self.rules.itemChanged.connect(self._toggled)
        self.rules.setCurrentItem(self.rules.topLevelItem(0))

    def _build_list(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(msg('규칙 이름, ID, 내용 검색'))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply_filter)
        filters.addWidget(self.search, 1)
        self.filter = QComboBox()
        self.filter.setAccessibleName(tr('ui.checklist_table.check_group_f5361cbf'))
        for label, value in ((msg('전체 규칙'), 'all'), (tr('check.group.required'), 'required'),
                             (tr('check.group.recommended'), 'recommended'), (msg('꺼진 규칙'), 'off')):
            self.filter.addItem(label, value)
        self.filter.currentIndexChanged.connect(self._apply_filter)
        filters.addWidget(self.filter)
        layout.addLayout(filters)
        self.rules = QTreeWidget()
        self.rules.setRootIsDecorated(False)
        self.rules.setUniformRowHeights(True)
        self.rules.setAlternatingRowColors(True)
        self.rules.setHeaderLabels([tr('ui.checklist_table.rule_e4fa098a'),
                                    tr('ui.checklist_table.check_group_f5361cbf'), tr('checklist.impact')])
        header = self.rules.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.rules, 1)
        return panel

    def _fill(self):
        impacts = dict(zip(IMPACT_TYPES, (tr('checklist.performance'), tr('checklist.correctness'))))
        for section in load_checklist_config()['sections']:
            for item in section['items']:
                name = f"{item['id']}. {item['title']}"
                row = QTreeWidgetItem([name, tr('check.group.' + section['id']),
                                       ' / '.join(impacts[value] for value in item['impact_types'])])
                row.setToolTip(0, name)
                row.setData(0, RULE, (item, section['id']))
                row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                row.setCheckState(0, CHECKED if item['auto_check'] else UNCHECKED)
                self.rules.addTopLevelItem(row)
        self._refresh()

    def _rows(self):
        return [self.rules.topLevelItem(index) for index in range(self.rules.topLevelItemCount())]

    def _refresh(self):
        """Dim the rules that are off, and update the count."""
        rows = self._rows()
        used = sum(row.checkState(0) == CHECKED for row in rows)
        muted = QBrush(QColor(theme_color('secondary')))
        with QSignalBlocker(self.rules):
            for row in rows:
                for column in range(self.rules.columnCount()):
                    row.setForeground(column, QBrush() if row.checkState(0) == CHECKED else muted)
        self.status.setText(msg('규칙 {total}개 중 {used}개를 점검합니다.', total=len(rows), used=used))
        self.enable_all_button.setEnabled(used < len(rows))

    def _toggled(self, row, _column):
        if all(other.checkState(0) == UNCHECKED for other in self._rows()):
            self._restore((row,))
            self.status.setText(msg('규칙을 모두 끌 수는 없습니다. 하나 이상 켜 두세요.'))
        else:
            self._save((row,))

    def _enable_all(self):
        rows = [row for row in self._rows() if row.checkState(0) == UNCHECKED]
        with QSignalBlocker(self.rules):
            for row in rows:
                row.setCheckState(0, CHECKED)
        self._save(rows)

    def _restore(self, rows):
        with QSignalBlocker(self.rules):
            for row in rows:
                row.setCheckState(0, UNCHECKED if row.checkState(0) == CHECKED else CHECKED)

    def _save(self, rows):
        try:
            save_disabled_rules(row.data(0, RULE)[0]['id'] for row in self._rows() if row.checkState(0) == UNCHECKED)
        except ChecklistError as error:
            self._restore(rows)
            self._refresh()
            self.status.setText(str(error))
            return
        self._refresh()
        self._apply_filter()

    def _apply_filter(self):
        words = self.search.text().casefold().split()
        chosen = self.filter.currentData()
        for row in self._rows():
            item, group = row.data(0, RULE)
            text = ' '.join((item['id'], item['title'], item['question'],
                             *(option['description'] for option in item['options']))).casefold()
            shown = (chosen == 'all' or chosen == group
                     or chosen == 'off' and row.checkState(0) == UNCHECKED)
            row.setHidden(not shown or not all(word in text for word in words))
        current = self.rules.currentItem()
        if current is None or current.isHidden():
            self.rules.setCurrentItem(next((row for row in self._rows() if not row.isHidden()), None))

    def _show_rule(self, current, _previous=None):
        self._selected = current.data(0, RULE) if current is not None else None
        self.browser.setHtml(self._detail())

    def _detail(self):
        if self._selected is None:
            return ''
        item, group = self._selected
        # The list already shows whether the rule is on.
        return detail_html({**item, 'auto_check': True}, group, None, self._choices)
