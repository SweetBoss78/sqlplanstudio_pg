"""pglast 기반 SQL 구문 분석: 블록·별칭·CTE·서브쿼리 이름 공간, 테이블/컬럼 해석, 조인 관측, 컬럼 사용 목적.

원칙(SQL 수집 및 분석 정책):
- 원문을 바꾸지 않는다. 위치는 UTF-8 byte [start, end).
- 스키마가 없는 이름은 현재 DB에서 유일할 때만 확정하고, 여러 스키마에 있으면 해석기가 실행자 경로로 고른 것은
  inferred_search_path(추정), 고르지 못한 것은 ambiguous_search_path로 남긴다.
- 뷰·함수 내부를 추측해 전개하지 않는다. 확인하지 못한 컬럼에 임의 ID를 만들지 않는다.
- AND 문맥은 conjunctive, OR/NOT 아래는 not_inferred로 표시한다(탐색 키로 가정하지 않음).
- 함수·형변환으로 감싼 조인 컬럼은 transformed=true로 남긴다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from common.i18n import msg
from typing import Any, NamedTuple, Protocol

from pglast import ast, enums, parse_sql
from pglast.parser import ParseError

from .conditions import DIRECT, SEALED, Condition, ConditionRecorder, Scope, Source, cte_is_inlined, output_reach
from .positions import ByteOffsets, MappedOffsets, name_chain_end
from .rewrite import repair_typed_literals

PARSER_ID = "pglast"
MAX_SQL_BYTES = 32 * 1024 * 1024
MAX_VISITS = 200_000
MAX_DEPTH = 64
MAX_UNRESOLVED = 2000

USAGES = ("select", "write", "filter", "join", "group_by", "order_by", "having", "equality", "range", "like",
          "null_test")
SUPPORTED = {"SelectStmt": "select", "InsertStmt": "insert", "UpdateStmt": "update", "DeleteStmt": "delete"}
_RANGE_OPS = {"<", ">", "<=", ">="}
_LIKE_OPS = {"~~", "!~~", "~~*", "!~~*"}
_JOIN_TYPES = {enums.JoinType.JOIN_INNER: "inner", enums.JoinType.JOIN_LEFT: "left",
               enums.JoinType.JOIN_RIGHT: "right", enums.JoinType.JOIN_FULL: "full"}


def returning_items(stmt) -> tuple:
    """RETURNING 식 목록. pglast 8(PG18 문법)은 returningClause.exprs, 이전 판은 returningList."""
    clause = getattr(stmt, "returningClause", None)
    if clause is not None:
        return tuple(getattr(clause, "exprs", None) or ())
    return tuple(getattr(stmt, "returningList", None) or ())


def parser_version() -> str:
    import pglast
    return f"pglast-{pglast.__version__}"


# ── 이름 해석 인터페이스 ─────────────────────────────────
INFERRED = "inferred_search_path"     # 실행자의 기본 search_path로 고른 이름(추정)


@dataclass(frozen=True)
class Resolution:
    status: str                      # resolved / inferred_search_path / ambiguous_search_path / not_found
    oid: int | None = None
    schema_name: str | None = None
    relkind: str | None = None
    candidates: tuple[str, ...] = ()


class Resolver(Protocol):
    def resolve(self, schema: str | None, name: str) -> Resolution: ...

    def columns(self, oid: int) -> dict[str, int] | None: ...


# ── 결과 ───────────────────────────────────────────────
@dataclass
class ColumnUse:
    attnum: int
    name: str
    usages: set[str] = field(default_factory=set)
    spans: list[list[int]] = field(default_factory=list)
    contexts: set[str] = field(default_factory=set)


@dataclass
class TableReference:
    reference_id: str
    block_id: str
    schema_name: str | None
    table_name: str
    alias: str | None
    status: str                       # Resolution.status와 같음
    oid: int | None = None
    relkind: str | None = None
    roles: set[str] = field(default_factory=set)
    table_spans: list[list[int]] = field(default_factory=list)
    columns: dict[int, ColumnUse] = field(default_factory=dict)
    candidates: tuple[str, ...] = ()


@dataclass
class JoinObservation:
    left: str                          # reference_id
    left_attnum: int
    right: str
    right_attnum: int
    operator: str
    join_type: str                     # inner/left/right/full/where/using/natural/semi
    transformed: bool
    span: list[int] | None
    context: str                       # conjunctive / not_inferred


@dataclass
class Unresolved:
    kind: str
    text: str
    reason: str
    span: list[int] | None = None


@dataclass
class QueryAnalysis:
    status: str                        # success / failed / skipped
    statement_type: str = "unknown"
    error_code: str | None = None
    message: str | None = None
    references: list[TableReference] = field(default_factory=list)
    joins: list[JoinObservation] = field(default_factory=list)
    unresolved: list[Unresolved] = field(default_factory=list)
    unresolved_total: int = 0
    partial: bool = False
    syntax_repairs: list[dict] = field(default_factory=list)   # 형 지정 리터럴 붕괴 보정 후 분석한 경우
    conditions: list[Condition] = field(default_factory=list)  # 조회 조건(sql/conditions.py). Snapshot 근거 파일에는 쓰지 않는다
    conditions_untraced: int = 0       # 기본 테이블 컬럼까지 추적하지 못해 빠진 조건 수

    def add_unresolved(self, item: Unresolved) -> None:
        self.unresolved_total += 1
        if len(self.unresolved) < MAX_UNRESOLVED:
            self.unresolved.append(item)

    @property
    def unresolved_truncated(self) -> bool:
        return self.unresolved_total > len(self.unresolved)


# ── 내부 이름 공간 ─────────────────────────────────────
class _Lineage(NamedTuple):
    table: TableReference
    attnum: int
    reach: int = DIRECT                 # 이 이름에 건 조건이 기본 테이블까지 닿는 정도(conditions.py)

    def within(self, reach: int) -> "_Lineage":
        return self if reach <= self.reach else self._replace(reach=reach)


@dataclass(eq=False)
class _Ref:
    kind: str                           # table / derived / function / unknown
    alias: str
    table: TableReference | None = None
    columns: dict[str, int] | None = None              # table: 이름→attnum (None=모름)
    derived: dict[str, _Lineage | None] | None = None  # derived: 출력 이름→계보 (None=모름)
    nullable: bool = False              # 외부 조인에서 NULL이 채워지는 쪽


@dataclass(eq=False)
class _Block:
    block_id: str
    parent: "_Block | None"
    refs: list[_Ref] = field(default_factory=list)
    ctes: dict[str, dict[str, _Lineage | None] | None] = field(default_factory=dict)
    output_names: set[str] = field(default_factory=set)
    semi: bool = False                  # AND 자리의 EXISTS·IN 서브쿼리(조인으로 풀린다)

    def chain(self):
        block = self
        while block is not None:
            yield block
            block = block.parent

    def find_cte(self, name: str):
        for block in self.chain():
            if name in block.ctes:
                return True, block.ctes[name]
        return False, None


class _Abort(Exception):
    pass


def _sval(node: Any) -> str | None:
    return node.sval if isinstance(node, ast.String) else None


def _op_name(names: Any) -> str:
    if not names:
        return ""
    return _sval(names[-1]) or ""


class SqlAnalyzer:
    def __init__(self, text: str, resolver: Resolver, offsets=None):
        """text: 분석할 텍스트. offsets: 위치를 원문 byte로 바꾸는 변환기(기본: text 자체 기준)."""
        self.text = text
        self.resolver = resolver
        self.offsets = offsets or ByteOffsets(text)
        self.result = QueryAnalysis("success")
        self._visits = 0
        self._block_seq = 0
        self._ref_seq = 0
        self._conditions = ConditionRecorder(self._source, lambda node: self._span_of(node.location, len(node.fields)))

    # ── 진입 ────────────────────────────────────────────
    def analyze(self) -> QueryAnalysis:
        if len(self.text.encode("utf-8")) > MAX_SQL_BYTES:
            return QueryAnalysis("failed", error_code="too_large", message=msg('SQL이 구문 분석 한도(32MB)를 넘습니다.'))
        try:
            statements = parse_sql(self.text)
        except ParseError as error:
            return QueryAnalysis("failed", error_code="syntax_error", message=str(error)[:500])
        except RecursionError:
            return QueryAnalysis("failed", error_code="nesting_limit", message=msg('구문 중첩이 너무 깊습니다.'))
        supported = []
        for raw in statements:
            stmt = raw.stmt
            # OSLER와 달리 EXPLAIN 안의 문장도 분석한다(Column Usage와 같은 SQL을 대상으로 하기 위해).
            while isinstance(stmt, (ast.PrepareStmt, ast.ExplainStmt)):
                stmt = stmt.query        # 내부 문장은 파싱만 한다(실행하지 않음).
            if type(stmt).__name__ in SUPPORTED:
                supported.append(stmt)
        if not supported:
            kind = type(statements[0].stmt).__name__ if statements else "empty"
            return QueryAnalysis("skipped", statement_type="other", error_code="unsupported_statement",
                                 message=kind)
        self.result.statement_type = SUPPORTED[type(supported[0]).__name__]
        try:
            for stmt in supported:
                self._statement(stmt, None)
        except _Abort:
            return QueryAnalysis("failed", statement_type=self.result.statement_type, error_code="complexity_limit",
                                 message=msg('방문 노드가 한도({p0:,})를 넘었습니다.', p0=MAX_VISITS))
        except RecursionError:
            return QueryAnalysis("failed", statement_type=self.result.statement_type, error_code="nesting_limit",
                                 message=msg('구문 중첩이 너무 깊습니다.'))
        self.result.conditions = self._conditions.items
        self.result.conditions_untraced = self._conditions.untraced
        return self.result

    # ── 공통 ────────────────────────────────────────────
    def _visit(self) -> None:
        self._visits += 1
        if self._visits > MAX_VISITS:
            raise _Abort()

    @staticmethod
    def _cte_scope(block: _Block) -> _Block:
        """같은 수준의 CTE와 바깥 블록은 보이지만 형제 FROM 항목은 보이지 않는 이름 공간."""
        return _Block(block.block_id, block.parent, ctes=block.ctes)

    def _new_block(self, parent: _Block | None) -> _Block:
        block = _Block(f"b{self._block_seq}", parent)
        self._block_seq += 1
        return block

    def _span_of(self, location: int | None, parts: int | None = None) -> list[int] | None:
        if location is None or location < 0 or location >= len(self.text):
            return None
        end = name_chain_end(self.text, location, parts)
        return self.offsets.span(location, end)

    def _unresolved(self, kind: str, text: str, reason: str, location: int | None = None, parts: int | None = None):
        self.result.partial = True
        self.result.add_unresolved(Unresolved(kind, text, reason, self._span_of(location, parts)))

    # ── 문장 ────────────────────────────────────────────
    def _statement(self, stmt: Any, parent: _Block | None, semi: bool = False) -> list[tuple[str, _Lineage | None]]:
        outside, self._conditions.scope = self._conditions.scope, Scope()      # 안쪽 문장의 조건은 새 자리에서 센다
        try:
            return self._select(stmt, parent, semi) if isinstance(stmt, ast.SelectStmt) else self._write(stmt, parent)
        finally:
            self._conditions.scope = outside

    def _write(self, stmt: Any, parent: _Block | None) -> list[tuple[str, _Lineage | None]]:
        self._visit()
        block = self._new_block(parent)
        self._with(stmt, block)
        if isinstance(stmt, ast.InsertStmt):
            target = self._table_ref(stmt.relation, block, {"write_target"})
            for column in stmt.cols or ():
                self._write_column(target, column.name, column.location)
            if stmt.selectStmt is not None:
                # INSERT 대상은 원본 SELECT의 이름 공간에 보이지 않는다(CTE만 공유).
                self._statement(stmt.selectStmt, self._cte_scope(block))
            self._target_list(returning_items(stmt), block, {"select"})
        elif isinstance(stmt, ast.UpdateStmt):
            target = self._table_ref(stmt.relation, block, {"write_target", "read"})
            for item in stmt.fromClause or ():
                self._from_item(item, block)
            for column in stmt.targetList or ():
                if column.name:
                    self._write_column(target, column.name, column.location)
                self._expr(column.val, block, {"select"}, True, 0)
            self._predicate(stmt.whereClause, block, "filter", True, 0)
            self._target_list(returning_items(stmt), block, {"select"})
        elif isinstance(stmt, ast.DeleteStmt):
            self._table_ref(stmt.relation, block, {"write_target", "read"})
            for item in stmt.usingClause or ():
                self._from_item(item, block)
            self._predicate(stmt.whereClause, block, "filter", True, 0)
            self._target_list(returning_items(stmt), block, {"select"})
        return []

    def _with(self, stmt: Any, block: _Block) -> None:
        clause = stmt.withClause
        if clause is None:
            return
        for cte in clause.ctes or ():
            name = cte.ctename
            if clause.recursive:
                block.ctes[name] = None          # 재귀 CTE: 자기 참조 컬럼 계보는 보장하지 않음
            outputs = self._statement(cte.ctequery, block) if cte.ctequery is not None else []
            columns: dict[str, _Lineage | None] = {}
            reach = DIRECT if cte_is_inlined(cte, stmt) else SEALED
            aliases = [_sval(c) for c in (cte.aliascolnames or ())]
            for position, (out_name, lineage) in enumerate(outputs):
                key = aliases[position] if position < len(aliases) and aliases[position] else out_name
                if key:
                    columns[key] = lineage.within(reach) if lineage is not None else None
            block.ctes[name] = None if clause.recursive and not columns else columns
            if clause.recursive:
                self.result.partial = True

    def _select(self, stmt: ast.SelectStmt, parent: _Block | None, semi: bool) -> list[tuple[str, _Lineage | None]]:
        self._visit()
        if stmt.op is not None and stmt.op != enums.SetOperation.SETOP_NONE:
            block = self._new_block(parent)
            self._with(stmt, block)
            left = self._statement(stmt.larg, block) if stmt.larg is not None else []
            if stmt.rarg is not None:
                self._statement(stmt.rarg, block)
            self._order_by(stmt.sortClause, block)
            return [(name, None) for name, _lineage in left]
        block = self._new_block(parent)
        block.semi = semi
        self._with(stmt, block)
        for item in stmt.fromClause or ():
            self._from_item(item, block)
        for values in stmt.valuesLists or ():
            self._expr(values, block, {"select"}, True, 0)
        outputs = self._target_list(stmt.targetList, block, {"select"})
        self._predicate(stmt.whereClause, block, "filter", True, 0)
        for item in stmt.groupClause or ():
            self._expr(item, block, {"group_by"}, True, 0)
        self._predicate(stmt.havingClause, block, "having", True, 0)
        self._order_by(stmt.sortClause, block)
        for window in stmt.windowClause or ():
            for item in window.partitionClause or ():
                self._expr(item, block, {"group_by"}, True, 0)
            self._order_by(window.orderClause, block)
        for item in stmt.distinctClause or ():
            if item is not None:
                self._expr(item, block, {"select"}, True, 0)
        reach = output_reach(stmt, lambda node: self._peek(node, block))
        return [(name, lineage.within(reach(lineage)) if lineage is not None else None) for name, lineage in outputs]

    def _order_by(self, items: Any, block: _Block) -> None:
        for item in items or ():
            node = item.node if isinstance(item, ast.SortBy) else item
            if isinstance(node, ast.A_Const):
                continue                     # ORDER BY 1 (출력 위치)
            self._expr(node, block, {"order_by"}, True, 0)

    def _target_list(self, targets: Any, block: _Block, usage: set[str]) -> list[tuple[str, _Lineage | None]]:
        outputs = []
        for target in targets or ():
            if not isinstance(target, ast.ResTarget):
                continue
            value = target.val
            lineage = None
            name = target.name
            if isinstance(value, ast.ColumnRef):
                fields = value.fields or ()
                if fields and isinstance(fields[-1], ast.A_Star):
                    outputs.extend(self._star(fields, block, value.location))
                    continue
                lineage = self._column_ref(value, block, usage, True)
                name = name or _sval(fields[-1])
            else:
                self._expr(value, block, usage, True, 0)
            if name:
                block.output_names.add(name)
                outputs.append((name, lineage))
        return outputs

    def _star(self, fields: Any, block: _Block, location: int | None) -> list[tuple[str, _Lineage | None]]:
        """`*`·`a.*`: 출력 계보만 만든다(컬럼 사용 목적은 기록하지 않음)."""
        qualifier = _sval(fields[0]) if len(fields) > 1 else None
        refs = [r for r in block.refs if qualifier is None or r.alias == qualifier]
        outputs: list[tuple[str, _Lineage | None]] = []
        for ref in refs:
            if ref.kind == "table" and ref.columns is not None and ref.table is not None:
                outputs.extend((name, _Lineage(ref.table, attnum)) for name, attnum in sorted(ref.columns.items(), key=lambda x: x[1]))
            elif ref.kind == "derived" and ref.derived is not None:
                outputs.extend(ref.derived.items())
            else:
                self.result.partial = True
        return outputs

    # ── FROM ───────────────────────────────────────────
    def _table_ref(self, rangevar: ast.RangeVar, block: _Block, roles: set[str]) -> _Ref:
        self._visit()
        alias = rangevar.alias.aliasname if rangevar.alias is not None else rangevar.relname
        if rangevar.schemaname is None:
            found, columns = block.find_cte(rangevar.relname)
            if found:
                ref = _Ref("derived", alias, derived=columns)
                block.refs.append(ref)
                return ref
        resolution = self.resolver.resolve(rangevar.schemaname, rangevar.relname)
        self._ref_seq += 1
        table = TableReference(f"r{self._ref_seq}", block.block_id, rangevar.schemaname or resolution.schema_name,
                               rangevar.relname, rangevar.alias.aliasname if rangevar.alias is not None else None,
                               resolution.status, resolution.oid, resolution.relkind, set(roles),
                               candidates=resolution.candidates)
        parts = 2 if rangevar.schemaname else 1
        span = self._span_of(rangevar.location, parts)
        if span:
            table.table_spans.append(span)
        self.result.references.append(table)
        columns = self.resolver.columns(resolution.oid) if resolution.oid is not None else None
        if resolution.oid is None:
            self._unresolved("table", ".".join(filter(None, (rangevar.schemaname, rangevar.relname))),
                             resolution.status, rangevar.location, parts)
        if rangevar.alias is not None and rangevar.alias.colnames and columns is not None:
            # 별칭 컬럼 이름: 정의 순서대로 앞에서부터 바꾼다.
            ordered = sorted(columns.items(), key=lambda x: x[1])
            renamed = dict(ordered)
            for position, item in enumerate(rangevar.alias.colnames):
                new = _sval(item)
                if new and position < len(ordered):
                    renamed.pop(ordered[position][0], None)
                    renamed[new] = ordered[position][1]
            columns = renamed
        ref = _Ref("table", alias, table=table, columns=columns)
        block.refs.append(ref)
        return ref

    def _from_item(self, item: Any, block: _Block) -> list[_Ref]:
        self._visit()
        if isinstance(item, ast.RangeVar):
            return [self._table_ref(item, block, {"read"})]
        if isinstance(item, ast.JoinExpr):
            left = self._from_item(item.larg, block)
            right = self._from_item(item.rarg, block)
            join_type = _JOIN_TYPES.get(item.jointype, "inner")
            kept = {"left": left, "right": right, "full": left + right}.get(join_type, [])     # ON 조건으로 줄지 않는 쪽
            outside = self._conditions.scope
            self._conditions.scope = Scope(kept=frozenset(kept))
            if item.usingClause:
                for name_node in item.usingClause:
                    name = _sval(name_node)
                    if name:
                        self._using_join(name, left, right, "using")
            elif item.isNatural:
                left_names = {n for r in left for n in self._ref_column_names(r)}
                right_names = {n for r in right for n in self._ref_column_names(r)}
                for name in sorted(left_names & right_names):
                    self._using_join(name, left, right, "natural")
            self._predicate(item.quals, block, "filter", True, 0, join_type=join_type)
            self._conditions.scope = outside
            for ref in {"left": right, "right": left, "full": left + right}.get(join_type, []):
                ref.nullable = True
            return left + right
        if isinstance(item, ast.RangeSubselect):
            parent = block if item.lateral else self._cte_scope(block)
            outputs = self._statement(item.subquery, parent)
            alias = item.alias.aliasname if item.alias is not None else "?subquery"
            derived = dict(outputs)
            if item.alias is not None and item.alias.colnames:
                names = [_sval(c) for c in item.alias.colnames]
                derived = {names[i] if i < len(names) and names[i] else name: lineage
                           for i, (name, lineage) in enumerate(outputs)}
            ref = _Ref("derived", alias, derived=derived)
            block.refs.append(ref)
            return [ref]
        if isinstance(item, ast.RangeFunction):
            self._expr(item.functions, block, {"select"}, True, 0)
            alias = item.alias.aliasname if item.alias is not None else "?function"
            ref = _Ref("function", alias)
            block.refs.append(ref)
            return [ref]
        relation = getattr(item, "relation", None)
        if isinstance(relation, ast.RangeVar):
            return [self._table_ref(relation, block, {"read"})]
        self.result.partial = True
        alias = getattr(getattr(item, "alias", None), "aliasname", None) or "?"
        ref = _Ref("unknown", alias)
        block.refs.append(ref)
        return [ref]

    @staticmethod
    def _ref_column_names(ref: _Ref) -> set[str]:
        if ref.kind == "table" and ref.columns is not None:
            return set(ref.columns)
        if ref.kind == "derived" and ref.derived is not None:
            return set(ref.derived)
        return set()

    @classmethod
    def _holder(cls, refs: list[_Ref], name: str) -> _Ref:
        return next(ref for ref in refs if name in cls._ref_column_names(ref))

    def _lineage_in(self, refs: list[_Ref], name: str) -> _Lineage | None | bool:
        """refs 중 name 컬럼을 가진 것이 하나면 계보, 없거나 여러 개·모름이면 False/None."""
        matches = []
        for ref in refs:
            if ref.kind == "table" and ref.columns is not None and name in ref.columns and ref.table is not None:
                matches.append(_Lineage(ref.table, ref.columns[name]))
            elif ref.kind == "derived" and ref.derived is not None and name in ref.derived:
                matches.append(ref.derived[name])
        if len(matches) != 1:
            return False
        return matches[0]

    def _using_join(self, name: str, left: list[_Ref], right: list[_Ref], join_type: str) -> None:
        a = self._lineage_in(left, name)
        b = self._lineage_in(right, name)
        if not a or not b:
            self._unresolved("join_column", name, "using_column_unresolved")
            return
        self._conditions.equal_join(Source(self._holder(left, name), a, False), Source(self._holder(right, name), b, False))
        for table, attnum, _reach in (a, b):
            self._record(table, attnum, {"join", "equality"}, None, "conjunctive")
        self.result.joins.append(JoinObservation(a[0].reference_id, a[1], b[0].reference_id, b[1], "=", join_type,
                                                 False, None, "conjunctive"))

    # ── 컬럼 ────────────────────────────────────────────
    def _record(self, table: TableReference, attnum: int, usage: set[str], span: list[int] | None,
                context: str | None) -> None:
        names = self.resolver.columns(table.oid) if table.oid is not None else None
        name = next((n for n, a in (names or {}).items() if a == attnum), f"#{attnum}")
        use = table.columns.get(attnum)
        if use is None:
            use = table.columns[attnum] = ColumnUse(attnum, name)
        use.usages |= usage
        if span and span not in use.spans:
            use.spans.append(span)
        if context:
            use.contexts.add(context)

    def _write_column(self, target: _Ref, name: str | None, location: int | None) -> None:
        if not name or target.table is None:
            return
        if target.columns is not None and name in target.columns:
            self._record(target.table, target.columns[name], {"write"}, self._span_of(location, 1), None)
        else:
            self._unresolved("column", name, "write_column_unresolved", location, 1)

    def _resolve_column(self, fields: list[str], block: _Block) -> tuple[_Lineage | None, str | None]:
        """(계보, 실패 사유). 출력 별칭 참조처럼 테이블 컬럼이 아닌 경우 (None, None)."""
        if len(fields) == 1:
            name = fields[0]
            for scope in block.chain():
                matches, unknown = [], 0
                for ref in scope.refs:
                    if ref.kind == "table" and ref.columns is not None:
                        if name in ref.columns and ref.table is not None:
                            matches.append(_Lineage(ref.table, ref.columns[name]))
                    elif ref.kind == "derived" and ref.derived is not None:
                        if name in ref.derived:
                            matches.append(ref.derived[name])
                    else:
                        unknown += 1
                if len(matches) > 1:
                    return None, "ambiguous_column"
                if len(matches) == 1:
                    if unknown:
                        return None, "column_owner_uncertain"
                    lineage = matches[0]
                    return (lineage, None) if lineage is not None else (None, "derived_expression")
                if unknown:
                    return None, "column_owner_unknown"
                if name in scope.output_names:
                    return None, None
            return None, "column_not_found"
        qualifier, name = fields[-2], fields[-1]
        schema = fields[-3] if len(fields) >= 3 else None
        for scope in block.chain():
            for ref in reversed(scope.refs):
                if ref.alias != qualifier:
                    continue
                if schema is not None and (ref.table is None or ref.table.schema_name != schema):
                    continue
                if ref.kind == "table":
                    if ref.columns is None or ref.table is None:
                        return None, "table_unresolved"
                    if name not in ref.columns:
                        return None, "column_not_found"
                    return _Lineage(ref.table, ref.columns[name]), None
                if ref.kind == "derived":
                    if ref.derived is None or name not in ref.derived:
                        return None, "derived_column_unknown"
                    lineage = ref.derived[name]
                    return (lineage, None) if lineage is not None else (None, "derived_expression")
                return None, "function_or_unknown_source"
        return None, "qualifier_not_found"

    def _column_ref(self, node: ast.ColumnRef, block: _Block, usage: set[str], conjunctive: bool) -> _Lineage | None:
        fields = node.fields or ()
        if fields and isinstance(fields[-1], ast.A_Star):
            return None
        names = [_sval(f) for f in fields]
        if any(n is None for n in names):
            return None
        lineage, reason = self._resolve_column(names, block)
        if lineage is None:
            if reason:
                self._unresolved("column", ".".join(names), reason, node.location, len(names))
            return None
        self._record(lineage[0], lineage[1], usage, self._span_of(node.location, len(names)),
                     "conjunctive" if conjunctive else "not_inferred")
        return lineage

    def _direct_column(self, node: Any, block: _Block) -> tuple[ast.ColumnRef | None, bool]:
        """비교 한쪽이 컬럼 하나(형변환·함수로 감싼 것 포함)인지. (ColumnRef, transformed)."""
        transformed = False
        for _ in range(MAX_DEPTH):
            if isinstance(node, ast.ColumnRef):
                return node, transformed
            if isinstance(node, ast.TypeCast):
                node, transformed = node.arg, True
                continue
            if isinstance(node, ast.FuncCall):
                columns = [a for a in (node.args or ()) if not isinstance(a, ast.A_Const)]
                if len(columns) != 1:
                    return None, transformed
                node, transformed = columns[0], True
                continue
            if isinstance(node, ast.CollateClause):
                node, transformed = node.arg, True
                continue
            return None, transformed
        return None, transformed

    # ── 식 ──────────────────────────────────────────────
    def _predicate(self, node: Any, block: _Block, base: str, conjunctive: bool, depth: int,
                   join_type: str = "where") -> None:
        if node is None:
            return
        self._visit()
        if depth > MAX_DEPTH:
            self._unresolved("expression", "", "nesting_limit")
            return
        if isinstance(node, ast.BoolExpr):
            keep = conjunctive and node.boolop == enums.BoolExprType.AND_EXPR
            outside = self._conditions.scope
            if outside.logic == "and" and node.boolop != enums.BoolExprType.AND_EXPR:
                self._conditions.scope = outside._replace(logic="or" if node.boolop == enums.BoolExprType.OR_EXPR else "not")
            for arg in node.args or ():
                self._predicate(arg, block, base, keep, depth + 1, join_type)
            self._conditions.scope = outside
            return
        searching = base == "filter"          # HAVING은 집계 뒤의 조건이라 조회에 쓰이지 않는다
        if isinstance(node, ast.A_Expr):
            if searching:
                self._conditions.comparison(node, _op_name(node.name), block)
            self._comparison(node, block, base, conjunctive, depth, join_type)
            return
        if isinstance(node, ast.NullTest):
            if searching:
                self._conditions.null_test(node, block)
            self._expr(node.arg, block, {base, "null_test"}, conjunctive, depth + 1)
            return
        if isinstance(node, ast.SubLink):
            self._sublink(node, block, base, conjunctive, depth, searching)
            return
        if searching and isinstance(node, ast.ColumnRef):
            self._conditions.boolean(node, block)
        self._expr(node, block, {base}, conjunctive, depth + 1)

    def _comparison(self, node: ast.A_Expr, block: _Block, base: str, conjunctive: bool, depth: int,
                    join_type: str) -> None:
        kind = node.kind
        op = _op_name(node.name)
        purpose = None
        if kind in (enums.A_Expr_Kind.AEXPR_OP, enums.A_Expr_Kind.AEXPR_OP_ANY, enums.A_Expr_Kind.AEXPR_OP_ALL):
            purpose = ("equality" if op == "=" else "range" if op in _RANGE_OPS else "like" if op in _LIKE_OPS
                       else None)
        elif kind == enums.A_Expr_Kind.AEXPR_IN:
            purpose = "equality" if op == "=" else None
        elif kind in (enums.A_Expr_Kind.AEXPR_LIKE, enums.A_Expr_Kind.AEXPR_ILIKE):
            purpose = "like"
        elif kind in (enums.A_Expr_Kind.AEXPR_BETWEEN, enums.A_Expr_Kind.AEXPR_NOT_BETWEEN,
                      enums.A_Expr_Kind.AEXPR_BETWEEN_SYM, enums.A_Expr_Kind.AEXPR_NOT_BETWEEN_SYM):
            purpose = "range"
        context = "conjunctive" if conjunctive else "not_inferred"
        if kind == enums.A_Expr_Kind.AEXPR_OP and node.lexpr is not None and node.rexpr is not None:
            left, left_t = self._direct_column(node.lexpr, block)
            right, right_t = self._direct_column(node.rexpr, block)
            if left is not None and right is not None:
                a = self._peek(left, block)
                b = self._peek(right, block)
                if a is not None and b is not None and a[0] is not b[0]:
                    usage = {"join"} | ({purpose} if purpose else set())
                    self._column_ref(left, block, usage, conjunctive)
                    self._column_ref(right, block, usage, conjunctive)
                    span = None
                    if left.location is not None and right.location is not None:
                        low = min(left.location, right.location)
                        high_node = right if right.location >= left.location else left
                        high_end = name_chain_end(self.text, high_node.location, len(high_node.fields or ()))
                        span = self.offsets.span(low, high_end)
                    self.result.joins.append(JoinObservation(a[0].reference_id, a[1], b[0].reference_id, b[1], op,
                                                             join_type, left_t or right_t, span, context))
                    return
        usage = {base} | ({purpose} if purpose else set())
        self._expr(node.lexpr, block, usage, conjunctive, depth + 1)
        self._expr(node.rexpr, block, usage, conjunctive, depth + 1)

    def _peek(self, node: ast.ColumnRef, block: _Block) -> _Lineage | None:
        """기록하지 않고 컬럼 계보만 확인한다(조인 판정용)."""
        fields = node.fields or ()
        if not fields or isinstance(fields[-1], ast.A_Star):
            return None
        names = [_sval(f) for f in fields]
        if any(n is None for n in names):
            return None
        lineage, _reason = self._resolve_column(names, block)
        return lineage

    def _source(self, node: ast.ColumnRef, block: _Block) -> Source | None:
        """컬럼 이름이 가리키는 FROM 항목과 계보(기록하지 않음). 하나로 정해지지 않으면 None."""
        names = [_sval(f) for f in node.fields or ()]
        if not names or any(n is None for n in names):
            return None
        for scope in block.chain():
            if len(names) > 1:
                found = [ref for ref in scope.refs if ref.alias == names[-2]][-1:]
            else:
                found = [ref for ref in scope.refs if names[0] in self._ref_column_names(ref)]
            if len(found) == 1:
                return Source(found[0], self._peek(node, block), scope is not block)
            if found:
                return None
        return None

    def _sublink(self, node: ast.SubLink, block: _Block, base: str, conjunctive: bool, depth: int,
                 searching: bool = False) -> None:
        """searching: WHERE·ON의 AND/OR 항 자리(식 안의 서브쿼리가 아님)."""
        sub = node.subselect
        semi = searching and conjunctive and node.subLinkType in (enums.SubLinkType.EXISTS_SUBLINK,
                                                                  enums.SubLinkType.ANY_SUBLINK)
        is_any = node.subLinkType == enums.SubLinkType.ANY_SUBLINK and node.testexpr is not None
        if (node.subLinkType == enums.SubLinkType.ANY_SUBLINK and node.testexpr is not None
                and isinstance(sub, ast.SelectStmt) and sub.targetList and len(sub.targetList) == 1
                and (sub.op is None or sub.op == enums.SetOperation.SETOP_NONE)):
            outer, transformed = self._direct_column(node.testexpr, block)
            outputs = self._statement(sub, block, semi)
            if searching:
                self._conditions.semi_join(node, [lineage for _name, lineage in outputs], block)
            inner = outputs[0][1] if outputs else None
            outer_lineage = self._peek(outer, block) if outer is not None else None
            context = "conjunctive" if conjunctive else "not_inferred"
            if outer is not None and outer_lineage is not None and inner is not None:
                self._column_ref(outer, block, {base, "join", "equality"}, conjunctive)
                self._record(inner[0], inner[1], {"join", "equality"}, None, context)
                self.result.joins.append(JoinObservation(outer_lineage[0].reference_id, outer_lineage[1],
                                                         inner[0].reference_id, inner[1], "=", "semi",
                                                         transformed, None, context))
            else:
                self._expr(node.testexpr, block, {base, "equality"}, conjunctive, depth + 1)
            return
        if node.testexpr is not None:
            self._expr(node.testexpr, block, {base}, conjunctive, depth + 1)
        if sub is not None:
            outputs = self._statement(sub, block, semi)
            if searching and is_any:
                self._conditions.semi_join(node, [lineage for _name, lineage in outputs], block)

    def _expr(self, node: Any, block: _Block, usage: set[str], conjunctive: bool, depth: int) -> None:
        if node is None:
            return
        if depth > MAX_DEPTH:
            self._unresolved("expression", "", "nesting_limit")
            return
        if isinstance(node, (list, tuple)):
            for item in node:
                self._expr(item, block, usage, conjunctive, depth)
            return
        if not isinstance(node, ast.Node):
            return
        self._visit()
        if isinstance(node, ast.ColumnRef):
            self._column_ref(node, block, usage, conjunctive)
            return
        if isinstance(node, ast.SubLink):
            base = next(iter(usage - {"equality", "range", "like", "null_test"}), "filter")
            self._sublink(node, block, base, conjunctive, depth)
            return
        if isinstance(node, (ast.SelectStmt, ast.InsertStmt, ast.UpdateStmt, ast.DeleteStmt)):
            self._statement(node, block)
            return
        if isinstance(node, ast.BoolExpr) and node.boolop != enums.BoolExprType.AND_EXPR:
            conjunctive = False
        for name in type(node).__slots__:
            if name == "location":
                continue
            value = getattr(node, name, None)
            if isinstance(value, (ast.Node, list, tuple)):
                self._expr(value, block, usage, conjunctive, depth + 1)


def analyze_sql(text: str, resolver: Resolver) -> QueryAnalysis:
    """원문 분석. pg_stat_statements 정규화로 `DATE $1`처럼 문법이 깨진 경우에만 보정 복사본을 분석하고,
    위치는 원문 byte 기준으로 되돌린다(원문은 바꾸지 않음)."""
    result = SqlAnalyzer(text, resolver).analyze()
    if result.status != "failed" or result.error_code != "syntax_error" or len(text.encode("utf-8")) > MAX_SQL_BYTES:
        return result
    repaired, notes = repair_typed_literals(text)
    if not repaired.changed:
        return result
    retry = SqlAnalyzer(repaired.text, resolver, MappedOffsets(text, repaired.to_original)).analyze()
    if retry.status == "failed" and retry.error_code == "syntax_error":
        return result
    retry.syntax_repairs = notes
    return retry
