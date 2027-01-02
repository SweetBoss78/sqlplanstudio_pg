"""Write an accepted automatic tuning, including why the AI did it, into the tuning report."""

from dataclasses import dataclass

from common.i18n import msg
from common.ui_markdown_preview import export_file_name, save_bytes
from ..services.auto_tuning.rule_definitions import INDEX, SQL
from ..services.auto_tuning.runner import TuningOutcome
from ..services.report_html import report_html
from ..services.report_location import available_path
from ..services.auto_tuning.session import SAME, Attempt
from ..services.auto_tuning.settings import TuningSettings
from .result_comparison import report_entries
from .auto_tuning_view import (buffers_text, comparison_text, improvements, index_items, index_reference, outcome_text, time_text,
                               tool_text, usage_text)


@dataclass(frozen=True, slots=True)
class TuningRecord:
    """One finished run and the attempt the user accepted."""
    sql: str
    outcome: TuningOutcome
    attempt: Attempt
    settings: TuningSettings
    model: str
    request: str = ''


def _measured(measurement):
    return f'Time {time_text(measurement)} · Buffers {buffers_text(measurement)}'


def _check_text(record):
    attempt, outcome = record.attempt, record.outcome
    if attempt.comparison != SAME:
        return msg('원본과 비교하지 못했습니다(미검증). 운영에 적용하기 전에 결과를 직접 확인해야 합니다.')
    rows = f'{attempt.compared_rows:,}'
    text = (msg('원본과 앞 {rows}건이 같습니다. 결과가 더 있지만 앞부분만 비교했습니다.', rows=rows)
            if attempt.compared_result is not None and attempt.compared_result.truncated else
            msg('원본과 전체 결과 {rows}건이 같습니다. (컬럼·건수·데이터 비교)', rows=rows))
    if attempt is outcome.best:
        text += ' ' + msg('마지막에 한 번 더 비교해 확인했습니다.')
        if outcome.weak_evidence == ('empty',):
            text += ' ' + msg('단, 결과가 0건이라 확인이 약합니다.')
        elif outcome.weak_evidence:
            text += ' ' + msg('단, 값이 모두 비어 있는 컬럼은 확인이 약합니다: {names}',
                              names=', '.join(outcome.weak_evidence))
    return text


def _seconds(value):
    return msg('{minutes}분 {seconds}초', minutes=round(value) // 60, seconds=round(value) % 60) if round(value) >= 60 else (
        msg('{seconds}초', seconds=round(value)))


def _duration_text(seconds):
    prepare, ai, check = seconds
    return msg('튜닝 소요 시간: {total} (자료 준비 {prepare} · AI 튜닝 {ai} · 최종 확인 {check})', total=_seconds(sum(seconds)),
               prepare=_seconds(prepare), ai=_seconds(ai), check=_seconds(check))


def process_entries(record):
    """(text, indent) bullets: every step with its reason, the verification, then the conditions."""
    outcome, limits = record.outcome, record.settings.limits
    conditions = [(msg('튜닝 조건'), 1), (msg('AI 모델: {model}', model=record.model), 2)]
    if outcome.seconds is not None:
        conditions.append((_duration_text(outcome.seconds), 2))
    conditions += [
                  (usage_text(outcome.usage), 2),
                  (msg('SQL마다 {repeats}번 측정해 가장 빠른 값 사용, 1회 실행 제한 {seconds}초',
                       repeats=limits.repeats, seconds=f'{limits.statement_seconds:g}'), 2)]
    for title, group in ((msg('적용한 규칙'), SQL), (msg('적용한 인덱스 제안 규칙'), INDEX)):
        texts = [(msg(rule.text), 3) for rule in record.settings.rules if rule.group == group and (rule.enabled or rule.locked)]
        conditions += [(title, 2), *texts] if texts else []
    if record.settings.use_past_reports:
        conditions.append((msg('기존 튜닝 결과서를 참고하도록 설정'), 2))
    if record.request.strip():
        conditions.append((msg('추가 요청: {detail}', detail=' '.join(record.request.split())), 2))
    entries = [(msg('원본: {detail}', detail=_measured(outcome.baseline)), 1)]
    attempts = {item.number: item for item in outcome.attempts}
    for number, step in enumerate(outcome.steps, 1):
        attempt = attempts.get(step.attempt)
        title = f'{number}. {tool_text(step.tool)}'
        if attempt is not None:
            title += f' #{attempt.number}' + (f' — {attempt.change}' if attempt.change else '')
            if attempt is record.attempt:
                title += ' ' + msg('[적용]')
        entries += [(title, 1), (msg('이유: {detail}', detail=step.reason), 2)]
        entries.append((msg('결과: {detail}', detail=outcome_text(step, outcome.attempts) or '—'), 2))
        if attempt is not None and attempt.decision:
            entries.append((msg('판단: {detail}', detail=attempt.decision), 2))
    applied = msg('적용한 SQL: #{number}', number=record.attempt.number)
    if outcome.best is not None and record.attempt is not outcome.best:
        applied += ' ' + msg('(AI 추천은 #{number}이지만 사용자가 선택)', number=outcome.best.number)
    elif outcome.recommended and outcome.recommended != record.attempt.number:
        applied += ' ' + msg('(AI는 #{number}을 골랐지만 측정에서 더 빠른 SQL을 선택)', number=outcome.recommended)
    if outcome.needs_index and record.attempt is outcome.best:
        applied += ' ' + msg('(SQL 변경만으로는 빨라지지 않으며, 제안한 인덱스가 함께 필요)')
    entries += [(applied, 1), (_measured(record.attempt.measurement), 2),
                (msg('결과 비교: {detail}', detail=comparison_text(record.attempt.comparison)), 2), (_check_text(record), 2)]
    if outcome.cautions:
        entries.append((msg('주의'), 1))
        entries += [(text, 2) for text in outcome.cautions]
    entries += conditions
    return tuple((' '.join(text.split()), indent) for text, indent in entries)


def result_check_entries(attempt):
    """The same evidence as the report's own comparison button; nothing when it could not be compared."""
    if attempt.compared_result is None:
        return ()
    return report_entries(attempt.compared_result, attempt.compared_at)


def write_tuning_report(window, record):
    """Register both sides like the user would, then fill in what the AI found."""
    from ..models import AnalysisInput
    from ..services.plan_analysis import analyze_plan
    for before, sql, measurement in ((True, record.sql, record.outcome.baseline),
                                     (False, record.attempt.sql, record.attempt.measurement)):
        try:
            result = analyze_plan(AnalysisInput(sql, measurement.plan))
        except ValueError:
            result = None
        window._apply_report_snapshot(sql, measurement.plan, before, result, summary=_measured(measurement))
    window.result_page.apply_auto_tuning(
        causes=(record.outcome.bottleneck,) if record.outcome.bottleneck else (),
        improvements=improvements(record.outcome, record.attempt), indexes=index_items(record.outcome), process=process_entries(record),
        reference=index_reference(record.outcome))
    window.result_page.set_result_check(result_check_entries(record.attempt))


def save_tuning_report(window, record, folder, name):
    """Write the report and keep it as an HTML file; the tuning ID becomes the file name."""
    write_tuning_report(window, record)
    path = available_path(folder, export_file_name(name))
    window.result_page.basic_info_editor.set_text_value('tuning_id', path.stem)
    folder.mkdir(parents=True, exist_ok=True)
    save_bytes(path, report_html(window.result_page.report_document()[1]).encode('utf-8'))
    return path
