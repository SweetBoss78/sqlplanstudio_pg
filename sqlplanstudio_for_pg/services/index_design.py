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


@dataclass(frozen=True)
class IndexDesignResult:
    summary: str
    strategy: str
    indexes: tuple[IndexProposal, ...]
    warnings: tuple[str, ...]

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
            parts.extend([msg('## 제안 {p0}', p0=number), "```sql\n" + item.sql + "\n```"])
            if item.reason:
                parts.append(item.reason)
            if item.existing_index_review:
                parts.append(msg('기존 인덱스 검토: ') + item.existing_index_review)
            parts.extend([msg('관련 SQL Line: ') + ", ".join(map(str, item.sql_lines)),
                          msg('관련 Plan Line: ') + ", ".join(map(str, item.plan_lines))])
        if self.warnings:
            parts.extend([msg('## 확인 사항'), *("- " + item for item in self.warnings)])
        parts.append(msg('제안용 문서입니다. 프로그램은 CREATE INDEX를 실행하지 않습니다.'))
        return "\n\n".join(parts)


def _schema(properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


_TEXT = {"type": "string"}
_LINES = {"type": "array", "items": {"type": "integer"}}
_TARGET_SCHEMA = _schema({"table": _TEXT, "alias": _TEXT, "sql_lines": _LINES, "plan_lines": _LINES,
                          "join_query": {"type": "boolean"}, "reason": _TEXT})
_PROPOSAL_SCHEMA = _schema({"sql": _TEXT, "reason": _TEXT, "existing_index_review": _TEXT,
                            "sql_lines": _LINES, "plan_lines": _LINES})
_RESULT_SCHEMA = _schema({"summary": _TEXT, "strategy": _TEXT,
                         "indexes": {"type": "array", "items": _PROPOSAL_SCHEMA},
                         "warnings": {"type": "array", "items": _TEXT}})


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
                   existing_indexes: str | None, strategy: str, *, cancellation=None, connection_ready=None) -> IndexDesignResult:
    require_ai_request(profile, 'deep')
    profile.validate(allow_missing_secrets=True)
    parse_object_identifier(target.table)
    if strategy not in ("nl", "hash", "auto"):
        raise AITextError(msg('인덱스 설계의 조인 전략을 확인하세요.'))
    payload = {**_payload(source), "confirmed_target": asdict(target),
               "existing_indexes_checked": existing_indexes is not None,
               "existing_indexes": existing_indexes, "join_strategy": strategy}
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
        instructions=_instructions("design"),
        input_text=json.dumps(payload, ensure_ascii=False), schema_name="index_design",
        output_schema=_RESULT_SCHEMA, reasoning_effort="high", max_output_tokens=16384, timeout=180,
        cancellation=cancellation, connection_ready=connection_ready,
    ))
    items = data.get("indexes")
    warnings = data.get("warnings")
    if not isinstance(items, list) or len(items) > 3 or not isinstance(warnings, list):
        raise AITextError(msg('AI 인덱스 설계 목록 형식이 올바르지 않습니다.'))
    proposals = []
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
        proposals.append(IndexProposal(sql, _text(item, "reason"), _text(item, "existing_index_review"),
                                       _lines(item, "sql_lines", source.sql), _lines(item, "plan_lines", source.plan)))
    clean_warnings = tuple(_text({"warning": value}, "warning") for value in warnings)
    if plan_warning:
        clean_warnings += (plan_warning,)
    if existing_indexes is None:
        clean_warnings += (msg('현재 인덱스를 DB에서 조회하지 않아 기존 인덱스와의 중복 여부는 미확인입니다.'),)
    return IndexDesignResult(_text(data, "summary"), _text(data, "strategy"), tuple(proposals), clean_warnings)
