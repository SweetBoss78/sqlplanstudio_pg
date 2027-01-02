"""Text and table presentation of tuning attempts, shared by progress and result."""

from html import escape
import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem

from common.ui_theme import theme_color
from ..services.auto_tuning.session import SAME, UNVERIFIED, Measurement
from ..services.report_improvements import IMPROVEMENT_SECTIONS, NO_IMPROVEMENT
from ..services.report_language import text as report_text
from common.i18n import msg


def comparison_text(value):
    return {SAME: msg('결과 같음'), UNVERIFIED: msg('미검증'), 'different_columns': msg('다름 (컬럼)'),
            'different_count': msg('다름 (건수)'), 'different_rows': msg('다름 (데이터)'),
            'different_order': msg('다름 (정렬)')}.get(value, '—')


def time_text(measurement):
    if measurement is None:
        return '—'
    if not measurement.executed:
        return msg('시간 초과')
    value = measurement.milliseconds
    return f'{value / 1000:,.2f} s' if value >= 1000 else f'{value:,.1f} ms'


def usage_text(usage):
    if usage is None:
        return msg('토큰(참고용): 확인할 수 없음')
    values = dict(input=f'{usage.input:,}', cached=f'{usage.cached:,}', output=f'{usage.output:,}')
    if usage.reasoning is None:
        return msg('토큰(참고용): 입력 {input} (캐시 {cached}) · 출력 {output}', **values)
    return msg('토큰(참고용): 입력 {input} (캐시 {cached}) · 출력 {output} (내부 연산 {reasoning})',
               reasoning=f'{usage.reasoning:,}', **values)


def buffers_text(measurement):
    return '—' if measurement is None or measurement.buffers is None else f'{measurement.buffers:,}'


def tool_text(name):
    return {'explain': msg('예상 실행계획 확인'), 'analyze': msg('일부 실행해 확인'),
            'try_rewrite': msg('수정안 실행'),
            'table_details': msg('테이블 정보 확인'), 'read_lines': msg('긴 실행계획 이어 읽기'),
            'past_tuning': msg('기존 튜닝 결과서 확인')}.get(name, name)


def outcome_text(step, attempts):
    """The engine records outcomes for the AI in English; show them in the UI language."""
    attempt = next((item for item in attempts if item.number == step.attempt), None)
    if attempt is not None and attempt.measurement is not None:
        return ' · '.join((time_text(attempt.measurement), 'Buffers ' + buffers_text(attempt.measurement),
                           comparison_text(attempt.comparison)))
    outcome = step.outcome
    if outcome == 'time_limit':
        return msg('시간 초과')
    if outcome.startswith('rejected: '):
        return msg('실행하지 않음: {detail}', detail=outcome.removeprefix('rejected: '))
    measured = re.fullmatch(r'([\d.]+) ms, (\d+) buffers', outcome)
    if measured:
        result = Measurement(float(measured[1]), int(measured[2]), '')
        return f'{time_text(result)} · Buffers {buffers_text(result)}'
    return outcome


def journal_html(steps, attempts, material=None, *, waiting=False):
    """What the AI thought before each action, and what came out of it."""
    muted, parts = theme_color('secondary'), []
    if material is not None:
        text = msg('AI에 보낸 자료: 개선 전 SQL {sql}줄 · 실행계획 {plan}줄 · 테이블 {tables}개', **material)
        if material.get('reports') is not None:
            text += ' · ' + msg('기존 튜닝 결과서 {count}개 목록', count=material['reports'])
        parts.append(f'<p style="margin:8px 6px 2px;color:{muted}">{escape(text)}</p>')
    if waiting and not steps:
        parts.append(f'<p style="margin:8px 6px 2px">{escape(msg("AI가 튜닝 계획을 세우고 있습니다. 응답이 오면 여기에 표시됩니다."))}</p>')
    for number, step in enumerate(steps, 1):
        title = tool_text(step.tool)
        if step.attempt:
            title += f' #{step.attempt}'
        result = escape(outcome_text(step, attempts)) if step.outcome else msg('실행 중…')
        if step.plan:
            heading = msg('AI의 튜닝 계획') if not any(item.plan for item in steps[:number - 1]) else msg('바뀐 튜닝 계획')
            parts.append(f'<p style="margin:12px 6px 2px;color:{theme_color("accent")}"><b>{escape(heading)}</b></p>'
                         f'<p style="margin:2px 6px 6px 20px">{"<br>".join(map(escape, step.plan.splitlines()))}</p>')
        parts.append(f'<p style="margin:10px 6px 2px"><b>{number}. {escape(title)}</b></p>'
                     f'<p style="margin:2px 6px 2px 20px">{escape(step.reason)}</p>'
                     f'<p style="margin:2px 6px 6px 20px;color:{muted}">→ {result}</p>')
    return ''.join(parts)


