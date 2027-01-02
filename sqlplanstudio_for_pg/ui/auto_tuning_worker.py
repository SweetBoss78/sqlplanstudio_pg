"""Runs one automatic tuning in the background and reports its progress."""

from copy import copy

from PySide6.QtCore import Signal

from common.cli_process import CLIProcessError
from common.ui_ai_worker import AIRequestWorker
from ..services.auto_tuning.history_log import FINAL, ORIGINAL, append_history
from ..services.auto_tuning.rules import RejectedSQL
from ..services.auto_tuning.runner import tune_sql
from ..services.auto_tuning.session import BaselineError
from ..services.report_location import past_report_folder
from common.i18n import msg
from .i18n import tr


def ai_error_text(code):
    if code == 'timeout':
        return msg('AI가 전체 제한 시간 안에 끝내지 못했습니다.')
    return tr('ai.cli_check.error.' + code)


class AutoTuningWorker(AIRequestWorker):
    progressed = Signal(str, object)

    def __init__(self, ai_profile, db_profile, sql, settings, request, parent=None):
        super().__init__(parent)
        self.ai_profile, self.db_profile, self.sql = ai_profile, db_profile, sql
        self.settings, self.request = settings, request
        self.result, self.error = None, ''
        self._session = None

    def _session_ready(self, session):
        self._session = session
        if self._cancel.is_set():
            session.cancel()

    def _report_event(self, name, value):
        if name == 'baseline_done':
            append_history(self.db_profile, self.sql, value, ORIGINAL)
        # Attempts and steps keep changing in this thread: hand copies to the window.
        self.progressed.emit(name, copy(value))

    def request_cancel(self):
        super().request_cancel()
        if self._session is not None:
            try:
                self._session.cancel()
            except Exception:
                pass  # The connection has just ended; nothing is left to stop.

    def run(self):
        settings = self.settings
        try:
            self.result = tune_sql(
                self.ai_profile, self.db_profile, self.sql, rules=settings.rules, limits=settings.limits,
                request=self.request, deep=settings.deep, past_folder=past_report_folder(settings), cancellation=self._cancel,
                on_event=self._report_event, on_session=self._session_ready)
            if self.result.best is not None:
                append_history(self.db_profile, self.result.best.sql, self.result.best.measurement, FINAL)
        except CLIProcessError as error:
            self.error = ai_error_text(str(error))
        except (BaselineError, RejectedSQL) as error:
            self.error = msg('SQL을 실행할 수 없습니다.') + '\n' + str(error)
        except Exception:
            self.error = msg('AI SQL 튜닝에 실패했습니다. DB 접속과 AI 프로필을 확인하세요.')
        finally:
            self.finish_request()
            self._session = self.ai_profile = self.db_profile = None
