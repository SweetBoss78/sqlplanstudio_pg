"""Fill missing recommendation change comments from the actual line diff."""

from difflib import SequenceMatcher
import re

from common.i18n import msg
from common.sql_highlighter import sql_safe_line_boundaries, sql_token_spans


_MARKER = re.compile(r'^\s*--\s*>\s*(.*)$')
# Suffixes written by the AI in each output language; one SQL may mix earlier languages.
_START_SUFFIXES = ('(시작)', '(start)', '(開始)', '(开始)')
_END_SUFFIXES = ('(끝)', '(end)', '(終了)', '(结束)')


def _title(text, suffixes):
    """Return the note without its pair suffix, or None when it has no such suffix."""
    for suffix in suffixes:
        if text.endswith(suffix):
            return text[:-len(suffix)].strip()
    return None


def inline_single_change_comments(sql):
    """Move non-block standalone change notes to the preceding SQL line."""
    lines = sql.splitlines()
    safe = sql_safe_line_boundaries(lines)
    spans = sql_token_spans(lines)
    result = []
    for i, line in enumerate(lines):
        marker = _MARKER.match(line) if safe[i] else None
        if (marker and not marker.group(1).endswith(_START_SUFFIXES + _END_SUFFIXES) and i > 0
                and safe[i - 1] and safe[i] and result and result[-1].strip()
                and result[-1].strip() != ';'):
            # Do not attach to a comment-only line, which could be a block marker.
            previous = lines[i - 1]
            first = len(previous) - len(previous.lstrip())
            comment_only = any(kind == 'comment' and start <= first and end == len(previous)
                               for kind, start, end in spans[i - 1])
            if not comment_only:
                result[-1] = result[-1].rstrip() + ' ' + line.lstrip()
                continue
        result.append(line)
    return '\n'.join(result)


def ensure_change_comments(original, rewritten):
    """Keep AI annotations; add neutral labels only where annotations are missing.

    Comment insertion is restricted to lexical line boundaries so it cannot
    change a multiline literal, quoted identifier or block comment.
    """
    def split(text):
        body = text.strip().replace('\r\n', '\n').replace('\r', '\n')
        terminated = body.endswith(';')
        if terminated:
            body = body[:-1].rstrip()
        lines = body.split('\n')
        safe = sql_safe_line_boundaries(lines)
        markers = {i: match.group(1) for i, line in enumerate(lines)
                   if safe[i] and (match := _MARKER.match(line))}
        inline = {}
        spans = sql_token_spans(lines)
        for i, line in enumerate(lines):
            if i in markers:
                continue
            for kind, start, _end in spans[i]:
                if kind == 'comment' and line[start:].startswith('--'):
                    marker = re.search(r'--\s*>', line[start:])
                    if marker:
                        inline[i] = start + marker.start()
        code = [(i, line[:inline[i]].rstrip() if i in inline else line)
                for i, line in enumerate(lines) if i not in markers]
        return lines, safe, markers, code, terminated, inline

    _old_lines, _safe, _markers, before, _terminated, _inline = split(original)
    lines, safe, markers, after, terminated, inline = split(rewritten)
    if not after:
        return rewritten

    # Track valid existing paired comments separately from single-line notes.
    paired, singles, stack = [], set(), []
    logical = 0
    for physical in range(len(lines)):
        if physical in markers:
            text = markers[physical]
            if (title := _title(text, _START_SUFFIXES)) is not None:
                stack.append((title, logical))
            elif (title := _title(text, _END_SUFFIXES)) is not None:
                if stack and stack[-1][0] == title:
                    _note, start = stack.pop()
                    paired.append((start, logical))
            elif logical:
                singles.add(logical - 1)
        else:
            if physical in inline:
                singles.add(logical)
            logical += 1

    regions = []
    matcher = SequenceMatcher(None, [line for _i, line in before],
                             [line for _i, line in after], autojunk=True)
    for tag, a, b, start, end in matcher.get_opcodes():
        if tag == 'equal':
            continue
        # A removal has no output line; annotate the adjacent surviving SQL.
        if start == end:
            start = max(0, start - 1)
            end = start + 1
        multiple = b - a > 1 or end - start > 1
        if any(left <= start and end <= right for left, right in paired):
            continue
        if not multiple and start in singles:
            continue
        first, last = after[start][0], after[end - 1][0] + 1
        while first > 0 and not safe[first]:
            first -= 1
        while last < len(lines) and not safe[last]:
            last += 1
        if not safe[first] or not safe[last]:
            # An unterminated lexical token must not receive inserted comments.
            continue
        multiple = multiple or last - first > 1
        if regions and first <= regions[-1][1]:
            left, right, _multi = regions.pop()
            regions.append((left, max(last, right), True))
        else:
            regions.append((first, last, multiple))

    if not regions:
        return rewritten
    insertions = {}
    for first, last, multiple in regions:
        indent = re.match(r'\s*', lines[first]).group()
        # These labels describe the observed diff, without inventing a tuning rationale.
        if multiple:
            insertions.setdefault(first, []).append(indent + '-- > ' + msg('AI 추천 SQL 변경(시작)'))
            insertions.setdefault(last, []).append(indent + '-- > ' + msg('AI 추천 SQL 변경(끝)'))
        else:
            lines[first] = lines[first].rstrip() + ' -- > ' + msg('AI 추천 SQL 변경')
    result = []
    for i in range(len(lines) + 1):
        result.extend(insertions.get(i, ()))
        if i < len(lines):
            result.append(lines[i])
    if terminated:
        result.append(';')
    return '\n'.join(result)
