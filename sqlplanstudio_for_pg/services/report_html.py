"""Tuning report as one HTML file, with the before and after code side by side."""

from collections import Counter
import html
import secrets

from markdown_it import MarkdownIt

from common.i18n import msg
from common.markdown_html import copy_button, markdown_html

from .report_diff import ADDED, CHANGED, EQUAL, METRICS, REMOVED, changed_words, plan_rows, sql_rows
from .report_load import _normal_title, _plain, parse_report_markdown
from .report_language import variants
from .report_page import BASIC_STYLE, PAGE_STYLE, basic_information, finish_page


_STYLE = """
.diff { font-size: 10.5pt; }
.diff p { margin: 0 0 8px; color: #55657c; }
.diff-summary { display: flex; flex-wrap: wrap; gap: 6px 10px; align-items: center; margin: 4px 0 8px; }
.diff-summary label { margin-left: auto; cursor: pointer; }
.diff-summary span { padding: 1px 9px; border-radius: 4px; }
.diff-sides { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 10px; }
.diff-title { display: flex; justify-content: space-between; align-items: center; min-height: 34px; }
.diff-pane { overflow: auto hidden; border: 1px solid #dce3ec; border-radius: 4px; background: white;
    font: 9.5pt/19px Consolas, 'D2Coding', 'Malgun Gothic', monospace; }
.diff-line { white-space: pre; height: 19px; min-width: max-content; width: 100%; padding-right: 12px; }
.diff-line::before { content: attr(data-line); display: inline-block; width: 5ch; text-align: right; color: #76849a; }
.diff-line i { display: inline-block; width: 3ch; text-align: center; font-style: normal; font-weight: 700;
    color: #76849a; user-select: none; }
.diff-line i::before { content: attr(data-sign); }
.plan .diff-indent { font-size: .38em; line-height: 0; }
.del { background: #ffe9e7; } .add { background: #e2f6e6; } .chg { background: #e8f0ff; } .num { background: #fff8dc; }
.diff-line.none { background: repeating-linear-gradient(135deg, #f3f5f8 0 6px, #fafbfc 6px 12px); }
.diff-line mark { color: inherit; border-radius: 2px; }
.chg mark { background: #b9d0ff; } .num mark { background: #ffe48a; }
.diff:has(input:checked) .eq.diff-line { display: none; }
@media (max-width: 760px) { .diff { overflow-x: auto; } .diff-sides { width: 1100px; } }
@media print { .diff-sides { display: block; } .diff-line { height: auto; white-space: pre-wrap; min-width: 0; }
    .diff-line.none, .diff-summary label { display: none; } }
"""

_SIGNS = {EQUAL: '', METRICS: '', REMOVED: '−', ADDED: '+', CHANGED: '~'}


def _line(kind, line, pieces) -> str:
    if line is None:
        return f'<div class="diff-line none {kind}"> </div>'
    number, text = line
    code = text.lstrip()
    body = html.escape(code) if pieces is None else ''.join(
        f'<mark>{html.escape(part)}</mark>' if changed else html.escape(part) for part, changed in pieces)
    return (f'<div class="diff-line {kind}" data-line="{number}"><i data-sign="{_SIGNS[kind]}"></i>'
            f'<span class="diff-indent">{text[:len(text) - len(code)]}</span>{body}</div>')


def _comparison(rows, kind: str) -> str:
    panes = ([], [])
    for row in rows:
        sides = (row.before, row.after)
        pieces = (changed_words(row.before[1].lstrip(), row.after[1].lstrip())
                  if row.kind in (CHANGED, METRICS) else (None, None))
        for pane, line, words in zip(panes, sides, pieces):
            pane.append(_line(row.kind, line, words))
    count = Counter(row.kind for row in rows)
    labels = ((REMOVED, msg('빠진 줄')), (ADDED, msg('새로 생긴 줄')), (CHANGED, msg('내용이 바뀐 줄')),
              (METRICS, msg('수치만 바뀐 줄')), (EQUAL, msg('같은 줄')))
    summary = ''.join(f'<span class="{name}">{html.escape(label)} {count[name]}</span>'
                      for name, label in labels if count[name])
    note = (f"<p>{html.escape(msg('같은 노드끼리 맞춰 비교했습니다. 노란색은 cost, 시간, Buffers 등 수치만 다른 줄입니다.'))}</p>"
            if kind == 'plan' else '')
    name = msg('실행계획') if kind == 'plan' else 'SQL'
    filled = (any(row.before for row in rows), any(row.after for row in rows))
    sides = ''.join(
        f'<div class="copy-source"><div class="diff-title"><b>{html.escape(title)}</b>'
        f'{copy_button(f"{title} {name}") if has_code else ""}</div><div class="diff-pane">{"".join(pane)}</div></div>'
        for title, pane, has_code in zip((msg('개선 전'), msg('개선 후')), panes, filled))
    return (f'<div class="diff {kind}"><div class="diff-summary">{summary}'
            f'<label><input type="checkbox"> {html.escape(msg("다른 줄만 보기"))}</label></div>'
            f'{note}<div class="diff-sides">{sides}</div></div>')


def _section_start(tokens, key: str) -> int | None:
    """First line of a top-level section, including the rule above it."""
    titles = {_normal_title(value) for value in variants(key)}
    for index, token in enumerate(tokens):
        if (token.type == 'heading_open' and token.level == 0 and token.tag == 'h2'
                and _normal_title(_plain(tokens[index + 1])) in titles):
            previous = tokens[index - 1] if index else None
            return (previous if previous is not None and previous.type == 'hr' else token).map[0]
    return None


def report_html(markdown: str) -> str:
    """The original Markdown stays embedded, so the file can be loaded again.

    Only the appearance differs from the Markdown: sections keep their order and content.
    """
    report = parse_report_markdown(markdown)
    tokens = MarkdownIt('js-default').parse(markdown)
    # The Markdown parser counts lines by "\n" only, unlike str.splitlines().
    lines = markdown.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    blocks = {}

    def mark(content):
        name = f'block-{secrets.token_hex(16)}'
        blocks[name] = content
        return name

    # From the end, so that the line numbers of earlier sections stay valid.
    start, end = _section_start(tokens, 'before'), _section_start(tokens, 'reference')
    if report.before_sql.strip() and report.after_sql.strip() and start is not None and end is not None and start < end:
        lines[start:end] = [
            '---', '', '## 3. ' + msg('개선 전후 SQL 비교'), '',
            mark(_comparison(sql_rows(report.before_sql, report.after_sql), 'sql')), '',
            '---', '', '## 4. ' + msg('개선 전후 실행계획 비교'), '',
            mark(_comparison(plan_rows(report.before_plan, report.after_plan), 'plan')), '']
    start, end = _section_start(tokens, 'basic'), _section_start(tokens, 'analysis')
    if start is not None and end is not None and start < end:
        heading = next(line for line in range(start, end) if lines[line].lstrip().startswith('#'))
        lines[heading + 1:end] = ['', mark(basic_information(report)), '']
    page = markdown_html('\n'.join(lines), embed_source=True, source=markdown, style=_STYLE + PAGE_STYLE + BASIC_STYLE)
    for name, content in blocks.items():
        page = page.replace(f'<p>{name}</p>', content)
    return finish_page(page, report)
