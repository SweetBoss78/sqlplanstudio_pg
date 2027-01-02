"""Initial-check method selector; no authentication probes or AI calls."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QFormLayout, QGroupBox, QLabel, QRadioButton

from common.ai_model_catalog import CLI_NAMES
from common.ui_theme import themed_style
from ..services.sql_check_methods import checker_methods
from .i18n import tr


class SqlCheckMethodSelector(QGroupBox):
    method_changed = Signal(str)

    def __init__(self, profile, parent=None):
        super().__init__(tr('checker.method.title'), parent)
        self.availability = checker_methods(profile)
        self.buttons = {}
        self.group = QButtonGroup(self)
        form = QFormLayout(self)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        for option in self.availability.options:
            button = QRadioButton('Jev API' if option.method == 'jev' else 'CLI')
            button.setEnabled(option.available)
            self.group.addButton(button)
            self.buttons[option.method] = button
            provider = CLI_NAMES.get(option.provider, option.provider)
            description = (tr('checker.method.model', provider=provider, model=option.model)
                           if option.available else option.reason)
            details = QLabel(description)
            details.setTextFormat(Qt.TextFormat.PlainText)
            details.setWordWrap(True)
            button.setToolTip(description)
            details.setToolTip(description)
            if not option.available:
                themed_style(details, 'QLabel { color: @secondary@; }')
            form.addRow(button, details)
            button.toggled.connect(lambda checked, method=option.method:
                                   self.method_changed.emit(method) if checked else None)
        default = self.availability.default_method
        if default is not None:
            self.buttons[default].setChecked(True)
        note = QLabel(tr('checker.method.config_note'))
        note.setWordWrap(True)
        themed_style(note, 'QLabel { color: @secondary@; }')
        form.addRow(note)

    @property
    def selected_method(self):
        return next((method for method, button in self.buttons.items() if button.isChecked()), None)

    @property
    def selected_available(self):
        method = self.selected_method
        return method is not None and self.availability.get(method).available
