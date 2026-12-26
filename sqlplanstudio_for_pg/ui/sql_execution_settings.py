"""Single SQL-header entry point for execution and EXPLAIN options."""
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QLabel, QLineEdit,
                            QMessageBox, QScrollArea, QTabWidget, QVBoxLayout, QWidget)

from common.ui_settings import update_ui_settings
from common.ui_theme import themed_style
from ..paths import SETTINGS_PATH
from .execution_options import ExecutionOptionsPanel
from .explain_settings import ExplainSettingsPanel
from .i18n import tr, action
from .icons import DialogFooter


class SQLExecutionSettingsDialog(QDialog):
    execution_options_saved = pyqtSignal(object)

    def __init__(self, options, server_version=None, server_settings=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr('sql_execution_settings.title'))
        self.resize(820, 820)
        self.setSizeGripEnabled(True)
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.execution = ExecutionOptionsPanel(options, server_version, server_settings, self)
        self.explain = ExplainSettingsPanel(server_version, self)
        self.execution_options = None
        self._statuses = {}
        for panel, key, save in ((self.execution, 'execution_tab', self._save_execution),
                                 (self.explain, 'explain_tab', self._save_explain)):
            page = QWidget()
            page_layout = QVBoxLayout(page)
            page_layout.setContentsMargins(0, 0, 0, 0)
            page_layout.setSpacing(0)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            scroll.setWidget(panel)
            page_layout.addWidget(scroll, 1)
            status = QLabel()
            themed_style(status, 'QLabel {color:@secondary@;}')
            self._statuses[key] = status
            tab_footer = DialogFooter()
            tab_footer.layout().setContentsMargins(12, 10, 12, 10)
            tab_footer.add_left_widget(status)
            tab_footer.add_button(tr('explain.settings.reset'),
                lambda _checked=False, current=panel:current._reset())
            tab_footer.add_button(action('action.save'), save)
            page_layout.addWidget(tab_footer)
            self.tabs.addTab(page, tr('sql_execution_settings.' + key))
            for control in panel.findChildren(QCheckBox):
                control.toggled.connect(status.clear)
            for control in panel.findChildren(QComboBox):
                control.currentIndexChanged.connect(status.clear)
            for control in panel.findChildren(QLineEdit):
                control.textChanged.connect(status.clear)
        layout.addWidget(self.tabs, 1)
        footer = DialogFooter()
        footer.add_button(action('action.close'), self.reject)
        layout.addWidget(footer)

    def _saved(self, key):
        self._statuses[key].setText(tr('sql_execution_settings.tab_saved',
            tab=tr('sql_execution_settings.' + key)))

    def _save_execution(self):
        try:
            options = self.execution.values()
            # Keep override values, but do not reactivate silently after restart.
            stored = dict(options, enabled=False)
            update_ui_settings(SETTINGS_PATH, {'execution_options': stored})
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, self.windowTitle(), str(error))
            return
        self.execution_options = options
        self.execution_options_saved.emit(options)
        self._saved('execution_tab')

    def _save_explain(self):
        try:
            update_ui_settings(SETTINGS_PATH, {'explain_options': self.explain.values()})
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, self.windowTitle(), str(error))
            return
        self._saved('explain_tab')
