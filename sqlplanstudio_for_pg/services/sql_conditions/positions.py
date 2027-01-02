"""구문 트리의 위치(문자 offset) → UTF-8 byte [start, end) 변환과 식별자 끝 위치 계산.

원문을 바꾸거나 재포맷하지 않는다. 위치는 저장·표시하는 바로 그 원문 기준이다.
"""

from __future__ import annotations

from bisect import bisect_right


class ByteOffsets:
    """문자 offset → UTF-8 byte offset. ASCII 원문은 그대로 같은 값이다."""

    def __init__(self, text: str):
        self.text = text
        self._ascii = text.isascii()
        if self._ascii:
            self._starts: list[int] = []
            self._extra: list[int] = []
            return
        # 비ASCII 문자 위치와 그 이전까지 누적된 추가 byte 수(희소 표)
        starts, extra, total = [], [], 0
        for index, char in enumerate(text):
            code = ord(char)
            if code >= 0x80:
                total += (2 if code < 0x800 else 3 if code < 0x10000 else 4) - 1
                starts.append(index + 1)
                extra.append(total)
        self._starts, self._extra = starts, extra

    def byte(self, char_offset: int) -> int:
        if self._ascii:
            return char_offset
        position = bisect_right(self._starts, char_offset)
        return char_offset + (self._extra[position - 1] if position else 0)

    def span(self, start_char: int, end_char: int) -> list[int]:
        return [self.byte(start_char), self.byte(end_char)]


def _identifier_end(text: str, index: int) -> int | None:
    """index에서 시작하는 식별자 하나의 끝(문자 offset). 식별자가 아니면 None."""
    length = len(text)
    if index >= length:
        return None
    char = text[index]
    if char == '"':
        position = index + 1
        while position < length:
            if text[position] == '"':
                if position + 1 < length and text[position + 1] == '"':
                    position += 2
                    continue
                return position + 1
            position += 1
        return None
    if char.isalpha() or char == "_" or ord(char) >= 0x80:
        position = index + 1
        while position < length and (text[position].isalnum() or text[position] in "_$" or ord(text[position]) >= 0x80):
            position += 1
        return position
    return None


def name_chain_end(text: str, start: int, parts: int | None = None) -> int:
    """start부터 `a.b.c` 형태(공백 허용, 따옴표 식별자 포함) 이름의 끝 문자 offset.

    parts를 주면 그 개수만큼만 읽는다. 해석할 수 없으면 start+1(최소 1문자)로 둔다.
    """
    end = _identifier_end(text, start)
    if end is None:
        return min(start + 1, len(text))
    count = 1
    while parts is None or count < parts:
        position = end
        while position < len(text) and text[position].isspace():
            position += 1
        if position >= len(text) or text[position] != ".":
            break
        position += 1
        while position < len(text) and text[position].isspace():
            position += 1
        if position < len(text) and text[position] == "*":
            end = position + 1
            break
        next_end = _identifier_end(text, position)
        if next_end is None:
            break
        end = next_end
        count += 1
    return end


class MappedOffsets:
    """보정한 텍스트의 문자 위치를 원문 문자 위치로 되돌린 뒤 원문 UTF-8 byte로 바꾼다."""

    def __init__(self, original: str, to_original):
        self._bytes = ByteOffsets(original)
        self._map = to_original

    def byte(self, char_offset: int) -> int:
        return self._bytes.byte(self._map(char_offset))

    def span(self, start_char: int, end_char: int) -> list[int]:
        return [self.byte(start_char), self.byte(end_char)]
