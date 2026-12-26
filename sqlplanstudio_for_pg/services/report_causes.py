"""Op.Time·Op.Buffers 순위로 보고서 기본 원인 문장을 생성한다."""

from ..models import AnalysisResult, NodeKind, PlanNode
from .report_language import text


def _top_three(nodes: list[PlanNode], field: str) -> list[PlanNode]:
    known = [node for node in nodes if getattr(node, field) is not None]
    return sorted(known, key=lambda node: (-getattr(node, field), node.start_line, node.id))[:3]


def build_degradation_causes(result: AnalysisResult | None) -> tuple[str, ...]:
    """일반 연산자 순위의 합집합을 버퍼 내림차순으로 작성한다. 외부 API를 사용하지 않는다."""
    if result is None:
        return ()
    nodes = [node for node in result.nodes if node.kind == NodeKind.OPERATION]
    selected = {
        node.start_line: node
        for node in (*_top_three(nodes, "exclusive_buffers"), *_top_three(nodes, "exclusive_end_ms"))
    }
    ordered = sorted(selected.values(), key=lambda node: (
        node.exclusive_buffers is None, -(node.exclusive_buffers or 0),
        node.exclusive_end_ms is None, -(node.exclusive_end_ms or 0), node.start_line, node.id,
    ))
    sentences = []
    for node in ordered:
        operation = " ".join(node.op_name.split())
        seconds = None if node.exclusive_end_ms is None else node.exclusive_end_ms / 1000
        buffers = node.exclusive_buffers
        time_text = text('unobserved') if seconds is None else text('seconds', value=f'{seconds:.3f}')
        buffers_text = text('unobserved') if buffers is None else f'{buffers:,}'
        sentences.append(text('cause', line=node.start_line, operation=operation, time=time_text, buffers=buffers_text))
    return tuple(sentences)
