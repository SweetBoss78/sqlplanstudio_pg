"""원시 실행계획으로부터 UI와 독립적인 분석 지표를 계산한다."""

from copy import deepcopy
from common.i18n import msg
from dataclasses import fields
import math

from ..models import (
    AnalysisError, AnalysisErrorCode, AnalysisResult, AnalysisWarning, NodeKind, PlanNode,
)


Number = int | float
_DERIVED = (
    "buffers_hit", "buffers_read", "buffers_total", "cum_end_ms", "exclusive_end_ms",
    "cum_end_share", "exclusive_share", "exclusive_buffers", "buffers_share",
    "exclusive_buffers_hit", "exclusive_buffers_read",
    "exclusive_buffers_hit_share", "exclusive_buffers_read_share",
    "exclusive_buffers_share", "rows_x_loops", "remove_filter_x_loops",
    "join_filter_x_loops", "filter_rm_ratio", "join_rm_ratio",
    "rows_x_loops_ratio_max", "loops_ratio_max",
)
_WARNING_PREFIX = "metrics_"


def _finite(value: Number | None) -> Number | None:
    # int는 임의 정밀도이므로 isfinite의 암묵적인 float 변환을 피한다.
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _multiply(value: float | None, loops: int | None) -> float | None:
    if value is None or loops is None:
        return None
    try:
        product = value * loops
    except OverflowError:
        return None
    return _finite(product)


def _sum_complete(values: list[Number | None]) -> Number | None:
    """부분 합을 완전한 합계로 표시하지 않는다. 빈 자식 목록의 합은 0."""
    if any(value is None for value in values):
        return None
    try:
        return _finite(sum(value for value in values if value is not None))
    except OverflowError:
        return None


def _ratio(value: Number | None, denominator: Number | None) -> float | None:
    if value is None or denominator is None or denominator <= 0:
        return None
    try:
        return _finite(value / denominator)
    except OverflowError:
        return None


def _difference(total: Number | None, children: Number | None) -> Number | None:
    if total is None or children is None:
        return None
    return max(total - children, 0)


def _never_ran(node: PlanNode, children: dict[int, list[PlanNode]]) -> bool:
    """never executed 노드와, 그런 노드만 담은 컨테이너."""
    if node.kind == NodeKind.OPERATION:
        return node.never_executed
    return bool(children[node.id]) and all(_never_ran(child, children) for child in children[node.id])


def _tree(result: AnalysisResult) -> tuple[PlanNode, dict[int, list[PlanNode]]]:
    """파서의 부모 우선 순서를 검증하여 역순 계산이 안전하도록 한다."""
    seen: dict[int, PlanNode] = {}
    children: dict[int, list[PlanNode]] = {}
    roots: list[PlanNode] = []
    for node in result.nodes:
        if node.id in seen or node.id < 1:
            raise AnalysisError(AnalysisErrorCode.INVALID_PLAN, msg('노드 ID가 중복되거나 잘못되었습니다.'))
        if node.parent_id is None:
            roots.append(node)
            expected_depth = 0
        else:
            parent = seen.get(node.parent_id)
            if parent is None:
                raise AnalysisError(AnalysisErrorCode.INVALID_PLAN, msg('부모 노드가 없거나 부모 우선 순서가 아닙니다.'))
            children[parent.id].append(node)
            expected_depth = parent.depth + 1
        if node.depth != expected_depth:
            raise AnalysisError(AnalysisErrorCode.INVALID_PLAN, msg('노드 깊이와 부모 관계가 일치하지 않습니다.'))
        seen[node.id] = node
        children[node.id] = []
    if len(roots) != 1:
        raise AnalysisError(AnalysisErrorCode.INVALID_PLAN, msg('분석 결과에는 루트가 하나 필요합니다.'))
    return roots[0], children


