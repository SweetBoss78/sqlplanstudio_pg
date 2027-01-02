"""Word picking and matching for native preview tables."""

from html import escape
import re

from PySide6.QtCore import QPointF
from PySide6.QtGui import QAbstractTextDocumentLayout, QPalette, QTextDocument, QTextLayout
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from .ui_theme import theme_color


def word_matches(text, word):
    if not word:
        return []
    return list(re.finditer(r'(?<!\w)' + re.escape(word) + r'(?!\w)', text))


def table_word_at(table, position):
    index = table.indexAt(position)
    if not index.isValid():
        return ''
    text = str(index.data() or '')
    option = QStyleOptionViewItem()
    option.initFrom(table)
    option.rect = table.visualRect(index)
    option.font = table.font()
    option.text = text
    rect = table.style().subElementRect(QStyle.SubElement.SE_ItemViewItemText, option, table)
    layout = QTextLayout(text, table.font())
    layout.beginLayout()
    line = layout.createLine()
    if not line.isValid():
        layout.endLayout()
        return ''
    line.setLineWidth(max(1, rect.width()))
    cursor = line.xToCursor(max(0, position.x() - rect.left() - 3))
    layout.endLayout()
    # QTextLayout offsets are UTF-16, while Python string indexes are Unicode.
    for match in re.finditer(r'\w+', text):
        start = len(text[:match.start()].encode('utf-16-le')) // 2
        end = start + len(match.group().encode('utf-16-le')) // 2
        if start <= cursor < end:
            return match.group()
    return ''


class WordHighlightDelegate(QStyledItemDelegate):
    def __init__(self, parent):
        super().__init__(parent)
        self.word = ''

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        matches = word_matches(opt.text, self.word)
        if not matches:
            return super().paint(painter, option, index)
        text, pieces, start = opt.text, [], 0
        for match in matches:
            pieces.append(escape(text[start:match.start()]))
            pieces.append(f'<span style="background-color:{theme_color("match_bg")};'
                          f'color:{theme_color("match_text")};">{escape(match.group())}</span>')
            start = match.end()
        pieces.append(escape(text[start:]))
        style = opt.widget.style()
        rect = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, opt.widget)
        opt.text = ''
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        document = QTextDocument()
        document.setDefaultFont(opt.font)
        document.setDocumentMargin(0)
        document.setHtml('<span style="white-space:pre;">' + ''.join(pieces) + '</span>')
        context = QAbstractTextDocumentLayout.PaintContext()
        context.palette = QPalette(opt.palette)
        if opt.state & QStyle.StateFlag.State_Selected:
            context.palette.setColor(QPalette.ColorRole.Text, opt.palette.highlightedText().color())
        painter.save()
        painter.setClipRect(rect)
        painter.translate(QPointF(rect.left() + 3, rect.top() + max(0, (rect.height() - document.size().height()) / 2)))
        document.documentLayout().draw(painter, context)
        painter.restore()
