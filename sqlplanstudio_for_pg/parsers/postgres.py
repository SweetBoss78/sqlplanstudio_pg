"""PostgreSQL EXPLAIN 텍스트의 구조와 원시 지표를 추출한다."""

import math
from common.i18n import msg
import re
import csv
import json

from ..models import (
    AnalysisError,
    AnalysisErrorCode,
    AnalysisInput,
    AnalysisResult,
    AnalysisWarning,
    BufferUsage,
    NodeKind,
    PlanNode,
)


_NUMBER = r"(?:\d+(?:\.\d+)?)(?:[eE][+-]?\d+)?"
_COST = re.compile(
    rf"cost=({_NUMBER})\.\.({_NUMBER}) rows=({_NUMBER}) width=(\d+)"
)
_ACTUAL = re.compile(
    rf"actual time=({_NUMBER})\.\.({_NUMBER}) rows=({_NUMBER}) loops=(\d+)"
)
_ACTUAL_NO_TIME = re.compile(rf"actual rows=({_NUMBER}) loops=(\d+)")
_METRIC_START = re.compile(r"\s+\((?:cost=|actual\s|never executed\b)")
_CONTAINER = re.compile(r"^(CTE\s+\S.*|(?:SubPlan|InitPlan)\s+\d+\b.*)$")
_COST_FREE_ROOT = re.compile(
    r'^(?:Parallel )?(?:Seq Scan|Index Scan|Index Only Scan|Bitmap Heap Scan|Bitmap Index Scan|'
    r'Tid Scan|Tid Range Scan|Subquery Scan|CTE Scan|WorkTable Scan|Function Scan|'
    r'Table Function Scan|Values Scan|Named Tuplestore Scan|Foreign Scan|Custom Scan|Sample Scan|'
    r'Nested Loop|Hash Join|Merge Join|Hash|Aggregate|GroupAggregate|HashAggregate|'
    r'MixedAggregate|Group|WindowAgg|Unique|Sort|Incremental Sort|Limit|Result|Append|'
    r'Merge Append|Recursive Union|SetOp|HashSetOp|Gather|Gather Merge|Materialize|'
    r'Memoize|LockRows|ProjectSet|ModifyTable|Insert|Update|Delete|Merge)(?:\s|$)')
_TIMING = re.compile(rf"^(Planning|Execution) Time:\s*({_NUMBER})\s+ms$")
_REMOVED = re.compile(rf"^Rows Removed by (Join Filter|Filter):\s*({_NUMBER})$")
_IDENTIFIER = r'(?:"(?:[^"]|"")+"|[^\s".]+)(?:\.(?:"(?:[^"]|"")+"|[^\s".]+))*'
_INDEX_SCAN = re.compile(
    rf"^(?:Parallel )?Index (?:Only )?Scan(?: Backward)? using "
    rf"(?P<index>{_IDENTIFIER}) on (?:ONLY )?(?P<relation>{_IDENTIFIER})(?:\s|$)",
    re.IGNORECASE,
)
_RELATION_SCAN = re.compile(
    rf"^(?:Parallel )?(?:Seq Scan|Bitmap Heap Scan|Tid Scan|Tid Range Scan|"
    rf"Foreign Scan|Sample Scan) on (?:ONLY )?(?P<relation>{_IDENTIFIER})(?:\s|$)",
    re.IGNORECASE,
)
_BITMAP_INDEX = re.compile(
    rf"^Bitmap Index Scan on (?P<index>{_IDENTIFIER})(?:\s|$)", re.IGNORECASE
)
_RAW_DETAIL = re.compile(
    r"^(?:Output|Filter|Index Cond|Recheck Cond|Hash Cond|Merge Cond|Join Filter|"
    r"One-Time Filter|Sort Key|Sort Method|Presorted Key|Group Key|Group Keys|"
    r"Hash Key|Cache Key|Cache Mode|Hits|Buckets|Batches|Memory Usage|Disk Usage|"
    r"Peak Memory Usage|Heap Fetches|Rows Removed by Index Recheck|"
    r"Workers Planned|Workers Launched|Subplans Removed|I/O Timings|"
    r"Full-sort Groups|Pre-sorted Groups|Run Condition|Function Call|"
    r"Sampling|Repeatable Seed|Remote SQL|Settings):"
)