def improvements(outcome, attempt):
    """The AI's summary describes its own recommendation; another choice has only its own note."""
    if attempt is None:
        return ()
    if attempt.number == outcome.recommended and outcome.improvements:
        return outcome.improvements
    return tuple(text for text in (attempt.change, attempt.decision) if text)


def index_items(outcome):
    """(text, bullet level) for the report's index section; each proposal is followed by its script."""
    items = []
    for item in outcome.index_suggestions:
        items.append((f'{title_text(item)} — {item.reason}', 2))
        if effect := effect_text(item):
            items.append((effect, 3))
        if item.rewrite:
            items.append((rewrite_text(item), 3))
        items.extend((line, 3) for line in item.script or (item.definition,))
    return tuple(items)


def effect_text(item):
    if item.current_ms is None or item.expected_ms is None:
        return ''
    before, after = (time_text(Measurement(value, None, '')) for value in (item.current_ms, item.expected_ms))
    return msg('예상 효과: {before} → {after} (AI 추정)', before=before, after=after)


def rewrite_text(item):
    return msg('#{number} SQL로 바꿔야 효과가 있습니다. 원본 SQL은 이 인덱스를 사용할 수 없습니다.', number=item.rewrite) if item.rewrite else ''


def dropped_text(item):
    if item.rule == 'index_worthwhile':
        return effect_text(item)
    return {'index_no_function': msg('함수나 계산식을 사용한 인덱스'),
            'index_limit': msg('제안 개수 초과')}.get(item.rule, '')


def title_text(item):
    if not item.replaces:
        return msg('새 인덱스 추가')
    return msg('기존 인덱스 변경: {name} ({before}) → ({after})', name=item.replaces, before=item.before, after=item.after)


def index_reference(outcome):
    """Current indexes of the tables with a proposal, for the report's reference information."""
    return '\n\n'.join('\n'.join((f"[{msg('현재 인덱스 목록')}] {item.table}",
                                  *(_statement(text) for text in item.definitions or (msg('인덱스 없음'),))))
                       for item in outcome.index_tables)


def _statement(definition):
    return definition + ';' if definition.startswith('CREATE') and ' -- ' not in definition else definition


def explanation_html(outcome, attempt):
    """The selected attempt under the headings of the tuning report, then what only this window shows."""
    parts = []

    def heading(title):
        parts.append(f'<h4 style="margin:12px 6px 4px">{escape(title)}</h4>')

    def bullets(items, indent=16):
        for item in items:
            text, level = item if isinstance(item, tuple) else (item, 2)
            parts.append(f'<p style="margin:3px 6px 3px {indent + 16 * (level - 2)}px">• {escape(text)}</p>')
    heading(report_text('causes'))
    bullets([outcome.bottleneck or NO_IMPROVEMENT])
    heading(report_text('improvements'))
    for title, items in zip(IMPROVEMENT_SECTIONS, (improvements(outcome, attempt), index_items(outcome), ())):
        parts.append(f'<p style="margin:6px 6px 2px 16px"><b>{escape(title)}</b></p>')
        bullets(items or (NO_IMPROVEMENT,), 32)
    decisions = [f'#{item.number} {item.decision}' for item in outcome.attempts if item.decision]
    for title, items in ((msg('시도별 판단'), decisions), (msg('주의'), outcome.cautions)):
        if items:
            heading(title)
            bullets(items)
    return ''.join(parts)


