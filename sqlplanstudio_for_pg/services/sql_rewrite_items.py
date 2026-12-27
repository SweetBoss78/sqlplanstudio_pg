"""Require explicit coverage of every selected Checker rewrite item."""

from copy import deepcopy
from common.i18n import msg

from common.ai_text import AITextError


def checker_output_schema(base, context):
    selected = context.get('selected_items', []) if context else []
    identifiers = [entry.get('item', {}).get('id') for entry in selected]
    if (not identifiers or any(not isinstance(value, str) or not value for value in identifiers)
            or len(set(identifiers)) != len(identifiers)):
        raise AITextError(msg('수정할 점검 항목 목록이 올바르지 않습니다.'))
    schema = deepcopy(base)
    schema['properties']['item_results'] = {
        'type': 'array', 'items': {'type': 'object', 'properties': {
            'item_id': {'type': 'string', 'enum': identifiers},
            'status': {'type': 'string', 'enum': ['applied', 'already_resolved', 'not_applied']},
            'reason': {'type': 'string'},
        }, 'required': ['item_id', 'status', 'reason'], 'additionalProperties': False}}
    schema['required'].append('item_results')
    return schema, identifiers


def validate_item_results(data, identifiers):
    results = data.get('item_results')
    if (not isinstance(results, list) or len(results) != len(identifiers)
            or any(not isinstance(row, dict) or row.get('item_id') not in identifiers
                   or row.get('status') not in ('applied', 'already_resolved', 'not_applied')
                   or not isinstance(row.get('reason'), str) or not row['reason'].strip()
                   for row in results)
            or len({row['item_id'] for row in results}) != len(identifiers)):
        raise AITextError(msg('AI가 선택한 모든 항목의 처리 결과를 반환하지 않아 수정안을 적용하지 않았습니다. 다시 요청하세요.'))
    indexed = {row['item_id']: row for row in results}
    return tuple(indexed[value] for value in identifiers)
