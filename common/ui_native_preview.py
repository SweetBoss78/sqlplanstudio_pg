"""Native Markdown preview with no browser, JavaScript or WebEngine imports."""

from math import ceil

from PyQt6.QtCore import QEvent, QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QFontMetrics, QTextCursor, QTextDocument
from PyQt6.QtWidgets import (
    QAbstractItemView, QFrame, QHBoxLayout, QHeaderView, QPlainTextEdit, QScrollArea, QSizePolicy,
    QPushButton, QStyle, QStyleOptionHeader, QTableWidget, QTableWidgetItem, QTextBrowser, QTextEdit, QToolButton, QVBoxLayout, QWidget,
)

from .markdown_blocks import parse_markdown_blocks
from .ui_fonts import apply_code_font, font_for_role, font_manager, set_font_role
from .ui_theme import on_theme_changed, theme_color, themed_style
from .ui_preview_code import PreviewCode
from .i18n import action as ui_action
from .ui_preview_words import WordHighlightDelegate, table_word_at


class _DocumentText(QTextBrowser):
    """Rich text that grows to its wrapped contents inside the outer scroll area."""

    def __init__(self, html, role, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setOpenLinks(False)
        self.anchorClicked.connect(self._open_link)
        set_font_role(self, role)
        self.setHtml(html)
        self.document().documentLayout().documentSizeChanged.connect(self._fit)

    def _open_link(self, url: QUrl):
        if url.scheme() in ('https', 'http', 'mailto'):
            QDesktopServices.openUrl(url)

    def _fit(self, *_args):
        self.setFixedHeight(max(24, int(self.document().size().height()) + 4))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()


def _plain_text(html):
    document = QTextDocument()
    document.setHtml(html)
    return document.toPlainText()


class NativeMarkdownPreview(QWidget):
    """Shared native preview; callers supply Markdown through set_markdown()."""

    word_selected = pyqtSignal(str)

    def __init__(self, parent=None, *, table_column_limits=None,table_font_role='document',heading_font_role=None):
        super().__init__(parent)
        self._table_column_limits=dict(table_column_limits or {})
        self._table_font_role=table_font_role
        self._heading_font_role=heading_font_role
        self._markdown = ''
        self._blocks = []
        self._widgets = []
        self._collapsed = set()
        self._section_buttons = {}
        self._word = ''
        self._word_sources = {}
        self._table_fit_timer = QTimer(self)
        self._table_fit_timer.setSingleShot(True)
        self._table_fit_timer.timeout.connect(self._refresh_fonts)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        actions = QHBoxLayout()
        actions.setContentsMargins(18, 10, 18, 0)
        self._fold_buttons = []
        for key, expanded in (('action.expand_all', True), ('action.collapse_all', False)):
            button = QPushButton(ui_action(key))
            button.setFlat(True)
            button.setEnabled(False)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setProperty('textAction', True)
            font = button.font()
            font.setUnderline(True)
            button.setFont(font)
            themed_style(button, 'QPushButton { background: transparent; border: none; padding: 0; color: @secondary@; } QPushButton:hover { color: @accent@; }')
            button.clicked.connect(lambda _checked=False, value=expanded: self.fold_all(value))
            actions.addWidget(button)
            self._fold_buttons.append(button)
        actions.addStretch()
        layout.addLayout(actions)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.body = QWidget()
        self.body.setObjectName('nativePreviewBody')
        self.content = QVBoxLayout(self.body)
        self.content.setContentsMargins(18, 14, 18, 18)
        self.content.setSpacing(10)
        self.content.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.scroll.setWidget(self.body)
        layout.addWidget(self.scroll)
        themed_style(self.body, 'QWidget#nativePreviewBody { background: @panel@; color: @text@; }')
        on_theme_changed(self, self._refresh_style)
        if font_manager() is not None:
            font_manager().changed.connect(self._refresh_fonts)

    def set_markdown(self, markdown: str):
        self._markdown = markdown
        self._blocks = parse_markdown_blocks(markdown)
        while self.content.count():
            item = self.content.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self._widgets.clear()
        self._collapsed.clear()
        self._section_buttons.clear()
        self._word_sources.clear()
        self._word = ''
        for index, block in enumerate(self._blocks):
            if block.kind == 'rule':
                widget = QFrame()
                widget.setFrameShape(QFrame.Shape.HLine)
            elif block.kind == 'code':
                widget = PreviewCode(block.content)
                widget.setProperty('previewCode', True)
            elif block.kind == 'heading' and block.level >= 2:
                widget = QToolButton()
                widget.setText(_plain_text(block.content))
                widget.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
                widget.setCheckable(True)
                widget.setChecked(True)
                widget.setArrowType(Qt.ArrowType.DownArrow)
                widget.setCursor(Qt.CursorShape.PointingHandCursor)
                widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
                set_font_role(widget, self._heading_font_role or f'h{min(block.level, 3)}')
                widget.clicked.connect(lambda checked, selected=index: self._toggle_section(selected, checked))
                themed_style(widget, 'QToolButton { background: transparent; border: none; text-align: left; padding: 5px 0; color: @text@; } QToolButton:hover { color: @accent@; }')
                self._section_buttons[index] = widget
            elif block.kind == 'table':
                columns = max((len(row) for row in block.rows), default=0)
                widget = QTableWidget(max(0, len(block.rows) - 1), columns)
                widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
                widget.setWordWrap(False)
                widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
                widget.horizontalHeader().setResizeContentsPrecision(-1)
                widget.horizontalHeader().setStretchLastSection(False)
                widget.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
                widget.setItemDelegate(WordHighlightDelegate(widget))
                widget.verticalHeader().hide()
                if block.rows:
                    widget.setHorizontalHeaderLabels([_plain_text(cell) for cell in block.rows[0]])
                for row, values in enumerate(block.rows[1:]):
                    for column, value in enumerate(values):
                        item=QTableWidgetItem(_plain_text(value))
                        header=widget.horizontalHeaderItem(column)
                        if header is not None and header.text() in self._table_column_limits:
                            item.setToolTip(item.text())
                        widget.setItem(row, column, item)
                set_font_role(widget, self._table_font_role)
                set_font_role(widget.horizontalHeader(),'header')
            else:
                role = f'h{min(block.level, 3)}' if block.kind == 'heading' else 'document'
                widget = _DocumentText(block.content, role)
            self.content.addWidget(widget)
            self._widgets.append(widget)
            if isinstance(widget, (QTextBrowser, QPlainTextEdit, QTableWidget)):
                self._word_sources[widget.viewport()] = widget
                widget.viewport().installEventFilter(self)
        self._refresh_style()
        self._refresh_fonts()
        self._apply_section_visibility()
        QTimer.singleShot(0, self.reset_scroll)

    def reset_scroll(self):
        self.scroll.verticalScrollBar().setValue(0)
        self.scroll.horizontalScrollBar().setValue(0)
        for widget in self._widgets:
            if isinstance(widget, (QPlainTextEdit, QTableWidget)):
                widget.verticalScrollBar().setValue(0)
                widget.horizontalScrollBar().setValue(0)

    def eventFilter(self, watched, event):
        source = self._word_sources.get(watched)
        if (source is not None and event.type() == QEvent.Type.MouseButtonDblClick
                and event.button() == Qt.MouseButton.LeftButton):
            if isinstance(source, QTableWidget):
                word = table_word_at(source, event.position().toPoint())
                QTimer.singleShot(0, lambda selected=word: self._select_word(selected))
            else:
                QTimer.singleShot(0, lambda editor=source: self._selected_text_word(editor))
        return super().eventFilter(watched, event)

    def _selected_text_word(self, source):
        if source in self._widgets:
            self._select_word(source.textCursor().selectedText().strip())

    def _select_word(self, word):
        self.highlight_word(word)
        self.word_selected.emit(word)

    def highlight_word(self, word):
        self._word = word
        flags = QTextDocument.FindFlag.FindWholeWords | QTextDocument.FindFlag.FindCaseSensitively
        for widget in self._widgets:
            if isinstance(widget, QTableWidget):
                widget.itemDelegate().word = word
                widget.viewport().update()
            elif isinstance(widget, (QTextBrowser, QPlainTextEdit)):
                selections = []
                cursor = QTextCursor(widget.document())
                while word:
                    cursor = widget.document().find(word, cursor, flags)
                    if cursor.isNull():
                        break
                    selection = QTextEdit.ExtraSelection()
                    selection.cursor = cursor
                    selection.format.setBackground(QColor(theme_color('match_bg')))
                    selection.format.setForeground(QColor(theme_color('match_text')))
                    selections.append(selection)
                widget.setExtraSelections(selections)

    def _toggle_section(self, index, expanded):
        if expanded:
            self._collapsed.discard(index)
        else:
            self._collapsed.add(index)
        self._apply_section_visibility()

    def fold_all(self, expanded=True):
        self._collapsed = set() if expanded else set(self._section_buttons)
        self._apply_section_visibility()

    def _apply_section_visibility(self):
        ancestors = []
        for index, (block, widget) in enumerate(zip(self._blocks, self._widgets)):
            if block.kind == 'rule':
                ancestors.clear()
            elif block.kind == 'heading':
                while ancestors and self._blocks[ancestors[-1]].level >= block.level:
                    ancestors.pop()
            widget.setVisible(not any(parent in self._collapsed for parent in ancestors))
            if index in self._section_buttons:
                expanded = index not in self._collapsed
                widget.setChecked(expanded)
                widget.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
                ancestors.append(index)
        for button in self._fold_buttons:
            button.setEnabled(bool(self._section_buttons))

    def _refresh_style(self):
        for block, widget in zip(self._blocks, self._widgets):
            if isinstance(widget, _DocumentText):
                widget.document().setDefaultStyleSheet(
                    f'body {{ color: {theme_color("text")}; }} '
                    f'a {{ color: {theme_color("accent")}; }}')
                # Re-apply markup so inline links pick up the current palette.
                widget.setHtml(block.content)
                widget.setStyleSheet('QTextBrowser { background: transparent; border: none; }')
        self.highlight_word(self._word)
        # Resolve themed header metrics after Qt has applied the new style.
        self._table_fit_timer.start(0)

    def _refresh_fonts(self):
        self._table_fit_timer.stop()
        for widget in self._widgets:
            if isinstance(widget, _DocumentText):
                widget.document().setDefaultFont(font_for_role(widget.property('fontRole')))
                widget._fit()
            elif isinstance(widget, QTableWidget):
                widget.setFont(font_for_role(self._table_font_role))
                header = widget.horizontalHeader()
                header.setFont(font_for_role('header'))
                header.ensurePolished()
                widget.resizeColumnsToContents()
                # Body and header use separate font roles. Include the actual
                # bold header font, theme padding and every body row in fitting.
                metrics = QFontMetrics(header.font())
                for column in range(widget.columnCount()):
                    item = widget.horizontalHeaderItem(column)
                    text = item.text() if item is not None else ''
                    text_width = max((metrics.horizontalAdvance(line) for line in text.splitlines()), default=0)
                    option = QStyleOptionHeader()
                    option.initFrom(header)
                    option.text = text
                    option.section = column
                    option.fontMetrics = metrics
                    measured = header.style().sizeFromContents(
                        QStyle.ContentsType.CT_HeaderSection, option,
                        QSize(ceil(text_width), metrics.height()), header).width()
                    width=widget.columnWidth(column)
                    if text in self._table_column_limits:
                        width=min(width,self._table_column_limits[text])
                    header.resizeSection(column, max(width, header.sectionSizeHint(column),
                                                      measured, ceil(text_width) + 20))
                widget.resizeRowsToContents()
                height = widget.horizontalHeader().height() + sum(widget.rowHeight(r) for r in range(widget.rowCount())) + 24
                widget.setFixedHeight(min(520, max(80, height)))
            elif isinstance(widget, QPlainTextEdit):
                apply_code_font(widget)
                if isinstance(widget, PreviewCode):
                    widget.refresh_gutter()
                height = widget.fontMetrics().lineSpacing() * max(1, widget.blockCount()) + 28
                widget.setFixedHeight(min(520, max(80, height)))
