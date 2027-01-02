"""Mutually exclusive view choices, distinct from an on/off switch."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QPushButton, QWidget

from .ui_theme import themed_style


class ViewSelector(QWidget):
    """Two or more views by index. The boolean binding stays for two views:
    False selects the first, True the second."""

    toggled = Signal(bool)
    selected = Signal(int)

    def __init__(self, first: str, second: str, *more: str, parent=None):
        super().__init__(parent)
        self.setObjectName('viewSelector')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(1)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons = []
        for index, title in enumerate((first, second, *more)):
            button = QPushButton(title, self)
            button.setObjectName('viewChoice')
            button.setCheckable(True)
            button.setAutoDefault(False)
            self.group.addButton(button, index)
            layout.addWidget(button)
            self.buttons.append(button)
        self.buttons[0].setChecked(True)
        self.group.idToggled.connect(self._choice_changed)
        themed_style(self, '''
            QWidget#viewSelector { background: @header@; border: 1px solid @button_border@;
                border-radius: 6px; }
            QPushButton#viewChoice { background: transparent; color: @text@;
                border: 1px solid transparent; border-radius: 4px; padding: 3px 10px; }
            QPushButton#viewChoice:hover { background: @hover@; }
            QPushButton#viewChoice:checked { background: @accent@; color: @on_active@;
                border-color: @accent@; font-weight: 700; }
            QPushButton#viewChoice:focus { border-color: @accent@; }
            QPushButton#viewChoice:disabled { background: @disabled@; color: @disabled_text@; }
        ''')

    def _choice_changed(self, index: int, checked: bool) -> None:
        if checked:
            self.toggled.emit(index == 1)
            self.selected.emit(index)

    def setCurrentIndex(self, index: int) -> None:
        self.buttons[index].setChecked(True)

    def isChecked(self) -> bool:
        return self.buttons[1].isChecked()

    def setChecked(self, checked: bool) -> None:
        self.buttons[1 if checked else 0].setChecked(True)
