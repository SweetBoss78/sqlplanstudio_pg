"""After SQL의 개선 주석을 보고서 문장으로 정리한다."""

from .report_language import text

IMPROVEMENT_SECTIONS = tuple(text(key) for key in ('sql_changes', 'indexes', 'other'))
NO_IMPROVEMENT = text('none')


def build_improvement_methods(sql: str) -> tuple[str, ...]:
    """빈 줄을 포함한 원문 줄번호로 '-- >' 뒤의 설명을 추출한다."""
    items = []
    for line_number, line in enumerate(sql.splitlines(), start=1):
        _prefix, marker, explanation = line.partition("-- >")
        explanation = explanation.strip()
        if marker and explanation:
            items.append(f"SQL Line {line_number}: -- > {explanation}")
    if items:
        items.append(text('after_reference', section=text('after')))
    return tuple(items)
