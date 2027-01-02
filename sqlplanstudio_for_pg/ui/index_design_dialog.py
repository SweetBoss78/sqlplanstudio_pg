"""Stepwise index proposal UI. Database work is limited to object metadata."""

from .i18n import tr, action as ui_action

from dataclasses import replace

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QRadioButton, QStackedWidget,
    QTabWidget, QVBoxLayout, QWidget,
)

from common.ui_fonts import apply_code_font
from common.ai_dispatch import ai_target
from common.db_objects import parse_object_identifier
from .icons import DialogFooter
from common.ui_native_preview import NativeMarkdownPreview
from common.ui_ai_progress import show_ai_progress
from common.ui_ai_preflight import ensure_ai_request
from common.ui_panels import panel_header
from ..services.index_design import IndexTarget
from ..paths import SETTINGS_PATH
from ..services.auto_tuning.rule_definitions import INDEX
from ..services.auto_tuning.settings import load_tuning_settings
from .index_design_worker import AccessPathWorker, IndexDesignWorker, IndexLookupWorker
from .object_info import object_documents
from .stat_usage_access import access_path_text


TARGET_PAGE, INDEX_PAGE, ACCESS_PAGE, STRATEGY_PAGE, RESULT_PAGE = range(5)


class IndexDesignDialog(QDialog):
    reference_info_requested = Signal(str)

    def __init__(self, ai_profile, db_profile, source, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr('ui.index_design_dialog.ai_index_design_d3f7b99c'))
        self.setModal(True)
        self.resize(1050, 760)
        self.ai_profile, self.db_profile, self.source = ai_profile, db_profile, source
        self.target = None
        self.result = None
        self.existing_indexes = None
        self._object = self._index_table = self.access_paths = None
        self._worker = None
        self._operation = ""
        self._close_pending = False
        self._strategy = "auto"
        self._appended_indexes = set()
        layout = QVBoxLayout(self)
        layout.setSpacing(0)
        header = panel_header()
        header_row = QHBoxLayout(header)
        self.step_label = QLabel()
        header_row.addWidget(self.step_label)
        header_row.addStretch()
        header_row.addWidget(QLabel(tr('ui.index_design_dialog.proposals_only_create_index_is_never_executed_2d986146')))
        layout.addWidget(header)
        self.pages = QStackedWidget()
        layout.addWidget(self.pages, 1)
        self._build_target_page()
        self._build_metadata_page()
        self._build_access_page()
        self._build_strategy_page()
        self._build_result_page()
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        footer = DialogFooter()
        footer.add_left_widget(self.status, stretch=1)
        self.back_button = footer.add_button(ui_action('action.back'), self._back)
        self.next_button = footer.add_button(ui_action('action.next'), self._next)
        self.copy_button = footer.add_button(ui_action('action.copy_sql'), self._copy_sql)
        self.close_button = footer.add_button(ui_action('action.close'), self.reject)
        layout.addWidget(footer)
        self._set_page(0)
        QTimer.singleShot(0, self._infer)

    def _page(self):
        page = QWidget()
        row = QVBoxLayout(page)
        row.setContentsMargins(12, 12, 12, 12)
        self.pages.addWidget(page)
        return row

    def _build_target_page(self):
        row = self._page()
        row.addWidget(QLabel(tr('ui.index_design_dialog.is_this_the_correct_table_if_not_edit_its_name_a_8b1f5c7a')))
        form = QFormLayout()
        self.table_input = QLineEdit()
        self.table_input.setPlaceholderText(tr('ui.index_design_dialog.schema_table_or_schema_table_4bb6845f'))
        self.alias_input = QLineEdit()
        self.alias_input.setPlaceholderText(tr('ui.index_design_dialog.specify_the_alias_if_the_same_table_appears_more_13a76fec'))
        for field in (self.table_input, self.alias_input):
            apply_code_font(field)
        form.addRow(tr('ui.index_design_dialog.target_table_fd8c6fe1'), self.table_input)
        form.addRow(tr('ui.index_design_dialog.sql_alias_a332ac06'), self.alias_input)
        row.addLayout(form)
        self.join_query = QCheckBox(tr('ui.index_design_dialog.a_join_is_involved_in_this_table_access_824406b3'))
        row.addWidget(self.join_query)
        self.evidence = QPlainTextEdit()
        self.evidence.setReadOnly(True)
        row.addWidget(self.evidence, 1)
        note = QLabel(tr('ui.index_design_dialog.sql_and_plan_are_captured_when_the_menu_is_opene_03d754e8'))
        note.setWordWrap(True)
        row.addWidget(note)

    def _build_metadata_page(self):
        row = self._page()
        self.metadata_question = QLabel()
        self.metadata_question.setTextFormat(Qt.TextFormat.PlainText)
        self.metadata_question.setWordWrap(True)
        row.addWidget(self.metadata_question)
        self.lookup_group = QButtonGroup(self)
        self.lookup_yes = QRadioButton(tr('ui.index_design_dialog.yes_read_existing_indexes_from_the_db_and_add_th_9bfbf99e'))
        self.lookup_no = QRadioButton(tr('ui.index_design_dialog.no_propose_indexes_without_querying_the_db_2252cd4c'))
        for button in (self.lookup_yes, self.lookup_no):
            self.lookup_group.addButton(button)
            button.toggled.connect(self._refresh_controls)
            row.addWidget(button)
        self.object_choices = QComboBox()
        apply_code_font(self.object_choices)
        self.object_choices.setAccessibleName(tr('ui.index_design_dialog.select_a_table_and_schema_8ee97334'))
        self.object_choices.hide()
        row.addWidget(self.object_choices)
        self.index_text = QPlainTextEdit()
        self.index_text.setReadOnly(True)
        self.index_text.setPlaceholderText(tr('ui.index_design_dialog.select_yes_to_read_indexes_using_object_search_r_52309cea'))
        row.addWidget(self.index_text, 1)

    def _build_access_page(self):
        row = self._page()
        question = QLabel(tr('ui.index_design_dialog.access_question'))
        question.setWordWrap(True)
        row.addWidget(question)
        self.access_group = QButtonGroup(self)
        self.access_yes = QRadioButton(tr('ui.index_design_dialog.access_yes'))
        self.access_no = QRadioButton(tr('ui.index_design_dialog.access_no'))
        for button in (self.access_yes, self.access_no):
            self.access_group.addButton(button)
            button.toggled.connect(self._refresh_controls)
            row.addWidget(button)
        self.access_text = QPlainTextEdit()
        self.access_text.setReadOnly(True)
        self.access_text.setPlaceholderText(tr('ui.index_design_dialog.access_placeholder'))
        row.addWidget(self.access_text, 1)

    @staticmethod
    def _clear_choice(group):
        group.setExclusive(False)
        for button in group.buttons():
            button.setChecked(False)
        group.setExclusive(True)

    def _build_strategy_page(self):
        row = self._page()
        question = QLabel(tr('ui.index_design_dialog.should_index_design_target_this_table_as_the_inn_78534ee6'))
        question.setWordWrap(True)
        row.addWidget(question)
        self.strategies = {}
        self.strategy_group = QButtonGroup(self)
        for value, label in (
            ("nl", tr('ui.index_design_dialog.yes_nl_driven_access_using_keys_from_the_outer_t_5d776f6d')),
            ("hash", tr('ui.index_design_dialog.no_filter_and_reduce_input_before_a_hash_join_33093eaa')),
            ("auto", tr('ui.index_design_dialog.not_sure_let_the_ai_decide_using_sql_and_the_pla_6f47e6b5')),
        ):
            button = QRadioButton(label)
            self.strategy_group.addButton(button)
            self.strategies[value] = button
            row.addWidget(button)
        self.strategies["auto"].setChecked(True)
        explanation = QLabel(tr('ui.index_design_dialog.choosing_hash_join_does_not_mean_creating_a_hash_46838c27'))
        explanation.setWordWrap(True)
        row.addWidget(explanation)
        row.addStretch()

    def _build_result_page(self):
        row = self._page()
        self.result_tabs = QTabWidget()
        self.sql_output = QPlainTextEdit()
        self.sql_output.setReadOnly(True)
        self.sql_output.setPlaceholderText(tr('ui.index_design_dialog.proposed_create_index_statements_appear_here_whe_689f8246'))
        self.preview = NativeMarkdownPreview()
        self.result_tabs.addTab(self.sql_output, tr('ui.index_design_dialog.create_index_4dfe073e'))
        self.result_tabs.addTab(self.preview, tr('common.markdown_preview.native_preview'))
        row.addWidget(self.result_tabs, 1)

    def is_busy(self):
        return self._worker is not None

    def _set_page(self, page):
        self.pages.setCurrentIndex(page)
        self.step_label.setText((tr('ui.index_design_dialog.1_confirm_target_table_33106ce8'), tr('ui.index_design_dialog.2_existing_index_permission_9b08ab7c'), tr('ui.index_design_dialog.3_access_path'), tr('ui.index_design_dialog.3_join_strategy_3b5fdad6'), tr('ui.index_design_dialog.4_index_proposal_c77f463e'))[page])
        self._refresh_controls()

    def _refresh_controls(self):
        if not hasattr(self, "next_button"):
            return
        busy = self.is_busy() or self._close_pending
        page = self.pages.currentIndex()
        self.pages.setEnabled(not busy)
        self.back_button.setEnabled(not busy and page > 0)
        self.next_button.setVisible(page != RESULT_PAGE or self.result is None)
        self.next_button.setEnabled(not busy)
        label = tr('ui.index_design_dialog.confirm_table_16cae195') if page == TARGET_PAGE else ui_action('action.next')
        if page == INDEX_PAGE and self.lookup_yes.isChecked() and self.existing_indexes is None:
            label = tr('ui.index_design_dialog.look_up_selected_table_7a14b66a') if self.object_choices.isVisible() else tr('ui.index_design_dialog.read_indexes_8f97ac94')
        elif page == ACCESS_PAGE and self.access_yes.isChecked():
            label = tr('ui.index_design_dialog.access_read') if self.access_paths is None else tr('ui.index_design_dialog.access_pass') if self.access_paths else label
        elif page >= STRATEGY_PAGE:
            label = tr('ui.index_design_dialog.request_design_106572cc') if page == STRATEGY_PAGE else tr('ui.index_design_dialog.redesign_d4de7d96')
        self.next_button.setText(label)
        self.copy_button.setVisible(page == RESULT_PAGE and self.result is not None)
        self.copy_button.setEnabled(not busy and self.result is not None and bool(self.result.sql))
        self.close_button.setEnabled(not self._close_pending)

    def _start_worker(self, worker, operation):
        self._worker, self._operation = worker, operation
        descriptions = {
            "infer": (tr('ui.index_design_dialog.ai_index_design_identify_target_table_6d08e04a'), ai_target(self.ai_profile, 'fast').model),
            "design": (tr('ui.index_design_dialog.ai_index_design_prepare_proposal_beabdf75'), ai_target(self.ai_profile, 'deep').model),
            "metadata": (tr('ui.index_design_dialog.ai_index_design_read_existing_indexes_a368e1d7'), ""),
            "access": (tr('ui.index_design_dialog.access_reading'), ""),
        }
        description, model = descriptions[operation]
        show_ai_progress(worker, description, model=model, parent=self,
                         cancel_callback=getattr(worker, 'request_cancel', None))
        worker.finished.connect(self._finished)
        self._refresh_controls()
        worker.start()

    def _infer(self):
        if self._close_pending or self.is_busy() or not self.isVisible():
            return
        if not ensure_ai_request(self.ai_profile, 'fast', self):
            return
        self.status.setText(tr('ui.index_design_dialog.identifying_target_table_fast_model_01642c7f', p0=ai_target(self.ai_profile, 'fast').model))
        self._start_worker(IndexDesignWorker(self.ai_profile, self.source, self), "infer")

    def _confirm_target(self):
        table, alias = self.table_input.text().strip(), self.alias_input.text().strip()
        try:
            parse_object_identifier(table)
        except ValueError as error:
            self.status.setText(str(error))
            self.table_input.setFocus()
            return False
        previous = self.target
        changed = previous is None or (table, alias) != (previous.table, previous.alias)
        self.target = IndexTarget(
            table, alias, () if changed else previous.sql_lines, () if changed else previous.plan_lines,
            self.join_query.isChecked(), tr('ui.index_design_dialog.match_the_user_specified_table_and_alias_against_24f89645') if changed else previous.reason,
        )
        if changed:
            self.existing_indexes = None
            self._object = self._index_table = self.access_paths = None
            self.index_text.clear()
            self.access_text.clear()
            self.object_choices.clear()
            self.object_choices.hide()
            self._clear_choice(self.lookup_group)
            self._clear_choice(self.access_group)
        db_name = self.db_profile.name if self.db_profile is not None else tr('ui.index_design_dialog.none_selected_select_a_db_profile_before_choosin_64f661b4')
        self.metadata_question.setText(tr('ui.index_design_dialog.target_alias_allow_reading_the_existing_indexes__cc15e2aa', p0=table, p1=alias or '—', p2=db_name))
        return True

    def _next(self):
        if self.is_busy():
            return
        page = self.pages.currentIndex()
        if page == TARGET_PAGE:
            if self._confirm_target():
                self.status.clear()
                self._set_page(INDEX_PAGE)
        elif page == INDEX_PAGE:
            if not self.lookup_yes.isChecked() and not self.lookup_no.isChecked():
                self.status.setText(tr('ui.index_design_dialog.choose_yes_or_no_for_db_lookup_00e6b600'))
            elif self.lookup_yes.isChecked() and self.existing_indexes is None:
                self._lookup_indexes()
            elif self.lookup_yes.isChecked():
                self.status.clear()
                self._set_page(ACCESS_PAGE)
            else:
                self._after_lookups()
        elif page == ACCESS_PAGE:
            if not self.access_yes.isChecked() and not self.access_no.isChecked():
                self.status.setText(tr('ui.index_design_dialog.access_choose'))
            elif self.access_yes.isChecked() and self.access_paths is None:
                self.status.setText(tr('ui.index_design_dialog.access_reading'))
                self._start_worker(AccessPathWorker(self.db_profile, self._object, self), "access")
            else:
                self._after_lookups()
        elif page == STRATEGY_PAGE:
            self._design(next(key for key, button in self.strategies.items() if button.isChecked()))
        else:
            self._design(self._strategy)

    def _after_lookups(self):
        if self.target.join_query:
            self.status.clear()
            self._set_page(STRATEGY_PAGE)
        else:
            self._design("auto")

    def _back(self):
        page = self.pages.currentIndex()
        self.status.clear()
        if page == RESULT_PAGE and self.target.join_query:
            self._set_page(STRATEGY_PAGE)
        elif page >= STRATEGY_PAGE:
            self._set_page(ACCESS_PAGE if self.lookup_yes.isChecked() else INDEX_PAGE)
        else:
            self._set_page(max(TARGET_PAGE, page - 1))

    def _lookup_indexes(self):
        if self.db_profile is None:
            self.status.setText(tr('ui.index_design_dialog.no_db_profile_is_selected_choose_no_or_close_thi_74cad978'))
            return
        schema, name = parse_object_identifier(self.target.table)
        selected = self.object_choices.currentData() if self.object_choices.isVisible() else None
        self.status.setText(tr('ui.index_design_dialog.reading_existing_indexes_read_only_object_search_04e0beaf'))
        self._start_worker(IndexLookupWorker(self.db_profile, schema, name, selected, self, section_names=("Index",)), "metadata")

    def _design(self, strategy):
        if not ensure_ai_request(self.ai_profile, 'deep', self):
            return
        self._strategy = strategy
        self.result = None
        self.sql_output.clear()
        self.result_tabs.setCurrentIndex(0)
        self._set_page(RESULT_PAGE)
        self.status.setText(tr('ui.index_design_dialog.preparing_index_proposal_deep_model_f9e8de7d', p0=ai_target(self.ai_profile, 'deep').model))
        looked_up = self.lookup_yes.isChecked()
        indexes = self.existing_indexes if looked_up else None
        rules = tuple(rule for rule in load_tuning_settings(SETTINGS_PATH).rules if rule.enabled and rule.group == INDEX)
        self._start_worker(IndexDesignWorker(self.ai_profile, self.source, self, target=self.target, indexes=indexes, strategy=strategy,
                                             index_table=self._index_table if looked_up else None, rules=rules,
                                             access_paths=self.access_paths if looked_up and self.access_yes.isChecked() else None), "design")

    def _finished(self):
        worker = self._worker
        worker.wait()
        operation = self._operation
        self._worker = None
        worker.deleteLater()
        if self._close_pending:
            super().done(QDialog.DialogCode.Rejected)
            return
        if getattr(worker, 'cancelled', False):
            self.status.clear()
            self._refresh_controls()
            return
        if worker.error:
            self.status.setText(worker.error + (tr('ui.index_design_dialog.you_can_enter_the_table_manually_to_continue_b17c1fb6') if operation == "infer" else " " + tr('ui.index_design_dialog.access_failed') if operation == "access" else ""))
            self._refresh_controls()
            return
        if operation == "infer":
            self.target = worker.result
            self.table_input.setText(self.target.table)
            self.alias_input.setText(self.target.alias)
            self.join_query.setChecked(self.target.join_query)
            self.evidence.setPlainText(
                self.target.reason + "\n\nSQL Line: " + ", ".join(map(str, self.target.sql_lines))
                + "\nPlan Line: " + ", ".join(map(str, self.target.plan_lines))
                + "\n\n" + "\n".join(
                    f"{label} Line {number}: {text.splitlines()[number - 1]}"
                    for label, text, numbers in (
                        ("SQL", self.source.sql, self.target.sql_lines),
                        ("Plan", self.source.plan, self.target.plan_lines),
                    ) for number in numbers[:20]
                )
            )
            self.status.setText(tr('ui.index_design_dialog.review_the_inferred_table_if_incorrect_or_empty__37d789eb'))
        elif operation == "metadata":
            self._metadata_finished(worker)
        elif operation == "access":
            self.access_paths = access_path_text(worker.result)
            self.access_text.setPlainText(self.access_paths)
            self.status.setText(tr('ui.index_design_dialog.access_ready' if self.access_paths else 'ui.index_design_dialog.access_empty'))
        else:
            self.result = worker.result
            self.sql_output.setPlainText(self.result.sql or tr('ui.index_design_dialog.no_new_index_proposed_see_html_preview_for_the_r_05c7cecc'))
            self.preview.set_markdown(self.result.markdown(self.target))
            self.status.setText(tr('ui.index_design_dialog.proposal_ready_create_index_statements_can_be_vi_3b60a3d2'))
        self._refresh_controls()

    def _metadata_finished(self, worker):
        if worker.info is not None:
            self.target = replace(self.target, table=worker.info.table_name)
            self._object, self._index_table = worker.info.selected, worker.table
            self.table_input.setText(self.target.table)
            text, _markdown = object_documents(worker.info)
            self.existing_indexes = tr('ui.index_design_dialog.target_table_e6d44e25', p0=worker.info.table_name) + text
            self.index_text.setPlainText(self.existing_indexes)
            if self.existing_indexes not in self._appended_indexes:
                self.reference_info_requested.emit(self.existing_indexes)
                self._appended_indexes.add(self.existing_indexes)
            self.status.setText(tr('ui.index_design_dialog.added_existing_index_information_to_report_refer_7e165beb'))
            return
        objects = [item for item in worker.objects if item.kind in ("r", "p", "m")]
        if not objects:
            self.status.setText(tr('ui.index_design_dialog.the_target_table_was_not_found_edit_the_target_o_1211d626'))
        elif len(objects) == 1:
            selected = objects[0]
            self._start_worker(IndexLookupWorker(self.db_profile, selected.schema, selected.name, selected, self, section_names=("Index",)), "metadata")
        else:
            self.object_choices.clear()
            for obj in objects:
                self.object_choices.addItem(obj.display_name, obj)
            self.object_choices.show()
            self.status.setText(tr('ui.index_design_dialog.multiple_tables_have_this_name_select_a_schema_b_5236e26c'))

    def _copy_sql(self):
        if self.result is not None and self.result.sql:
            QApplication.clipboard().setText(self.result.sql)
            self.status.setText(tr('ui.index_design_dialog.copied_the_proposed_create_index_statements_noth_e2bb057e'))

    def done(self, result):
        if self.is_busy():
            self._close_pending = True
            if self._operation == "access":
                self._worker.request_cancel()
            self.status.setText(tr('ui.index_design_dialog.this_dialog_will_close_after_the_current_request_d2c78fde'))
            self._refresh_controls()
            return
        super().done(result)
