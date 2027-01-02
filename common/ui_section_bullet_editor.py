"""고정된 상위 불릿 아래의 내용만 편집하는 공통 위젯."""

from common.i18n import tr, action as ui_action

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QTextCursor, QTextListFormat
from PySide6.QtWidgets import QMenu

from .ui_bullet_editor import BulletListEditor


class SectionBulletEditor(BulletListEditor):
    def __init__(self, headings: tuple[str, ...], parent=None, *, document=None, empty_text: str = "") -> None:
        self._headings = headings
        self._empty_text = empty_text
        super().__init__(parent, document=document)
        self.setAcceptDrops(False)
        if document is None:
            self.set_bullet_items(
                tuple(text for heading in headings for text in (heading, empty_text)),
                indents=(1, 2) * len(headings),
            )
            self.document().clearUndoRedoStacks()
        self.setToolTip(tr('common.section_bullet_editor.section_headings_are_fixed_enter_text_in_sub_bul_3c7f3980', fallback='상위 항목은 고정입니다. 하위 불릿에 입력하세요. Enter: 다음 항목 · Tab: 들여쓰기'))
        first_child = self.document().begin().next()
        if first_child.isValid():
            self.setTextCursor(QTextCursor(first_child))

    def _is_heading(self, block) -> bool:
        listing = block.textList()
        return block.text() in self._headings and listing is not None and listing.format().indent() == 1

    def _selection_touches_heading(self, cursor) -> bool:
        if not cursor.hasSelection():
            return False
        start, end = cursor.selectionStart(), cursor.selectionEnd()
        block = self.document().begin()
        while block.isValid():
            if self._is_heading(block) and start < block.position() + block.length() and end > block.position() - 1:
                return True
            block = block.next()
        return False

    def _can_edit(self, cursor) -> bool:
        return not self._is_heading(cursor.block()) and not self._selection_touches_heading(cursor)

    def _enter_section(self) -> None:
        block = self.textCursor().block()
        child = block.next()
        if child.isValid() and not self._is_heading(child):
            self.setTextCursor(QTextCursor(child))
        else:
            cursor = QTextCursor(block)
            cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
            cursor.beginEditBlock()
            cursor.insertBlock()
            listing = QTextListFormat()
            listing.setStyle(QTextListFormat.Style.ListDisc)
            listing.setIndent(2)
            cursor.createList(listing)
            cursor.endEditBlock()
            self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def keyPressEvent(self, event) -> None:
        if event.matches(QKeySequence.StandardKey.Cut):
            self.cut()
            return
        if any(event.matches(key) for key in (
            QKeySequence.StandardKey.Copy, QKeySequence.StandardKey.SelectAll,
            QKeySequence.StandardKey.Undo, QKeySequence.StandardKey.Redo,
        )):
            super().keyPressEvent(event)
            return
        cursor = self.textCursor()
        if self._is_heading(cursor.block()) and not cursor.hasSelection() and event.key() in (
            Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab, Qt.Key.Key_Backtab,
        ):
            self._enter_section()
            event.accept()
            return
        editing = bool(event.text()) or event.key() in (
            Qt.Key.Key_Backspace, Qt.Key.Key_Delete, Qt.Key.Key_Return, Qt.Key.Key_Enter,
        ) or event.matches(QKeySequence.StandardKey.Paste)
        if editing and not self._can_edit(cursor):
            event.accept()
            return
        if not cursor.hasSelection() and event.key() in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
            probe = QTextCursor(cursor)
            by_word = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            backwards = event.key() == Qt.Key.Key_Backspace
            operation = (
                QTextCursor.MoveOperation.PreviousWord if backwards and by_word else
                QTextCursor.MoveOperation.NextWord if by_word else
                QTextCursor.MoveOperation.PreviousCharacter if backwards else
                QTextCursor.MoveOperation.NextCharacter
            )
            probe.movePosition(operation, QTextCursor.MoveMode.KeepAnchor)
            if self._selection_touches_heading(probe):
                event.accept()
                return
        super().keyPressEvent(event)

    def _change_indent(self, change: int) -> None:
        cursor = self.textCursor()
        block = self.document().findBlock(cursor.selectionStart())
        last = self.document().findBlock(max(cursor.selectionStart(), cursor.selectionEnd() - 1)).blockNumber()
        cursor.beginEditBlock()
        while block.isValid() and block.blockNumber() <= last:
            if not self._is_heading(block):
                item_cursor = QTextCursor(block)
                listing = item_cursor.currentList()
                item_format = listing.format() if listing else QTextListFormat()
                item_format.setStyle(QTextListFormat.Style.ListDisc)
                item_format.setIndent(max(2, item_format.indent() + change))
                item_cursor.createList(item_format)
            block = block.next()
        cursor.endEditBlock()
        self.setTextCursor(cursor)

    def cut(self) -> None:
        if self._can_edit(self.textCursor()):
            super().cut()

    def insertFromMimeData(self, source) -> None:
        if not source.hasText() or not self._can_edit(self.textCursor()):
            return
        cursor = self.textCursor()
        listing = cursor.currentList()
        item_format = listing.format() if listing else QTextListFormat()
        item_format.setStyle(QTextListFormat.Style.ListDisc)
        item_format.setIndent(max(2, item_format.indent()))
        text = source.text().replace("\r\n", "\n").replace("\r", "\n").replace("\u2029", "\n")
        cursor.beginEditBlock()
        if cursor.hasSelection():
            cursor.removeSelectedText()
        for index, line in enumerate(text.split("\n")):
            if index:
                cursor.insertBlock()
            cursor.createList(item_format)
            cursor.insertText(line)
        cursor.endEditBlock()
        self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def inputMethodEvent(self, event) -> None:
        cursor = QTextCursor(self.textCursor())
        if event.replacementLength():
            start = max(0, cursor.position() + event.replacementStart())
            cursor.setPosition(start)
            cursor.setPosition(
                min(self.document().characterCount() - 1, start + event.replacementLength()),
                QTextCursor.MoveMode.KeepAnchor,
            )
        if self._can_edit(cursor):
            super().inputMethodEvent(event)
        else:
            event.accept()

    def contextMenuEvent(self, event) -> None:
        menu = QMenu(self)
        for text, callback, enabled in (
            ("Undo", self.undo, self.document().isUndoAvailable()),
            ("Redo", self.redo, self.document().isRedoAvailable()),
            ("Cut", self.cut, self.textCursor().hasSelection() and self._can_edit(self.textCursor())),
            ("Copy", self.copy, self.textCursor().hasSelection()),
            ("Paste", self.paste, self._can_edit(self.textCursor())),
            ("Select All", self.selectAll, True),
        ):
            action = menu.addAction(text)
            action.setEnabled(enabled)
            action.triggered.connect(lambda _checked=False, callback=callback: callback())
        menu.exec(event.globalPos())
        menu.deleteLater()

    def editable_bullet_items(self, *, include_empty: bool = True) -> tuple[str, ...]:
        items = []
        block = self.document().begin()
        while block.isValid():
            if not self._is_heading(block) and (
                include_empty or block.text().strip() not in ("", self._empty_text)
            ):
                items.append(block.text())
            block = block.next()
        return tuple(items)

    def replace_editable_bullet_texts(self, items: tuple[str, ...], *, include_empty: bool = True) -> None:
        if len(items) != len(self.editable_bullet_items(include_empty=include_empty)):
            raise ValueError(tr('common.section_bullet_editor.the_number_of_sub_bullet_items_changed_db1c5bea', fallback='하위 불릿 항목 수가 변경되었습니다.'))
        replacements = iter(items)
        texts = []
        block = self.document().begin()
        while block.isValid():
            preserve = self._is_heading(block) or (
                not include_empty and block.text().strip() in ("", self._empty_text)
            )
            texts.append(block.text() if preserve else next(replacements))
            block = block.next()
        self.replace_bullet_texts(tuple(texts))

    def replace_section_items(self, heading: str | None, items: tuple[str | tuple[str, int], ...]) -> None:
        sections = {title: [] for title in self._headings}
        current = None
        block = self.document().begin()
        while block.isValid():
            if self._is_heading(block):
                current = block.text()
            elif current is not None:
                listing = block.textList()
                indent = max(2, listing.format().indent()) if listing else 2
                sections[current].append((block.text(), indent))
            block = block.next()
        if heading is not None:
            # An item may carry its own bullet level.
            sections[heading] = [item if isinstance(item, tuple) else (item, 2) for item in items]
        texts, indents = [], []
        for title in self._headings:
            texts.append(title)
            indents.append(1)
            contents = sections[title]
            if self._empty_text:
                if any(text.strip() not in ("", self._empty_text) for text, _indent in contents):
                    contents = [(text, indent) for text, indent in contents if text.strip() != self._empty_text]
                else:
                    contents = [(self._empty_text, 2)]
            for text, indent in contents or [(self._empty_text, 2)]:
                texts.append(text)
                indents.append(indent)
        self.set_bullet_items(tuple(texts), indents=tuple(indents))
        self.setTextCursor(QTextCursor(self.document().begin().next()))
