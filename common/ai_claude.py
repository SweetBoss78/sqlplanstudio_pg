"""Claude Messages payload and response adaptation for structured AI features."""

import json
from .i18n import msg

from .ai_text import AITextError


def _schema(node):
    """Adapt only schema nodes; retain constraints in descriptions and app checks."""
    if not isinstance(node, dict):
        return node
    result = dict(node)
    removed = {key: result.pop(key) for key in (
        'minimum', 'maximum', 'exclusiveMinimum', 'exclusiveMaximum', 'multipleOf',
        'minLength', 'maxLength', 'maxItems', 'uniqueItems',
    ) if key in result}
    if result.get('minItems', 0) not in (0, 1):
        removed['minItems'] = result.pop('minItems')
    if removed:
        result['description'] = (result.get('description', '') + '\nConstraints: '
                                 + json.dumps(removed, ensure_ascii=False)).strip()
    for key in ('properties', '$defs', 'definitions'):
        if isinstance(result.get(key), dict):
            result[key] = {name: _schema(value) for name, value in result[key].items()}
    if result.get('type') == 'object':
        result['additionalProperties'] = False
    if isinstance(result.get('items'), dict):
        result['items'] = _schema(result['items'])
    for key in ('anyOf', 'allOf', 'oneOf'):
        if isinstance(result.get(key), list):
            result[key] = [_schema(value) for value in result[key]]
    return result


def build_payload(model, instructions, input_text, output_schema, effort, max_tokens):
    return {
        'model': model, 'max_tokens': max_tokens,
        'system': instructions,
        'messages': [{'role': 'user', 'content': input_text}],
        'thinking': {'type': 'adaptive'},
        'output_config': {
            'effort': 'low' if effort in ('none', 'minimal', 'low') else 'high',
            'format': {'type': 'json_schema', 'schema': _schema(output_schema)},
        },
    }


def parse_response(data):
    if not isinstance(data, dict) or data.get('type') != 'message':
        raise AITextError(msg('Claude 응답 형식을 읽을 수 없습니다.'))
    details = data.get('stop_details')
    if data.get('stop_reason') == 'refusal' or isinstance(details, dict) and details.get('type') == 'refusal':
        raise AITextError(msg('Claude가 요청을 거절하여 기존 내용을 유지했습니다.'))
    if data.get('stop_reason') != 'end_turn':
        raise AITextError(msg('Claude 응답이 완료되지 않아 기존 내용을 유지했습니다. 출력 한도 또는 요청 내용을 확인하세요.'))
    content = data.get('content')
    if not isinstance(content, list):
        raise AITextError(msg('Claude 응답에 결과 메시지가 없습니다.'))
    text = ''.join(block['text'] for block in content
                   if isinstance(block, dict) and block.get('type') == 'text' and isinstance(block.get('text'), str))
    if not text.strip():
        raise AITextError(msg('Claude 응답에 결과 메시지가 없습니다.'))
    return text
