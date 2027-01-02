"""Confirm recorded snapshots or pair an editable SQL with a pasted plan."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QMessageBox, QSplitter, QVBoxLayout, QWidget

from common.sql_highlighter import SqlSyntaxHighlighter
from common.ui_fonts import set_font_role
from common.ui_panels import PANEL_HEADER_HEIGHT,panel_header
from common.ui_theme import themed_style
from .i18n import tr, action as ui_action
from .icons import DialogFooter, apply_button_icon
from .plan_input import LineNumberEditor
from .plan_metrics import PlanMetricsSummary


class SnapshotConfirmDialog(QDialog):
    def __init__(self, sql: str, plan: str, *, before: bool | None = None, parent=None, context='',measurement=None,
                 editable_sql: bool = False):
        super().__init__(parent)
        self.selected_action=None
        self._editable_sql = editable_sql
        preview=before is None
        title = tr('history.preview.title') if preview else tr(
            'ui.plan_input.register_as_before_f2594e90' if before else 'ui.plan_input.register_as_after_ffa8ee8e')
        self.setWindowTitle(title)
        self.setWindowFlag(Qt.WindowType.WindowMinMaxButtonsHint, True)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.resize(1050, 760)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        message = QLabel(tr('history.preview.send_hint') if preview else
            tr('snapshot.confirm.before' if before else 'snapshot.confirm.after'))
        message.setWordWrap(True)
        set_font_role(message, 'ui')
        layout.addWidget(message)
        if context:
            details=QLabel(context)
            details.setTextFormat(Qt.TextFormat.PlainText)
            details.setWordWrap(True)
            layout.addWidget(details)
        if measurement is not None:
            time_ms,buffers,hit,read=measurement
            metric_panel=panel_header(tone=None if preview else 'before' if before else 'after')
            metric_layout=QHBoxLayout(metric_panel)
            metric_layout.setContentsMargins(10,4,10,4)
            self.metrics_summary=PlanMetricsSummary()
            self.metrics_summary.set_metrics('—' if time_ms is None else f'{time_ms/1000:.3f}',
                *('—' if value is None else f'{value:,}' for value in (buffers,hit,read)))
            metric_layout.addWidget(self.metrics_summary)
            metric_layout.addStretch()
            layout.addWidget(metric_panel)
        splitter = QSplitter(Qt.Orientation.Vertical)
        self.editors = []
        for label, text in (('SQL', sql), ('Execution Plan', plan)):
            panel = QWidget()
            panel_layout = QVBoxLayout(panel)
            panel_layout.setContentsMargins(0, 0, 0, 0)
            panel_layout.setSpacing(0)
            header = QWidget()
            header.setProperty('editorHeader', True)
            header.setFixedHeight(PANEL_HEADER_HEIGHT)
            header_layout = QVBoxLayout(header)
            header_layout.setContentsMargins(10, 4, 10, 4)
            heading = QLabel(label)
            heading.setProperty('sectionTitle', True)
            header_layout.addWidget(heading)
            panel_layout.addWidget(header)
            editor = LineNumberEditor()
            editor.setReadOnly(not (editable_sql and label == 'SQL'))
            editor.setCursorWidth(3)
            editor.setPlainText(text)
            panel_layout.addWidget(editor, 1)
            self.editors.append(editor)
            splitter.addWidget(panel)
        splitter.setChildrenCollapsible(False)
        splitter.setSizes([280, 420])
        self.sql_highlighter = SqlSyntaxHighlighter(self.editors[0].document())
        layout.addWidget(splitter, 1)
        divider = QFrame()
        divider.setFixedHeight(1)
        themed_style(divider, 'background: @border@; border: none;')
        layout.addWidget(divider)
        footer = DialogFooter()
        footer.add_button(ui_action('action.close' if preview else 'action.cancel'), self.reject)
        confirm = footer.add_button(tr('ui.report.set_to_sql_74f9f337') if preview else title,
            (lambda:self._choose_action('send')) if preview else self.accept, default=True)
        apply_button_icon(confirm, 'copy' if preview else 'check')
        if preview:
            for before,tone in ((True,'before'),(False,'after')):
                button=footer.add_button(tr('ui.plan_input.register_as_before_f2594e90' if before else
                    'ui.plan_input.register_as_after_ffa8ee8e'),
                    lambda _checked=False,action=tone:self._choose_action(action))
                apply_button_icon(button,'flag')
                themed_style(button,f'QPushButton {{background:@{tone}_bg@;color:@{tone}_fg@;'
                    f'border:1px solid @{tone}_fg@;border-radius:5px;padding:5px 12px;font-weight:600;}}')
        layout.addWidget(footer)

    def accept(self):
        if self._editable_sql and not self.editors[0].toPlainText().strip():
            QMessageBox.information(self, self.windowTitle(), tr('snapshot.manual.need_sql'))
            self.editors[0].setFocus()
            return
        super().accept()

    def _choose_action(self,action):
        self.selected_action=action
        self.accept()
