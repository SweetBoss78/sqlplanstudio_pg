"""입력 화면과 분석 상태·실행계획 결과를 연결하는 기본 창."""

from common.i18n import msg
from .i18n import catalog, tr, action as ui_action

from pathlib import Path
from ..paths import DATA_DIRECTORY, SETTINGS_PATH
from ..product import PRODUCT_TITLE

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QMainWindow, QMessageBox, QSizePolicy, QTabWidget, QToolButton, QVBoxLayout, QWidget,
)

from common.ai_dispatch import ai_mode_labels
from common.db_profiles import ProfileCatalog, ProfileStore, ProfileStoreError
from common.ui_ai_progress import show_ai_progress
from common.ui_ai_preflight import ensure_ai_request
from common.ai_rewrite_prompts import RewritePrompt
from common.ai_profiles import AIProfileCatalog, AIProfileStore, AIProfileStoreError
from common.db_explain import build_explain_sql,explain_execution_options
from common.db_query import build_query_sql, split_explain_sql
from common.db_objects import OBJECT_TYPES, parse_object_identifier
from ..controller import AnalysisController, AnalysisState
from ..models import AnalysisInput
from ..services.cause_review import serialize_parsed_plan
from ..services.report_causes import build_degradation_causes
from ..services.sample_queries import SampleQueryError
from ..services.sql_error_location import locate_error
from ..services.report_load import ReportLoadError, load_report
from ..services.report_location import report_folder
from ..services.sql_rewrite import FULL_STATEMENT_REWRITES, SqlRewriteSource
from .sql_rewrite_scope import is_full_statement, source_scope
from ..services.index_design import IndexDesignSource
from .plan_input import PlanInput
from .plan_result import PlanResult
from .theme import create_theme_button
from common.ui_fonts import enable_fonts
from common.ui_font_settings import FontSettingsDialog
from .code_font_zoom import CodeFontZoom
from .language import create_language_button
from .i18n import enable_i18n
from common.ui_theme import enable_themes, themed_style, on_theme_changed, theme_color
from common.ui_icons import svg_icon
from common.ui_panels import header_separator
from .db_connections import DBConnectionsDialog
from .search_path import SearchPathCombo
from .ai_profiles import AIProfilesDialog
from .checklist_viewer import ChecklistViewer
from .icons import icon, ICON_DIR
from ..services.sql_checklist import ChecklistError, load_checklist_config
from .sql_check import SqlCheckDialog
from .sql_check_workflow import SqlCheckWorkflow
from .explain_worker import ExplainWorker, sql_value_error
from .execution_monitor import ExecutionMonitorDialog
from .execution_history import ExecutionHistoryDialog
from .snapshot_confirm import SnapshotConfirmDialog
from .sql_toolbar_style import emphasize_settings_text, dialog_button_style
from .sql_rewrite_worker import SqlRewriteWorker
from .sql_rewrite_dialog import SqlRewriteDialog
from .object_info import ObjectInfoWorker
from .table_analysis import TableAnalysisDialog
from .help_menu import create_help_button
from .index_design_dialog import IndexDesignDialog
from .report import ReportPanel
from .workspace_header import SnapshotSummaryBar,WorkspaceHeader
from .workspace_settings import create_workspace_settings
from .report_ai_write import ReportAIWriter
from .sql_cursor_status import SqlCursorPositionLabel


