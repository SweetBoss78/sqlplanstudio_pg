"""Load named SQL rewrite actions and their prompts from XML."""

from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree
from .i18n import tr, msg


class RewritePromptError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class RewritePrompt:
    id: str
    label: str
    instructions: str
    result_scope: str = "target"
    selection_required: bool = False
    context: dict | None = None


def load_rewrite_prompts(path: Path) -> tuple[RewritePrompt, ...]:
    try:
        root = ElementTree.fromstring(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ElementTree.ParseError) as error:
        raise RewritePromptError(msg('AI Rewrite XML을 읽을 수 없습니다. sql_rewrite_prompts.xml을 확인하세요.')) from error
    if root.tag != "rewrites":
        raise RewritePromptError(msg('AI Rewrite XML의 최상위 항목은 rewrites여야 합니다.'))
    prompts, identifiers = [], set()
    for item in root:
        identifier = item.get("id", "").strip()
        label = item.get("label", "").strip()
        label_key = item.get('label_key', '').strip()
        if label_key:
            label = tr(label_key, fallback=label)
        instructions = item.findtext("prompt", "").strip()
        result_scope = item.get("result_scope", "target").strip()
        selection_required = item.get("selection_required", "false").strip()
        if item.tag != "action" or not identifier or identifier in identifiers or not label or not instructions:
            raise RewritePromptError(msg('각 AI Rewrite action에 고유한 id, label과 비어 있지 않은 prompt가 필요합니다.'))
        if len(item) != 1 or item[0].tag != "prompt":
            raise RewritePromptError(msg('각 AI Rewrite action에는 prompt 하나만 지정하세요.'))
        if result_scope not in ("target", "full_sql") or selection_required not in ("true", "false"):
            raise RewritePromptError(msg('result_scope는 target·full_sql, selection_required는 true·false여야 합니다.'))
        identifiers.add(identifier)
        prompts.append(RewritePrompt(identifier, label, instructions, result_scope, selection_required == "true"))
    if not prompts:
        raise RewritePromptError(msg('등록된 AI Rewrite 작업이 없습니다.'))
    return tuple(prompts)
