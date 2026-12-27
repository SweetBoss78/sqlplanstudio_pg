"""Initial checklist verdicts via Jev API or one batched CLI request."""

from common.ai_choice import request_jev_choices
from common.ai_dispatch import require_ai_request, request_profile_text
import json

from common.ai_text import AITextError
from common.i18n import tr, msg
from common.db_objects import parse_object_identifier
from .sql_check_locations import resolve_location
from .sql_check_review import DETAIL_VERDICTS, review_assessment
from .sql_check_metadata import metadata_payload
from .sql_check_prompts import EXPLANATION_PROMPT, CHOICE_PROMPT
from .sql_check_methods import require_checker_method
from .sql_check_cli import request_cli_checks
from .sql_check_results import check_items, normalize_check_result


def normalize_tables(tables: list[str]) -> list[str]:
    result, seen = [], set()
    for table in tables:
        schema, name = parse_object_identifier(table)
        key = (schema, name)
        if key not in seen:
            seen.add(key)
            quote = lambda value: '"' + value.replace('"', '""') + '"'
            result.append(f"{quote(schema)}.{quote(name)}" if schema is not None else quote(name))
    return result


def _jev_question(question: str) -> str:
    """Send the rule criteria without its reference SQL example."""
    return question.partition("\n배드 샘플")[0].strip()


def check_sql(profile, sql: str, config: dict, *, object_information: str = "",
              progress=None, method='jev', cancellation=None, connection_ready=None) -> dict:
    target = require_checker_method(profile, method)
    items, option_ids = check_items(config)
    questions = {}
    excluded = {}
    for item in items:
        item = item.get('ai_item', item)
        if not item.get('auto_check', True):
            excluded[item['id']] = {
                'type': 'choice', 'choice': 'skipped', 'probabilities': {}, 'confidence': None,
                'local': True, 'reason': item['skip_reason'],
            }
            continue
        questions[item['id']] = {
            'type': 'choice',
            'instructions': {
                'general': CHOICE_PROMPT,
                'question': _jev_question(item['question']),
                'check_level': item['check_level'],
                'impact_types': item['impact_types'],
                'required_input': item['required_input'],
            },
            'criteria': {option_ids[option['key']]: option['description'] for option in item['options']},
        }
    state = {"sql": sql, "object_information": metadata_payload(object_information),
             'context': config.get('input_context', '')}
    if method == 'cli':
        result = request_cli_checks(profile, state=state, questions=questions, progress=progress,
                                    cancellation=cancellation, connection_ready=connection_ready)
    else:
        if progress and questions:progress('jev_call')
        result = (request_jev_choices(api_key=profile.choice_api_key, model=profile.choice_model,
                                     state=state, questions=questions, cancellation=cancellation,
                                     connection_ready=connection_ready)
                  if questions else {'model': profile.choice_model, 'answers': {}})
        result.update(method='jev', provider='JEV', confidence_source='choice_probability')
        if progress and questions:progress('received')
    if progress and not questions:progress('local')
    if progress:progress('organizing')
    normalized = normalize_check_result(result, questions=questions, excluded=excluded, target=target)
    normalized['answers'] = {item['id']: normalized['answers'][item['id']] for item in items}
    if cancellation is not None and cancellation.is_set():
        raise AITextError(tr('ai.request.cancelled'))
    return normalized


def explain_sql_check(profile, sql: str, item: dict, answer: dict, choices: list,
                      *, object_information: str = "", context: str = "", deep: bool = False, cancellation=None, connection_ready=None) -> dict:
    require_ai_request(profile, 'deep' if deep else 'fast')
    item = item.get('ai_item', item)
    selected = next((dict(choice) for choice in choices if choice['id'] == answer['choice']), None)
    if selected is None:
        raise AITextError(msg('상세설명에 사용할 판정 결과가 올바르지 않습니다.'))
    option = next((option for option in item['options'] if option['key'] == selected['label']), None)
    if option is None:
        raise AITextError('No per-item criteria match this verdict.')
    selected['description'] = option['description']
    checklist_item = {key: item[key] for key in (
        'id', 'title', 'question', 'check_level', 'impact_types', 'required_input', 'options')}
    numbered = "\n".join(f"{number}: {line}" for number, line in enumerate(sql.splitlines(), 1))
    schema = {
        "type": "object", "properties": {
            "detail_verdict": {"type": "string", "enum": list(DETAIL_VERDICTS)},
            "summary": {"type": "string"},
            "improvement": {"type": "string"},
            "locations": {"type": "array", "items": {
                "type": "object", "properties": {
                    "start_line": {"type": "integer"}, "end_line": {"type": "integer"},
                    "sql_excerpt": {"type": "string"}, "explanation": {"type": "string"},
                    "improvement": {"type": "string"},
                }, "required": ["start_line", "end_line", "sql_excerpt", "explanation", "improvement"],
                "additionalProperties": False,
            }},
        }, "required": ["detail_verdict", "summary", "improvement", "locations"],
        "additionalProperties": False,
    }
    text = request_profile_text(profile, mode='deep' if deep else 'fast',
        instructions=EXPLANATION_PROMPT + '\nThe initial verdict may come from Jev or a CLI model. '
            'Reassess the rule independently. Self-estimated confidence is not proof that the initial verdict is correct.',
        input_text=json.dumps({"numbered_sql": numbered, "object_information": metadata_payload(object_information),
                               'context': context,
                               "checklist_item": checklist_item,
                               "selected_result": {**{key: selected[key] for key in ('id', 'label', 'description')},
                                                   'confidence_source': answer.get('confidence_source', 'unknown')}},
                              ensure_ascii=False),
        schema_name="sql_check_explanation", output_schema=schema,
        reasoning_effort="high" if deep else "low",
        cancellation=cancellation, connection_ready=connection_ready,
    )
    try:
        result = json.loads(text)
        if (not isinstance(result, dict) or not isinstance(result.get("summary"), str)
                or not isinstance(result.get("improvement"), str)):
            raise ValueError
        if result.get('detail_verdict') not in DETAIL_VERDICTS:
            raise ValueError
        result['assessment'] = review_assessment(answer['choice'], result['detail_verdict'])
        locations = result.get("locations")
        if not isinstance(locations, list):
            raise ValueError
        if result['detail_verdict'] != 'review_needed' and locations:
            raise ValueError
        if locations and any(not isinstance(location, dict)
                             or not isinstance(location.get('explanation'), str)
                             or not location['explanation'].strip()
                             or not isinstance(location.get('improvement'), str)
                             or not location['improvement'].strip()
                             for location in locations):
            raise ValueError
        if not locations and (not result['summary'].strip()
                              or (result['detail_verdict'] == 'review_needed'
                                  and not result['improvement'].strip())):
            raise ValueError
        result["locations"] = [resolve_location(sql, location) for location in locations
                               if isinstance(location, dict)] if isinstance(locations, list) else []
        if result['detail_verdict'] != 'review_needed':
            result['locations'] = []
        return result
    except (ValueError, TypeError):
        raise AITextError(msg('상세설명 응답을 읽을 수 없습니다. 다시 요청하세요.')) from None
