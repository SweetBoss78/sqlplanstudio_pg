"""SQL checklist worker and grouped result dialog."""

from .i18n import tr, action as ui_action

from collections import Counter
from html import escape

from PySide6.QtCore import Qt, QSize, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QPainter
from common.ai_dispatch import ai_mode_labels
from common.ui_theme import theme_color, themed_style, on_theme_changed
from PySide6.QtWidgets import QAbstractItemView, QButtonGroup, QDialog, QFrame, QHeaderView, QHBoxLayout, QInputDialog, QLabel, QMessageBox, QScrollArea, QToolButton, QTreeWidget, QTreeWidgetItem, QTextBrowser, QVBoxLayout, QWidget

from common.ai_text import AITextError
from common.ui_ai_worker import AIRequestWorker
from .icons import DialogFooter, icon
from .sql_toolbar_style import style_primary_action
from common.ui_ai_progress import show_ai_progress
from common.ui_ai_preflight import ensure_ai_request
from common.ui_fonts import font_manager, set_font_role
from common.sql_highlighter import sql_token_spans
from .sql_check_fonts import bind_document_fonts, match_snapshot_line_spacing
from common.ui_panels import PANEL_HEADER_HEIGHT, panel_header
from ..services.sql_check import check_sql
from ..services.sql_check_methods import require_checker_method
from .sql_check_explanation import SqlCheckExplanationWorker
from .sql_check_annotations import SqlCheckAnnotations
from .sql_check_combo import paint_pill
from .sql_check_detail import detail_html
from .sql_check_review_snapshot import render_review_snapshot
from .plan_input import LineNumberEditor
from .sql_check_workspace import CheckerSqlWorkspace
from .sql_check_snapshot_browser import CheckSnapshotBrowser
from .sql_check_initial_labels import initial_model_label, initial_confidence_hint, initial_verdict_label
from PySide6.QtWidgets import QMenu, QStyle, QStyleOptionViewItem, QStyledItemDelegate, QSplitter
from PySide6.QtWidgets import QSizePolicy


class VerdictDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        option = QStyleOptionViewItem(option)
        option.state &= ~(QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_HasFocus)
        pills = index.data(int(Qt.ItemDataRole.UserRole) + 2)
        if pills:
            self.initStyleOption(option, index)
            option.text = ''
            option.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, option, painter, option.widget)
            painter.save()
            painter.setClipRect(option.rect)
            painter.setFont(option.font)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            x = option.rect.left() + 6
            for text, role, *background in pills:
                x = paint_pill(painter, x, option.rect.center().y(), text, role,
                               alpha=65 if index.column() == 1 else 28,
                               background_role=background[0] if background else None)
            painter.restore()
            return
        super().paint(painter, option, index)

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        pills = index.data(int(Qt.ItemDataRole.UserRole) + 2)
        if pills:
            self.initStyleOption(option, index)
            metrics = option.fontMetrics
            size.setWidth(12 + sum(metrics.horizontalAdvance(pill[0]) + 22 for pill in pills))
            size.setHeight(max(size.height(), metrics.height() + 12))
        return size

CHECKER_SOURCE_URL = 'https://app.notion.com/p/sweet-data-story/SQL-CHECKER-404d0a5219e48012b733c147dfb57fc8'

class SqlCheckWorker(AIRequestWorker):
    progress_changed = Signal(str)

    def __init__(self, profile, sql, config, parent=None, *, object_information="", method='jev'):
        super().__init__(parent)
        self._profile = profile
        self.sql, self.config = sql, config
        self.object_information = object_information
        self.method = method
        self.model = require_checker_method(profile, method).model
        self.result = None
        self.error = ""

    def run(self):
        try:
            self.result = check_sql(self._profile, self.sql, self.config,
                                    object_information=self.object_information,
                                    progress=self.progress_changed.emit, method=self.method,
                                    **self.request_options)
        except AITextError as error:
            self.error = str(error)
        except Exception:
            self.error = tr('checker.initial.failed')
        finally:
            self.finish_request()
            self._profile = None


