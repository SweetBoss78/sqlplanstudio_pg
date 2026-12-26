"""Allowlisted transaction-local tuning options; no SQL or UI dependencies."""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class ExecutionOption:
    name: str
    kind: str
    minimum: int = 90000
    version: str = '9.0'
    suggested: str = 'on'


OPTIONS = (
    ExecutionOption('work_mem', 'memory', suggested='64MB'),
    ExecutionOption('hash_mem_multiplier', 'real', 130000, '13', '2'),
    ExecutionOption('max_parallel_workers_per_gather', 'integer', 90600, '9.6', '2'),
    ExecutionOption('enable_nestloop', 'boolean'),
    ExecutionOption('enable_hashjoin', 'boolean'),
    ExecutionOption('enable_mergejoin', 'boolean'),
    ExecutionOption('enable_seqscan', 'boolean'),
    ExecutionOption('enable_indexscan', 'boolean'),
    ExecutionOption('enable_indexonlyscan', 'boolean', 90200, '9.2'),
    ExecutionOption('enable_bitmapscan', 'boolean'),
    ExecutionOption('jit', 'boolean', 110000, '11'),
    ExecutionOption('statement_timeout', 'timeout', suggested='0ms'),
)
BY_NAME = {item.name: item for item in OPTIONS}
CATALOG_SQL = """SELECT name, setting, unit, context FROM pg_catalog.pg_settings
                 WHERE name = ANY(%s) ORDER BY name"""


def validate_value(option, value):
    if not isinstance(value, str) or len(value) > 64:
        raise ValueError('Invalid execution option: ' + option.name)
    value = value.strip()
    patterns = {
        'boolean': r'(?:on|off)', 'integer': r'\d+', 'real': r'\d+(?:\.\d+)?',
        'memory': r'\d+(?:\.\d+)?\s*(?:B|kB|MB|GB|TB)',
        'timeout': r'\d+(?:\.\d+)?\s*(?:us|ms|s|min|h|d)',
    }
    if not re.fullmatch(patterns[option.kind], value):
        raise ValueError('Invalid execution option value: ' + option.name)
    return value


def normalize_options(value):
    result = {'enabled': False, 'finish': 'rollback', 'overrides': {}}
    if not isinstance(value, dict):
        return result
    result['enabled'] = value.get('enabled') is True
    result['finish'] = 'commit' if value.get('finish') == 'commit' else 'rollback'
    overrides = value.get('overrides', {})
    if not isinstance(overrides, dict):
        raise ValueError('Invalid execution options')
    for name, setting in overrides.items():
        if name not in BY_NAME:
            raise ValueError('Unsupported execution option: ' + str(name))
        result['overrides'][name] = validate_value(BY_NAME[name], setting)
    return result


def catalog_values(rows):
    return {name: {'value': str(value) + (unit or ''), 'context': context}
            for name, value, unit, context in rows}


def execution_preview(value):
    options = normalize_options(value)
    if not options['enabled']:
        return ''
    lines = ['BEGIN READ ONLY;']
    for name, setting in options['overrides'].items():
        lines.append("SET LOCAL " + name + " = '" + setting + "';")
    lines.extend(['-- SQL / EXPLAIN ANALYZE', options['finish'].upper() + ';'])
    return '\n'.join(lines)
