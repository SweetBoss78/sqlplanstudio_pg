"""Shared, non-wrapping coding-font content for plan and index tooltips."""
from html import escape
from textwrap import dedent

from common.ui_fonts import font_for_role
from common.ui_theme import theme_color


def code_tooltip_html(text, *, highlight_lines=(), dim_spans=()):
    font = font_for_role('code')
    text = dedent(text).lstrip(' \t')
    highlighted = frozenset(highlight_lines)
    lines = []
    offset = 0
    for number, line in enumerate(text.split('\n')):
        end = offset + len(line)
        pieces, cursor = [], 0
        for start, stop in sorted(dim_spans):
            left, right = max(start, offset) - offset, min(stop, end) - offset
            if left < right:
                pieces.append(escape(line[cursor:left]))
                pieces.append('<span style="color:' + theme_color('secondary')
                    + ';font-weight:400;">' + escape(line[left:right]) + '</span>')
                cursor = right
        pieces.append(escape(line[cursor:]))
        line = ''.join(pieces)
        if number in highlighted:
            line = '<span style="color:' + theme_color('accent') + ';font-weight:700;">' + line + '</span>'
        lines.append(line)
        offset = end + 1
    return ('<pre style="white-space:pre;margin:0;font-family:'
            + escape(font.family(), quote=True) + ';font-size:'
            + str(max(8, font.pointSize())) + 'pt;">' + '\n'.join(lines) + '</pre>')
