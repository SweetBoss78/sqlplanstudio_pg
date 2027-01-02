"""Application-modal, worker-bound feedback for index metadata collection."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QLabel, QProgressBar, QVBoxLayout

from .i18n import tr


class IndexCoverageProgress(QDialog):
    def __init__(self, worker, parent):
        super().__init__(parent)
        self._finished = False
        self.setWindowTitle('Index Coverage')
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 18)
        layout.setSpacing(12)
        self.message = QLabel(tr('plan.index_coverage.loading'))
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        layout.addWidget(self.progress)
        self.setMinimumWidth(380)
        worker.coverage_progress.connect(self.update_progress)
        worker.finished.connect(self.complete)
        self.adjustSize()
        self.move(parent.frameGeometry().center() - self.rect().center())

    def update_progress(self, current, total):
        self.message.setText(tr('plan.index_coverage.loading') + f' ({current}/{total})')
        self.progress.setRange(0, total)
        self.progress.setValue(current)

    def complete(self):
        self._finished = True
        self.accept()
        self.deleteLater()

    def reject(self):
        if self._finished:
            super().reject()

    def closeEvent(self, event):
        if self._finished:
            event.accept()
        else:
            event.ignore()


def show_index_coverage_progress(worker, parent):
    if worker.index_profile is None:
        return
    dialog = IndexCoverageProgress(worker, parent)
    worker._index_coverage_progress = dialog
    dialog.show()
