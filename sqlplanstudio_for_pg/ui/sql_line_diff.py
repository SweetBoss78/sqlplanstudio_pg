"""Theme-aware line diff attached to existing read-only editor pairs."""

from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QColor, QTextCursor, QTextFormat
from PySide6.QtWidgets import QTextEdit
from common.ui_theme import on_theme_changed, theme_color
from ..services.sql_diff import SqlDiff


class EditorPairDiff(QObject):
    _MARKER = int(QTextFormat.Property.UserProperty) + 51

    def __init__(self, left, right, parent=None):
        super().__init__(parent)
        self.editors = (left, right)
        self.diff = None
        self._texts = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(80)
        self._timer.timeout.connect(self._rebuild)
        for editor in self.editors:
            editor.document().contentsChange.connect(self._changed)
        on_theme_changed(parent or left, self._paint)

    def _changed(self, _position, removed, added):
        if removed or added:
            self._timer.start()

    def _rebuild(self):
        texts = tuple(editor.toPlainText() for editor in self.editors)
        if texts != self._texts:
            self._texts = texts
            self.diff = SqlDiff(*texts) if all(text.strip() for text in texts) else None
        self._paint()

    def _paint(self):
        for side, editor in enumerate(self.editors):
            selections, markers = [], {}
            if self.diff is not None:
                for _tag, a, b, c, d in self.diff.changes:
                    start, end = (a, b) if side == 0 else (c, d)
                    for line in range(start, end):
                        block = editor.document().findBlockByNumber(line)
                        if not block.isValid():
                            continue
                        selection = QTextEdit.ExtraSelection()
                        selection.cursor = QTextCursor(block)
                        selection.format.setProperty(self._MARKER, True)
                        selection.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
                        selection.format.setBackground(QColor(theme_color('review_bg' if side == 0 else 'after_bg')))
                        selections.append(selection)
                        markers[line + 1] = 'danger' if side == 0 else 'success'
            selections.extend(selection for selection in editor.extraSelections()
                              if not selection.format.property(self._MARKER))
            editor.setExtraSelections(selections)
            editor.set_line_markers(markers)
