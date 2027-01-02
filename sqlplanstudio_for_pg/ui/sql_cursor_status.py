"""Character-based SQL cursor position without scanning SQL on cursor moves."""

from bisect import bisect_right

from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QLabel


class SqlCursorPositionLabel(QLabel):
    def __init__(self, editor, parent=None):
        super().__init__(parent)
        self.editor = editor
        self._surrogate_ends = self._ends(editor.toPlainText(), 0)
        editor.document().contentsChange.connect(self._text_changed)
        editor.cursorPositionChanged.connect(self._refresh)
        self._refresh()

    @staticmethod
    def _ends(text, position):
        ends = []
        for character in text:
            position += 2 if ord(character) > 0xffff else 1
            if ord(character) > 0xffff:
                ends.append(position)
        return ends

    def _text_changed(self, position, removed, added):
        if not removed and not added:
            return
        left = bisect_right(self._surrogate_ends, position)
        right = bisect_right(self._surrogate_ends, position + removed)
        cursor = QTextCursor(self.editor.document())
        cursor.setPosition(min(position, self.editor.document().characterCount() - 1))
        cursor.setPosition(min(position + added, self.editor.document().characterCount() - 1),
                           QTextCursor.MoveMode.KeepAnchor)
        self._surrogate_ends = (
            self._surrogate_ends[:left] + self._ends(cursor.selectedText(), position)
            + [end + added - removed for end in self._surrogate_ends[right:]])
        self._refresh()

    def _refresh(self):
        position = self.editor.textCursor().position()
        self.setText(f'Position: {position - bisect_right(self._surrogate_ends, position) + 1:,}')
