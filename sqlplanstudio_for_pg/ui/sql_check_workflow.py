"""Initial-check method selection, table parsing, and metadata consent."""

from .i18n import tr, action as ui_action
import json
from html import escape

from PySide6.QtCore import QThread, QTimer, Qt
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QInputDialog, QLabel, QLayout,
                             QListWidget, QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

from common.db_objects import parse_object_identifier
from common.ui_ai_progress import show_ai_progress
from common.ai_text import AITextError
from common.ui_theme import themed_style
from common.ui_fonts import font_manager
from .icons import DialogFooter
from ..services.sql_check import normalize_tables
from ..services.sql_tables import SQLTableError, extract_sql_tables
from .object_info import ObjectInfoWorker
from ..services.sql_check_metadata import checker_object
from ..services.sql_check_rule_groups import group_checklist_items
from ..services.sql_check_methods import require_checker_method
from .sql_check_method_selector import SqlCheckMethodSelector
from .sql_check import SqlCheckWorker


class TableExtractionWorker(QThread):
    def __init__(self, sql, parent=None):
        super().__init__(parent)
        self.sql = sql
        self.tables = []
        self.error = ""

    def run(self):
        try:
            self.tables = extract_sql_tables(self.sql)
        except SQLTableError as error:
            self.error = (tr('checker.tables.parser_missing') if error.reason == 'unavailable' else
                          tr('checker.tables.parse_failed', p0=str(error)))
        except Exception:
            self.error = tr('checker.tables.parse_failed', p0='')


