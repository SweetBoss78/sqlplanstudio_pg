"""Compare the results of the registered before and after SQL, on request only."""

from datetime import datetime
import time

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QLabel, QMessageBox, QTableWidget,
                               QTableWidgetItem, QVBoxLayout)

from common.i18n import msg
from common.ui_theme import theme_color, themed_style
from ..services.auto_tuning.rules import RejectedSQL
from ..services.result_comparison import (COLUMNS, ORDER, ROW_LIMIT, SAME, SHOWN_ROWS, STATEMENT_SECONDS,
                                          ComparisonCancelled, ComparisonSession)
from .i18n import action as ui_action
from .icons import DialogFooter


CELL_LENGTH = 300


def _count(rows):
    return msg('{count}행 이상', count=f'{ROW_LIMIT:,}') if rows.truncated else msg('{count}행', count=f'{len(rows.rows):,}')


def verdict_text(result):
    if result.status == SAME:
        return (msg('앞 {count}행까지 같습니다.', count=f'{ROW_LIMIT:,}') if result.truncated
                else msg('결과가 같습니다.'))
    if result.status == ORDER:
        return msg('데이터는 같고 정렬 순서만 다릅니다. ({row}번째 행부터)', row=f'{result.first_row:,}')
    if result.status == COLUMNS:
        return msg('컬럼 구성이 다릅니다.')
    if not result.certain:
        return msg('앞 {count}행 안에서 다릅니다. 전체 결과가 다른지는 확정할 수 없습니다.', count=f'{ROW_LIMIT:,}')
    return msg('결과가 다릅니다. {row}번째 행에서 처음 달라집니다.', row=f'{result.first_row:,}')


def detail_texts(result):
    """Everything worth knowing besides the verdict; also written into the report. No row values."""
    texts = [msg('개선 전 {before}, 개선 후 {after}, 컬럼 {columns}개', before=_count(result.before),
                 after=_count(result.after), columns=len(result.before.names))]
    if result.status == COLUMNS:
        texts += [msg('개선 전 컬럼: {names}', names=', '.join(result.before.names)),
                  msg('개선 후 컬럼: {names}', names=', '.join(result.after.names))]
    elif result.before.types != result.after.types:
        names = [name for name, *types in zip(result.before.names, result.before.types, result.after.types)
                 if types[0] != types[1]]
        texts.append(msg('자료형이 다른 컬럼: {names}', names=', '.join(names)))
    if result.only_before_count or result.only_after_count:
        texts.append(msg('개선 전에만 있는 행 {before}개, 개선 후에만 있는 행 {after}개',
                         before=f'{result.only_before_count:,}', after=f'{result.only_after_count:,}'))
    if result.status == ORDER:
        texts.append(msg('개선 전 SQL에 ORDER BY가 있습니다. 정렬 값이 같은 행끼리는 순서가 바뀔 수 있으므로 확인하세요.')
                     if result.ordered else msg('개선 전 SQL에 ORDER BY가 없어 행 순서는 정해져 있지 않습니다.'))
    if result.truncated:
        texts.append(msg('결과가 더 있지만 앞 {count}행만 비교했습니다.', count=f'{ROW_LIMIT:,}'))
    if not result.certain:
        texts.append(msg('두 결과가 모두 비교 한도를 넘습니다. 정렬이 없거나 정렬 값이 같은 행이 있으면, 결과가 같아도 앞부분에 다른 행이 올 수 있습니다.'))
    return texts


def _compared_at(moment):
    return msg('비교 시각: {time}', time=(moment or datetime.now()).strftime('%Y-%m-%d %H:%M:%S'))


def report_entries(result, moment=None):
    """Report bullets: the evidence, how it was obtained, and what it covers."""
    texts = [msg('판정: {detail}', detail=verdict_text(result)), *detail_texts(result),
             msg('비교 방법: 같은 시점의 데이터로 두 SQL을 실행해 최대 {count}행까지 값과 순서를 직접 비교', count=f'{ROW_LIMIT:,}'),
             _compared_at(moment),
             msg('비교한 시점의 데이터와 SQL에 적힌 조건값에 대한 확인입니다.')]
    return tuple((' '.join(text.split()), 1) for text in texts)


