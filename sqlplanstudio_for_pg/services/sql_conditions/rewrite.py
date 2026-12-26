"""계획 요청용 SQL 복사본 보정. 원문은 바꾸지 않고, 바뀐 텍스트와 위치 대응표만 만든다.

- 문자열('…', E'…', U&'…'), 달러 인용($tag$…$tag$), 주석(--, /* */ 중첩), 큰따옴표 식별자 안의 `$n`은 건드리지 않는다.
- 형 지정 리터럴 붕괴 보정: `DATE $1` → `$1::date` (허용 목록의 형 이름만).
- EXTRACT 필드 붕괴 보정: `EXTRACT($n FROM x)` → `pg_catalog.date_part($n::text, x)` (같은 의미의 함수 표기).
- GROUP BY 리터럴 복원: 선택 목록의 `to_char(c, $1)`과 GROUP BY의 `to_char(c, 'YYYYMMDD')`가 리터럴 자리만 다르면
  계획 요청에 한해 `$1`을 SQL 안의 그 리터럴로 되돌린다(42803 대응, 데이터 값이 아니라 SQL 자체의 상수).
- 파라미터 형 지정: `$1` → `($1::형)`. 이미 `::`로 형이 지정된 자리는 그대로 둔다.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass

# 형 지정 리터럴로 쓰이는 형 이름(소문자 토큰 열). 긴 것부터 맞춘다.
TYPED_LITERAL_TYPES: tuple[tuple[str, ...], ...] = tuple(sorted((
    ("timestamp", "with", "time", "zone"), ("timestamp", "without", "time", "zone"),
    ("time", "with", "time", "zone"), ("time", "without", "time", "zone"), ("double", "precision"),
    ("date",), ("time",), ("timestamp",), ("timestamptz",), ("timetz",), ("interval",),
    ("numeric",), ("decimal",), ("int",), ("integer",), ("int2",), ("int4",), ("int8",), ("bigint",),
    ("smallint",), ("real",), ("float",), ("float4",), ("float8",), ("text",), ("varchar",), ("char",),
    ("bool",), ("boolean",), ("uuid",), ("json",), ("jsonb",), ("inet",), ("cidr",), ("bytea",),
), key=len, reverse=True))

_PARAM = re.compile(r"\$(\d+)")
_DOLLAR_TAG = re.compile(r"\$([A-Za-z_\x80-￿][A-Za-z0-9_\x80-￿]*)?\$")


@dataclass(frozen=True)
class Token:
    kind: str          # param / ident / qident / string / number / op / punct
    start: int         # 문자 offset
    end: int
    text: str
    number: int | None = None   # param 번호

    @property
    def lower(self) -> str:
        return self.text.lower()


def tokenize(text: str) -> list[Token]:
    """공백·주석을 건너뛴 토큰 열. 형식이 깨진 입력도 끝까지 진행한다(남은 부분은 문자열로 취급)."""
    tokens: list[Token] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
            continue
        if c == "-" and text.startswith("--", i):
            j = text.find("\n", i)
            i = n if j < 0 else j + 1
            continue
        if c == "/" and text.startswith("/*", i):
            depth, j = 1, i + 2
            while j < n and depth:
                if text.startswith("/*", j):
                    depth, j = depth + 1, j + 2
                elif text.startswith("*/", j):
                    depth, j = depth - 1, j + 2
                else:
                    j += 1
            i = j
            continue
        if c == "'" or (c in "eEbBxXnN" and i + 1 < n and text[i + 1] == "'") or \
                (c in "uU" and text.startswith("&'", i + 1)):
            start = i
            backslash = c in "eE"
            j = text.index("'", i) + 1
            while j < n:
                if backslash and text[j] == "\\":
                    j += 2
                    continue
                if text[j] == "'":
                    if j + 1 < n and text[j + 1] == "'":
                        j += 2
                        continue
                    j += 1
                    break
                j += 1
            else:
                j = n
            tokens.append(Token("string", start, j, text[start:j]))
            i = j
            continue
        if c == '"' or (c in "uU" and text.startswith('&"', i + 1)):
            start = i
            j = text.index('"', i) + 1
            while j < n:
                if text[j] == '"':
                    if j + 1 < n and text[j + 1] == '"':
                        j += 2
                        continue
                    j += 1
                    break
                j += 1
            else:
                j = n
            tokens.append(Token("qident", start, j, text[start:j]))
            i = j
            continue
        if c == "$":
            match = _PARAM.match(text, i)
            if match:
                tokens.append(Token("param", i, match.end(), match.group(0), int(match.group(1))))
                i = match.end()
                continue
            tag = _DOLLAR_TAG.match(text, i)
            if tag:
                close = text.find(tag.group(0), tag.end())
                j = n if close < 0 else close + len(tag.group(0))
                tokens.append(Token("string", i, j, text[i:j]))
                i = j
                continue
        if c.isalpha() or c == "_" or ord(c) >= 0x80:
            j = i + 1
            while j < n and (text[j].isalnum() or text[j] in "_$" or ord(text[j]) >= 0x80):
                j += 1
            tokens.append(Token("ident", i, j, text[i:j]))
            i = j
            continue
        if c.isdigit() or (c == "." and i + 1 < n and text[i + 1].isdigit()):
            j = i + 1
            while j < n and (text[j].isalnum() or text[j] in "._"):
                j += 1
            tokens.append(Token("number", i, j, text[i:j]))
            i = j
            continue
        if c in "(),;[]":
            tokens.append(Token("punct", i, i + 1, c))
            i += 1
            continue
        if c == ":" and text.startswith("::", i):
            tokens.append(Token("op", i, i + 2, "::"))
            i += 2
            continue
        if c == ".":
            tokens.append(Token("punct", i, i + 1, c))
            i += 1
            continue
        j = i + 1
        while j < n and text[j] in "+-*/<>=~!@#%^&|`?":
            if text.startswith("--", j) or text.startswith("/*", j):
                break
            j += 1
        tokens.append(Token("op", i, j, text[i:j]))
        i = j
    return tokens


@dataclass(frozen=True)
class TextEdit:
    start: int          # 원래 텍스트 문자 offset [start, end)
    end: int
    replacement: str


class RewrittenText:
    """편집 결과와 '바뀐 텍스트 위치 → 원래 텍스트 위치' 대응. 편집 구간 안의 위치는 편집 시작으로 대응한다."""

    def __init__(self, original: str, edits: list[TextEdit]):
        edits = sorted(edits, key=lambda e: e.start)
        parts, cursor = [], 0
        self._new_starts: list[int] = []
        self._edits = edits
        length = 0
        for edit in edits:
            if edit.start < cursor:
                raise ValueError("overlapping edits")
            parts.append(original[cursor:edit.start])
            length += edit.start - cursor
            self._new_starts.append(length)
            parts.append(edit.replacement)
            length += len(edit.replacement)
            cursor = edit.end
        parts.append(original[cursor:])
        self.original = original
        self.text = "".join(parts)

    @property
    def changed(self) -> bool:
        return bool(self._edits)

    def to_original(self, position: int) -> int:
        index = bisect_right(self._new_starts, position) - 1
        if index < 0:
            return position
        edit = self._edits[index]
        new_start = self._new_starts[index]
        new_end = new_start + len(edit.replacement)
        if position < new_end:
            return edit.start
        return edit.end + (position - new_end)


def _previous_type_phrase(tokens: list[Token], index: int) -> tuple[int, str] | None:
    """tokens[index](param) 바로 앞의 형 이름 토큰 열. (시작 토큰 index, 소문자 형 이름)."""
    for phrase in TYPED_LITERAL_TYPES:
        first = index - len(phrase)
        if first < 0:
            continue
        window = tokens[first:index]
        if all(tok.kind == "ident" and tok.lower == word for tok, word in zip(window, phrase)):
            before = tokens[first - 1] if first > 0 else None
            if before is not None and before.kind == "punct" and before.text == ".":
                continue            # t.date $1 같은 한정 이름은 형이 아니다
            if before is not None and before.kind == "op" and before.text == "::":
                continue
            return first, " ".join(phrase)
    return None


def _extract_source(tokens: list[Token], from_index: int) -> list[Token] | None:
    """EXTRACT(... FROM <식>)의 <식> 토큰 열(닫는 괄호 전까지)."""
    depth, result = 0, []
    for token in tokens[from_index + 1:]:
        if token.text == "(":
            depth += 1
        elif token.text == ")":
            if depth == 0:
                return result
            depth -= 1
        result.append(token)
    return None


def _extract_field_elsewhere(tokens: list[Token], param_index: int) -> str | None:
    """`EXTRACT($n FROM 식)`과 같은 식을 쓰는 다른 `EXTRACT(필드 FROM 식)`의 필드(식별자·문자열)."""
    source = _extract_source(tokens, param_index + 1)
    if not source:
        return None
    fields = set()
    for index in range(2, len(tokens) - 1):
        field = tokens[index]
        if (index == param_index or field.kind not in ("ident", "string") or tokens[index - 1].text != "("
                or tokens[index - 2].kind != "ident" or tokens[index - 2].lower != "extract"
                or tokens[index + 1].kind != "ident" or tokens[index + 1].lower != "from"):
            continue
        other = _extract_source(tokens, index + 1)
        if other is not None and len(other) == len(source) and all(_same_token(a, b) for a, b in zip(source, other)):
            fields.add(field.text)
    return fields.pop() if len(fields) == 1 else None


def repair_typed_literals(text: str) -> tuple[RewrittenText, list[dict]]:
    """정규화로 깨진 문법 보정: `<형> $n` → `$n::<형>`, `EXTRACT($n FROM x)` → `pg_catalog.date_part($n::text, x)`.
    반환: (보정 결과, 보정 내역[{param, kind, type, basis}])."""
    tokens = tokenize(text)
    edits, notes = [], []
    for index, token in enumerate(tokens):
        if token.kind != "param":
            continue
        if (index >= 2 and index + 1 < len(tokens) and tokens[index - 1].text == "("
                and tokens[index - 2].kind == "ident" and tokens[index - 2].lower == "extract"
                and tokens[index + 1].kind == "ident" and tokens[index + 1].lower == "from"):
            field = _extract_field_elsewhere(tokens, index)
            if field is not None:
                # 같은 식의 EXTRACT(필드 FROM 식)이 SQL 안에 있으면 그 필드로 되돌린다(GROUP BY 식과 일치 유지).
                edits.append(TextEdit(token.start, token.end, field))
                note = {"param": token.number, "kind": "extract_field", "type": None, "literal": field,
                        "basis": "extract_field_same_expression", "confidence": "confirmed"}
                if note not in notes:
                    notes.append(note)
                continue
            edits.append(TextEdit(tokens[index - 2].start, tokens[index - 2].end, "pg_catalog.date_part"))
            edits.append(TextEdit(token.start, token.end, f"${token.number}::text"))
            edits.append(TextEdit(tokens[index + 1].start, tokens[index + 1].end, ","))
            note = {"param": token.number, "kind": "extract_field", "type": "text",
                    "basis": "extract_field_syntax", "confidence": "confirmed"}
            if note not in notes:
                notes.append(note)
            continue
        found = _previous_type_phrase(tokens, index)
        if found is None:
            continue
        first, type_name = found
        edits.append(TextEdit(tokens[first].start, token.end, f"${token.number}::{type_name}"))
        notes.append({"param": token.number, "kind": "typed_literal", "type": type_name,
                      "basis": "typed_literal_syntax", "confidence": "confirmed"})
    return RewrittenText(text, edits), notes


_GROUP_END = {"having", "order", "limit", "offset", "window", "union", "intersect", "except", "for", "fetch"}


def _group_by_items(tokens: list[Token]) -> list[list[Token]]:
    """모든 GROUP BY 절의 항목(토큰 열). 괄호 깊이 기준으로 절 끝과 쉼표를 판단한다."""
    items: list[list[Token]] = []
    for index in range(len(tokens) - 1):
        if not (tokens[index].kind == "ident" and tokens[index].lower == "group"
                and tokens[index + 1].kind == "ident" and tokens[index + 1].lower == "by"):
            continue
        depth, current = 0, []
        for token in tokens[index + 2:]:
            if token.text == "(":
                depth += 1
            elif token.text == ")":
                if depth == 0:
                    break
                depth -= 1
            elif depth == 0 and (token.text == ";" or (token.kind == "ident" and token.lower in _GROUP_END)):
                break
            if depth == 0 and token.text == ",":
                if current:
                    items.append(current)
                current = []
                continue
            current.append(token)
        if current:
            items.append(current)
    return items


def _same_token(a: Token, b: Token) -> bool:
    if a.kind != b.kind:
        return False
    return a.lower == b.lower if a.kind == "ident" else a.text == b.text


def restore_group_by_literals(text: str) -> tuple[RewrittenText, list[dict]]:
    """GROUP BY 항목과 리터럴 자리만 `$n`으로 다른 식을 찾아 그 `$n`을 GROUP BY의 리터럴로 되돌린다."""
    tokens = tokenize(text)
    mapping: dict[int, str] = {}
    rejected: set[int] = set()
    for item in _group_by_items(tokens):
        literal_slots = [i for i, tok in enumerate(item) if tok.kind in ("string", "number")]
        if not literal_slots or len(item) < 2:
            continue
        width = len(item)
        for start in range(len(tokens) - width + 1):
            window = tokens[start:start + width]
            if window[0].start == item[0].start:
                continue
            found: dict[int, str] = {}
            for slot, (pattern, actual) in enumerate(zip(item, window)):
                if slot in literal_slots and actual.kind == "param":
                    found[actual.number] = pattern.text
                elif not _same_token(pattern, actual):
                    break
            else:
                for number, literal in found.items():
                    if mapping.get(number, literal) != literal:
                        rejected.add(number)
                    mapping[number] = literal
    mapping = {n: v for n, v in mapping.items() if n not in rejected}
    edits = [TextEdit(tok.start, tok.end, mapping[tok.number]) for tok in tokens
             if tok.kind == "param" and tok.number in mapping]
    notes = [{"param": number, "kind": "group_by_literal", "type": None, "literal": literal,
              "basis": "group_by_expression_match", "confidence": "confirmed"}
             for number, literal in sorted(mapping.items())]
    return RewrittenText(text, edits), notes


def param_tokens(text: str) -> list[Token]:
    return [token for token in tokenize(text) if token.kind == "param"]


def explicitly_cast_params(text: str) -> set[int]:
    """`$n::형`으로 이미 형이 지정된 자리가 있는 파라미터 번호."""
    tokens = tokenize(text)
    result = set()
    for index, token in enumerate(tokens[:-1]):
        if token.kind == "param" and tokens[index + 1].kind == "op" and tokens[index + 1].text == "::":
            result.add(token.number)
    return result


def cast_params(text: str, types: dict[int, str]) -> RewrittenText:
    """지정한 파라미터의 형 미지정 자리마다 `($n::형)`. 형 이름은 호출 전에 검증돼 있어야 한다."""
    tokens = tokenize(text)
    edits = []
    for index, token in enumerate(tokens):
        if token.kind != "param" or token.number not in types:
            continue
        following = tokens[index + 1] if index + 1 < len(tokens) else None
        if following is not None and following.kind == "op" and following.text == "::":
            continue
        edits.append(TextEdit(token.start, token.end, f"(${token.number}::{types[token.number]})"))
    return RewrittenText(text, edits)


def strip_statement_end(text: str) -> str:
    """끝의 공백·세미콜론 제거(본문 중간은 건드리지 않음)."""
    tokens = tokenize(text)
    end = len(text)
    while tokens and tokens[-1].kind == "punct" and tokens[-1].text == ";":
        end = tokens[-1].start
        tokens.pop()
    return text[:end].rstrip()
