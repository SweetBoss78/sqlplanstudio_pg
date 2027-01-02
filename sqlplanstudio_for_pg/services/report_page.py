"""Appearance of the exported HTML report: brand, orange accents and the basic information."""

import html
import re

from common.i18n import msg

from .auto_tuning.session import parse_measurement
from .report_language import text
from .report_load import LoadedReport


PAGE_STYLE = """
:root { --orange: #e8590c; --orange-text: #b83a00; --orange-soft: #fff4ec; --line: #eadfd5; --ink: #2b2622; --muted: #75695e; }
body { margin: 0; color: var(--ink); background: #faf7f4; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
article { max-width: 1680px; margin: 0 auto; padding: 0 28px; }
body { border-top: 6px solid var(--orange); }
h1 { margin: 26px 0 20px; font-size: 23pt; line-height: 1.3; }
hr { display: none; }
article > details { margin: 0 0 16px; background: white; border: 1px solid var(--line); border-radius: 8px; }
summary { display: flex; align-items: center; gap: 10px; list-style: none; }
summary::-webkit-details-marker { display: none; }
summary::after { content: ''; flex: none; width: 7px; height: 7px; margin: 0 4px 0 auto; border: solid #a99c90;
    border-width: 0 2px 2px 0; transform: rotate(45deg); }
details:not([open]) > summary::after { transform: rotate(-45deg); }
summary:hover::after { border-color: var(--orange); }
article > details > summary { padding: 13px 20px; font-size: 13pt; font-weight: 700; }
article > details[open] > summary { border-bottom: 1px solid var(--line); }
article > details > summary > .no { flex: none; min-width: 27px; height: 27px; box-sizing: border-box; padding: 0 6px;
    border-radius: 7px; background: var(--orange); color: white; font-size: 11pt; line-height: 27px; text-align: center; }
article > details > .section-body { padding: 14px 20px 18px; }
details details { margin: 4px 0 14px; }
details details > summary { padding: 6px 0; font-size: 11.5pt; }
details details > summary::after { margin-left: 2px; }
details details > summary > .no { color: var(--orange-text); }
summary:focus-visible, .copy-button:focus-visible { outline: 2px solid var(--orange); outline-offset: 2px; }
.section-body ul { margin: 4px 0; padding-left: 22px; }
.section-body li { margin: 3px 0; max-width: 110ch; overflow-wrap: anywhere; }
.section-body li::marker { color: var(--orange); }
.section-body li:has(> ul) { font-weight: 600; }
.section-body li > ul { font-weight: 400; }
pre { background: #fbf8f5; border: 1px solid var(--line); }
.code-line::before, .diff-pane { border-color: var(--line); }
.copy-button { border-color: #d8c6b6; color: var(--ink); }
.copy-button:hover { background: var(--orange-soft); border-color: var(--orange); }
.diff p { color: var(--muted); }
.diff-summary input { accent-color: var(--orange); }
.diff-sides > div .diff-pane { border-top: 3px solid #b5a798; }
.diff-sides > div + div .diff-pane { border-top-color: var(--orange); }
.report-end { margin: 26px 0 0; padding: 18px 28px 26px; text-align: center; font-size: 9.5pt; color: var(--muted);
    border-top: 1px solid var(--line); }
.report-end b { color: var(--orange-text); letter-spacing: .06em; }
@media (max-width: 760px) { article { padding-left: 12px; padding-right: 12px; }
    h1 { font-size: 19pt; } article > details > summary { padding: 12px; } article > details > .section-body { padding: 10px 12px 14px; } }
@media print { body { background: white; } article { padding: 0; } article > details { border: 0; }
    summary { break-after: avoid; } summary::after { display: none; } .report-end { break-inside: avoid; } }
"""