class SqlCheckWorkflow(QDialog):
    def __init__(self, profile, db_profile, sql, config, parent=None, *, metadata_only=False):
        super().__init__(parent)
        self.metadata_only = metadata_only
        self.profile, self.db_profile = profile, db_profile
        self.sql, self.config = sql, config
        self.result = None
        self.object_information = ""
        self.metadata_report = {'requested': False, 'detected': 0, 'tables': 0,
                                'columns': 0, 'indexes': 0, 'failed': []}
        self._worker = None
        self._pending = []
        self._documents = []
        self._seen = set()
        self._table = ""
        self._metadata_ready = False
        self._metadata_tables_text = None
        self.setWindowTitle(tr('ui.plan_input.ai_sql_check_0540c9be'))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 14)
        layout.setSpacing(10)
        # Keep the dialog resizable; size it after fonts and styles are resolved.
        layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.message = QLabel(tr('checker.tables.parsing'))
        self.message.setWordWrap(True)
        self.message.setMinimumWidth(600)
        self.message.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self.message)
        self.method_selector = None if metadata_only else SqlCheckMethodSelector(profile, self)
        self.method_notice = QLabel(self)
        self.method_notice.setWordWrap(True)
        self.method_notice.setTextFormat(Qt.TextFormat.PlainText)
        themed_style(self.method_notice, 'QLabel { color: @secondary@; }')
        if self.method_selector is not None:
            layout.addWidget(self.method_selector)
            layout.addWidget(self.method_notice)
            self.method_selector.method_changed.connect(self._method_changed)
        else:
            self.method_notice.hide()
        self.rule_groups = [] if metadata_only else group_checklist_items(config)
        self.rule_buttons = []
        if self.rule_groups:
            group_title = QLabel(tr('checker.rule_groups_title'))
            layout.addWidget(group_title)
            group_row = QHBoxLayout()
            group_row.setSpacing(6)
            group_colors = {'metadata_required': 'warning', 'metadata_helpful': 'accent',
                            'sql_only': 'success_text', 'unclassified': 'secondary'}
            for key, items in self.rule_groups:
                button = QPushButton(f"{tr('checker.rule_group.' + key)} ({len(items)})")
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                button.clicked.connect(lambda _checked=False, group_key=key, group_items=items:
                                       self._show_rule_group(group_key, group_items))
                color = group_colors[key]
                themed_style(button, f'QPushButton {{ background: @panel@; color: @{color}@; '
                              f'border: 1px solid @{color}@; border-radius: 12px; padding: 4px 9px; }} '
                              'QPushButton:hover { background: @selection@; }')
                group_row.addWidget(button)
                self.rule_buttons.append(button)
            group_row.addStretch(1)
            layout.addLayout(group_row)
        self.tables = QPlainTextEdit()
        self.tables.setPlaceholderText(tr('checker.auto_tables'))
        self.tables.setAccessibleName(tr('checker.auto_tables'))
        self.tables.setFixedHeight(100)
        self.tables.hide()
        layout.addWidget(self.tables)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setMaximumWidth(270)
        footer = DialogFooter()
        footer.add_left_widget(self.status, stretch=1)
        self.close_button = footer.add_button(ui_action('action.cancel'), self.reject)
        self.sql_only_button = footer.add_button(tr('ui.sql_check_workflow.check_sql_only_8066d965'), self._check)
        self.allow_button = footer.add_button(tr('ui.sql_check_workflow.allow_and_check_a4b99824'), self._approve)
        self.allow_button.setVisible(db_profile is not None)
        layout.addStretch(1)
        layout.addWidget(footer, 0, Qt.AlignmentFlag.AlignBottom)
        self._tables_inferred = False
        self.tables.setReadOnly(True)
        lines = tr('checker.consent_summary').split('\n')
        self.message.setTextFormat(Qt.TextFormat.RichText)
        self.message.setText('<p style="margin:0 0 10px 0;"><b>' + escape(lines[0])
                             + '</b></p><table cellspacing="0" cellpadding="0">'
                             + ''.join('<tr><td valign="top" style="padding:0 6px 6px 0;">&#8226;</td>'
                                       '<td style="padding-bottom:6px;">' + escape(line) + '</td></tr>'
                                       for line in lines[1:]) + '</table>')
        if db_profile is None:
            self.message.setText(escape(tr('checker.no_db_sql_only')))
        if metadata_only:
            self.setWindowTitle(tr('rewrite.recommend_rewrite'))
            self.message.setTextFormat(Qt.TextFormat.PlainText)
            self.message.setText(tr('rewrite.recommend.metadata_consent') if db_profile is not None
                                 else tr('rewrite.recommend.no_db'))
            self.allow_button.setText(tr('rewrite.recommend.with_metadata'))
            self.sql_only_button.setText(tr('rewrite.recommend.without_metadata'))
        self._method_changed()
        self._prepare_initial_size()

    @property
    def selected_method(self):
        return self.method_selector.selected_method if self.method_selector is not None else None

    def _method_changed(self, *_args):
        if self._worker is None:
            self.status.clear()
        if self.metadata_only:
            message = ''
        elif self.selected_method is None:
            message = tr('checker.method.none_available')
        elif self.selected_method == 'cli':
            message = tr('checker.method.cli_hint')
        else:
            message = tr('checker.method.jev_hint')
        self.method_notice.setText(message)
        self.method_notice.setVisible(bool(message))
        self._set_busy(self._worker is not None)

    def _ensure_check_method(self):
        if self.metadata_only:
            return True
        method = self.selected_method
        if method is None:
            QMessageBox.information(self, self.windowTitle(), tr('checker.method.none_available'))
            return False
        try:
            require_checker_method(self.profile, method)
        except AITextError as error:
            QMessageBox.information(self, self.windowTitle(), str(error))
            return False
        return True

    def _prepare_initial_size(self):
        # FontManager normally applies new-widget roles on the next event-loop
        # turn. Resolve them now, before creating the native window at sizeHint.
        manager = font_manager()
        if manager is not None:
            for widget in (self, *self.findChildren(QWidget)):
                manager.apply_widget(widget)
        self.ensurePolished()
        layout = self.layout()
        layout.invalidate()
        layout.activate()
        preferred = self.sizeHint().expandedTo(self.minimumSizeHint())
        height = max(preferred.height(), layout.totalHeightForWidth(preferred.width()))
        # Do not request the exact native minimum: DPI/font rounding on Windows
        # can otherwise force a taller geometry and emit setGeometry warnings.
        self.resize(preferred.width(), height + max(16, self.fontMetrics().height()))

    def _show_rule_group(self, key, items):
        dialog = QDialog(self)
        dialog.setWindowTitle(tr('checker.rule_group.' + key))
        dialog.resize(540, 420)
        layout = QVBoxLayout(dialog)
        help_text = QLabel(tr('checker.rule_group_help.' + key))
        help_text.setWordWrap(True)
        layout.addWidget(help_text)
        listing = QListWidget()
        listing.addItems(f"{item['id']} · {item['title']}" for item in items)
        layout.addWidget(listing, 1)
        footer = DialogFooter()
        footer.add_button(ui_action('action.close'), dialog.accept)
        layout.addWidget(footer)
        dialog.exec()

    def _approve(self):
        if self._worker is not None:
            return
        if not self._ensure_check_method():
            return
        if self.db_profile is None:
            QMessageBox.information(self, tr('ui.plan_input.ai_sql_check_0540c9be'), tr('ui.sql_check_workflow.no_db_profile_is_selected_cancel_and_select_a_db_b258d332'))
            return
        if self._metadata_ready and self.tables.toPlainText() == self._metadata_tables_text:
            self._check()
            return
        if self._tables_inferred:
            self._allow()
        else:
            self._infer()

    def _set_busy(self, busy):
        for widget in (self.tables, self.allow_button, self.sql_only_button, self.close_button,
                       *self.rule_buttons):
            widget.setEnabled(not busy)
        if self.method_selector is not None:
            self.method_selector.setEnabled(not busy)
        can_check = self.metadata_only or self.method_selector.selected_available
        self.sql_only_button.setEnabled(not busy and can_check)
        self.allow_button.setEnabled(not busy and can_check and self.db_profile is not None)

    def _start(self, worker, stage, description, model=""):
        self._worker = worker
        self._stage = stage
        self._set_busy(True)
        total = 5 if stage in ('infer', 'lookup', 'fetch') or self.metadata_report['requested'] else 3
        step = (1 if stage == 'infer' else 2 if stage in ('lookup', 'fetch')
                else 3 if total == 5 else 1)
        if self.metadata_only:
            total, step = 2, 1 if stage == 'infer' else 2
        progress_text = tr('checker.progress_step', p0=step, p1=total, p2=description)
        self.status.setText(progress_text)
        activity_title = (tr('ai.progress.sql_parsing') if stage == 'infer'
                          else tr('ai.progress.metadata_lookup') if stage in ('lookup', 'fetch')
                          else '')
        progress_dialog = show_ai_progress(worker, progress_text, model=model, parent=self,
                                          activity_title=activity_title)
        if stage == "check":
            steps = ({'jev_call': 3, 'received': 4, 'organizing': 5} if total == 5
                     else {'jev_call': 1, 'received': 2, 'organizing': 3})
            steps['cli_call'] = steps['jev_call']
            steps['local'] = steps['organizing']
            last_step = step
            def update_phase(phase):
                nonlocal last_step
                current_step = steps.get(phase)
                if self._worker is not worker or current_step is None or current_step < last_step:
                    return
                last_step = current_step
                message = tr('checker.progress_step', p0=current_step, p1=total,
                             p2=tr('checker.progress.' + phase))
                self.status.setText(message)
                progress_dialog.set_description(message)
            worker.progress_changed.connect(update_phase)
        worker.finished.connect(self._finished)
        worker.start()

    def _infer(self):
        self._metadata_ready = False
        self.metadata_report['requested'] = True
        self._start(TableExtractionWorker(self.sql, self), "infer", tr('checker.tables.parsing'))

    def _allow(self):
        if self._worker is not None:
            return
        if self.db_profile is None:
            QMessageBox.information(self, tr('ui.plan_input.ai_sql_check_0540c9be'), tr('ui.sql_check_workflow.no_db_profile_is_selected_cancel_and_select_a_db_b258d332'))
            return
        try:
            tables = normalize_tables([line.strip() for line in self.tables.toPlainText().splitlines() if line.strip()])
        except ValueError as error:
            QMessageBox.warning(self, tr('ui.plan_input.ai_sql_check_0540c9be'), str(error))
            return
        if not tables:
            QMessageBox.information(self, tr('ui.plan_input.ai_sql_check_0540c9be'), tr('ui.sql_check_workflow.enter_tables_to_look_up_or_check_sql_only_f582ba75'))
            return
        self._pending, self._documents, self._seen = list(tables), [], set()
        self._metadata_ready = False
        self.metadata_report = {'requested': True, 'detected': len(tables), 'tables': 0,
                                'columns': 0, 'indexes': 0, 'failed': []}
        self._next_table()

    def _next_table(self):
        if not self._pending:
            self.object_information = json.dumps({'tables': self._documents}, ensure_ascii=False, indent=2)
            self._metadata_ready = not self.metadata_report['failed']
            self._metadata_tables_text = self.tables.toPlainText()
            self._check()
            return
        self._table = self._pending.pop(0)
        schema, name = parse_object_identifier(self._table)
        self._start(ObjectInfoWorker(self.db_profile, schema, name, parent=self), "lookup",
                    tr('checker.metadata_progress', p0=self.metadata_report['detected'] - len(self._pending),
                       p1=self.metadata_report['detected'], p2=self._table))

    def _fetch(self, selected):
        if selected.oid in self._seen:
            self._next_table()
            return
        self._start(ObjectInfoWorker(self.db_profile, selected.schema, selected.name, selected, self),
                    "fetch", tr('ui.sql_check_workflow.object_details_4513dcae', p0=selected.display_name))

    def _check(self):
        if self._worker is not None:
            return
        if not self._ensure_check_method():
            return
        # Clicking SQL-only explicitly drops any previous partial metadata.
        if self.sender() is self.sql_only_button:
            self.object_information = ""
            self._metadata_ready = False
            self._metadata_tables_text = None
            self.metadata_report = {'requested': False, 'detected': 0, 'tables': 0,
                                    'columns': 0, 'indexes': 0, 'failed': []}
        if self.metadata_only:
            self.accept()
            return
        self.config.pop('input_context', None)
        self.result = None
        worker = SqlCheckWorker(self.profile, self.sql, self.config, self,
                               object_information=self.object_information, method=self.selected_method)
        self._start(worker, "check",
                    tr('checker.progress.preparing'), worker.model)

    def _finished(self):
        worker, stage = self._worker, self._stage
        worker.wait()
        self._worker = None
        worker.deleteLater()
        self._set_busy(False)
        if getattr(worker, 'cancelled', False):
            self.status.setText(tr('ai.request.cancelled'))
            return
        if worker.error:
            if stage == 'infer':
                # No AI fallback: permit an explicit table list or SQL-only check.
                self._tables_inferred = True
                self.tables.setReadOnly(False)
                self.tables.setPlaceholderText(tr('checker.tables.manual'))
                self.tables.show()
                self.message.setTextFormat(Qt.TextFormat.PlainText)
                self.message.setText(tr('checker.tables.manual'))
            if stage in ('lookup', 'fetch'):
                self.metadata_report['failed'].append(self._table)
                self.status.setText(tr('checker.metadata_lookup_failed', p0=self._table))
                self._next_table()
                return
            self.status.setText(worker.error)
            QMessageBox.warning(self, self.windowTitle(), worker.error)
            return
        if stage == "infer":
            self.metadata_report['detected'] = len(worker.tables)
            self._tables_inferred = True
            self.tables.show()
            self.tables.setPlainText("\n".join(worker.tables))
            self.message.setText(tr('ui.sql_check_workflow.these_tables_are_used_by_the_sql_object_informat_bb33026e'))
            self.status.setText(tr('ui.sql_check_workflow.unique_tables_db_febd26aa', p0=len(worker.tables), p1=self.db_profile.name if self.db_profile else tr('ui.sql_check_workflow.none_selected_f9e611a1')))
            if worker.tables:
                self._allow()
            else:
                self._check()
        elif stage == "lookup":
            objects = [obj for obj in worker.objects if obj.kind in ("r", "p", "v", "m", "f")]
            if not objects:
                self.status.setText(tr('ui.sql_check_workflow.could_not_find_check_the_list_and_db_then_allow__789b4c46', p0=self._table))
                self.metadata_report['failed'].append(self._table)
                self._next_table()
                return
            selected = objects[0]
            if len(objects) > 1:
                labels = [obj.display_name for obj in objects]
                value, accepted = QInputDialog.getItem(self, tr('ui.main_window.select_schema_1a0f2f0e'), tr('ui.sql_check_workflow.select_the_schema_for_f9e43d1c', p0=self._table), labels, 0, False)
                if not accepted:
                    self.status.setText(tr('ui.sql_check_workflow.object_lookup_cancelled_allow_it_again_or_check__2dfbc50b'))
                    self.metadata_report['failed'].append(self._table)
                    self._next_table()
                    return
                selected = objects[labels.index(value)]
            self._fetch(selected)
        elif stage == "fetch":
            self._seen.add(worker.info.selected.oid)
            document = checker_object(worker.info)
            self._documents.append(document)
            self.metadata_report['tables'] = len(self._documents)
            self.metadata_report['columns'] += len(document['columns'])
            self.metadata_report['indexes'] += len(document['index_defs'])
            self._next_table()
        else:
            self.result = worker.result
            self.accept()

    def done(self, result):
        if self._worker is None:
            super().done(result)

    def closeEvent(self, event):
        if self._worker is not None:
            event.ignore()
        else:
            super().closeEvent(event)
