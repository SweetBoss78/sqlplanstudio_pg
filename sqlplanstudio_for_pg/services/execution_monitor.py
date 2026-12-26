"""One independent read-only monitoring connection for an execution chain."""

import asyncio
from datetime import datetime
from threading import Event, Lock
from time import monotonic

from PyQt6.QtCore import QThread, pyqtSignal
from .execution_temp import observe_temp


SESSION_SQL = """SELECT pid, backend_start, state, wait_event_type, wait_event,
       query_start, query_id::text, pg_blocking_pids(pid) AS blocking_pids
FROM pg_catalog.pg_stat_activity WHERE pid = %s AND backend_start = %s
"""


class ExecutionMonitorWorker(QThread):
    snapshot = pyqtSignal(object)
    temp_snapshot = pyqtSignal(object)
    refresh_started = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._stop = Event()
        self._lock = Lock()
        self._target = None
        self._enabled = False
        self._tab = 'plan'
        self._temp_request = None
        self._refresh_request = None
        self._auto = True

    def configure(self, target=None, *, enabled=True, tab='plan', auto=True):
        with self._lock:
            self._target, self._enabled, self._tab = target, enabled, tab
            self._auto = auto

    def request_refresh(self):
        with self._lock:
            if self._target and self._enabled:
                self._refresh_request = self._target['token']
                return True
            return False

    def stop(self):
        self._stop.set()

    def request_temp(self, request_id):
        with self._lock:
            if not self._target or not self._enabled or self._temp_request is not None:
                return False
            self._temp_request = {'token': self._target['token'], 'request_id': request_id}
            return True

    def run(self):
        loop = asyncio.SelectorEventLoop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._collect())
            loop.run_until_complete(loop.shutdown_asyncgens())
        finally:
            loop.close()
            asyncio.set_event_loop(None)

    async def _collect(self):
        import psycopg
        from psycopg.rows import dict_row
        connection, active = None, None
        plan_at = 0
        plan_view = None
        next_refresh = 0
        try:
            while not self._stop.is_set():
                with self._lock:
                    target, enabled, tab = self._target, self._enabled, self._tab
                    auto = self._auto
                    temp_request, self._temp_request = self._temp_request, None
                    refresh_request, self._refresh_request = self._refresh_request, None
                if temp_request and (not enabled or not target or temp_request['token'] != target['token']):
                    self.temp_snapshot.emit({**temp_request, 'status': 'ended', 'bytes': None, 'files': []})
                    temp_request = None
                if not enabled or not target:
                    if connection is not None:
                        await connection.close()
                        connection = None
                    active = None
                    await asyncio.sleep(.2)
                    continue
                token = target['token']
                poll = refresh_request == token or (auto and (active != token or monotonic() >= next_refresh))
                if not poll and not temp_request:
                    await asyncio.sleep(.1)
                    continue
                if poll:
                    self.refresh_started.emit(token)
                try:
                    if active != token:
                        if connection is not None:
                            await connection.close()
                        connection = None
                        active, plan_view, plan_at = token, None, 0
                    if connection is None:
                        async with asyncio.timeout(6):
                            connection = await psycopg.AsyncConnection.connect(
                                **target['profile'].connection_parameters(), autocommit=True,
                                connect_timeout=5, row_factory=dict_row,
                                application_name='SQLPlanStudio Monitor',
                                options='-c default_transaction_read_only=on -c statement_timeout=2000')
                    data = {'token': token, 'updated': datetime.now().astimezone(), 'tab': tab}
                    async with connection.cursor() as cursor:
                        if temp_request:
                            result = await observe_temp(cursor, target)
                            self.temp_snapshot.emit({**temp_request, **result})
                            temp_request = None
                        if not poll:
                            continue
                        await cursor.execute(SESSION_SQL, (target['pid'], target['backend_start']))
                        session = await cursor.fetchone()
                        data['session'] = session
                        if session is not None:
                            blockers = session['blocking_pids']
                            await cursor.execute('SELECT pid, usename, state, wait_event, query '
                                                 'FROM pg_catalog.pg_stat_activity WHERE pid = ANY(%s)', (blockers,))
                            data['blockers'] = await cursor.fetchall()
                            if tab == 'wait' and session['wait_event_type'] == 'Lock':
                                await cursor.execute("""SELECT locktype,
                                    COALESCE(relation::regclass::text, transactionid::text,
                                             virtualxid::text, locktype) AS target, mode
                                    FROM pg_catalog.pg_locks WHERE pid=%s AND NOT granted""", (target['pid'],))
                                data['waiting_locks'] = await cursor.fetchall()
                            if tab == 'locks':
                                await cursor.execute("""SELECT locktype, relation::regclass::text AS target,
                                    mode, granted, waitstart FROM pg_catalog.pg_locks
                                    WHERE pid=%s ORDER BY granted, locktype, mode""", (target['pid'],))
                                data['locks'] = await cursor.fetchall()
                            if tab == 'plan' and (refresh_request == token or monotonic() - plan_at >= 2):
                                plan_at = monotonic()
                                if plan_view is None:
                                    await cursor.execute("""SELECT n.nspname, c.relname
                                        FROM pg_catalog.pg_extension e
                                        JOIN pg_catalog.pg_depend d ON d.refobjid=e.oid
                                            AND d.refclassid='pg_catalog.pg_extension'::regclass
                                            AND d.classid='pg_catalog.pg_class'::regclass AND d.deptype='e'
                                        JOIN pg_catalog.pg_class c ON c.oid=d.objid
                                        JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                                        WHERE e.extname='pg_show_plans' AND c.relname='pg_show_plans'""")
                                    found = await cursor.fetchone()
                                    plan_view = (found['nspname'], found['relname']) if found else False
                                if plan_view:
                                    try:
                                        await cursor.execute(psycopg.sql.SQL('SELECT level, plan FROM {} WHERE pid=%s ORDER BY level').format(
                                            psycopg.sql.Identifier(*plan_view)), (target['pid'],))
                                        plans = await cursor.fetchall()
                                        # Check identity again after collecting the live plan.
                                        await cursor.execute(SESSION_SQL, (target['pid'], target['backend_start']))
                                        verified = await cursor.fetchone()
                                        if verified is not None:
                                            data['plan'] = '\n\n'.join(f"Level {row['level']}\n{row['plan']}" for row in plans)
                                            data['plan_status'] = 'ready' if plans else 'no_plan'
                                    except psycopg.Error:
                                        data['plan_status'] = 'unavailable'
                                else:
                                    data['plan_status'] = 'not_installed'
                    data['updated'] = datetime.now().astimezone()
                    self.snapshot.emit(data)
                except Exception:
                    if temp_request:
                        self.temp_snapshot.emit({**temp_request, 'status': 'error', 'bytes': None, 'files': []})
                    if poll:
                        self.snapshot.emit({'token': token, 'error': True})
                    if connection is not None:
                        await connection.close()
                        connection = None
                # One request at a time; TEMP is only read on explicit requests.
                if poll:
                    next_refresh = monotonic() + 2
                await asyncio.sleep(.1)
        finally:
            if connection is not None:
                await connection.close()