class ResultComparisonWorker(QThread):
    progressed = Signal(str)

    def __init__(self, profile, before_sql, after_sql, parent=None):
        super().__init__(parent)
        self.session = ComparisonSession(profile, before_sql, after_sql, self.progressed.emit)
        self.result, self.error, self.cancelled = None, '', False

    def cancel(self):
        try:
            self.session.cancel()
        except Exception:
            pass  # The connection has just ended; nothing is left to stop.

    def run(self):
        from psycopg import Error
        from psycopg.errors import QueryCanceled
        try:
            self.result = self.session.run()
        except ComparisonCancelled:
            self.cancelled = True
        except QueryCanceled:
            self.error = msg('SQL이 {seconds}초 안에 끝나지 않아 비교하지 못했습니다.', seconds=STATEMENT_SECONDS)
        except Error as error:
            self.cancelled = self.session._cancelled
            self.error = msg('SQL을 실행할 수 없습니다.') + '\n' + str(error).strip()
        except Exception:
            self.error = msg('결과를 비교하지 못했습니다. DB 접속을 확인하세요.')


class DifferenceTable(QTableWidget):
    """Rows found on one side only, in row order; values differing at the same row number stand out."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.verticalHeader().hide()

    def show_result(self, result):
        names = result.before.names
        self.setColumnCount(len(names) + 2)
        self.setHorizontalHeaderLabels([msg('구분'), msg('행 번호'), *names])
        sides = (dict(result.only_before), dict(result.only_after))
        rows = sorted((number, side) for side in (0, 1) for number in sides[side])
        self.setRowCount(len(rows))
        for line, (number, side) in enumerate(rows):
            values, other = sides[side][number], sides[1 - side].get(number)
            tone = 'after' if side else 'before'
            head = (msg('개선 후에만') if side else msg('개선 전에만'), f'{number:,}')
            for column, text in enumerate((*head, *values)):
                shown = 'NULL' if text is None else text
                item = QTableWidgetItem(shown if len(shown) <= CELL_LENGTH else shown[:CELL_LENGTH] + '…')
                if column == 0 or column > 1 and other is not None and other[column - 2] != text:
                    item.setBackground(QColor(theme_color(tone + '_bg')))
                    item.setForeground(QColor(theme_color(tone + '_fg')))
                self.setItem(line, column, item)
        self.resizeColumnsToContents()
        for column in range(self.columnCount()):
            self.setColumnWidth(column, min(self.columnWidth(column), 320))


class ResultComparisonDialog(QDialog):
    def __init__(self, profile, before_sql, after_sql, parent=None):
        super().__init__(parent)
        self.setWindowTitle(msg('결과 비교'))
        self.resize(980, 560)
        self._arguments = profile, before_sql, after_sql
        self._worker, self._close_pending, self._started, self._stage = None, False, 0., ''
        self.result = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 10)
        layout.setSpacing(10)
        self.note = QLabel(msg('개선 전 SQL과 개선 후 SQL을 [{name}]에서 한 번씩 실행해 결과를 비교합니다.\n'
                               'SQL이 느리면 시간이 걸릴 수 있습니다. 최대 {count}행까지 비교하며, 데이터를 바꾸지 않습니다.',
                               name=profile.name, count=f'{ROW_LIMIT:,}'))
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.verdict = QLabel()
        self.verdict.setTextFormat(Qt.TextFormat.PlainText)
        self.verdict.setWordWrap(True)
        self.verdict.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        themed_style(self.verdict, 'color: @text@; font-weight: 700; font-size: 14pt;')
        layout.addWidget(self.verdict)
        self.details = QLabel()
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        self.details.setWordWrap(True)
        self.details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.details)
        self.table = DifferenceTable()
        self.table.hide()
        layout.addWidget(self.table, 1)
        layout.addStretch()
        footer = DialogFooter()
        self.start_button = footer.add_button(msg('비교 시작'), self._start, default=True)
        self.stop_button = footer.add_button(msg('중지'), self._stop)
        self.close_button = footer.add_button(ui_action('action.close'), self.reject)
        self.stop_button.setEnabled(False)
        layout.addWidget(footer)
        self._clock = QTimer(self)
        self._clock.setInterval(500)
        self._clock.timeout.connect(self._show_progress)

    def _start(self):
        if self._worker is not None:
            return
        try:
            worker = ResultComparisonWorker(*self._arguments, self)
        except RejectedSQL as error:
            self.verdict.setText(msg('비교할 수 없는 SQL입니다.'))
            self.details.setText(msg('바로 실행할 수 있는 SELECT 문 하나만 비교할 수 있습니다. 바인드 변수는 값으로 바꾸세요.') + f'\n{error}')
            return
        self._worker, self.result, self._started, self._stage = worker, None, time.monotonic(), 'connect'
        self.table.hide()
        self.details.clear()
        worker.progressed.connect(self._set_stage)
        worker.finished.connect(self._finished)
        self.start_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self._show_progress()
        self._clock.start()
        worker.start()

    def _set_stage(self, name):
        self._stage = name
        self._show_progress()

    def _show_progress(self):
        if self._worker is None:
            return
        text = {'connect': msg('DB에 접속하고 있습니다.'), 'before': msg('개선 전 SQL을 실행하고 있습니다.'),
                'after': msg('개선 후 SQL을 실행하고 있습니다.'), 'compare': msg('결과를 비교하고 있습니다.'),
                'stop': msg('중지하고 있습니다.')}[self._stage]
        self.verdict.setText(f'{text} ({msg("{seconds}초", seconds=int(time.monotonic() - self._started))})')

    def _stop(self):
        if self._worker is not None:
            self.stop_button.setEnabled(False)
            self._worker.cancel()
            self._worker.progressed.disconnect(self._set_stage)
            self._set_stage('stop')

    def _finished(self):
        worker, self._worker = self._worker, None
        self._clock.stop()
        worker.deleteLater()
        self.start_button.setEnabled(True)
        self.start_button.setText(msg('다시 비교'))
        self.stop_button.setEnabled(False)
        if self._close_pending:
            super().reject()
        elif worker.cancelled:
            self.verdict.setText(msg('비교를 중지했습니다.'))
        elif worker.result is None:
            self.verdict.setText(msg('비교하지 못했습니다.'))
            self.details.setText(worker.error)
        else:
            self._show_result(worker.result)

    def _show_result(self, result):
        self.result = result
        self.verdict.setText(verdict_text(result))
        lines = detail_texts(result)
        if result.only_before or result.only_after:
            self.table.show_result(result)
            self.table.show()
            if max(result.only_before_count, result.only_after_count) > SHOWN_ROWS:
                lines.append(msg('다른 행은 개선 전과 개선 후를 각각 {count}개까지 보여 줍니다.', count=SHOWN_ROWS))
        lines.append(msg('판정과 건수만 튜닝 결과서에 들어갑니다. 실제 데이터는 넣지 않습니다.'))
        self.details.setText('\n'.join(lines))

    def shutdown(self):
        """The application is closing."""
        self._close_pending = True
        self.reject()

    def reject(self):
        if self._worker is None:
            super().reject()
        else:
            self._close_pending = True
            self._stop()


def open_result_comparison(window):
    if window._closing or window._result_comparison_dialog is not None:
        return
    page = window.result_page
    before, after = page.before.sql_editor.toPlainText(), page.after.sql_editor.toPlainText()
    if not before.strip() or not after.strip():
        QMessageBox.information(window, msg('결과 비교'), msg('개선 전 SQL과 개선 후 SQL을 먼저 등록하세요.'))
        return
    if window.selected_connection is None:
        QMessageBox.information(window, msg('결과 비교'), msg('결과 비교에 사용할 DB 접속 프로필을 먼저 선택하세요.'))
        return
    dialog = ResultComparisonDialog(window.selected_connection, before, after, window)
    window._result_comparison_dialog = dialog
    window._update_execution_controls()
    try:
        dialog.exec()
        if dialog.result is not None:
            page.set_result_check(report_entries(dialog.result))
    finally:
        window._result_comparison_dialog = None
        dialog.deleteLater()
        window._update_execution_controls()
    if window._closing:
        window.close()
