"""Rpt 기본정보·비교·참고정보 화면과 개선 전후 원문 스냅샷."""

from .i18n import SETTINGS_PATH, catalog, tr
from common.i18n import msg

import re
from html import escape
from ..paths import editable_resource_path

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QTextCursor
from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QSplitter, QToolButton, QLayout, QVBoxLayout, QWidget

from common.ui_bullet_editor import BulletListEditor
from common.ui_section_bullet_editor import SectionBulletEditor
from common.ui_xml_form import XmlInputForm
from common.ui_markdown_preview import MarkdownPreviewDialog
from common.ui_panels import panel_header, header_separator
from common.ui_theme import themed_style
from common.ui_settings import read_ui_settings, update_ui_settings
from common.ui_fonts import apply_code_font,font_manager
from .icons import apply_button_icon
from .copy_button import CopyButton
from ..services.cause_polish import CausePolishSource
from ..services.report_improvements import IMPROVEMENT_SECTIONS, NO_IMPROVEMENT, build_improvement_methods
from ..services.report_html import report_html
from ..services.report_markdown import build_report_markdown
from ..services.report_language import text as report_text
from ..services.report_load import LoadedReport
from ..services.report_location import default_report_name, report_folder
from ..models import AnalysisError, AnalysisInput
from ..services.plan_analysis import analyze_plan
from ..services.cause_review import serialize_parsed_plan
from ..services.report_causes import build_degradation_causes
from ..services.report_precautions import precaution_items

from .plan_input import LineNumberEditor
from .sql_line_diff import EditorPairDiff
from .sql_rewrite_diff import SqlRewriteDiff
from .report_section import ReportSection,ReportSectionShortcut,fit_height
from .sql_toolbar_style import style_primary_action
from common.sql_highlighter import SqlSyntaxHighlighter
from .report_focus import focus_report_widget
from .object_lookup_controls import ObjectLookupControls


_RATIONALE_TITLE = report_text('rationale')
_CAUSES_TITLE = report_text('causes')
_IMPROVEMENTS_TITLE = report_text('improvements')


def _buffers_summary(total: int | None, hit: int | None, read: int | None) -> str:
    total_text = "?" if total is None else f"{total:,}"
    hit_text = "?" if hit is None else str(hit)
    read_text = "?" if read is None else str(read)
    return f"{total_text} (hit: {hit_text}, read: {read_text})"


def _snapshot_summary(time: str, buffers: str) -> str:
    return f"Time(Sec): {time.removesuffix(' Sec')} | Buffers: {buffers}"


