"""Nonblocking schema choices next to the DB selector."""

from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtWidgets import QComboBox
from ..services.search_path import read_search_paths, session_profile, prioritized_search_path
from .i18n import tr


class SearchPathWorker(QThread):
    def __init__(self, profile, parent):
        super().__init__(parent)
        self.profile = profile
        self.result = None
        self.server_version = None
        self.execution_settings = None
        self.error = False

    def run(self):
        try:
            self.result = read_search_paths(self.profile,
                on_server_version=lambda version:setattr(self, 'server_version', version),
                on_execution_settings=lambda values:setattr(self, 'execution_settings', values))
        except Exception:
            self.error = True
        finally:
            self.profile = None


class SearchPathCombo(QComboBox):
    loading_changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._base = None
        self.server_version = None
        self.execution_settings = None
        self._worker = None
        self._load_failed = False
        self._default_path = ''
        self.setMinimumContentsLength(14)
        self.setMaximumWidth(260)
        self.setAccessibleName('Search Path')
        self.addItem('Search Path', None)
        self.setEnabled(False)
        self.currentIndexChanged.connect(self._tooltip)

    @property
    def is_loading(self):
        return self._worker is not None

    def profile(self, base):
        return session_profile(base, self.currentData() if base == self._base else None)

    def set_profile(self, profile):
        if profile == self._base and not self._load_failed:
            return
        self._load_failed = False
        self._base = profile
        self.server_version = None
        self.execution_settings = None
        self._default_path = ''
        self.clear()
        self.addItem('Search Path', None)
        self.setEnabled(False)
        if profile is None:
            return
        self.setItemText(0, tr('search_path.loading'))
        self._worker = SearchPathWorker(profile, self)
        self._worker.finished.connect(self._finished)
        self.loading_changed.emit()
        self._worker.start()

    def _finished(self):
        worker = self._worker
        worker.wait()
        self._worker = None
        self.clear()
        if worker.result is not None:
            self.server_version = worker.server_version
            self.execution_settings = worker.execution_settings
            default, current_schema, schemas = worker.result
            self._default_path = default
            if current_schema and current_schema not in schemas:
                schemas.insert(0, current_schema)
            if current_schema is None:
                self.addItem(tr('search_path.default', path='—'), None)
            for schema in schemas:
                self.addItem(schema, prioritized_search_path(schema, schemas))
            if current_schema:
                self.setCurrentIndex(self.findText(current_schema))
            self.setEnabled(True)
            self._tooltip()
        else:
            self._load_failed = True
            self.addItem(tr('search_path.default', path='—'), None)
            self.setToolTip(tr('search_path.error'))
        worker.deleteLater()
        self.loading_changed.emit()

    def _tooltip(self, *_args):
        self.setToolTip('Search Path: ' + (self.currentData() or self._default_path or self.currentText()))