class MainWindow(QMainWindow):
    connection_profile_changed = Signal(object)
    ai_profile_changed = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        enable_i18n()
        self.font_manager = enable_fonts(SETTINGS_PATH, locale=catalog.locale)
        self.theme_manager = enable_themes(SETTINGS_PATH, style_extensions=(dialog_button_style,))
        self.setWindowTitle(tr('ui.main_window.sqlplanstudio_for_pg_10f18bd8', product_title=PRODUCT_TITLE))
        self.resize(1440, 900)
        self.controller = AnalysisController(self)
        self.controller.worker_started.connect(self._show_index_coverage_progress)
        self._closing = False
        self._execution_worker = None
        self._execution_source = None
        self._execution_monitor = None
        self._analyze_after_execute = False
        from .execution_options import load_execution_options
        self._execution_options = load_execution_options()
        self._object_worker = None
        self._sql_rewrite_worker: SqlRewriteWorker | None = None
        self._sql_check_dialog: SqlCheckWorkflow | SqlCheckDialog | None = None
        self._checker_result_dialog: SqlCheckDialog | None = None
        self._ai_sql_scopes = {}
        self._index_design_dialog: IndexDesignDialog | None = None
        self._auto_tuning_dialog = None
        self._result_comparison_dialog = None
        self._object_windows: list[TableAnalysisDialog] = []
        self._object_list_dialog=None
        self._stat_usage_dialog = None
        self._execution_timer = QTimer(self)
        self._execution_timer.setInterval(400)
        self._execution_timer.timeout.connect(self._animate_execution_status)
        self._execution_dots = 0
        self._execution_message = ""
        self.connection_store = ProfileStore(DATA_DIRECTORY / "db_connections.json")
        self.connection_catalog = ProfileCatalog()
        self.ai_profile_store = AIProfileStore(DATA_DIRECTORY / "ai_profiles.json")
        self.ai_profile_catalog = AIProfileCatalog()
        central = QWidget(self)
        central.setObjectName("workspace")
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_top_bar())
        body = QWidget(central)
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(10, 8, 12, 8)
        body_layout.setSpacing(0)
        self.tabs = QTabWidget(central)
        self.tabs.setObjectName("mainNavigation")
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setDrawBase(False)
        self.tabs.tabBar().setExpanding(False)
        self.input_page = PlanInput()
        self.reset_button = self.input_page.clear_button
        self.reset_button.clicked.connect(self._clear)
        self.plan_results = PlanResult(self.input_page.plan_editor)
        self.input_page.set_object_controls(self.plan_results.object_controls)
        self.input_page.set_result_panel(
            self.plan_results, self.plan_results.info_label, self.plan_results.header_controls,
            self.plan_results.top_controls,
        )
        self.result_page = ReportPanel(self.input_page.sql_editor.font())
        self.result_page.object_lookup_requested.connect(self._lookup_object_name)
        self.result_page.snapshot_summaries_changed.connect(self.snapshot_summary.set_summaries)
        self.snapshot_summary.set_summaries(self.result_page.snapshot_summaries())
        self._report_writer = ReportAIWriter(self.result_page, self)
        self._report_writer.busy_changed.connect(self._update_execution_controls)
        self.tabs.addTab(self.input_page, tr('ui.main_window.sql_execution_plan_bda6e51f'))
        self.tabs.addTab(self.result_page, tr('ui.main_window.report_dbde1e19'))
        self.tabs.tabBar().hide()
        self.tabs.currentChanged.connect(self._update_navigation)
        self._update_navigation(self.tabs.currentIndex())
        body_layout.addWidget(self.tabs, 1)
        layout.addWidget(body, 1)
        self.setCentralWidget(central)
        self.connection_label = QLabel()
        self.connection_label.setTextFormat(Qt.TextFormat.PlainText)
        self.processing_status = QLabel()
        self.processing_status.setTextFormat(Qt.TextFormat.PlainText)
        self.processing_status.setWordWrap(False)
        self.processing_status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.statusBar().addPermanentWidget(self.processing_status, 1)
        self.sql_position_label = SqlCursorPositionLabel(self.input_page.sql_editor)
        self.statusBar().addPermanentWidget(self.sql_position_label)
        self.statusBar().addPermanentWidget(QLabel('·'))
        self.statusBar().addPermanentWidget(self.connection_label)
        # 후속 단계에서도 기존 입력 위젯 이름으로 접근할 수 있다.
        self.sql_editor = self.input_page.sql_editor
        self.sql_editor.textChanged.connect(self._refresh_checker_scope)
        self.plan_editor = self.input_page.plan_editor
        self.plan_editor.snapshot_registration_enabled = True
        self.plan_editor.snapshot_registration_requested.connect(self._register_current_plan_snapshot)
        for editor in (self.sql_editor,self.plan_editor):
            editor.stat_usage_enabled=True
            editor.stat_usage_requested.connect(self._show_stat_usage)
            editor.index_list_requested.connect(self._show_index_list)
        self.analyze_button = self.input_page.analyze_button

        self.input_page.input_changed.connect(self.controller.invalidate)
        self.input_page.analyze_requested.connect(self._parse_plan)
        self.input_page.db_analyze_requested.connect(lambda: self._execute_plan(analyze=True))
        self.input_page.sql_settings_requested.connect(self._show_sql_execution_settings)
        self.input_page.set_execution_options_state(self._execution_options)
        self.input_page.db_plan_requested.connect(lambda: self._execute_plan(analyze=False))
        self.input_page.db_generic_plan_requested.connect(lambda:self._execute_plan(analyze=False,generic_plan=True))
        self.input_page.db_execute_requested.connect(self._execute_query)
        self.input_page.execute_analyze_requested.connect(self._execute_then_analyze)
        self.input_page.execution_cancel_requested.connect(self._cancel_execution)
        self.input_page.execution_monitor_requested.connect(self._open_execution_monitor)
        self.plan_results.object_search_button.clicked.connect(self._lookup_object)
        self.plan_results.object_list_button.clicked.connect(self._show_object_list)
        self.plan_results.object_input.returnPressed.connect(self._lookup_object)
        self.sql_editor.word_double_clicked.connect(self.plan_results.object_input.setText)
        self.plan_editor.word_double_clicked.connect(self.plan_results.object_input.setText)
        for editor in (self.sql_editor, self.plan_editor):
            editor.word_double_clicked.connect(self._queue_shared_word_highlight)
            editor.cursorPositionChanged.connect(self._clear_shared_word_highlights)
            editor.selectionChanged.connect(self._clear_shared_word_highlights)
            editor.textChanged.connect(self._clear_shared_word_highlights)
        self.sql_editor.rewrite_requested.connect(self._rewrite_sql)
        self.sql_editor.sql_check_enabled = True
        self.sql_editor.sql_check_requested.connect(self._check_sql)
        self.sql_editor.auto_tuning_enabled = True
        self.sql_editor.auto_tuning_requested.connect(self._auto_tune_sql)
        for origin, editor in (("sql", self.sql_editor), ("plan", self.plan_editor)):
            editor.index_design_enabled = True
            editor.index_design_requested.connect(lambda selected=origin: self._design_index(selected))
        self.plan_editor.line_double_clicked.connect(self._locate_plan_object)
        self.plan_results.operation_double_clicked.connect(self._locate_plan_object)
        self._plan_find_operation = None
        self.input_page.find_button.clicked.connect(self._find_next_sql)
        self.input_page.find_input.returnPressed.connect(self._find_next_sql)
        self.input_page.find_input.textEdited.connect(self._use_text_find)
        self.input_page.today_history.snapshot_requested.connect(self._set_report_snapshot)
        self.input_page.today_history.preview_requested.connect(self._preview_history_record)
        self.input_page.today_history.shutdown_ready.connect(self.close)
        self.result_page.before.set_to_sql_requested.connect(self._copy_report_to_sql)
        self.result_page.after.set_to_sql_requested.connect(self._copy_report_to_sql)
        self.result_page.load_report_requested.connect(self._load_report)
        self.result_page.result_comparison_requested.connect(self._compare_results)
        self.input_page.sample_requested.connect(self._load_sample)
        self._code_font_zoom = CodeFontZoom(self.font_manager, (
            self.sql_editor, self.plan_editor, self.plan_results.tree, self.plan_results.top_table,
        ), self._show_status_message, self)
        self.controller.changed.connect(self._render_state)
        self.controller.shutdown_ready.connect(self.close)
        self._render_state()
        self._load_connections()
        self._load_ai_profiles()

    def _build_top_bar(self) -> QWidget:
        navigation=self._build_navigation_tabs()
        bar = QWidget()
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(4)
        self.db_button = QToolButton()
        self.db_button.setObjectName("railButton")
        self.db_button.setIcon(icon('database'))
        self.db_button.setIconSize(QSize(23, 23))
        self.db_button.setMinimumSize(38, 38)
        self.db_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.db_button.setText(tr('ui.main_window.no_db_selected_615383c9'))
        self.db_button.setAccessibleName(tr('ui.main_window.postgresql_connection_profiles_f87d3a0c'))
        self.db_button.clicked.connect(self._manage_connections)
        on_theme_changed(self.db_button, self._refresh_db_button_color)
        layout.addWidget(self.db_button)
        self.search_path_combo = SearchPathCombo(bar)
        self.search_path_combo.loading_changed.connect(self._search_path_loading_changed)
        layout.addWidget(self.search_path_combo)
        layout.addWidget(header_separator())
        self.ai_button = QToolButton()
        self.ai_button.setObjectName("railButton")
        self.ai_button.setIcon(icon('sparkles'))
        self.ai_button.setIconSize(QSize(23, 23))
        self.ai_button.setToolTip(tr('ui.main_window.ai_api_profiles_db2163d9'))
        self.ai_button.setMinimumSize(38, 38)
        self.ai_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.ai_button.setText(tr('ui.main_window.no_ai_selected_ce211c13'))
        self.ai_button.setAccessibleName(tr('ui.main_window.ai_api_profiles_db2163d9'))
        self.ai_button.clicked.connect(self._manage_ai_profiles)
        self.checklist_button = QToolButton()
        self.checklist_button.setObjectName('railButton')
        self.checklist_button.setIcon(icon('list-check'))
        self.checklist_button.setIconSize(QSize(23, 23))
        self.checklist_button.setFixedSize(38, 38)
        self.checklist_button.setToolTip(tr('ui.main_window.sql_check_list_edit_checklist_items_f01e6732'))
        self.checklist_button.setAccessibleName(tr('ui.main_window.sql_check_list_edit_checklist_items_f01e6732'))
        self.checklist_button.clicked.connect(self._show_checklist)
        self.language_button = create_language_button(bar, self._show_status_message)
        self.theme_button = create_theme_button(bar, self._show_status_message)
        self.font_button = QToolButton()
        self.font_button.setObjectName('railButton')
        self.font_button.setText('Aa')
        self.font_button.setFixedSize(38, 38)
        self.font_button.setToolTip(tr('fonts.title'))
        self.font_button.setAccessibleName(tr('fonts.title'))
        self.font_button.clicked.connect(self._configure_fonts)
        self.help_button = create_help_button(bar, self._show_status_message)
        emphasize_settings_text(self.ai_button, self.checklist_button, self.language_button,
                                self.theme_button, self.font_button, self.help_button)
        layout.addWidget(self.ai_button)
        self.settings_button=create_workspace_settings(bar,checklist=self.checklist_button,
            language=self.language_button,theme=self.theme_button,fonts=self.font_button,help_button=self.help_button)
        emphasize_settings_text(self.settings_button)
        layout.addWidget(self.settings_button)
        self.snapshot_summary=SnapshotSummaryBar()
        return WorkspaceHeader(navigation,bar,self.snapshot_summary)

    def _show_execution_history(self):
        dialog = ExecutionHistoryDialog(self)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def _configure_fonts(self):
        dialog = FontSettingsDialog(self.font_manager, self)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def _show_checklist(self):
        try:
            dialog = ChecklistViewer(self)
        except ChecklistError as error:
            QMessageBox.warning(self, tr('ui.checklist_editor.sql_check_list_c6861945'), str(error))
            return
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def _check_sql(self):
        if self._checker_result_dialog is not None:
            self._checker_result_dialog.show()
            self._checker_result_dialog.raise_()
            self._checker_result_dialog.activateWindow()
            return
        if self._closing or self._index_design_dialog is not None or any(worker is not None for worker in (
            self._execution_worker, self._object_worker,             self._sql_rewrite_worker, self._sql_check_dialog,
        )):
            return
        profile = self.selected_ai_profile
        cursor = self.sql_editor.textCursor()
        try:
            source = SqlRewriteSource.capture_statement(
                self.sql_editor.toPlainText(), cursor.selectionStart(), cursor.selectionEnd(), cursor.position())
        except (ValueError, UnicodeError):
            QMessageBox.information(self, tr('ui.plan_input.ai_sql_check_0540c9be'), tr('rewrite.single_statement'))
            return
        sql = source.full_sql
        if not sql.strip():
            return
        try:
            config = load_checklist_config()
        except ChecklistError as error:
            QMessageBox.warning(self, tr('ui.plan_input.ai_sql_check_0540c9be'), str(error))
            return
        workflow = SqlCheckWorkflow(profile, self.selected_connection, sql, config, self)
        self._bind_checker_scope(workflow, source)
        self._sql_check_dialog = workflow
        self._update_execution_controls()
        try:
            accepted = workflow.exec() == QDialog.DialogCode.Accepted
            if accepted and workflow.result is not None and not self._closing:
                self._show_status_message(tr('ui.main_window.ai_sql_check_completed_bd4eca29'))
                dialog = SqlCheckDialog(sql, config, workflow.result, self.sql_editor.font(), self,
                                        object_information=workflow.object_information, profile=profile,
                                        metadata_report=workflow.metadata_report)
                self._checker_result_dialog = dialog
                self._bind_checker_scope(dialog, source)
                dialog.can_restore = self._checker_can_restore
                dialog.review_mode_changed.connect(self._checker_review_changed)
                dialog.main_sql_line_requested.connect(self._checker_line_requested)
                dialog.apply_sql_requested.connect(self._apply_checker_sql)
                dialog.finished.connect(self._checker_closed)
                dialog.show()
        finally:
            self._set_ai_sql_scope(workflow)
            self._sql_check_dialog = self._checker_result_dialog
            workflow.deleteLater()
            self._update_execution_controls()
            if self._closing:
                self.close()

    def _checker_can_restore(self):
        return not self._closing and not self._report_writer.busy and not self.search_path_combo.is_loading and all(worker is None for worker in (
            self._execution_worker, self._object_worker,             self._sql_rewrite_worker, self._index_design_dialog, self._auto_tuning_dialog, self._result_comparison_dialog,
        ))

    def _set_ai_sql_scope(self, owner, start=None, end=None):
        if owner is None:
            return
        if start is not None and end is not None:
            self._ai_sql_scopes[id(owner)] = (start, end)
        else:
            self._ai_sql_scopes.pop(id(owner), None)
        if self._ai_sql_scopes:
            self.sql_editor.set_ai_statement_scope(*next(reversed(self._ai_sql_scopes.values())))
        else:
            self.sql_editor.set_ai_statement_scope()

    def _bind_checker_scope(self, dialog, source):
        encoded = source.document_sql.encode('utf-16-le')
        dialog.source_prefix = encoded[:source.statement_start_utf16 * 2].decode('utf-16-le')
        dialog.source_suffix = encoded[source.statement_end_utf16 * 2:].decode('utf-16-le')
        dialog.current_sql = lambda: self._checker_current_sql(dialog)
        self._show_checker_scope(dialog)

    def _refresh_checker_scope(self):
        dialog = self._checker_result_dialog or self._sql_check_dialog
        if dialog is not None and id(dialog) in self._ai_sql_scopes:
            self._show_checker_scope(dialog)

    def _show_checker_scope(self, dialog):
        current = self._checker_current_sql(dialog)
        if current is None:
            self._set_ai_sql_scope(dialog)
            return
        start = len(dialog.source_prefix.encode('utf-16-le')) // 2
        end = start + len(current.encode('utf-16-le')) // 2
        self._set_ai_sql_scope(dialog, start, end)

    def _checker_current_sql(self, dialog):
        text = self.sql_editor.toPlainText()
        prefix, suffix = dialog.source_prefix, dialog.source_suffix
        if not text.startswith(prefix) or not text.endswith(suffix) or len(text) < len(prefix) + len(suffix):
            return None
        return text[len(prefix):len(text) - len(suffix) if suffix else len(text)]

    def _checker_review_changed(self, review):
        # Draft edits stay in the checker until explicit final application.
        self._sql_check_dialog = self._checker_result_dialog
        if review:
            self._navigate(0)
        if not review:
            self.sql_editor.set_reference_line(None)
        self._update_execution_controls()

    def _checker_line_requested(self, line):
        dialog = self._checker_result_dialog
        if self._closing or dialog is None or not dialog.review_mode or self.sql_editor.isReadOnly():
            return
        if self._checker_current_sql(dialog) is None:
            return
        line += dialog.source_prefix.count('\n')
        block = self.sql_editor.document().findBlockByNumber(line - 1)
        self.sql_editor.set_reference_line(line)
        if block.isValid():
            self.sql_editor.setTextCursor(QTextCursor(block))
            self.sql_editor.centerCursor()

    def _apply_checker_sql(self, sql):
        dialog = self._checker_result_dialog
        if (self._closing or dialog is None or not dialog.review_mode
                or dialog.workspace.busy or not self._checker_can_restore()):
            return
        current = self._checker_current_sql(dialog)
        if current is None or current != dialog._sql:
            QMessageBox.warning(dialog, tr('ui.plan_input.ai_sql_check_0540c9be'), tr('rewrite.checker_target_changed'))
            return
        start = len(dialog.source_prefix.encode('utf-16-le')) // 2
        end = start + len(current.encode('utf-16-le')) // 2
        cursor = self.sql_editor.textCursor()
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        cursor.beginEditBlock()
        cursor.insertText(sql)
        cursor.endEditBlock()
        self.sql_editor.setTextCursor(cursor)
        dialog.accept()
        self._navigate(0)
        self.sql_editor.setFocus()
        self.sql_editor.ensureCursorVisible()
        self._show_status_message(tr('ui.main_window.sql_changes_applied_press_ctrl_z_to_undo_5b400106'))

    def _checker_closed(self, result):
        self.sql_editor.set_reference_line(None)
        dialog = self._checker_result_dialog
        self._set_ai_sql_scope(dialog)
        self._checker_result_dialog = None
        if self._sql_check_dialog is dialog:
            self._sql_check_dialog = None
        if dialog is not None:
            dialog.deleteLater()
        self._update_execution_controls()
        if self._closing:
            QTimer.singleShot(0, self.close)

    def _build_navigation_tabs(self) -> QWidget:
        navigation = QWidget()
        navigation.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        navigation_width = max(38, *(self.fontMetrics().horizontalAdvance(tr(key)) + 18
                                    for key in ('nav.sql', 'nav.report')))
        layout = QHBoxLayout(navigation)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.navigation_buttons = []
        for index, (text, title) in enumerate(((tr('nav.sql'), tr('ui.main_window.sql_execution_plan_bda6e51f')), (tr('nav.report'), tr('ui.main_window.report_dbde1e19')))):
            button = QToolButton()
            button.setObjectName("railButton")
            button.setProperty("navigationTab", True)
            button.setText(text)
            button.setToolTip(title)
            button.setAccessibleName(title)
            button.setFixedSize(navigation_width, 38)
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, tab=index: self._navigate(tab))
            layout.addWidget(button)
            self.navigation_buttons.append(button)
        return navigation

    @property
    def selected_connection(self):
        """실행계획 조회에 사용할 선택 프로필. 선택 자체는 DB에 접속하지 않는다."""
        return self.search_path_combo.profile(self.connection_catalog.selected)

    @property
    def selected_ai_profile(self):
        return self.ai_profile_catalog.selected

    def _update_ai_profile_display(self) -> None:
        profile = self.selected_ai_profile
        self.ai_button.setText('AI · ' + profile.name if profile else tr('ui.main_window.no_ai_selected_ce211c13'))
        tooltip = (profile.name + '\n' + AIProfilesDialog._profile_details(profile)
                   if profile else tr('ui.main_window.add_edit_delete_or_select_an_ai_profile_afebc4f9'))
        self.ai_button.setToolTip(tooltip)
        self.ai_profile_changed.emit(profile)

    def _update_connection_display(self) -> None:
        self.search_path_combo.set_profile(self.connection_catalog.selected)
        profile = self.selected_connection
        self._refresh_db_button_color()
        self.input_page.set_profile_color(profile.color if profile else None)
        self.db_button.setText(profile.name if profile else tr('ui.main_window.no_db_selected_615383c9'))
        text = tr('ui.main_window.db_profile_d78c5e4e', p0=profile.name[:32]) if profile else tr('ui.main_window.db_profile_none_66bef8d2')
        self.connection_label.setText(text)
        tooltip = (tr('ui.main_window.connection_profile_selected_06e31037', p0=profile.name, p1=profile.host, p2=profile.port, p3=profile.database)
                   if profile else tr('ui.main_window.add_edit_delete_or_select_a_postgresql_profile_95c6fc03'))
        self.db_button.setToolTip(tooltip)
        self.connection_label.setToolTip(tooltip)
        self.connection_profile_changed.emit(profile)
        self._update_execution_controls()

    def _refresh_db_button_color(self):
        profile = self.selected_connection
        color = profile.color if profile else theme_color('secondary')
        self.db_button.setStyleSheet(f'QToolButton#railButton:enabled {{ color: {color}; }}')
        self.db_button.setIcon(svg_icon(ICON_DIR / 'database.svg', {'#52647b': color}))

    def _update_execution_controls(self) -> None:
        executing = self._execution_worker is not None
        busy = executing or self._report_writer.busy or self.search_path_combo.is_loading or self._object_worker is not None or self._sql_rewrite_worker is not None or self._sql_check_dialog is not None or self._index_design_dialog is not None or self._auto_tuning_dialog is not None or self._result_comparison_dialog is not None
        self.search_path_combo.setEnabled(self.connection_catalog.selected is not None and not busy and not self._closing)
        available = self.selected_connection is not None and not busy and not self._closing
        self.input_page.sql_settings_button.setEnabled(not busy and not self._closing)
        self.input_page.db_analyze_button.setEnabled(available)
        self.input_page.db_plan_action.setEnabled(available)
        self.input_page.db_generic_plan_action.setEnabled(available)
        self.input_page.db_execute_button.setEnabled(available)
        for button in (
            self.analyze_button, self.input_page.more_button, self.input_page.ai_button,
            self.db_button, self.ai_button, self.checklist_button,
            self.result_page.before.set_to_sql_button, self.result_page.after.set_to_sql_button,
            self.result_page.load_report_button, self.result_page.result_compare_button,
            self.result_page.ai_write_button,
            self.input_page.index_coverage_action,
        ):
            button.setEnabled(not busy and not self._closing)
        self.reset_button.setEnabled(not busy and not self._closing)
        self.input_page.today_history.set_registration_enabled(not busy and not self._closing)
        self.sql_editor.setReadOnly(busy or self._closing)
        self.sql_editor.rewrite_available = not busy and not self._closing
        self.sql_editor.sql_check_available = not busy and not self._closing
        for editor in (self.sql_editor, self.plan_editor):
            editor.index_design_available = not busy and not self._closing
            editor.stat_usage_available = available
        self.plan_editor.setReadOnly(busy or self._closing)
        for controls in (self.plan_results.object_controls,self.result_page.reference_object_controls):
            controls.set_available(available,editable=not busy and not self._closing)
        self.input_page.set_execution_busy(executing, cancellable=not self._closing)

    def _design_index(self, origin: str) -> None:
        if self._closing or self._index_design_dialog is not None:
            return
        if any(worker is not None for worker in (
            self._execution_worker, self._object_worker, self._sql_rewrite_worker, self._sql_check_dialog,
        )):
            self._show_status_message(tr('ui.main_window.wait_for_the_current_task_to_finish_before_reque_b6c39d8c'))
            return
        profile = self.selected_ai_profile
        if profile is None:
            QMessageBox.information(self, "AI Index Design", tr('ui.main_window.add_and_select_an_ai_api_profile_using_the_ai_bu_56744419'))
            return
        if not ensure_ai_request(profile, 'fast', self):
            return
        if not self.sql_editor.toPlainText().strip():
            QMessageBox.information(self, "AI Index Design", tr('ui.main_window.enter_the_sql_corresponding_to_the_target_plan_i_ecd64939'))
            return
        editor = self.sql_editor if origin == "sql" else self.plan_editor
        cursor = editor.textCursor()
        try:
            focus = SqlRewriteSource.capture(editor.toPlainText(), cursor.selectionStart(), cursor.selectionEnd(), cursor.position())
        except UnicodeError:
            QMessageBox.warning(self, "AI Index Design", tr('ui.main_window.move_the_cursor_or_select_the_target_again_9c9dc342'))
            return
        result = self.controller.result if self.controller.state == AnalysisState.SUCCESS else None
        source = IndexDesignSource(self.sql_editor.toPlainText(), self.plan_editor.plan_text(), origin,
                                   focus, serialize_parsed_plan(result))
        dialog = IndexDesignDialog(profile, self.selected_connection, source, self)
        dialog.reference_info_requested.connect(self._append_reference_info)
        self._index_design_dialog = dialog
        self._update_execution_controls()
        try:
            dialog.exec()
        finally:
            self._index_design_dialog = None
            dialog.deleteLater()
            self._update_execution_controls()
        if self._closing:
            self.close()

    def _compare_results(self) -> None:
        from .result_comparison import open_result_comparison
        open_result_comparison(self)

    def _auto_tune_sql(self) -> None:
        from .auto_tuning_workflow import open_auto_tuning
        open_auto_tuning(self)

    def _rewrite_sql(self, prompt: RewritePrompt) -> None:
        if self._closing or self._execution_worker is not None or self._object_worker is not None:
            return
        if self._sql_rewrite_worker is not None or self._sql_check_dialog is not None or self._index_design_dialog is not None:
            self._show_status_message(tr('ui.main_window.wait_for_the_current_ai_task_to_finish_before_tr_c9ec80d3'))
            return
        profile = self.selected_ai_profile
        if profile is None:
            QMessageBox.information(self, tr('ui.plan_input.ai_rewrite_db607362'), tr('ui.main_window.add_and_select_an_ai_api_profile_using_the_ai_bu_a4879bd4'))
            return
        cursor = self.sql_editor.textCursor()
        try:
            if prompt.id in FULL_STATEMENT_REWRITES:
                # Whole-statement rewrites use the active caret's statement, even when
                # a selection spans other statements or only part of this SQL.
                position = cursor.position()
                source = SqlRewriteSource.capture_statement(
                    self.sql_editor.toPlainText(), position, position, position)
            elif prompt.id == 'checker_selected' and self._checker_result_dialog is not None:
                checker = self._checker_result_dialog
                current = self._checker_current_sql(checker)
                if current is None:
                    QMessageBox.warning(self, tr('ui.plan_input.ai_rewrite_db607362'), tr('rewrite.checker_target_changed'))
                    return
                offset = len(checker.source_prefix.encode('utf-16-le')) // 2
                source = SqlRewriteSource.capture_statement(self.sql_editor.toPlainText(), offset, offset, offset)
                if source.full_sql != current.strip():
                    raise ValueError('The checked range now contains multiple SQL statements.')
            else:
                source = SqlRewriteSource.capture_statement(
                    self.sql_editor.toPlainText(), cursor.selectionStart(), cursor.selectionEnd(), cursor.position())
        except (ValueError, UnicodeError):
            QMessageBox.warning(self, tr('ui.plan_input.ai_rewrite_db607362'), tr('rewrite.single_statement'))
            return
        if prompt.selection_required and not source.has_selection:
            QMessageBox.information(self, tr('ui.plan_input.ai_rewrite_db607362'), tr('ui.main_window.select_the_inline_view_to_rewrite_first_c407985b'))
            return
        if not source.full_sql.strip():
            QMessageBox.information(self, tr('ui.plan_input.ai_rewrite_db607362'), tr('ui.main_window.enter_sql_or_select_the_text_to_rewrite_fc8d97dd'))
            return
        modes = ai_mode_labels(profile)
        scope = source_scope(source, full=is_full_statement(prompt.id))
        mode_scope = object()
        self._set_ai_sql_scope(mode_scope, source.statement_start_utf16, source.statement_end_utf16)
        try:
            selected, accepted = QInputDialog.getItem(
                self, tr('ui.plan_input.ai_rewrite_db607362'), f"{prompt.label}\n[{scope.title}] {scope.detail}\n\n{tr('rewrite.select_mode')}", modes, 0, False,
            )
        finally:
            self._set_ai_sql_scope(mode_scope)
        if not accepted:
            return
        deep = selected == modes[1]
        if not ensure_ai_request(profile, 'deep' if deep else 'fast', self):
            return
        if prompt.id != 'checker_selected':
            from .sql_rewrite_recommendation import prepare_rewrite_context
            prompt = prepare_rewrite_context(self, profile, source, prompt)
            if prompt is None:
                return
        worker = SqlRewriteWorker(profile, source, prompt, self.sql_editor.document().revision(), self, deep=deep)
        self._sql_rewrite_worker = worker
        self._set_ai_sql_scope(worker, source.statement_start_utf16, source.statement_end_utf16)
        show_ai_progress(worker, f"{tr('ui.plan_input.ai_rewrite_db607362')} · {prompt.label} · {scope.title}", model=worker.model, parent=self)
        worker.finished.connect(self._sql_rewrite_finished)
        self._execution_message = ""
        self._update_execution_controls()
        self._show_status_message(f"{tr('ui.plan_input.ai_rewrite_db607362')} · {prompt.label} · {scope.title} · {'Deep' if deep else 'Fast'} · {worker.model}")
        worker.start()

    def _sql_rewrite_finished(self) -> None:
        worker = self._sql_rewrite_worker
        if worker is None:
            return
        worker.wait()
        source, result, prompt, revision, error = worker.source, worker.result, worker.prompt, worker.revision, worker.error
        self._sql_rewrite_worker = None
        worker.deleteLater()
        self._update_execution_controls()
        if self._closing:
            self._set_ai_sql_scope(worker)
            self.close()
            return
        if worker.cancelled:
            self._set_ai_sql_scope(worker)
            return
        if error or result is None:
            self._set_ai_sql_scope(worker)
            message = error or tr('ui.main_window.the_ai_did_not_return_rewritten_sql_0d6de015')
            self._show_status_message(message)
            QMessageBox.warning(self, tr('ui.plan_input.ai_rewrite_db607362'), message)
            return
        original_document = source.document_sql if source.document_sql is not None else source.full_sql
        if self.sql_editor.toPlainText() != original_document or self.sql_editor.document().revision() != revision:
            self._set_ai_sql_scope(worker)
            self._show_status_message(tr('ui.main_window.the_sql_changed_after_the_request_the_ai_result__0f9c0fe0'))
            return
        self._show_status_message(tr('ui.main_window.review_the_proposed_sql_changes_39a2dc08'))
        dialog = SqlRewriteDialog(prompt.label, source, result, self.sql_editor.font(), self,
            full_statement=is_full_statement(prompt.id))
        self._set_ai_sql_scope(dialog, source.statement_start_utf16, source.statement_end_utf16)
        self._set_ai_sql_scope(worker)
        try:
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
        finally:
            self._set_ai_sql_scope(dialog)
            dialog.deleteLater()
        if self._closing:
            return
        if not accepted:
            self._show_status_message(tr('ui.main_window.sql_rewrite_cancelled_the_original_sql_is_unchan_4c35e87c'))
            return
        if self.sql_editor.toPlainText() != original_document or self.sql_editor.document().revision() != revision:
            self._show_status_message(tr('ui.main_window.the_sql_changed_while_reviewing_the_proposal_the_ba219fc2'))
            return
        cursor = self.sql_editor.textCursor()
        if result.replace_entire_sql and source.document_sql is None:
            cursor.select(QTextCursor.SelectionType.Document)
        else:
            start = source.statement_start_utf16
            end = source.statement_end_utf16
            if not result.replace_entire_sql:
                start += len(source.full_sql[:source.start].encode("utf-16-le")) // 2
                end = source.statement_start_utf16 + len(source.full_sql[:source.end].encode("utf-16-le")) // 2
            cursor.setPosition(start)
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        cursor.beginEditBlock()
        cursor.insertText(result.replacement_sql)
        cursor.endEditBlock()
        self.sql_editor.setTextCursor(cursor)
        self.sql_editor.ensureCursorVisible()
        self._navigate(0)
        self.sql_editor.setFocus()
        if prompt.id == 'checker_selected' and self._checker_result_dialog is not None:
            self._checker_result_dialog.rewrite_notice.setText(tr('checker.rewrite.applied'))
        self._show_status_message(tr('ui.main_window.sql_changes_applied_press_ctrl_z_to_undo_5b400106'))

    def _load_report(self) -> None:
        if self._closing or self._execution_worker is not None or self._object_worker is not None:
            return
        folder = report_folder(SETTINGS_PATH)
        path, _filter = QFileDialog.getOpenFileName(
            self, tr('ui.report.load_report_64adaa08'), str(folder) if folder.is_dir() else '', tr('ui.main_window.tuning_reports_md_html_htm_47e07eba'),
            options=QFileDialog.Option.DontUseNativeDialog,
        )
        if not path:
            return
        try:
            report = load_report(Path(path))
            unmatched = self.result_page.restore_report(report)
        except (ReportLoadError, ValueError) as error:
            QMessageBox.warning(self, tr('ui.report.load_report_64adaa08'), str(error))
            return
        for before, sql, plan in (
            (True, report.before_sql, report.before_plan),
            (False, report.after_sql, report.after_plan),
        ):
            self.input_page.set_snapshot_registered(before=before, registered=bool(sql.strip() or plan.strip()))
        self._execution_message = ""
        self._navigate(1)
        message = tr('ui.main_window.restored_report_inputs_from_126d5f3b', p0=Path(path).name)
        if unmatched:
            message += tr('ui.main_window.fields_not_found_in_the_current_template_c2c6e7f5', p0=', '.join(unmatched))
        self._show_status_message(message)

    def _copy_report_to_sql(self, sql: str, plan: str) -> None:
        if self._closing or self._execution_worker is not None or self._object_worker is not None:
            return
        self._execution_message = ""
        self.input_page.append_input(sql, plan)
        self._navigate(0)
        self.activateWindow()
        self.sql_editor.setFocus()
        self._show_status_message(tr('ui.main_window.copied_the_report_sql_and_execution_plan_to_the__730c9711'))

    def _preview_history_record(self,record):
        if self._closing or self.sql_editor.isReadOnly():
            return
        from .today_history import ai_tuning_text
        dialog=SnapshotConfirmDialog(record.sql,record.plan,parent=self,
            measurement=(record.time_ms,record.buffers,record.hit,record.read),
            context=f'{record.started} · {record.profile} · {record.database} · {record.search_path}'
                    + ('\nEXPLAIN: ' + record.explain_options if record.explain_options else '')
                    + ('\nSET LOCAL: ' + record.execution_options + ' · ' + record.transaction
                       if record.execution_options else '')
                    + ('\n' + ai_tuning_text(record.ai_tuning) if record.ai_tuning else ''))
        try:
            if dialog.exec()!=QDialog.DialogCode.Accepted:
                return
            selected_action=dialog.selected_action
        finally:
            dialog.deleteLater()
        if self._closing or self.sql_editor.isReadOnly():
            return
        if selected_action in ('before','after'):
            self._set_report_snapshot(record,selected_action=='before',confirmed=True)
            return
        self._execution_message=''
        self.input_page.append_input(record.sql,record.plan)
        self._navigate(0)
        self.sql_editor.setFocus()
        # Use the historical source, not every SQL now present in the editor.
        index_profile=None
        profile=self.connection_catalog.selected
        if (self._confirm_index_check() and profile is not None and
                profile.database==record.database and
                (not record.host or profile.host==record.host) and
                (not record.port or str(profile.port)==str(record.port))):
            from ..services.search_path import session_profile
            index_profile=session_profile(profile,record.search_path if record.search_path!='DB default' else None)
        self.controller.submit(AnalysisInput(record.sql,record.plan),index_profile=index_profile)

    def _set_report_snapshot(self, record, before: bool,*,confirmed: bool = False) -> None:
        if self._closing or self._execution_worker is not None or self._object_worker is not None:
            return
        # History registration always uses its immutable execution record.
        sql,plan = record.sql,record.plan
        from ..services.plan_analysis import analyze_plan
        from ..models import AnalysisInput
        try:
            result = analyze_plan(AnalysisInput(sql,plan))
        except ValueError as exc:
            QMessageBox.warning(self,tr('history.title'),str(exc))
            return
        summary = tr('ui.plan_result.time_sec_buffers_hit_read_82b731e5',
            p0='—' if record.time_ms is None else f'{record.time_ms/1000:.3f}', p1=record.buffers if record.buffers is not None else '—',
            p2=record.hit if record.hit is not None else '—',p3=record.read if record.read is not None else '—')
        if not confirmed:
            dialog = SnapshotConfirmDialog(sql, plan, before=before, parent=self,
                measurement=(record.time_ms,record.buffers,record.hit,record.read),
                context=f'{record.started} · {record.profile} · {record.database} · {record.search_path}'
                        + ('\nSET LOCAL: ' + record.execution_options + ' · ' + record.transaction
                           if record.execution_options else ''))
            try:
                if dialog.exec() != QDialog.DialogCode.Accepted:
                    return
            finally:
                dialog.deleteLater()
        if self._closing:
            return
        self._apply_report_snapshot(sql, plan, before, result, summary=summary, history_key=record.key)

    def _register_current_plan_snapshot(self, before: bool) -> None:
        if self._closing or self.plan_editor.isReadOnly() or self.sql_editor.isReadOnly():
            return
        from ..services.plan_analysis import analyze_plan
        plan = self.plan_editor.plan_text()
        try:
            sql = self.sql_editor.execution_sql()
            result = analyze_plan(AnalysisInput(sql, plan))
        except ValueError as error:
            QMessageBox.warning(self, tr('ui.plan_input.register_as_before_f2594e90' if before else
                                        'ui.plan_input.register_as_after_ffa8ee8e'), str(error))
            return
        meta = result.meta
        dialog = SnapshotConfirmDialog(sql, plan, before=before, parent=self, editable_sql=True,
            context=tr('snapshot.manual.hint', p0=tr('label.before' if before else 'label.after')),
            measurement=(meta.execution_time_ms, meta.total_buffers,
                         meta.total_buffers_hit, meta.total_buffers_read))
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            sql = dialog.editors[0].toPlainText().strip()
        finally:
            dialog.deleteLater()
        if self._closing:
            return
        result.source = AnalysisInput(sql, plan)
        summary = tr('ui.plan_result.time_sec_buffers_hit_read_82b731e5',
            p0='—' if meta.execution_time_ms is None else f'{meta.execution_time_ms / 1000:.3f}',
            p1=meta.total_buffers if meta.total_buffers is not None else '—',
            p2=meta.total_buffers_hit if meta.total_buffers_hit is not None else '—',
            p3=meta.total_buffers_read if meta.total_buffers_read is not None else '—')
        self._apply_report_snapshot(sql, plan, before, result, summary=summary)

    def _apply_report_snapshot(self, sql, plan, before, result, *, summary, history_key=None) -> None:
        """Replace one report side and its marker without writing a History record."""
        self.result_page.set_snapshot(
            before=before, sql=sql, plan=plan,
            summary=summary,
            execution_time_ms=result.meta.execution_time_ms if result is not None else None,
            total_buffers=result.meta.total_buffers if result is not None else None,
            buffers_hit=result.meta.total_buffers_hit if result is not None else None,
            buffers_read=result.meta.total_buffers_read if result is not None else None,
            degradation_causes=build_degradation_causes(result) if before else None,
            parsed_plan=serialize_parsed_plan(result) if before else "",
        )
        self.input_page.today_history.set_registration(before, history_key)
        self._show_status_message(tr('ui.main_window.registered_sql_and_execution_plan_as_ed875864',
                                     p0=tr('label.before' if before else 'label.after')))

    def _show_stat_usage(self,identifier):
        if self._closing or self._object_worker is not None or self._execution_worker is not None:
            return
        profile=self.selected_connection
        if profile is None:
            QMessageBox.information(self,tr('stat_usage.title'),tr('ui.main_window.select_a_db_connection_profile_first_bdd21b40'))
            return
        try:
            schema,name=parse_object_identifier(identifier)
        except ValueError as error:
            QMessageBox.warning(self,tr('stat_usage.title'),str(error))
            return
        self._start_object_query(profile,schema,name,initial_tab='basic')

    def _show_index_list(self, identifier, position):
        if self._closing or self._object_worker is not None or self._execution_worker is not None:
            return
        profile = self.selected_connection
        if profile is None:
            QMessageBox.information(self, tr('object_indexes.view'),
                tr('ui.main_window.select_a_db_connection_profile_first_bdd21b40'))
            return
        try:
            schema, name = parse_object_identifier(identifier)
        except ValueError as error:
            QMessageBox.warning(self, tr('object_indexes.view'), str(error))
            return
        result = self.plan_results._result
        used_indexes = tuple(node.index_name for node in result.nodes if node.index_name) if (
            result is not None and result.source.plan_text.strip() == self.plan_editor.plan_text().strip()) else ()
        from ..services.index_key_display import collect_index_access
        index_access = collect_index_access(result) if used_indexes else {}
        self._start_object_query(profile, schema, name, index_popup_position=position,
                                 used_indexes=used_indexes, index_access=index_access)

    def _show_object_list(self):
        if (self._closing or self._object_list_dialog is not None or self._object_worker is not None
                or self._execution_worker is not None):
            return
        profile=self.selected_connection
        if profile is None:
            QMessageBox.information(self,tr('object_list.title'),tr('ui.main_window.select_a_db_connection_profile_first_bdd21b40'))
            return
        from .object_list import ObjectListDialog
        dialog=ObjectListDialog(profile,self)
        self._object_list_dialog=dialog
        dialog.shutdown_ready.connect(lambda:QTimer.singleShot(0,self.close) if self._closing else None)
        try:
            accepted=dialog.exec()==QDialog.DialogCode.Accepted
            selected=dialog.selected_table if accepted else None
        finally:
            self._object_list_dialog=None
            dialog.deleteLater()
        if selected is not None and not self._closing:
            self._start_object_query(profile,selected.schema,selected.name,selected,initial_tab='basic')

    def _lookup_object(self):
        self._lookup_object_name(self.plan_results.object_input.text())

    def _lookup_object_name(self,identifier):
        if self._closing or self._object_worker is not None or self._execution_worker is not None:
            return
        profile=self.selected_connection
        if profile is None:
            QMessageBox.information(self,tr('stat_usage.title'),tr('ui.main_window.select_a_db_connection_profile_first_bdd21b40'))
            return
        try:
            schema,name=parse_object_identifier(identifier)
        except ValueError as error:
            QMessageBox.warning(self,tr('stat_usage.title'),str(error))
            return
        self._start_object_query(profile,schema,name,initial_tab='basic')

    def _start_object_query(self, profile, schema, name, selected=None,*,initial_tab='basic',
                            index_popup_position=None, used_indexes=(), index_access=None) -> None:
        self._object_worker = ObjectInfoWorker(profile, schema, name, selected, self,
            section_names=('Index',) if index_popup_position is not None else None)
        self._object_worker.initial_tab=initial_tab
        self._object_worker.analysis_info=index_popup_position is None
        self._object_worker.index_popup_position=index_popup_position
        self._object_worker.used_indexes=used_indexes
        self._object_worker.index_access=index_access or {}
        self._object_worker.finished.connect(self._object_query_finished)
        self._update_execution_controls()
        self._show_status_message(tr('ui.main_window.looking_up_object_712ebd87'))
        self._object_worker.start()

    def _object_query_finished(self) -> None:
        worker = self._object_worker
        worker.wait()
        self._object_worker = None
        profile, objects, info, error = worker.profile, worker.objects, worker.info, worker.error
        initial_tab=worker.initial_tab
        index_popup_position=worker.index_popup_position
        used_indexes=worker.used_indexes
        index_access=worker.index_access
        snapshot=getattr(worker,'analysis_snapshot',None)
        worker.deleteLater()
        self._update_execution_controls()
        if self._closing:
            self.close()
            return
        if error:
            self._show_status_message(error)
            QMessageBox.warning(self, tr('ui.main_window.object_search_877eb2ea'), error)
        elif info is not None:
            self._show_status_message(tr('ui.main_window.object_lookup_completed_connection_closed_ebc0e527'))
            if index_popup_position is not None:
                from .object_index_popup import ObjectIndexPopup
                previous = getattr(self, '_index_list_popup', None)
                if previous is not None:
                    try:
                        previous.close()
                    except RuntimeError:
                        pass  # The previous popup may already have been deleted on close.
                popup = ObjectIndexPopup(info, self, used_indexes=used_indexes, index_access=index_access)
                self._index_list_popup = popup
                popup.analysis_requested.connect(lambda:
                    self._start_object_query(profile, info.selected.schema, info.selected.name,
                                             info.selected, initial_tab='basic')
                    if not self._closing and self._object_worker is None
                    and self._execution_worker is None else None)
                popup.show_near(index_popup_position)
                return
            for dialog in self._object_windows:
                if (dialog._profile.id==profile.id and dialog._info.table_name==info.table_name
                        and dialog._profile.connection_parameters()==profile.connection_parameters()
                        and getattr(dialog._profile,'search_path',None)==getattr(profile,'search_path',None)):
                    dialog.focus_object(info.selected)
                    dialog.tabs.setCurrentIndex(1 if initial_tab=='performance' else 0)
                    dialog.showNormal() if dialog.isMinimized() else dialog.show()
                    dialog.raise_()
                    dialog.activateWindow()
                    return
            dialog=TableAnalysisDialog(profile,info,self,initial_tab=initial_tab,snapshot=snapshot)
            dialog.reference_info_requested.connect(self._append_reference_info)
            self._object_windows.append(dialog)
            dialog.finished.connect(lambda _result,window=dialog:self._object_windows.remove(window)
                                    if window in self._object_windows else None)
            dialog.shutdown_ready.connect(lambda:QTimer.singleShot(0,self.close) if self._closing else None)
            dialog.show()
        elif not objects:
            self._show_status_message(tr('ui.main_window.the_object_was_not_found_5f33f676'))
            QMessageBox.information(self, tr('ui.main_window.object_search_877eb2ea'), tr('ui.main_window.the_object_was_not_found_5f33f676'))
        else:
            selected = objects[0]
            if len(objects) > 1:
                labels = [f"{obj.display_name} ({OBJECT_TYPES.get(obj.kind, obj.kind)})" for obj in objects]
                choice, accepted = QInputDialog.getItem(
                    self, tr('ui.main_window.select_schema_1a0f2f0e'), tr('ui.main_window.select_the_object_to_look_up_5bf840b2'), labels, 0, False,
                )
                if not accepted:
                    self._show_status_message(tr('ui.main_window.object_selection_cancelled_connection_closed_412ff24b'))
                    return
                selected = objects[labels.index(choice)]
            self._start_object_query(profile, selected.schema, selected.name, selected,initial_tab=initial_tab,
                                     index_popup_position=index_popup_position, used_indexes=used_indexes,
                                     index_access=index_access)

    def _clear_shared_word_highlights(self):
        for editor in (self.sql_editor, self.plan_editor):
            editor._clear_word_occurrences()

    def _queue_shared_word_highlight(self, word):
        # Plan double-click also navigates the SQL cursor. Highlight after that
        # synchronous navigation, whose selection changes clear old matches.
        QTimer.singleShot(0, lambda:self._highlight_shared_word(word))

    def _highlight_shared_word(self, word):
        if self._closing:
            return
        for editor in (self.sql_editor, self.plan_editor):
            editor._highlight_word_occurrences(word)

    def _locate_plan_object(self, operation: str) -> None:
        from ..services.plan_sql_navigation import plan_sql_search_text
        text = plan_sql_search_text(operation)
        if text is None:
            return
        self.input_page.find_input.setText(text)
        self._plan_find_operation = operation
        self._find_next_sql()

    def _use_text_find(self, _text):
        self._plan_find_operation = None

    def _find_next_sql(self):
        text = self.input_page.find_input.text()
        if not text:
            return
        editor = self.sql_editor
        keep_find_focus = self.input_page.find_input.hasFocus()
        cursor = editor.textCursor()
        if self._plan_find_operation is not None:
            from ..services.plan_sql_navigation import next_plan_sql_match
            match = next_plan_sql_match(editor.toPlainText(), cursor.selectionEnd(), self._plan_find_operation)
            if match is None:
                self._show_status_message(tr('editor.find.not_found'))
                return
            cursor.setPosition(match[0])
            cursor.setPosition(match[1], QTextCursor.MoveMode.KeepAnchor)
        else:
            # Literal, case-insensitive text search across the SQL editor, with wrap.
            cursor.setPosition(cursor.selectionEnd())
            found = editor.document().find(text, cursor)
            if found.isNull():
                found = editor.document().find(text, 0)
            if found.isNull():
                self._show_status_message(tr('editor.find.not_found'))
                return
            cursor = found
        editor.select_found(cursor)
        editor.ensureCursorVisible()
        if not keep_find_focus:
            editor.setFocus(Qt.FocusReason.OtherFocusReason)

    def _append_reference_info(self, text: str) -> None:
        self.result_page.append_reference_text(text)
        self._show_status_message(tr('ui.main_window.added_the_information_to_report_references_e92f18da'))

    def _sql_to_run(self, *, generic_plan: bool = False) -> str | None:
        """The SQL to run, after its bind parameters are filled in; None if the user cancelled."""
        from .bind_parameters import enter_parameters
        self.sql_editor.clear_error_location()
        sql = self.sql_editor.execution_sql()
        explained, body = split_explain_sql(sql)
        # A generic plan is made without values.
        if not generic_plan and not (explained and 'GENERIC_PLAN' in sql[:len(sql) - len(body)].upper()):
            if not enter_parameters(self, sql):
                self._show_status_message(msg('파라미터 입력을 취소해 SQL을 실행하지 않았습니다.'))
                return None
            sql = self.sql_editor.execution_sql()
        self._execution_source = self.sql_editor.execution_source
        return sql

    def _requested_sql(self, sql_source, *, generic_plan: bool = False):
        """Return (SQL, problem) before any result is cleared; both are None if cancelled."""
        try:
            return (self._sql_to_run(generic_plan=generic_plan) if sql_source is None else sql_source), None
        except ValueError as error:
            return None, error

    def _locate_execution_error(self, source, error: str, sql: str, position: int | None) -> str:
        """Add the editor line to the message and mark it if the SQL is unchanged."""
        if source is None:
            return error
        document, end, selected = source
        location = locate_error(document, end, sql, position)
        if location is None:
            return error
        if self.sql_editor.toPlainText() == document:
            self.sql_editor.show_error_location(location, keep_selection=selected)
            self.sql_editor.setFocus()
        first, *details = error.split('\n')
        return '\n'.join((first, msg('위치: {line}번째 줄, {column}번째 글자', line=location.line, column=location.column),
                          f'{location.line} | {location.line_text.strip()[:300]}', *details))

    def _execute_plan(self, *, analyze: bool, execute_elapsed: float | None = None,
                      sql_source: str | None = None, as_written: bool = False,
                      index_check: bool | None = None,generic_plan: bool = False) -> None:
        if self._execution_worker is not None or self._closing or self.selected_connection is None:
            return
        requested, problem = self._requested_sql(sql_source, generic_plan=generic_plan)
        if requested is None and problem is None:
            return
        self.input_page.query_results.clear()
        from .explain_settings import load_explain_settings
        explain_settings = None if as_written else load_explain_settings()
        source = requested or ''
        try:
            if problem is not None:
                raise problem
            sql = source.strip() if as_written else build_explain_sql(source, analyze=analyze,generic_plan=generic_plan,
                explain_settings=explain_settings, server_version=self.search_path_combo.server_version)
            if as_written:
                generic_plan=explain_execution_options(sql)['generic_plan']
        except ValueError as error:
            message, position = sql_value_error(error, source.strip())
            self._show_execution_error(
                self._locate_execution_error(self._execution_source, message, source.strip(), position), query=as_written)
            return
        if index_check is None:
            index_check = self._confirm_index_check()
        self.plan_editor.clear()
        self.controller.invalidate()
        self.tabs.setCurrentWidget(self.input_page)
        self.input_page.output_tabs.setCurrentWidget(self.input_page.plan_tab)
        operation = 'Generic Plan' if generic_plan else 'Execute' if as_written else 'Analyze' if analyze else 'Plan'
        self._execution_worker = ExplainWorker(self.selected_connection, sql, self,
                                               operation=operation,
                                               explain_settings=explain_settings,
                                               execution_options=self._execution_options if analyze or as_written else None,
                                               index_profile=self.selected_connection if index_check else None)
        self._execution_worker.finished.connect(self._execution_finished)
        if (analyze or as_written) and not generic_plan:
            self._prepare_execution_monitor(self._execution_worker, previous_execute=execute_elapsed)
        self.input_page.set_execution_indicator(operation=operation,
                                                execute_elapsed=execute_elapsed)
        self._update_execution_controls()
        self._execution_message = ""
        self._execution_dots = 0
        self._animate_execution_status()
        self._execution_timer.start()
        self._execution_worker.start()

    def _show_sql_execution_settings(self):
        if self._closing or self._execution_worker is not None:
            return
        from .sql_execution_settings import SQLExecutionSettingsDialog
        dialog = SQLExecutionSettingsDialog(self._execution_options,
            self.search_path_combo.server_version, self.search_path_combo.execution_settings, self)
        dialog.execution_options_saved.connect(self._apply_execution_options)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def _apply_execution_options(self, options):
        self._execution_options = options
        self.input_page.set_execution_options_state(options)

    def _execute_then_analyze(self) -> None:
        if not self.input_page.db_execute_button.isEnabled() or not self.input_page.db_analyze_button.isEnabled():
            return
        source, problem = self._requested_sql(None)
        if source is None and problem is None:
            return
        self.input_page.query_results.clear()
        self._analyze_after_execute = True
        try:
            if problem is not None:
                raise problem
            source = build_query_sql(source)
        except ValueError as error:
            self._analyze_after_execute = False
            self._show_execution_error(str(error), query=True)
            return
        self._execute_query(sql_source=source, index_check=self._confirm_index_check())
        if self._execution_worker is None:
            self._analyze_after_execute = False

    def _execute_query(self, *, sql_source: str | None = None, index_check: bool | None = None) -> None:
        if self._execution_worker is not None or self._closing or self.selected_connection is None:
            return
        source, problem = self._requested_sql(sql_source)
        if source is None and problem is None:
            return
        self.plan_editor.clear()
        self.controller.invalidate()
        self.input_page.query_results.clear(tr('ui.main_window.fetching_results_fcad9943'))
        try:
            if problem is not None:
                raise problem
            explained, _body = split_explain_sql(source)
            if explained:
                self._execute_plan(analyze=False, sql_source=source, as_written=True, index_check=index_check)
                return
            sql = build_query_sql(source)
        except ValueError as error:
            self._show_execution_error(str(error), query=True)
            return
        self.tabs.setCurrentWidget(self.input_page)
        self.input_page.output_tabs.setCurrentWidget(self.input_page.query_results)
        self._execution_worker = ExplainWorker(
            self.selected_connection, sql, self, query=True,
            execution_options=self._execution_options,
            row_limit=self.input_page.query_results.row_limit(),
            index_profile=self.selected_connection if index_check else None,
        )
        self._execution_worker.finished.connect(self._execution_finished)
        self._prepare_execution_monitor(self._execution_worker)
        self.input_page.set_execution_indicator(operation='Execute')
        self._update_execution_controls()
        self._execution_message = ''
        self._execution_dots = 0
        self._animate_execution_status()
        self._execution_timer.start()
        self._execution_worker.start()

    def _prepare_execution_monitor(self, worker, *, previous_execute=None):
        if self._execution_monitor is None:
            self._execution_monitor = ExecutionMonitorDialog(self)
            self._execution_monitor.cancel_requested.connect(self._cancel_execution)
            self._execution_monitor.stopped.connect(self._monitor_stopped)
        self._execution_monitor.begin(self.selected_connection, worker.operation, worker.sql,
                                      previous_execute=previous_execute)
        worker.session_started.connect(lambda identity, current=worker:
            self._execution_monitor.session_started(identity)
            if self._execution_worker is current and not self._closing else None)
        worker.phase_changed.connect(lambda phase, current=worker:
            self._execution_monitor.set_phase(phase)
            if self._execution_worker is current and not self._closing else None)

    def _open_execution_monitor(self):
        if self._execution_monitor is not None and not self._closing:
            self._execution_monitor.reopen()

    def _monitor_stopped(self):
        if self._closing:
            QTimer.singleShot(0, self.close)

    def _show_execution_error(self, error: str, *, status_message: str | None = None,
                              query: bool = False) -> None:
        self._navigate(0)
        if query:
            self.input_page.query_results.show_error(error)
            self.input_page.output_tabs.setCurrentWidget(self.input_page.query_results)
        else:
            self.input_page.output_tabs.setCurrentWidget(self.input_page.plan_tab)
            self.plan_results.show_execution_error(error)
        self._execution_message = status_message or error
        self._show_status_message(self._execution_message)

    def _animate_execution_status(self) -> None:
        if self._execution_worker is None:
            self._execution_timer.stop()
            return
        self._execution_dots = self._execution_dots % 3 + 1
        self.input_page.set_execution_indicator()
        self._show_status_message(tr('ui.main_window.running_0d01d3e7') + "." * self._execution_dots)

    def _cancel_execution(self) -> None:
        self._analyze_after_execute = False
        if self._execution_worker is None:
            return
        if self._execution_monitor is not None and self._execution_worker.operation in ('Execute', 'Analyze'):
            self._execution_monitor.set_cancelling()
        self._execution_timer.stop()
        self.input_page.set_execution_indicator(cancelling=True)
        self._show_status_message(tr('ui.main_window.cancellation_requested_waiting_for_execution_to__eeeab08f'))
        self.input_page.execution_cancel_button.setEnabled(False)
        self._execution_worker.cancel()

    def _execution_finished(self) -> None:
        self._execution_timer.stop()
        worker = self._execution_worker
        worker.wait()
        if worker.error and not self._closing:
            worker.error = self._locate_execution_error(self._execution_source, worker.error, worker.sql, worker.error_position)
        execution_error = worker.error
        self._execution_worker = None
        self.input_page.today_history.refresh(force=True)
        succeeded = not self._closing and not worker.cancelled and not worker.error
        run_next = self._analyze_after_execute and worker.query and succeeded and worker.result is not None
        if self._execution_monitor is not None and worker.operation in ('Execute', 'Analyze'):
            self._execution_monitor.finish(worker)
        self._analyze_after_execute = False
        should_analyze = succeeded and not worker.query
        if worker.cancelled:
            message = tr('ui.main_window.execution_cancelled_connection_closed_24c43425')
        elif worker.error:
            message = tr('ui.main_window.connection_closed_c30a4504', p0=worker.error)
        else:
            if not self._closing:
                if worker.query:
                    self.input_page.query_results.set_result(worker.result, worker.elapsed)
                else:
                    self.plan_editor.setPlainText(worker.plan)
            message = tr('ui.main_window.completed_sec_connection_closed_d3c190ee', p0=tr('ui.main_window.query_72d116b0') if worker.query else tr('ui.main_window.execution_74a23ff7'), p1=worker.elapsed)
        if worker.query and not self._closing and worker.cancelled:
            self.input_page.query_results.clear(message)
        if worker.log_error:
            message += ' | ' + worker.log_error
        self._execution_message = message
        self._show_status_message(message)
        worker.deleteLater()
        if run_next:
            # Keep the overlay alive across the Execute -> Analyze handoff.
            self._execute_plan(analyze=True, execute_elapsed=worker.elapsed, sql_source=worker.sql,
                               index_check=worker.index_profile is not None)
            if self._execution_worker is None:
                self._update_execution_controls()
            return
        self._update_execution_controls()
        if self._closing:
            self.close()
        elif execution_error:
            self._show_execution_error(execution_error, status_message=message,
                                       query=worker.operation == 'Execute')
        elif should_analyze:
            self._analyze(index_profile=worker.index_profile)

    def _load_connections(self, *, show_error: bool = False) -> bool:
        try:
            self.connection_catalog = self.connection_store.load()
        except ProfileStoreError as error:
            self.connection_catalog = ProfileCatalog()
            self._update_connection_display()
            self.connection_label.setText(tr('ui.main_window.db_profile_check_the_profile_file_11536da6'))
            if show_error:
                QMessageBox.warning(self, tr('ui.main_window.connection_profile_error_6d0b4c58'), str(error))
            return False
        self._update_connection_display()
        return True

    def _manage_connections(self) -> None:
        if self._execution_worker is not None or self._closing:
            return
        if not self._load_connections(show_error=True):
            return
        dialog = DBConnectionsDialog(self.connection_store, self.connection_catalog, self)
        dialog.exec()
        # 추가/수정/삭제도 즉시 저장되므로 '닫기'로 종료해도 최종 목록을 반영한다.
        self.connection_catalog = dialog.catalog
        self._update_connection_display()

    def _load_ai_profiles(self, *, show_error: bool = False) -> bool:
        try:
            self.ai_profile_catalog = self.ai_profile_store.load()
        except AIProfileStoreError as error:
            self.ai_profile_catalog = AIProfileCatalog()
            self._update_ai_profile_display()
            self.ai_button.setText(tr('ui.main_window.check_the_ai_profile_file_98fe62f7'))
            if show_error:
                QMessageBox.warning(self, tr('ui.main_window.ai_profile_error_de1f2e08'), str(error))
            return False
        self._update_ai_profile_display()
        return True

    def _manage_ai_profiles(self) -> None:
        if self._execution_worker is not None or self._object_worker is not None or self._closing:
            return
        if not self._load_ai_profiles(show_error=True):
            return
        dialog = AIProfilesDialog(self.ai_profile_store, self.ai_profile_catalog, self)
        dialog.exec()
        self.ai_profile_catalog = dialog.catalog
        self._update_ai_profile_display()

    def _navigate(self, index: int) -> None:
        self.tabs.setCurrentIndex(index)
        self._update_navigation(index)

    def _update_navigation(self, index: int) -> None:
        for tab, button in enumerate(self.navigation_buttons):
            button.setChecked(tab == index)

    def _show_index_coverage_progress(self, worker):
        from .index_coverage_progress import show_index_coverage_progress
        if not self._closing:
            show_index_coverage_progress(worker, self)

    def _confirm_index_check(self) -> bool:
        return self.input_page.index_coverage_action.isChecked()

    def _parse_plan(self) -> None:
        if self._execution_worker is not None or self._closing:
            return
        requested = self._confirm_index_check()
        profile = self.selected_connection if requested else None
        self._analyze(index_profile=profile)

    def _analyze(self, *, index_profile=None) -> None:
        if self._execution_worker is not None or self._closing:
            return
        self.controller.submit(self.input_page.snapshot(), index_profile=index_profile)
        self.tabs.setCurrentWidget(self.input_page)

    def _load_sample(self, identifier: str) -> None:
        if self._execution_worker is not None or self._object_worker is not None or self._closing:
            return
        self._execution_message = ""
        try:
            sample_name = self.input_page.load_sample(identifier)
        except SampleQueryError as error:
            self._show_status_message(str(error))
        else:
            self.tabs.setCurrentWidget(self.input_page)
            self._show_status_message(
                tr('ui.main_window.loaded_click_analyze_or_plan_to_retrieve_an_exec_85438eec', p0=sample_name)
            )

    def _clear(self) -> None:
        if self._report_writer.busy or self._execution_worker is not None or self._object_worker is not None or self._sql_rewrite_worker is not None or self._sql_check_dialog is not None or self._index_design_dialog is not None or self._closing:
            return
        confirmation = QMessageBox(self)
        confirmation.setWindowTitle(tr('ui.main_window.reset_workspace_d4d2c914'))
        confirmation.setIcon(QMessageBox.Icon.Question)
        confirmation.setText(tr('ui.main_window.reset_the_sql_workspace_and_report_ea111bb0'))
        confirmation.setInformativeText(
            tr('ui.main_window.this_clears_sql_execution_plans_analysis_results_7f56a621')
        )
        reset = confirmation.addButton(ui_action('action.reset'), QMessageBox.ButtonRole.DestructiveRole)
        cancel = confirmation.addButton(ui_action('action.cancel'), QMessageBox.ButtonRole.RejectRole)
        confirmation.setDefaultButton(cancel)
        confirmation.setEscapeButton(cancel)
        confirmation.exec()
        if confirmation.clickedButton() is not reset:
            return
        self._execution_message = ""
        self.input_page.clear()
        self.plan_results.object_input.clear()
        self.result_page.clear()
        for before in (True, False):
            self.input_page.set_snapshot_registered(before=before, registered=False)
        self._navigate(0)
        self.sql_editor.setFocus()
        self._show_status_message(tr('ui.main_window.reset_the_sql_workspace_and_report_f9609915'))

    def _show_status_message(self, message: str) -> None:
        message = " ".join(message.split())
        self.processing_status.setText(message)
        self.processing_status.setToolTip(message)

    def _render_state(self) -> None:
        state = self.controller.state
        self.analyze_button.setText(tr('ui.main_window.analyzing_plan_text_f2031b8c') if state == AnalysisState.RUNNING else tr('ui.main_window.analyze_plan_text_3b4b8e3b'))
        messages = {
            AnalysisState.IDLE: tr('ui.main_window.paste_an_execution_plan_and_click_analyze_plan_t_609b5a03'),
            AnalysisState.RUNNING: tr('ui.main_window.analyzing_if_another_analysis_is_running_the_lat_6e77bb92'),
            AnalysisState.SUCCESS: tr('ui.main_window.analysis_completed_0c751794'),
            AnalysisState.ERROR: self.controller.error or tr('ui.main_window.analysis_failed_bd622444'),
            AnalysisState.CLOSING: tr('ui.main_window.the_application_will_close_after_the_analysis_fi_dece7399'),
        }
        message = messages[state]
        self._show_status_message(message)
        result = self.controller.result
        if state == AnalysisState.SUCCESS and result is not None:
            self.plan_results.set_result(result)
        else:
            self.plan_results.clear_result()

    def _search_path_loading_changed(self):
        if self._closing:
            if not self.search_path_combo.is_loading:
                self.close()
        else:
            self._update_execution_controls()

    def closeEvent(self, event) -> None:
        self._closing = True
        history_ready = self.input_page.today_history.begin_shutdown()
        stat_ready = self._stat_usage_dialog is None or self._stat_usage_dialog.shutdown()
        table_ready=all([window.shutdown() for window in tuple(self._object_windows)])
        object_list_ready=self._object_list_dialog is None or self._object_list_dialog.shutdown()
        monitor_ready = self._execution_monitor is None or self._execution_monitor.shutdown()
        if self._checker_result_dialog is not None:
            self._checker_result_dialog.reject()
        self.result_page.begin_shutdown()
        analysis_ready = self.controller.begin_shutdown()
        execution_ready = self._execution_worker is None
        object_ready = self._object_worker is None
        ai_ready = self._sql_rewrite_worker is None and self._sql_check_dialog is None and not self._report_writer.busy
        index_ready = self._index_design_dialog is None
        if not index_ready:
            self._index_design_dialog.reject()
        tuning_ready = self._auto_tuning_dialog is None
        if not tuning_ready:
            self._auto_tuning_dialog.shutdown()
        comparison_ready = self._result_comparison_dialog is None
        if not comparison_ready:
            self._result_comparison_dialog.shutdown()
        if not execution_ready:
            self._cancel_execution()
        if object_list_ready and table_ready and stat_ready and history_ready and monitor_ready and analysis_ready and execution_ready and object_ready and ai_ready and index_ready and tuning_ready and comparison_ready and not self.search_path_combo.is_loading:
            event.accept()
        else:
            self.centralWidget().setEnabled(False)
            event.ignore()
