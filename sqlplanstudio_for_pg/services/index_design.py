"""Infer an index target and produce a proposal; never execute generated SQL."""

from dataclasses import asdict, dataclass
from common.i18n import msg
import json
from pathlib import Path
from ..paths import editable_resource_path
import re
from xml.etree import ElementTree

from common.ai_profiles import AIProfile
from common.ai_dispatch import require_ai_request, request_profile_text
from common.ai_text import AITextError
from common.db_objects import parse_object_identifier
from ..models import AnalysisError, AnalysisInput
from .cause_review import serialize_parsed_plan
from .auto_tuning.index_proposal import DroppedIndex, index_proposals
from .plan_analysis import analyze_plan
from .sql_rewrite import SqlRewriteSource


@dataclass(frozen=True)
class IndexDesignSource:
    sql: str
    plan: str
    origin: str
    focus: SqlRewriteSource
    parsed_plan: str = ""


@dataclass(frozen=True)
class IndexTarget:
    table: str
    alias: str
    sql_lines: tuple[int, ...]
    plan_lines: tuple[int, ...]
    join_query: bool
    reason: str


@dataclass(frozen=True)
class IndexProposal:
    sql: str
    reason: str
    existing_index_review: str
    sql_lines: tuple[int, ...]
    plan_lines: tuple[int, ...]
    title: str = ""
    effect: str = ""
    caution: str = ""


@dataclass(frozen=True)
class IndexDesignResult:
    summary: str
    strategy: str
    indexes: tuple[IndexProposal, ...]
    warnings: tuple[str, ...]
    dropped: tuple[DroppedIndex, ...] = ()

    @property
    def sql(self) -> str:
        return "\n\n".join(item.sql for item in self.indexes)

    def markdown(self, target: IndexTarget) -> str:
        parts = ["# AI Index Design", msg('대상: `{p0}` · 별칭: `{p1}`', p0=target.table, p1=target.alias or '—'), self.summary]
        if self.strategy:
            parts.extend([msg('## 접근 전략'), self.strategy])
        if not self.indexes:
            parts.extend(["## CREATE INDEX", msg('신규 인덱스 제안이 없습니다. 아래 판단 근거를 확인하세요.')])
        for number, item in enumerate(self.indexes, 1):
            parts.extend([msg('## 제안 {p0}', p0=number) + (' · ' + item.title if item.title else ''), "```sql\n" + item.sql + "\n```"])
            parts.extend(text for text in (item.effect, item.caution) if text)
            if item.reason:
                parts.append(item.reason)
            if item.existing_index_review:
                parts.append(msg('기존 인덱스 검토: ') + item.existing_index_review)
            parts.extend([msg('관련 SQL Line: ') + ", ".join(map(str, item.sql_lines)),
                          msg('관련 Plan Line: ') + ", ".join(map(str, item.plan_lines))])
        if self.dropped:
            parts.append('## ' + msg('규칙에 맞지 않아 제외한 제안'))
            parts.extend("```sql\n" + item.definition + "\n```\n\n" + _dropped_reason(item) for item in self.dropped)
        if self.warnings:
            parts.extend([msg('## 확인 사항'), *("- " + item for item in self.warnings)])
        parts.append(msg('제안용 문서입니다. 프로그램은 CREATE INDEX를 실행하지 않습니다.'))
        return "\n\n".join(parts)


def _effect(item):
    if item.current_ms is None or item.expected_ms is None:
        return ''
    before, after = (f'{value:,.0f} ms' if value >= 10 else f'{value:,.2f} ms' for value in (item.current_ms, item.expected_ms))
    return msg('예상 효과: {before} → {after} (AI 추정)', before=before, after=after)


def _dropped_reason(item):
    return {'index_no_function': msg('함수나 계산식을 사용한 인덱스'),
            'index_limit': msg('제안 개수 초과')}.get(item.rule) or _effect(item)


