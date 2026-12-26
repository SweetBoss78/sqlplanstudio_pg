"""Cached literal-semicolon statement boundaries, using Qt UTF-16 offsets."""

from bisect import bisect_left, bisect_right
from dataclasses import dataclass


@dataclass(frozen=True)
class StatementRange:
    start: int
    end: int
    first_line: int
    last_line: int


class StatementIndex:
    """Rebuild on edits; cursor lookups never scan the SQL text.

    Every semicolon is a delimiter, including those in comments or strings.
    A caret immediately before a semicolon belongs to the preceding statement.
    The same applies just after it in that line's trailing whitespace.
    The final statement may end at EOF without a semicolon.
    """

    def __init__(self, text: str = '') -> None:
        self._delimiters: list[int] = []
        self._ranges: list[StatementRange | None] = []
        self._line_tail_starts: list[int] = []
        self._line_tail_ends: list[int] = []
        self._line_tail_previous: list[int] = []
        parts = text.split(';')
        offset, line = 0, 0
        for index, part in enumerate(parts):
            terminated = index < len(parts) - 1
            if index:
                tail, newline, _rest = part.partition('\n')
                # Cache only actual line tails: a following semicolon on the
                # same line means this is still between statements, not EOF/EOL.
                if (newline or not terminated) and not tail.strip():
                    self._line_tail_starts.append(offset)
                    self._line_tail_ends.append(offset + len(tail.encode('utf-16-le')) // 2)
                    self._line_tail_previous.append(index - 1)
            units = len(part.encode('utf-16-le')) // 2
            leading = len(part) - len(part.lstrip())
            if part.strip():
                end_text = part if terminated else part.rstrip()
                self._ranges.append(StatementRange(
                    offset + len(part[:leading].encode('utf-16-le')) // 2,
                    offset + len(end_text.encode('utf-16-le')) // 2 + int(terminated),
                    line + part[:leading].count('\n'),
                    line + end_text.count('\n'),
                ))
            else:
                self._ranges.append(None)
            if terminated:
                self._delimiters.append(offset + units)
            offset += units + int(terminated)
            line += part.count('\n')

    def at(self, position: int) -> StatementRange | None:
        tail = bisect_right(self._line_tail_starts, position) - 1
        if tail >= 0 and position <= self._line_tail_ends[tail]:
            return self._ranges[self._line_tail_previous[tail]]
        return self._ranges[bisect_left(self._delimiters, position)]
