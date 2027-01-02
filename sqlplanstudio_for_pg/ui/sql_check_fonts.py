"""Configured typography for mixed SQL and prose in checker documents."""

from html import escape

from PySide6.QtCore import QObject
from PySide6.QtGui import QTextBlockFormat, QTextCursor
from common.ui_fonts import font_for_role, font_manager, font_css, set_font_role


def role_style(role):
    font = font_for_role(role)
    families = ','.join("'" + name.replace("'", "\\'") + "'" for name in font.families())
    return escape(f'font-family:{families};font-size:{font.pointSizeF():g}pt;', quote=True)


def document_html(body):
    return '<html><head><style>' + font_css() + '</style></head><body>' + body + '</body></html>'


def match_snapshot_line_spacing(browser, editor):
    """Fix SQL table paragraphs to native editor height, leaving prose alone."""
    document = browser.document()
    document.setDocumentMargin(editor.document().documentMargin())
    first = editor.document().firstBlock()
    height = (editor.blockBoundingRect(first).height() if editor.blockCount() > 1
              else editor.fontMetrics().lineSpacing())
    edit = QTextCursor(document)
    edit.beginEditBlock()
    block = document.firstBlock()
    while block.isValid():
        fragment = block.begin()
        is_sql = False
        while not fragment.atEnd():
            text = fragment.fragment()
            if text.isValid() and any(name.startswith('checker-sql-') for name in text.charFormat().anchorNames()):
                is_sql = True
                break
            fragment += 1
        if is_sql:
            formatting = block.blockFormat()
            formatting.setTopMargin(0)
            formatting.setBottomMargin(0)
            formatting.setLineHeight(height, QTextBlockFormat.LineHeightTypes.FixedHeight.value)
            edit.setPosition(block.position())
            edit.setBlockFormat(formatting)
        block = block.next()
    edit.endEditBlock()


class _FontBinding(QObject):
    def __init__(self, browser, render):
        super().__init__(browser)
        self.browser, self.render = browser, render
        font_manager().changed.connect(self.refresh)

    def refresh(self):
        scroll = self.browser.verticalScrollBar().value()
        self.browser.setHtml(self.render())
        self.browser.verticalScrollBar().setValue(scroll)


def bind_document_fonts(browser, render):
    set_font_role(browser, 'document')
    browser.setHtml(render())
    if font_manager() is not None:
        browser._checker_font_binding = _FontBinding(browser, render)
