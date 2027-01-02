"""별도 이벤트 루프에서 실행계획 조회 및 PostgreSQL 취소 요청 처리."""

from .i18n import tr, action as ui_action

import asyncio
from datetime import datetime
from threading import Event, Lock
from time import perf_counter

from PySide6.QtCore import QThread, Signal

from common.db_explain import fetch_explain
from common.db_query import RESULT_ROW_LIMIT, fetch_query
from common.db_profiles import PostgreSQLProfile
from ..services.execution_log import append_execution_log
from ..services.sql_error_location import locate_error


def sql_value_error(error: ValueError, sql: str) -> tuple[str, int | None]:
    """The message and 1-based position of an error found before sending the SQL."""
    from common.sql_parser import ParseError
    cause = error.__cause__
    if not isinstance(cause, ParseError):
        return str(error), None
    message = str(cause).removesuffix(f', at index {cause.position}')
    if cause.position is not None:
        position = cause.position + 1
    else:
        position = len(sql) + 1 if message.endswith('at end of input') else None
    return tr('ui.explain_worker.sql_error_aa014ff1', p0='42601', p1=message), position


def log_position(sql: str, position: int | None) -> str:
    """Error position for the log, by line of the SQL logged above it."""
    location = locate_error(sql, len(sql), sql, position)
    if location is None:
        return ''
    return (f'\nPosition: {position} (line {location.line}, character {location.column})'
            f'\n{location.line} | {location.line_text.strip()[:300]}')


class ExplainWorker(QThread):
    session_started = Signal(object)
    phase_changed = Signal(str)
    def __init__(self, profile: PostgreSQLProfile, sql: str, parent=None, *, query: bool = False,
                 operation: str | None = None, row_limit: int = RESULT_ROW_LIMIT,
                 index_profile=None, explain_settings=None, execution_options=None) -> None:
        super().__init__(parent)
        self._profile = profile
        self.sql = sql
        self.explain_settings = explain_settings
        from common.sql_execution_options import normalize_options
        self.execution_options = normalize_options(execution_options)
        self.execution_context = None
        self.index_profile = index_profile
        self.plan = ""
        self.query = query
        self.row_limit = row_limit
        self.operation = operation or ('Execute' if query else 'Plan')
        self.log_error = ''
        self.result = None
        self.error = ""
        self.error_position: int | None = None  # 1-based character in self.sql
        self.cancelled = False
        self.elapsed = 0.0
        self._cancel_requested = Event()
        self._lock = Lock()
        self._loop = None
        self._task = None

    def cancel(self) -> None:
        with self._lock:
            if self._cancel_requested.is_set():
                return
            self._cancel_requested.set()
            if self._loop is not None and self._task is not None:
                self._loop.call_soon_threadsafe(self._task.cancel)

    def run(self) -> None:
        started_at = datetime.now().astimezone()
        started = perf_counter()
        # Windows에서도 psycopg가 지원하는 SelectorEventLoop를 사용한다.
        loop = asyncio.SelectorEventLoop()
        asyncio.set_event_loop(loop)
        callbacks = dict(on_session=self.session_started.emit, on_phase=self.phase_changed.emit,
                         execution_options=self.execution_options,
                         on_execution_context=lambda context:setattr(self, 'execution_context', context))
        task = loop.create_task(fetch_query(self._profile, self.sql, row_limit=self.row_limit, **callbacks)
                                if self.query else fetch_explain(self._profile, self.sql,
                                    generic_plan=self.operation=='Generic Plan',
                                    explain_settings=self.explain_settings,
                                    on_statement=lambda sql:setattr(self, 'sql', sql), **callbacks))
        with self._lock:
            self._loop, self._task = loop, task
            if self._cancel_requested.is_set():
                task.cancel()
        try:
            result = loop.run_until_complete(task)
            if self.query:
                self.result = result
            else:
                self.plan = result
        except asyncio.CancelledError:
            self.cancelled = True
        except ImportError:
            self.error = tr('ui.explain_worker.postgresql_driver_not_found_install_psycopg_bina_6e1e9cb9')
        except ValueError as error:
            self.error, self.error_position = sql_value_error(error, self.sql)
        except Exception as error:
            # 접속 오류 원문에는 인증정보가 포함될 수 있다.
            state = getattr(error, "sqlstate", None)
            if state == "57014":
                self.cancelled = True
            elif state == "25006":
                self.error = tr('ui.explain_worker.sql_that_modifies_data_cannot_be_executed_throug_a8303280')
            elif state == '08P01':
                self.error = tr('execution.unbound_parameters')
            elif state and not state.startswith(("08", "28")):
                diagnostic = getattr(error, "diag", None)
                primary = getattr(diagnostic, "message_primary", None)
                self.error = tr('ui.explain_worker.sql_error_aa014ff1', p0=state, p1=primary or tr('ui.explain_worker.check_the_sql_and_db_settings_79569e71'))
                for label, attribute in (
                    ('Detail', 'message_detail'),
                    ('Hint', 'message_hint'),
                ):
                    value = getattr(diagnostic, attribute, None)
                    if value:
                        self.error += f'\n{label}: {value}'
                position = getattr(diagnostic, 'statement_position', None)
                self.error_position = int(position) if position else None
            else:
                self.error = tr('ui.explain_worker.execution_failed_check_the_db_connection_server__1402fbd9')
        finally:
            with self._lock:
                self._loop = self._task = None
            loop.run_until_complete(loop.shutdown_asyncgens())
            loop.close()
            asyncio.set_event_loop(None)
            self.elapsed = perf_counter() - started
            try:
                append_execution_log(
                    started_at=started_at, finished_at=datetime.now().astimezone(),
                    profile=self._profile, operation=self.operation, sql=self.sql,
                    elapsed=self.elapsed, plan=self.plan if not self.query else '',
                    error=self.error + log_position(self.sql, self.error_position),
                    cancelled=self.cancelled,
                    execution_context=self.execution_context,
                )
            except (OSError, UnicodeError):
                # A local logging failure must not alter the SQL execution result.
                self.log_error = 'Could not save the local SQL execution log.'
            finally:
                self._profile = None
