"""Compute a read-only SQL diff once, independently of the UI."""

from bisect import bisect_right
from difflib import SequenceMatcher


class SqlDiff:
    def __init__(self, original: str, rewritten: str):
        # Match QPlainTextEdit's displayed newlines without altering applied SQL.
        self.lines = tuple(text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
                           for text in (original, rewritten))
        self.opcodes = SequenceMatcher(None, *self.lines, autojunk=True).get_opcodes()
        self.changes = [entry for entry in self.opcodes if entry[0] != 'equal']
        self._starts = (tuple(entry[1] for entry in self.opcodes),
                        tuple(entry[3] for entry in self.opcodes))

    def corresponding_line(self, side: int, line: int) -> int:
        """Map a scrolled line to the other document in O(log n)."""
        if not self.opcodes:
            return 0
        index = max(0, bisect_right(self._starts[side], line) - 1)
        entry = self.opcodes[index]
        start, end = entry[1:3] if side == 0 else entry[3:5]
        target, target_end = entry[3:5] if side == 0 else entry[1:3]
        offset = (max(0, line - start) * (target_end - target) // (end - start)) if end > start else 0
        return min(max(0, target + offset), len(self.lines[1 - side]) - 1)
