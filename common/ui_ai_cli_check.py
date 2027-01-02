"""Background workers and redacted, translated CLI check summaries."""
import threading
from PySide6.QtCore import QThread, Signal
from .ai_cli_check import CLICheckResult, check_cli
from .i18n import tr


class CLICheckWorker(QThread):
    phase_changed = Signal(str)

    def __init__(self, tool, path, model='', parent=None, *, api_key=''):
        super().__init__(parent)
        self.tool, self.path, self.model = tool, path, model
        self._api_key = api_key
        self._cancel = threading.Event()
        self.result = None

    def cancel(self):
        self._cancel.set()

    def run(self):
        try:
            self.result = check_cli(self.tool, self.path, api_key=self._api_key, model=self.model,
                                    cancellation=self._cancel, progress=self.phase_changed.emit)
        except Exception:
            # Do not leak CLI output or authentication details in Qt tracebacks.
            self.result = CLICheckResult(model=self.model, error='response_failed')


def check_summary(result):
    state = lambda ok: tr('ai.cli_check.ok' if ok else 'ai.cli_check.not_checked')
    lines = [tr('ai.cli_check.installation') + ': ' + state(result.installed)]
    if result.path:lines.append(result.path)
    if result.version:lines.append('Version: ' + result.version)
    lines.append(tr('ai.cli_check.authentication') + ': ' + state(result.authenticated))
    if result.authenticated:lines.append(tr('ai.cli_check.auth.' + result.auth_kind))
    if result.model:
        lines.extend(['Model: ' + result.model,
                      tr('ai.cli_check.response') + ': ' + state(result.response),
                      'JSON: ' + state(result.structured)])
    if result.error:lines.append(tr('ai.cli_check.error.' + result.error))
    return '\n'.join(lines)