def _schema(properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


_TEXT = {"type": "string"}
_LINES = {"type": "array", "items": {"type": "integer"}}
_TARGET_SCHEMA = _schema({"table": _TEXT, "alias": _TEXT, "sql_lines": _LINES, "plan_lines": _LINES,
                          "join_query": {"type": "boolean"}, "reason": _TEXT})
_PROPOSAL_SCHEMA = _schema({"sql": _TEXT, "reason": _TEXT, "existing_index_review": _TEXT,
                            "sql_lines": _LINES, "plan_lines": _LINES,
                            "replaces": _TEXT, "expected_milliseconds": {"type": "number"}})
_RESULT_SCHEMA = _schema({"summary": _TEXT, "strategy": _TEXT,
                         "indexes": {"type": "array", "items": _PROPOSAL_SCHEMA},
                         "warnings": {"type": "array", "items": _TEXT}})


# Kept here, because the prompt file may be a copy that the user edited earlier.
_RULES = '''

추가 지침 (위 내용과 다르면 아래를 따르세요):
인덱스 제안 규칙입니다. 규칙의 "튜닝한 SQL"은 입력한 SQL을 뜻합니다.
{rules}
sql에는 기존 인덱스를 변경할 때도 완성된 전체 키를 가진 CREATE INDEX 문 하나만 주석 없이 넣으세요. 변경 스크립트는 프로그램이 만듭니다.
replaces에는 이 제안으로 변경할 같은 테이블의 기존 인덱스 이름을 넣고, 새 인덱스를 추가하는 제안이면 빈 문자열로 두세요. 유니크 인덱스와 제약조건의 인덱스는 변경 대상이 아닙니다.
expected_milliseconds에는 이 인덱스를 적용한 SQL의 예상 실행 시간(ms)을 현실적으로 넣고, 추정할 근거가 없으면 0으로 두세요.
규칙에 맞는 인덱스가 없으면 제안하지 마세요. 규칙을 통과하려고 추정값을 조정하지 마세요.'''

_ACCESS_PATHS = '''
access_paths는 pg_stat_statements에 기록된 SQL들이 대상 테이블에 사용한 조건입니다. 수행 시간이 큰 순서이며 현재 SQL도 들어 있을 수 있습니다.
현재 SQL의 성능이 우선입니다. access_paths는 컬럼 순서를 정하거나, 새로 만들지 기존 인덱스를 변경할지 판단할 때만 참고하세요.
다른 SQL만을 위한 인덱스는 제안하지 마세요. 기존 인덱스를 변경하면 그 인덱스를 사용하는 다른 조건에 불리하지 않은지 확인하세요.
기록은 통계 초기화 이후의 일부일 수 있으므로, 목록에 없는 조건을 사용하지 않는 조건으로 단정하지 마세요.'''


def _instructions(stage: str) -> str:
    path = editable_resource_path("ai_index_design_prompts.xml")
    try:
        root = ElementTree.fromstring(path.read_text(encoding="utf-8"))
        prompt = root.findtext(f"stage[@id='{stage}']", "").strip()
    except (OSError, UnicodeError, ElementTree.ParseError):
        raise AITextError(msg('인덱스 설계 프롬프트 XML을 읽을 수 없습니다.')) from None
    if root.tag != "index_design" or not prompt:
        raise AITextError(msg('인덱스 설계 프롬프트 정의를 확인하세요.'))
    return prompt


def _payload(source: IndexDesignSource) -> dict:
    focus = source.focus
    prefix = focus.full_sql[:focus.cursor_offset]
    return {
        "sql": "\n".join(f"SQL Line {i}: {line}" for i, line in enumerate(source.sql.splitlines(), 1)),
        "execution_plan": "\n".join(f"Plan Line {i}: {line}" for i, line in enumerate(source.plan.splitlines(), 1)),
        "parsed_execution_plan": source.parsed_plan,
        "origin": source.origin,
        "focus": {"selected_text": focus.target_sql if focus.has_selection else "",
                  "selection_start": focus.start if focus.has_selection else None,
                  "selection_end": focus.end if focus.has_selection else None,
                  "cursor_line": prefix.count("\n") + 1,
                  "cursor_column": len(prefix.rsplit("\n", 1)[-1]) + 1},
    }


def _data(response: str) -> dict:
    try:
        result = json.loads(response)
    except ValueError:
        raise AITextError(msg('AI 인덱스 응답을 읽을 수 없습니다.')) from None
    if not isinstance(result, dict):
        raise AITextError(msg('AI 인덱스 응답 형식이 올바르지 않습니다.'))
    return result


def _text(data: dict, key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or any(ord(c) < 32 and c not in "\n\r\t" for c in value):
        raise AITextError(msg('AI 인덱스 응답 항목의 형식이 올바르지 않습니다.'))
    return value.strip()


def _lines(data: dict, key: str, source: str) -> tuple[int, ...]:
    value = data.get(key)
    if not isinstance(value, list) or any(type(n) is not int for n in value):
        raise AITextError(msg('AI가 반환한 원문 줄번호 형식이 올바르지 않습니다.'))
    return tuple(dict.fromkeys(n for n in value if 1 <= n <= len(source.splitlines())))


def infer_index_target(profile: AIProfile, source: IndexDesignSource, *, cancellation=None, connection_ready=None) -> IndexTarget:
    require_ai_request(profile, 'fast')
    profile.validate(allow_missing_secrets=True)
    data = _data(request_profile_text(profile, mode='fast',
        instructions=_instructions("infer"),
        input_text=json.dumps(_payload(source), ensure_ascii=False),
        schema_name="index_target", output_schema=_TARGET_SCHEMA,
        cancellation=cancellation, connection_ready=connection_ready,
    ))
    table = _text(data, "table")
    if table:
        try:
            parse_object_identifier(table)
        except ValueError:
            table = ""
    if type(data.get("join_query")) is not bool:
        raise AITextError(msg('AI가 반환한 조인 여부 형식이 올바르지 않습니다.'))
    return IndexTarget(table, _text(data, "alias"), _lines(data, "sql_lines", source.sql),
                       _lines(data, "plan_lines", source.plan), data["join_query"], _text(data, "reason"))


def design_indexes(profile: AIProfile, source: IndexDesignSource, target: IndexTarget,
                   existing_indexes: str | None, strategy: str, *, index_table: dict | None = None,
                   access_paths: str | None = None, rules=(), cancellation=None, connection_ready=None) -> IndexDesignResult:
    require_ai_request(profile, 'deep')
    profile.validate(allow_missing_secrets=True)
    parse_object_identifier(target.table)
    if strategy not in ("nl", "hash", "auto"):
        raise AITextError(msg('인덱스 설계의 조인 전략을 확인하세요.'))
    payload = {**_payload(source), "confirmed_target": asdict(target),
               "existing_indexes_checked": existing_indexes is not None,
               "existing_indexes": existing_indexes, "join_strategy": strategy}
    if access_paths:
        payload["access_paths"] = access_paths
    parsed_plan = source.parsed_plan
    plan_warning = ""
    if not parsed_plan and source.plan.strip():
        try:
            parsed_plan = serialize_parsed_plan(analyze_plan(AnalysisInput(source.sql, source.plan)))
        except AnalysisError:
            plan_warning = msg('실행계획을 구조화하지 못해 원문 SQL·실행계획만 참고했습니다.')
    elif not source.plan.strip():
        plan_warning = msg('실행계획이 제공되지 않아 SQL 조건만으로 설계한 제안입니다.')
    payload["parsed_execution_plan"] = json.loads(parsed_plan) if parsed_plan else None
    data = _data(request_profile_text(profile, mode='deep',
        instructions=(_instructions("design") + _RULES.format(rules="\n".join("- " + rule.text for rule in rules))
                      + (_ACCESS_PATHS if access_paths else "")),
        input_text=json.dumps(payload, ensure_ascii=False), schema_name="index_design",
        output_schema=_RESULT_SCHEMA, reasoning_effort="high", max_output_tokens=16384, timeout=180,
        cancellation=cancellation, connection_ready=connection_ready,
    ))
    items = data.get("indexes")
    warnings = data.get("warnings")
    if not isinstance(items, list) or len(items) > 3 or not isinstance(warnings, list):
        raise AITextError(msg('AI 인덱스 설계 목록 형식이 올바르지 않습니다.'))
    definitions = {}
    for item in items:
        if not isinstance(item, dict):
            raise AITextError(msg('AI 인덱스 제안 형식이 올바르지 않습니다.'))
        sql = _text(item, "sql")
        if not re.match(r"\ACREATE\s+(?:UNIQUE\s+)?INDEX\b", sql, re.IGNORECASE):
            raise AITextError(msg('CREATE INDEX 문이 아닌 응답은 제안에 포함하지 않았습니다.'))
        # Reject additional statements even though proposals have no execution path.
        masked = re.sub(r"'(?:''|[^'])*'|\"(?:\"\"|[^\"])*\"|--[^\n]*|/\*[\s\S]*?\*/", " ", sql)
        if ";" in masked.rstrip().removesuffix(";"):
            raise AITextError(msg('각 인덱스 제안에는 CREATE INDEX 한 문장만 포함할 수 있습니다.'))
        definitions.setdefault(" ".join(sql.split()).rstrip("; ") + ";", {**item, "definition": sql})
    measured = re.search(r"Execution Time:\s*([\d.]+)\s*ms", source.plan)
    checked, _tables, dropped = index_proposals(
        {"index_suggestions": list(definitions.values())}, [index_table] if index_table else [],
        rules={rule.id for rule in rules}, current_ms=float(measured[1]) if measured else None)
    proposals = []
    for proposal in checked:
        item = definitions[proposal.definition]
        title = msg('새 인덱스 추가')
        if proposal.replaces:
            title = msg('기존 인덱스 변경: {name} ({before}) → ({after})', name=proposal.replaces,
                        before=proposal.before, after=proposal.after)
        caution = msg('기존 인덱스의 앞쪽 컬럼이 달라집니다. 이 인덱스를 사용하는 다른 SQL이 느려질 수 있으니 확인하세요.') if proposal.reordered else ''
        proposals.append(IndexProposal("\n".join(proposal.script) or proposal.definition, proposal.reason,
                                       _text(item, "existing_index_review"), _lines(item, "sql_lines", source.sql),
                                       _lines(item, "plan_lines", source.plan), title, _effect(proposal), caution))
    clean_warnings = tuple(_text({"warning": value}, "warning") for value in warnings)
    if plan_warning:
        clean_warnings += (plan_warning,)
    if existing_indexes is None:
        clean_warnings += (msg('현재 인덱스를 DB에서 조회하지 않아 기존 인덱스와의 중복 여부는 미확인입니다.'),)
    return IndexDesignResult(_text(data, "summary"), _text(data, "strategy"), tuple(proposals), clean_warnings, dropped)
