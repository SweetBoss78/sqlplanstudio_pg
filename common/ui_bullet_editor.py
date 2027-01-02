"""불릿 항목과 단계별 들여쓰기를 지원하는 공통 입력 위젯."""

from common.i18n import tr, action as ui_action

from weakref import WeakSet, ref

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QKeyEvent, QTextBlockFormat, QTextCursor, QTextDocument, QTextListFormat, QTextOption
from PySide6.QtWidgets import QTextEdit
from .ui_fonts import font_manager


class BulletListEditor(QTextEdit):
    _views = WeakSet()

    def __init__(self, parent=None, *, document: QTextDocument | None = None) -> None:
        super().__init__(parent)
        if document is not None:
            self.setDocument(document)
        self.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._wrap_timer = QTimer(self)
        self._wrap_timer.setSingleShot(True)
        self._wrap_timer.timeout.connect(self._refresh_wrapping)
        self.document().contentsChanged.connect(self._schedule_wrapping)
        self.viewport().installEventFilter(self)
        self._views.add(self)
        self.destroyed.connect(lambda _object=None, view_ref=ref(self): BulletListEditor._discard_view(view_ref))
        self.setProperty("bulletEditor", True)
        self.setAcceptRichText(False)
        self.setTabChangesFocus(False)
        self.setPlaceholderText(tr('common.bullet_editor.enter_an_item_enter_next_item_tab_indent_shift_t_8561a196', fallback='항목을 입력하세요. Enter: 다음 항목 · Tab: 들여쓰기 · Shift+Tab: 내어쓰기'))
        self.setToolTip(tr('common.bullet_editor.enter_next_bullet_item_tab_indent_shift_tab_outd_ba3c9347', fallback='Enter: 다음 불릿 항목\nTab: 들여쓰기\nShift+Tab: 내어쓰기'))
        if document is None:
            self.document().setIndentWidth(24)
            bullet_format = QTextListFormat()
            bullet_format.setStyle(QTextListFormat.Style.ListDisc)
            bullet_format.setIndent(1)
            if font_manager() is not None:
                block_format = QTextBlockFormat()
                block_format.setLineHeight(150, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
                self.textCursor().setBlockFormat(block_format)
            self.textCursor().createList(bullet_format)
            self.document().clearUndoRedoStacks()

    @classmethod
    def _discard_view(cls, view_ref) -> None:
        view = view_ref()
        if view is not None:
            cls._views.discard(view)

    def _schedule_wrapping(self) -> None:
        # Qt의 문서 갱신과 스크롤바 배치가 끝난 뒤 한 번만 재계산한다.
        timer = getattr(self, "_wrap_timer", None)
        if timer is not None:
            timer.start(0)

    def _refresh_wrapping(self) -> None:
        document = self.document()
        visible_views = [
            view for view in self._views
            if view.isVisible() and view.document() is document and view.viewport().width() > 0
        ]
        if not visible_views:
            return
        # 공유 문서는 레이아웃도 하나이므로 보이는 편집기 중 가장 좁은 폭에 맞춘다.
        width = min(view.viewport().width() for view in visible_views)
        if document.textWidth() != width:
            document.setTextWidth(width)
        for view in visible_views:
            view.horizontalScrollBar().setValue(0)
            view.viewport().update()

    def eventFilter(self, watched, event) -> bool:
        if watched is self.viewport() and event.type() in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Hide):
            self._schedule_wrapping()
        return super().eventFilter(watched, event)

    def set_bullet_items(self, items: tuple[str, ...], *, indents: tuple[int, ...] | None = None) -> None:
        """공유 문서를 유지하면서 항목을 한 번의 실행 취소 단위로 교체한다."""
        if indents is not None and (len(indents) != len(items) or any(indent < 1 for indent in indents)):
            raise ValueError(tr('common.bullet_editor.invalid_bullet_items_or_indentation_2cb9e5fe', fallback='불릿 항목과 들여쓰기 정보가 올바르지 않습니다.'))
        cursor = QTextCursor(self.document())
        cursor.beginEditBlock()
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.removeSelectedText()
        block_format = QTextBlockFormat()
        if font_manager() is not None:
            block_format.setLineHeight(150, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        cursor.setBlockFormat(block_format)
        bullet_format = QTextListFormat()
        bullet_format.setStyle(QTextListFormat.Style.ListDisc)
        bullet_format.setIndent(1)
        cursor.createList(bullet_format)
        for index, text in enumerate(items):
            if index:
                cursor.insertBlock()
                if cursor.currentList() is None:
                    cursor.createList(bullet_format)
            if indents is not None:
                item_format = QTextListFormat(bullet_format)
                item_format.setIndent(indents[index])
                cursor.createList(item_format)
            cursor.insertText(text)
        cursor.endEditBlock()
        cursor.movePosition(QTextCursor.MoveOperation.Start)
        self.setTextCursor(cursor)
        self.verticalScrollBar().setValue(0)
        self.horizontalScrollBar().setValue(0)
        self._schedule_wrapping()

    def bullet_items(self) -> tuple[str, ...]:
        """빈 항목을 포함하여 문서의 문단 텍스트를 반환한다."""
        return tuple(text for text, _indent in self.bullet_entries())

    def bullet_entries(self) -> tuple[tuple[str, int], ...]:
        """문단의 텍스트와 불릿 들여쓰기 단계를 함께 반환한다."""
        items = []
        block = self.document().begin()
        while block.isValid():
            listing = block.textList()
            indent = max(1, listing.format().indent()) if listing else 1
            items.append((block.text(), indent))
            block = block.next()
        return tuple(items)

    def replace_bullet_texts(self, items: tuple[str, ...]) -> None:
        """기존 문단·불릿·들여쓰기를 보존하며 한 번의 Undo로 텍스트를 교체한다."""
        blocks = []
        block = self.document().begin()
        while block.isValid():
            blocks.append(block)
            block = block.next()
        if len(blocks) != len(items):
            raise ValueError(tr('common.bullet_editor.the_paragraph_count_changed_the_text_cannot_be_r_003fd0e4', fallback='문단 수가 변경되어 텍스트를 교체할 수 없습니다.'))
        cursor = QTextCursor(self.document())
        cursor.beginEditBlock()
        for block, text in reversed(tuple(zip(blocks, items))):
            cursor.setPosition(block.position())
            cursor.setPosition(block.position() + block.length() - 1, QTextCursor.MoveMode.KeepAnchor)
            cursor.insertText(text)
        cursor.endEditBlock()

        self._schedule_wrapping()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        modifiers = event.modifiers()
        plain_edit = not self.isReadOnly() and not modifiers & (
            Qt.KeyboardModifier.ControlModifier
            | Qt.KeyboardModifier.AltModifier
            | Qt.KeyboardModifier.MetaModifier
        )
        if plain_edit and (
            event.key() == Qt.Key.Key_Backspace
            or (
                event.key() == Qt.Key.Key_Delete
                and not modifiers & Qt.KeyboardModifier.ShiftModifier
            )
            or (
                event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and not modifiers & Qt.KeyboardModifier.ShiftModifier
            )
        ):
            self._edit_bullet_text(event.key())
            event.accept()
            return
        if plain_edit and event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            outdent = event.key() == Qt.Key.Key_Backtab or bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
            self._change_indent(-1 if outdent else 1)
            event.accept()
            return
        super().keyPressEvent(event)

    def _edit_bullet_text(self, key: int) -> None:
        cursor = self.textCursor()
        current_list = cursor.currentList()
        bullet_format = current_list.format() if current_list else QTextListFormat()
        bullet_format.setStyle(QTextListFormat.Style.ListDisc)
        bullet_format.setIndent(max(1, bullet_format.indent()))
        cursor.beginEditBlock()
        had_selection = cursor.hasSelection()
        if had_selection:
            cursor.removeSelectedText()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            # QTextEdit 기본 동작의 빈 항목 목록 종료를 거치지 않는다.
            cursor.insertBlock()
        elif not had_selection:
            # 블록 시작에서도 목록 해제 대신 텍스트 삭제/항목 병합만 수행한다.
            if key == Qt.Key.Key_Backspace:
                cursor.deletePreviousChar()
            else:
                cursor.deleteChar()
        if cursor.currentList() is None:
            cursor.createList(bullet_format)
        cursor.endEditBlock()
        self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def _change_indent(self, change: int) -> None:
        cursor = self.textCursor()
        first = self.document().findBlock(cursor.selectionStart())
        last_position = max(cursor.selectionStart(), cursor.selectionEnd() - 1)
        last = self.document().findBlock(last_position).blockNumber()
        cursor.beginEditBlock()
        block = first
        while block.isValid() and block.blockNumber() <= last:
            item_cursor = QTextCursor(block)
            current_list = item_cursor.currentList()
            bullet_format = current_list.format() if current_list else QTextListFormat()
            indent = bullet_format.indent() if current_list else 1
            bullet_format.setStyle(QTextListFormat.Style.ListDisc)
            bullet_format.setIndent(max(1, indent + change))
            item_cursor.createList(bullet_format)
            block = block.next()
        cursor.endEditBlock()
        self.setTextCursor(cursor)