BASIC_STYLE = """
.basic { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 330px), 1fr)); column-gap: 28px; margin: 4px 0 0; }
.basic > div { display: grid; grid-template-columns: 11.5em minmax(0, 1fr); gap: 10px; padding: 6px 0;
    border-bottom: 1px solid #f2eae3; }
.basic dt { color: var(--muted); }
.basic dd { margin: 0; font-weight: 600; overflow-wrap: anywhere; }
.basic dd.empty { color: #a99c90; font-weight: 400; }
.gains { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 420px), 1fr)); gap: 14px; margin: 16px 0 4px; }
.gain { padding: 14px 18px; background: var(--orange-soft); border: 1px solid #f6d6c0; border-radius: 8px; break-inside: avoid; }
.gain-title { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; margin-bottom: 8px; font-weight: 600; }
.gain-title b { font-size: 17pt; line-height: 1.2; white-space: nowrap; color: var(--orange-text); }
.gain-title b.worse { color: #b3261e; }
.gain-row { display: grid; grid-template-columns: 4.6em minmax(0, 1fr) 6.5em; gap: 10px; align-items: center; margin: 5px 0; }
.gain-row strong { text-align: right; font-variant-numeric: tabular-nums; }
.gain-track { height: 14px; background: white; border-radius: 0 4px 4px 0; }
.gain-track i { display: block; height: 100%; min-width: 2px; background: #b5a798; border-radius: 0 4px 4px 0; }
.gain-row.after i { background: var(--orange); }
.gain-note { display: grid; grid-template-columns: 4.6em minmax(0, 1fr); gap: 10px; color: var(--muted); }
.gain-note small { grid-column: 2; }
"""

_NUMBER = r'(\d[\d,]*(?:\.\d+)?)'
_PAIR = re.compile(rf'{_NUMBER}\s*(\([^()]*\))?\s*(?:→|->)\s*{_NUMBER}\s*(\([^()]*\))?')


def _number(value: str) -> float:
    return float(value.replace(',', ''))


def _exact(shown, report: LoadedReport):
    """The plans' own times when the basic information shows them rounded to seconds."""
    times = [parse_measurement(plan).milliseconds for plan in (report.before_plan, report.after_plan)]
    if None not in times and all(abs(time / 1000 - value) <= .00051 for time, value in zip(times, shown)):
        return [time / 1000 for time in times]
    return shown


def _gain(label: str, pair, report: LoadedReport) -> str:
    before, before_note, after, after_note = pair.groups()
    values = _exact([_number(before), _number(after)], report)
    largest = max(values)
    change = ''
    if values[0] > 0 and values[0] != values[1]:
        percent = abs(values[0] - values[1]) / values[0] * 100
        worse = values[1] > values[0]
        change = f'<b{" class=\'worse\'" if worse else ""}>{"▲" if worse else "▼"} {percent:,.1f}%</b>'
    rows = ''.join(
        f'<div class="gain-row {side}"><span>{html.escape(name)}</span>'
        f'<div class="gain-track"><i style="width:{value / largest * 100 if largest else 0:.2f}%"></i></div>'
        f'<strong>{shown}</strong></div>' + (f'<div class="gain-note"><small>{html.escape(note.strip("()"))}</small></div>' if note else '')
        for side, name, value, shown, note in (('before', msg('개선 전'), values[0], before, before_note),
                                               ('after', msg('개선 후'), values[1], after, after_note)))
    return f'<div class="gain"><div class="gain-title"><span>{html.escape(label)}</span>{change}</div>{rows}</div>'


def basic_information(report: LoadedReport) -> str:
    """The same items in the same order; "before → after" numbers are drawn as bars."""
    parts, kind = [], None
    for label, value in report.basic_info.items():
        pair = _PAIR.fullmatch(value.strip())
        wanted = 'div class="gains"' if pair else 'dl class="basic"'
        if wanted != kind:
            if kind:
                parts.append(f'</{kind.split()[0]}>')
            parts.append(f'<{wanted}>')
            kind = wanted
        if pair:
            parts.append(_gain(label, pair, report))
        else:
            shown = f'<dd>{html.escape(value)}</dd>' if value.strip() else '<dd class="empty">—</dd>'
            parts.append(f'<div><dt>{html.escape(label)}</dt>{shown}</div>')
    if kind:
        parts.append(f'</{kind.split()[0]}>')
    return ''.join(parts)


def finish_page(page: str, report: LoadedReport) -> str:
    """Tab title and signature below, outside the report's own content."""
    name = next((value for value in report.basic_info.values() if value.strip()), '')
    title = html.escape(' - '.join(filter(None, (text('title'), name))))
    page = page.replace('<style>', f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{title}</title><style>', 1)
    # "1. Title" becomes a number badge and the title; the numbers themselves stay as they are.
    page = re.sub(r'<summary>(\d+(?:-\d+)*)\.\s+', r'<summary><span class="no">\1</span> ', page)
    head, end, tail = page.rpartition('</article>')
    return (f'{head}{end}<footer class="report-end">From <b>TUNING BOOSTER</b> &nbsp;·&nbsp; By <b>Sweet Data Story</b></footer>{tail}')
