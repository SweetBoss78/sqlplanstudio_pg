"""Append local SQL execution history as daily Markdown files."""

from datetime import datetime
from pathlib import Path
import re
from threading import Lock

from common.db_profiles import PostgreSQLProfile


from ..paths import LOG_DIRECTORY
_write_lock = Lock()


def _code_block(text: str, language: str) -> str:
    fence = '`' * max(3, max((len(m[0]) + 1 for m in re.finditer(r'`+', text)), default=3))
    return f'{fence}{language}\n{text}\n{fence}\n'


def _value(value) -> str:
    return str(value).replace('`', '\\`').replace('\r', ' ').replace('\n', ' ')


def append_execution_log(*, started_at: datetime, finished_at: datetime,
                         profile: PostgreSQLProfile, operation: str, sql: str,
                         elapsed: float, plan: str = '', error: str = '',
                         cancelled: bool = False, execution_context=None,
                         ai_tuning: str = '') -> Path:
    """Only explicit connection fields are logged; result rows are not accepted."""
    path = LOG_DIRECTORY / f'{started_at:%Y%m%d}.md'
    status = 'Cancelled' if cancelled else 'Error' if error else 'Completed'
    lines = [
        '\n---\n',
        f'## {started_at:%Y-%m-%d %H:%M:%S.%f} — {operation}\n',
        f'- Started: {started_at.isoformat(timespec="milliseconds")}\n',
        f'- Finished: {finished_at.isoformat(timespec="milliseconds")}\n',
        f'- DB Profile: {_value(profile.name)}\n',
        '- DBMS: PostgreSQL\n',
        f'- Host: {_value(profile.host)}\n',
        f'- Port: {profile.port}\n',
        f'- Database: {_value(profile.database)}\n',
        f'- User: {_value(profile.user)}\n',
        f'- Search Path: {_value(getattr(profile, "search_path", None) or "DB default")}\n',
        f'- Operation: {operation}\n',
        f'- Status: {status}\n',
        f'- Elapsed (Sec): {elapsed:.3f}\n',
        '\n### SQL\n\n', _code_block(sql, 'sql'),
    ]
    if ai_tuning:
        lines.insert(-2, f'- AI Tuning: {_value(ai_tuning)}\n')
    if operation in ('Analyze', 'Plan', 'Generic Plan', 'Execute'):
        from common.explain_options import statement_options
        options = statement_options(sql)
        if options:
            lines.insert(-2, f'- EXPLAIN Options: {_value(options)}\n')
    if execution_context and execution_context.get('enabled'):
        applied = ', '.join(name + '=' + str(value)
                            for name, value in execution_context.get('applied', {}).items())
        requested = ', '.join(name + '=' + str(value)
                              for name, value in execution_context.get('requested', {}).items())
        lines.insert(-2, '- Execution Options: ' + _value(applied or 'No overrides') + '\n')
        lines.insert(-2, '- Requested Execution Options: ' + _value(requested or 'No overrides') + '\n')
        lines.insert(-2, '- Transaction: ' + _value(execution_context.get('transaction', '')) + '\n')
        if execution_context.get('row_limit_reached'):
            lines.insert(-2, '- Transaction Note: Row receive limit reached; ROLLBACK\n')
    if plan:
        lines.extend(['\n### Execution Plan\n\n', _code_block(plan, 'text')])
    if error:
        lines.extend(['\n### Error\n\n', _code_block(error, 'text')])
    with _write_lock:
        LOG_DIRECTORY.mkdir(parents=True, exist_ok=True)
        new_file = not path.exists() or path.stat().st_size == 0
        with path.open('a', encoding='utf-8', newline='\n') as stream:
            if new_file:
                stream.write(f'# SQL Execution Log — {started_at:%Y-%m-%d}\n')
            stream.write(''.join(lines))
    return path
