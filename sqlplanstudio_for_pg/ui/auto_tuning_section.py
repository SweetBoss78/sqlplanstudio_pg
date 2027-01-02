"""Bordered, titled areas and the step heading of the AI tuning window."""

from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout

from common.ui_theme import on_theme_changed, theme_color, themed_style


class Section(QFrame):
    """One area: a title bar with its own actions, and a body with an even inset."""

    def __init__(self, title, parent=None, *, inset=10):
        super().__init__(parent)
        self.setObjectName('tuningSection')
        themed_style(self, 'QFrame#tuningSection { background: @panel@; border: 1px solid @button_border@; '
                     'border-radius: 4px; }')
        column = QVBoxLayout(self)
        column.setContentsMargins(1, 1, 1, 1)
        column.setSpacing(0)
        self.bar = QFrame()
        self.bar.setObjectName('tuningSectionBar')
        self.bar.setMinimumHeight(38)
        themed_style(self.bar, 'QFrame#tuningSectionBar { background: @header@; border: none; '
                     'border-bottom: 1px solid @border@; border-radius: 0; }')
        self.actions = QHBoxLayout(self.bar)
        self.actions.setContentsMargins(10, 3, 6, 3)
        self.actions.setSpacing(6)
        self.title = QLabel(title)
        themed_style(self.title, 'color: @text@; font-weight: 600; background: transparent;')
        self.actions.addWidget(self.title)
        self.actions.addStretch()
        column.addWidget(self.bar)
        self.body = QVBoxLayout()
        self.body.setContentsMargins(inset, inset, inset, inset)
        self.body.setSpacing(8)
        column.addLayout(self.body, 1)

    def add_action(self, widget):
        self.actions.addWidget(widget)


def divider():
    line = QFrame()
    line.setObjectName('tuningDivider')
    line.setFixedHeight(1)
    themed_style(line, 'QFrame#tuningDivider { background: @border@; border: none; }')
    return line


class StepHeading(QLabel):
    """All steps in order, with the current one emphasized."""

    def __init__(self, steps, parent=None):
        super().__init__(parent)
        self._steps, self._current = steps, 0
        self.setTextFormat(Qt.TextFormat.RichText)
        on_theme_changed(self, self._render)
        self._render()

    def set_current(self, index):
        self._current = index
        self._render()

    def _render(self):
        parts = []
        for index, step in enumerate(self._steps):
            text = escape(f'{index + 1}. {step}')
            parts.append(f'<b><span style="color:{theme_color("accent")}">{text}</span></b>' if index == self._current
                         else f'<span style="color:{theme_color("secondary")}">{text}</span>')
        self.setText('&nbsp;&nbsp;›&nbsp;&nbsp;'.join(parts))
        self.setAccessibleName(self._steps[self._current])
