"""분석 서비스만 실행하며 위젯을 접근하지 않는 작업 스레드."""

from .i18n import tr, action as ui_action

from PyQt6.QtCore import QThread, pyqtSignal

from ..models import AnalysisError, AnalysisInput
from ..services import analyze_plan


class AnalysisWorker(QThread):
    succeeded = pyqtSignal(int, object)
    failed = pyqtSignal(int, str)
    coverage_progress = pyqtSignal(int, int)

    def __init__(self, request_id: int, source: AnalysisInput, parent=None, *, index_profile=None) -> None:
        super().__init__(parent)
        self.request_id = request_id
        self.source = source
        self.index_profile = index_profile

    def run(self) -> None:
        try:
            result = analyze_plan(self.source)
            if self.index_profile is not None:
                from ..services.index_scan_check import check_index_scans
                result = check_index_scans(result, self.index_profile, progress=self.coverage_progress.emit)
        except AnalysisError as error:
            location = tr('ui.workers.source_line_9b037705', p0=error.line_number) if error.line_number is not None else ""
            self.failed.emit(self.request_id, f"{error.message}{location}")
        except Exception:
            self.failed.emit(self.request_id, tr('ui.workers.an_unexpected_analysis_error_occurred_check_the__fcfb0c3c'))
        else:
            self.succeeded.emit(self.request_id, result)
