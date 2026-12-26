"""User-editable SQL checklist items."""

from .i18n import tr, action as ui_action

import json

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog, QLabel, QMessageBox, QVBoxLayout

from .icons import DialogFooter
from ..services.sql_checklist import (ChecklistError, load_checklist_text,
                                    parse_checklist, save_checklist)
from .checklist_table import QuestionChecklistTableView


class ChecklistEditor(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.setWindowTitle(tr('ui.checklist_editor.sql_check_list_c6861945'))
        self.resize(1250, 850)
        self._original = load_checklist_text()
        layout = QVBoxLayout(self)
        label = QLabel(tr('ui.checklist_editor.edit_checklist_items_and_click_save_disable_auto_e89f263d'))
        label.setWordWrap(True)
        layout.addWidget(label)
        self._data = parse_checklist(self._original)
        self.table_view = QuestionChecklistTableView()
        self._baseline = self._serialize_questions()
        self.table_view.set_data(self._data)
        layout.addWidget(self.table_view, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        footer = DialogFooter()
        footer.add_left_widget(self.status, stretch=1)
        footer.add_button(ui_action('action.save'), self._save, default=True)
        footer.add_button(ui_action('action.close'), self.reject)
        layout.addWidget(footer)
        self.table_view.changed.connect(self._questions_changed)

    def _serialize_questions(self):
        return json.dumps(self._data, ensure_ascii=False, indent=2) + '\n'

    def _questions_changed(self, data):
        self._data = data
        self.status.setText(tr('ui.checklist_editor.checklist_items_changed_click_save_to_keep_your__59c4c146'))

    def _save(self):
        self.table_view.finish_editing()
        serialized = self._serialize_questions()
        text = serialized if serialized != self._baseline else self._original
        try:
            save_checklist(text, original=self._original)
        except ChecklistError as error:
            QMessageBox.warning(self, "SQL Check List", str(error))
            return False
        self._original = text
        self._baseline = self._serialize_questions()
        self.status.setText(tr('ui.checklist_editor.checklist_saved_c07f4fcd'))
        return True

    def reject(self):
        self.table_view.finish_editing()
        if self._serialize_questions() != self._baseline:
            answer = QMessageBox.question(
                self, "SQL Check List", tr('ui.checklist_editor.save_the_checklist_changes_4479c62d'),
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer == QMessageBox.StandardButton.Cancel:
                return
            if answer == QMessageBox.StandardButton.Save and not self._save():
                return
        super().reject()
