"""Render checked SQL with clickable findings after the last affected line."""

from collections import defaultdict
from html import escape
from .sql_check_fonts import document_html, role_style
from common.sql_highlighter import sql_token_spans


def render_review_snapshot(sql, details, items, labels, colors, *, deep=False,
                           selected_line=None, expanded_findings=(), selected_finding=None,
                           removed_lines=(), bullet_size=12, token_spans=None):
    notes = defaultdict(list)
    unlocated = []
    findings = {}
    preferred = {item_id: result for (item_id, result_deep), result in details.items()
                 if result_deep == deep}
    lines = sql.splitlines()
    if token_spans is None:
        token_spans = sql_token_spans(lines)

    def colored_line(number, line):
        pieces, offset = [], 0
        for kind, start, end in token_spans[number - 1]:
            pieces.append(escape(line[offset:start]))
            color = escape(colors.get('sql_' + kind, colors['text']), quote=True)
            pieces.append(f'<span style="color:{color};">{escape(line[start:end])}</span>')
            offset = end
        pieces.append(escape(line[offset:]))
        return ''.join(pieces) or ' '

    def badge(label, foreground, background):
        return (f'<span style="background-color:{background};color:{foreground};'
                f'padding:2px 6px;{role_style("ui")}">{escape(label)}</span>')

    def note_html(item_id, problem, improvement):
        item = items.get(item_id, {})
        title = item_id + '. ' + item.get('title', item_id)
        required = item.get('check_level') == '필수'
        tags = [badge(labels['required' if required else 'recommended'],
                      colors['accent' if required else 'secondary'],
                      colors['selection' if required else 'header'])]
        for impact in item.get('impact_types', []):
            if impact == '성능':
                tags.append(badge(labels['performance'], colors['accent'], colors['selection']))
            elif impact == '정합':
                tags.append(badge(labels['correctness'], colors['success_text'], colors['after_bg']))
        tags.append(badge(labels['review_needed'], colors['review_text'], colors['review_bg']))
        return ('<table width="100%" cellspacing="0" cellpadding="7" '
                f'bgcolor="{colors["checker_detail_bg"]}"><tr><td style="{role_style("document")}">'
                f'<b style="{role_style("h3")}">{escape(title)}</b> &nbsp; {" &nbsp; ".join(tags)}'
                f'<p style="margin:6px 0 8px 0;line-height:145%;">'
                f'<b>{escape(labels["problem"])}:</b> {escape(problem).replace(chr(10), "<br>")}</p>'
                f'<p style="margin:6px 0 4px 0;line-height:145%;">'
                f'<b>{escape(labels["improvement"])}:</b> {escape(improvement).replace(chr(10), "<br>")}</p>'
                '</td></tr></table>')

    for item_id, result in preferred.items():
        if result.get('detail_verdict') != 'review_needed':
            continue
        for location in result.get('locations', []):
            end = location.get('end_line')
            html = note_html(item_id, location.get('explanation', ''),
                             location.get('improvement', ''))
            finding_id = len(findings)
            findings[finding_id] = {'line': end, 'html': html, 'item_id': item_id,
                                    'title': item_id + '. ' + items.get(item_id, {}).get('title', item_id)}
            if isinstance(end, int) and 1 <= end <= len(lines):
                notes[end].append((finding_id, html))
            else:
                unlocated.append((finding_id, html))
        if not result.get('locations') and result.get('summary'):
            html = note_html(item_id, result['summary'], result.get('improvement', ''))
            finding_id = len(findings)
            findings[finding_id] = {'line': None, 'html': html, 'item_id': item_id,
                                    'title': item_id + '. ' + items.get(item_id, {}).get('title', item_id)}
            unlocated.append((finding_id, html))

    body = ['<div style="margin:0;">',
            '<table width="100%" cellspacing="0" cellpadding="0" style="border:0;margin:0;">']
    for number, line in enumerate(lines, 1):
        background = (colors['selection'] if number == selected_line
                      else colors['review_bg'] if number in removed_lines else colors['panel'])
        body.append(
            '<tr>'
            f'<td width="72" align="right" valign="middle" bgcolor="{colors["header"]}" '
            f'style="padding:0 6px;{role_style("code")}">'
            f'<a name="checker-sql-number-{number}" href="line:{number}" style="text-decoration:none;'
            f'color:{colors["secondary"]};{role_style("line_numbers")}">{number}</a></td>'
            f'<td bgcolor="{background}" style="padding:0 4px;{role_style("code")}">'
            f'<pre style="margin:0;line-height:100%;{role_style("code")}">'
            f'<a name="checker-sql-code-{number}" href="line:{number}" style="text-decoration:none;'
            f'color:{colors["text"]};">{colored_line(number, line)}</a></pre></td></tr>'
        )
        for finding_id, html in notes.get(number, []):
            if finding_id in expanded_findings:
                body.append(f'<tr><td bgcolor="{colors["header"]}"></td><td>'
                            f'<a name="finding-{finding_id}"></a>{html}</td></tr>')
    body.append('</table>')
    if unlocated:
        body.append('<p><b>' + escape(labels['unlocated']) + '</b></p>')
        body.extend(f'<a name="finding-{finding_id}"></a>{html}'
                    for finding_id, html in unlocated)
    body.append('</div>')
    return document_html(''.join(body)), findings
