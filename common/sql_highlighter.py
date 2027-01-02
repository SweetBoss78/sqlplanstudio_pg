"""Incremental PostgreSQL coloring, independent of editor fonts and selections."""

import re

from PySide6.QtGui import QColor, QSyntaxHighlighter, QTextCharFormat

from .ui_theme import on_theme_changed, theme_color


_KEYWORDS = frozenset('''
ALL ALTER ANALYZE AND ANY ARRAY AS ASC AT AUTHORIZATION BEGIN BETWEEN BIGINT
BOOLEAN BOTH BY CALL CASCADE CASE CAST CHAR CHARACTER CHECK COLLATE COLUMN
COMMIT CONCURRENTLY CONFLICT CONSTRAINT CREATE CROSS CURRENT_DATE CURRENT_TIME
CURRENT_TIMESTAMP CURRENT_USER DATABASE DATE DAY DEC DECIMAL DEFAULT DELETE DESC
DISTINCT DO DOUBLE DROP ELSE END ESCAPE EXCEPT EXCLUDE EXISTS EXPLAIN FALSE FETCH
FILTER FIRST FLOAT FOLLOWING FOR FOREIGN FROM FULL GENERATED GRANT GROUP GROUPING
GROUPS HAVING HOUR IDENTITY ILIKE IN INCLUDE INDEX INNER INSERT INT INTEGER
INTERSECT INTERVAL INTO IS ISNULL JOIN KEY LAST LATERAL LEADING LEFT LIKE LIMIT
LOCALTIME LOCALTIMESTAMP LOCK MATERIALIZED MINUTE MONTH NATURAL NEXT NO NOT
NOTHING NOTNULL NULL NULLS NUMERIC OF OFFSET ON ONLY OR ORDER OTHERS OUTER OVER
OVERLAPS PARTITION PRECISION PRECEDING PRIMARY RANGE REAL RECURSIVE REFERENCES
RETURNING REVOKE RIGHT ROLLBACK ROLLUP ROW ROWS SECOND SELECT SESSION_USER SET
SETS SHARE SIMILAR SMALLINT SOME SYMMETRIC TABLE TABLESAMPLE THEN TIES TIME
TIMESTAMP TO TRAILING TRANSACTION TRIGGER TRUE TRUNCATE UNBOUNDED UNION UNIQUE
UNKNOWN UPDATE USING VALUES VARCHAR VARIADIC VERBOSE VIEW WHEN WHERE WINDOW
WITH WITHIN WITHOUT YEAR ZONE
'''.split())
_WORD = re.compile(r'[^\W\d][\w$]*', re.UNICODE)
_NUMBER = re.compile(r'(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?')
_PARAMETER = re.compile(r'\$\d+')
_DOLLAR = re.compile(r'\$(?:[^\W\d]\w*)?\$', re.UNICODE)
_NORMAL = ('normal', '')


def _scan(text, state):
    """Return Python-indexed spans and lexical state for the next text block."""
    spans = []
    index, length = 0, len(text)
    while index < length:
        start = index
        if state == _NORMAL:
            if text.startswith('--', index):
                spans.append(('comment', index, length))
                break
            if text.startswith('/*', index):
                state = ('comment', 1)
                index += 2
            elif text[index:index + 2].upper() == "E'":
                state = ('escaped', "'")
                index += 2
            elif text[index] in "'\"":
                state = ('string' if text[index] == "'" else 'identifier', text[index])
                index += 1
            else:
                match = _DOLLAR.match(text, index)
                if match:
                    state = ('dollar', match.group())
                    index = match.end()
                else:
                    match = _PARAMETER.match(text, index)
                    if match:
                        spans.append(('parameter', index, match.end()))
                        index = match.end()
                        continue
                    match = _WORD.match(text, index)
                    if match:
                        if match.group().upper() in _KEYWORDS:
                            spans.append(('keyword', index, match.end()))
                        index = match.end()
                        continue
                    match = _NUMBER.match(text, index)
                    if match:
                        spans.append(('number', index, match.end()))
                        index = match.end()
                        continue
                    index += 1
                    continue
        kind, value = state
        if kind == 'comment':
            depth = value
            while index < length:
                if text.startswith('/*', index):
                    depth += 1
                    index += 2
                elif text.startswith('*/', index):
                    depth -= 1
                    index += 2
                    if depth == 0:
                        break
                else:
                    index += 1
            state = ('comment', depth) if depth else _NORMAL
            spans.append(('comment', start, index))
        elif kind == 'dollar':
            end = text.find(value, index)
            if end < 0:
                index = length
            else:
                index = end + len(value)
                state = _NORMAL
            spans.append(('string', start, index))
        else:
            while index < length:
                if kind == 'escaped' and text[index] == '\\':
                    index = min(length, index + 2)
                elif text[index] == value:
                    index += 1
                    if index < length and text[index] == value:
                        index += 1
                    else:
                        state = _NORMAL
                        break
                else:
                    index += 1
            if kind != 'identifier':
                spans.append(('string', start, index))
    return spans, state


def sql_token_spans(lines):
    """Expose the same lexer for rich-text SQL views, without parsing prose."""
    state, result = _NORMAL, []
    for line in lines:
        spans, state = _scan(line, state)
        result.append(tuple(spans))
    return tuple(result)


def sql_safe_line_boundaries(lines):
    """Return boundaries outside multiline strings, identifiers and comments."""
    state, boundaries = _NORMAL, [True]
    for line in lines:
        _spans, state = _scan(line, state)
        boundaries.append(state == _NORMAL)
    return tuple(boundaries)


class SqlSyntaxHighlighter(QSyntaxHighlighter):
    def __init__(self, document):
        super().__init__(document)
        self._state_ids = {_NORMAL: 0}
        self._states = {0: _NORMAL}
        self._formats = {}
        self._refresh_theme()
        on_theme_changed(self, self._refresh_theme)

    def _refresh_theme(self):
        for kind in ('keyword', 'string', 'number', 'comment', 'parameter'):
            format_ = QTextCharFormat()
            format_.setForeground(QColor(theme_color('sql_' + kind)))
            self._formats[kind] = format_
        self.rehighlight()

    def highlightBlock(self, text):
        spans, state = _scan(text, self._states.get(self.previousBlockState(), _NORMAL))
        if state not in self._state_ids:
            state_id = len(self._state_ids)
            self._state_ids[state] = state_id
            self._states[state_id] = state
        self.setCurrentBlockState(self._state_ids[state])
        # Qt text offsets count UTF-16 code units, including surrogate pairs.
        offsets = [0]
        for character in text:
            offsets.append(offsets[-1] + (2 if ord(character) > 0xffff else 1))
        for kind, start, end in spans:
            self.setFormat(offsets[start], offsets[end] - offsets[start], self._formats[kind])
