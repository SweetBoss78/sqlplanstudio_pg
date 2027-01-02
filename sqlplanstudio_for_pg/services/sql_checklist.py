"""Built-in SQL Checker rules and the user's choice of rules; no AI or DB requests."""

import json
from common.i18n import msg, output_language
from pathlib import Path
import re
from copy import deepcopy
from urllib.parse import urlsplit

from .sql_check_prompts import CHECK_GROUPS, FIXED_CHOICES


from common.ui_settings import read_ui_settings, update_ui_settings

from .. import paths

CHECKLIST_PATH = paths.PACKAGE_DIRECTORY / 'resources' / 'sql_check_list_setting.json'
DISABLED_KEY = 'sql_checker_disabled_rules'
DISABLED_REASON = '사용자가 이 규칙을 껐습니다.'
OPTION_ORDER = ('점검 필요', '점검 통과', '해당 없음', '판단 불가')
CHECK_LEVELS = ('필수', '권장')
IMPACT_TYPES = ('성능', '정합')



class ChecklistError(ValueError):
    pass


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ChecklistError(msg('중복된 JSON 속성: {p0}', p0=key))
        result[key] = value
    return result


def parse_checklist(text: str) -> dict:
    """Validate version 5/6 question files strictly."""
    try:
        data = json.loads(text, object_pairs_hook=_unique_object)
    except json.JSONDecodeError as error:
        raise ChecklistError(msg('JSON {p0}행 {p1}열: {p2}', p0=error.lineno, p1=error.colno, p2=error.msg)) from None
    if not isinstance(data, dict):
        raise ChecklistError(msg('체크리스트는 JSON 객체여야 합니다.'))
    if 'questions' not in data:
        raise ChecklistError('Legacy checklist format: use a version 5 or 6 questions file; the original backup is preserved.')
    if set(data) - {'version', 'option_order', 'questions'}:
        raise ChecklistError(msg('새 체크리스트에는 version·option_order·questions만 사용할 수 있습니다.'))
    version = data.get('version', 5)
    if type(version) is not int or version not in (5, 6):
        raise ChecklistError(msg('질문 파일의 version은 5 또는 6이어야 합니다.'))
    if data.get('option_order') != list(OPTION_ORDER):
        raise ChecklistError(msg('선택지 순서는 점검 필요 → 점검 통과 → 해당 없음 → 판단 불가로 고정합니다.'))
    questions = data.get('questions')
    if not isinstance(questions, dict) or not questions:
        raise ChecklistError(msg('questions에 점검 항목을 입력하세요.'))
    allowed = {'type', 'title', 'check_level', 'impact_types', 'required_input',
               'question', 'options', 'auto_check', 'skip_reason', 'learning_url'}
    for identifier, item in questions.items():
        if not re.fullmatch(r'[A-Z][A-Z0-9_]*', identifier):
            raise ChecklistError(msg('올바르지 않은 규칙 ID: {p0}', p0=identifier))
        if not isinstance(item, dict) or set(item) - allowed:
            raise ChecklistError(msg('{p0}: 지원하지 않는 항목 속성입니다.', p0=identifier))
        for key in ('title', 'required_input', 'question'):
            if not isinstance(item.get(key), str) or not item[key].strip():
                raise ChecklistError(msg('{p0}: {p1}에는 내용이 필요합니다.', p0=identifier, p1=key))
        if item.get('type') != 'choice' or item.get('check_level') not in CHECK_LEVELS:
            raise ChecklistError(msg('{p0}: type은 choice, 구분은 필수 또는 권장이어야 합니다.', p0=identifier))
        impacts = item.get('impact_types')
        if (not isinstance(impacts, list) or not impacts
                or any(not isinstance(value, str) or value not in IMPACT_TYPES for value in impacts)
                or len(set(impacts)) != len(impacts)):
            raise ChecklistError(msg('{p0}: 유형은 성능·정합 중 하나 이상이며 중복할 수 없습니다.', p0=identifier))
        options = item.get('options')
        if not isinstance(options, list) or len(options) != len(OPTION_ORDER):
            raise ChecklistError(msg('{p0}: 고정된 선택지 4개가 필요합니다.', p0=identifier))
        for label, option in zip(OPTION_ORDER, options):
            if (not isinstance(option, dict) or set(option) != {'key', 'description'}
                    or option.get('key') != label or not isinstance(option.get('description'), str)
                    or not option['description'].strip()):
                raise ChecklistError(msg('{p0}: 선택지 이름·순서와 설명을 확인하세요.', p0=identifier))
        enabled = item.get('auto_check', True)
        if type(enabled) is not bool:
            raise ChecklistError(msg('{p0}: auto_check는 true 또는 false이어야 합니다.', p0=identifier))
        if 'skip_reason' in item and not isinstance(item['skip_reason'], str):
            raise ChecklistError(msg('{p0}: 제외 사유는 문자열이어야 합니다.', p0=identifier))
        if not enabled and not item.get('skip_reason', '').strip():
            raise ChecklistError(msg('{p0}: 자동 점검을 끄면 제외 사유가 필요합니다.', p0=identifier))
        url = item.get('learning_url', '')
        if not isinstance(url, str):
            raise ChecklistError(msg('{p0}: 학습 자료 링크는 문자열이어야 합니다.', p0=identifier))
        if url:
            try:
                parsed = urlsplit(url)
                valid = (parsed.scheme == 'https' and bool(parsed.hostname)
                         and not parsed.username and not parsed.password
                         and not any(character.isspace() or ord(character) < 32 for character in url))
                parsed.port
            except ValueError:
                valid = False
            if not valid:
                raise ChecklistError(msg('{p0}: 올바른 HTTPS 학습 자료 링크를 입력하세요.', p0=identifier))
    data['version'] = version
    return data


