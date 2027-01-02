"""UI·DB에 의존하지 않는 실행계획 데이터 계약.

시간은 ms, 비율은 백분율 변환 전 값이다. 관측되지 않거나 계산할 수 없는
지표는 None이며 실제 0과 구분한다. 숫자의 해석·검증·계산은 파서/서비스의 책임이다.
"""

from dataclasses import dataclass, field
from enum import StrEnum


@dataclass(frozen=True, slots=True)
class AnalysisInput:
    """사용자 원문. dbms는 postgresql을 사용하며 지원 여부는 서비스가 검사한다."""

    sql_text: str
    plan_text: str
    dbms: str = "postgresql"
    version: str | None = None


class NodeKind(StrEnum):
    OPERATION = "operation"
    CTE = "cte"
    SUBPLAN = "subplan"
    INITPLAN = "initplan"


@dataclass(slots=True)
class BufferUsage:
    """BUFFERS의 블록 수. 영역별 원시 값을 보존하며 생략된 값은 None이다."""

    shared_hit: int | None = None
    shared_read: int | None = None
    shared_dirtied: int | None = None
    shared_written: int | None = None
    local_hit: int | None = None
    local_read: int | None = None
    local_dirtied: int | None = None
    local_written: int | None = None
    temp_read: int | None = None
    temp_written: int | None = None


@dataclass(slots=True)
class PlanNode:
    """원문 순서의 노드. ID는 분석 내 1부터 부여하며 루트 깊이는 0이다.

    raw_lines는 이 노드에 속한 행만 들여쓰기 그대로 보존한다(자식 행 제외).
    source_line_numbers는 각 행의 원문 위치(1부터, 빈 줄 포함)로 길이가 같다.
    첫 행은 연산자/컨테이너 행이다. 행 범위는 연속일 필요가 없다.
    """

    id: int
    parent_id: int | None
    depth: int
    op_name: str
    indent: int
    raw_lines: tuple[str, ...]
    source_line_numbers: tuple[int, ...]
    kind: NodeKind = NodeKind.OPERATION
    relation_name: str | None = None
    index_name: str | None = None
    index_prefix_count: int | None = None
    index_key_count: int | None = None
    index_coverage: str | None = None
    index_key_definitions: tuple[str, ...] = ()
    index_cond_columns: tuple[str, ...] = ()
    index_scan_note: str = ""
    index_metadata: tuple[dict, ...] = ()
    # EXPLAIN 추정치와 ANALYZE 관측치를 섞지 않는다.
    startup_cost: float | None = None
    total_cost: float | None = None
    estimated_rows: float | None = None
    estimated_width: int | None = None
    actual_time_start_ms: float | None = None
    actual_time_end_ms: float | None = None
    actual_rows: float | None = None
    loops: int | None = None
    never_executed: bool = False
    rows_removed_by_filter: float | None = None
    rows_removed_by_join_filter: float | None = None
    buffers: BufferUsage = field(default_factory=BufferUsage)
    # 04단계에서 채울 파생 지표. 원시 파서는 None으로 남긴다.
    buffers_hit: int | None = None
    buffers_read: int | None = None
    buffers_total: int | None = None
    cum_end_ms: float | None = None
    exclusive_end_ms: float | None = None
    cum_end_share: float | None = None
    exclusive_share: float | None = None
    exclusive_buffers: int | None = None
    exclusive_buffers_hit: int | None = None
    exclusive_buffers_read: int | None = None
    buffers_share: float | None = None
    exclusive_buffers_share: float | None = None
    exclusive_buffers_hit_share: float | None = None
    exclusive_buffers_read_share: float | None = None
    rows_x_loops: float | None = None
    remove_filter_x_loops: float | None = None
    join_filter_x_loops: float | None = None
    filter_rm_ratio: float | None = None
    join_rm_ratio: float | None = None
    rows_x_loops_ratio_max: float | None = None
    loops_ratio_max: float | None = None
    # Gather 아래에서 여러 프로세스가 동시에 실행한 노드. loops를 곱한 시간은 프로세스 합계다.
    parallel_loops: bool = False

    @property
    def start_line(self) -> int:
        """이 노드에 속한 첫 행이며 원본 lno에 대응한다."""
        return self.source_line_numbers[0]

    @property
    def end_line(self) -> int:
        """이 노드에 속한 마지막 행(자식 서브트리의 끝이 아님)."""
        return self.source_line_numbers[-1]

    @property
    def raw_text(self) -> str:
        return "\n".join(self.raw_lines)


@dataclass(slots=True)
class PlanMeta:
    planning_time_ms: float | None = None
    execution_time_ms: float | None = None
    planning_buffers: BufferUsage = field(default_factory=BufferUsage)
    total_buffers_hit: int | None = None
    total_buffers_read: int | None = None
    total_buffers: int | None = None
    tables: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class AnalysisWarning:
    """분석을 계속할 수 있는 문제. 원문 위치를 알 수 없으면 line_number는 None."""

    code: str
    message: str
    line_number: int | None = None
    node_id: int | None = None


class AnalysisErrorCode(StrEnum):
    EMPTY_PLAN = "empty_plan"
    UNSUPPORTED_DBMS = "unsupported_dbms"
    UNSUPPORTED_FORMAT = "unsupported_format"
    INVALID_PLAN = "invalid_plan"


class AnalysisError(ValueError):
    """파서/서비스가 실패 시 발생시키는 오류. 성공 결과와 혼합하지 않는다."""

    def __init__(
        self,
        code: AnalysisErrorCode,
        message: str,
        *,
        line_number: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.line_number = line_number


@dataclass(slots=True)
class AnalysisResult:
    """입력 원문·노드·메타데이터·경고를 함께 전달하는 성공 결과."""

    source: AnalysisInput
    nodes: list[PlanNode] = field(default_factory=list)
    meta: PlanMeta = field(default_factory=PlanMeta)
    warnings: list[AnalysisWarning] = field(default_factory=list)

    @property
    def node_count(self) -> int:
        return len(self.nodes)
