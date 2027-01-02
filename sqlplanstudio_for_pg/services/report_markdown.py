"""현재 튜닝 보고서 자료를 UI와 독립적으로 Markdown으로 구성한다."""

import html
import re

from .report_language import text
from .report_precautions import precaution_items


AFTER_SECTION_TITLE = '4. ' + text('after')


def _inline(text: str) -> str:
    text = html.escape(" ".join(text.splitlines()), quote=False)
    return re.sub(r"([\\`*_\[\]#])", r"\\\1", text)


def _bullet(text: str) -> str:
    """A leading "1." or "-" is text here, not the start of a nested list."""
    text = re.sub(r"^(\d+)([.)])(?=\s|$)", r"\1\\\2", _inline(text.strip()))
    return re.sub(r"^(-{3,}|[-+](?=\s|$))", r"\\\1", text)


def _bullets(items: tuple[tuple[str, int], ...], *, locale=None) -> str:
    lines = [
        f"{'    ' * (max(1, indent) - 1)}- {_bullet(text)}"
        for text, indent in items if text.strip()
    ]
    return "\n".join(lines) if lines else '- ' + text('none', locale=locale)


def _code(text: str, language: str) -> str:
    # 원문에 Markdown 코드 구분자가 있어도 바깥 코드 블록을 닫지 않도록 한다.
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    content = text.rstrip("\r\n")
    return f"{fence}{language}\n{content}\n{fence}"


def build_report_markdown(
    *, basic_info: tuple[tuple[str, str], ...],
    causes: tuple[tuple[str, int], ...], improvements: tuple[tuple[str, int], ...],
    before_sql: str, before_plan: str, after_sql: str, after_plan: str, reference_info: str,
    rationale: tuple[tuple[str, int], ...] = (),
    ai_tuning: tuple[tuple[str, int], ...] = (),
    result_check: tuple[tuple[str, int], ...] = (),
    locale: str | None = None,
) -> str:
    def title(key):
        return text(key, locale=locale)
    information = "\n".join(
        f"- **{_inline(label)}**: {_inline(value) if value else '—'}" for label, value in basic_info
    )
    sections = (
        '# ' + title('title'),
        "---", '## 1. ' + title('basic'), information or '- ' + title('none'),
        "---", '## 2. ' + title('analysis'),
        '### 2-1. ' + title('rationale'), _bullets(rationale, locale=locale),
        '### 2-2. ' + title('causes'), _bullets(causes, locale=locale),
        '### 2-3. ' + title('improvements'), _bullets(improvements, locale=locale),
        '### 2-4. ' + title('precautions'),
        _bullets(tuple((item, 1) for item in precaution_items(locale=locale)), locale=locale),
        "---", '## 3. ' + title('before'),
        "### 3-1. SQL", _code(before_sql, "sql"),
        '### 3-2. ' + title('plan'), _code(before_plan, "text"),
        "---", '## 4. ' + title('after'),
        "### 4-1. SQL", _code(after_sql, "sql"),
        '### 4-2. ' + title('plan'), _code(after_plan, "text"),
        "---", '## 5. ' + title('reference'), _code(reference_info, "text"),
    )
    number = 6
    for key, items in (('result_check', result_check), ('ai_tuning', ai_tuning)):
        if any(item.strip() for item, _indent in items):
            sections += ("---", f'## {number}. ' + title(key), _bullets(items, locale=locale))
            number += 1
    return "\n\n".join(sections) + "\n"
