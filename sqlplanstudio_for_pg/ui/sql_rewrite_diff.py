"""Side-by-side, line-numbered diff for a proposed SQL rewrite."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QTextCursor, QTextFormat
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSplitter, QTextEdit, QVBoxLayout, QWidget

from common.sql_highlighter import SqlSyntaxHighlighter
from common.ui_panels import panel_header
from common.ui_theme import on_theme_changed, theme_color, themed_style
from ..services.sql_diff import SqlDiff
from .i18n import tr
from .plan_input import LineNumberEditor


class SqlRewriteDiff(QWidget):
    def __init__(self, original: str, rewritten: str, font, parent=None, *, titles=None):
        super().__init__(parent)
        self.diff = SqlDiff(original, rewritten)
        self._current = -1
        self._scrolling = False
        self.editors = []
        self._highlighters = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        toolbar = panel_header()
        actions = QHBoxLayout(toolbar)
        actions.setContentsMargins(10, 4, 10, 4)
        for key, background, foreground in (('removed', 'review_bg', 'review_text'),
                                             ('added', 'after_bg', 'after_fg')):
            label = QLabel(tr('rewrite.diff.' + key))
            themed_style(label, f'background: @{background}@; color: @{foreground}@; '
                         'border: none; border-radius: 4px; padding: 3px 8px;')
            actions.addWidget(label)
        actions.addStretch()
        self.counter = QLabel()
        actions.addWidget(self.counter)
        self.previous = QPushButton('↑')
        self.next = QPushButton('↓')
        for button, delta, key in ((self.previous, -1, 'previous'), (self.next, 1, 'next')):
            button.setAutoDefault(False)
            button.setFixedWidth(32)
            button.setToolTip(tr('rewrite.diff.' + key))
            button.setAccessibleName(tr('rewrite.diff.' + key))
            button.setEnabled(bool(self.diff.changes))
            button.clicked.connect(lambda _checked=False, step=delta: self._move(step))
            actions.addWidget(button)
        layout.addWidget(toolbar)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        titles = titles or (tr('ui.sql_rewrite_dialog.original_sql_ecca60dd'),
                            tr('ui.sql_rewrite_dialog.rewritten_sql_ff0f7234'))
        for label, text in zip(titles, (original, rewritten)):
            page = QWidget()
            column = QVBoxLayout(page)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(0)
            header = panel_header()
            heading = QHBoxLayout(header)
            heading.setContentsMargins(10, 5, 10, 5)
            heading.addWidget(QLabel(label))
            column.addWidget(header)
            editor = LineNumberEditor()
            editor.setReadOnly(True)
            editor.setFont(font)
            editor.setCursorWidth(3)
            editor.setAccessibleName(label)
            editor._set_column_guide(False)
            editor.setPlainText(text)
            self._highlighters.append(SqlSyntaxHighlighter(editor.document()))
            self.editors.append(editor)
            column.addWidget(editor, 1)
            splitter.addWidget(page)
        splitter.setSizes([550, 550])
        layout.addWidget(splitter, 1)
        on_theme_changed(self, self._highlight)
        self._highlight()
        for side, editor in enumerate(self.editors):
            editor.verticalScrollBar().valueChanged.connect(lambda _value, source=side: self._sync_scroll(source))
        if self.diff.changes:
            self._move(1)
        else:
            self.counter.setText(tr('rewrite.diff.none'))

    def _highlight(self):
        for side, editor in enumerate(self.editors):
            selections, markers = [], {}
            background = 'review_bg' if side == 0 else 'after_bg'
            foreground = 'danger' if side == 0 else 'success'
            for _tag, a, b, c, d in self.diff.changes:
                start, end = (a, b) if side == 0 else (c, d)
                for line in range(start, end):
                    block = editor.document().findBlockByNumber(line)
                    selection = QTextEdit.ExtraSelection()
                    selection.cursor = QTextCursor(block)
                    selection.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
                    selection.format.setBackground(QColor(theme_color(background)))
                    selections.append(selection)
                    markers[line + 1] = foreground
            editor.setExtraSelections(selections)
            editor.set_line_markers(markers)

    def _move(self, step):
        self._current = (self._current + step) % len(self.diff.changes)
        _tag, left, _left_end, right, _right_end = self.diff.changes[self._current]
        self._scrolling = True
        try:
            for editor, line in zip(self.editors, (left, right)):
                block = editor.document().findBlockByNumber(min(line, editor.blockCount() - 1))
                editor.setTextCursor(QTextCursor(block))
                editor.centerCursor()
        finally:
            self._scrolling = False
        self.counter.setText(tr('rewrite.diff.count', current=self._current + 1, total=len(self.diff.changes)))

    def _sync_scroll(self, side):
        if self._scrolling:
            return
        self._scrolling = True
        try:
            line = self.editors[side].firstVisibleBlock().blockNumber()
            target = self.diff.corresponding_line(side, line)
            self.editors[1 - side].verticalScrollBar().setValue(target)
        finally:
            self._scrolling = False
