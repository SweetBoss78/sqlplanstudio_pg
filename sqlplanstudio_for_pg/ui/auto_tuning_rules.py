"""Editable list of the tuning rules given to the AI."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QListWidget, QListWidgetItem, QPushButton, QStackedWidget,
                                QVBoxLayout, QWidget)

from ..services.auto_tuning.rule_definitions import DEFAULT_RULES, INDEX, SQL
from ..services.auto_tuning.settings import custom_rule
from common.i18n import msg
from common.ui_theme import themed_style
from common.ui_view_selector import ViewSelector
from .i18n import action as ui_action


RULE = Qt.ItemDataRole.UserRole
GROUPS = (SQL, INDEX)


class TuningRuleList(QWidget):
    """One list for changing the SQL and one for proposing indexes; the buttons act on the shown one."""

    def __init__(self, rules, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.add_button = QPushButton(ui_action('action.add'))
        self.edit_button = QPushButton(ui_action('action.edit'))
        self.delete_button = QPushButton(ui_action('action.delete'))
        self.reset_button = QPushButton(msg('기본 규칙으로'))
        for button, callback in ((self.add_button, self._add), (self.edit_button, self._edit),
                                 (self.delete_button, self._delete), (self.reset_button, self._reset)):
            button.setAutoDefault(False)
            button.clicked.connect(callback)
        # Shown by the surrounding area in its title bar.
        self.buttons = (self.add_button, self.edit_button, self.delete_button, self.reset_button)
        self.selector = ViewSelector(msg('SQL 튜닝 규칙'), msg('인덱스 제안 규칙'))
        self.stack = QStackedWidget()
        self.lists = {group: self._build_list() for group in GROUPS}
        for rule_list in self.lists.values():
            self.stack.addWidget(rule_list)
        self.selector.selected.connect(self._show_group)
        layout.addWidget(self.stack, 1)
        self.set_rules(rules)

    def _build_list(self):
        rule_list = QListWidget()
        rule_list.setWordWrap(True)
        rule_list.setSpacing(2)
        rule_list.setAlternatingRowColors(True)
        rule_list.setFrameShape(QListWidget.Shape.NoFrame)
        themed_style(rule_list, 'QListWidget { border: none; }')
        rule_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        rule_list.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        rule_list.setToolTip(msg('체크한 규칙만 AI에 전달합니다. 더블클릭하면 수정할 수 있습니다.'))
        rule_list.currentItemChanged.connect(self._refresh)
        return rule_list

    @property
    def group(self):
        return GROUPS[self.stack.currentIndex()]

    @property
    def list(self):
        return self.lists[self.group]

    def _show_group(self, index):
        self.stack.setCurrentIndex(index)
        self._refresh()

    def set_rules(self, rules):
        for group in GROUPS:
            self._fill(group, rules)
        self._refresh()

    def _fill(self, group, rules):
        self.lists[group].clear()
        for rule in rules:
            if rule.group == group:
                self._append(rule)

    def _append(self, rule):
        text = msg(rule.text)
        item = QListWidgetItem(msg('[필수] {detail}', detail=text) if rule.locked else text)
        item.setData(RULE, (rule, text))
        flags = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
        if not rule.locked:
            flags |= Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEditable
        item.setFlags(flags)
        item.setCheckState(Qt.CheckState.Checked if rule.enabled else Qt.CheckState.Unchecked)
        self.lists[rule.group].addItem(item)
        return item

    def rules(self):
        """The rules as shown; emptied entries are dropped."""
        from dataclasses import replace
        result = []
        for item in (rule_list.item(row) for rule_list in self.lists.values() for row in range(rule_list.count())):
            rule, shown = item.data(RULE)
            enabled = item.checkState() == Qt.CheckState.Checked
            text = item.text().strip()
            if rule.locked:
                result.append(rule)
            elif text == shown:
                result.append(replace(rule, enabled=enabled))
            elif text:
                result.append(custom_rule(text, enabled, rule.group))
        return tuple(result)

    def _refresh(self, *_):
        item = self.list.currentItem()
        editable = item is not None and not item.data(RULE)[0].locked
        self.edit_button.setEnabled(editable)
        self.delete_button.setEnabled(editable)

    def _add(self):
        item = self._append(custom_rule(msg('새 규칙'), group=self.group))
        self.list.setCurrentItem(item)
        self.list.scrollToItem(item)
        self.list.editItem(item)

    def _edit(self):
        self.list.editItem(self.list.currentItem())

    def _delete(self):
        self.list.takeItem(self.list.currentRow())

    def _reset(self):
        self._fill(self.group, DEFAULT_RULES)
        self._refresh()
