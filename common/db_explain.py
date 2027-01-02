"""PostgreSQL 실행계획 SQL 구성과 일회성 비동기 조회."""

import re
from .i18n import msg

from common.db_profiles import PostgreSQLProfile


def explain_execution_options(sql: str) -> dict[str,bool]:
    """Read effective EXPLAIN flags without rewriting user SQL or comments."""
    from common.sql_parser import ast,parse_sql
    try:
        statements=parse_sql(sql)
    except Exception as error:
        raise ValueError(str(error)) from error
    if len(statements)!=1 or not isinstance(statements[0].stmt,ast.ExplainStmt):
        raise ValueError('A single EXPLAIN statement is required.')
    result={'generic_plan':False,'analyze':False}
    for option in statements[0].stmt.options or ():
        name='analyze' if option.defname=='analyse' else option.defname
        if name not in result:
            continue
        value=option.arg
        if value is None:
            enabled=True
        elif isinstance(value,ast.Boolean):
            enabled=value.boolval
        elif isinstance(value,ast.Integer) and value.ival in (0,1):
            enabled=bool(value.ival)
        elif isinstance(value,ast.String):
            text=value.sval.lower()
            if text not in ('true','false','on','off','yes','no','1','0'):
                raise ValueError('Invalid EXPLAIN option: '+name)
            enabled=text in ('true','on','yes','1')
        else:
            raise ValueError('Invalid EXPLAIN option: '+name)
        result[name]=enabled
    if result['generic_plan'] and result['analyze']:
        raise ValueError('GENERIC_PLAN cannot be combined with ANALYZE.')
    return result


def build_explain_sql(sql: str, *, analyze: bool, generic_plan: bool = False,
                      explain_settings=None, server_version=None) -> str:
    from .db_query import split_explain_sql

    _explained, body = split_explain_sql(sql)
    if not body:
        raise ValueError(msg('실행할 SQL을 입력하세요. EXPLAIN 다음 줄부터 SQL을 작성하세요.'))
    if analyze and generic_plan:
        raise ValueError('GENERIC_PLAN cannot be combined with ANALYZE.')
    prefix = ('EXPLAIN (GENERIC_PLAN)' if generic_plan else
              'EXPLAIN (ANALYZE, BUFFERS, COSTS OFF)' if analyze else 'EXPLAIN')
    if explain_settings is not None:
        from .explain_options import explain_prefix
        mode = 'generic' if generic_plan else 'analyze' if analyze else 'plan'
        prefix = explain_prefix(mode, explain_settings, server_version)
    return f"{prefix}\n{body}"


async def open_readonly_connection(profile: PostgreSQLProfile, *, autocommit: bool = True):
    """Open a one-shot read-only connection for plan or result queries."""
    import psycopg

    profile.validate()
    connection = await psycopg.AsyncConnection.connect(
        **profile.connection_parameters(),
        connect_timeout=10,
        autocommit=autocommit,
        options="-c default_transaction_read_only=on -c statement_timeout=0",
    )
    if getattr(profile, 'search_path', None) is not None:
        from .db_search_path import SET_SEARCH_PATH_SQL
        try:
            await connection.execute(SET_SEARCH_PATH_SQL, (profile.search_path,))
        except BaseException:
            await connection.close()
            raise
    return connection


async def publish_session(connection, callback):
    """Identify this backend before sending application SQL."""
    if callback is not None:
        async with connection.cursor() as cursor:
            await cursor.execute('SELECT backend_start FROM pg_catalog.pg_stat_activity WHERE pid = pg_backend_pid()')
            row = await cursor.fetchone()
        callback({'pid': connection.info.backend_pid, 'backend_start': row[0]})


async def fetch_explain(profile: PostgreSQLProfile, sql: str, *, on_session=None, on_phase=None,
                        generic_plan: bool = False, explain_settings=None, on_statement=None,
                        execution_options=None, on_execution_context=None) -> str:
    """조회 또는 취소 후 연결을 닫으며 연결 풀이나 유지 세션은 사용하지 않는다."""
    if generic_plan:
        # Unbound $n parameters require simple protocol. Keep its statement
        # boundary as strict as the extended-protocol path used by other modes.
        options=explain_execution_options(sql)
        if not options['generic_plan']:
            raise ValueError('Generic Plan requires a single EXPLAIN (GENERIC_PLAN) statement without ANALYZE.')
    connection = await open_readonly_connection(profile)
    try:
        if generic_plan and connection.info.server_version<160000:
            raise ValueError('GENERIC_PLAN requires PostgreSQL 16 or later.')
        if explain_settings is not None:
            flags = explain_execution_options(sql)
            sql = build_explain_sql(sql, analyze=flags['analyze'], generic_plan=generic_plan,
                explain_settings=explain_settings, server_version=connection.info.server_version)
        if on_statement is not None:
            on_statement(sql)
        await publish_session(connection, on_session)
        from .db_execution_context import execution_environment
        async with execution_environment(connection, execution_options, on_execution_context):
            async with connection.cursor() as cursor:
                # Other modes use extended protocol; generic SQL was validated above.
                await cursor.execute(sql, prepare=not generic_plan)
                if on_phase is not None:
                    on_phase('fetching')
                rows = await cursor.fetchall()
                return "\n".join(str(row[0]) for row in rows)
    finally:
        await connection.close()
