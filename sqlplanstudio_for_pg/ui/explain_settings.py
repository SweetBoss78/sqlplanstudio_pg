"""Persistent, version-aware EXPLAIN preferences for each execution mode."""
from PySide6.QtWidgets import (QCheckBox, QComboBox, QGridLayout, QGroupBox, QLabel,
                            QPlainTextEdit, QVBoxLayout, QWidget)

from common.explain_options import OPTIONS, MODES, applicable, explain_prefix, normalize_settings
from common.ui_fonts import apply_code_font
from common.ui_settings import read_ui_settings
from common.ui_theme import themed_style
from ..paths import SETTINGS_PATH
from .i18n import tr


def load_explain_settings():
    try:
        return normalize_settings(read_ui_settings(SETTINGS_PATH).get('explain_options'))
    except (OSError, ValueError):
        return normalize_settings(None)


class ExplainSettingsPanel(QWidget):
    def __init__(self, server_version=None, parent=None):
        super().__init__(parent)
        self.server_version = server_version
        self.settings = load_explain_settings()
        self._mode = 'analyze'
        self.setMinimumWidth(650)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)
        group = QGroupBox(tr('sql_execution_settings.explain_tab'))
        body = QVBoxLayout(group)
        body.setSpacing(10)
        layout.addWidget(group)
        scope = QLabel(tr('sql_execution_settings.explain_scope'))
        scope.setWordWrap(True)
        body.addWidget(scope)
        if server_version is None:
            version = tr('explain.settings.unknown_server')
        else:
            version = ('PostgreSQL ' + str(server_version // 10000)
                       + ('.' + str(server_version // 100 % 100) if server_version < 100000 else ''))
        label = QLabel(version)
        label.setWordWrap(True)
        themed_style(label, 'QLabel {color:@secondary@;}')
        body.addWidget(label)
        self.mode = QComboBox()
        for name in ('Analyze', 'Plan', 'Generic Plan (PG 16+)'):
            self.mode.addItem(name)
        if server_version is not None and server_version < 160000:
            self.mode.model().item(2).setEnabled(False)
        body.addWidget(self.mode)
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(2, 1)
        self.controls = {}
        self.version_labels = {}
        for row, option in enumerate(OPTIONS):
            label = QLabel(option.name.upper())
            apply_code_font(label)
            grid.addWidget(label, row, 0)
            if option.name == 'serialize':
                control = QComboBox()
                control.addItems(('NONE', 'TEXT', 'BINARY'))
                apply_code_font(control)
                control.currentIndexChanged.connect(self._preview)
            else:
                control = QCheckBox()
                control.toggled.connect(self._preview)
            self.controls[option.name] = control
            grid.addWidget(control, row, 1)
            description = QLabel(tr('explain.option.' + option.name))
            description.setWordWrap(True)
            grid.addWidget(description, row, 2)
            version = QLabel('PG ' + option.version + '+')
            self.version_labels[option.name] = version
            themed_style(version, 'QLabel {color:@secondary@;}')
            grid.addWidget(version, row, 3)
        body.addLayout(grid)
        self.note = QLabel(tr('explain.settings.note'))
        self.note.setWordWrap(True)
        body.addWidget(self.note)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setFixedHeight(92)
        apply_code_font(self.preview)
        group = QGroupBox(tr('sql_execution_settings.preview'))
        QVBoxLayout(group).addWidget(self.preview)
        layout.addWidget(group)
        # Without this, wrapped labels absorb the spare height as uneven gaps.
        layout.addStretch(1)
        self._load_mode()
        self.mode.currentIndexChanged.connect(self._change_mode)

    def _stash(self):
        self.settings[self._mode] = {
            name: control.currentText() if name == 'serialize' else control.isChecked()
            for name, control in self.controls.items()}

    def _load_mode(self):
        for option in OPTIONS:
            control = self.controls[option.name]
            version = '13' if option.name == 'buffers' and self._mode != 'analyze' else option.version
            self.version_labels[option.name].setText('PG ' + version + '+')
            control.blockSignals(True)
            value = self.settings[self._mode][option.name]
            if option.name == 'serialize':
                control.setCurrentText(value)
            else:
                control.setChecked(value)
            control.setEnabled(applicable(option, self._mode, self.server_version))
            control.setToolTip(tr('explain.settings.unavailable') if not control.isEnabled() else '')
            control.blockSignals(False)
        self._preview()

    def _change_mode(self, index):
        self._stash()
        self._mode = MODES[index]
        self._load_mode()

    def _preview(self, *_args):
        if not hasattr(self, 'preview'):
            return
        self._stash()
        try:
            self.preview.setPlainText(explain_prefix(self._mode, self.settings, self.server_version))
        except ValueError as error:
            self.preview.setPlainText(str(error))

    def _reset(self):
        self.settings = normalize_settings(None)
        self._load_mode()

    def values(self):
        self._stash()
        return normalize_settings(self.settings)
