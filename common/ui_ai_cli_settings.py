"""CLI profile fields and explicit installation/auth/model checks."""
from PySide6.QtWidgets import QComboBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QMessageBox
from PySide6.QtCore import Qt, Signal
from .ai_model_catalog import CLI_TOOLS, models_for_cli
from .i18n import tr, action
from .ui_ai_models import ModelSelector
from .ui_ai_cli_check import CLICheckWorker, check_summary
from .ui_ai_progress import show_ai_progress
from .ui_openrouter_models import OpenRouterModelDialog
from .ui_theme import themed_style
from .ui_fonts import set_font_role


class CLISettings(QGroupBox):
    busy_changed = Signal(bool)

    def __init__(self, profile, parent=None):
        super().__init__(tr('ai.settings.cli_section'), parent)
        form = QFormLayout(self)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.tool = QComboBox()
        for label, identifier in CLI_TOOLS:self.tool.addItem(label, identifier)
        self.tool.setCurrentIndex(self.tool.findData(profile.cli_tool if profile else 'codex'))
        self.path = QLineEdit(profile.cli_executable if profile else '')
        set_font_role(self.path, 'code')
        self.path.setPlaceholderText(tr('ai.settings.path_hint', fallback='Optional executable path; otherwise use PATH'))
        self.api_key = QLineEdit(profile.cli_api_key if profile else '')
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key.setPlaceholderText('sk-or-v1-…')
        self.api_key.setAccessibleName('OpenRouter API Key')
        self.find_models = QPushButton(tr('ai.openrouter.models.open'))
        self.find_models.setAutoDefault(False)
        self.find_models.clicked.connect(self._find_models)
        self._worker = None
        browse = self.browse = QPushButton(action('action.browse', fallback='Browse…'))
        browse.clicked.connect(self._browse)
        browse.setAutoDefault(False)
        path_row = QHBoxLayout()
        path_row.addWidget(self.path, 1)
        path_row.addWidget(browse)
        self.fast = ModelSelector((), '')
        self.deep = ModelSelector((), '')
        for selector in (self.fast, self.deep):
            selector.setToolTip(tr('ai.settings.model_hint'))
        self._current = self.tool.currentData()
        self._drafts = {}
        self._check_mode = ''
        self._load_models(profile)
        self.tool.currentIndexChanged.connect(self._change_tool)
        form.addRow(tr('ai.settings.cli_tool', fallback='CLI tool'), self.tool)
        form.addRow('API Key', self.api_key)
        self.path_label = QLabel()
        form.addRow(self.path_label, path_row)
        form.addRow(tr('ai.fast_model', fallback='Fast Model'), self.fast)
        form.addRow(tr('ai.deep_model', fallback='Deep Model'), self.deep)
        form.addRow('', self.find_models)
        form.setAlignment(self.find_models, Qt.AlignmentFlag.AlignLeft)
        self._form = form
        check_group = QGroupBox(tr('ai.settings.cli_checks'))
        checks = QGridLayout(check_group)
        checks.setHorizontalSpacing(12)
        checks.setVerticalSpacing(8)
        checks.setColumnStretch(1, 1)
        self.check_buttons = []
        self.check_states = {}
        for row, (key, mode) in enumerate((('local', ''), ('fast', 'fast'), ('deep', 'deep'))):
            button = QPushButton(tr('ai.cli_check.button.' + key))
            button.setAutoDefault(False)
            button.clicked.connect(lambda _checked=False, selected=mode:self._check(selected))
            checks.addWidget(button, row, 0)
            self.check_buttons.append(button)
            label = QLabel()
            label.setWordWrap(True)
            themed_style(label,
                'QLabel { color: @secondary@; } '
                'QLabel[cliStatusRole="accent"] { color: @accent@; } '
                'QLabel[cliStatusRole="success_text"] { color: @success_text@; } '
                'QLabel[cliStatusRole="danger"] { color: @danger@; }')
            self.check_states[mode] = label
            checks.addWidget(label, row, 1)
        form.addRow(check_group)
        self._reset_checks()
        self.status = QLabel(tr('ai.settings.cli_status', fallback='Connection status: Not checked'))
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.status.hide()
        checks.addWidget(self.status, 4, 0, 1, 2)
        notes = QGridLayout()
        notes.setHorizontalSpacing(6)
        notes.setVerticalSpacing(6)
        notes.setColumnStretch(1, 1)
        for row, key in enumerate(('ai.cli_check.local_note', 'ai.cli_check.response_note')):
            note = QLabel(tr(key))
            note.setWordWrap(True)
            notes.addWidget(QLabel('\u2022'), row, 0, Qt.AlignmentFlag.AlignTop)
            notes.addWidget(note, row, 1)
        checks.addLayout(notes, 3, 0, 1, 2)
        self._show_service()
        for signal in (self.tool.currentIndexChanged, self.path.textChanged, self.api_key.textChanged,
                       self.fast.currentTextChanged, self.deep.currentTextChanged):
            signal.connect(self._invalidate)

    def _show_service(self):
        openrouter = self.tool.currentData() == 'openrouter'
        self._form.setRowVisible(self.api_key, openrouter)
        self._form.setRowVisible(self.find_models, openrouter)
        self.path_label.setText(tr('ai.openrouter.executable') if openrouter
                                else tr('ai.settings.executable', fallback='Executable'))
        self.check_buttons[0].setText(tr('ai.cli_check.button.' + ('openrouter' if openrouter else 'local')))

    def _find_models(self):
        dialog = OpenRouterModelDialog(self.window())
        dialog.model_chosen.connect(lambda mode, identifier: getattr(self, mode).setEditText(identifier))
        dialog.exec()
        dialog.deleteLater()

    @property
    def busy(self):
        return self._worker is not None

    def _invalidate(self, *_args):
        self._reset_checks()
        self.status.setText(tr('ai.settings.cli_status', fallback='Connection status: Not checked'))
        self.status.hide()

    def _set_check_state(self, mode, text, role):
        label = self.check_states[mode]
        label.setText(text)
        if label.property('cliStatusRole') != role:
            label.setProperty('cliStatusRole', role)
            label.style().unpolish(label)
            label.style().polish(label)
            label.update()

    def _reset_checks(self):
        for mode in self.check_states:
            self._set_check_state(mode, tr('ai.cli_check.unchecked'), 'secondary')
            self.check_states[mode].setToolTip('')

    def _set_busy(self, busy):
        for widget in (self.tool, self.api_key, self.path, self.browse, self.find_models, self.fast, self.deep, *self.check_buttons):
            widget.setEnabled(not busy)
        self.busy_changed.emit(busy)

    def _check(self, mode):
        if self.busy:return
        model = getattr(self, mode).identifier() if mode else ''
        if mode:
            if not model or len(model)>256 or any(c.isspace() or ord(c)<32 for c in model):
                QMessageBox.warning(self.window(), 'CLI', tr('ai.settings.invalid_model', mode=mode.title()))
                return
            if QMessageBox.question(self.window(), tr('ai.cli_check.title'),
                    tr('ai.cli_check.confirm', mode=mode.title(), model=model),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
        worker = CLICheckWorker(self.tool.currentData(), self.path.text().strip(), model, self,
                                api_key=self.api_key.text().strip())
        self._check_mode = mode
        self._worker = worker
        self._set_busy(True)
        self._set_check_state(mode, tr('ai.cli_check.installation'), 'accent')
        self.status.setText(tr('ai.cli_check.installation'))
        self.status.show()
        progress = show_ai_progress(worker, tr('ai.cli_check.title'), model=model,
                                    parent=self.window(), cancel_callback=worker.cancel)
        def phase_changed(phase):
            message = tr('ai.cli_check.' + phase)
            self.status.setText(message)
            self._set_check_state(mode, message, 'accent')
            progress.set_description(message)
        worker.phase_changed.connect(phase_changed)
        worker.finished.connect(self._checked)
        worker.start()

    def _checked(self):
        worker = self._worker
        worker.wait()
        self._worker = None
        self._set_busy(False)
        result = worker.result
        worker.deleteLater()
        message = check_summary(result) if result is not None else tr('ai.cli_check.error.response_failed')
        self.status.setText(message)
        success = result is not None and not result.error
        self._set_check_state(self._check_mode,
            tr('ai.cli_check.ok' if success else 'ai.cli_check.not_checked'),
            'success_text' if success else 'secondary' if result is not None and result.error == 'cancelled' else 'danger')
        self.check_states[self._check_mode].setToolTip(message)
        if result is not None and result.error != 'cancelled':
            self._set_check_state('',
                tr('ai.cli_check.ok' if result.authenticated else 'ai.cli_check.not_checked'),
                'success_text' if result.authenticated else 'danger')
        if result is not None and result.error == 'cancelled':
            return
        if not success:
            QMessageBox.warning(self.window(), tr('ai.cli_check.title'), message)
        else:
            QMessageBox.information(self.window(), tr('ai.cli_check.title'), message)

    def _load_models(self, profile=None):
        for mode in ('fast', 'deep'):
            options = models_for_cli(self.tool.currentData(), mode)
            selected = getattr(profile, 'cli_'+mode+'_model', '') if profile else ''
            getattr(self, mode).set_models(options, selected or options[0][1])

    def _change_tool(self, _index):
        self._drafts[self._current] = self.path.text(), self.fast.identifier(), self.deep.identifier()
        selected = self.tool.currentData()
        draft = self._drafts.get(selected)
        self._load_models()
        self.path.setText(draft[0] if draft else '')
        if draft:
            self.fast.setEditText(draft[1])
            self.deep.setEditText(draft[2])
        self._current = selected
        self._show_service()

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, tr('ai.settings.executable', fallback='Executable'),
                                             self.path.text(), 'Executables (*.exe *.cmd *.bat *.ps1);;All files (*)')
        if path:self.path.setText(path)