def _invalid(message: str, line_number: int) -> AnalysisError:
    return AnalysisError(AnalysisErrorCode.INVALID_PLAN, message, line_number=line_number)


def _number(value: str, line_number: int) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise _invalid(msg('유한한 숫자 지표가 필요합니다.'), line_number)
    return number


def _read_operation(node: PlanNode, metrics: str, line_number: int) -> None:
    """괄호별 지표를 분리하여 추정 rows가 actual rows로 섞이지 않게 한다."""
    blocks = re.findall(r"\(([^()]*)\)", metrics)
    if not blocks or re.sub(r"\([^()]*\)", "", metrics).strip():
        raise _invalid(msg('연산자 지표의 괄호 형식을 확인하세요.'), line_number)
    seen: set[str] = set()
    for block in blocks:
        cost = _COST.fullmatch(block)
        actual = _ACTUAL.fullmatch(block)
        no_time = _ACTUAL_NO_TIME.fullmatch(block)
        if cost:
            key = "cost"
            node.startup_cost = _number(cost[1], line_number)
            node.total_cost = _number(cost[2], line_number)
            node.estimated_rows = _number(cost[3], line_number)
            node.estimated_width = int(cost[4])
            if node.startup_cost > node.total_cost:
                raise _invalid(msg('시작 비용이 전체 비용보다 큽니다.'), line_number)
        elif actual:
            key = "actual"
            node.actual_time_start_ms = _number(actual[1], line_number)
            node.actual_time_end_ms = _number(actual[2], line_number)
            node.actual_rows = _number(actual[3], line_number)
            node.loops = int(actual[4])
            if node.actual_time_start_ms > node.actual_time_end_ms:
                raise _invalid(msg('시작 시간이 종료 시간보다 큽니다.'), line_number)
        elif no_time:
            key = "actual"
            node.actual_rows = _number(no_time[1], line_number)
            node.loops = int(no_time[2])
        elif block == "never executed":
            key = "actual"
            node.never_executed = True
        else:
            raise _invalid(msg('지원하지 않거나 잘못된 연산자 지표입니다.'), line_number)
        if key in seen:
            raise _invalid(msg('연산자 지표가 중복되었습니다.'), line_number)
        seen.add(key)


def _read_buffers(text: str, target: BufferUsage, line_number: int) -> None:
    payload = text.removeprefix("Buffers:").strip()
    if not payload:
        raise _invalid(msg('Buffers 값이 비어 있습니다.'), line_number)
    for segment in payload.split(","):
        parts = segment.split()
        if len(parts) < 2 or parts[0] not in {"shared", "local", "temp"}:
            raise _invalid(msg('버퍼 영역 또는 지표를 확인하세요.'), line_number)
        for token in parts[1:]:
            metric = re.fullmatch(r"(hit|read|dirtied|written)=(\d+)", token)
            if metric is None:
                raise _invalid(msg('버퍼 값은 음수가 아닌 정수여야 합니다.'), line_number)
            name = f"{parts[0]}_{metric[1]}"
            if not hasattr(target, name) or getattr(target, name) is not None:
                raise _invalid(msg('지원하지 않거나 중복된 버퍼 지표입니다.'), line_number)
            setattr(target, name, int(metric[2]))


def _read_relation(node: PlanNode) -> None:
    match = _INDEX_SCAN.match(node.op_name)
    if match:
        node.index_name = match["index"]
        node.relation_name = match["relation"]
        return
    match = _RELATION_SCAN.match(node.op_name)
    if match:
        node.relation_name = match["relation"]
    match = _BITMAP_INDEX.match(node.op_name)
    if match:
        node.index_name = match["index"]


def _plan_lines(text):
    lines = text.splitlines()
    nonempty = [line.strip() for line in lines if line.strip()]
    if not nonempty or not all(len(line) >= 2 and line.startswith('"') and line.endswith('"')
                               for line in nonempty):
        return lines
    decoded = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            decoded.append(line)
            continue
        prefix = line[:len(line) - len(line.lstrip())]
        try:
            value = json.loads(stripped)
        except ValueError:
            try:
                fields = next(csv.reader([stripped], strict=True))
                value = fields[0] if len(fields) == 1 else stripped[1:-1]
            except csv.Error:
                value = stripped[1:-1]
        decoded.append(prefix + value)
    return decoded


