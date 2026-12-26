"""Execution-specific monitor dialog; closing it never cancels application SQL."""

from time import perf_counter
from datetime import datetime
from uuid import uuid4

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                            QTabBar, QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout,
                            QAbstractItemView, QSizePolicy, QWidget)

from .icons import DialogFooter, apply_button_icon
from common.ui_panels import panel_header, header_separator, toolbar_group, pill_label
from common.ui_theme import themed_style
from common.ui_fonts import set_font_role
from .monitor_interval import MonitorInterval
from ..services.execution_monitor import ExecutionMonitorWorker
from .i18n import tr, action as ui_action
from .plan_input import LineNumberEditor


def code_view():
    view = LineNumberEditor()
    view.setReadOnly(True)
    view.setCursorWidth(3)
    return view


class ExecutionMonitorDialog(QDialog):
    cancel_requested = pyqtSignal()
    stopped = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('SQL Execution Monitor')
        self.setWindowFlag(Qt.WindowType.WindowMinMaxButtonsHint, True)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.resize(1000, 720)
        self._active = False
        self._target = None
        self._token = None
        self._blockers = []
        self._started = 0
        self._elapsed = 0
        self._previous_execute = None
        self._operation = ''
        self._closing = False
        self._state = 'connecting'
        self._temp_requests = {}
        self._last_refresh = perf_counter()
        self._refresh_pending = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(10, 8, 10, 8)
        top.setSpacing(12)
        self.summary = QLabel()
        self.summary.setProperty('sectionTitle', True)
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        set_font_role(self.summary, 'code')
        top.addWidget(self.summary, 1)
        self.elapsed = QLabel()
        set_font_role(self.elapsed, 'code')
        top.addWidget(self.elapsed)
        self.interval_ring = MonitorInterval()
        self.interval_ring.setFixedSize(32, 32)
        self.auto_refresh = QCheckBox(tr('monitor.auto'))
        self.auto_refresh.setChecked(True)
        self.auto_refresh.toggled.connect(self._auto_changed)
        self.refresh_button = QPushButton('Refresh')
        self.refresh_button.setAutoDefault(False)
        self.refresh_button.clicked.connect(self._refresh_now)
        self.refresh_button.setMinimumHeight(32)
        layout.addLayout(top)
        self.status = pill_label('')
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        set_font_role(self.status, 'code')
        top.addWidget(self.status)
        facts_panel = QWidget()
        facts_layout = QVBoxLayout(facts_panel)
        facts_layout.setContentsMargins(8, 2, 8, 10)
        fields = QGridLayout()
        fields.setSpacing(8)
        self.facts = {}
        for key, label in (('state', 'State'), ('wait', 'Wait'), ('started', 'Query Start'),
                           ('query_id', 'Query ID'), ('updated', 'Updated')):
            value = QLabel('—')
            value.setTextFormat(Qt.TextFormat.PlainText)
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            value.setWordWrap(True)
            set_font_role(value, 'code')
            self.facts[key] = value
            index = len(self.facts) - 1
            fields.addWidget(self._fact_card(label, value), index // 3, index % 3)
        self.blocking = QPushButton()
        self.blocking.clicked.connect(self._show_blockers)
        set_font_role(self.blocking, 'code')
        fields.addWidget(self._fact_card('Blocking PIDs', self.blocking), 1, 2)
        for column in range(3):
            fields.setColumnStretch(column, 1)
        temp_row = panel_header()
        temp_layout = QHBoxLayout(temp_row)
        temp_layout.setContentsMargins(8, 5, 8, 5)
        temp_layout.setSpacing(8)
        self.temp_button = QPushButton(tr('monitor.temp.read'))
        self.temp_button.setEnabled(False)
        self.temp_button.setAutoDefault(False)
        self.temp_button.setMinimumHeight(32)
        apply_button_icon(self.temp_button, 'search')
        self.temp_button.clicked.connect(self._request_temp)
        self.temp_value = QLabel('—')
        self.temp_value.setTextFormat(Qt.TextFormat.PlainText)
        self.temp_value.setWordWrap(True)
        set_font_role(self.temp_value, 'code')
        temp_layout.addWidget(self.temp_value, 1)
        temp_layout.addWidget(header_separator())
        temp_layout.addWidget(self.temp_button)
        facts_layout.addLayout(fields)
        layout.addWidget(facts_panel)
        view_header = panel_header()
        view_actions = QHBoxLayout(view_header)
        view_actions.setContentsMargins(8, 5, 8, 5)
        view_actions.setSpacing(8)
        self._view_tab_bar = QTabBar()
        self._view_tab_bar.setDocumentMode(True)
        self._view_tab_bar.setExpanding(False)
        self._view_tab_bar.setUsesScrollButtons(False)
        self._view_tab_bar.setElideMode(Qt.TextElideMode.ElideNone)
        self._view_tab_bar.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self._view_tab_bar.setFixedHeight(32)
        view_actions.addWidget(self._view_tab_bar)
        view_actions.addStretch()
        view_actions.addWidget(header_separator())
        view_actions.addWidget(toolbar_group(self.interval_ring, self.auto_refresh,
                                             header_separator(), self.refresh_button))
        layout.addWidget(view_header)
        self.tabs = QTabWidget()
        self.plan = code_view()
        self.source = code_view()
        self.final_plan = code_view()
        self.locks = QTableWidget(0, 5)
        self.locks.setHorizontalHeaderLabels(['Lock Type', 'Target', 'Mode', 'Status', 'Wait Start'])
        self.locks.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        set_font_role(self.locks, 'code')
        self.locks.verticalHeader().hide()
        self.tabs.addTab(self.plan, 'Live Plan')
        self.tabs.addTab(self.source, 'SQL')
        self.tabs.addTab(self.locks, 'Locks')
        wait_page = QWidget()
        wait_layout = QVBoxLayout(wait_page)
        wait_layout.setContentsMargins(0, 0, 0, 0)
        wait_layout.setSpacing(0)
        wait_note = QLabel(tr('monitor.wait.note'))
        wait_note.setWordWrap(True)
        wait_note.setContentsMargins(10, 8, 10, 8)
        set_font_role(wait_note, 'secondary')
        themed_style(wait_note, 'color: @secondary@; background: transparent; border: none;')
        wait_layout.addWidget(wait_note)
        self.wait_history = self._history_table(['Observed', 'Operation', 'PID', 'State', 'Wait Type', 'Wait Event', 'Resource', 'Blocking PIDs'])
        wait_layout.addWidget(self.wait_history)
        self.tabs.addTab(wait_page, 'Wait')
        self._wait_page = wait_page
        temp_page = QWidget()
        temp_page_layout = QVBoxLayout(temp_page)
        temp_page_layout.setContentsMargins(0, 0, 0, 0)
        temp_page_layout.setSpacing(0)
        temp_page_layout.addWidget(temp_row)
        temp_note = QLabel(tr('monitor.temp.note'))
        temp_note.setWordWrap(True)
        temp_note.setContentsMargins(10, 8, 10, 8)
        set_font_role(temp_note, 'secondary')
        themed_style(temp_note, 'color: @secondary@; background: transparent; border: none;')
        temp_page_layout.addWidget(temp_note)
        self.temp_history = self._history_table(['Requested', 'Observed', 'Operation', 'PID', 'TEMP (MiB)', 'Files', 'Status'])
        temp_page_layout.addWidget(self.temp_history)
        self.tabs.addTab(temp_page, 'TEMP')
        self._sync_view_tabs()
        self.tabs.tabBar().hide()
        self._view_tab_bar.currentChanged.connect(self.tabs.setCurrentIndex)
        self.tabs.currentChanged.connect(self._view_tab_bar.setCurrentIndex)
        self.tabs.currentChanged.connect(self._configure)
        self.tabs.setProperty('attachedBody', True)
        layout.addWidget(self.tabs, 1)
        footer = DialogFooter()
        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.HLine)
        themed_style(divider, 'background: @border@; border: none; max-height: 1px;')
        layout.addWidget(divider)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        set_font_role(self.note, 'secondary')
        themed_style(self.note, 'color: @secondary@; background: transparent; border: none;')
        footer.add_left_widget(self.note, stretch=1)
        self.cancel_button = footer.add_button(tr('monitor.cancel'), self._cancel)
        footer.add_button(ui_action('action.close'), self.reject)
        layout.addWidget(footer)
        self.worker = ExecutionMonitorWorker(self)
        self.worker.snapshot.connect(self._snapshot)
        self.worker.temp_snapshot.connect(self._temp_snapshot)
        self.worker.refresh_started.connect(self._refresh_started)
        self.worker.finished.connect(self.stopped.emit)
        self.clock = QTimer(self)
        self.clock.setInterval(100)
        self.clock.timeout.connect(self._tick)

    def _sync_view_tabs(self):
        self._view_tab_bar.blockSignals(True)
        try:
            while self._view_tab_bar.count():
                self._view_tab_bar.removeTab(0)
            for index in range(self.tabs.count()):
                self._view_tab_bar.addTab(self.tabs.tabText(index))
            self._view_tab_bar.setCurrentIndex(self.tabs.currentIndex())
        finally:
            self._view_tab_bar.blockSignals(False)

    def begin(self, profile, operation, sql, *, previous_execute=None):
        if previous_execute is None:
            # New executions only prepare the monitor; opening it is opt-in.
            self.hide()
            self.worker.configure(None, enabled=False)
            self.temp_history.setRowCount(0)
            self._temp_requests.clear()
        self._token = str(uuid4())
        self._target = None
        self._active = True
        self._operation = operation
        self._previous_execute = previous_execute
        self._started = perf_counter()
        self._elapsed = 0
        self._state = 'connecting'
        self._last_refresh = perf_counter()
        self._refresh_pending = False
        self.summary.setText(f'{operation} · {profile.name} · PID —')
        self._profile = profile
        self.temp_value.setText('—')
        self._blockers = []
        for value in self.facts.values():
            value.setText('—')
        self.blocking.setText('—')
        self.blocking.setEnabled(False)
        self.source.setPlainText(sql)
        self.plan.setPlainText(tr('monitor.plan.waiting'))
        self.locks.setRowCount(0)
        self._locks_fitted = False
        final_index = self.tabs.indexOf(self.final_plan)
        if final_index >= 0:
            self.tabs.removeTab(final_index)
            self._sync_view_tabs()
        self.tabs.setCurrentIndex(0)
        self.cancel_button.setEnabled(True)
        self.note.setText(tr('monitor.interval'))
        self.set_phase('connecting')
        if not self.worker.isRunning():
            self.worker.start()
        self.clock.start()
        self._configure()

    def session_started(self, identity):
        if not self._active:
            return
        self._target = {**identity, 'profile': self._profile, 'token': self._token}
        self.summary.setText(f'{self._operation} · {self._profile.name} · PID {identity["pid"]}')
        self.set_phase('running')
        self._configure()

    def set_phase(self, phase):
        if self._active and self._state != 'cancelling':
            self._state = phase
            self.status.setText(tr('monitor.state.' + phase))

    def _tick(self):
        seconds = perf_counter() - self._started if self._active else self._elapsed
        text = f'{self._operation} {seconds:.3f} Sec'
        if self._previous_execute is not None:
            text = f'Execute {self._previous_execute:.3f} Sec · ' + text
        self.elapsed.setText(text)
        self.interval_ring.set_state((perf_counter() - self._last_refresh) / 2,
                                     paused=not self._active or not self.auto_refresh.isChecked(),
                                     busy=self._refresh_pending)

    def _configure(self, *_args):
        tab = ('plan' if self.tabs.currentWidget() is self.plan else 'locks'
               if self.tabs.currentWidget() is self.locks else 'wait'
               if self.tabs.currentWidget() is self._wait_page else 'sql')
        self.worker.configure(self._target if self._active else None,
                              enabled=self.isVisible() and not self._closing, tab=tab,
                              auto=self.auto_refresh.isChecked())
        self.temp_button.setEnabled(self._active and self._target is not None and not self._temp_requests)
        self.refresh_button.setEnabled(self._active and self._target is not None and not self._refresh_pending)
        self.auto_refresh.setEnabled(self._active)

    def reopen(self):
        self.show()
        self.raise_()
        self.activateWindow()
        self._configure()

    def done(self, result):
        # Pause and close the observer connection; application SQL continues.
        self.worker.configure(None, enabled=False)
        self.temp_history.setRowCount(0)
        self._temp_requests.clear()
        self.temp_value.setText('—')
        self._refresh_pending = False
        super().done(result)

    def _cancel(self):
        self.set_cancelling()
        self.cancel_requested.emit()

    def set_cancelling(self):
        self._state = 'cancelling'
        self.status.setText(tr('monitor.state.cancelling'))
        self.cancel_button.setEnabled(False)

    def finish(self, execution):
        self._active = False
        self._elapsed = execution.elapsed
        self.clock.stop()
        self._tick()
        self.worker.configure(None, enabled=False)
        self.cancel_button.setEnabled(False)
        self.temp_button.setEnabled(False)
        self.refresh_button.setEnabled(False)
        self.auto_refresh.setEnabled(False)
        self._refresh_pending = False
        self._tick()
        state = 'cancelled' if execution.cancelled else 'error' if execution.error else 'completed'
        self.status.setText(tr('monitor.state.' + state))
        self.note.setText(execution.error or tr('monitor.last_snapshot'))
        if execution.operation == 'Analyze' and execution.plan and not execution.error:
            self.final_plan.setPlainText(execution.plan)
            self.tabs.addTab(self.final_plan, 'Final Plan')
            self._sync_view_tabs()
            self.tabs.setCurrentWidget(self.final_plan)

    def _snapshot(self, data):
        if data['token'] != self._token or not self._active or not self.isVisible():
            return
        self._refresh_pending = False
        self._last_refresh = perf_counter()
        self.refresh_button.setEnabled(self._target is not None)
        if data.get('error'):
            self.note.setText(tr('monitor.read_error'))
            return
        self.note.setText(tr('monitor.interval'))
        session = data.get('session')
        if session is None:
            self.note.setText(tr('monitor.session_gone'))
            return
        self.facts['state'].setText(session['state'] or '—')
        self.facts['wait'].setText(' / '.join(value for value in (session['wait_event_type'], session['wait_event']) if value) or '—')
        self.facts['query_id'].setText(session['query_id'] or '—')
        self.facts['started'].setText(self._time(session['query_start']))
        self.facts['updated'].setText(self._time(data['updated']))
        self._record_wait(data, session)
        self._blockers = data.get('blockers', [])
        pids = session['blocking_pids']
        self.blocking.setText(', '.join(map(str, pids)) if pids else tr('monitor.none'))
        self.blocking.setEnabled(bool(pids))
        if 'plan' in data and data['plan']:
            if self.plan.toPlainText() != data['plan']:
                position = self.plan.verticalScrollBar().value()
                self.plan.setPlainText(data['plan'])
                self.plan.verticalScrollBar().setValue(position)
        elif 'plan_status' in data and not self.plan.toPlainText().startswith('Level '):
            self.plan.setPlainText(tr('monitor.plan.' + data['plan_status']))
        if 'locks' in data:
            self.locks.setRowCount(len(data['locks']))
            for row, lock in enumerate(data['locks']):
                values = [lock['locktype'], lock['target'], lock['mode'],
                          'Granted' if lock['granted'] else 'Waiting', self._time(lock['waitstart'])]
                for column, value in enumerate(values):
                    self.locks.setItem(row, column, QTableWidgetItem(str(value or '—')))
            if not getattr(self, '_locks_fitted', False) and data['locks']:
                self.locks.resizeColumnsToContents()
                self._locks_fitted = True

    @staticmethod
    def _history_table(headers):
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.verticalHeader().hide()
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setAlternatingRowColors(True)
        set_font_role(table, 'code')
        return table

    @staticmethod
    def _fact_card(title, value):
        card = QFrame()
        card.setObjectName('monitorFact')
        themed_style(card, 'QFrame#monitorFact { background: @header@; border: 1px solid @border@; border-radius: 4px; }')
        content = QVBoxLayout(card)
        content.setContentsMargins(10, 7, 10, 8)
        content.setSpacing(4)
        label = QLabel(title)
        set_font_role(label, 'secondary')
        themed_style(label, 'color: @secondary@; background: transparent; border: none;')
        content.addWidget(label)
        content.addWidget(value)
        return card

    def _auto_changed(self, checked):
        self._configure()
        if checked:
            self._refresh_now()
        self._tick()

    def _refresh_now(self):
        if not self._refresh_pending and self.worker.request_refresh():
            self._refresh_pending = True
            self.refresh_button.setEnabled(False)
            self._tick()

    def _refresh_started(self, token):
        if token == self._token and self._active and self.isVisible():
            self._refresh_pending = True
            self.refresh_button.setEnabled(False)
            self._tick()

    @staticmethod
    def _insert_history(table, values, *, tooltip=''):
        table.insertRow(0)
        for column, value in enumerate(values):
            item = QTableWidgetItem(str(value))
            item.setToolTip(tooltip or str(value))
            table.setItem(0, column, item)
        if table.rowCount() == 1:
            table.resizeColumnsToContents()

    def _request_temp(self):
        request_id = str(uuid4())
        if self._active and self._target is not None and self.worker.request_temp(request_id):
            self._temp_requests[request_id] = {'time': datetime.now().astimezone(),
                                               'operation': self._operation, 'pid': self._target['pid']}
            self.temp_button.setEnabled(False)
            self.temp_value.setText(tr('monitor.temp.reading'))

    def _temp_snapshot(self, data):
        request = self._temp_requests.pop(data['request_id'], None)
        if request is None:
            return
        size = '—' if data.get('bytes') is None else f'{data["bytes"] / 1048576:,.3f}'
        observed = data.get('observed_at')
        status = tr('monitor.temp.' + data['status'])
        details = '\n'.join(f'{row["tablespace"]}: {row["name"]} ({row["size"]:,} bytes)'
                            for row in data.get('files', []))
        if data.get('failed'):
            details += '\n' + tr('monitor.temp.failed_spaces') + ': ' + ', '.join(data['failed'])
        self._insert_history(self.temp_history, [self._time(request['time']), self._time(observed),
                             request['operation'], request['pid'], size, len(data.get('files', [])), status],
                             tooltip=tr('monitor.temp.note') + '\n' + details)
        if data['token'] == self._token:
            self.temp_value.setText(f'{size} MiB · {self._time(observed)} · {status}'
                                   if data.get('bytes') is not None else status)
        self.temp_button.setEnabled(self._active and self._target is not None and not self._temp_requests)

    def _record_wait(self, data, session):
        resource = '; '.join(f'{row["locktype"]}: {row["target"]} ({row["mode"]})'
                             for row in data.get('waiting_locks', []))
        event = session.get('wait_event') or tr('monitor.wait.not_observed')
        if not resource:
            resource = tr('monitor.wait.resource_unknown') if session.get('wait_event') else '—'
        self._insert_history(self.wait_history, [self._time(data['updated']), self._operation,
                             session['pid'], session.get('state') or '—',
                             session.get('wait_event_type') or '—', event, resource,
                             ', '.join(map(str, session.get('blocking_pids') or [])) or '—'])
        if self.wait_history.rowCount() > 1000:
            self.wait_history.removeRow(1000)

    @staticmethod
    def _time(value):
        return value.astimezone().strftime('%Y-%m-%d %H:%M:%S') if value else '—'

    def _show_blockers(self):
        dialog = QDialog(self)
        dialog.setWindowTitle('Blocking Sessions')
        dialog.resize(800, 500)
        layout = QVBoxLayout(dialog)
        view = code_view()
        view.setPlainText('\n\n'.join(
            f"PID {row['pid']} · {row['usename']} · {row['state']} · {row['wait_event'] or '—'}\n{row['query']}"
            for row in self._blockers) or tr('monitor.session_gone'))
        layout.addWidget(view)
        footer = DialogFooter()
        footer.add_button(ui_action('action.close'), dialog.accept)
        layout.addWidget(footer)
        dialog.exec()
        dialog.deleteLater()

    def shutdown(self):
        self._closing = True
        self.clock.stop()
        self.worker.stop()
        self.hide()
        return not self.worker.isRunning()
