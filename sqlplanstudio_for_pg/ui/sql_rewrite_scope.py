"""Describe where an AI SQL Rewrite applies, consistently in the menu and dialogs."""

from dataclasses import dataclass

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QAction, QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QWidget

from common.ui_theme import theme_color, themed_style
from ..services.sql_rewrite import FULL_STATEMENT_REWRITES, SqlRewriteSource
from .i18n import tr


@dataclass(frozen=True, slots=True)
class RewriteScope:
    title: str
    detail: str
    full: bool
    available: bool = True

    @property
    def text(self) -> str:
        return f'{self.title} · {self.detail}'


def is_full_statement(prompt_id: str) -> bool:
    return prompt_id in FULL_STATEMENT_REWRITES or prompt_id == 'checker_selected'


def _line_text(first: int, last: int) -> str:
    return tr('rewrite.scope.line', line=first) if first == last else tr(
        'rewrite.scope.lines', first=first, last=last)


def source_scope(source: SqlRewriteSource, *, full: bool, statement_lines: bool = False) -> RewriteScope:
    """Use editor line numbers, or statement-relative ones to match the diff view."""
    document = source.document_sql if source.document_sql is not None else source.full_sql
    before = document.encode('utf-16-le')[:source.statement_start_utf16 * 2].decode('utf-16-le')
    base = 1 if statement_lines else before.count('\n') + 1
    sql = source.full_sql
    if full:
        lines = _line_text(base, base + sql.rstrip().count('\n'))
        return RewriteScope(tr('rewrite.group.full'), tr('rewrite.scope.full', lines=lines), True)
    if source.has_selection:
        target = source.target_sql
        start = source.start + len(target) - len(target.lstrip())
        first = base + sql[:start].count('\n')
        lines = _line_text(first, first + target.strip().count('\n'))
        return RewriteScope(tr('rewrite.group.selection'), tr('rewrite.scope.selection', lines=lines), False)
    line = _line_text(*(base + sql[:source.cursor_offset].count('\n'),) * 2)
    return RewriteScope(tr('rewrite.group.cursor'), tr('rewrite.scope.cursor', lines=line), False)


def editor_scope(editor, *, full: bool) -> RewriteScope:
    """Preview the same target that the rewrite request will capture."""
    cursor = editor.textCursor()
    position = cursor.position()
    start, end = (position, position) if full else (cursor.selectionStart(), cursor.selectionEnd())
    try:
        source = SqlRewriteSource.capture_statement(editor.toPlainText(), start, end, position)
    except (ValueError, UnicodeError):
        key = 'full' if full else 'selection' if start != end else 'cursor'
        return RewriteScope(tr('rewrite.group.' + key), tr('rewrite.scope.unavailable'), full, False)
    return source_scope(source, full=full)


def scope_label(scope: RewriteScope, parent=None) -> QWidget:
    """A filled badge means the whole statement; an outlined badge means a local target."""
    row = QWidget(parent)
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)
    badge = QLabel(scope.title)
    badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
    colors = ('background: @active@; color: @on_active@; border: 1px solid @active@;' if scope.full else
              'background: @panel@; color: @accent@; border: 1px solid @accent@;')
    themed_style(badge, f'QLabel {{ {colors} border-radius: 10px; padding: 2px 8px; font-weight: 600; }}')
    detail = QLabel(scope.detail)
    detail.setTextFormat(Qt.TextFormat.PlainText)
    themed_style(detail, 'QLabel { background: transparent; color: @text@; border: none; }')
    layout.addWidget(badge)
    layout.addWidget(detail)
    row.setAccessibleName(scope.text)
    return row


class ScopeChipMenu(QMenu):
    """Native menu items with a right-aligned scope chip behind each label."""

    _HEIGHT = 20
    _MARGIN = 12

    def __init__(self, title: str, parent=None) -> None:
        super().__init__(title, parent)
        self._chips: dict[QAction, RewriteScope] = {}
        self._chip_font = QFont(self.font())
        self._chip_font.setPointSizeF(max(7.0, self.font().pointSizeF() - 1))
        self._chip_font.setWeight(QFont.Weight.DemiBold)
        self._chip_width = 0

    def add_scoped_action(self, label: str, scope: RewriteScope) -> QAction:
        action = self.addAction(label)
        self._chips[action] = scope
        width = QFontMetrics(self._chip_font).horizontalAdvance(scope.title) + 16
        if width > self._chip_width:
            self._chip_width = width
            # Reserve the chip column so long labels never run underneath it.
            self.setStyleSheet(
                f'QMenu::item {{ padding: 6px {width + self._MARGIN + 16}px 6px 22px; }}')
        return action

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(self._chip_font)
        for action, scope in self._chips.items():
            row = self.actionGeometry(action)
            chip = QRectF(row.right() - self._MARGIN - self._chip_width + 0.5,
                          row.center().y() - self._HEIGHT / 2 + 0.5, self._chip_width, self._HEIGHT)
            if not action.isEnabled():
                fill, border, text = None, 'border', 'disabled_text'
            elif scope.full:
                fill, border, text = 'active', 'active', 'on_active'
            else:
                fill, border, text = None, 'accent', 'accent'
            painter.setPen(QColor(theme_color(border)))
            painter.setBrush(QColor(theme_color(fill)) if fill else Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(chip, self._HEIGHT / 2, self._HEIGHT / 2)
            painter.setPen(QColor(theme_color(text)))
            painter.drawText(chip, Qt.AlignmentFlag.AlignCenter, scope.title)
        painter.end()
