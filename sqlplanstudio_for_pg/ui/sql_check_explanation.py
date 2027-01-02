"""One-item explanation worker and SQL-location viewer."""

from .i18n import tr, action as ui_action

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QDialog, QLabel, QPlainTextEdit, QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout

from common.ai_text import AITextError
from common.ai_dispatch import ai_target
from common.ui_ai_worker import AIRequestWorker
from common.ui_fonts import set_font_role
from .icons import DialogFooter
from ..services.sql_check import explain_sql_check
from .plan_input import LineNumberEditor


class SqlCheckExplanationWorker(AIRequestWorker):
    def __init__(self, profile, sql, item, answer, choices, parent=None, *, object_information="", context="", deep=False):
        super().__init__(parent)
        self._profile = profile
        self.sql, self.item, self.answer, self.choices = sql, item, answer, choices
        self.object_information, self.deep = object_information, deep
        self.context = context
        self.model = ai_target(profile, 'deep' if deep else 'fast').model
        self.result = None
        self.error = ""

    def run(self):
        try:
            self.result = explain_sql_check(self._profile, self.sql, self.item, self.answer, self.choices,
                                            object_information=self.object_information, context=self.context, deep=self.deep, **self.request_options)
        except AITextError as error:
            self.error = str(error)
        except Exception:
            self.error = tr('ui.sql_check_explanation.could_not_explain_the_checklist_item_check_the_a_de6cb1cd')
        finally:
            self.finish_request()
            self._profile = None


class SqlCheckExplanationDialog(QDialog):
    def __init__(self, worker, font, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr('ui.sql_check_explanation.explanation_5e3dc547', p0='Deep' if worker.deep else 'Fast', p1=worker.item.get('rule_id', worker.item['id']), p2=worker.item['title']))
        self.resize(1040, 760)
        layout = QVBoxLayout(self)
        heading = QLabel(tr('ui.plan_input.message_9482534b', p0=tr('check.choice.' + worker.result['detail_verdict']), p1=worker.model))
        heading.setTextFormat(Qt.TextFormat.PlainText)
        heading.setStyleSheet("font-weight: bold; padding: 6px 0;")
        layout.addWidget(heading)
        summary = QLabel(worker.result["summary"])
        summary.setTextFormat(Qt.TextFormat.PlainText)
        summary.setWordWrap(True)
        layout.addWidget(summary)
        split = QSplitter(Qt.Orientation.Vertical)
        self.locations = QTreeWidget()
        self.locations.setHeaderLabels([tr('ui.sql_check_explanation.sql_line_bf351dd4'), tr('ui.sql_check_explanation.sql_excerpt_3d271ea6')])
        self.locations.setColumnWidth(0, 100)
        split.addWidget(self.locations)
        self.description = QPlainTextEdit()
        set_font_role(self.description, 'document')
        self.description.setReadOnly(True)
        self.description.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        split.addWidget(self.description)
        self.sql = LineNumberEditor()
        set_font_role(self.sql, 'code')
        self.sql.setReadOnly(True)
        self.sql.setPlainText(worker.sql)
        split.addWidget(self.sql)
        split.setSizes([150, 120, 360])
        layout.addWidget(split, 1)
        for location in worker.result["locations"]:
            start, end = location["start_line"], location["end_line"]
            label = tr('ui.sql_check_explanation.location_unknown_d190c291') if start is None else str(start) if start == end else f"{start}–{end}"
            if location.get("location_status") == "corrected":
                label += tr('ui.sql_check_explanation.corrected_05b0aca0')
            row = QTreeWidgetItem(self.locations, [label,
                                                  location["sql_excerpt"].replace("\n", " ")])
            row.setData(0, Qt.ItemDataRole.UserRole, location)
            row.setToolTip(1, location["sql_excerpt"])
        self.locations.currentItemChanged.connect(self._select_location)
        if self.locations.topLevelItemCount():
            self.locations.setCurrentItem(self.locations.topLevelItem(0))
        else:
            self.description.setPlainText(tr('ui.sql_check_explanation.no_specific_sql_location_was_identified_refer_to_8fa6275b'))
        footer = DialogFooter()
        footer.add_button(ui_action('action.close'), self.reject)
        layout.addWidget(footer)

    def _select_location(self, current, previous):
        if current is None:
            return
        location = current.data(0, Qt.ItemDataRole.UserRole)
        explanation = location["explanation"] or tr('ui.sql_check_explanation.no_additional_explanation_was_provided_b23a36b0')
        if location["start_line"] is None:
            self.description.setPlainText(tr('ui.sql_check_explanation.the_location_could_not_be_confirmed_in_the_sourc_57ba3f0a')
                                          + explanation + tr('ui.sql_check_explanation.ai_excerpt_f9f80176') + location["sql_excerpt"])
            cursor = self.sql.textCursor()
            cursor.clearSelection()
            self.sql.setTextCursor(cursor)
            return
        self.description.setPlainText(explanation)
        document = self.sql.document()
        cursor = QTextCursor(document.findBlockByNumber(location["start_line"] - 1))
        last = document.findBlockByNumber(location["end_line"] - 1)
        cursor.setPosition(last.position() + last.length() - 1, QTextCursor.MoveMode.KeepAnchor)
        self.sql.setTextCursor(cursor)
        self.sql.centerCursor()