def parse_postgresql(source: AnalysisInput) -> AnalysisResult:
    """텍스트 실행계획을 파싱한다. 실패하면 위치를 담은 AnalysisError를 발생시킨다.

    입력 원문은 수정하지 않는다. 행 번호는 빈 줄 포함 1부터, 들여쓰기는
    탭을 8칸 기준으로 확장한 열 수다. 버전별 서버 접근이나 SQL 실행은 없다.
    """
    if source.dbms.strip().lower() != "postgresql":
        raise AnalysisError(AnalysisErrorCode.UNSUPPORTED_DBMS, msg('PostgreSQL만 지원합니다.'))
    if not source.plan_text.strip():
        raise AnalysisError(AnalysisErrorCode.EMPTY_PLAN, msg('실행계획이 비어 있습니다.'))
    first = source.plan_text.lstrip()
    if first.startswith(("[", "{", "<", "- Plan:", "Plan:")):
        raise AnalysisError(
            AnalysisErrorCode.UNSUPPORTED_FORMAT, msg('JSON/XML/YAML 대신 EXPLAIN 텍스트를 입력하세요.')
        )

    result = AnalysisResult(source=source)
    stack: list[PlanNode] = []
    owned_lines: dict[int, list[str]] = {}
    owned_numbers: dict[int, list[int]] = {}
    worker_indent: int | None = None
    worker_owner: PlanNode | None = None
    section_indent: int | None = None
    section: str | None = None
    seen_tables: set[str] = set()
    cost_free_plan = False

    def warn(code: str, message: str, lno: int, node: PlanNode | None = None) -> None:
        result.warnings.append(AnalysisWarning(code, message, lno, node.id if node else None))

    def attach(node: PlanNode, raw: str, lno: int) -> None:
        owned_lines[node.id].append(raw)
        owned_numbers[node.id].append(lno)

    for lno, raw in enumerate(_plan_lines(source.plan_text), 1):
        expanded = raw.expandtabs(8)
        text = expanded.strip()
        indent = len(expanded) - len(expanded.lstrip())
        if not text:
            # 빈 줄의 전체 위치는 입력 원문에 남으며 직전 노드의 표시에도 보존한다.
            if stack and section is None:
                attach(worker_owner or stack[-1], raw, lno)
            continue
        if text == "QUERY PLAN" or re.fullmatch(r"-+|\(\d+ rows?\)", text):
            continue

        timing = _TIMING.fullmatch(text)
        if timing:
            name = "planning_time_ms" if timing[1] == "Planning" else "execution_time_ms"
            if getattr(result.meta, name) is not None:
                raise _invalid(msg('전체 시간 지표가 중복되었습니다.'), lno)
            setattr(result.meta, name, _number(timing[2], lno))
            section, section_indent = "summary", indent
            worker_indent, worker_owner = None, None
            continue
        if text.startswith(("Planning Time:", "Execution Time:")):
            raise _invalid(msg('전체 시간 지표 형식을 확인하세요.'), lno)
        if text == "Planning:":
            section, section_indent = "planning", indent
            worker_indent, worker_owner = None, None
            continue
        if text == "JIT:" or text.startswith(("Trigger ", "Settings:", "Query Identifier:", "Serialization:")):
            section, section_indent = "summary", indent
            worker_indent, worker_owner = None, None
            warn("summary_preserved", msg('추가 요약 정보는 입력 원문에 보존합니다.'), lno)
            continue
        if section is not None:
            if section_indent is not None and indent > section_indent:
                if section == "planning" and text.startswith("Buffers:"):
                    _read_buffers(text, result.meta.planning_buffers, lno)
                else:
                    warn("summary_detail_preserved", msg('추가 요약 상세는 입력 원문에 보존합니다.'), lno)
                continue
            # 요약 이후 두 번째 계획을 하나의 트리로 합치지 않는다.
            if _METRIC_START.search(text) or text.startswith("->"):
                raise _invalid(msg('한 번에 하나의 실행계획만 입력하세요.'), lno)
            warn("summary_detail_preserved", msg('알 수 없는 요약 행은 원문에 보존합니다.'), lno)
            continue

        if worker_indent is not None:
            if indent > worker_indent and worker_owner is not None:
                attach(worker_owner, raw, lno)
                continue
            worker_indent, worker_owner = None, None

        if re.match(r"Worker \d+:", text):
            owner = next((node for node in reversed(stack) if node.indent < indent), None)
            if owner is None:
                raise _invalid(msg('Worker 상세의 부모 연산자가 없습니다.'), lno)
            worker_indent, worker_owner = indent, owner
            attach(owner, raw, lno)
            warn("worker_detail_preserved", msg('Worker별 지표는 원문에 보존하며 노드 전체 지표에 합산하지 않습니다.'), lno, owner)
            continue

        arrow = text.startswith("->")
        body = text[2:].lstrip() if arrow else text
        metric_start = None if _RAW_DETAIL.match(body) else _METRIC_START.search(body)
        # CTE Scan은 연산자이고 지표 없는 'CTE 이름' 행만 컨테이너다.
        container = (_CONTAINER.fullmatch(body)
                     if metric_start is None and not body.startswith('CTE Scan ') else None)
        cost_free_root = not result.nodes and metric_start is None and _COST_FREE_ROOT.match(body)
        if cost_free_root:
            cost_free_plan = True
        if arrow or metric_start or container or cost_free_root:
            if metric_start is None and container is None and not cost_free_plan:
                raise _invalid(msg('연산자에 cost/actual/never executed 지표가 없습니다.'), lno)
            while stack and stack[-1].indent >= indent:
                stack.pop()
            if not stack and result.nodes:
                raise _invalid(msg('루트가 여러 개이거나 들여쓰기 계층이 잘못되었습니다.'), lno)
            if not stack and (arrow or container):
                raise _invalid(msg('최상위 연산자가 없거나 루트 형식이 잘못되었습니다.'), lno)
            kind = NodeKind.OPERATION
            if container:
                kind = {"CTE": NodeKind.CTE, "SubPlan": NodeKind.SUBPLAN, "InitPlan": NodeKind.INITPLAN}[body.split()[0]]
            op_name = body[:metric_start.start()].rstrip() if metric_start else body
            if not op_name:
                raise _invalid(msg('연산자 이름이 비어 있습니다.'), lno)
            node = PlanNode(
                id=len(result.nodes) + 1,
                parent_id=stack[-1].id if stack else None,
                depth=len(stack), op_name=op_name, indent=indent,
                raw_lines=(), source_line_numbers=(), kind=kind,
            )
            if metric_start:
                _read_operation(node, body[metric_start.start():].strip(), lno)
            _read_relation(node)
            if node.relation_name and node.relation_name not in seen_tables:
                result.meta.tables.append(node.relation_name)
                seen_tables.add(node.relation_name)
            result.nodes.append(node)
            stack.append(node)
            owned_lines[node.id], owned_numbers[node.id] = [raw], [lno]
            continue

        owner = next((node for node in reversed(stack) if node.indent < indent), None)
        if owner is None:
            if not result.nodes:
                raise AnalysisError(
                    AnalysisErrorCode.UNSUPPORTED_FORMAT,
                    msg('PostgreSQL EXPLAIN 텍스트의 최상위 연산자를 찾을 수 없습니다.'),
                    line_number=lno,
                )
            raise _invalid(msg('상세 행의 부모 연산자를 찾을 수 없습니다.'), lno)
        attach(owner, raw, lno)
        if text.startswith("Buffers:"):
            _read_buffers(text, owner.buffers, lno)
        elif removed := _REMOVED.fullmatch(text):
            name = "rows_removed_by_join_filter" if removed[1] == "Join Filter" else "rows_removed_by_filter"
            if getattr(owner, name) is not None:
                raise _invalid(msg('필터 제거 행 지표가 중복되었습니다.'), lno)
            setattr(owner, name, _number(removed[2], lno))
        elif text.startswith(("Rows Removed by Filter:", "Rows Removed by Join Filter:")):
            raise _invalid(msg('필터 제거 행 지표 형식을 확인하세요.'), lno)
        elif not _RAW_DETAIL.match(text):
            warn("detail_preserved", msg('해석하지 않은 상세 행을 원문에 보존합니다.'), lno, owner)

    if not result.nodes:
        raise AnalysisError(AnalysisErrorCode.INVALID_PLAN, msg('계획에 연산자 노드가 없습니다.'))
    for node in result.nodes:
        node.raw_lines = tuple(owned_lines[node.id])
        node.source_line_numbers = tuple(owned_numbers[node.id])
    return result
