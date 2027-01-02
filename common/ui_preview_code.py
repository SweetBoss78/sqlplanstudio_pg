"""Read-only code block with a native, separately painted line-number gutter."""

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QPlainTextEdit, QWidget

from .ui_fonts import apply_code_font, font_for_role
from .ui_theme import theme_color


class _NumberArea(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self):
        return QSize(self.editor.gutter_width(), 0)

    def paintEvent(self, event):
        self.editor.paint_numbers(event)


class PreviewCode(QPlainTextEdit):
    def __init__(self, text, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        apply_code_font(self)
        self.number_area = _NumberArea(self)
        self.blockCountChanged.connect(self.refresh_gutter)
        self.updateRequest.connect(self._update_numbers)
        self.setPlainText(text.rstrip('\n'))
        self.refresh_gutter()

    def gutter_width(self):
        metrics = self.number_area.fontMetrics()
        return metrics.horizontalAdvance('9') * len(str(max(1, self.blockCount()))) + 18

    def refresh_gutter(self, *_args):
        self.number_area.setFont(font_for_role('line_numbers'))
        self.setViewportMargins(self.gutter_width(), 0, 0, 0)
        rect = self.contentsRect()
        self.number_area.setGeometry(QRect(rect.left(), rect.top(), self.gutter_width(), rect.height()))
        self.number_area.update()

    def _update_numbers(self, rect, dy):
        if dy:
            self.number_area.scroll(0, dy)
        else:
            self.number_area.update(0, rect.y(), self.gutter_width(), rect.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'number_area'):
            self.refresh_gutter()

    def paint_numbers(self, event):
        painter = QPainter(self.number_area)
        painter.fillRect(event.rect(), QColor(theme_color('header')))
        painter.setPen(QColor(theme_color('secondary')))
        painter.setFont(self.number_area.font())
        block = self.firstVisibleBlock()
        top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        while block.isValid() and top <= event.rect().bottom():
            height = self.blockBoundingRect(block).height()
            if block.isVisible() and top + height >= event.rect().top():
                painter.drawText(QRect(0, int(top), self.gutter_width() - 8, int(height)),
                                 Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                                 str(block.blockNumber() + 1))
            top += height
            block = block.next()
