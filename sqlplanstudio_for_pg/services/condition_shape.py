"""액세스 패스 조건의 '모양'(같은 패스끼리 묶는 기준). DB·Qt에 의존하지 않는다.

계획 조건에서 테이블 별칭·형변환·바인드 번호만 지우고 의미(컬럼·연산자·값의 출처)는 남긴다.
- `(tf.symbol)::text = (t1.symbol)::text` → `symbol = (J)`   (우변이 다른 별칭의 컬럼 = 조인 값)
- `(tf.symbol)::text = $1`                → `symbol = ?`     (바인드 값)
- `p_12.prc_dt >= $6`                     → `prc_dt >= ?`
- `substring((tf.yq)::text, …) >= ($1 + $50)` → `yq(expr) >= ?`  (좌변이 식이면 쓰인 컬럼만)
- 그 밖의 항(OR, IS NULL, 함수 등)은 같은 규칙(별칭·형변환 제거, $n → ?)으로 글만 다듬는다.
"""

from __future__ import annotations

import re

_TERM_OP = re.compile(r"\s(=|<>|!=|<=|>=|<|>|~<=~|~<~|~>=~|~>~|~~\*?|!~~\*?|@>|<@|&&|@@)\s")
JOIN = "(J)"
PARAM = "?"
_PARAM = re.compile(r"\$\d+")
_CAST = re.compile(r'::\s*(?:"[^"]+"|[A-Za-z_][A-Za-z0-9_]*(?:\s+(?:varying|precision|zone|without|with|time))*)'
                   r'(?:\s*\(\s*\d+(?:\s*,\s*\d+)?\s*\))?(?:\[\])*')
_QUALIFIED = re.compile(r'(?<![\w."$])("?[A-Za-z_][\w$]*"?)\.("(?:[^"]|"")+"|[A-Za-z_][\w$]*)(?!\s*\()')
_STRING = re.compile(r"'(?:[^']|'')*'")


def split_and_terms(text: str) -> list[str]:
    """최상위 AND로 나눈 조건 항(바깥 괄호 제거). 문자열 리터럴 안의 AND는 나누지 않는다."""
    body = _strip_parens(text.strip())
    terms, depth, start, i, quote = [], 0, 0, 0, False
    upper = body.upper()
    while i < len(body):
        ch = body[i]
        if ch == "'":
            quote = not quote
        elif not quote:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            elif depth == 0 and upper.startswith(" AND ", i):
                terms.append(body[start:i])
                i += 5
                start = i
                continue
        i += 1
    terms.append(body[start:])
    return [_strip_parens(term.strip()) for term in terms if term.strip()]


def _strip_parens(text: str) -> str:
    while text.startswith("(") and text.endswith(")") and _balanced_outer(text):
        text = text[1:-1].strip()
    return text


def _balanced_outer(text: str) -> bool:
    depth, quote = 0, False
    for index, ch in enumerate(text):
        if ch == "'":
            quote = not quote
        elif not quote:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0 and index != len(text) - 1:
                    return False
    return depth == 0


_TRAILING_CAST = re.compile(r'::\s*(?:"[^"]+"|[A-Za-z_][A-Za-z0-9_ .]*?)\s*(?:\(\s*\d+(?:\s*,\s*\d+)?\s*\))?\s*(?:\[\])*\s*$')


def _identifier(text: str) -> str | None:
    """`a.col`, `"Col"`, `col`, `(a.col)::text` → 컬럼 이름(따옴표 해제). 식이면 None.

    계획 조건의 형변환 표기(예: varchar 컬럼의 `(o.mbr_id)::text`)는 인덱스가 그대로 쓰는 형태이므로 벗겨낸다."""
    text = _strip_parens(text.strip())
    while True:
        stripped = _TRAILING_CAST.sub("", text)
        if stripped == text:
            break
        text = _strip_parens(stripped.strip())
    parts = re.findall(r'"((?:[^"]|"")*)"|([A-Za-z_\x80-￿][A-Za-z0-9_$\x80-￿]*)', text)
    rebuilt = ".".join(f'"{q}"' if q else u for q, u in parts)
    if not parts or rebuilt.replace('""', '"') != text.replace('""', '"').replace(" ", ""):
        return None
    quoted, plain = parts[-1]
    return quoted.replace('""', '"') if quoted else plain.lower()


def shape(text: str | None) -> str | None:
    """조건 원문 → 모양. 비어 있으면 None."""
    if not text or not text.strip():
        return None
    return " AND ".join(_term_shape(term) for term in split_and_terms(text))


def _top_operator(term: str):
    """괄호 바깥(깊이 0)에 있는 첫 비교 연산자."""
    masked = _mask_strings(term)
    for match in _TERM_OP.finditer(masked):
        head = masked[:match.start()]
        if head.count("(") == head.count(")"):
            return match
    return None


def _has_top_or(term: str) -> bool:
    masked, depth = _mask_strings(term).upper(), 0
    for index, ch in enumerate(masked):
        depth += (ch == "(") - (ch == ")")
        if depth == 0 and masked.startswith(" OR ", index):
            return True
    return False


def _term_shape(term: str) -> str:
    match = _top_operator(term)
    if match is None or _has_top_or(term):
        text = _tidy(term)
        return f"({text})" if _has_top_or(term) else text       # AND로 이을 때 우선순위가 보이게
    left, op, right = term[:match.start()], match.group(1), term[match.end():]
    column = _identifier(left)
    left_text = column if column else _expression_label(left)
    value = _value_shape(right, _aliases(left))
    if right.strip().upper().startswith("ANY") and value in (JOIN, PARAM):
        value = f"ANY({value})"
    return f"{left_text} {op} {value}"


def _value_shape(right: str, own: set[str]) -> str:
    """우변: 다른 별칭의 컬럼이 있으면 (J), 바인드만 있으면 ?, 같은 테이블 컬럼·상수는 다듬은 글."""
    others = {alias for alias, _col in _QUALIFIED.findall(_mask_strings(right))} - own
    if others:
        return JOIN
    if _PARAM.search(_mask_strings(right)):
        return PARAM
    return _tidy(right)


def _expression_label(text: str) -> str:
    columns = []
    for _alias, name in _QUALIFIED.findall(_mask_strings(text)):
        name = name.strip('"')
        if name not in columns:
            columns.append(name)
    return f"{','.join(columns)}(expr)" if columns else _tidy(text)


def _aliases(text: str) -> set[str]:
    return {alias for alias, _col in _QUALIFIED.findall(_mask_strings(text))}


def _tidy(text: str) -> str:
    """별칭 제거, 형변환 제거, $n → ?, 군더더기 괄호·공백 정리(문자열 리터럴은 그대로)."""
    pieces, last = [], 0
    for literal in _STRING.finditer(text):
        pieces.append(_tidy_code(text[last:literal.start()]))
        pieces.append(literal.group(0))
        last = literal.end()
    pieces.append(_tidy_code(text[last:]))
    result = "".join(pieces)
    result = re.sub(r"(?<![\w\"])\(\s*([\w\"?]+)\s*\)", r"\1", result)       # (col) → col, 함수 호출 괄호는 그대로
    return re.sub(r"\s+", " ", result).strip()


def _tidy_code(code: str) -> str:
    code = _CAST.sub("", code)
    code = _QUALIFIED.sub(lambda m: m.group(2), code)
    return _PARAM.sub(PARAM, code)


def _mask_strings(text: str) -> str:
    """문자열 리터럴 안을 같은 길이의 공백으로 가려 위치는 유지한다."""
    return _STRING.sub(lambda m: "'" + " " * (len(m.group(0)) - 2) + "'", text)
