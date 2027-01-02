"""A local, undoable SQL draft shared by manual editing and checker rewrites."""

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QTextCursor, QTextFormat
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton, QSplitter, QStackedWidget, QTextEdit, QToolButton, QVBoxLayout, QWidget

from common.ai_text import AITextError
from common.sql_highlighter import SqlSyntaxHighlighter
from common.ui_ai_preflight import ensure_ai_request
from common.ui_ai_progress import show_ai_progress
from common.ui_panels import panel_header
from common.ui_fonts import set_font_role
from common.ui_theme import on_theme_changed, theme_color, themed_style
from ..services.sql_diff import SqlDiff
from ..services.sql_rewrite import SqlRewriteSource, _normalize_rewrite_boundary
from .i18n import tr
from .plan_input import LineNumberEditor
from .sql_rewrite_worker import SqlRewriteWorker
from .icons import apply_button_icon


class CheckerSqlWorkspace(QWidget):
    changed = Signal()
    diff_changed = Signal()
    busy_changed = Signal(bool)

    def __init__(self, original, snapshot_panel, profile, parent=None):
        super().__init__(parent)
        self.original, self.profile = original, profile
        self._worker = None
        self.rewrite_deep = False
        self._feedback_text = ''
        self.removed_lines = set()
        self.diff = SqlDiff(original, original)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(7)
        splitter.addWidget(snapshot_panel)
        working = QWidget()
        column = QVBoxLayout(working)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        header = panel_header()
        actions = QHBoxLayout(header)
        actions.setContentsMargins(10, 4, 10, 4)
        title = QLabel(tr('checker.workspace.working'))
        title.setProperty('sectionTitle', True)
        actions.addWidget(title)
        actions.addStretch()
        self.undo = QToolButton()
        self.redo = QToolButton()
        for button, text, key in ((self.undo, '↶', 'undo'), (self.redo, '↷', 'redo')):
            button.setText(text)
            button.setToolTip(tr('checker.workspace.' + key))
            button.setAccessibleName(button.toolTip())
            button.setFixedSize(30, 30)
            actions.addWidget(button)
        self.message_button = QToolButton()
        apply_button_icon(self.message_button, 'message-circle', icon_only=True,
                          tooltip=tr('checker.workspace.last_ai'))
        self.message_button.setEnabled(False)
        self.message_button.clicked.connect(self._show_feedback)
        actions.addWidget(self.message_button)
        self.feedback_popup = QFrame(self, Qt.WindowType.Popup)
        self.feedback_popup.setObjectName('checkerAiFeedback')
        popup_layout = QVBoxLayout(self.feedback_popup)
        popup_layout.setContentsMargins(12, 10, 12, 10)
        popup_layout.addWidget(QLabel(tr('checker.workspace.last_ai')))
        self.feedback = QTextEdit()
        self.feedback.setReadOnly(True)
        set_font_role(self.feedback, 'document')
        popup_layout.addWidget(self.feedback)
        themed_style(self.feedback_popup,
                     'QFrame#checkerAiFeedback { background: @panel@; border: 1px solid @border@; '
                     'border-radius: 6px; }')
        column.addWidget(header)
        self.editor = LineNumberEditor()
        self.editor.space_indent_enabled = True
        self.editor.setCursorWidth(3)
        self.editor.setAccessibleName(tr('checker.workspace.working'))
        self.editor.setPlainText(original)
        self._highlighter = SqlSyntaxHighlighter(self.editor.document())
        # The draft starts as a copy of the checked SQL. Keep it out of sight until
        # it is rewritten or edited, so it is not mistaken for a rewritten SQL.
        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_waiting_page())
        self.pages.addWidget(self.editor)
        column.addWidget(self.pages, 1)
        splitter.addWidget(working)
        splitter.setSizes([650, 650])
        layout.addWidget(splitter, 1)
        self.undo.clicked.connect(self.editor.undo)
        self.redo.clicked.connect(self.editor.redo)
        self.editor.undoAvailable.connect(self._refresh_undo)
        self.editor.redoAvailable.connect(self._refresh_undo)
        self._diff_timer = QTimer(self)
        self._diff_timer.setSingleShot(True)
        self._diff_timer.setInterval(200)
        self._diff_timer.timeout.connect(self._update_diff)
        self.editor.document().contentsChange.connect(self._edited)
        on_theme_changed(self, self._highlight)
        self._refresh_undo()

    def _build_waiting_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)
        layout.addStretch()
        self.waiting_label = QLabel(tr('checker.workspace.waiting'))
        self.waiting_label.setWordWrap(True)
        self.waiting_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        themed_style(self.waiting_label, 'QLabel { color: @secondary@; }')
        layout.addWidget(self.waiting_label)
        self.manual_button = QPushButton(tr('checker.workspace.manual_edit'))
        self.manual_button.clicked.connect(self._start_manual_edit)
        layout.addWidget(self.manual_button, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch()
        return page

    def _start_manual_edit(self):
        self._show_draft()
        self.editor.setFocus()

    def _show_draft(self):
        self.pages.setCurrentWidget(self.editor)
        self._refresh_undo()

    @property
    def draft_visible(self):
        return self.pages.currentWidget() is self.editor

    @property
    def busy(self):
        return self._worker is not None

    def _show_feedback(self):
        if not self._feedback_text:
            return
        self.feedback.setPlainText(self._feedback_text)
        area = self.message_button.screen().availableGeometry()
        metrics = self.feedback.fontMetrics()
        self.feedback_popup.resize(min(max(360, metrics.averageCharWidth() * 65), area.width() - 24),
                                   min(max(200, metrics.lineSpacing() * 12), area.height() - 24))
        point = self.message_button.mapToGlobal(self.message_button.rect().bottomRight())
        point.setX(max(area.left() + 8, min(point.x() - self.feedback_popup.width(),
                                          area.right() - self.feedback_popup.width() - 8)))
        point.setY(max(area.top() + 8, min(point.y() + 6,
                                         area.bottom() - self.feedback_popup.height() - 8)))
        self.feedback_popup.move(point)
        self.feedback_popup.show()
        self.feedback.setFocus()

    @property
    def dirty(self):
        return self.editor.toPlainText() != self.original

    def _refresh_undo(self, *_args):
        for button in (self.undo, self.redo):
            button.setVisible(self.draft_visible)
        self.manual_button.setEnabled(not self.busy)
        self.undo.setEnabled(not self.busy and self.editor.document().isUndoAvailable())
        self.redo.setEnabled(not self.busy and self.editor.document().isRedoAvailable())

    def _edited(self, _position, removed, added):
        if removed or added:
            self._diff_timer.start()
            self.changed.emit()

    def _update_diff(self):
        self.diff = SqlDiff(self.original, self.editor.toPlainText())
        removed = {line + 1 for _tag, start, end, _a, _b in self.diff.changes for line in range(start, end)}
        changed = removed != self.removed_lines
        self.removed_lines = removed
        self._highlight()
        if changed:
            self.diff_changed.emit()

    def _highlight(self):
        selections, markers = [], {}
        for _tag, _a, _b, start, end in self.diff.changes:
            for line in range(start, end):
                block = self.editor.document().findBlockByNumber(line)
                if not block.isValid():
                    continue
                selection = QTextEdit.ExtraSelection()
                selection.cursor = QTextCursor(block)
                selection.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
                selection.format.setBackground(QColor(theme_color('after_bg')))
                selections.append(selection)
                markers[line + 1] = 'success'
        self.editor.setExtraSelections(selections)
        self.editor.set_line_markers(markers)

    def rewrite(self, prompt):
        if self.busy or not self.editor.toPlainText().strip():
            return
        if self.sql_for_apply() is None:
            return
        deep = self.rewrite_deep
        if not ensure_ai_request(self.profile, 'deep' if deep else 'fast', self.window()):
            return
        cursor = self.editor.textCursor()
        source = SqlRewriteSource.capture(self.editor.toPlainText(), 0, 0, cursor.position())
        worker = SqlRewriteWorker(self.profile, source, prompt, self.editor.document().revision(), self, deep=deep)
        self._worker = worker
        self.editor.setReadOnly(True)
        self._refresh_undo()
        self.busy_changed.emit(True)
        show_ai_progress(worker, tr('checker.rewrite.title'), model=worker.model, parent=self.window())
        worker.finished.connect(self._rewrite_finished)
        worker.start()

    def _rewrite_finished(self):
        worker = self._worker
        worker.wait()
        self._worker = None
        worker.deleteLater()
        self.editor.setReadOnly(False)
        self._refresh_undo()
        if getattr(self.window().parentWidget(), '_closing', False):
            self.busy_changed.emit(False)
            return
        if worker.cancelled:
            self.busy_changed.emit(False)
            return
        if worker.error or worker.result is None:
            self.busy_changed.emit(False)
            QMessageBox.warning(self.window(), tr('ui.plan_input.ai_rewrite_db607362'), worker.error or tr('ui.sql_check.no_explanation_was_returned_5e588a1f'))
            return
        if (self.editor.toPlainText() != worker.source.full_sql
                or self.editor.document().revision() != worker.revision):
            self.busy_changed.emit(False)
            QMessageBox.warning(self.window(), tr('ui.plan_input.ai_rewrite_db607362'),
                                tr('ui.main_window.the_sql_changed_after_the_request_the_ai_result__0f9c0fe0'))
            return
        result = worker.result
        if result.full_sql != self.editor.toPlainText():
            cursor = self.editor.textCursor()
            cursor.beginEditBlock()
            cursor.select(QTextCursor.SelectionType.Document)
            cursor.insertText(result.full_sql)
            cursor.endEditBlock()
            self.editor.setTextCursor(cursor)
            self._show_draft()
        elif not self.draft_visible:
            self.waiting_label.setText(tr('checker.workspace.no_change'))
        self._feedback_text = result.explanation + ('\n' + '\n'.join('• ' + item for item in result.warnings)
                                                  if result.warnings else '')
        if result.item_results:
            self._feedback_text += '\n\n' + '\n'.join(
                f'• {row["item_id"]} · {tr("checker.rewrite.status." + row["status"])}: {row["reason"]}'
                for row in result.item_results)
        self.message_button.setEnabled(bool(self._feedback_text.strip()))
        self._diff_timer.stop()
        self._update_diff()
        if self.diff.changes:
            line = min(self.diff.changes[0][3], self.editor.blockCount() - 1)
            self.editor.setTextCursor(QTextCursor(self.editor.document().findBlockByNumber(line)))
            # A page shown just now gets its size on the next event-loop turn.
            QTimer.singleShot(0, self.editor.centerCursor)
        self.busy_changed.emit(False)

    def sql_for_apply(self):
        text = self.editor.toPlainText()
        if not text.strip():
            return None
        try:
            return _normalize_rewrite_boundary(text, self.original)
        except (AITextError, ValueError):
            QMessageBox.warning(self.window(), tr('ui.plan_input.ai_sql_check_0540c9be'), tr('rewrite.single_statement'))
            return None
