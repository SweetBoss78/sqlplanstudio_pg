"""줄 번호가 있는 SQL/실행계획 입력 화면과 샘플 읽기."""

from common.i18n import msg
from .i18n import tr, action as ui_action

from dataclasses import replace
from pathlib import Path
import re
from ..paths import editable_resource_path

from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QElapsedTimer, QEvent, QPropertyAnimation, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QContextMenuEvent, QFontMetrics, QIcon, QKeySequence, QPainter, QPen, QShortcut, QTextCursor, QTextDocument, QTextCharFormat, QTextFormat
from PySide6.QtWidgets import (
    QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QLineEdit, QMenu, QPlainTextEdit,
    QPushButton, QSizePolicy, QSplitter, QTabBar, QTabWidget, QTextEdit, QToolButton, QToolTip, QVBoxLayout, QWidget,
)

from ..models import AnalysisInput
from common.ui_panels import PANEL_HEADER_HEIGHT, configure_result_body, header_separator, toolbar_group
from common.ui_switches import SlideSwitch
from common.ai_rewrite_prompts import RewritePromptError, load_rewrite_prompts
from ..services.sample_queries import SampleQueryError, load_sample_queries
from ..services.sql_parentheses import find_parentheses
from ..services.sql_statement_range import StatementIndex
from .icons import icon, apply_button_icon, ICON_DIR
from .sql_rewrite_scope import ScopeChipMenu, editor_scope
from .query_result import QueryResultView
from common.ui_theme import theme_color, theme_rgba, on_theme_changed, themed_style
from common.ui_icons import svg_icon, TABLER_DIR, set_button_icon
from .sql_toolbar_style import style_sql_actions
from .sql_action_button import SqlActionButton
from common.ui_fonts import font_manager, font_for_role, set_font_role
from common.text_tables import display_width
from common.sql_highlighter import SqlSyntaxHighlighter


class _LineNumberArea(QWidget):
    def __init__(self, editor: "LineNumberEditor") -> None:
        super().__init__(editor)
        self.editor = editor
        # paint_numbers fills every dirty pixel; avoid an intermediate erase.
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)

    def sizeHint(self) -> QSize:
        return QSize(self.editor.number_area_width(), 0)

    def paintEvent(self, event) -> None:
        self.editor.paint_numbers(event)

    def event(self,event):
        if event.type()==QEvent.Type.ToolTip and self.editor._show_metrics:
            text=self.editor.metric_tooltip_at(event.pos())
            if text:
                QToolTip.showText(event.globalPos(),text,self)
            else:
                QToolTip.hideText()
            event.accept()
            return True
        return super().event(event)

    def mousePressEvent(self, event) -> None:
        if self.editor._show_metrics and event.button() == Qt.MouseButton.LeftButton:
            block = self.editor.firstVisibleBlock()
            top = self.editor.blockBoundingGeometry(block).translated(self.editor.contentOffset()).top()
            y = event.position().y()
            while block.isValid() and top <= y:
                height = self.editor.blockBoundingRect(block).height()
                if block.isVisible() and top <= y < top + height:
                    self.editor.gutter_line_clicked.emit(block.blockNumber() + 1)
                    event.accept()
                    return
                top += height
                block = block.next()
        super().mousePressEvent(event)


class _MetricHeader(QWidget):
    """Fixed thin header above the Raw text viewport and metric gutter."""

    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.setToolTip('Time (Sec) · I/O (Buffers)')

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(event.rect(), QColor(theme_color('header')))
        painter.setFont(font_for_role('line_numbers') if font_manager() is not None else self.editor.font())
        painter.setPen(QColor(theme_color('secondary')))
        width = self.editor.metric_column_width()
        for column,path,color in ((0,TABLER_DIR/'clock.svg',theme_color('before_fg')),
                                  (1,ICON_DIR/'arrows-up-down.svg',theme_color('after_fg'))):
            size=min(16,self.height()-4,width-4)
            pixmap=svg_icon(path,{'#52647b':color,'currentColor':color}).pixmap(size,size)
            painter.drawPixmap(column*width+(width-size)//2,(self.height()-size)//2,pixmap)
        painter.setPen(QColor(theme_color('border')))
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))