def load_checklist_common() -> dict:
    """Assemble built-in prompts, answer definitions, and check groups."""
    choices = deepcopy(list(FIXED_CHOICES)) + [{'id': 'skipped', 'label': '점검 제외',
                                     'description': '자동 점검이 꺼져 있어 AI에 보내지 않는 항목입니다.'}]
    return {'choices': choices, 'groups': dict(CHECK_GROUPS)}


_QUESTION_LINE = "입력된 SQL이 '{p0}' 배드 패턴에 해당하는가?"
_QUESTION_PATTERN = re.compile("입력된 SQL이 '(.+)' 배드 패턴에 해당하는가\\?")


def _question_line(line: str) -> str:
    match = _QUESTION_PATTERN.fullmatch(line)
    return msg(_QUESTION_LINE, p0=msg(match[1])) if match else msg(line)


def localize_item(item: dict) -> dict:
    """Translate the shipped texts for display; user-edited texts stay as written.

    ai_item keeps the original so that translation never changes the AI criteria.
    """
    if output_language() is None:
        return item
    result = dict(deepcopy(item), ai_item=item)
    for key in ('title', 'required_input', 'skip_reason'):
        if key in result:
            result[key] = msg(result[key])
    result['question'] = '\n'.join(_question_line(line) for line in item['question'].split('\n'))
    for option in result['options']:
        option['description'] = msg(option['description'])
    return result


def load_checklist_config() -> dict:
    """Build runtime configuration with application-owned common settings."""
    data = parse_checklist(load_checklist_text())
    data.update(load_checklist_common())
    disabled = load_disabled_rules()
    sections = [{'id': key, 'title': title, 'items': []} for key, title in CHECK_GROUPS.items()]
    for identifier, source in data['questions'].items():
        item = dict(deepcopy(source), id=identifier, auto_check=identifier not in disabled)
        if not item['auto_check']:
            item['skip_reason'] = DISABLED_REASON
        sections[0 if item['check_level'] == CHECK_LEVELS[0] else 1]['items'].append(localize_item(item))
    data['sections'] = [section for section in sections if section['items']]
    return data


def load_checklist_text(path: Path = CHECKLIST_PATH) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        raise ChecklistError(msg('체크리스트 JSON 파일을 읽을 수 없습니다.')) from None


def load_disabled_rules() -> frozenset[str]:
    """Rules the user turned off; unreadable settings leave every rule on."""
    try:
        saved = read_ui_settings(paths.SETTINGS_PATH).get(DISABLED_KEY)
    except (OSError, ValueError):
        return frozenset()
    if saved is None:
        return _disabled_in_previous_copy()
    return frozenset(value for value in saved if isinstance(value, str)) if isinstance(saved, list) else frozenset()


def _disabled_in_previous_copy() -> frozenset[str]:
    """Until 26.12.28 each user had an editable copy; keep the rules turned off there."""
    try:
        questions = parse_checklist(load_checklist_text(
            paths.DATA_DIRECTORY / 'resources' / CHECKLIST_PATH.name))['questions']
    except ChecklistError:
        return frozenset()
    return frozenset(key for key, item in questions.items() if not item.get('auto_check', True))


def save_disabled_rules(identifiers) -> None:
    try:
        update_ui_settings(paths.SETTINGS_PATH, {DISABLED_KEY: sorted(identifiers)})
    except (OSError, ValueError):
        raise ChecklistError(msg('규칙 설정을 저장할 수 없습니다.')) from None
