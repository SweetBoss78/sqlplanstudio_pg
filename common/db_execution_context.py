"""One read-only transaction, with SET LOCAL values and deterministic cleanup."""
import asyncio
from contextlib import asynccontextmanager

from .sql_execution_options import BY_NAME, CATALOG_SQL, catalog_values, normalize_options


@asynccontextmanager
async def execution_environment(connection, options=None, on_context=None):
    options = normalize_options(options)
    context = {'enabled': options['enabled'], 'requested': options['overrides'],
               'applied': {}, 'finish': options['finish'], 'transaction': ''}
    def publish():
        if on_context is not None:
            on_context(dict(context))
    if not options['enabled']:
        yield context
        return
    begun = False
    try:
        await connection.execute('BEGIN READ ONLY')
        begun = True
        context['transaction'] = 'OPEN'
        publish()
        names = list(options['overrides'])
        if names:
            cursor = await connection.execute(CATALOG_SQL, (names,))
            available = catalog_values(await cursor.fetchall())
            for name in names:
                if (connection.info.server_version < BY_NAME[name].minimum or name not in available
                        or available[name]['context'] not in ('user', 'superuser')):
                    raise ValueError('Execution option is not supported by this server: ' + name)
            for name, value in options['overrides'].items():
                cursor = await connection.execute('SELECT pg_catalog.set_config(%s, %s, true)', (name, value))
                context['applied'][name] = str((await cursor.fetchone())[0])
                publish()
        yield context
        # A bounded Execute may cancel server work at the receive cap.
        command = 'ROLLBACK' if context.get('row_limit_reached') else options['finish'].upper()
        await connection.execute(command)
        begun = False
        context['transaction'] = command
        publish()
    except BaseException:
        if begun:
            try:
                await asyncio.wait_for(connection.execute('ROLLBACK'), timeout=5)
                context['transaction'] = 'ROLLBACK'
            except BaseException:
                context['transaction'] = 'ROLLBACK FAILED; CONNECTION CLOSED'
        publish()
        raise
