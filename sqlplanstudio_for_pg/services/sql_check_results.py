"""Validate complete initial-check inputs/results before publishing any rows."""
import math

from common.ai_text import AITextError
from common.i18n import tr
from .sql_check_prompts import FIXED_CHOICES


_ERRORS = {
    'config': 'Invalid checklist configuration. Check item IDs and verdict definitions before retrying.',
    'items': 'The initial-check response has missing, duplicate or unexpected items. No results were applied.',
    'verdict': 'The initial-check response contains an invalid verdict. No results were applied.',
    'confidence': 'The initial-check response contains invalid confidence or probability values. No results were applied.',
    'source': 'The initial-check response does not match the selected method or model. No results were applied.',
}


def _fail(kind):
    raise AITextError(tr('checker.result.invalid_' + kind, fallback=_ERRORS[kind]))


def _probability(value):
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value) and 0 <= value <= 1
    except OverflowError:
        return False


def check_items(config):
    """Prevent dict construction from silently overwriting configured IDs."""
    try:
        choices = config['choices']
        allowed = {choice['id'] for choice in FIXED_CHOICES}
        if not isinstance(choices, list):_fail('config')
        identifiers, labels = set(), set()
        option_ids = {}
        for choice in choices:
            identifier, label = choice['id'], choice['label']
            if (not isinstance(identifier, str) or not isinstance(label, str) or not label.strip()
                    or identifier in identifiers or label in labels):
                _fail('config')
            identifiers.add(identifier)
            labels.add(label)
            option_ids[label] = identifier
        if identifiers != allowed | {'skipped'}:_fail('config')
        sections = config['sections']
        if not isinstance(sections, list):_fail('config')
        items, seen = [], set()
        for section in sections:
            if not isinstance(section['items'], list):_fail('config')
            for item in section['items']:
                identifier = item['id']
                if (not isinstance(identifier, str) or not identifier.strip() or identifier in seen
                        or type(item.get('auto_check', True)) is not bool):
                    _fail('config')
                seen.add(identifier)
                if not item.get('auto_check', True):
                    if not isinstance(item['skip_reason'], str):_fail('config')
                else:
                    if (not isinstance(item['question'], str)
                            or not isinstance(item['check_level'], str)
                            or not isinstance(item['required_input'], str)
                            or not isinstance(item['impact_types'], list)
                            or not all(isinstance(value, str) for value in item['impact_types'])):
                        _fail('config')
                    options = item['options']
                    if not isinstance(options, list) or len(options) != len(allowed):_fail('config')
                    keys = [option['key'] for option in options]
                    if (not all(isinstance(key, str) and key in option_ids for key in keys)
                            or len(set(keys)) != len(keys)
                            or {option_ids[key] for key in keys} != allowed
                            or not all(isinstance(option['description'], str) for option in options)):
                        _fail('config')
                items.append(item)
        return tuple(items), option_ids
    except (KeyError, TypeError, AttributeError):
        _fail('config')


def normalize_check_result(result, *, questions, excluded, target):
    """Validate all rows first, then return a fresh config-ordered snapshot.

    CLI confidence remains a self-estimate with an empty distribution. Jev's
    real distribution is preserved. Local exclusions never come from the AI.
    """
    if not isinstance(result, dict):_fail('items')
    answers = result.get('answers')
    if (not isinstance(answers, dict) or set(answers) != set(questions)
            or set(questions).intersection(excluded)):
        _fail('items')
    source = 'model_estimate' if target.method == 'cli' else 'choice_probability'
    if (result.get('method', target.method) != target.method
            or result.get('provider', target.provider) != target.provider
            or result.get('model', target.model) != target.model
            or result.get('confidence_source', source) != source):
        _fail('source')
    normalized = {}
    for identifier, question in questions.items():
        answer = answers[identifier]
        if not isinstance(answer, dict) or answer.get('type') != 'choice':_fail('verdict')
        verdict = answer.get('choice')
        criteria = question['criteria']
        if not isinstance(verdict, str) or verdict not in criteria:_fail('verdict')
        confidence = answer.get('confidence')
        probabilities = answer.get('probabilities')
        if not _probability(confidence):_fail('confidence')
        if answer.get('confidence_source', source) != source:_fail('source')
        if target.method == 'cli':
            if probabilities != {}:_fail('confidence')
        elif (not isinstance(probabilities, dict) or set(probabilities) != set(criteria)
                or not all(_probability(value) for value in probabilities.values())
                or not math.isclose(sum(probabilities.values()), 1, abs_tol=0.01)
                or probabilities[verdict] + 0.000001 < max(probabilities.values())):
            _fail('confidence')
        normalized[identifier] = {
            'type': 'choice', 'choice': verdict, 'confidence': float(confidence),
            'probabilities': dict(probabilities), 'confidence_source': source,
        }
    for identifier, answer in excluded.items():
        if (not isinstance(answer, dict) or answer.get('choice') != 'skipped' or answer.get('local') is not True
                or answer.get('confidence') is not None or answer.get('probabilities') != {}
                or not isinstance(answer.get('reason'), str)):
            _fail('config')
        normalized[identifier] = {
            'type': 'choice', 'choice': 'skipped', 'probabilities': {}, 'confidence': None,
            'local': True, 'reason': answer['reason'], 'confidence_source': 'local',
        }
    return {'method': target.method, 'provider': target.provider, 'model': target.model,
            'confidence_source': source, 'answers': normalized}
