"""Editor for explicitly enabled transaction-local execution overrides."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QGridLayout, QGroupBox, QLabel, QLineEdit,
                            QPlainTextEdit, QVBoxLayout, QWidget)

from common.sql_execution_options import OPTIONS, execution_preview, normalize_options
from common.ui_fonts import apply_code_font
from common.ui_settings import read_ui_settings
from common.ui_theme import themed_style
from ..paths import SETTINGS_PATH
from .i18n import tr


def load_execution_options():
    try:
        value = normalize_options(read_ui_settings(SETTINGS_PATH).get('execution_options'))
    except (OSError, ValueError):
        value = normalize_options(None)
    # Stored values are reusable; activation is deliberate for each app run.
    value['enabled'] = False
    return value


class ExecutionOptionsPanel(QWidget):
    def __init__(self, options, server_version=None, server_settings=None, parent=None):
        super().__init__(parent)
        self._values = normalize_options(options)
        self._version = server_version
        self._server = server_settings
        self.controls = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)
        group = QGroupBox(tr('sql_execution_settings.execution_scope'))
        body = QVBoxLayout(group)
        body.setSpacing(10)
        layout.addWidget(group)
        self.enabled = QCheckBox(tr('sql_execution_settings.enable'))
        self.enabled.setChecked(self._values['enabled'])
        body.addWidget(self.enabled)
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(6)
        # Spare width belongs to the names and values, not the check boxes.
        grid.setColumnStretch(1, 2)
        grid.setColumnStretch(2, 1)
        for column, key in enumerate(('apply', 'parameter', 'server_value', 'override', 'version')):
            label = QLabel(tr('sql_execution_settings.' + key))
            themed_style(label, 'QLabel {font-weight:600;color:@secondary@;}')
            grid.addWidget(label, 0, column)
        for row, option in enumerate(OPTIONS, 1):
            entry = (self._server or {}).get(option.name)
            supported = (server_version is None or server_version >= option.minimum)
            if self._server is not None:
                supported = supported and entry is not None and entry['context'] in ('user', 'superuser')
            check = QCheckBox()
            check.setChecked(option.name in self._values['overrides'])
            check.setEnabled(supported)
            label = QLabel(option.name)
            label.setToolTip(tr('execution.option.' + option.name))
            apply_code_font(label)
            grid.addWidget(check, row, 0)
            grid.addWidget(label, row, 1)
            current = QLabel(entry['value'] if entry else '—')
            current.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            apply_code_font(current)
            grid.addWidget(current, row, 2)
            value = self._values['overrides'].get(option.name, entry['value'] if entry else option.suggested)
            if option.kind == 'boolean':
                control = QComboBox()
                control.addItems(('on', 'off'))
                control.setCurrentText(value)
                control.currentTextChanged.connect(self._refresh)
            else:
                control = QLineEdit(value)
                control.textChanged.connect(self._refresh)
            apply_code_font(control)
            control.setFixedWidth(150)
            control.setToolTip(tr('execution.option.' + option.name))
            self.controls[option.name] = (check, control)
            grid.addWidget(control, row, 3)
            grid.addWidget(QLabel('PG ' + option.version + '+'), row, 4)
            check.toggled.connect(self._refresh)
        body.addLayout(grid)
        self.finish = QComboBox()
        self.finish.addItem('ROLLBACK', 'rollback')
        self.finish.addItem('COMMIT', 'commit')
        self.finish.setCurrentIndex(self.finish.findData(self._values['finish']))
        self.finish.setFixedWidth(150)
        group = QGroupBox(tr('sql_execution_settings.finish'))
        body = QVBoxLayout(group)
        body.setSpacing(8)
        body.addWidget(self.finish)
        layout.addWidget(group)
        note = QLabel(tr('sql_execution_settings.note'))
        note.setWordWrap(True)
        body.addWidget(note)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setFixedHeight(150)
        apply_code_font(self.preview)
        group = QGroupBox(tr('sql_execution_settings.preview'))
        QVBoxLayout(group).addWidget(self.preview)
        layout.addWidget(group)
        layout.addStretch(1)
        self.enabled.toggled.connect(self._refresh)
        self.finish.currentIndexChanged.connect(self._refresh)
        self._refresh()

    def values(self):
        overrides = {}
        for name, (check, control) in self.controls.items():
            if check.isChecked():
                if self.enabled.isChecked() and not check.isEnabled():
                    raise ValueError(tr('sql_execution_settings.unsupported', name=name))
                overrides[name] = control.currentText() if isinstance(control, QComboBox) else control.text()
        return normalize_options({'enabled': self.enabled.isChecked(),
                                  'finish': self.finish.currentData(), 'overrides': overrides})

    def _refresh(self, *_args):
        if not hasattr(self, 'preview'):
            return
        active = self.enabled.isChecked()
        for check, control in self.controls.values():
            control.setEnabled(active and check.isEnabled() and check.isChecked())
        self.finish.setEnabled(active)
        try:
            self.preview.setPlainText(execution_preview(self.values()) or tr('sql_execution_settings.server_defaults'))
        except ValueError as error:
            self.preview.setPlainText(str(error))

    def _reset(self):
        self.enabled.setChecked(False)
        for check, _control in self.controls.values():
            check.setChecked(False)
        self.finish.setCurrentIndex(0)
        self._refresh()
