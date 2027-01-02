"""Review the original and proposed SQL before accepting a rewrite."""

from .i18n import tr, action as ui_action

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from common.ui_theme import themed_style
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout

from common.ui_panels import panel_header
from .icons import DialogFooter
from ..services.sql_rewrite import SqlRewriteResult, SqlRewriteSource
from .sql_rewrite_diff import SqlRewriteDiff
from .sql_rewrite_scope import scope_label, source_scope


class SqlRewriteDialog(QDialog):
    def __init__(self, title: str, source: SqlRewriteSource, result: SqlRewriteResult, font: QFont, parent=None, *, full_statement=False):
        super().__init__(parent)
        self.setWindowTitle(tr('ui.plan_input.ai_rewrite_db607362'))
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.setModal(True)
        self.resize(1100, 700)
        layout = QVBoxLayout(self)
        layout.setSpacing(0)
        header = panel_header()
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(10, 5, 10, 5)
        header_layout.addWidget(QLabel(title))
        header_layout.addStretch()
        # A target-only prompt without a selection replaces the whole statement.
        full = full_statement or not (result.replace_entire_sql or source.has_selection)
        header_layout.addWidget(scope_label(source_scope(source, full=full, statement_lines=True)))
        layout.addWidget(header)
        summary = QLabel(result.explanation or tr('ui.sql_rewrite_dialog.review_the_original_and_rewritten_sql_before_app_031df93e'))
        summary.setTextFormat(Qt.TextFormat.PlainText)
        summary.setWordWrap(True)
        summary.setContentsMargins(10, 8, 10, 8)
        layout.addWidget(summary)
        if result.warnings:
            warning = QLabel(tr('ui.sql_rewrite_dialog.warning_the_rewritten_sql_may_return_different_r_2485c9c1') + "\n".join(f"• {text}" for text in result.warnings))
            warning.setAccessibleName(tr('ui.sql_rewrite_dialog.sql_rewrite_warning_4d332272'))
            warning.setTextFormat(Qt.TextFormat.PlainText)
            warning.setWordWrap(True)
            themed_style(warning, 'background: @warning_bg@; color: @warning_text@; border: 1px solid @warning@; padding: 8px 10px;')
            layout.addWidget(warning)
        self.diff_view = SqlRewriteDiff(source.full_sql, result.full_sql, font, self)
        layout.addWidget(self.diff_view, 1)
        footer = DialogFooter()
        if result.full_sql == source.full_sql:
            footer.add_left_widget(QLabel(tr('ui.sql_rewrite_dialog.the_sql_has_not_changed_c6bd56fc')), stretch=1)
        apply = footer.add_button(ui_action('action.apply'), self.accept)
        apply.setEnabled(result.full_sql != source.full_sql)
        footer.add_button(ui_action('action.cancel'), self.reject, default=True)
        layout.addWidget(footer)
