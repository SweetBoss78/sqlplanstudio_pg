"""Read-only SQL execution, stopping streaming at the requested row limit."""

from dataclasses import dataclass
from .i18n import msg
import re

from .db_explain import open_readonly_connection, publish_session


RESULT_ROW_LIMIT = 1000


@dataclass(frozen=True, slots=True)
class QueryResult:
    columns: tuple[str, ...]
    rows: tuple[tuple, ...]
    # Reached the receive cap; further rows are deliberately not probed.
    truncated: bool = False
    type_oids: tuple[int, ...] = ()


def _statement_start(sql: str) -> int:
    pos = 0
    while pos < len(sql):
        if sql[pos].isspace():
            pos += 1
        elif sql.startswith('--', pos):
            end = sql.find('\n', pos)
            pos = len(sql) if end < 0 else end + 1
        elif sql.startswith('/*', pos):
            depth = 1
            pos += 2
            while pos < len(sql) and depth:
                if sql.startswith('/*', pos):
                    depth += 1
                    pos += 2
                elif sql.startswith('*/', pos):
                    depth -= 1
                    pos += 2
                else:
                    pos += 1
            if depth:
                raise ValueError(msg('SQL 주석이 닫히지 않았습니다.'))
        else:
            break
    return pos


def split_explain_sql(sql: str) -> tuple[bool, str]:
    """Separate EXPLAIN from its statement, including same-line SQL."""
    body = sql.strip()
    start = _statement_start(body)
    prefix = re.match(r'EXPLAIN\b', body[start:], re.I)
    if not prefix:
        return False, body
    position = start + prefix.end()
    position += _statement_start(body[position:])
    if body[position:position + 1] == '(':
        end = body.find(')', position)
        if end < 0:
            raise ValueError('EXPLAIN options must end with a closing parenthesis.')
        position = end + 1
    else:
        while True:
            position += _statement_start(body[position:])
            option = re.match(r'(?:ANALYZE|VERBOSE)\b', body[position:], re.I)
            if not option:
                break
            position += option.end()
    return True, body[position:].strip()


def build_query_sql(sql: str) -> str:
    _explained, body = split_explain_sql(sql)
    position = _statement_start(body)
    while body[position:position + 1] == '(':
        position += 1
        position += _statement_start(body[position:])
    token = re.match(r'[A-Za-z]+', body[position:])
    if token is None or token.group().upper() not in {'SELECT', 'WITH', 'VALUES', 'TABLE'}:
        raise ValueError(msg('Execute는 SELECT·WITH·VALUES·TABLE 조회문만 실행할 수 있습니다.'))
    return body


async def fetch_query(profile, sql: str, *, row_limit: int = RESULT_ROW_LIMIT,
                      on_session=None, on_phase=None, execution_options=None,
                      on_execution_context=None) -> QueryResult:
    if type(row_limit) is not int or row_limit < 1:
        raise ValueError('Result row limit must be a positive integer.')
    sql = build_query_sql(sql)
    from .sql_execution_options import normalize_options
    from .db_execution_context import execution_environment
    options = normalize_options(execution_options)
    connection = await open_readonly_connection(profile, autocommit=options['enabled'])
    try:
        await publish_session(connection, on_session)
        from .db_stream import fetch_limited
        type_oids = []
        async with execution_environment(connection, options, on_execution_context) as context:
            columns,rows,reached_limit = await fetch_limited(connection,sql,row_limit,on_phase,
                drain_on_limit=options['enabled'], on_column_types=type_oids.extend)
            context['row_limit_reached'] = reached_limit
        return QueryResult(columns,rows,reached_limit,tuple(type_oids))
    finally:
        await connection.close()
