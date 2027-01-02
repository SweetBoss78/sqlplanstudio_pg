"""Validated EXPLAIN options and PostgreSQL feature versions, without UI or DB I/O."""
from dataclasses import dataclass


@dataclass(frozen=True)
class ExplainOption:
    name: str
    minimum: int
    version: str
    analyze_only: bool = False


OPTIONS = (
    ExplainOption('buffers', 90000, '9.0'),
    ExplainOption('costs', 90000, '9.0'),
    ExplainOption('settings', 120000, '12'),
    ExplainOption('verbose', 90000, '9.0'),
    ExplainOption('timing', 90200, '9.2', True),
    ExplainOption('summary', 100000, '10'),
    ExplainOption('memory', 170000, '17'),
    ExplainOption('serialize', 170000, '17', True),
    ExplainOption('wal', 130000, '13', True),
)
MODES = ('analyze', 'plan', 'generic')


def defaults(mode):
    if mode not in MODES:
        raise ValueError('Unknown EXPLAIN mode')
    return {option.name: ('NONE' if option.name == 'serialize' else
            mode == 'analyze' if option.name in ('buffers', 'timing', 'summary') else
            True if option.name == 'costs' else False)
            for option in OPTIONS}


def normalize_settings(value):
    result = {mode: defaults(mode) for mode in MODES}
    if not isinstance(value, dict):
        return result
    for mode in MODES:
        saved = value.get(mode)
        if not isinstance(saved, dict):
            continue
        for name in result[mode]:
            item = saved.get(name)
            if name == 'serialize':
                if isinstance(item, str) and item.upper() in ('NONE', 'TEXT', 'BINARY'):
                    result[mode][name] = item.upper()
            elif isinstance(item, bool):
                result[mode][name] = item
    return result


def applicable(option, mode, server_version=None):
    if mode not in MODES:
        return False
    if server_version is not None and server_version < option.minimum:
        return False
    if option.analyze_only and mode != 'analyze':
        return False
    # Planning buffer reporting was added in PG13.
    if option.name == 'buffers' and mode != 'analyze':
        return server_version is None or server_version >= 130000
    return True


def explain_prefix(mode, settings, server_version=None):
    if mode not in MODES:
        raise ValueError('Unknown EXPLAIN mode')
    if mode == 'generic' and server_version is not None and server_version < 160000:
        raise ValueError('GENERIC_PLAN requires PostgreSQL 16 or later.')
    values = normalize_settings(settings)[mode]
    flags = ['ANALYZE ON'] if mode == 'analyze' else ['GENERIC_PLAN ON'] if mode == 'generic' else []
    for option in OPTIONS:
        if applicable(option, mode, server_version):
            value = values[option.name]
            flags.append(option.name.upper() + ' ' +
                         (value if option.name == 'serialize' else 'ON' if value else 'OFF'))
    return 'EXPLAIN (' + ', '.join(flags) + ')'


def statement_options(sql):
    """Describe a recorded EXPLAIN using its AST, without copying SQL text."""
    try:
        from common.sql_parser import ast, parse_sql
        statements = parse_sql(sql)
        if len(statements) != 1 or not isinstance(statements[0].stmt, ast.ExplainStmt):
            return ''
        parts = []
        for option in statements[0].stmt.options or ():
            value = option.arg
            if value is None:
                text = 'ON'
            elif isinstance(value, ast.Boolean):
                text = 'ON' if value.boolval else 'OFF'
            elif isinstance(value, ast.String):
                text = value.sval.upper()
            elif isinstance(value, ast.Integer):
                text = str(value.ival)
            else:
                continue
            parts.append(option.defname.upper() + ' ' + text)
        return ', '.join(parts) or 'PostgreSQL defaults'
    except Exception:
        return ''
