"""Consistent dialog footer: status/tools left, decisions and close right."""

from collections.abc import Callable

from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget
from .i18n import action_key


class DialogFooter(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(0, 8, 0, 0)
        self._row.setSpacing(8)
        self._row.addStretch(1)
        self._left_count = 0

    def add_left_widget(self, widget: QWidget, *, stretch: int = 0) -> None:
        self._row.insertWidget(self._left_count, widget, stretch)
        self._left_count += 1
        if stretch:
            self._row.setStretch(self._left_count, 0)

    def add_button(self, text: str, callback: Callable, *, default: bool = False) -> QPushButton:
        button = QPushButton(text)
        button.setProperty('actionId', action_key(text) or '')
        button.setAutoDefault(False)
        button.setDefault(default)
        button.setFixedHeight(32)
        button.setMinimumWidth(76)
        button.clicked.connect(callback)
        self._row.addWidget(button)
        return button