def calculate_metrics(parsed: AnalysisResult) -> AnalysisResult:
    """복사본의 지표를 계산해 반환한다. 입력과 원시 파서 결과는 수정하지 않는다.

    같은 결과를 다시 전달해도 파생 값과 이 모듈의 경고를 재계산한다.
    연산 지표는 원문의 위치를 그대로 따른다. CTE와 InitPlan은 부모에게 행을 넘기는
    자식이 아니라 따로 실행되는 부분이므로 부모 값에서 빼지 않는다. 실행되지 않은
    자식은 0으로 본다.
    버퍼 순위는 shared hit+read 기준이며 local/temp는 원시 값으로 보존한다.
    """
    result = deepcopy(parsed)
    result.warnings = [w for w in result.warnings if not w.code.startswith(_WARNING_PREFIX)]
    root, children = _tree(result)

    def warn(code: str, message: str, node: PlanNode | None = None) -> None:
        line = node.start_line if node and node.source_line_numbers else None
        result.warnings.append(AnalysisWarning(_WARNING_PREFIX + code, message, line, node.id if node else None))

    # 비정상 수치를 반환 모델에 남기지 않는다. 원문 텍스트는 그대로 보존한다.
    for record in [result.meta, result.meta.planning_buffers, *result.nodes, *(n.buffers for n in result.nodes)]:
        for item in fields(record):
            value = getattr(record, item.name)
            if isinstance(value, float) and not math.isfinite(value):
                setattr(record, item.name, None)
                warn("non_finite", msg('{p0}의 NaN/Infinity를 None으로 정리했습니다.', p0=item.name))

    nodes_by_id = {node.id: node for node in result.nodes}
    for node in result.nodes:
        for name in _DERIVED:
            setattr(node, name, None)
        parent = nodes_by_id.get(node.parent_id)
        node.parallel_loops = parent is not None and node.kind == NodeKind.OPERATION and (
            parent.op_name.startswith('Gather') or parent.parallel_loops)
        node.cum_end_ms = _multiply(node.actual_time_end_ms, node.loops)
        node.rows_x_loops = _multiply(node.actual_rows, node.loops)
        node.remove_filter_x_loops = _multiply(node.rows_removed_by_filter, node.loops)
        node.join_filter_x_loops = _multiply(node.rows_removed_by_join_filter, node.loops)
        # shared의 일부가 표시된 경우에만 다른 생략 항목을 합계 계산상 0으로 본다.
        # 원시 BufferUsage의 None은 유지한다. shared 자체가 없으면 추정하지 않는다.
        hit, read = node.buffers.shared_hit, node.buffers.shared_read
        if hit is not None or read is not None:
            node.buffers_hit = hit if hit is not None else 0
            node.buffers_read = read if read is not None else 0
            node.buffers_total = node.buffers_hit + node.buffers_read
        if any(
            value is not None and loops is not None and product is None
            for value, loops, product in (
                (node.actual_time_end_ms, node.loops, node.cum_end_ms),
                (node.actual_rows, node.loops, node.rows_x_loops),
                (node.rows_removed_by_filter, node.loops, node.remove_filter_x_loops),
                (node.rows_removed_by_join_filter, node.loops, node.join_filter_x_loops),
            )
        ):
            warn("overflow", msg('반복 횟수를 곱한 지표가 수치 범위를 초과하여 None으로 남깁니다.'), node)

    # 부모 우선 목록의 역순으로 중첩 컨테이너까지 처리한다.
    for node in reversed(result.nodes):
        direct = children[node.id]
        # 원문에 적힌 자리만 부모 아래인 CTE·InitPlan은 여기서 제외한다.
        fed = [child for child in direct if not _never_ran(child, children)
               and (node.kind != NodeKind.OPERATION or child.kind not in (NodeKind.CTE, NodeKind.INITPLAN))]
        child_ms = _sum_complete([child.cum_end_ms for child in fed])
        child_buffers = _sum_complete([child.buffers_total for child in fed])
        if node.kind != NodeKind.OPERATION and fed:
            if node.cum_end_ms is None:
                node.cum_end_ms = child_ms
            if node.buffers_total is None:
                node.buffers_hit = _sum_complete([child.buffers_hit for child in fed])
                node.buffers_read = _sum_complete([child.buffers_read for child in fed])
                node.buffers_total = child_buffers
        node.exclusive_end_ms = _difference(node.cum_end_ms, child_ms)
        node.exclusive_buffers = _difference(node.buffers_total, child_buffers)
        node.exclusive_buffers_hit = _difference(
            node.buffers_hit, _sum_complete([child.buffers_hit for child in fed]),
        )
        node.exclusive_buffers_read = _difference(
            node.buffers_read, _sum_complete([child.buffers_read for child in fed]),
        )
        if ((node.cum_end_ms is not None and child_ms is not None and child_ms > node.cum_end_ms)
                or (node.buffers_total is not None and child_buffers is not None and child_buffers > node.buffers_total)):
            warn("exclusive_clamped", msg('자식 합계가 부모보다 커서 파생 연산 지표의 하한을 0으로 제한했습니다.'), node)

    # 루트가 전체 실행의 기준이다. 자식 최대값으로 전체 버퍼를 대체하지 않는다.
    result.meta.total_buffers_hit = root.buffers_hit
    result.meta.total_buffers_read = root.buffers_read
    result.meta.total_buffers = root.buffers_total
    operations = [node for node in result.nodes if node.kind == NodeKind.OPERATION]
    filter_values = [n.remove_filter_x_loops for n in operations if n.remove_filter_x_loops is not None]
    join_values = [n.join_filter_x_loops for n in operations if n.join_filter_x_loops is not None]
    filter_sum = _sum_complete(filter_values) if filter_values else None
    join_sum = _sum_complete(join_values) if join_values else None
    rows_max = max((n.rows_x_loops for n in operations if n.rows_x_loops is not None), default=None)
    loops_max = max((n.loops for n in operations if n.loops is not None), default=None)
    for node in result.nodes:
        node.cum_end_share = _ratio(node.cum_end_ms, result.meta.execution_time_ms)
        node.exclusive_share = _ratio(node.exclusive_end_ms, result.meta.execution_time_ms)
        node.buffers_share = _ratio(node.buffers_total, result.meta.total_buffers)
        node.exclusive_buffers_share = _ratio(node.exclusive_buffers, result.meta.total_buffers)
        node.exclusive_buffers_hit_share = _ratio(node.exclusive_buffers_hit, result.meta.total_buffers_hit)
        node.exclusive_buffers_read_share = _ratio(node.exclusive_buffers_read, result.meta.total_buffers_read)
        node.filter_rm_ratio = _ratio(node.remove_filter_x_loops, filter_sum)
        node.join_rm_ratio = _ratio(node.join_filter_x_loops, join_sum)
        node.rows_x_loops_ratio_max = _ratio(node.rows_x_loops, rows_max)
        node.loops_ratio_max = _ratio(node.loops, loops_max)

    if any(n.cum_end_ms is not None for n in result.nodes):
        warn("time_estimate", msg('누적/연산 시간은 loops와 자식 합계로 계산한 참고 지표입니다. 반복·병렬 실행의 벽시계 시간 점유율이 아니며 비율이 1을 넘을 수 있습니다.'))
    if filter_values or join_values:
        warn("observed_filter_ratio", msg('필터 제거 비율의 분모는 관측된 일반 연산자 값의 합계입니다. 누락 지표는 분모에서 제외합니다.'))
    return result
