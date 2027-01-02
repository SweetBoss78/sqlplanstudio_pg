"""Remembered auto-tuning choices: the user's rules, limits and AI mode."""

from dataclasses import asdict, dataclass, field
from uuid import uuid4

from common.ui_settings import read_ui_settings, update_ui_settings

from .rule_definitions import DEFAULT_RULES, INDEX, INDEX_RULES, SQL, TuningRule
from .session import Limits


KEY = 'auto_tuning'
RULE_LENGTH = 500
# Raise when default rules are added or merged, so that saved lists receive the change once.
RULES_VERSION = 6
_ADDED_RULES = {2: ('stop_when_enough',), 3: ('sql_check',), 4: ('mark_changes',),
                5: ('change_existing_index',),
                6: ('index_after_sql', 'index_worthwhile', 'index_bottleneck', 'index_selective', 'index_key_order',
                    'index_no_covering', 'index_no_function', 'index_append_only', 'index_limit')}
# minimal_change is part of sql_change_first; limit_index_strategy became the index rules.
_REPLACED_RULES = {'minimal_change', 'limit_index_strategy'}


@dataclass(frozen=True, slots=True)
class TuningSettings:
    rules: tuple[TuningRule, ...] = DEFAULT_RULES
    limits: Limits = field(default_factory=Limits)
    deep: bool = False
    # Write the report and save it as HTML when the tuning ends.
    auto_report: bool = False
    # Empty: the folder next to the program, wherever it is moved to.
    report_folder: str = ''
    # Tell the AI about earlier tuning reports. Empty folder: the default report folder.
    use_past_reports: bool = False
    past_folder: str = ''


def custom_rule(text, enabled=True, group=SQL):
    """A changed default becomes a custom rule: its built-in check no longer applies."""
    return TuningRule('user_' + uuid4().hex[:8], ' '.join(text.split())[:RULE_LENGTH], enabled=enabled,
                      group=group)


def _rules(items, version):
    defaults = {rule.id: rule for rule in DEFAULT_RULES}
    if version < RULES_VERSION:
        added = {rule_id for since, ids in _ADDED_RULES.items() if since > version for rule_id in ids}
        order = {rule_id: index for index, rule_id in enumerate(defaults)}
        index_off = any(item['id'] == 'limit_index_strategy' and not item['enabled'] for item in items)
        items = [item for item in items if item['id'] not in _REPLACED_RULES | added]
        index_rules = {rule.id for rule in INDEX_RULES}
        items += [{'id': rule_id, 'enabled': not (index_off and rule_id in index_rules)} for rule_id in added]
        items.sort(key=lambda item: order.get(item['id'], len(order)))
    rules = [rule for rule in DEFAULT_RULES if rule.locked]
    for item in items:
        default = defaults.get(item['id'])
        if default is not None and default.locked:
            continue
        text = default.text if default is not None else str(item['text'])[:RULE_LENGTH]
        if text.strip():
            group = default.group if default is not None else INDEX if item.get('group') == INDEX else SQL
            rules.append(TuningRule(str(item['id']), text, enabled=bool(item['enabled']), group=group))
    return tuple(rules)


def load_tuning_settings(path):
    """Unreadable or outdated values fall back to the defaults."""
    try:
        data = read_ui_settings(path).get(KEY) or {}
        return TuningSettings(_rules(data['rules'], data.get('rules_version', 1)) if 'rules' in data else DEFAULT_RULES,
                              Limits(**data.get('limits', {})), bool(data.get('deep', False)),
                              bool(data.get('auto_report', False)), str(data.get('report_folder') or ''),
                              bool(data.get('use_past_reports', False)), str(data.get('past_folder') or ''))
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return TuningSettings()


def save_tuning_settings(path, settings):
    update_ui_settings(path, {KEY: {
        'rules_version': RULES_VERSION,
        'rules': [{'id': rule.id, 'text': rule.text, 'enabled': rule.enabled, 'group': rule.group} for rule in settings.rules],
        'limits': asdict(settings.limits), 'deep': settings.deep,
        'auto_report': settings.auto_report, 'report_folder': settings.report_folder,
        'use_past_reports': settings.use_past_reports, 'past_folder': settings.past_folder}})