class SqlCheckDialog(QDialog):
    review_mode_changed = Signal(bool)
    main_sql_line_requested = Signal(int)
    apply_sql_requested = Signal(str)

    def __init__(self, sql, config, result, font, parent=None, *, object_information="",
                 profile=None, metadata_report=None):
        super().__init__(parent)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self._profile, self._sql, self._config = profile, sql, config
        self._snapshot_tokens = sql_token_spans(sql.splitlines())
        self._object_information, self._font = object_information, font
        self.metadata_report = metadata_report or {'requested': False, 'detected': 0,
                                                   'tables': 0, 'columns': 0, 'indexes': 0,
                                                   'failed': []}
        self._explanation_worker = None
        self._explanation_buttons = []
        self._explanation_button_map = {}
        self._completed_modes = set()
        self._detail_results = {}
        self._batch_queue = []
        self._batch_active = False
        self._batch_total = 0
        self._batch_mode = False
        self._answers = result['answers']
        self.review_mode = False
        self._full_geometry = None
        self._review_geometry = None
        self._full_sizes = None
        self.can_restore = lambda: True
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self._initial_fit_scheduled = False
        self.setWindowTitle(tr('ui.sql_check.ai_sql_check_sql_reminder_cefbe7cc'))
        self.resize(980, 760)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)
        choices = {choice["id"]: choice for choice in config["choices"]}
        counts = Counter(answer["choice"] for answer in result["answers"].values())
        intro = QFrame()
        intro.setObjectName('checkerIntro')
        intro_layout = QVBoxLayout(intro)
        intro_layout.setContentsMargins(12, 10, 12, 10)
        intro_layout.setSpacing(6)
        title_row = QHBoxLayout()
        title = QLabel(tr('ui.plan_input.ai_sql_check_0540c9be'))
        title.setProperty('sectionTitle', True)
        title_row.addWidget(title)
        title_row.addStretch()
        model = QLabel(initial_model_label(result))
        model.setTextFormat(Qt.TextFormat.PlainText)
        model.setWordWrap(True)
        model.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        model.setToolTip(tr('checker.cli.confidence_hint' if result.get('method') == 'cli'
                            else 'checker.jev.confidence_hint'))
        title_row.addWidget(model, 1)
        intro_layout.addLayout(title_row)
        description = QLabel(tr(
            'checker.intro',
            link='<a href="' + CHECKER_SOURCE_URL + '">SQL CHECKER</a>'))
        description.setTextFormat(Qt.TextFormat.RichText)
        description.setWordWrap(True)
        description.setOpenExternalLinks(True)
        description.setToolTip(tr('checker.source_link'))
        intro_layout.addWidget(description)
        themed_style(intro, 'QFrame#checkerIntro { background: @header@; border: 1px solid @border@; border-radius: 0; }')
        themed_style(model, 'color: @secondary@; background: transparent;')
        themed_style(description, 'color: @secondary@; background: transparent;')
        layout.addWidget(intro)
        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.HLine)
        divider.setFrameShadow(QFrame.Shadow.Plain)
        layout.addWidget(divider)
        self._intro_widgets = (intro, divider)
        results_page = QWidget()
        results_layout = QVBoxLayout(results_page)
        results_layout.setContentsMargins(12, 8, 12, 12)
        results_layout.setSpacing(8)
        metadata_note = QFrame()
        metadata_note.setObjectName('checkerMetadataNote')
        metadata_note_layout = QVBoxLayout(metadata_note)
        metadata_note_layout.setContentsMargins(10, 7, 10, 7)
        metadata_note_layout.setSpacing(3)
        report = self.metadata_report
        summary = (tr('checker.metadata_summary', p0=report['detected'], p1=report['tables'],
                      p2=report['columns'], p3=report['indexes']) if report['requested']
                   else tr('checker.metadata_sql_only'))
        metadata_note_layout.addWidget(QLabel(summary))
        if report['failed']:
            failure_note = QLabel(tr('checker.metadata_failed', p0=', '.join(report['failed'])))
            failure_note.setWordWrap(True)
            themed_style(failure_note, 'color: @warning_text@; background: transparent;')
            metadata_note_layout.addWidget(failure_note)
        themed_style(metadata_note, 'QFrame#checkerMetadataNote { background: @header@; '
                     'border: 1px solid @border@; }')
        results_layout.addWidget(metadata_note)
        results_layout.addWidget(self._build_verdict_filters(choices, counts))
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr('ui.sql_check.rule_checklist_item_95022b40'), tr('ui.sql_check.verdict_8bd39bb7'), tr('ui.sql_check.choice_probability_bd0b4a1c'), tr('checker.ai_explanation'), tr('checklist.impact'), tr('checker.item_detail')])
        self.tree.setColumnCount(7)
        self.tree.headerItem().setText(1, tr('checker.initial_verdict'))
        self.tree.headerItem().setText(3, tr('checker.ai_analysis_action'))
        self.tree.setColumnHidden(2, True)
        self.tree.setColumnHidden(5, True)
        self.tree.setColumnHidden(6, True)
        self.tree.setColumnHidden(3, True)
        for visual, logical in enumerate((0, 4, 1, 3, 6, 2, 5)):
            self.tree.header().moveSection(self.tree.header().visualIndex(logical), visual)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.tree.setItemDelegate(VerdictDelegate(self.tree))
        self.tree.setColumnWidth(0, 480)
        for column in (1, 2, 4):
            self.tree.setColumnWidth(column, 110)
        self.tree.setColumnWidth(3, 170)
        self.tree.setColumnWidth(5, 120)
        self.empty_results = QLabel(tr('ui.sql_check.no_verdict_matches'))
        self.empty_results.hide()
        results_layout.addWidget(self.empty_results)
        self._answer_rows = []
        self._row_titles = {}
        for section in config["sections"]:
            for item in section["items"]:
                answer = result["answers"][item["id"]]
                selected = answer["choice"]
                excluded = not item.get('auto_check', True)
                rule = item.get('rule_id', item['id'])
                verdict = initial_verdict_label(answer)
                row = QTreeWidgetItem(self.tree, [f"{rule}. {item['title']}", verdict])
                row.setToolTip(1, initial_confidence_hint(answer))
                rule_cell = QWidget()
                rule_cell.setObjectName('checkerRuleCell')
                themed_style(rule_cell, 'QWidget#checkerRuleCell { background: '
                             + ('@review_bg@' if selected == 'review_needed' else '@panel@')
                             + '; border: none; }')
                rule_layout = QHBoxLayout(rule_cell)
                rule_layout.setContentsMargins(5, 2, 5, 2)
                rule_layout.setSpacing(7)
                required = item.get('check_level') == '필수'
                level_tag = QLabel(tr('checker.level_required' if required else 'checker.level_recommended'))
                level_role = 'accent' if required else 'secondary'
                level_bg = 'selection' if required else 'header'
                themed_style(level_tag, f'QLabel {{ color: @{level_role}@; background: @{level_bg}@; '
                             f'border: 1px solid @{level_role}@; border-radius: 9px; padding: 1px 7px; }}')
                rule_layout.addWidget(level_tag)
                title_label = QLabel(f"{rule}. {item['title']}")
                # Embedded cell widgets must shrink with their column, or a
                # long rule title can paint over the impact-type pills.
                title_label.setMinimumWidth(0)
                title_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                title_label.setToolTip(title_label.text())
                themed_style(title_label, 'color: @text@; background: transparent;')
                rule_layout.addWidget(title_label, 1)
                info_button = QToolButton()
                info_button.setIcon(icon('info-circle'))
                info_button.setIconSize(QSize(16, 16))
                info_button.setFixedSize(26, 26)
                info_button.setCursor(Qt.CursorShape.PointingHandCursor)
                info_button.setToolTip(tr('checker.view_detail'))
                info_button.setAccessibleName(tr('checker.view_detail') + ': ' + title_label.text())
                info_button.clicked.connect(lambda _checked=False, selected_row=row:
                                            self._open_item_detail(selected_row))
                rule_layout.addWidget(info_button)
                self.tree.setItemWidget(row, 0, rule_cell)
                self._row_titles[id(row)] = title_label
                impact_labels = {'성능': tr('checklist.performance'), '정합': tr('checklist.correctness')}
                impacts = ' / '.join(impact_labels.get(value, value) for value in item.get('impact_types', []))
                row.setText(4, impacts)
                row.setText(6, tr('checker.review.pending'))
                verdict_roles = {'review_needed': 'review_text', 'passed': 'success_text',
                                 'not_applicable': 'secondary',
                                 'insufficient_information': 'uncertain', 'skipped': 'secondary'}
                verdict_backgrounds = {'review_needed': 'review_bg', 'passed': 'after_bg',
                                       'not_applicable': 'header',
                                       'insufficient_information': 'uncertain_bg',
                                       'skipped': 'alternate'}
                row.setData(1, int(Qt.ItemDataRole.UserRole) + 2,
                            [(verdict, verdict_roles.get(selected, 'text'),
                              verdict_backgrounds.get(selected, 'panel'))])
                row.setData(4, int(Qt.ItemDataRole.UserRole) + 2,
                            [(impact_labels.get(value, value), 'accent' if value == '성능' else 'success_text')
                             for value in item.get('impact_types', [])])
                self._answer_rows.append((row, selected))
                if selected == 'review_needed':
                    for column in range(self.tree.columnCount()):
                        row.setBackground(column, QColor(theme_color('review_bg')))
                row.setData(0, Qt.ItemDataRole.UserRole,
                            {'item': item, 'group': section['id'], 'verdict': selected})
        self.tree.currentItemChanged.connect(self._show_item_details)
        self._filter_verdict('all')
        results_layout.addWidget(self.tree, 1)
        sql_panel = QWidget()
        sql_layout = QVBoxLayout(sql_panel)
        sql_layout.setContentsMargins(0, 0, 0, 0)
        sql_layout.setSpacing(0)
        sql_title = QLabel('SQL')
        sql_title.setProperty('sectionTitle', True)
        sql_toolbar = QWidget()
        sql_toolbar.setMinimumHeight(PANEL_HEADER_HEIGHT)
        sql_header = QHBoxLayout(sql_toolbar)
        sql_header.setContentsMargins(12, 6, 12, 6)
        sql_header.setSpacing(10)
        sql_header.addWidget(sql_title)
        sql_layout.addWidget(sql_toolbar)
        self.source_sql = LineNumberEditor()
        set_font_role(self.source_sql, 'code')
        self.source_sql.setReadOnly(True)
        self.source_sql.setCursorWidth(3)
        self.source_sql.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse
                                               | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.source_sql.setToolTip(tr('checker.line_sync_hint'))
        self.source_sql.setPlainText(sql)
        self.annotations = SqlCheckAnnotations(self.source_sql, config, result['answers'], self)
        self.annotations.line_requested.connect(self._request_main_sql_line)
        sql_header.addWidget(self.annotations.filter_selector)
        sql_header.addWidget(self.annotations.selector, 1)
        self.review_summary = QLabel()
        self.review_summary.hide()
        themed_style(self.review_summary, 'color: @review_text@; background: @review_bg@; '
                     'border: 1px solid @border@; border-radius: 10px; padding: 3px 8px;')
        sql_header.addWidget(self.review_summary)
        self.snapshot_label = QLabel(tr('checker.snapshot_sql'))
        self.snapshot_label.setWordWrap(True)
        self.snapshot_label.setContentsMargins(12, 8, 12, 8)
        self.snapshot_label.setMinimumHeight(44)
        themed_style(self.snapshot_label, 'QLabel { color: @secondary@; background: @header@; border-top: 1px solid @border@; border-bottom: 1px solid @border@; }')
        sql_layout.addWidget(self.snapshot_label)
        sql_layout.addWidget(self.annotations, 1)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(7)
        split.addWidget(results_page)
        split.addWidget(sql_panel)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setSizes([980, 0])
        self.content_split = split
        self.results_tabs = results_page
        sql_panel.setMinimumWidth(300)
        sql_panel.hide()
        themed_style(sql_title, 'background: transparent; border: none; font-weight: bold;')
        themed_style(divider, 'color: @border@; background: @border@; max-height: 1px;')
        themed_style(split, 'QSplitter::handle:horizontal { background: @border@; margin: 0px 2px; }')
        layout.addWidget(split, 1)
        snapshot_panel = QWidget()
        snapshot_layout = QVBoxLayout(snapshot_panel)
        snapshot_layout.setContentsMargins(0, 0, 0, 0)
        snapshot_layout.setSpacing(0)
        snapshot_toolbar = panel_header()
        snapshot_actions = QHBoxLayout(snapshot_toolbar)
        snapshot_actions.setContentsMargins(10, 4, 10, 4)
        snapshot_title = QLabel(tr('checker.workspace.original'))
        snapshot_title.setProperty('sectionTitle', True)
        snapshot_actions.addWidget(snapshot_title)
        self.review_needed_pill = QToolButton()
        self.review_needed_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.review_needed_pill.clicked.connect(self._show_review_needed_menu)
        themed_style(self.review_needed_pill,
                     'QToolButton { color: @review_text@; background: @review_bg@; '
                     'border: 1px solid @review_text@; border-radius: 12px; padding: 4px 9px; }'
                     'QToolButton:hover { border: 2px solid @review_text@; }')
        snapshot_actions.addWidget(self.review_needed_pill)
        snapshot_actions.addStretch()
        snapshot_layout.addWidget(snapshot_toolbar)
        self.review_snapshot = CheckSnapshotBrowser()
        self._snapshot_findings = {}
        self._selected_snapshot_line = None
        self._selected_finding = None
        self._expanded_findings = set()
        set_font_role(self.review_snapshot, 'code')
        self.review_snapshot.setOpenLinks(False)
        self.review_snapshot.anchorClicked.connect(self._review_link_clicked)
        snapshot_layout.addWidget(self.review_snapshot, 1)
        main_editor = getattr(parent, 'sql_editor', None)
        if main_editor is not None:
            main_editor.textChanged.connect(self._update_review_notice)
        self.review_panel = snapshot_panel
        self.review_panel.hide()
        self.workspace = CheckerSqlWorkspace(sql, snapshot_panel, profile, self)
        self.workspace.diff_changed.connect(lambda: self._refresh_review_snapshot(preserve_scroll=True))
        self.workspace.changed.connect(self._workspace_changed)
        self.workspace.busy_changed.connect(self._workspace_busy_changed)
        self.workspace.hide()
        layout.addWidget(self.workspace, 1)
        self.rewrite_notice = QLabel(tr('checker.rewrite.snapshot'))
        self.rewrite_notice.setWordWrap(True)
        self.rewrite_notice.hide()
        layout.addWidget(self.rewrite_notice)
        footer_divider = QFrame()
        footer_divider.setFrameShape(QFrame.Shape.HLine)
        footer_divider.setFixedHeight(1)
        themed_style(footer_divider, 'background: @border@; border: none;')
        layout.addWidget(footer_divider)
        footer = DialogFooter()
        footer.setObjectName('checkerFooter')
        footer.layout().setContentsMargins(12, 12, 12, 0)
        themed_style(footer, 'QWidget#checkerFooter { background: transparent; border: none; }')
        review_needed_count = counts['review_needed']
        self.batch_button = footer.add_button(
            tr('checker.show_analysis_results', p0=review_needed_count),
            self._choose_batch_mode)
        self.batch_button.setEnabled(bool(review_needed_count) and profile is not None)
        self.rewrite_button = footer.add_button(tr('checker.rewrite.title'), self._select_rewrite)
        self.rewrite_button.hide()
        style_primary_action(self.rewrite_button, 'sparkles')
        self.apply_button = footer.add_button(tr('checker.workspace.apply'), self._apply_working_sql)
        self.apply_button.hide()
        self.close_button = footer.add_button(ui_action('action.close'), self.reject)
        footer.layout().removeWidget(self.rewrite_button)
        snapshot_actions.addWidget(self.rewrite_button)
        layout.addWidget(footer)
        on_theme_changed(self, self._refresh_theme)
        self._refresh_theme()
        if font_manager() is not None:
            font_manager().changed.connect(self._refresh_checker_fonts)

    def _refresh_checker_fonts(self):
        self._refresh_review_snapshot(preserve_scroll=True)

    def _choose_batch_mode(self):
        if self._profile is None or self._batch_active or self._explanation_worker is not None:
            return
        modes = ai_mode_labels(self._profile)
        selected, accepted = QInputDialog.getItem(
            self, tr('ui.plan_input.ai_sql_check_0540c9be'), tr('checker.select_analysis_mode'), modes, 0, False)
        if accepted:
            self._start_batch(selected == modes[1])

    def _select_rewrite(self):
        if not self.review_mode or not self.can_restore() or self._explanation_worker is not None or self.workspace.busy:
            return
        from .sql_check_rewrite import select_rewrite_prompt
        prompt = select_rewrite_prompt(self)
        if prompt is not None:
            self.workspace.rewrite(prompt)

    def _workspace_changed(self):
        text = self.workspace.editor.toPlainText()
        self.apply_button.setEnabled(text != self.workspace.original and bool(text.strip())
                                     and not self.workspace.busy)

    def _workspace_busy_changed(self, busy):
        self.rewrite_button.setEnabled(not busy)
        self.close_button.setEnabled(not busy)
        self._workspace_changed()
        if not busy and getattr(self.parentWidget(), '_closing', False):
            self.reject()

    def _apply_working_sql(self):
        if self.workspace.busy or not self.review_mode:
            return
        sql = self.workspace.sql_for_apply()
        if sql is not None:
            self.apply_sql_requested.emit(sql)

    def _request_main_sql_line(self, line):
        if self.review_mode:
            self.main_sql_line_requested.emit(line)

    def _review_link_clicked(self, url):
        if url.scheme() == 'finding':
            try:
                finding_id = int(url.path())
                finding = self._snapshot_findings[finding_id]
            except (ValueError, KeyError):
                return
            if finding_id in self._expanded_findings:
                self._expanded_findings.remove(finding_id)
                if self._selected_finding == finding_id:
                    self._selected_finding = None
            else:
                self._expanded_findings.add(finding_id)
                self._selected_finding = finding_id
            if isinstance(finding['line'], int):
                self._selected_snapshot_line = finding['line']
                self.main_sql_line_requested.emit(finding['line'])
            self._refresh_review_snapshot(preserve_scroll=True)
        elif url.scheme() == 'line':
            try:
                self._select_snapshot_line(int(url.path()))
            except ValueError:
                return

    def _select_snapshot_line(self, line):
        if not isinstance(line, int) or not 1 <= line <= len(self._sql.splitlines()):
            return
        self._selected_snapshot_line = line
        self._refresh_review_snapshot(preserve_scroll=True)
        self.main_sql_line_requested.emit(line)

    def _show_review_needed_menu(self):
        menu = QMenu(self)
        seen = set()
        for finding_id, finding in self._snapshot_findings.items():
            item_id = finding['item_id']
            if item_id in seen:
                continue
            seen.add(item_id)
            action = menu.addAction(finding['title'])
            action.triggered.connect(lambda _checked=False, selected_item=item_id:
                                     self._select_finding_item(selected_item))
        if menu.actions():
            menu.exec(self.review_needed_pill.mapToGlobal(
                self.review_needed_pill.rect().bottomLeft()))
        menu.deleteLater()

    def _select_finding_item(self, item_id):
        matching = [finding_id for finding_id, finding in self._snapshot_findings.items()
                    if finding['item_id'] == item_id]
        if not matching:
            return
        self._expanded_findings.update(matching)
        self._selected_finding = matching[0]
        line = self._snapshot_findings[matching[0]]['line']
        if isinstance(line, int):
            self._selected_snapshot_line = line
            self.main_sql_line_requested.emit(line)
        self._refresh_review_snapshot(preserve_scroll=True)
        self.review_snapshot.scrollToAnchor(f'finding-{matching[0]}')

    def _update_review_notice(self):
        if self.review_mode:
            self.rewrite_notice.setText(tr('checker.workspace.hint'))

    def _refresh_review_snapshot(self, *, preserve_scroll=False):
        labels = {'problem': tr('checker.problem'), 'improvement': tr('checker.improvement'),
                  'unlocated': tr('checker.unlocated_findings'),
                  'required': tr('checker.level_required'),
                  'recommended': tr('checker.level_recommended'),
                  'performance': tr('checklist.performance'),
                  'correctness': tr('checklist.correctness'),
                  'review_needed': tr('check.choice.review_needed')}
        colors = {key: theme_color(key) for key in
                  ('review_bg', 'review_text', 'checker_detail_bg', 'header', 'panel', 'text', 'secondary',
                   'selection', 'accent', 'success_text', 'after_bg', 'checker_bullet',
                   'sql_keyword', 'sql_string', 'sql_number', 'sql_comment', 'sql_parameter')}
        scroll = self.review_snapshot.verticalScrollBar().value() if preserve_scroll else 0
        horizontal_scroll = self.review_snapshot.horizontalScrollBar().value() if preserve_scroll else 0
        html, self._snapshot_findings = render_review_snapshot(
            self._sql, self._detail_results, self.annotations.items, labels, colors,
            deep=self._batch_mode, selected_line=self._selected_snapshot_line,
            expanded_findings=self._expanded_findings, selected_finding=self._selected_finding,
            removed_lines=self.workspace.removed_lines,
            bullet_size=max(4, min(12, self.workspace.editor.fontMetrics().lineSpacing() - 2)),
            token_spans=self._snapshot_tokens)
        self.review_snapshot.setHtml(html)
        match_snapshot_line_spacing(self.review_snapshot, self.workspace.editor)
        self.review_snapshot.set_findings(self._snapshot_findings, self._selected_finding)
        self.review_snapshot.verticalScrollBar().setValue(scroll)
        self.review_snapshot.horizontalScrollBar().setValue(horizontal_scroll)
        count = len({finding['item_id'] for finding in self._snapshot_findings.values()})
        self.review_needed_pill.setText(tr('checker.review_needed_count', p0=count))
        self.review_needed_pill.setEnabled(count > 0)

    def set_review_mode(self, review):
        if review == self.review_mode:
            self.show()
            self.raise_()
            self.activateWindow()
            return
        if self._explanation_worker is not None or self._batch_active or self.workspace.busy:
            return
        if not review and not self.can_restore():
            QMessageBox.information(self, tr('ui.plan_input.ai_sql_check_0540c9be'), tr('checker.wait_main_task'))
            return
        if review:
            self._full_geometry = self.saveGeometry()
            self._full_sizes = self.content_split.sizes()
        else:
            self._review_geometry = self.saveGeometry()
        self.hide()
        self.review_mode = review
        self.annotations.set_overview(review)
        if review:
            self._refresh_review_snapshot()
        self.content_split.setVisible(not review)
        self.review_panel.setVisible(review)
        self.workspace.setVisible(review)
        reviewed = len({item_id for (item_id, _deep), result in self._detail_results.items()
                        if result.get('detail_verdict') == 'review_needed'})
        self.review_summary.setText(tr('checker.review_findings', p0=reviewed))
        self.review_summary.setVisible(review and reviewed > 0)
        self.rewrite_button.setVisible(review)
        self.apply_button.setVisible(review)
        self.batch_button.setVisible(not review)
        self.close_button.setText(str(ui_action('action.cancel') if review else ui_action('action.close')))
        self._workspace_changed()
        self.rewrite_notice.setVisible(review)
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        for widget in self._intro_widgets:
            widget.setVisible(not review)
        self.results_tabs.setVisible(not review)
        self.setWindowTitle(tr('ui.plan_input.ai_sql_check_0540c9be') + ' — ' + tr('checker.workspace.title') if review
                            else tr('ui.sql_check.ai_sql_check_sql_reminder_cefbe7cc'))
        self.showNormal()
        geometry = self._review_geometry if review else self._full_geometry
        if geometry is not None:
            self.restoreGeometry(geometry)
        elif review:
            parent = self.parentWidget()
            area = parent.geometry() if parent else self.screen().availableGeometry()
            available = self.screen().availableGeometry()
            self.resize(min(1400, available.width() - 40), min(900, available.height() - 80))
            self.move(area.center() - self.rect().center())
        if not review and self._full_sizes:
            self.content_split.setSizes(self._full_sizes)
        self.review_mode_changed.emit(review)
        self._update_review_notice()
        self.raise_()
        self.activateWindow()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._initial_fit_scheduled:
            self._initial_fit_scheduled = True
            QTimer.singleShot(0, self._fit_initial_columns)

    def _fit_initial_columns(self):
        # Fit once after layout, retaining interactive resizing thereafter.
        for column in (0, 1, 4):
            self.tree.resizeColumnToContents(column)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)

    def _build_verdict_filters(self, choices, counts):
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setMinimumHeight(44)
        scroll.setMaximumHeight(max(44, self.fontMetrics().height() + 26))
        bar = QWidget()
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.verdict_filter_group = QButtonGroup(self)
        self.verdict_filter_group.setExclusive(True)
        self.verdict_filter_buttons = {}
        roles = {'all': 'accent', 'passed': 'success_text', 'review_needed': 'review_text',
                 'not_applicable': 'secondary', 'insufficient_information': 'uncertain',
                 'skipped': 'secondary'}
        backgrounds = {'all': 'selection', 'passed': 'after_bg',
                       'review_needed': 'review_bg', 'not_applicable': 'header',
                       'insufficient_information': 'uncertain_bg', 'skipped': 'alternate'}
        for key in ['all', *choices]:
            label = tr('ui.sql_check.all') if key == 'all' else tr('check.choice.' + key)
            count = sum(counts.values()) if key == 'all' else counts[key]
            button = QToolButton()
            button.setObjectName('sqlCheckVerdictPill')
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            button.setText(f'{label} {count:,}')
            button.setAccessibleName(f'{label} {count:,}')
            button.setToolTip(tr('ui.sql_check.filter_verdict', verdict=label))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setCheckable(True)
            button.setMinimumHeight(30)
            button.setProperty('verdict', key)
            role = roles.get(key, 'text')
            background = backgrounds.get(key, 'selection')
            themed_style(button,
                f'QToolButton#sqlCheckVerdictPill {{ color: @{role}@; background: @{background}@; '
                f'border: 1px solid @{role}@; border-radius: 15px; padding: 3px 10px; }}'
                f'QToolButton#sqlCheckVerdictPill:hover {{ border: 2px solid @{role}@; }}'
                f'QToolButton#sqlCheckVerdictPill:checked {{ background: @{background}@; '
                f'border: 2px solid @{role}@; font-weight: 700; }}')
            self.verdict_filter_group.addButton(button)
            self.verdict_filter_buttons[key] = button
            row.addWidget(button)
        row.addStretch()
        self.verdict_filter_buttons['all'].setChecked(True)
        self.verdict_filter_group.buttonClicked.connect(
            lambda button: self._filter_verdict(button.property('verdict')))
        scroll.setWidget(bar)
        return scroll

    def _filter_verdict(self, verdict):
        self.tree.setUpdatesEnabled(False)
        try:
            visible = []
            for row, selected in self._answer_rows:
                item_id = row.data(0, Qt.ItemDataRole.UserRole)['item']['id']
                matches = verdict == 'all' or selected == verdict or (verdict == 'disputed' and any(
                    result['assessment'] == 'disputed' for (rule, _), result in self._detail_results.items() if rule == item_id))
                row.setHidden(not matches)
                if matches:
                    visible.append((row, selected))
            target = next((row for row, selected in visible if selected == 'review_needed'),
                          visible[0][0] if visible else None)
            self.tree.setCurrentItem(target)
            if target is not None:
                self.tree.scrollToItem(target)
            else:
                self.tree.clearSelection()
            self.empty_results.setVisible(not visible)
        finally:
            self.tree.setUpdatesEnabled(True)

    def _show_item_details(self, current, previous=None):
        for row, bold in ((previous, False), (current, True)):
            if row is not None and row.data(0, Qt.ItemDataRole.UserRole):
                title = self._row_titles.get(id(row))
                if title is not None:
                    font = title.font()
                    font.setBold(bold)
                    title.setFont(font)
        if hasattr(self, 'annotations'):
            detail = current.data(0, Qt.ItemDataRole.UserRole) if current else None
            self.annotations.focus_item(detail['item']['id'] if detail else None)

    def _open_item_detail(self, row):
        detail = row.data(0, Qt.ItemDataRole.UserRole)
        if not detail:
            return
        item = detail['item']
        dialog = QDialog(self)
        dialog.setWindowTitle(tr('checker.item_detail') + ' - ' + item['id'] + '. ' + item['title'])
        dialog.setWindowFlags(dialog.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        dialog.resize(900, 720)
        layout = QVBoxLayout(dialog)
        browser = QTextBrowser()
        browser.setOpenExternalLinks(True)
        bind_document_fonts(browser, lambda: detail_html(
            item, detail['group'], detail['verdict'],
            self._config['choices'], self._config.get('input_context', '')))
        layout.addWidget(browser, 1)
        footer = DialogFooter()
        footer.add_button(ui_action('action.close'), dialog.reject)
        layout.addWidget(footer)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def _refresh_theme(self):
        roles = {'review_needed': 'review_text', 'passed': 'success_text', 'skipped': 'secondary',
                 'not_applicable': 'secondary', 'insufficient_information': 'uncertain'}
        for row, selected in self._answer_rows:
            row.setForeground(1, QColor(theme_color(roles.get(selected, 'text'))))
            row.setForeground(0, QColor(theme_color('accent')))
            item_id = row.data(0, Qt.ItemDataRole.UserRole)['item']['id']
            disputed = any(result['assessment'] == 'disputed'
                           for (rule, _), result in self._detail_results.items() if rule == item_id)
            row.setForeground(6, QColor(theme_color('danger' if disputed else 'text')))
            if selected == 'review_needed':
                for column in range(self.tree.columnCount()):
                    row.setBackground(column, QColor(theme_color('review_bg')))

        self._show_item_details(self.tree.currentItem())
        if self.review_mode:
            self._refresh_review_snapshot()

    def _start_batch(self, deep):
        if self._batch_active or self._explanation_worker is not None or self._profile is None:
            return
        if not ensure_ai_request(self._profile, 'deep' if deep else 'fast', self):
            return
        items = [row.data(0, Qt.ItemDataRole.UserRole)['item'] for row, verdict in self._answer_rows
                 if verdict == 'review_needed' and row.data(0, Qt.ItemDataRole.UserRole)['item'].get('auto_check', True)]
        completed = [item for item in items if (item['id'], deep) in self._completed_modes]
        if completed:
            question = QMessageBox(self)
            question.setWindowTitle(tr('ui.plan_input.ai_sql_check_0540c9be'))
            question.setText(tr('checker.batch_existing', p0='Deep' if deep else 'Fast', p1=len(completed)))
            rerun = question.addButton(tr('checker.batch_replace'), QMessageBox.ButtonRole.AcceptRole)
            skip = question.addButton(tr('checker.batch_skip'), QMessageBox.ButtonRole.ActionRole)
            question.addButton(QMessageBox.StandardButton.Cancel)
            question.setDefaultButton(skip)
            question.exec()
            if question.clickedButton() == skip:
                items = [item for item in items if (item['id'], deep) not in self._completed_modes]
            elif question.clickedButton() != rerun:
                return
        self._batch_queue = [(item, deep) for item in items]
        self._batch_active = True
        self._batch_total = len(self._batch_queue)
        self._batch_mode = deep
        self.batch_button.setEnabled(False)
        self._next_batch()

    def _next_batch(self):
        if not self._batch_active:
            return
        if not self._batch_queue:
            self._batch_active = False
            for button in self._explanation_buttons:
                button.setEnabled(True)
            self.batch_button.setEnabled(self._profile is not None)
            has_results = any(
                (row.data(0, Qt.ItemDataRole.UserRole)['item']['id'], self._batch_mode)
                in self._completed_modes
                for row, verdict in self._answer_rows if verdict == 'review_needed')
            if self._batch_total or has_results:
                self.set_review_mode(True)
            return
        item, deep = self._batch_queue.pop(0)
        self._explain(item, self._answers[item['id']], deep, batch=True)

    def _stop_batch(self):
        self._batch_queue.clear()
        self._batch_active = False
        self._batch_total = 0
        idle = self._explanation_worker is None
        self.batch_button.setEnabled(idle and self._profile is not None)
        for button in self._explanation_buttons:
            button.setEnabled(idle)

    def _explain(self, item, answer, deep, *, batch=False):
        if self._batch_active and not batch:
            return
        if self._explanation_worker is not None or self._profile is None or not item.get('auto_check', True):
            return
        if not ensure_ai_request(self._profile, 'deep' if deep else 'fast', self):
            if batch:
                self._stop_batch()
            return
        if not batch and any(rule == item['id'] for rule, _ in self._completed_modes):
            response = QMessageBox.question(
                self, tr('ui.plan_input.ai_sql_check_0540c9be'),
                tr('checker.explanation_rerun', p0=item['title'], p1='Deep' if deep else 'Fast'),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if response != QMessageBox.StandardButton.Yes:
                return
        worker = SqlCheckExplanationWorker(self._profile, self._sql, item, answer, self._config["choices"], self,
                                            object_information=self._object_information,
                                            context=self._config.get('input_context', ''), deep=deep)
        self._explanation_worker = worker
        for button in self._explanation_buttons:
            button.setEnabled(False)
        description = (tr('checker.batch_progress', p0=self._batch_total - len(self._batch_queue),
                          p1=self._batch_total, p2=item['id']) if batch
                       else tr('ui.sql_check.check_explanation_149c5979',
                               p0='Deep' if deep else 'Fast', p1=item['id']))
        show_ai_progress(worker, description, model=worker.model, parent=self)
        worker.finished.connect(self._explanation_finished)
        worker.start()

    def _explanation_finished(self):
        worker = self._explanation_worker
        worker.wait()
        self._explanation_worker = None
        worker.deleteLater()
        if getattr(self.parentWidget(), '_closing', False):
            self._batch_queue.clear()
            self._batch_active = False
            self.reject()
            return
        for button in self._explanation_buttons:
            button.setEnabled(not self._batch_active)
        if worker.cancelled:
            self._stop_batch()
            return
        if worker.error or worker.result is None:
            if self._batch_active:
                retry = QMessageBox.question(
                    self, tr('ui.plan_input.ai_sql_check_0540c9be'),
                    tr('checker.batch_retry', p0=worker.item['id'],
                       p1=worker.error or tr('ui.sql_check.no_explanation_was_returned_5e588a1f')),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.Yes)
                if retry == QMessageBox.StandardButton.Yes:
                    retry_item, retry_deep = worker.item, worker.deep
                    QTimer.singleShot(0, lambda: self._explain(
                        retry_item, self._answers[retry_item['id']], retry_deep, batch=True))
                    return
            self._stop_batch()
            QMessageBox.warning(self, tr('ui.sql_check.check_explanation_9950b9da'), worker.error or tr('ui.sql_check.no_explanation_was_returned_5e588a1f'))
            return
        self.annotations.add_result(worker)
        self._completed_modes.add((worker.item['id'], worker.deep))
        self._detail_results[(worker.item['id'], worker.deep)] = worker.result
        if self.review_mode:
            self._refresh_review_snapshot()
        self._update_detail_review(worker.item['id'])
        button = self._explanation_button_map.get((worker.item['id'], worker.deep))
        if button is not None:
            mode = 'Deep' if worker.deep else 'Fast'
            button.setText('✓')
            button.setToolTip(mode + ' AI\n' + tr('checker.explanation_completed', p0=mode)
                              + '\n' + tr('check.choice.' + worker.result['detail_verdict']))
            button.setAccessibleName(tr('checker.explanation_completed', p0=mode))
        if self._batch_active:
            QTimer.singleShot(0, self._next_batch)

    def _update_detail_review(self, item_id):
        for row, _ in self._answer_rows:
            if row.data(0, Qt.ItemDataRole.UserRole)['item']['id'] != item_id:
                continue
            labels, tips = [], []
            for deep, mode in ((False, 'Fast'), (True, 'Deep')):
                result = self._detail_results.get((item_id, deep))
                if result:
                    label = mode + ': ' + tr('check.choice.' + result['detail_verdict'])
                    labels.append(label)
                    tips.append(label)
            row.setText(6, '\n'.join(labels))
            row.setSizeHint(6, QSize(0, self.tree.fontMetrics().height() * len(labels) + 10))
            row.setToolTip(6, '\n'.join(tips))
            verdicts = [result['detail_verdict'] for (rule, _), result in self._detail_results.items()
                        if rule == item_id]
            role = 'danger' if 'review_needed' in verdicts else 'success' if verdicts and all(
                verdict == 'passed' for verdict in verdicts) else 'text'
            row.setForeground(6, QColor(theme_color(role)))
            break

    def done(self, result):
        if self._explanation_worker is None and not self._batch_active and not self.workspace.busy:
            super().done(result)

    def closeEvent(self, event):
        if self._explanation_worker is not None or self._batch_active or self.workspace.busy:
            event.ignore()
        else:
            super().closeEvent(event)
