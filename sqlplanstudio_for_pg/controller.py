"""GUI 스레드에서 분석 상태와 최신 요청을 관리한다."""

from enum import StrEnum

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot

from .models import AnalysisInput, AnalysisResult
from .ui.workers import AnalysisWorker


class AnalysisState(StrEnum):
    IDLE = "idle"
    RUNNING = "running"
    SUCCESS = "success"
    ERROR = "error"
    CLOSING = "closing"


class AnalysisController(QObject):
    changed = pyqtSignal()
    shutdown_ready = pyqtSignal()
    worker_started = pyqtSignal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.state = AnalysisState.IDLE
        self.result: AnalysisResult | None = None
        self.error: str | None = None
        self.request_id = 0
        self._worker: AnalysisWorker | None = None
        self._pending: tuple[int, AnalysisInput, object] | None = None
        self._closing = False

    def invalidate(self) -> None:
        """입력 변경/초기화 시 이전 요청과 대기 중 요청을 무효화한다."""
        if self._closing:
            return
        self.request_id += 1
        self._pending = None
        self.result, self.error = None, None
        self.state = AnalysisState.IDLE
        self.changed.emit()

    def submit(self, source: AnalysisInput, *, index_profile=None) -> None:
        if self._closing:
            return
        self.request_id += 1
        self.result, self.error = None, None
        self.state = AnalysisState.RUNNING
        # 실행 중 하나 + 최신 대기 요청 하나로 스레드/메모리 증식을 제한한다.
        self._pending = (self.request_id, source, index_profile)
        self.changed.emit()
        if self._worker is None:
            self._start_pending()

    def _start_pending(self) -> None:
        if self._pending is None or self._closing:
            return
        request_id, source, index_profile = self._pending
        self._pending = None
        self._worker = AnalysisWorker(request_id, source, self, index_profile=index_profile)
        self._worker.succeeded.connect(self._on_success)
        self._worker.failed.connect(self._on_failure)
        self._worker.finished.connect(self._on_finished)
        self.worker_started.emit(self._worker)
        self._worker.start()

    @pyqtSlot(int, object)
    def _on_success(self, request_id: int, result: AnalysisResult) -> None:
        if self._closing or request_id != self.request_id:
            return
        self.result = result
        self.state = AnalysisState.SUCCESS
        self.changed.emit()

    @pyqtSlot(int, str)
    def _on_failure(self, request_id: int, message: str) -> None:
        if self._closing or request_id != self.request_id:
            return
        self.error = message
        self.state = AnalysisState.ERROR
        self.changed.emit()

    @pyqtSlot()
    def _on_finished(self) -> None:
        worker = self._worker
        self._worker = None
        if worker is not None:
            # finished 이후 스레드의 마지막 정리까지 완료한 뒤 참조를 해제한다.
            worker.wait()
            worker.deleteLater()
        if self._closing:
            self.shutdown_ready.emit()
        else:
            self._start_pending()

    def begin_shutdown(self) -> bool:
        """즉시 종료 가능 여부. 실행 중이면 finished 후 shutdown_ready를 보낸다."""
        self._closing = True
        self.request_id += 1
        self._pending = None
        self.state = AnalysisState.CLOSING
        self.changed.emit()
        return self._worker is None
