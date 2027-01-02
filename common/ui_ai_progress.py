"""Application-modal activity indicator shared by all AI tasks."""

from common.i18n import tr, action as ui_action

from PySide6.QtCore import QElapsedTimer, QThread, QTimer, Qt
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget
from .ui_theme import themed_style


class AIProgressDialog(QDialog):
    def __init__(self, description: str, model: str = "", parent=None, *, cancel_callback=None,
                 activity_title: str = ""):
        super().__init__(parent)
        self._finished = False
        self._cancelling = False
        self._cancel_callback = cancel_callback
        self._activity_title = activity_title or tr('common.ai_progress.ai_working_49a7da97')
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setWindowTitle(self._activity_title)
        self.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setFixedWidth(460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        self.title = QLabel(self._activity_title)
        font = self.title.font()
        font.setBold(True)
        font.setPointSize(font.pointSize() + 2)
        self.title.setFont(font)
        layout.addWidget(self.title)
        detail = QLabel(description)
        detail.setTextFormat(Qt.TextFormat.PlainText)
        detail.setWordWrap(True)
        self.detail = detail
        layout.addWidget(detail)
        if model:
            model_label = QLabel(tr('common.ai_progress.model_c5576bf0', fallback='Model: {p0}', p0=model))
            model_label.setTextFormat(Qt.TextFormat.PlainText)
            model_label.setWordWrap(True)
            layout.addWidget(model_label)
        progress = QProgressBar()
        progress.setRange(0, 0)
        progress.setTextVisible(False)
        progress.setFixedHeight(8)
        progress.setStyleSheet(
            "QProgressBar { border: none; border-radius: 4px; background: #e8eef6; }"
            "QProgressBar::chunk { background: #4b7cff; border-radius: 4px; }"
        )
        themed_style(progress, 'QProgressBar { border: none; border-radius: 4px; background: @header@; } QProgressBar::chunk { background: @accent@; border-radius: 4px; }')
        layout.addWidget(progress)
        self.elapsed_label = QLabel()
        layout.addWidget(self.elapsed_label)
        note = QLabel(tr('common.ai_progress.please_wait_until_the_task_completes_adc4f564', fallback='작업이 완료될 때까지 다른 작업을 할 수 없습니다.'))
        note.setWordWrap(True)
        layout.addWidget(note)
        if cancel_callback is not None:
            self.cancel_button = QPushButton(ui_action('action.cancel', fallback='Cancel'))
            self.cancel_button.clicked.connect(self.request_cancel)
            layout.addWidget(self.cancel_button)
        self._elapsed = QElapsedTimer()
        self._elapsed.start()
        self._frame = 0
        self._timer = QTimer(self)
        self._timer.setInterval(300)
        self._timer.timeout.connect(self._tick)
        self._tick()
        self._timer.start()

    def _tick(self):
        self._frame = (self._frame + 1) % 4
        self.title.setText((tr('common.ai_progress.cancelling_ai_task_8f21f549', fallback='AI 취소·정리 중') if self._cancelling else self._activity_title) + "." * self._frame)
        seconds = self._elapsed.elapsed() // 1000
        self.elapsed_label.setText(tr('common.ai_progress.in_progress_elapsed_b0144cfe', fallback='진행 중 · 경과 시간 {p0:02d}:{p1:02d}', p0=seconds // 60, p1=seconds % 60))

    def request_cancel(self):
        if self._finished or self._cancelling or self._cancel_callback is None:
            return
        self._cancelling = True
        self.cancel_button.setEnabled(False)
        self._cancel_callback()
        self._tick()

    def set_description(self, description: str):
        if not self._finished:
            self.detail.setText(description)

    def finish(self):
        if self._finished:
            return
        self._finished = True
        self._timer.stop()
        super().done(QDialog.DialogCode.Accepted)
        self.deleteLater()

    def done(self, result):
        if self._finished:
            super().done(result)

    def reject(self):
        if self._finished:
            super().reject()

    def accept(self):
        if self._finished:
            super().accept()

    def closeEvent(self, event):
        if self._finished:
            event.accept()
        else:
            event.ignore()


def show_ai_progress(worker: QThread, description: str, *, model: str = "", parent: QWidget | None = None,
                     cancel_callback=None, activity_title: str = ""):
    """Call before connecting result handlers and before starting the worker."""
    from .ui_ai_worker import AIRequestWorker
    if cancel_callback is None and isinstance(worker, AIRequestWorker):
        cancel_callback = worker.request_cancel
    owner = parent or QApplication.activeWindow()
    dialog = AIProgressDialog(description, model, owner, cancel_callback=cancel_callback,
                              activity_title=activity_title)
    # Keep a Python reference until the worker is disposed of by its owner.
    worker._ai_progress_dialog = dialog
    worker.finished.connect(dialog.finish)
    dialog.adjustSize()
    if owner is not None:
        dialog.move(owner.window().frameGeometry().center() - dialog.rect().center())
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
    return dialog
