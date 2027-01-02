"""Search OpenRouter's current models and choose the Fast and Deep model."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

from .ai_model_catalog import OLLAMA_SIZES
from .ai_openrouter import available_models
from .cli_process import CLIProcessError
from .i18n import action, tr
from .ui_ai_worker import AIRequestWorker
from .ui_dialog_footer import DialogFooter


class ModelListWorker(AIRequestWorker):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.models, self.error = (), ''

    def run(self):
        try:
            self.models = available_models(connection_ready=self._connection_ready)
        except CLIProcessError as error:
            self.error = str(error)
        except Exception:
            self.error = 'response_failed'


class _NumberItem(QTableWidgetItem):
    def __init__(self, text, value):
        super().__init__(text)
        self.value = value
        self.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def __lt__(self, other):
        return self.value < other.value


class OpenRouterModelDialog(QDialog):
    """Stays open so that both models can be chosen in one visit."""
    model_chosen = Signal(str, str)  # 'fast' or 'deep', model ID

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr('ai.openrouter.models.title'))
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.resize(820, 560)
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr('ai.openrouter.models.search'))
        self.search.setClearButtonEnabled(True)
        self.ollama_only = QCheckBox(tr('ai.openrouter.models.ollama_only'))
        filters.addWidget(self.search, 1)
        filters.addWidget(self.ollama_only)
        layout.addLayout(filters)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels([tr('ai.openrouter.models.column.' + key)
                                              for key in ('model', 'input', 'output', 'context', 'ollama')])
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in range(1, 5):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.table, 1)
        self.status = QLabel(tr('ai.openrouter.models.loading'))
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        footer = DialogFooter()
        self.choose_buttons = [
            footer.add_button(tr('ai.openrouter.models.use_' + mode), lambda _checked=False, mode=mode: self._choose(mode))
            for mode in ('fast', 'deep')]
        footer.add_button(action('action.close', fallback='Close'), self.reject)
        layout.addWidget(footer)
        self.search.textChanged.connect(self._filter)
        self.ollama_only.toggled.connect(self._filter)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self._update_buttons()
        self._worker = ModelListWorker(self)
        self._worker.finished.connect(self._loaded)
        self._worker.start()

    def _loaded(self):
        worker, self._worker = self._worker, None
        if worker is None:
            return
        worker.wait()
        if worker.error:
            self.status.setText(tr('ai.cli_check.error.' + worker.error))
        else:
            self._fill(worker.models)
        worker.deleteLater()

    def _fill(self, models):
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(models))
        for row, model in enumerate(models):
            size = OLLAMA_SIZES.get(model.id, 0)
            for column, item in enumerate((
                    QTableWidgetItem(model.id), _NumberItem(f'${model.input_price:.2f}', model.input_price),
                    _NumberItem(f'${model.output_price:.2f}', model.output_price),
                    _NumberItem(f'{model.context // 1000:,}K', model.context),
                    _NumberItem(f'{size} GB' if size else '', size))):
                self.table.setItem(row, column, item)
        self.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.table.setSortingEnabled(True)
        self._filter()

    def _filter(self, *_args):
        words, shown = self.search.text().casefold().split(), 0
        for row in range(self.table.rowCount()):
            identifier = self.table.item(row, 0).text().casefold()
            visible = (all(word in identifier for word in words)
                       and (not self.ollama_only.isChecked() or self.table.item(row, 4).value > 0))
            self.table.setRowHidden(row, not visible)
            shown += visible
        if self.table.rowCount():
            self.status.setText(tr('ai.openrouter.models.note', count=shown))
        self._update_buttons()

    def _selected(self):
        rows = self.table.selectionModel().selectedRows()
        return self.table.item(rows[0].row(), 0).text() if rows and not self.table.isRowHidden(rows[0].row()) else ''

    def _update_buttons(self):
        for button in self.choose_buttons:
            button.setEnabled(bool(self._selected()))

    def _choose(self, mode):
        identifier = self._selected()
        if identifier:
            self.model_chosen.emit(mode, identifier)
            self.status.setText(tr('ai.openrouter.models.chosen', mode=mode.title(), model=identifier))

    def done(self, result):
        worker, self._worker = self._worker, None
        if worker is not None:
            worker.request_cancel()
            worker.wait()
        super().done(result)