class LineNumberEditor(QPlainTextEdit):
    _PARENTHESIS_MARKER = int(QTextFormat.Property.UserProperty) + 41
    _REFERENCE_LINE_MARKER = int(QTextFormat.Property.UserProperty) + 42
    _OPERATION_WARNING_MARKER = int(QTextFormat.Property.UserProperty) + 43
    _ALIAS_USAGE_MARKER = int(QTextFormat.Property.UserProperty) + 44
    _WORD_OCCURRENCE_MARKER = int(QTextFormat.Property.UserProperty) + 45
    _ERROR_LINE_MARKER = int(QTextFormat.Property.UserProperty) + 46
    word_double_clicked = Signal(str)
    line_double_clicked = Signal(str)
    gutter_line_clicked = Signal(int)
    rewrite_requested = Signal(object)
    index_design_requested = Signal()
    auto_tuning_requested = Signal()
    sql_check_requested = Signal()
    stat_usage_requested = Signal(str)
    index_list_requested = Signal(str, QPoint)
    snapshot_registration_requested = Signal(bool)

    def __init__(self, parent=None, *, show_metrics: bool = False,
                 show_statement_scope: bool = False, show_minimap: bool = False) -> None:
        super().__init__(parent)
        on_theme_changed(self, self._refresh_theme_selections)
        self.setProperty('fontRole', 'code')
        self.setProperty("codeEditor", True)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self._show_metrics = show_metrics
        self._show_statement_scope = show_statement_scope
        self._statement_index = StatementIndex()
        self._active_statement = None
        self._found_selection: tuple[int, int] | None = None
        # Document text, end of the SQL last taken for execution, and whether it was selected.
        self.execution_source: tuple[str, int, bool] | None = None
        self._ai_statement_lines = None
        self._statement_timer = QTimer(self)
        self._statement_timer.setSingleShot(True)
        self._statement_timer.setInterval(75)
        self._statement_timer.timeout.connect(self._rebuild_statement_index)
        self._rewrite_prompts_path: Path | None = None
        self.rewrite_available = True
        self.index_design_enabled = False
        self.auto_tuning_enabled = False
        self.index_design_available = True
        self.sql_check_enabled = False
        self.sql_check_available = True
        self.stat_usage_enabled = False
        self.stat_usage_available = True
        self.snapshot_registration_enabled = False
        self.parentheses_enabled = False
        self.alias_usage_enabled = False
        self.space_indent_enabled = False
        self._column_guide_enabled = True
        self._column_guide_x = None
        self._line_metrics: dict[int, tuple[float | None, float | None]] = {}
        self._metric_tooltips: dict[int,tuple[str,str]] = {}
        self._line_markers: dict[int, str] = {}
        self._selected_operation_lines: frozenset[int] = frozenset()
        self._metric_maxima = (0.0, 0.0)
        self.number_area = _LineNumberArea(self)
        self.metric_header = _MetricHeader(self) if show_metrics else None
        from .editor_minimap import EditorMinimap
        self.minimap = None
        self._minimap_enabled = show_minimap
        if show_minimap:
            self.minimap = EditorMinimap(self)
        self.blockCountChanged.connect(self._update_margin)
        self.updateRequest.connect(self._update_numbers)
        self.textChanged.connect(lambda: self.set_line_metrics({}))
        self.textChanged.connect(self.clear_parentheses_highlight)
        self.textChanged.connect(lambda: self.set_reference_line(None))
        self.textChanged.connect(self.clear_error_location)
        self.cursorPositionChanged.connect(self._update_column_guide)
        self.cursorPositionChanged.connect(self.clear_alias_usage)
        self.textChanged.connect(self.clear_alias_usage)
        if show_statement_scope:
            self.cursorPositionChanged.connect(self._clear_word_occurrences)
            self.selectionChanged.connect(self._clear_word_occurrences)
            self.textChanged.connect(self._clear_word_occurrences)
        if show_statement_scope:
            self.document().contentsChange.connect(self._schedule_statement_index)
            self.cursorPositionChanged.connect(self._update_statement_scope)
        self.horizontalScrollBar().valueChanged.connect(lambda _value: self.viewport().update())
        self._update_margin()
        set_font_role(self, 'code')
        if font_manager() is not None:
            font_manager().changed.connect(self._update_margin)
            font_manager().changed.connect(self.number_area.update)

    def _schedule_statement_index(self, _position: int, removed: int, added: int) -> None:
        # Syntax formatting is not a SQL edit. Keep the old marker visible until
        # a coalesced rebuild replaces it atomically, rather than hide/show it.
        if not removed and not added:
            return
        self._statement_timer.start()

    def _rebuild_statement_index(self) -> None:
        self._statement_index = StatementIndex(self.toPlainText())
        self._update_statement_scope()

    def _update_statement_scope(self) -> None:
        if self._statement_timer.isActive():
            return
        statement = self._statement_index.at(self.textCursor().position())
        previous = self._active_statement
        self._active_statement = statement
        lines = lambda item: (item.first_line, item.last_line) if item is not None else None
        if self._ai_statement_lines is None and lines(statement) != lines(previous):
            # Statement offsets may change while its visible line span stays put.
            self.number_area.update(self.number_area_width() - 4, 0, 2,
                                    self.number_area.height())

    def set_ai_statement_scope(self, start_utf16: int | None = None,
                               end_utf16: int | None = None) -> None:
        """Pin the request's line span independently of the moving caret."""
        if not self._show_statement_scope:
            return
        lines = None
        if start_utf16 is not None and end_utf16 is not None:
            first = self.document().findBlock(start_utf16)
            last = self.document().findBlock(max(start_utf16, end_utf16 - 1))
            if first.isValid() and last.isValid():
                lines = (first.blockNumber(), last.blockNumber())
        if lines != self._ai_statement_lines:
            self._ai_statement_lines = lines
            self.number_area.update(self.number_area_width() - 4, 0, 2,
                                    self.number_area.height())

    def current_statement_sql(self) -> str:
        """Resolve pending edits immediately before executing the caret's SQL."""
        if self._statement_timer.isActive():
            self._statement_timer.stop()
            self._rebuild_statement_index()
        statement = self._statement_index.at(self.textCursor().position())
        if statement is None:
            return ''
        cursor = QTextCursor(self.document())
        cursor.setPosition(statement.start)
        cursor.setPosition(statement.end, QTextCursor.MoveMode.KeepAnchor)
        return cursor.selectedText().replace('\u2029', '\n')

    def select_found(self, cursor: QTextCursor) -> None:
        """Select a search match; it only marks the place and is not run as a user selection."""
        self._found_selection = (cursor.selectionStart(), cursor.selectionEnd())
        self.setTextCursor(cursor)

    def selected_sql(self) -> str:
        """The user's selection, or '' when it is blank, a search match or a single word."""
        cursor = self.textCursor()
        if (cursor.selectionStart(), cursor.selectionEnd()) == self._found_selection:
            return ''
        text = cursor.selectedText().replace('\u2029', '\n').strip()
        # Double-clicking a name selects it; one word cannot be a query.
        return '' if re.fullmatch(r'[\w$."]*', text) else text

    def execution_sql(self) -> str:
        """The selected SQL first, otherwise the statement at the caret."""
        selected = self.selected_sql()
        if not selected:
            sql = self.current_statement_sql()
            statement = self._statement_index.at(self.textCursor().position())
            self._remember_execution(statement.end if statement is not None else 0, False)
            return sql
        from common.sql_parser import ParseError, parse_sql
        try:
            count = len(parse_sql(selected))
        except (ParseError, RecursionError):
            count = 1  # The DB reports the syntax error with its position.
        if count > 1:
            raise ValueError(msg('SQL을 한 번에 하나만 실행할 수 있습니다. SQL 하나만 선택하세요.'))
        self._remember_execution(self.textCursor().selectionEnd(), True)
        return selected

    def _remember_execution(self, end_utf16: int, selected: bool) -> None:
        text = self.toPlainText()
        end = len(text.encode('utf-16-le')[:end_utf16 * 2].decode('utf-16-le', errors='ignore'))
        self.execution_source = (text, len(text[:end].rstrip()), selected)

    def show_error_location(self, location, *, keep_selection: bool) -> None:
        """Mark the line and the word the DB rejected, and bring them into view."""
        self.clear_error_location()
        text = self.toPlainText()
        position = len(text[:location.offset].encode('utf-16-le')) // 2
        length = re.match(r'(?:[\w$"]+(?:\.[\w$"]+)*)?', text[location.offset:]).end() or 1
        line, word = QTextEdit.ExtraSelection(), QTextEdit.ExtraSelection()
        line.cursor = QTextCursor(self.document().findBlockByNumber(location.line - 1))
        line.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
        word.cursor = QTextCursor(self.document())
        word.cursor.setPosition(position)
        word.cursor.setPosition(min(position + length, self.document().characterCount() - 1),
                                QTextCursor.MoveMode.KeepAnchor)
        word.format.setProperty(self._ERROR_LINE_MARKER, 'word')
        line.format.setProperty(self._ERROR_LINE_MARKER, 'line')
        for selection in (line, word):
            self._style_error_marker(selection.format)
        self.setExtraSelections([*self.extraSelections(), line, word])
        if keep_selection:
            bar = self.verticalScrollBar()
            if not bar.value() <= location.line - 1 < bar.value() + bar.pageStep():
                bar.setValue(max(0, location.line - 1 - bar.pageStep() // 2))
        else:
            cursor = QTextCursor(self.document())
            cursor.setPosition(position)
            self.setTextCursor(cursor)
            self.ensureCursorVisible()

    def _style_error_marker(self, style) -> None:
        color = QColor(theme_color('danger'))
        if style.property(self._ERROR_LINE_MARKER) == 'word':
            style.setUnderlineColor(color)
            style.setUnderlineStyle(QTextCharFormat.UnderlineStyle.WaveUnderline)
        else:
            color.setAlpha(50)
            style.setBackground(color)

    def clear_error_location(self) -> None:
        self.setExtraSelections([selection for selection in self.extraSelections()
                                 if not selection.format.property(self._ERROR_LINE_MARKER)])

    def plan_text(self) -> str:
        annotations = getattr(self, '_plan_annotation_lines', {})
        return '\n'.join(annotations.get(line, line) for line in self.toPlainText().split('\n'))

    def keyPressEvent(self, event) -> None:
        modifiers = event.modifiers()
        if (self.space_indent_enabled and not self.isReadOnly()
                and not modifiers & (Qt.KeyboardModifier.ControlModifier
                                     | Qt.KeyboardModifier.AltModifier
                                     | Qt.KeyboardModifier.MetaModifier)
                and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)):
            cursor = self.textCursor()
            start = QTextCursor(cursor)
            start.setPosition(cursor.selectionStart())
            start.movePosition(QTextCursor.MoveOperation.StartOfBlock, QTextCursor.MoveMode.KeepAnchor)
            prefix = start.selectedText()
            whitespace = prefix[:len(prefix) - len(prefix.lstrip(' \t'))]
            indent = self._tab_column(whitespace)
            cursor.beginEditBlock()
            cursor.removeSelectedText()
            cursor.insertBlock()
            cursor.insertText(' ' * indent)
            cursor.endEditBlock()
            self.setTextCursor(cursor)
            self.ensureCursorVisible()
            event.accept()
            return
        if (self.space_indent_enabled and not self.isReadOnly()
                and not modifiers & (Qt.KeyboardModifier.ControlModifier
                                     | Qt.KeyboardModifier.AltModifier
                                     | Qt.KeyboardModifier.MetaModifier)
                and event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab)):
            outdent = event.key() == Qt.Key.Key_Backtab or bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
            self._change_space_indent(outdent)
            event.accept()
            return
        super().keyPressEvent(event)

    def _change_space_indent(self, outdent: bool) -> None:
        cursor = self.textCursor()
        if not cursor.hasSelection():
            prefix_cursor = QTextCursor(cursor)
            prefix_cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock, QTextCursor.MoveMode.KeepAnchor)
            prefix = prefix_cursor.selectedText()
            column = self._tab_column(prefix)
            if not outdent:
                cursor.insertText(' ' * (4 - column % 4))
            elif column:
                target = column - (column % 4 or 4)
                remaining = prefix
                while remaining and remaining[-1] in ' \t' and self._tab_column(remaining) > target:
                    remaining = remaining[:-1]
                removed = len(prefix) - len(remaining)
                if removed:
                    cursor.movePosition(QTextCursor.MoveOperation.PreviousCharacter,
                                        QTextCursor.MoveMode.KeepAnchor, removed)
                    cursor.insertText(' ' * max(0, target - self._tab_column(remaining)))
            self.setTextCursor(cursor)
            return
        start, end = cursor.selectionStart(), cursor.selectionEnd()
        document = self.document()
        first = document.findBlock(start)
        last = document.findBlock(end)
        # A selection ending at the next line's start excludes that line.
        if end > start and last.position() == end:
            last = last.previous()
        blocks = []
        block = first
        while block.isValid():
            blocks.append((block.position(), block.text()))
            if block == last:
                break
            block = block.next()
        edit = QTextCursor(document)
        edit.beginEditBlock()
        for position, text in reversed(blocks):
            edit.setPosition(position)
            count = len(text) - len(text.lstrip(' \t'))
            column = self._tab_column(text[:count])
            target = max(0, column - (column % 4 or 4)) if outdent else column + 4 - column % 4
            edit.setPosition(position + count, QTextCursor.MoveMode.KeepAnchor)
            edit.insertText(' ' * target)
        edit.endEditBlock()
        self.setTextCursor(cursor)

    @staticmethod
    def _tab_column(text):
        column = 0
        for character in text:
            column += 4 - column % 4 if character == '\t' else display_width(character)
        return column

    def set_line_metrics(self, metrics: dict[int, tuple[float | None, float | None]],*,tooltips=None) -> None:
        """Refresh Time/Buffer ratios and values; clear on source edits."""
        self._line_metrics = dict(metrics)
        self._metric_tooltips=dict(tooltips or {})
        self._metric_maxima = tuple(
            max((ratios[column] for ratios in metrics.values() if ratios[column] is not None), default=0.0)
            for column in range(2)
        )
        self._update_margin()
        self.number_area.update()

    def metric_tooltip_at(self,point):
        column=point.x()//self.metric_column_width()
        if column not in (0,1):
            return ''
        block=self.firstVisibleBlock()
        top=self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        while block.isValid() and top<=point.y():
            height=self.blockBoundingRect(block).height()
            if block.isVisible() and top<=point.y()<top+height:
                return self._metric_tooltips.get(block.blockNumber()+1,('',''))[column]
            top+=height
            block=block.next()
        return ''

    def mouseDoubleClickEvent(self, event) -> None:
        super().mouseDoubleClickEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            if self._show_statement_scope:
                self._highlight_word_occurrences()
            word = self.textCursor().selectedText().strip()
            if word:
                self.word_double_clicked.emit(word)
            self.line_double_clicked.emit(self.cursorForPosition(event.position().toPoint()).block().text())

    def _clear_word_occurrences(self):
        selections = self.extraSelections()
        remaining = [item for item in selections
                     if not item.format.property(self._WORD_OCCURRENCE_MARKER)]
        if len(remaining) != len(selections):
            self.setExtraSelections(remaining)
        if self.minimap is not None:
            self.minimap.set_word_match_lines(())

    def _highlight_word_occurrences(self, word=None):
        """Highlight a word without moving the cursor; SQL stays statement-scoped."""
        self._clear_word_occurrences()
        selected = self.textCursor()
        word = selected.selectedText() if word is None else word
        if not word or not re.fullmatch(r'[\w$]+', word):
            return
        start, end = 0, self.document().characterCount() - 1
        if self._show_statement_scope:
            if self._statement_timer.isActive():
                self._statement_timer.stop()
                self._rebuild_statement_index()
            statement = self._statement_index.at(selected.selectionStart())
            if statement is None or selected.selectionEnd() > statement.end:
                return
            start, end = statement.start, statement.end
        selections = list(self.extraSelections())
        match_lines = set()
        position = start
        document = self.document()
        while position < end:
            match = document.find(word, position, QTextDocument.FindFlag.FindWholeWords)
            if match.isNull() or match.selectionEnd() > end:
                break
            position = match.selectionEnd()
            match_lines.add(match.blockNumber())
            if (selected.hasSelection() and match.selectionStart() == selected.selectionStart()
                    and match.selectionEnd() == selected.selectionEnd()):
                continue
            highlight = QTextEdit.ExtraSelection()
            highlight.cursor = match
            highlight.format.setProperty(self._WORD_OCCURRENCE_MARKER, True)
            highlight.format.setBackground(QColor(theme_color('match_bg')))
            highlight.format.setForeground(QColor(theme_color('match_text')))
            selections.append(highlight)
        self.setExtraSelections(selections)
        if self.minimap is not None:
            self.minimap.set_word_match_lines(match_lines)

    def mousePressEvent(self, event) -> None:
        self.clear_alias_usage()
        super().mousePressEvent(event)

    def clear_alias_usage(self):
        selections = self.extraSelections()
        remaining = [item for item in selections if not item.format.property(self._ALIAS_USAGE_MARKER)]
        if len(remaining) != len(selections):
            self.setExtraSelections(remaining)

    def _find_alias_usage(self, position):
        from ..services.sql_alias_usage import alias_usage_ranges
        self.clear_alias_usage()
        matches = alias_usage_ranges(self.toPlainText(), position)
        if not matches:
            QToolTip.showText(self.mapToGlobal(self.cursorRect().bottomRight()),tr('editor.alias_usage.empty'),self)
            return
        selections = list(self.extraSelections())
        color = QColor(theme_color('accent'))
        color.setAlpha(65)
        for start,end in matches:
            selection = QTextEdit.ExtraSelection()
            selection.cursor = QTextCursor(self.document())
            selection.cursor.setPosition(start)
            selection.cursor.setPosition(end,QTextCursor.MoveMode.KeepAnchor)
            selection.format.setProperty(self._ALIAS_USAGE_MARKER,True)
            selection.format.setBackground(color)
            selections.append(selection)
        self.setExtraSelections(selections)

    def set_rewrite_prompts(self, path: Path) -> None:
        self._rewrite_prompts_path = path

    def contextMenuEvent(self, event) -> None:
        menu = self.createStandardContextMenu()
        menu.setToolTipsVisible(True)
        # Standard editing, navigation, DB lookup and display settings.
        if self.alias_usage_enabled or self.parentheses_enabled:
            menu.addSeparator()
        if self.alias_usage_enabled:
            position = (self.textCursor().position() if event.reason() == QContextMenuEvent.Reason.Keyboard else
                        self.cursorForPosition(event.pos()).position())
            alias_action = menu.addAction(tr('editor.alias_usage.title'))
            alias_action.setToolTip(tr('editor.alias_usage.hint'))
            alias_action.triggered.connect(lambda _checked=False, p=position:self._find_alias_usage(p))
        if self.parentheses_enabled:
            for key, find_end in (('find_start', False), ('find_end', True)):
                action = menu.addAction(tr('ui.plan_input.parentheses.' + key))
                action.triggered.connect(lambda _checked=False, end=find_end: self._find_parentheses(end))
            clear = menu.addAction(tr('ui.plan_input.parentheses.clear'))
            clear.setEnabled(any(selection.format.property(self._PARENTHESIS_MARKER) for selection in self.extraSelections()))
            clear.triggered.connect(self.clear_parentheses_highlight)
        self.add_object_actions(menu, self.textCursor().selectedText().strip(), event.globalPos())
        self.add_snapshot_registration_actions(menu)
        menu.addSeparator()
        guide_action = menu.addAction(tr('ui.plan_input.column_guide_291758f1'))
        guide_action.setCheckable(True)
        guide_action.setChecked(self._column_guide_enabled)
        guide_action.setToolTip(tr('ui.plan_input.show_a_vertical_guide_at_the_current_cursor_colu_de58e2b3'))
        guide_action.toggled.connect(self._set_column_guide)
        try:
            menu.exec(event.globalPos())
        finally:
            menu.deleteLater()

    def add_object_actions(self, menu: QMenu, identifier: str, position: QPoint) -> None:
        if not self.stat_usage_enabled:
            return
        if menu.actions():
            menu.addSeparator()
        enabled = self.stat_usage_available and bool(identifier)
        indexes = menu.addAction(tr('object_indexes.view'))
        indexes.setEnabled(enabled)
        indexes.triggered.connect(lambda: self.index_list_requested.emit(identifier, position))
        analysis = menu.addAction(tr('stat_usage.title'))
        analysis.setToolTip(tr('stat_usage.menu'))
        analysis.setEnabled(enabled)
        analysis.triggered.connect(lambda: self.stat_usage_requested.emit(identifier))

    def add_snapshot_registration_actions(self, menu: QMenu) -> None:
        """Register the complete plan, never an individual operation or History row."""
        if not self.snapshot_registration_enabled:
            return
        if menu.actions():
            menu.addSeparator()
        for before, key in ((True, 'ui.plan_input.register_as_before_f2594e90'),
                            (False, 'ui.plan_input.register_as_after_ffa8ee8e')):
            action = menu.addAction(tr(key))
            action.setEnabled(not self.isReadOnly() and bool(self.toPlainText().strip()))
            action.triggered.connect(
                lambda _checked=False, selected=before: self.snapshot_registration_requested.emit(selected))

    def _set_column_guide(self, enabled: bool) -> None:
        self._column_guide_enabled = enabled
        self._column_guide_x = self.cursorRect().left()
        self.viewport().update()

    def _update_column_guide(self) -> None:
        x = self.cursorRect().left()
        previous = self._column_guide_x
        self._column_guide_x = x
        if not self._column_guide_enabled or previous == x:
            return
        if previous is not None:
            self.viewport().update(previous - 1, 0, 3, self.viewport().height())
        self.viewport().update(x - 1, 0, 3, self.viewport().height())

    def clear_parentheses_highlight(self) -> None:
        selections = self.extraSelections()
        remaining = [selection for selection in selections if not selection.format.property(self._PARENTHESIS_MARKER)]
        if len(remaining) != len(selections):
            self.setExtraSelections(remaining)

    def set_reference_line(self, line: int | None) -> None:
        selections = [selection for selection in self.extraSelections()
                      if not selection.format.property(self._REFERENCE_LINE_MARKER)]
        block = self.document().findBlockByNumber(line - 1) if line is not None and line > 0 else None
        if block is not None and block.isValid():
            selection = QTextEdit.ExtraSelection()
            selection.cursor = QTextCursor(block)
            selection.format.setProperty(self._REFERENCE_LINE_MARKER, True)
            selection.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
            color = QColor(theme_color('accent'))
            color.setAlpha(65)
            selection.format.setBackground(color)
            selection.format.clearForeground()
            selections.append(selection)
        self.setExtraSelections(selections)

    def _find_parentheses(self, find_end: bool) -> None:
        sql = self.toPlainText()
        # QTextCursor offsets count UTF-16 units; Python offsets count Unicode characters.
        position = len(sql.encode('utf-16-le')[:self.textCursor().position() * 2].decode('utf-16-le', errors='ignore'))
        pair = find_parentheses(sql, position, find_end=find_end)
        self.clear_parentheses_highlight()
        if pair is None:
            QToolTip.showText(self.viewport().mapToGlobal(self.cursorRect().bottomRight()), tr('ui.plan_input.parentheses.not_found'), self)
            return
        start, end = (len(sql[:offset].encode('utf-16-le')) // 2 for offset in pair)
        selection = QTextEdit.ExtraSelection()
        selection.cursor = QTextCursor(self.document())
        selection.cursor.setPosition(start)
        selection.cursor.setPosition(end + 1, QTextCursor.MoveMode.KeepAnchor)
        selection.format.setProperty(self._PARENTHESIS_MARKER, True)
        color = QColor(theme_color('accent'))
        color.setAlpha(40)
        selection.format.setBackground(color)
        self.setExtraSelections([*self.extraSelections(), selection])
        cursor = self.textCursor()
        cursor.setPosition(end if find_end else start)
        self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._column_guide_enabled:
            painter = QPainter(self.viewport())
            pen = QPen(QColor(theme_color('secondary')), 1, Qt.PenStyle.DotLine)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            x = self.cursorRect().left()
            self._column_guide_x = x
            painter.drawLine(x, 0, x, self.viewport().height() - 1)
            painter.end()

    def populate_ai_menu(self, menu: QMenu) -> None:
        """Build header actions from the editor's current availability and prompts."""
        menu.clear()
        for submenu in menu.findChildren(QMenu, options=Qt.FindChildOption.FindDirectChildrenOnly):
            submenu.deleteLater()
        has_sql = bool(self.toPlainText().strip())
        if self.auto_tuning_enabled:
            action = menu.addAction(msg('AI SQL 튜닝'))
            action.setToolTip(msg('AI가 SQL을 직접 고치고 실행해 보면서 결과가 같고 더 빠른 SQL을 찾습니다. (Claude Code CLI 또는 Codex CLI 필요)'))
            action.setEnabled(self.rewrite_available and has_sql)
            action.triggered.connect(lambda _checked=False: self.auto_tuning_requested.emit())
        if self.sql_check_enabled:
            action = menu.addAction(tr('ui.plan_input.ai_sql_check_0540c9be'))
            action.setToolTip(tr('ai.menu.check_hint'))
            action.setEnabled(self.sql_check_available and has_sql)
            action.triggered.connect(lambda _checked=False: self.sql_check_requested.emit())
        if self._rewrite_prompts_path is not None:
            self._add_rewrite_menu(menu)
        if self.index_design_enabled:
            action = menu.addAction(tr('ui.index_design_dialog.ai_index_design_d3f7b99c'))
            action.setToolTip(tr('ai.menu.index_hint'))
            action.setEnabled(self.index_design_available and has_sql)
            action.triggered.connect(lambda _checked=False: self.index_design_requested.emit())

    def _add_rewrite_menu(self, menu: QMenu) -> None:
        rewrite_menu = ScopeChipMenu(tr('ui.plan_input.ai_rewrite_db607362'), menu)
        menu.addMenu(rewrite_menu)
        rewrite_menu.setToolTipsVisible(True)
        rewrite_menu.menuAction().setToolTip(tr('ai.menu.rewrite_hint'))
        rewrite_menu.menuAction().setData('ai_rewrite')
        try:
            prompts = load_rewrite_prompts(self._rewrite_prompts_path)
        except RewritePromptError as error:
            action = rewrite_menu.addAction(str(error))
            action.setEnabled(False)
        else:
            groups=(
                ('remove_column_transformations','in_to_exists','or_to_union_all'),
                ('scalar_subqueries_to_inline_view','aggregate_before_join','union_aggregates_to_grouping_sets'),
                ('rewrite_lateral','remove_lateral','rewrite_materialized','cte_to_inline_join'),
            )
            positions={identifier:(group,order) for group,items in enumerate(groups)
                       for order,identifier in enumerate(items)}
            def add_rewrite(prompt, scope):
                if scope.full and prompt.id == 'remove_column_transformations':
                    prompt = replace(prompt, id='remove_column_transformations_all')
                action = rewrite_menu.add_scoped_action(prompt.label, scope)
                hint_key = 'rewrite.' + prompt.id.removesuffix('_all') + '.hint'
                try:
                    hint = tr(hint_key)
                except KeyError:
                    hint = prompt.label
                action.setToolTip(hint + '\n' + scope.text)
                action.setData(prompt.id)
                action.setEnabled(self.rewrite_available and not self.isReadOnly() and scope.available)
                action.triggered.connect(
                    lambda _checked=False, selected=prompt: self.rewrite_requested.emit(selected)
                )

            full_scope = editor_scope(self, full=True)
            local_scope = editor_scope(self, full=False)
            for prompt in prompts:
                if prompt.id in ('paginate_before_details', 'remove_column_transformations'):
                    add_rewrite(prompt, full_scope)
            rewrite_menu.addSeparator()
            previous_group = None
            for prompt in sorted(prompts, key=lambda item: positions.get(item.id, (len(groups), 0))):
                if prompt.id in ('recommend_rewrite', 'paginate_before_details'):
                    continue
                group = positions.get(prompt.id, (len(groups), 0))[0]
                if previous_group is not None and group != previous_group:
                    rewrite_menu.addSeparator()
                previous_group = group
                add_rewrite(prompt, local_scope)

    def number_column_width(self) -> int:
        metrics = QFontMetrics(font_for_role('line_numbers')) if font_manager() is not None else self.fontMetrics()
        return 18 + metrics.horizontalAdvance("9") * max(3, len(str(max(1, self.blockCount()))))

    def number_area_width(self) -> int:
        return self.number_column_width() + (2 * self.metric_column_width() if self._show_metrics else 0)

    def metric_column_width(self) -> int:
        metrics = QFontMetrics(font_for_role('line_numbers')) if font_manager() is not None else self.fontMetrics()
        maximum = max(100.0, *(value * 100 for value in self._metric_maxima))
        return max(self.number_column_width(), metrics.horizontalAdvance(f'{maximum:.1f}%') + 8)

    def _update_margin(self, _count: int = 0) -> None:
        metrics = QFontMetrics(font_for_role('line_numbers')) if font_manager() is not None else self.fontMetrics()
        header_height = max(18, metrics.height() + 6) if self._show_metrics else 0
        width = self.number_area_width()
        margins = self.viewportMargins()
        right = self.minimap.WIDTH if self.minimap is not None and self._minimap_enabled else 0
        if (margins.left(), margins.top(), margins.right(), margins.bottom()) != (width, header_height, right, 0):
            self.setViewportMargins(width, header_height, right, 0)
        area = self.contentsRect()
        self.number_area.setGeometry(QRect(area.left(), area.top() + header_height, self.number_area_width(), max(0, area.height() - header_height)))
        if self.metric_header is not None:
            self.metric_header.setGeometry(area.left(), area.top(), area.width(), header_height)
            self.metric_header.raise_()
            self.metric_header.update()
        if self.minimap is not None:
            viewport = self.viewport().geometry()
            self.minimap.setGeometry(viewport.right()+1,viewport.top(),right,viewport.height())
            self.minimap.raise_()

    def set_minimap_visible(self, visible: bool) -> None:
        if self.minimap is None:
            return
        self._minimap_enabled = bool(visible)
        self.minimap.setVisible(visible)
        self._update_margin()
        if visible:
            self.minimap.invalidate()

    def _update_numbers(self, rect: QRect, dy: int) -> None:
        if self._show_metrics:
            self.number_area.update()
        elif dy:
            self.number_area.scroll(0, dy)
        elif not self._show_statement_scope:
            self.number_area.update(0, rect.y(), self.number_area.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self._update_margin()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_margin()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange and hasattr(self, 'number_area'):
            self._update_margin()
            self.number_area.update()
            if getattr(self,'minimap',None) is not None:
                self.minimap.invalidate()

    def set_line_markers(self, markers: dict[int, str]) -> None:
        self._line_markers = dict(markers)
        self.number_area.update()

    def set_selected_operation_lines(self, lines=()) -> None:
        selected = frozenset(lines)
        if selected != self._selected_operation_lines:
            self._selected_operation_lines = selected
            self.number_area.update()

    def paint_numbers(self, event) -> None:
        painter = QPainter(self.number_area)
        painter.fillRect(event.rect(), QColor(theme_color('header')))
        column_width = self.metric_column_width() if self._show_metrics else self.number_column_width()
        number_left = column_width * 2 if self._show_metrics else 0
        painter.setPen(QColor(theme_color('border')))
        boundaries = (column_width - 1, 2 * column_width - 1, self.number_area_width() - 1) if self._show_metrics else (column_width - 1,)
        for x in boundaries:
            painter.drawLine(x, event.rect().top(), x, event.rect().bottom())
        painter.setPen(QColor(theme_color('secondary')))
        painter.setFont(font_for_role('line_numbers') if font_manager() is not None else self.font())
        block = self.firstVisibleBlock()
        top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        while block.isValid() and top <= event.rect().bottom():
            height = self.blockBoundingRect(block).height()
            if block.isVisible() and top + height >= event.rect().top():
                statement = self._active_statement
                scope = self._ai_statement_lines
                if scope is None and statement is not None:
                    scope = (statement.first_line, statement.last_line)
                if (self._show_statement_scope and scope is not None
                        and scope[0] <= block.blockNumber() <= scope[1]):
                    # Keep the marker separate from numbers and the existing guide.
                    color = QColor(theme_color('danger' if self._ai_statement_lines is not None else 'accent'))
                    if self._ai_statement_lines is not None:
                        color.setAlpha(190)
                    painter.fillRect(self.number_area_width() - 4, int(top),
                                     2, max(1, int(top + height) - int(top)),
                                     color)
                marker_role = self._line_markers.get(block.blockNumber() + 1)
                if block.blockNumber() + 1 in self._selected_operation_lines:
                    painter.fillRect(self.number_area_width() - 4, int(top),
                                     2, max(1, int(top + height) - int(top)),
                                     QColor(theme_color('accent')))
                if marker_role:
                    painter.fillRect(number_left, int(top), 4, int(height), QColor(theme_color(marker_role)))
                if self._show_metrics:
                    for column, ratio in enumerate(self._line_metrics.get(block.blockNumber() + 1, (None, None))):
                        if ratio is not None:
                            width = int((column_width - 1) * min(max(ratio, 0), 1))
                            bar = QColor(theme_color('active'))
                            bar.setAlpha(140)
                            painter.fillRect(column * column_width, int(top), width, int(height), bar)
                            painter.setPen(QColor(theme_color('text')))
                            painter.drawText(
                                QRect(column * column_width, int(top), column_width - 1, self.fontMetrics().height()),
                                Qt.AlignmentFlag.AlignCenter, f'{ratio * 100:.1f}%',
                            )
                painter.setPen(QColor(theme_color('secondary')))
                painter.drawText(
                    number_left, int(top), self.number_column_width() - 6, self.fontMetrics().height(),
                    Qt.AlignmentFlag.AlignRight, str(block.blockNumber() + 1),
                )
            top += height
            block = block.next()
        if self._show_metrics:
            painter.setPen(QColor(theme_color('danger')))
            guide_top = event.rect().top()
            for column, maximum in enumerate(self._metric_maxima):
                if maximum > 0 and guide_top <= event.rect().bottom():
                    x = column * column_width + int((column_width - 1) * min(maximum, 1))
                    painter.drawLine(x, guide_top, x, event.rect().bottom())
            # Complete the gutter's outer edge independently of the editor
            # frame, which can be hidden by the workspace stylesheet.
            painter.setPen(QColor(theme_color('border')))
            bounds = self.number_area.rect()
            painter.drawLine(0, 0, 0, bounds.height() - 1)
            painter.drawLine(0, bounds.height() - 1, bounds.width() - 1, bounds.height() - 1)
        painter.end()

    def _refresh_theme_selections(self):
        selections = self.extraSelections()
        for selection in selections:
            if selection.format.property(self._WORD_OCCURRENCE_MARKER):
                selection.format.setBackground(QColor(theme_color('match_bg')))
                selection.format.setForeground(QColor(theme_color('match_text')))
                continue
            if selection.format.property(self._ALIAS_USAGE_MARKER):
                color = QColor(theme_color('accent'))
                color.setAlpha(65)
                selection.format.setBackground(color)
                continue
            if selection.format.property(self._OPERATION_WARNING_MARKER):
                selection.format.setForeground(QColor(theme_color('danger')))
                selection.format.clearBackground()
                continue
            if selection.format.property(self._REFERENCE_LINE_MARKER):
                color = QColor(theme_color('accent'))
                color.setAlpha(65)
                selection.format.setBackground(color)
                selection.format.clearForeground()
                continue
            if selection.format.property(self._ERROR_LINE_MARKER):
                self._style_error_marker(selection.format)
                continue
            if selection.format.property(self._PARENTHESIS_MARKER):
                color = QColor(theme_color('accent'))
                color.setAlpha(40)
                selection.format.setBackground(color)
                continue
            selection.format.setBackground(QColor(theme_color(getattr(self, '_theme_highlight_role', 'selection'))))
            selection.format.setForeground(QColor(theme_color(getattr(self, '_theme_highlight_text', 'text'))))
        self.setExtraSelections(selections)
        self.viewport().update()
        self.number_area.update()
        if self.metric_header is not None:
            self.metric_header.update()


class _ExecutionOverlay(QWidget):
    """Result/Execution Plan 탭 아래 본문 전체를 덮는 실행 상태 패널."""

    def __init__(self, parent: QWidget, cancel_button: QPushButton, monitor_button: QPushButton) -> None:
        super().__init__(parent)
        self.setObjectName("executionOverlay")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        def refresh_overlay():
            self.setStyleSheet('QWidget#executionOverlay { background: transparent; }'
                'QFrame#executionPanel { background: ' + theme_rgba('overlay', 135) +
                '; border: 1px solid ' + theme_rgba('border', 140) + '; border-radius: 8px; }'
                'QFrame#executionStatusPanel { background: transparent; border: none; }')
        on_theme_changed(self, refresh_overlay)
        refresh_overlay()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        panel = QFrame(self)
        panel.setObjectName("executionPanel")
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(8, 8, 8, 8)
        panel_layout.setSpacing(8)
        status_panel = QFrame(panel)
        status_panel.setObjectName('executionStatusPanel')
        status_layout = QHBoxLayout(status_panel)
        status_layout.setContentsMargins(10, 4, 10, 4)
        status_layout.addStretch()
        status_layout.addWidget(cancel_button)
        status_layout.addWidget(monitor_button)
        status_layout.addStretch()
        panel_layout.addStretch(1)
        panel_layout.addWidget(status_panel)
        panel_layout.addStretch(1)
        layout.addWidget(panel)
        self._opacity = QGraphicsOpacityEffect(self)
        self._opacity.setOpacity(1)
        self.setGraphicsEffect(self._opacity)
        self._fade = QPropertyAnimation(self._opacity, b'opacity', self)
        self._fade.setDuration(240)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade.finished.connect(self._finish_hide)
        parent.installEventFilter(self)
        parent.currentWidget().parentWidget().installEventFilter(self)
        parent.currentChanged.connect(self._update_geometry)
        self.hide()

    def show_running(self):
        self._fade.stop()
        self._opacity.setOpacity(1)
        self._update_geometry()
        self.show()
        self.raise_()

    def fade_out(self):
        if not self.isVisible() or self._fade.state() == QAbstractAnimation.State.Running:
            return
        self._fade.setStartValue(self._opacity.opacity())
        self._fade.setEndValue(0)
        self._fade.start()

    def _finish_hide(self):
        self.hide()

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.Resize:
            QTimer.singleShot(0, self._update_geometry)
        return super().eventFilter(watched, event)

    def _update_geometry(self, *_args):
        tabs = self.parentWidget()
        page = tabs.currentWidget()
        if page is not None:
            pane = page.parentWidget()
            self.setGeometry(QRect(pane.mapTo(tabs, QPoint(0, 0)), pane.size()))


class PlanInput(QWidget):
    input_changed = Signal()
    analyze_requested = Signal()
    sample_requested = Signal(str)
    db_analyze_requested = Signal()
    db_plan_requested = Signal()
    db_generic_plan_requested = Signal()
    sql_settings_requested = Signal()
    db_execute_requested = Signal()
    execute_analyze_requested = Signal()
    execution_cancel_requested = Signal()
    execution_monitor_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._replacing = False
        self._profile_color = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.splitter.setHandleWidth(7)
        self.sql_editor = LineNumberEditor(show_statement_scope=True,show_minimap=True)
        self.sql_editor.alias_usage_enabled = True
        self.sql_highlighter = SqlSyntaxHighlighter(self.sql_editor.document())
        self.sql_editor.setCursorWidth(3)
        self.sql_editor.space_indent_enabled = True
        self.sql_editor.parentheses_enabled = True
        self.plan_editor = LineNumberEditor(show_metrics=True,show_minimap=True)
        self.plan_editor.setCursorWidth(3)
        self.sql_editor.setPlaceholderText(tr('ui.plan_input.enter_sql_you_can_also_paste_and_analyze_an_exec_e0887079'))
        self.plan_editor.setPlaceholderText(tr('ui.plan_input.paste_postgresql_explain_text_5c0f97e9'))
        self.analyze_button = QPushButton(tr('ui.main_window.analyze_plan_text_3b4b8e3b'))
        self.analyze_button.setAutoDefault(False)
        self.analyze_button.setAccessibleName(tr('ui.main_window.analyze_plan_text_3b4b8e3b'))
        self.analyze_button.setToolTip(
            tr('ui.plan_input.analyze_the_pasted_plan_text_and_update_parsed_a_fb96e4cb')
        )
        self.db_analyze_button = SqlActionButton(primary=True)
        self.db_analyze_button.setText(tr('ui.plan_input.analyze_0e524de0'))
        self.db_analyze_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.db_analyze_button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        plan_menu=QMenu(self.db_analyze_button)
        plan_menu.setToolTipsVisible(True)
        self.db_plan_action=plan_menu.addAction(tr('ui.plan_input.plan_ae2f98a0'))
        self.db_plan_action.setToolTip(tr('execution.plan_help'))
        self.db_plan_action.triggered.connect(lambda _checked=False:self.db_plan_requested.emit())
        self.db_generic_plan_action=plan_menu.addAction('Generic Plan')
        self.db_generic_plan_action.setToolTip(tr('execution.generic_plan_help'))
        self.db_generic_plan_action.triggered.connect(lambda _checked=False:self.db_generic_plan_requested.emit())
        # Decided before a plan is analysed, so it belongs to Analyze and not to a view.
        plan_menu.addSeparator()
        self.index_coverage_action = plan_menu.addAction(tr('plan.index_coverage.option'))
        self.index_coverage_action.setCheckable(True)
        self.index_coverage_action.setChecked(True)
        self.index_coverage_action.setToolTip(tr('plan.index_coverage.hint'))
        self.db_analyze_button.setMenu(plan_menu)
        self.db_execute_button = SqlActionButton()
        self.db_execute_button.setText(tr('ui.plan_input.execute_6ea36ce8'))
        self.db_execute_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.db_execute_button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.db_execute_button.setMinimumHeight(32)
        execute_menu = QMenu(self.db_execute_button)
        execute_menu.setToolTipsVisible(True)
        sequence_action = execute_menu.addAction('Execute \u2192 Analyze')
        sequence_action.setToolTip(tr('execution.sequence_help'))
        sequence_action.triggered.connect(lambda _checked=False: self.execute_analyze_requested.emit())
        self.db_execute_button.setMenu(execute_menu)
        self.execute_analyze_group = toolbar_group(self.db_analyze_button,self.db_execute_button)
        self.execute_analyze_group.setAccessibleName('SQL execution actions')
        self.execute_analyze_shortcuts = []
        for key in ('Return', 'Enter'):
            shortcut = QShortcut(QKeySequence(f'Ctrl+{key}'), self.sql_editor)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.setAutoRepeat(False)
            shortcut.activated.connect(self.db_execute_button.click)
            self.execute_analyze_shortcuts.append(shortcut)
        self.db_execute_button.setToolTip(tr('execution.execute_help'))
        self.db_analyze_button.setToolTip(tr('execution.analyze_help'))
        self.clear_button = QPushButton(tr('ui.plan_input.clear'))
        self.clear_button.setAutoDefault(False)
        apply_button_icon(self.clear_button, 'eraser')
        self.clear_button.setToolTip(tr('ui.main_window.reset_sql_execution_plans_and_report_784ca906'))
        self.clear_button.setAccessibleName(tr('ui.main_window.reset_workspace_d4d2c914'))
        self.find_input = QLineEdit()
        self.find_input.setMinimumWidth(90)
        self.find_input.setMaximumWidth(180)
        self.find_input.setClearButtonEnabled(True)
        self.find_input.setAccessibleName('Find in SQL')
        self.find_input.setToolTip(tr('editor.find.hint'))
        self.find_button = QPushButton()
        self.find_button.setAutoDefault(False)
        apply_button_icon(self.find_button,'search',icon_only=True,tooltip=tr('editor.find.hint'))
        self.find_button.setAccessibleName('Find next in SQL')
        from .today_history import TodayHistoryPanel
        self.today_history = TodayHistoryPanel()
        self.today_toggle = SlideSwitch(checked=True)
        self.today_toggle.setAccessibleName(tr('history.toggle'))
        self.today_toggle.setToolTip(tr('today.hint'))
        self.today_toggle.toggled.connect(self._toggle_today_history)
        self.sql_minimap_toggle = SlideSwitch(checked=True)
        self.plan_minimap_toggle = SlideSwitch(checked=True)
        for toggle,editor in ((self.sql_minimap_toggle,self.sql_editor),
                              (self.plan_minimap_toggle,self.plan_editor)):
            toggle.setAccessibleName(tr('editor.minimap.toggle'))
            toggle.setToolTip(tr('editor.minimap.hint'))
            toggle.toggled.connect(editor.set_minimap_visible)
        resources = Path(__file__).resolve().parents[1] / "resources"
        self.sql_editor.set_rewrite_prompts(editable_resource_path("sql_rewrite_prompts.xml"))
        self.ai_button = QPushButton('AI')
        apply_button_icon(self.ai_button, 'sparkles', size=17)
        self.ai_button.setAutoDefault(False)
        self.ai_button.setAccessibleName('AI tools')
        self.ai_menu = QMenu(self.ai_button)
        self.ai_menu.setToolTipsVisible(True)
        self.ai_menu.aboutToShow.connect(lambda: self.sql_editor.populate_ai_menu(self.ai_menu))
        self.ai_button.setMenu(self.ai_menu)
        self._sample_path = editable_resource_path("sample_queries.xml")
        self.more_button = QToolButton()
        self.more_button.setObjectName("sqlMoreButton")
        self.more_button.setIcon(icon('dots-vertical'))
        self.more_button.setIconSize(QSize(20, 20))
        self.more_button.setFixedSize(32, 32)
        self.more_button.setAccessibleName(tr('ui.plan_input.more_sql_actions_fa13babe'))
        self.more_button.setToolTip(tr('ui.plan_input.more_actions_sample_sql_088aacd3'))
        self.more_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        more_menu = QMenu(self.more_button)
        self._sample_menu = more_menu.addMenu(tr('ui.plan_input.sample_sql_bc65bdce'))
        self._sample_menu.menuAction().setData('samples')
        more_menu.aboutToShow.connect(self._refresh_sample_actions)
        self.more_button.setMenu(more_menu)
        style_sql_actions(self.db_analyze_button, self.db_execute_button,
                          None, None,
                          (self.clear_button, self.more_button, self.find_button),
                          neutral_actions=(self.analyze_button, self.ai_button))
        self._resources = resources
        self.db_analyze_button.setEnabled(False)
        self.db_plan_action.setEnabled(False)
        self.db_generic_plan_action.setEnabled(False)
        self.db_execute_button.setEnabled(False)
        self.execution_cancel_button = QPushButton()
        self.execution_monitor_button = QPushButton('Monitor')
        self.execution_monitor_button.setAutoDefault(False)
        self.execution_monitor_button.setObjectName('executionMonitorButton')
        self.execution_monitor_button.setMinimumHeight(32)
        self.execution_monitor_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.execution_monitor_button.setToolTip('Open SQL Execution Monitor')
        themed_style(self.execution_monitor_button, '''
            QPushButton#executionMonitorButton {
                background: @header@; color: @text@;
                border: 1px solid @button_border@; border-radius: 5px;
                padding: 5px 12px;
            }
            QPushButton#executionMonitorButton:hover {
                background: @hover@; border-color: @accent@;
            }
            QPushButton#executionMonitorButton:pressed {
                background: @active@; color: @on_active@;
            }
            QPushButton#executionMonitorButton:disabled {
                background: @disabled@; color: @disabled_text@;
                border-color: @border@;
            }
        ''')
        self.execution_monitor_button.clicked.connect(self.execution_monitor_requested.emit)
        self._execution_operation = 'Execute'
        self._execution_cancelling = False
        self._execution_clock = QElapsedTimer()
        self._execution_elapsed_ms = 0
        self._completed_execute_seconds = None
        self._execution_clock_timer = QTimer(self)
        self._execution_clock_timer.setInterval(50)
        self._execution_clock_timer.timeout.connect(self._refresh_execution_indicator)
        self.execution_cancel_button.setObjectName("executionCancelButton")
        self.execution_cancel_button.setAccessibleName('Execute (Cancel)')
        self.execution_cancel_button.setToolTip(tr('ui.plan_input.click_to_cancel_the_running_sql_1a2a98e6'))
        self.execution_cancel_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.execution_cancel_button.setAutoDefault(False)
        cancel_text = QLabel('Execute (<u>Cancel</u>)', self.execution_cancel_button)
        self.execution_cancel_text = cancel_text
        cancel_text.setTextFormat(Qt.TextFormat.RichText)
        cancel_text.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        cancel_text.setStyleSheet(
            "background: transparent; border: none; padding: 0; font-size: 16px; font-weight: 600;"
        )
        cancel_layout = QHBoxLayout(self.execution_cancel_button)
        cancel_layout.setContentsMargins(0, 0, 0, 0)
        cancel_layout.setSpacing(0)
        cancel_layout.addWidget(cancel_text)
        self.execution_cancel_button.setFixedSize(cancel_text.sizeHint() + QSize(24, 12))
        for title, editor in (("SQL", self.sql_editor), ("Execution Plan", self.plan_editor)):
            group = QFrame()
            group.setProperty("editorCard", True)
            group_layout = QVBoxLayout(group)
            group_layout.setContentsMargins(0, 0, 0, 0)
            group_layout.setSpacing(0)
            if editor is self.plan_editor:
                group.setProperty('editorCard', False)
                configure_result_body(group, group_layout)
            header = QWidget()
            if editor is self.sql_editor:
                header.setProperty("editorHeader", True)
                header.setFixedHeight(PANEL_HEADER_HEIGHT)
            header_rows = QVBoxLayout(header)
            header_rows.setContentsMargins(0, 0, 0, 0)
            header_rows.setSpacing(0)
            header_layout = QHBoxLayout()
            header_rows.addLayout(header_layout)
            header_layout.setContentsMargins(10, 5, 10, 5)
            header_layout.setSpacing(9)
            if editor is self.sql_editor:
                dot = QLabel(tr('ui.plan_input.message_02b4ebd4'))
                dot.setObjectName("sectionDot")
                self.sql_section_dot = dot
                header_layout.addWidget(dot)
                label = QLabel(title)
                label.setProperty("sectionTitle", True)
                header_layout.addWidget(label)
                self.sql_settings_button = QToolButton()
                set_button_icon(self.sql_settings_button, 'settings', icon_only=True,
                                tooltip=tr('sql_execution_settings.title'))
                self.sql_settings_button.clicked.connect(
                    lambda _checked=False:self.sql_settings_requested.emit())
                themed_style(self.sql_settings_button,
                    'QToolButton {padding:3px;}'
                    'QToolButton[executionOptionsActive="true"] {'
                    'background:@selection@;color:@accent@;border:1px solid @accent@;border-radius:4px;}')
                header_layout.addWidget(self.sql_settings_button)
                header_layout.addWidget(header_separator())
                header_layout.addWidget(self.execute_analyze_group)
                header_layout.addWidget(header_separator())
                header_layout.addWidget(self.ai_button)
                header_layout.addWidget(header_separator())
                header_layout.addWidget(self.clear_button)
                header_layout.addWidget(header_separator())
                find_label=QLabel('Find')
                find_label.setBuddy(self.find_input)
                header_layout.addWidget(find_label)
                header_layout.addWidget(self.find_input)
                header_layout.addWidget(self.find_button)
                header_layout.addWidget(self.more_button)
                header_layout.addStretch()
                header_layout.addWidget(toolbar_group(QLabel(tr('editor.minimap.toggle')),self.sql_minimap_toggle))
                header_layout.addWidget(toolbar_group(QLabel(tr('history.toggle')),self.today_toggle))
                self.sql_header_layout = header_layout
            else:
                header_layout.setContentsMargins(0, 0, 0, 0)
                header_layout.setSpacing(6)
                self.plan_header_rows = header_rows
                self.plan_header_layout = header_layout
                self.plan_content_layout = group_layout
                header_layout.addStretch()
            group_layout.addWidget(header)
            if editor is self.sql_editor:
                self.sql_history_splitter=QSplitter(Qt.Orientation.Horizontal)
                self.sql_history_splitter.setChildrenCollapsible(False)
                self.sql_history_splitter.addWidget(editor)
                self.sql_history_splitter.addWidget(self.today_history)
                self.sql_history_splitter.setStretchFactor(0,1)
                self.sql_history_splitter.setStretchFactor(1,0)
                self.sql_history_splitter.setSizes([1000,self.today_history.DEFAULT_WIDTH])
                group_layout.addWidget(self.sql_history_splitter,1)
            else:
                group_layout.addWidget(editor, 1)
            if editor is self.sql_editor:
                self.splitter.addWidget(group)
            else:
                self.output_tabs = QTabWidget()
                self.output_tabs.setIconSize(QSize(12, 12))
                tab_dot = QIcon(str(resources / 'section_dot.svg'))
                self.query_results = QueryResultView()
                self.output_tabs.addTab(self.query_results, tab_dot, tr('ui.plan_input.result_5faa59d4'))
                self.plan_tab = group
                self.output_tabs.addTab(group, tab_dot, tr('ui.plan_input.execution_plan_51fc6d36'))
                output_panel = QWidget()
                output_layout = QVBoxLayout(output_panel)
                output_layout.setContentsMargins(0, 0, 0, 0)
                output_layout.setSpacing(0)
                self.output_header = QHBoxLayout()
                self.output_header.setContentsMargins(0, 0, 0, 0)
                self.output_header.setSpacing(4)
                self.output_navigation = QTabBar()
                set_font_role(self.output_navigation, 'header')
                self.output_navigation.setStyleSheet('QTabBar::tab { font-weight: bold; }')
                self.output_navigation.setExpanding(False)
                self.output_navigation.setDrawBase(False)
                self.output_navigation.setIconSize(QSize(12, 12))
                for index in range(self.output_tabs.count()):
                    self.output_navigation.addTab(self.output_tabs.tabIcon(index), self.output_tabs.tabText(index))
                self.output_navigation.currentChanged.connect(self.output_tabs.setCurrentIndex)
                self.output_tabs.currentChanged.connect(self.output_navigation.setCurrentIndex)
                self.output_tabs.tabBar().hide()
                self.output_header.addWidget(self.output_navigation)
                self.output_header.addWidget(header_separator())
                self.output_header.addStretch()
                output_layout.addLayout(self.output_header)
                output_layout.addWidget(self.output_tabs, 1)
                self.splitter.addWidget(output_panel)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([400, 400])
        layout.addWidget(self.splitter, 1)
        self.analyze_button.clicked.connect(lambda _checked=False: self.analyze_requested.emit())
        self.db_analyze_button.clicked.connect(lambda _checked=False: self.db_analyze_requested.emit())
        self.db_execute_button.clicked.connect(lambda _checked=False: self.db_execute_requested.emit())
        self.execution_cancel_button.clicked.connect(lambda _checked=False: self.execution_cancel_requested.emit())
        # 기존 분석 결과의 유효성은 실행계획 원문 변경을 기준으로 판단한다.
        self.plan_editor.textChanged.connect(self._changed)
        on_theme_changed(self, self._refresh_theme_icons)
        self._refresh_theme_icons()

    def _refresh_theme_icons(self):
        self._refresh_profile_dots()

    def _toggle_today_history(self,visible):
        self.today_history.setVisible(visible)
        if visible:
            self.today_history.refresh()
            if hasattr(self,'sql_history_splitter'):
                width=self.today_history.DEFAULT_WIDTH
                self.sql_history_splitter.setSizes([max(200,self.width()-width),width])

    def set_profile_color(self, color):
        self._profile_color = color
        self._refresh_profile_dots()

    def _refresh_profile_dots(self):
        color = self._profile_color or theme_color('accent')
        self.sql_section_dot.setStyleSheet(f'color: {color}; background: transparent;')
        dot = svg_icon(self._resources / 'section_dot.svg', {'#0ea5e9': color})
        for index in range(self.output_tabs.count()):
            self.output_tabs.setTabIcon(index, dot)
            self.output_navigation.setTabIcon(index, dot)

    def set_object_controls(self,controls):
        self.output_header.insertWidget(2,controls,0,Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter)

    def set_snapshot_registered(self, *, before: bool, registered: bool) -> None:
        # Imported reports and Clear have no corresponding daily execution record.
        self.today_history.set_registration(before,None)

    def set_result_panel(
        self, panel: QWidget, info_label: QWidget, controls: QWidget, top_controls: QWidget,
    ) -> None:
        """같은 실행계획 입력 위젯을 Raw로 사용하는 결과 패널을 삽입한다."""
        self.plan_content_layout.removeWidget(self.plan_editor)
        self.plan_content_layout.addWidget(panel, 1)
        self.plan_output_panel = panel
        self.execution_overlay = None
        controls.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        top_controls.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        info_label.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self.plan_header_layout.insertWidget(0, controls)
        self.plan_header_layout.insertWidget(1, header_separator())
        self.plan_header_layout.insertWidget(2, info_label)
        # Each view shows only the controls that work in it.
        self.plan_raw_controls = toolbar_group(
            self.analyze_button, header_separator(),
            toolbar_group(QLabel(tr('editor.minimap.toggle')), self.plan_minimap_toggle),
            header_separator(), top_controls)
        self.plan_header_layout.addWidget(self.plan_raw_controls)
        self.plan_graph_controls = toolbar_group(header_separator(), panel.graph.measure)
        self.plan_header_layout.addWidget(self.plan_graph_controls)

        def show_view_controls(index: int) -> None:
            self.plan_raw_controls.setVisible(index == 0)
            self.plan_graph_controls.setVisible(index == 2)
        panel.views.currentChanged.connect(show_view_controls)
        show_view_controls(panel.views.currentIndex())

    def set_execution_busy(self, busy: bool, *, cancellable: bool = True) -> None:
        if busy:
            if self.execution_overlay is None:
                self.execution_overlay = _ExecutionOverlay(self.output_tabs, self.execution_cancel_button,
                                                            self.execution_monitor_button)
        self.output_tabs.tabBar().setEnabled(not busy)
        self.output_navigation.setEnabled(not busy)
        if busy:
            if not self._execution_clock.isValid():
                self._execution_clock.start()
            if not self._execution_clock_timer.isActive():
                self._execution_clock_timer.start()
            self.execution_overlay.show_running()
        elif self.execution_overlay is not None:
            self._refresh_execution_indicator()
            self._execution_clock_timer.stop()
            self.execution_overlay.fade_out()
        self.execution_cancel_button.setEnabled(busy and cancellable)

    def set_execution_indicator(self, *, cancelling: bool = False, operation: str | None = None,
                                execute_elapsed: float | None = None) -> None:
        if operation in ('Execute', 'Analyze', 'Plan','Generic Plan'):
            self.execution_monitor_button.setVisible(operation in ('Execute','Analyze'))
            self._execution_operation = operation
            self._completed_execute_seconds = execute_elapsed if operation == 'Analyze' else None
            self._execution_cancelling = False
            self._execution_elapsed_ms = 0
            self._execution_clock.start()
        if cancelling:
            self._execution_cancelling = True
        self._refresh_execution_indicator()

    def _refresh_execution_indicator(self):
        if self._execution_clock_timer.isActive() and self._execution_clock.isValid():
            self._execution_elapsed_ms = self._execution_clock.elapsed()
        elapsed = f'{self._execution_elapsed_ms / 1000:.3f} Sec'
        if self._execution_cancelling:
            text = tr('ui.plan_input.cancellation_requested_d9436440') + ' ' + elapsed
            accessible = text
        else:
            text = f'{self._execution_operation} {elapsed} (<u>Cancel</u>)'
            accessible = f'{self._execution_operation} {elapsed} (Cancel)'
        if self._completed_execute_seconds is not None:
            prefix = f'Execute {self._completed_execute_seconds:.3f} Sec / '
            text = prefix + text
            accessible = prefix + accessible
        self.execution_cancel_text.setText(text)
        self.execution_cancel_button.setAccessibleName(accessible)
        self.execution_cancel_button.setFixedSize(self.execution_cancel_text.sizeHint() + QSize(24, 12))

    def _changed(self, *_args) -> None:
        if not self._replacing:
            self.input_changed.emit()

    def snapshot(self) -> AnalysisInput:
        return AnalysisInput(
            sql_text=self.sql_editor.toPlainText(), plan_text=self.plan_editor.plan_text(),
            dbms="postgresql", version=None,
        )

    def _replace(self, sql: str, plan: str) -> None:
        self._replacing = True
        try:


            self.sql_editor.setPlainText(sql)
            self.plan_editor.setPlainText(plan)
        finally:
            self._replacing = False
        self.input_changed.emit()

    def set_input(self, sql: str, plan: str) -> None:
        self._replace(sql, plan)

    def append_input(self,sql: str,plan: str) -> None:
        """Append a separate statement without replacing existing editor text."""
        previous=self.sql_editor.toPlainText().rstrip()
        separator=('\n\n' if previous.endswith(';') else '\n;\n\n') if previous else ''
        incoming=sql.rstrip()
        if not incoming.endswith(';'):
            # A separate line keeps the terminator out of trailing -- comments.
            incoming+='\n;'
        self._replacing=True
        try:
            cursor=QTextCursor(self.sql_editor.document())
            cursor.movePosition(QTextCursor.MoveOperation.End)
            cursor.beginEditBlock()
            cursor.insertText(separator)
            start=cursor.position()
            cursor.insertText(incoming)
            cursor.endEditBlock()
            cursor.setPosition(start)
            self.sql_editor.setTextCursor(cursor)
            self.plan_editor.setPlainText(plan)
        finally:
            self._replacing=False
        self.input_changed.emit()
        self.query_results.clear()
        self.output_tabs.setCurrentWidget(self.plan_tab)
        self.sql_editor.ensureCursorVisible()

    def clear(self) -> None:
        self._replace("", "")
        self.query_results.clear()
        self.output_tabs.setCurrentWidget(self.plan_tab)
        self.plan_editor.setFocus()

    def _refresh_sample_actions(self) -> None:
        self._sample_menu.clear()
        try:
            samples = load_sample_queries(self._sample_path)
        except SampleQueryError as error:
            action = self._sample_menu.addAction(str(error))
            action.setEnabled(False)
            return
        for sample in samples:
            if sample.separator_before and self._sample_menu.actions():
                self._sample_menu.addSeparator()
            action = self._sample_menu.addAction(sample.name)
            action.setData(sample.id)
            action.triggered.connect(
                lambda _checked=False, identifier=sample.id: self.sample_requested.emit(identifier)
            )

    def set_execution_options_state(self, options):
        active = options.get('enabled', False)
        button = self.sql_settings_button
        button.setProperty('executionOptionsActive', active)
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon if active
                                 else Qt.ToolButtonStyle.ToolButtonIconOnly)
        count = len(options.get('overrides', {}))
        button.setText(str(count) if active else '')
        tip = tr('sql_execution_settings.title') + '\n' + tr('sql_execution_settings.execution_scope')
        if active:
            tip += '\n' + '\n'.join(name + ' = ' + value for name, value in options['overrides'].items())
            tip += '\n' + options['finish'].upper()
        button.setToolTip(tip)
        active_tip = ('\n\n' + tip) if active else ''
        self.db_analyze_button.setToolTip(tr('execution.analyze_help') + active_tip)
        self.db_execute_button.setToolTip(tr('execution.execute_help') + active_tip)
        button.setAccessibleName(tr('sql_execution_settings.title') +
                                (' · ' + str(count) if active else ''))
        button.style().unpolish(button)
        button.style().polish(button)
        button.update()

    def load_sample(self, identifier: str) -> str:
        samples = load_sample_queries(self._sample_path)
        sample = next((sample for sample in samples if sample.id == identifier), None)
        if sample is None:
            raise SampleQueryError(tr('ui.plan_input.the_selected_sample_was_not_found_reopen_the_men_57983e82'))
        notice = '-- ' + tr('sample.startdbpg_notice')
        self.append_input(notice + '\n' + sample.sql, "")
        self.sql_editor.setFocus()
        return sample.name