class _ComparisonSide(QWidget):
    set_to_sql_requested = Signal(str, str)
    section_toggled = Signal(str,bool)

    def __init__(self, title: str, font: QFont, parent=None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        side_name = tr('label.before') if title == 'Before' else tr('label.after')
        tone = title.lower()
        self.set_to_sql_button = QPushButton(tr('ui.report.set_to_sql_74f9f337'))
        apply_button_icon(self.set_to_sql_button, 'copy')
        self.set_to_sql_button.setAutoDefault(False)
        self.set_to_sql_button.setToolTip(tr('ui.report.copy_sql_and_execution_plan_to_the_sql_workspace_cd512321', p0=title))
        self.set_to_sql_button.clicked.connect(
            lambda: self.set_to_sql_requested.emit(self.sql_editor.toPlainText(), self.plan_editor.toPlainText())
        )
        self.code_splitter = QSplitter(Qt.Orientation.Vertical)
        self.code_splitter.setChildrenCollapsible(False)
        self.code_splitter.setHandleWidth(7)
        self.sql_editor = LineNumberEditor()
        self.plan_editor = LineNumberEditor()
        self._sql_highlighter = SqlSyntaxHighlighter(self.sql_editor.document())
        self.code_sections={}
        self.copy_buttons={}
        for name, editor in (("SQL", self.sql_editor), ("Execution Plan", self.plan_editor)):
            editable=title=='After' and name=='SQL'
            editor.setReadOnly(not editable)
            if editable:
                editor.space_indent_enabled=True
                editor.setCursorWidth(3)
                editor.setToolTip(tr('report.comparison.edit_after_sql'))
            editor.setFont(font)
            editor.setAccessibleName(tr('ui.report.message_99ecfde5', p0=title, p1=name))
            page=QWidget()
            page_layout=QVBoxLayout(page)
            page_layout.setContentsMargins(0,0,0,0)
            page_layout.setSpacing(0)
            caption=QToolButton()
            caption.setText(f'{side_name} {name}')
            if editable:
                caption.setToolTip(editor.toolTip())
            caption.setCheckable(True)
            caption.setChecked(True)
            caption.setArrowType(Qt.ArrowType.DownArrow)
            caption.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            caption.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
            caption.setCursor(Qt.CursorShape.PointingHandCursor)
            caption.setProperty('sectionTitle',True)
            themed_style(caption,f'QToolButton {{background:transparent;color:@{tone}_fg@;border:none;'
                'padding:3px 8px;text-align:left;font-weight:700;}'
                'QToolButton:hover {color:@accent@;}')
            bar=QFrame()
            bar.setObjectName('codeSectionBar')
            themed_style(bar,f'QFrame#codeSectionBar {{background:@{tone}_bg@;border:1px solid @border@;}}')
            bar_layout=QHBoxLayout(bar)
            bar_layout.setContentsMargins(0,3,6,3)
            bar_layout.setSpacing(6)
            bar_layout.addWidget(caption,1)
            if name=='SQL':
                bar_layout.addWidget(self.set_to_sql_button)
            copy=CopyButton(editor,f'{side_name} {name}')
            self.copy_buttons[name]=copy
            bar_layout.addWidget(copy)
            page_layout.addWidget(bar)
            page_layout.addWidget(editor,1)
            self.code_splitter.addWidget(page)
            self.code_sections[name]=(caption,page,editor)
            caption.toggled.connect(lambda checked,key=name:self._toggle_code_section(key,checked))
        self.code_splitter.setStretchFactor(0,1)
        self.code_splitter.setStretchFactor(1,1)
        self.code_splitter.setSizes([300,340])
        layout.addWidget(self.code_splitter, 1)
        if font_manager() is not None:
            font_manager().changed.connect(self._update_code_heights)

    def _update_code_heights(self):
        for index,(caption,page,_editor) in enumerate(self.code_sections.values()):
            expanded=caption.isChecked()
            bar_height=caption.parentWidget().sizeHint().height()
            page.setMinimumHeight(bar_height+100 if expanded else bar_height)
            page.setMaximumHeight(16777215 if expanded else bar_height)
            self.code_splitter.setStretchFactor(index,1 if expanded else 0)

    def _toggle_code_section(self,name,expanded):
        caption,_page,editor=self.code_sections[name]
        editor.setVisible(expanded)
        caption.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        self._update_code_heights()
        self.code_splitter.setSizes([300 if self.code_sections['SQL'][0].isChecked() else 0,
                                     340 if self.code_sections['Execution Plan'][0].isChecked() else 0])
        self.section_toggled.emit(name,expanded)

    def set_snapshot(self, sql: str, plan: str, summary: str) -> None:
        self.code_sections['SQL'][0].parentWidget().setToolTip(summary)
        for editor, content in ((self.sql_editor, sql), (self.plan_editor, plan)):
            editor.setExtraSelections([])
            editor.setPlainText(content)
            editor.moveCursor(QTextCursor.MoveOperation.Start)
            editor.verticalScrollBar().setValue(0)
            editor.horizontalScrollBar().setValue(0)


class ReportPanel(QWidget):
    load_report_requested = Signal()
    result_comparison_requested = Signal()
    comparison_summary_changed = Signal(str, str)
    snapshot_summaries_changed = Signal(object)
    object_lookup_requested=Signal(str)

    def __init__(self, font: QFont, parent=None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._report_dialog: MarkdownPreviewDialog | None = None
        self._comparison_values = {before: ("?", _buffers_summary(None, None, None)) for before in (True, False)}
        self.comparison_summary = QLabel(self)
        self.comparison_summary.hide()
        self.comparison_summary.setTextFormat(Qt.TextFormat.RichText)
        self.comparison_summary.setWordWrap(False)
        self.comparison_summary.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.comparison_summary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.comparison_summary.setProperty("sectionTitle", True)
        self.generate_report_button = QPushButton(tr('ui.report.generate_report_7ff2ef7d'))
        style_primary_action(self.generate_report_button, 'file-export')
        self.generate_report_button.setAutoDefault(False)
        self.generate_report_button.setToolTip(tr('ui.report.generate_tuning_report_46b4e6e0'))
        self.generate_report_button.setAccessibleName(tr('ui.report.generate_tuning_report_bf9c9dea'))
        self.generate_report_button.clicked.connect(self._generate_report)
        self.load_report_button = QPushButton(tr('ui.report.load_report_64adaa08'))
        apply_button_icon(self.load_report_button, 'file-import')
        self.load_report_button.setAutoDefault(False)
        self.load_report_button.setToolTip(tr('ui.report.load_a_markdown_or_html_tuning_report_and_restor_a27b39a4'))
        self.load_report_button.clicked.connect(lambda _checked=False: self.load_report_requested.emit())
        self._update_comparison_summary()
        self.improvement_rationale_editor = BulletListEditor()
        self.improvement_rationale_editor.setToolTip(tr('ui.report.enter_the_reasons_for_improving_performance_as_b_1566d54b'))
        self.performance_cause_editor = BulletListEditor()
        self.precautions_editor = BulletListEditor()
        self.precautions_editor.set_bullet_items(precaution_items())
        self.precautions_editor.setReadOnly(True)
        self._result_check, self._result_check_sql = (), None
        self._before_revision = 0
        self._before_parsed_plan = ""
        self._before_slow_elements: tuple[str, ...] = ()
        self._causes_revision = 0
        self.performance_cause_editor.document().contentsChanged.connect(self._causes_changed)
        self.improvement_method_editor = SectionBulletEditor(IMPROVEMENT_SECTIONS, empty_text=NO_IMPROVEMENT)
        self._after_revision = 0
        self._improvements_revision = 0
        self.improvement_method_editor.document().contentsChanged.connect(self._improvements_changed)
        self.comparison = QWidget()
        comparison_layout = QVBoxLayout(self.comparison)
        comparison_layout.setContentsMargins(0, 0, 0, 0)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(7)
        self.before = _ComparisonSide("Before", font)
        self.after = _ComparisonSide("After", font)
        self.after.sql_editor.document().contentsChanged.connect(self._after_sql_changed)
        for side in (self.before, self.after):
            side.sql_editor.document().contentsChanged.connect(self._drop_outdated_result_check)
        self._syncing_comparison_split=False
        self._syncing_comparison_sections=False
        for source,target in ((self.before,self.after),(self.after,self.before)):
            source.code_splitter.splitterMoved.connect(
                lambda *_args,source=source,target=target:self._sync_comparison_heights(source,target))
            source.section_toggled.connect(
                lambda name,expanded,target=target:self._toggle_comparison_section(target,name,expanded))
        self._sql_diff = EditorPairDiff(self.before.sql_editor, self.after.sql_editor, self)
        self._plan_diff = EditorPairDiff(self.before.plan_editor, self.after.plan_editor, self)
        splitter.addWidget(self.before)
        splitter.addWidget(self.after)
        splitter.setChildrenCollapsible(False)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([600, 600])
        comparison_layout.addWidget(splitter,1)
        self.basic_info_editor = XmlInputForm(editable_resource_path("basicinfoinput.json"),
                                               locale=catalog.locale, scrollable=False)
        try:
            initial_columns = read_ui_settings(SETTINGS_PATH).get('report_input_columns', 3)
        except (OSError, ValueError):
            initial_columns = 3
        if type(initial_columns) is not int or initial_columns not in (1, 2, 3):
            initial_columns = 3
        self.basic_info_editor.set_columns(initial_columns)
        self.basic_info = ReportSection(self.basic_info_editor.title, self.basic_info_editor)
        self.basic_info_editor.title_changed.connect(self.basic_info.set_title)
        header = self.basic_info.header_actions
        self.basic_columns_combo = QComboBox()
        self.basic_columns_combo.setAccessibleName(tr('ui.report.basic_information_column_count_cd8079e1'))
        self.basic_columns_combo.setToolTip(tr('ui.report.choose_the_number_of_input_fields_per_row_6d80882b'))
        for columns in (1, 2, 3):
            self.basic_columns_combo.addItem(tr('report.one_column') if columns == 1 else tr('report.many_columns', count=columns), columns)
        self.basic_columns_combo.setCurrentIndex(self.basic_columns_combo.findData(initial_columns))
        self.basic_columns_combo.currentIndexChanged.connect(self._set_basic_columns)
        header.addWidget(self.basic_columns_combo)
        self.edit_basic_xml_button = QPushButton(tr('report.edit_form'))
        apply_button_icon(self.edit_basic_xml_button, 'code')
        self.edit_basic_xml_button.setAutoDefault(False)
        self.edit_basic_xml_button.setToolTip(tr('report.edit_form_hint'))
        self.edit_basic_xml_button.clicked.connect(self.basic_info_editor.edit_template)
        header.addWidget(self.edit_basic_xml_button)
        for control in (self.basic_columns_combo, self.edit_basic_xml_button):
            self.basic_info.toggle.toggled.connect(control.setVisible)
        analysis = QWidget()
        analysis_layout = QVBoxLayout(analysis)
        analysis_layout.setContentsMargins(0, 0, 0, 0)
        analysis_layout.setSpacing(12)
        for title, editor in (
            (_RATIONALE_TITLE, self.improvement_rationale_editor),
            (_CAUSES_TITLE, self.performance_cause_editor),
            (_IMPROVEMENTS_TITLE, self.improvement_method_editor),
            (report_text('precautions'), self.precautions_editor),
        ):
            field = QWidget()
            field_layout = QVBoxLayout(field)
            field_layout.setContentsMargins(0,0,0,0)
            field_layout.setSpacing(4)
            if editor is self.precautions_editor:
                # Fixed guidance; only this one is worth folding.
                label=self.precautions_toggle=QToolButton()
                label.setCheckable(True)
                label.setArrowType(Qt.ArrowType.RightArrow)
                label.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
                label.setCursor(Qt.CursorShape.PointingHandCursor)
                label.toggled.connect(editor.setVisible)
                label.toggled.connect(lambda checked:self.precautions_toggle.setArrowType(
                    Qt.ArrowType.DownArrow if checked else Qt.ArrowType.RightArrow))
                themed_style(label,'QToolButton {background:transparent;border:none;color:@text@;'
                    'font-weight:600;padding:2px 0;text-align:left;} QToolButton:hover {color:@accent@;}')
                editor.hide()
            else:
                label=QLabel()
                themed_style(label,'color:@text@;font-weight:600;padding:2px 0;')
            label.setText(title)
            label.setAccessibleName(title)
            label.setProperty('sectionTitle',True)
            editor.setAccessibleName(title)
            fit_height(editor,56,360)
            field_layout.addWidget(label,0,Qt.AlignmentFlag.AlignLeft)
            field_layout.addWidget(editor)
            analysis_layout.addWidget(field)
        self.comparison.setMinimumHeight(660)
        self.comparison.setMaximumHeight(840)
        self.reference_text = QPlainTextEdit()
        self._ai_reference = ''
        self.reference_text.setReadOnly(False)
        self.reference_text.setCursorWidth(3)
        self.reference_text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.reference_text.setMinimumHeight(120)
        self.reference_text.setMaximumHeight(180)
        apply_code_font(self.reference_text)
        self.reference_text.setAccessibleName(tr('ui.report.reference_text_76427c6a'))
        self.ai_tuning_editor = BulletListEditor()
        self.ai_tuning_editor.setAccessibleName(report_text('ai_tuning'))
        fit_height(self.ai_tuning_editor,56,480)
        self.sections = {
            'basic': self.basic_info,
            'analysis': ReportSection(report_text('analysis'), analysis),
            'comparison': ReportSection(tr('report.comparison_section'), self.comparison),
            'reference': ReportSection(report_text('reference'), self.reference_text),
            'ai_tuning': ReportSection(report_text('ai_tuning'), self.ai_tuning_editor),
        }
        self.ai_write_button = QPushButton(tr('report.ai.write'))
        self.ai_write_button.setAutoDefault(False)
        self.ai_write_button.setToolTip(tr('report.ai.hint'))
        apply_button_icon(self.ai_write_button, 'sparkles')
        self.sections['analysis'].header_actions.addWidget(self.ai_write_button)
        self.result_compare_button = QPushButton(msg('결과 비교'))
        self.result_compare_button.setAutoDefault(False)
        self.result_compare_button.setToolTip(msg('개선 전후 SQL을 실행해 결과가 같은지 비교합니다. 필요할 때만 누르세요.'))
        self.result_compare_button.clicked.connect(lambda _checked=False: self.result_comparison_requested.emit())
        self.sections['comparison'].header_actions.addWidget(self.result_compare_button)
        self.comparison_expand_button=QPushButton(tr('report.workspace.expand_comparison'))
        self.comparison_expand_button.setAutoDefault(False)
        self.comparison_expand_button.clicked.connect(lambda:focus_report_widget(
            self.comparison,tr('report.comparison_section'),self.window(),on_restore=self._update_comparison_height))
        self.sections['comparison'].header_actions.addWidget(self.comparison_expand_button)
        self.reference_object_controls=ObjectLookupControls()
        self.reference_object_controls.search_button.clicked.connect(
            lambda:self.object_lookup_requested.emit(self.reference_object_controls.input.text()))
        self.reference_object_controls.input.returnPressed.connect(
            lambda:self.object_lookup_requested.emit(self.reference_object_controls.input.text()))
        self.sections['reference'].header_actions.addWidget(self.reference_object_controls,0,Qt.AlignmentFlag.AlignVCenter)
        self.sections['reference'].toggle.setChecked(False)
        self.reference_text.textChanged.connect(self._update_reference_summary)
        self._update_reference_summary()
        self.sections['ai_tuning'].toggle.setChecked(False)
        self.ai_tuning_editor.textChanged.connect(self._update_ai_tuning_summary)
        self._update_ai_tuning_summary()
        toolbar=panel_header()
        toolbar_layout=QHBoxLayout(toolbar)
        toolbar_layout.setContentsMargins(8,4,8,4)
        toolbar_layout.setSpacing(6)
        self._shortcuts={}
        for name in self.sections:
            shortcut=self._shortcuts[name]=ReportSectionShortcut(tr('report.workspace.nav.'+name),
                self.sections[name].toggle.text()+'\n'+tr('report.workspace.nav.hint'))
            shortcut.clicked.connect(lambda _checked=False,target=name:self.scroll_to_section(target))
            shortcut.double_clicked.connect(lambda target=name:self.focus_section(target))
            toolbar_layout.addWidget(shortcut)
        toolbar_layout.addStretch()
        toolbar_layout.addWidget(header_separator())
        toolbar_layout.addWidget(self.load_report_button)
        toolbar_layout.addWidget(self.generate_report_button)
        layout.addWidget(toolbar)
        page = QWidget()
        flow = QVBoxLayout(page)
        flow.setContentsMargins(0, 8, 0, 12)
        flow.setSpacing(12)
        flow.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        for section in self.sections.values():
            flow.addWidget(section)
        flow.addStretch(1)
        self.scroll_area = QScrollArea()
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setWidget(page)
        layout.addWidget(self.scroll_area, 1)
        self._target_section=None
        bar=self.scroll_area.verticalScrollBar()
        bar.valueChanged.connect(self._mark_current_section)
        bar.rangeChanged.connect(self._mark_current_section)
        self._mark_current_section()
        self._update_comparison_summary()

    def focus_section(self,name):
        for key,section in self.sections.items():
            section.toggle.setChecked(key==name)
        self.scroll_to_section(name)

    def _mark_current_section(self,*_):
        """Show in the toolbar which section is being read."""
        position=self.scroll_area.verticalScrollBar().value()
        if self._target_section is not None and self._target_section[1]==position:
            current=self._target_section[0]  # A short last section cannot reach the top.
        else:
            self._target_section=None
            limit=position+self.scroll_area.viewport().height()//3
            current=next(iter(self.sections))
            for name,section in self.sections.items():
                if section.y()<=limit:
                    current=name
        for name,shortcut in self._shortcuts.items():
            shortcut.set_current(name==current)

    def scroll_to_section(self, name):
        section = self.sections[name]
        section.expand()
        def move_to_heading():
            page=self.scroll_area.widget()
            page.layout().activate()
            top=section.mapTo(page,QPoint(0,0)).y()
            bar=self.scroll_area.verticalScrollBar()
            bar.setValue(max(0,top-8))
            self._target_section=(name,bar.value())
            self._mark_current_section()
        QTimer.singleShot(0,move_to_heading)

    def _sync_comparison_heights(self,source,target):
        if self._syncing_comparison_split:
            return
        self._syncing_comparison_split=True
        try:
            target.code_splitter.setSizes(source.code_splitter.sizes())
        finally:
            self._syncing_comparison_split=False

    def _toggle_comparison_section(self,target,name,expanded):
        if self._syncing_comparison_sections:
            return
        self._syncing_comparison_sections=True
        try:
            target.code_sections[name][0].setChecked(expanded)
            self._update_comparison_height()
        finally:
            self._syncing_comparison_sections=False

    def _update_comparison_height(self):
        if self.comparison.property('reportFocusActive'):
            return
        count=sum(caption.isChecked() for caption,_page,_editor in self.before.code_sections.values())
        minimum,maximum=((120,160),(400,560),(660,840))[count]
        self.comparison.setMinimumHeight(minimum)
        self.comparison.setMaximumHeight(maximum)

    def _update_reference_summary(self):
        count=sum(bool(line.strip()) for line in self.reference_text.toPlainText().splitlines())
        self.sections['reference'].set_summary(tr('report.workspace.reference_lines',count=count)
            if count else tr('report.workspace.empty'))

    def _update_ai_tuning_summary(self):
        filled = bool(self.ai_tuning_editor.toPlainText().strip())
        self.sections['ai_tuning'].set_summary('' if filled else tr('report.workspace.empty'))

    def _set_basic_columns(self, _index):
        columns = self.basic_columns_combo.currentData()
        if type(columns) is not int or columns not in (1, 2, 3):
            return
        self.basic_info_editor.set_columns(columns)
        try:
            update_ui_settings(SETTINGS_PATH, {'report_input_columns': columns})
        except (OSError, ValueError):
            QMessageBox.warning(self, tr('ui.report.input_info_5fcb2e4f'), tr('ui.report.column_layout_save_failed'))

    def set_snapshot(
        self, *, before: bool, sql: str, plan: str, summary: str,
        execution_time_ms: float | None = None, total_buffers: int | None = None,
        buffers_hit: int | None = None, buffers_read: int | None = None,
        degradation_causes: tuple[str, ...] | None = None,
        parsed_plan: str = "",
    ) -> None:
        side = self.before if before else self.after
        buffers_value = _buffers_summary(total_buffers, buffers_hit, buffers_read)
        time_value = "?" if execution_time_ms is None else f"{execution_time_ms / 1000:.3f} Sec"
        summary = _snapshot_summary(time_value, buffers_value) if summary else ""
        if before:
            self._before_revision += 1
            self._before_parsed_plan = parsed_plan
            self._before_slow_elements = degradation_causes or ()
        else:
            self._after_revision += 1
            self.basic_info_editor.set_text_value(
                "tuning_id", default_report_name()
            )
        side.set_snapshot(sql, plan, summary)
        if before and degradation_causes is not None:
            self.performance_cause_editor.set_bullet_items(degradation_causes)
        elif not before:
            improvements = build_improvement_methods(sql)
            self.improvement_method_editor.replace_section_items(IMPROVEMENT_SECTIONS[0], improvements)
        self._comparison_values[before] = (time_value, buffers_value)
        self._update_comparison_summary()

    def _causes_changed(self) -> None:
        self._causes_revision += 1

    def _improvements_changed(self) -> None:
        self._improvements_revision += 1

    def _after_sql_changed(self) -> None:
        self._after_revision += 1

    def _compared_sql(self) -> tuple[str, str]:
        return self.before.sql_editor.toPlainText(), self.after.sql_editor.toPlainText()

    def set_result_check(self, entries) -> None:
        """Outcome of comparing the results, kept only as long as both SQL stay as compared."""
        self._result_check = tuple(entries)
        self._result_check_sql = self._compared_sql() if self._result_check else None
        self.sections['comparison'].set_summary(self._result_check[0][0] if self._result_check else '')

    def _drop_outdated_result_check(self) -> None:
        if self._result_check and self._compared_sql() != self._result_check_sql:
            self.set_result_check(())

    @property
    def improvements_revision(self) -> tuple[int, int]:
        return self._after_revision, self._improvements_revision

    @property
    def causes_revision(self) -> tuple[int, int]:
        return self._before_revision, self._causes_revision

    def causes_source(self) -> CausePolishSource:
        return CausePolishSource(
            sql=self.before.sql_editor.toPlainText(),
            plan=self.before.plan_editor.toPlainText(),
            items=self.performance_cause_editor.bullet_items(),
            parsed_plan=self._before_parsed_plan,
            slow_elements=self._before_slow_elements,
            reference_info=self.reference_text.toPlainText(),
        )

    def improvements_source(self) -> CausePolishSource:
        return CausePolishSource(
            sql=self.after.sql_editor.toPlainText(), plan="",
            items=self.improvement_method_editor.editable_bullet_items(include_empty=False),
        )

    def apply_polished_causes(self, items: tuple[str, ...]) -> None:
        self.performance_cause_editor.replace_bullet_texts(items)

    def apply_polished_improvements(self, items: tuple[str, ...]) -> None:
        self.improvement_method_editor.replace_editable_bullet_texts(items, include_empty=False)

    def has_tuning_content(self) -> bool:
        """Whether automatic tuning would replace something already in the report."""
        editors = (self.before.sql_editor, self.before.plan_editor, self.after.sql_editor, self.after.plan_editor,
                   self.performance_cause_editor, self.ai_tuning_editor)
        texts = [editor.toPlainText() for editor in editors]
        texts += self.improvement_method_editor.editable_bullet_items(include_empty=False)
        return any(text.strip() for text in texts)

    def _set_ai_tuning(self, entries) -> None:
        self.ai_tuning_editor.set_bullet_items(tuple(text for text, _indent in entries),
                                               indents=tuple(indent for _text, indent in entries))
        self.ai_tuning_editor.moveCursor(QTextCursor.MoveOperation.Start)
        self.sections['ai_tuning'].toggle.setChecked(bool(entries))

    def apply_auto_tuning(self, *, causes, improvements, indexes, process, reference='') -> None:
        """Fill in the AI's findings after both sides are registered; user-written fields stay."""
        if causes:
            self.performance_cause_editor.set_bullet_items(causes)
        self.improvement_method_editor.replace_section_items(IMPROVEMENT_SECTIONS[0], improvements)
        self.improvement_method_editor.replace_section_items(IMPROVEMENT_SECTIONS[1], indexes)
        self._set_ai_tuning(process)
        # Replace the list of an earlier tuning, but keep what the user wrote or added.
        current = self.reference_text.toPlainText()
        if self._ai_reference and self._ai_reference in current:
            self.reference_text.setPlainText(current.replace(self._ai_reference, '', 1).strip('\n'))
        self._ai_reference = reference
        self.append_reference_text(reference)

    def restore_report(self, report: LoadedReport) -> tuple[str, ...]:
        values = self.basic_info_editor.prepare_labeled_values(report.basic_info)
        time_parts = re.split(r"\s*(?:→|->)\s*", values.get("time_comparison", ""))
        buffer_parts = re.split(r"\s*(?:→|->)\s*", values.get("buffers_comparison", ""))
        before_result = None
        for index, (side, sql, plan) in enumerate((
            (self.before, report.before_sql, report.before_plan),
            (self.after, report.after_sql, report.after_plan),
        )):
            try:
                result = analyze_plan(AnalysisInput(sql_text=sql, plan_text=plan, dbms="postgresql", version=None))
            except AnalysisError:
                result = None
            meta = result.meta if result is not None else None
            time = "?" if meta is None or meta.execution_time_ms is None else f"{meta.execution_time_ms / 1000:.3f} Sec"
            buffers = _buffers_summary(
                meta.total_buffers if meta else None,
                meta.total_buffers_hit if meta else None,
                meta.total_buffers_read if meta else None,
            )
            if len(time_parts) == 2:
                restored = time_parts[index].strip().removesuffix(" Sec")
                time = restored + " Sec" if restored not in ("", "?", "—") else "?"
            if len(buffer_parts) == 2:
                buffers = buffer_parts[index].strip() or _buffers_summary(None, None, None)
            side.set_snapshot(sql, plan, _snapshot_summary(time, buffers))
            self._comparison_values[index == 0] = (time, buffers)
            if index == 0:
                before_result = result
        self._before_revision += 1
        self._after_revision += 1
        self._before_parsed_plan = serialize_parsed_plan(before_result)
        self._before_slow_elements = build_degradation_causes(before_result)
        for editor, entries in (
            (self.improvement_rationale_editor, report.rationale),
            (self.performance_cause_editor, report.causes),
            (self.improvement_method_editor, report.improvements),
        ):
            editor.set_bullet_items(tuple(text for text, _indent in entries), indents=tuple(indent for _text, indent in entries))
        self._set_ai_tuning(report.ai_tuning)
        self.set_result_check(report.result_check)
        self.reference_text.setPlainText(report.reference_info)
        self._ai_reference = ''
        self.reference_text.moveCursor(QTextCursor.MoveOperation.Start)
        self.reference_text.verticalScrollBar().setValue(0)
        self._update_comparison_summary()
        # Keep the report's literal basic values, including manually edited comparisons.
        self.basic_info_editor.set_values(values)
        self.scroll_to_section('basic')
        known_labels = self.basic_info_editor.recognized_report_labels()
        return tuple(label for label in report.basic_info if label not in known_labels)

    def report_document(self) -> tuple[str, str]:
        """The file name chosen by the user, if any, and the report as Markdown."""
        return self.basic_info_editor.values().get("tuning_id", ""), build_report_markdown(
            basic_info=self.basic_info_editor.labeled_values(),
            rationale=self.improvement_rationale_editor.bullet_entries(),
            causes=self.performance_cause_editor.bullet_entries(),
            improvements=self.improvement_method_editor.bullet_entries(),
            before_sql=self.before.sql_editor.toPlainText(),
            before_plan=self.before.plan_editor.toPlainText(),
            after_sql=self.after.sql_editor.toPlainText(),
            after_plan=self.after.plan_editor.toPlainText(),
            reference_info=self.reference_text.toPlainText(),
            ai_tuning=self.ai_tuning_editor.bullet_entries(),
            result_check=self._result_check,
            locale=catalog.locale,
        )

    def _generate_report(self) -> None:
        export_name, markdown = self.report_document()
        export_name = export_name or default_report_name()
        if self._report_dialog is None:
            self._report_dialog = MarkdownPreviewDialog(report_text('title'), markdown, self.window(), export_name=export_name, html_export=report_html,
                                                        export_folder=lambda: report_folder(SETTINGS_PATH))
        else:
            self._report_dialog.set_markdown(markdown, export_name=export_name)
        before, after = (side.sql_editor.toPlainText() for side in (self.before, self.after))
        comparison = None
        if before.strip() and after.strip():
            comparison = SqlRewriteDiff(before, after, self.before.sql_editor.font(), titles=(msg('개선 전'), msg('개선 후')))
        self._report_dialog.set_comparison(msg('SQL 비교'), comparison)
        # Bring back a minimized window; a maximized one stays maximized.
        self._report_dialog.setWindowState(self._report_dialog.windowState() & ~Qt.WindowState.WindowMinimized)
        self._report_dialog.show()
        self._report_dialog.raise_()
        self._report_dialog.activateWindow()

    def clear(self) -> None:
        if self._report_dialog is not None:
            self._report_dialog.close()
            self._report_dialog.deleteLater()
            self._report_dialog = None
        for side in (self.before, self.after):
            side.set_snapshot("", "", "")
        self._before_revision += 1
        self._after_revision += 1
        self._before_parsed_plan = ""
        self._before_slow_elements = ()
        self.improvement_rationale_editor.set_bullet_items(())
        self.performance_cause_editor.set_bullet_items(())
        self.improvement_method_editor.set_bullet_items(
            tuple(text for title in IMPROVEMENT_SECTIONS for text in (title, NO_IMPROVEMENT)),
            indents=(1, 2) * len(IMPROVEMENT_SECTIONS),
        )
        self._set_ai_tuning(())
        self.set_result_check(())
        for editor in (self.improvement_rationale_editor, self.performance_cause_editor, self.improvement_method_editor,
                       self.ai_tuning_editor):
            editor.document().clearUndoRedoStacks()
        self.reference_text.clear()
        self._ai_reference = ''
        self.reference_object_controls.input.clear()
        self.basic_info_editor.reset_to_defaults()
        self._comparison_values = {before: ("?", _buffers_summary(None, None, None)) for before in (True, False)}
        self._update_comparison_summary()
        for section in self.sections.values():
            section.expand()
        self.sections['reference'].toggle.setChecked(False)
        self.sections['ai_tuning'].toggle.setChecked(False)
        self.precautions_toggle.setChecked(False)
        for side in (self.before,self.after):
            for caption,_page,_editor in side.code_sections.values():
                caption.setChecked(True)
            side.code_splitter.setSizes([300,340])
        self._update_comparison_height()
        self.scroll_area.verticalScrollBar().setValue(0)

    def begin_shutdown(self) -> None:
        if self._report_dialog is not None:
            self._report_dialog.close()

    def snapshot_summaries(self) -> dict:
        return dict(self._comparison_values)

    def _update_comparison_summary(self) -> None:
        before_time, before_buffers = self._comparison_values[True]
        after_time, after_buffers = self._comparison_values[False]
        sides = f"{tr('label.before')} → {tr('label.after')}"
        text = (
            f"{sides}   Time {before_time} → {after_time} · Buffers {before_buffers} → {after_buffers}"
        )
        formatted = (
            f"<b>{escape(sides)}</b>&nbsp;&nbsp;&nbsp;"
            f"<b>Time</b>&nbsp;{escape(before_time)} → {escape(after_time)}"
            "&nbsp;&nbsp;·&nbsp;&nbsp;"
            f"<b>Buffers</b>&nbsp;{escape(before_buffers)} → {escape(after_buffers)}"
        )
        self.comparison_summary.setText(formatted)
        self.comparison_summary.setToolTip(
            tr('ui.report.values_registered_by_set_before_set_after_time_s_68d64a2b', p0=text)
        )
        self.comparison_summary_changed.emit(formatted, self.comparison_summary.toolTip())
        self.snapshot_summaries_changed.emit(self.snapshot_summaries())
        if hasattr(self, "basic_info_editor"):
            self.basic_info_editor.set_constant_values({
                "SQLTIME": f"{before_time.removesuffix(' Sec')} → {after_time.removesuffix(' Sec')}",
                "SQLBUFFERS": f"{before_buffers} → {after_buffers}",
            })

    def append_reference_text(self, text: str) -> None:
        if text:
            separator = "\n" if not self.reference_text.document().isEmpty() else ""
            self.reference_text.appendPlainText(separator + text)
            self.sections['reference'].expand()