def index_html(outcome):
    muted = theme_color('secondary')
    if not outcome.index_suggestions:
        return (f'<p style="margin:12px 6px 4px;color:{muted}">{escape(msg("제안할 인덱스가 없습니다."))}</p>'
                + _dropped_html(outcome))
    note = msg('인덱스는 만들지 않았고 효과도 측정하지 않았습니다. 적용하기 전에 직접 확인하세요.')
    parts = [f'<p style="margin:10px 6px 4px;color:{muted}">{escape(note)}</p>']
    for number, item in enumerate(outcome.index_suggestions, 1):
        title = f'<b>{escape(title_text(item))}</b>'
        code = '<br>'.join(f'<code>{escape(line)}</code>' for line in item.script or (item.definition,))
        parts.append(f'<p style="margin:12px 6px 3px"><b>{number}.</b> {title}</p>'
                     f'<p style="margin:3px 6px 3px 24px">{code}</p>'
                     f'<p style="margin:3px 6px 6px 24px">{escape(item.reason)}</p>')
        if effect := effect_text(item):
            parts.append(f'<p style="margin:3px 6px 6px 24px">{escape(effect)}</p>')
        if item.rewrite:
            parts.append(f'<p style="margin:3px 6px 6px 24px;color:{theme_color("warning_text")}">'
                         f'<b>{escape(rewrite_text(item))}</b></p>')
        if item.reordered:
            warning = msg('기존 인덱스의 앞쪽 컬럼이 달라집니다. 이 인덱스를 사용하는 다른 SQL이 느려질 수 있으니 확인하세요.')
            parts.append(f'<p style="margin:3px 6px 6px 24px;color:{theme_color("warning_text")}">{escape(warning)}</p>')
    for item in outcome.index_tables:
        lines = '<br>'.join(f'<code>{escape(_statement(text))}</code>' for text in item.definitions) or escape(msg('인덱스 없음'))
        parts.append(f'<p style="margin:16px 6px 3px"><b>{escape(msg("현재 인덱스 목록"))}</b> · {escape(item.table)}</p>'
                     f'<p style="margin:3px 6px 6px 24px;color:{muted}">{lines}</p>')
    return ''.join(parts) + _dropped_html(outcome)


def _dropped_html(outcome):
    if not outcome.dropped_indexes:
        return ''
    muted = theme_color('secondary')
    lines = ''.join(f'<p style="margin:3px 6px 6px 24px;color:{muted}"><code>{escape(item.definition)}</code><br>'
                    f'{escape(dropped_text(item))}</p>' for item in outcome.dropped_indexes)
    return f'<p style="margin:16px 6px 3px"><b>{escape(msg("규칙에 맞지 않아 제외한 제안"))}</b></p>{lines}'


class AttemptTable(QTableWidget):
    """One row for the original and one per attempt; row number equals attempt number."""

    def __init__(self, parent=None):
        super().__init__(0, 5, parent)
        self.setHorizontalHeaderLabels([msg('구분'), 'Time', 'Buffers', msg('결과 비교'), msg('변경 내용')])
        self.verticalHeader().hide()
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setWordWrap(True)
        header = self.horizontalHeader()
        for column in range(4):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)

    def sizeHintForColumn(self, column):
        # Qt leaves out the cell padding of the theme, which cut the text off.
        return super().sizeHintForColumn(column) + 14

    def _set(self, row, values, colors=()):
        while self.rowCount() <= row:
            self.insertRow(self.rowCount())
        for column, text in enumerate(values):
            item = QTableWidgetItem(text)
            if column in (1, 2):
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if column in dict(colors):
                item.setForeground(QColor(theme_color(dict(colors)[column])))
            item.setToolTip(text if column == 4 else '')
            self.setItem(row, column, item)

    def set_baseline(self, measurement=None):
        self._set(0, (msg('원본'), msg('측정 중…') if measurement is None else time_text(measurement),
                      buffers_text(measurement), '—', ''))

    def set_attempt(self, attempt, *, best=False, needs_index=False):
        running = attempt.measurement is None and not attempt.error
        color = {SAME: 'success', UNVERIFIED: 'warning_text'}.get(attempt.comparison, 'danger')
        name = f'#{attempt.number}' + (
            ' ★ ' + (msg('AI 추천 (인덱스 필요)') if needs_index else msg('AI 추천')) if best else '')
        change = attempt.change
        failed = attempt.measurement is None and bool(attempt.error)
        if failed:
            change += ' — ' + ' '.join(attempt.error.split())
        self._set(attempt.number, (name, msg('측정 중…') if running else time_text(attempt.measurement),
                                   buffers_text(attempt.measurement),
                                   '—' if running else msg('오류') if failed else comparison_text(attempt.comparison), change), {3: color}.items())
