"""Progress window for what the application does itself before the AI starts."""

from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QGridLayout, QLabel, QProgressBar, QVBoxLayout

from common.i18n import msg
from common.ui_theme import theme_color, themed_style
from .auto_tuning_view import buffers_text, time_text
from .icons import DialogFooter


class PreparationDialog(QDialog):
    """Shows the preparation steps; closing it means asking the tuning window to stop."""

    def __init__(self, statement_seconds, stop, parent, *, past_reports=False):
        super().__init__(parent)
        self.setWindowTitle(msg('AI SQL 튜닝') + ' - ' + msg('자료 준비'))
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setObjectName('tuningPreparation')
        themed_style(self, 'QDialog#tuningPreparation { background: @app@; }')
        self.setMinimumWidth(520)
        self._stop, self._current = stop, 0
        column = QVBoxLayout(self)
        column.setSpacing(12)
        note = QLabel(msg('AI에 보내기 전에 프로그램이 SQL을 실행해 자료를 준비합니다.\nSQL 1회 실행은 최대 {seconds}초까지 걸릴 수 있습니다.',
                          seconds=f'{statement_seconds:g}'))
        note.setWordWrap(True)
        column.addWidget(note)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)
        self._rows = []
        steps = [msg('DB 접속'), msg('개선 전 SQL 실행과 실행계획 측정'), msg('테이블과 인덱스 정보 읽기'), msg('AI에 보낼 자료 만들기')]
        if past_reports:
            steps.insert(3, msg('기존 튜닝 결과서 찾기'))
        for number, title in enumerate(steps):
            mark, detail = QLabel(), QLabel()
            mark.setTextFormat(Qt.TextFormat.RichText)
            detail.setAlignment(Qt.AlignmentFlag.AlignRight)
            for place, widget in enumerate((mark, QLabel(title), detail)):
                grid.addWidget(widget, number, place)
            self._rows.append((mark, detail))
        column.addLayout(grid)
        bar = QProgressBar()
        bar.setRange(0, 0)
        bar.setTextVisible(False)
        bar.setFixedHeight(6)
        column.addWidget(bar)
        footer = DialogFooter()
        self.status = QLabel()
        footer.add_left_widget(self.status, stretch=1)
        self.stop_button = footer.add_button(msg('중지'), stop)
        column.addWidget(footer)
        self._show()

    def _show(self):
        for number, (mark, _detail) in enumerate(self._rows):
            sign, role = (('✓', 'success') if number < self._current else ('▶', 'accent') if number == self._current
                          else ('○', 'secondary'))
            mark.setText(f'<b><span style="color:{theme_color(role)}">{escape(sign)}</span></b>')

    def _advance(self, current, detail=''):
        if detail:
            self._rows[self._current][1].setText(detail)
        self._current = current
        self._show()

    def progressed(self, name, value):
        if name == 'baseline':
            self._advance(1)
        elif name == 'baseline_done':
            self._advance(2, f'{time_text(value)} · Buffers {buffers_text(value)}')
        elif name == 'metadata_done':
            self._advance(3, msg('테이블 {count}개', count=len(value)))
        elif name == 'past_reports_done':
            self._advance(4, msg('참고할 결과서 {count}개', count=value) if value else msg('참고할 결과서 없음'))

    def stopping(self):
        self.stop_button.setEnabled(False)

    def reject(self):
        # Escape and the title bar button: the preparation goes on until it is really stopped.
        if self.stop_button.isEnabled():
            self._stop()
