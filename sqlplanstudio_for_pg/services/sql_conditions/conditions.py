"""조회 조건 기록: WHERE·ON의 조건을 하나씩 "어느 테이블 컬럼을 무엇과 비교해 찾나"로 남긴다(Access Path(SQL)의 재료).

실행계획과 무관하게 구문만 본다. 인덱스로 쓸 수 있는 자리가 아니면 버리지 않고 blocked에 이유를 남긴다.
- or / not      : OR·NOT 아래의 조건
- operator      : <>, NOT LIKE처럼 찾는 데 쓰지 못하는 연산자
- expression    : 컬럼이 함수·식 안에 있음(형변환만 한 것은 막지 않고 cast에 형을 남김)
- self          : 같은 행의 다른 컬럼과 비교
- unknown       : 비교 상대 컬럼의 소유 테이블을 확인하지 못함
- outer_join    : 외부 조인에서 보존되는 쪽의 ON 조건, 또는 NULL이 채워지는 쪽의 IS NULL
- barrier       : 서브쿼리·CTE의 LIMIT·윈도우·집계 등을 넘지 못함
- correlated    : 상관 서브쿼리 안에서 바깥 테이블 컬럼을 비교(EXISTS·IN은 조인이라 막지 않음)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Iterable, NamedTuple

from common.sql_parser import ast, enums

# 서브쿼리 출력 컬럼에 건 조건이 안쪽 테이블까지 닿는 정도
DIRECT, FILTER, SEALED = 0, 1, 2     # 조인·값 모두 닿음 / 값 조건만 닿음 / 닿지 않음

_KIND = enums.A_Expr_Kind
_FLIP = {"<": ">", ">": "<", "<=": ">=", ">=": "<="}
_BETWEEN = {_KIND.AEXPR_BETWEEN: "BETWEEN", _KIND.AEXPR_BETWEEN_SYM: "BETWEEN",
            _KIND.AEXPR_NOT_BETWEEN: "NOT BETWEEN", _KIND.AEXPR_NOT_BETWEEN_SYM: "NOT BETWEEN"}
_OTHER_KINDS = {_KIND.AEXPR_DISTINCT: "IS DISTINCT FROM", _KIND.AEXPR_NOT_DISTINCT: "IS NOT DISTINCT FROM"}


@dataclass(frozen=True)
class Condition:
    reference_id: str                  # TableReference.reference_id
    attnum: int
    operator: str                      # 이 컬럼이 왼쪽에 있다고 보고 적은 연산자
    purpose: str                       # equality / range / like / null / other
    value: str                         # value(바인드·상수) / join(다른 테이블 컬럼) / subquery / self / unknown
    cast: str | None                   # 컬럼 자체를 형변환해 비교하면 그 형 이름(varchar→text처럼 무해할 수도 있음)
    blocked: str | None                # 찾는 데 쓸 수 없는 이유. None = 쓸 수 있음
    other: tuple[str, int] | None      # join이고 상대가 컬럼 하나면 (reference_id, attnum)
    span: tuple[int, int] | None       # 컬럼 위치(UTF-8 byte)


class Source(NamedTuple):
    """컬럼 이름이 가리키는 곳."""
    ref: Any                           # FROM 항목(analyzer._Ref)
    lineage: Any                       # 기본 테이블 컬럼(table, attnum, reach) 또는 None
    outer: bool                        # 바깥 블록의 FROM 항목


class Scope(NamedTuple):
    """지금 보는 조건의 자리."""
    logic: str = "and"                 # and / or / not
    kept: frozenset = frozenset()      # 외부 조인 ON에서 보존되는 쪽 FROM 항목


# ── 구문 트리 훑기 ──────────────────────────────────────
def _walk(node: Any, into_sublinks: bool) -> Iterable[ast.Node]:
    stack = [node]
    while stack:
        item = stack.pop()
        if isinstance(item, (list, tuple)):
            stack.extend(reversed(item))
            continue
        if not isinstance(item, ast.Node):
            continue
        yield item
        if isinstance(item, ast.SubLink) and not into_sublinks:
            continue
        stack.extend(value for name in reversed(tuple(type(item).__slots__))
                     if isinstance(value := getattr(item, name, None), (ast.Node, list, tuple)))


def _is_column(node: Any) -> bool:
    return isinstance(node, ast.ColumnRef) and bool(node.fields) and not isinstance(node.fields[-1], ast.A_Star)


def _columns(node: Any) -> list[ast.ColumnRef]:
    """식에 쓰인 컬럼(서브쿼리 안은 제외)."""
    return [item for item in _walk(node, False) if _is_column(item)]


def _bare(node: Any) -> tuple[ast.ColumnRef | None, str | None]:
    """형변환만 벗겨 컬럼 하나면 (컬럼, 처음 바꾼 형)."""
    cast = None
    while isinstance(node, ast.TypeCast):
        node, cast = node.arg, node.typeName.names[-1].sval
    return (node, cast) if _is_column(node) else (None, cast)


def cte_is_inlined(cte: ast.CommonTableExpr, statement: Any) -> bool:
    """PostgreSQL 12+: 한 번만 참조하는 CTE는 서브쿼리처럼 펼친다. 이름을 다시 쓴 경우는 세는 쪽(펼치지 않음)으로 본다."""
    if cte.ctematerialized == enums.CTEMaterialize.CTEMaterializeNever:
        return True
    if cte.ctematerialized == enums.CTEMaterialize.CTEMaterializeAlways:
        return False
    uses = sum(isinstance(node, ast.RangeVar) and node.schemaname is None and node.relname == cte.ctename
               for node in _walk(statement, True))
    return uses <= 1


def output_reach(stmt: ast.SelectStmt, lineage_of: Callable[[ast.ColumnRef], Any]) -> Callable[[Any], int]:
    """SELECT 출력 컬럼(계보)에 바깥에서 건 조건이 안쪽 테이블까지 닿는 정도."""
    if stmt.limitCount is not None or stmt.limitOffset is not None or stmt.lockingClause \
            or any(isinstance(item, ast.GroupingSet) for item in stmt.groupClause or ()):
        return lambda _lineage: SEALED

    def keys(items: Any) -> set:
        found = (lineage_of(item) for item in items or () if _is_column(item))
        return {(lineage[0].reference_id, lineage[1]) for lineage in found if lineage is not None}

    named = {window.name: window for window in stmt.windowClause or ()}
    windows = list(named.values())
    for node in _walk((stmt.targetList, stmt.sortClause), False):
        if isinstance(node, ast.FuncCall) and node.over is not None and node.over.name is None:
            windows.append(node.over)
    required = []                            # 조건이 넘어가려면 여기 모두 들어 있어야 한다
    for window in windows:
        base = named.get(window.refname) if window.refname else None
        required.append(keys(window.partitionClause or (base.partitionClause if base is not None else None)))
    distinct_on = [item for item in stmt.distinctClause or () if item is not None]
    if distinct_on:
        required.append(keys(distinct_on))
    simple = not (required or stmt.distinctClause or stmt.groupClause or stmt.havingClause or stmt.sortClause
                  or stmt.withClause)

    def reach(lineage: Any) -> int:
        if any((lineage[0].reference_id, lineage[1]) not in group for group in required):
            return SEALED
        return DIRECT if simple else FILTER

    return reach


# ── 기록 ───────────────────────────────────────────────
class ConditionRecorder:
    """analyzer가 조건 자리에서 부른다. source(ColumnRef, block) → Source | None, span(ColumnRef) → [start, end) | None."""

    def __init__(self, source: Callable[[ast.ColumnRef, Any], Source | None],
                 span: Callable[[ast.ColumnRef], list[int] | None]):
        self._source, self._span = source, span
        self.scope = Scope()
        self.items: list[Condition] = []
        self.untraced = 0              # 기본 테이블 컬럼까지 추적하지 못해 빠진 조건 수

    def comparison(self, node: ast.A_Expr, op: str, block: Any) -> None:
        kind, left, right = node.kind, node.lexpr, node.rexpr
        if kind == _KIND.AEXPR_OP:
            purpose = "equality" if op == "=" else "range" if op in _FLIP else "like" if op == "~~" else "other"
            pairs = [(left, right)]
            if isinstance(left, ast.RowExpr) and isinstance(right, ast.RowExpr) and len(left.args) == len(right.args):
                pairs = list(zip(left.args, right.args))
            for a, b in pairs:
                self._side(a, b, op, purpose, block)
                self._side(b, a, _FLIP.get(op, op), "other" if purpose == "like" else purpose, block)
        elif kind == _KIND.AEXPR_IN:
            members = right if isinstance(right, (list, tuple)) else (right,)
            lefts = left.args if isinstance(left, ast.RowExpr) else (left,)
            for number, item in enumerate(lefts):
                values = [row.args[number] for row in members if isinstance(row, ast.RowExpr)] \
                    if isinstance(left, ast.RowExpr) else members
                self._side(item, values, "IN" if op == "=" else "NOT IN", "equality" if op == "=" else "other", block)
        elif kind in (_KIND.AEXPR_OP_ANY, _KIND.AEXPR_OP_ALL):
            any_of = kind == _KIND.AEXPR_OP_ANY
            self._side(left, right, f"{op} {'ANY' if any_of else 'ALL'}", "equality" if any_of and op == "=" else "other", block)
        elif kind in (_KIND.AEXPR_LIKE, _KIND.AEXPR_ILIKE, _KIND.AEXPR_SIMILAR):
            self._side(left, right, op, "like" if op == "~~" else "other", block)
        elif kind in _BETWEEN:
            self._side(left, right, _BETWEEN[kind], "range" if _BETWEEN[kind] == "BETWEEN" else "other", block)
        elif kind in _OTHER_KINDS:
            self._side(left, right, _OTHER_KINDS[kind], "other", block)
            self._side(right, left, _OTHER_KINDS[kind], "other", block)

    def null_test(self, node: ast.NullTest, block: Any) -> None:
        is_null = node.nulltesttype == enums.NullTestType.IS_NULL
        self._side(node.arg, None, "IS NULL" if is_null else "IS NOT NULL", "null", block)

    def boolean(self, node: ast.ColumnRef, block: Any) -> None:
        """WHERE flag"""
        self._side(node, None, "IS TRUE", "equality", block)

    def equal_join(self, left: Source, right: Source) -> None:
        """USING·NATURAL의 공통 컬럼."""
        for me, other in ((left, right), (right, left)):
            self._add(me, "=", "equality", "join", None, None, other.lineage, None)

    def semi_join(self, node: ast.SubLink, outputs: list, block: Any) -> None:
        """컬럼 IN (SELECT …), 컬럼 op ANY (SELECT …). outputs = 서브쿼리 출력의 계보(모르면 None)."""
        op = node.operName[-1].sval if node.operName else "="
        purpose = "equality" if op == "=" else "other"
        tests = node.testexpr.args if isinstance(node.testexpr, ast.RowExpr) else (node.testexpr,)
        if len(outputs) != len(tests):
            outputs = [None] * len(tests)
        for test, inner in zip(tests, outputs):
            column, cast = _bare(test)
            found = self._columns_of(test, block)
            for item, source in found:
                self._add(source, "IN" if op == "=" else f"{op} ANY", purpose, "join", cast,
                          None if column is not None else "expression", inner, self._span(item))
            if inner is None:
                self.untraced += 1
            elif found:
                outer = found[0][1].lineage if column is not None else None
                self._add(Source(None, inner, False), op, purpose, "join", None, None, outer, None)

    # ── 한쪽 컬럼 ───────────────────────────────────────
    def _columns_of(self, node: Any, block: Any) -> list[tuple[ast.ColumnRef, Source]]:
        found = []
        for item in _columns(node):
            source = self._source(item, block)
            if source is None:
                self.untraced += 1
            else:
                found.append((item, source))
        return found

    def _side(self, node: Any, value: Any, op: str, purpose: str, block: Any) -> None:
        column, cast = _bare(node)
        for item, source in self._columns_of(node, block):
            kind, other = self._value(value, block, source)
            blocked = None if column is not None else "expression"
            if source.outer and not block.semi:
                blocked = blocked or "correlated"
            self._add(source, op, purpose, kind, cast, blocked, other, self._span(item))

    def _value(self, value: Any, block: Any, me: Source) -> tuple[str, Any]:
        """비교 상대의 종류와, 컬럼 하나면 그 계보."""
        columns = _columns(value)
        sources = [self._source(item, block) for item in columns]
        if any(source is not None and source.ref is me.ref for source in sources):
            return "self", None
        linked = [link for link in _walk(value, False) if isinstance(link, ast.SubLink)]
        qualifiers = {name for link in linked for name in self._outside_names(link)}
        if me.ref.alias in qualifiers:
            return "self", None
        if any(source is None for source in sources):
            return "unknown", None
        if sources:
            return "join", sources[0].lineage if _bare(value)[0] is not None else None
        if qualifiers & {ref.alias for ref in block.refs}:
            return "join", None
        return ("subquery" if linked else "value"), None

    @staticmethod
    def _outside_names(link: ast.SubLink) -> set[str]:
        """서브쿼리가 바깥을 참조하며 쓴 별칭(안에서 다시 정의한 이름은 제외)."""
        used, defined = set(), set()
        for node in _walk(link.subselect, True):
            if _is_column(node) and len(node.fields) > 1 and isinstance(node.fields[-2], ast.String):
                used.add(node.fields[-2].sval)
            elif isinstance(node, (ast.RangeVar, ast.RangeSubselect, ast.RangeFunction)):
                defined.add(node.alias.aliasname if node.alias is not None else getattr(node, "relname", None))
        return used - defined

    def _add(self, me: Source, op: str, purpose: str, value: str, cast: str | None, blocked: str | None, other: Any,
             span: list[int] | None) -> None:
        if me.lineage is None:
            self.untraced += 1
            return
        table, attnum, reach = me.lineage
        if self.scope.logic != "and":
            blocked = self.scope.logic
        elif purpose == "other":
            blocked = "operator"
        elif blocked is None:
            if value in ("self", "unknown"):
                blocked = value
            elif me.ref is not None and (me.ref in self.scope.kept or (op == "IS NULL" and me.ref.nullable)):
                blocked = "outer_join"
            elif reach == SEALED or (reach == FILTER and value == "join"):
                blocked = "barrier"
        item = Condition(table.reference_id, attnum, op, purpose, value, cast, blocked,
                         (other[0].reference_id, other[1]) if other is not None else None,
                         tuple(span) if span else None)
        if item not in self.items:
            self.items.append(item)
