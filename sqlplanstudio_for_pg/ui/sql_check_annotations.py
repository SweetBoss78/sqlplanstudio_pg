"""Choice criteria and per-model AI findings beside the original checker SQL."""

from html import escape

from PyQt6.QtCore import QEvent, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QIcon, QTextCursor, QTextFormat
from PyQt6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QLabel, QSizePolicy, QSplitter, QTabBar, QTextBrowser, QTextEdit, QToolTip, QVBoxLayout

from common.ui_theme import on_theme_changed, theme_color, themed_style
from common.ui_icons import svg_icon
from common.ui_panels import PANEL_HEADER_HEIGHT
from .i18n import tr
from .icons import ICON_DIR
from .sql_check_combo import ExplanationCombo, DETAIL_ROLE
from .sql_check_fonts import document_html
from .sql_check_initial_labels import initial_confidence_hint, initial_verdict_label
from common.ui_fonts import font_manager, set_font_role


class SqlCheckAnnotations(QSplitter):
    line_requested = pyqtSignal(int)

    def __init__(self, editor, config, answers, parent=None):
        super().__init__(Qt.Orientation.Vertical, parent)
        self.editor = editor
        self.results = {}
        self.lines = {}
        self.overview = False
        self.overview_lines = {}
        self.active = None
        self.items = {item['id']: item for section in config['sections'] for item in section['items']}
        self.answers = answers
        self.choice_labels = {choice['id']: choice['label'] for choice in config['choices']}
        self.view_mode = 'choice'
        self.filter_selector = QComboBox()
        self.filter_selector.setAccessibleName(tr('checker.verdict_filter'))
        self.filter_selector.currentIndexChanged.connect(self._filter_items)
        self.selector = ExplanationCombo()
        self.selector.setAccessibleName(tr('ui.sql_check.rule_checklist_item_95022b40'))
        self.selector.setMinimumContentsLength(18)
        self.selector.setEnabled(False)
        themed_style(self.selector, 'QComboBox QAbstractItemView { selection-background-color: @selection@; selection-color: @text@; }')
        self.selector.currentIndexChanged.connect(self._select_result)
        self.browser = QTextBrowser()
        set_font_role(self.browser, 'document')
        if font_manager() is not None:
            font_manager().changed.connect(self.refresh)
        self.browser.setFrameShape(QFrame.Shape.NoFrame)
        self.browser.document().setDocumentMargin(12)
        self.browser.setOpenLinks(False)
        self.browser.anchorClicked.connect(self._navigate)
        self.addWidget(editor)
        self.detail_panel = QFrame()
        detail_layout = QVBoxLayout(self.detail_panel)
        detail_layout.setContentsMargins(0, 0, 0, 0)
        detail_layout.setSpacing(0)
        header = QFrame()
        header.setObjectName('checkerReviewHeader')
        header.setMinimumHeight(PANEL_HEADER_HEIGHT)
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(0, 6, 12, 6)
        self.heading = QLabel(tr('checker.content.choice'))
        self.heading.setProperty('sectionTitle', True)
        self.heading.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.mode_tabs = QTabBar()
        self.mode_tabs.setObjectName('checkerModes')
        self.mode_tabs.setExpanding(False)
        self.mode_tabs.setUsesScrollButtons(False)
        self.mode_tabs.setElideMode(Qt.TextElideMode.ElideNone)
        self.mode_tabs.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self.mode_tabs.setDrawBase(False)
        self.mode_tabs.setAccessibleName(tr('checker.detail_review'))
        for mode in ('choice', 'fast', 'deep'):
            index = self.mode_tabs.addTab(tr('checker.initial_verdict') if mode == 'choice' else '')
            self.mode_tabs.setTabData(index, mode)
            self.mode_tabs.setTabToolTip(index, tr('checker.view_mode',
                p0=tr('checker.initial_verdict') if mode == 'choice' else mode.title()))
        self.mode_tabs.currentChanged.connect(self._tab_changed)
        themed_style(self.mode_tabs, '''
            QTabBar#checkerModes { background: transparent; }
            QTabBar#checkerModes::tab { background: transparent; color: @secondary@;
                border: 1px solid @border@; border-bottom: 3px solid transparent;
                padding: 5px 12px; margin-right: 4px; min-width: 22px; }
            QTabBar#checkerModes::tab:hover:!selected { background: @hover@; color: @text@; }
            QTabBar#checkerModes::tab:selected { background: @active@; color: @on_active@;
                border: 1px solid @accent@; border-bottom: 3px solid @accent@; font-weight: bold; }
        ''')
        header_layout.addWidget(self.mode_tabs)
        header_layout.addStretch()
        header_layout.addWidget(self.heading)
        themed_style(header, 'QFrame#checkerReviewHeader { background: @header@; border-top: 1px solid @border@; border-bottom: 1px solid @border@; }')
        detail_layout.addWidget(header)
        detail_layout.addWidget(self.browser, 1)
        self.addWidget(self.detail_panel)
        self.setChildrenCollapsible(False)
        self.setHandleWidth(7)
        themed_style(self, 'QSplitter::handle:vertical { background: @border@; margin: 2px 0; }')
        self.setSizes([500, 220])
        self.detail_panel.hide()
        editor.viewport().installEventFilter(self)
        on_theme_changed(self, self.refresh)
        self.filter_selector.blockSignals(True)
        for verdict in ('review_needed', 'passed', 'not_applicable', 'insufficient_information', 'skipped'):
            count = sum(answer['choice'] == verdict for answer in answers.values())
            self.filter_selector.addItem(f"{tr('check.choice.' + verdict)} {count:,}", verdict)
        first = next((index for index in range(self.filter_selector.count())
                      if any(answer['choice'] == self.filter_selector.itemData(index) for answer in answers.values())), 0)
        self.filter_selector.setCurrentIndex(first)
        self.filter_selector.blockSignals(False)
        self._filter_items()

    def _filter_items(self, preferred=None):
        # A Qt signal passes the index; an explicit caller may pass a rule ID.
        preferred = preferred if isinstance(preferred, str) else self.selector.currentData()
        verdict = self.filter_selector.currentData()
        self.selector.blockSignals(True)
        self.selector.clear()
        for item_id, item in self.items.items():
            if self.answers[item_id]['choice'] != verdict:
                continue
            level = tr('checker.level_required' if item['check_level'] == '필수' else 'checker.level_recommended')
            impacts = {'성능': tr('checklist.performance'), '정합': tr('checklist.correctness')}
            title = item_id + '. ' + item['title']
            self.selector.addItem(title, item_id)
            index = self.selector.count() - 1
            self.selector.setItemData(index, {
                'level': level, 'required': item['check_level'] == '필수', 'text': title,
                'types': [(impacts.get(value, value), 'accent' if value == '성능' else 'success_text')
                          for value in item.get('impact_types', [])],
            }, DETAIL_ROLE)
            self.selector.setItemData(index, level + ' · ' + title + '\n' + tr('check.choice.' + verdict),
                                      Qt.ItemDataRole.ToolTipRole)
        index = self.selector.findData(preferred)
        self.selector.setCurrentIndex(index if index >= 0 else 0 if self.selector.count() else -1)
        self.selector.blockSignals(False)
        self.selector.setEnabled(self.selector.count() > 0)
        self._select_result(self.selector.currentIndex())

    def add_result(self, worker):
        key = worker.item['id'] + (':deep' if worker.deep else ':fast')
        self.results[key] = (worker.item, worker.result, worker.model)
        self.focus_item(worker.item['id'], force=True)

    def set_overview(self, enabled):
        self.overview = enabled
        self.refresh()

    def _collect_overview_lines(self):
        lines = {}
        for item, result, _model in self.results.values():
            if result.get('detail_verdict') != 'review_needed':
                continue
            for location in result.get('locations', []):
                start, end = location.get('start_line'), location.get('end_line')
                if not (isinstance(start, int) and isinstance(end, int)
                        and 1 <= start <= end <= self.editor.blockCount()):
                    continue
                for line in range(start, end + 1):
                    findings = lines.setdefault(line, {})
                    findings[item['id']] = (item['id'] + '. ' + item['title'],
                                            location.get('explanation', ''),
                                            location.get('improvement', ''))
        return lines

    def focus_item(self, item_id, *, force=False):
        if item_id not in self.items:
            return
        if not force and item_id == self.selector.currentData():
            return
        index = self.filter_selector.findData(self.answers[item_id]['choice'])
        self.filter_selector.blockSignals(True)
        self.filter_selector.setCurrentIndex(index)
        self.filter_selector.blockSignals(False)
        self._filter_items(item_id)

    def _select_result(self, index):
        item_id = self.selector.currentData()
        mode = next(mode for mode in ('deep', 'fast', 'choice')
                    if mode == 'choice' or f'{item_id}:{mode}' in self.results)
        self._set_mode(mode)

    def _tab_changed(self, index):
        if index >= 0:
            self._set_mode(self.mode_tabs.tabData(index))

    def _set_mode(self, mode):
        item_id = self.selector.currentData()
        key = f'{item_id}:{mode}'
        if mode != 'choice' and key not in self.results:
            return
        self.view_mode = mode
        self.active = key
        self.browser.verticalScrollBar().setValue(0)
        self.refresh()
        if self.lines:
            self.go_to(min(self.lines))
        else:
            self.line_requested.emit(0)

    def refresh(self):
        if not hasattr(self, 'mode_tabs'):
            return
        item_id = self.selector.currentData()
        item = self.items.get(item_id)
        self.lines = {}
        self.overview_lines = self._collect_overview_lines() if self.overview else {}
        self.mode_tabs.blockSignals(True)
        try:
            modes = ['choice', *[mode for mode in ('fast', 'deep') if f'{item_id}:{mode}' in self.results]]
            if [self.mode_tabs.tabData(index) for index in range(self.mode_tabs.count())] != modes:
                while self.mode_tabs.count():
                    self.mode_tabs.removeTab(0)
                for mode in modes:
                    index = self.mode_tabs.addTab(tr('checker.initial_verdict') if mode == 'choice' else '')
                    self.mode_tabs.setTabData(index, mode)
                    self.mode_tabs.setTabToolTip(index, tr('checker.view_mode',
                        p0=tr('checker.initial_verdict') if mode == 'choice' else mode.title()))
            selected_index = 0
            for index in range(self.mode_tabs.count()):
                mode = self.mode_tabs.tabData(index)
                available = item is not None and (mode == 'choice' or f'{item_id}:{mode}' in self.results)
                self.mode_tabs.setTabEnabled(index, available)
                if mode != 'choice':
                    self.mode_tabs.setTabIcon(index, self._mode_icon(mode == 'deep',
                                               role='on_active' if mode == self.view_mode else 'text'))
                if mode == self.view_mode:
                    selected_index = index
            self.mode_tabs.setCurrentIndex(selected_index)
        finally:
            self.mode_tabs.blockSignals(False)
        self.detail_panel.show()
        scroll = self.browser.verticalScrollBar().value()
        if item is None:
            self.heading.setText(tr('checker.content.choice'))
            self.browser.setPlainText(tr('ui.sql_check.no_verdict_matches'))
            self.selector.setToolTip('')
            self.editor.setExtraSelections([])
            self.editor.set_line_markers({line: 'review_text' for line in self.overview_lines})
            return
        self.selector.setToolTip(self.selector.currentText())
        original = self.answers[item_id]['choice']
        title = item_id + '. ' + item['title']
        parts = ['<h3>' + escape(title) + '</h3><p>' + escape(tr('checker.initial_verdict'))
                 + ': ' + escape(initial_verdict_label(self.answers[item_id])) + '</p>']
        confidence_hint = initial_confidence_hint(self.answers[item_id])
        if self.view_mode == 'choice' and confidence_hint:
            parts.append('<p>' + escape(confidence_hint) + '</p>')
        if self.view_mode == 'choice':
            self.heading.setText(tr('checker.content.choice'))
            parts.append('<p><b>' + escape(tr('checker.location_not_analyzed')) + '</b></p>')
            parts.append('<p>' + escape(tr('checker.choice_criteria_note')) + '</p>')
            parts.append('<p>' + escape(item['question']).replace('\n', '<br>') + '</p>')
            label = self.choice_labels.get(original)
            criterion = next((option['description'] for option in item['options'] if option['key'] == label), '')
            if original == 'skipped':
                criterion = item.get('skip_reason', '')
            if criterion:
                parts.append('<p><b>' + escape(tr('check.choice.' + original)) + '</b><br>'
                             + escape(criterion).replace('\n', '<br>') + '</p>')
        else:
            self.heading.setText(tr('checker.content.' + self.view_mode))
            _, result, model = self.results[self.active]
            mode = 'Deep AI' if self.view_mode == 'deep' else 'Fast AI'
            verdict = mode + ': ' + tr('check.choice.' + result['detail_verdict'])
            parts.append('<p><b>' + escape(verdict) + '</b><br>' + escape(model) + '</p>')
            if result.get('summary'):
                parts.append('<p><b>' + escape(tr('checker.problem')) + ':</b> '
                             + escape(result['summary']).replace('\n', '<br>') + '</p>')
            if result.get('improvement'):
                parts.append('<p><b>' + escape(tr('checker.improvement')) + ':</b> '
                             + escape(result['improvement']).replace('\n', '<br>') + '</p>')
            parts.append('<ul>')
            for location in (result.get('locations', []) if result['detail_verdict'] == 'review_needed' else []):
                start, end = location.get('start_line'), location.get('end_line')
                explanation = location.get('explanation', '')
                improvement = location.get('improvement', '')
                if start and end and 1 <= start <= end <= self.editor.blockCount():
                    label = f'Line {start}' if start == end else f'Line {start}–{end}'
                    parts.append(f'<li><a href="line:{start}">{label}</a><br>'
                                 f'<b>{escape(tr("checker.problem"))}:</b> {escape(explanation)}<br>'
                                 f'<b>{escape(tr("checker.improvement"))}:</b> {escape(improvement)}</li>')
                    for line in range(start, end + 1):
                        self.lines.setdefault(line, {})[self.active] = (title, explanation, improvement)
                else:
                    parts.append('<li>' + escape(tr('ui.sql_check_explanation.location_unknown_d190c291'))
                                 + '<br><b>' + escape(tr('checker.problem')) + ':</b> ' + escape(explanation)
                                 + '<br><b>' + escape(tr('checker.improvement')) + ':</b> ' + escape(improvement)
                                 + '<pre>' + escape(location.get('sql_excerpt', '')) + '</pre></li>')
            parts.append('</ul>')
        url = item.get('learning_url')
        if url:
            parts.append('<p><a href="' + escape(url, quote=True) + '">' + escape(tr('checker.source_short_link')) + '</a></p>')
        self.browser.setHtml(document_html(''.join(parts)))
        self.browser.verticalScrollBar().setValue(scroll)
        selections = []
        for line in self.lines:
            selection = QTextEdit.ExtraSelection()
            selection.cursor = QTextCursor(self.editor.document().findBlockByNumber(line - 1))
            color = QColor(theme_color('review_bg'))
            selection.format.setBackground(color)
            selection.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
            selection.format.setFontWeight(700)
            selections.append(selection)
        self.editor.setExtraSelections(selections)
        marked_lines = self.overview_lines if self.overview else self.lines
        self.editor.set_line_markers({line: 'review_text' for line in marked_lines})

    @staticmethod
    def _mode_icon(deep, *, role='text'):
        # Paint explicit state colors so Qt cannot fade or recolor thin strokes.
        color = theme_color(role)
        rendered = svg_icon(ICON_DIR / ('brain.svg' if deep else 'bolt.svg'),
                            {'#52647b': color, 'currentColor': color})
        result = QIcon()
        for mode in (QIcon.Mode.Normal, QIcon.Mode.Active, QIcon.Mode.Selected, QIcon.Mode.Disabled):
            for state in (QIcon.State.Off, QIcon.State.On):
                result.addPixmap(rendered.pixmap(48, 48), mode, state)
        return result

    def go_to(self, line):
        block = self.editor.document().findBlockByNumber(line - 1)
        if block.isValid():
            self.editor.setTextCursor(QTextCursor(block))
            self.editor.centerCursor()
            self.line_requested.emit(line)

    def _navigate(self, url):
        if url.scheme() == 'line':
            try:
                self.go_to(int(url.path()))
            except ValueError:
                pass
        elif url.scheme() == 'https' and url.toString() == self.items.get(self.selector.currentData(), {}).get('learning_url'):
            QDesktopServices.openUrl(url)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            line = self.editor.cursorForPosition(event.position().toPoint()).blockNumber() + 1
            findings = self.overview_lines.get(line, {})
            if findings:
                self.focus_item(next(iter(findings)), force=True)
            self.line_requested.emit(line)
        if event.type() == QEvent.Type.ToolTip:
            line = self.editor.cursorForPosition(event.pos()).blockNumber() + 1
            findings = self.overview_lines.get(line, {}) if self.overview else self.lines.get(line, {})
            if findings:
                text = '<br><br>'.join('<b>' + escape(title) + '</b><br>'
                                      + escape(tr('checker.problem')) + ': ' + escape(description)
                                      + '<br>' + escape(tr('checker.improvement')) + ': ' + escape(improvement)
                                      for title, description, improvement in findings.values())
                QToolTip.showText(event.globalPos(), text, self.editor)
            else:
                QToolTip.hideText()
            return True
        return super().eventFilter(watched, event)
