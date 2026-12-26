"""On-demand snapshots of ordinary backend-owned temporary files."""

from datetime import datetime


async def observe_temp(cursor, target):
    await cursor.execute('SELECT pid FROM pg_catalog.pg_stat_activity '
                         'WHERE pid=%s AND backend_start=%s', (target['pid'], target['backend_start']))
    if await cursor.fetchone() is None:
        return {'status': 'ended', 'files': [], 'bytes': None}
    await cursor.execute('SELECT pid FROM pg_catalog.pg_stat_activity '
                         'WHERE leader_pid=%s', (target['pid'],))
    pids = [target['pid'], *[row['pid'] for row in await cursor.fetchall()]]
    await cursor.execute("SELECT oid, spcname FROM pg_catalog.pg_tablespace WHERE spcname <> 'pg_global'")
    spaces = await cursor.fetchall()
    files, failed = [], []
    # pg_ls_tmpdir scans directory metadata, not file contents. Filter filenames
    # on the server; never traverse directories or read file contents.
    pattern = '^pgsql_tmp(' + '|'.join(str(int(pid)) for pid in pids) + r')\.'
    for space in spaces:
        try:
            await cursor.execute('SELECT name, size, modification FROM pg_catalog.pg_ls_tmpdir(%s) '
                                 'WHERE name ~ %s', (space['oid'], pattern))
            for row in await cursor.fetchall():
                files.append({**row, 'tablespace': space['spcname']})
        except Exception:
            failed.append(space['spcname'])
    await cursor.execute('SELECT pid FROM pg_catalog.pg_stat_activity '
                         'WHERE pid=%s AND backend_start=%s', (target['pid'], target['backend_start']))
    valid = await cursor.fetchone() is not None
    return {'status': 'ended' if not valid else 'partial' if failed else 'observed',
            'bytes': sum(row['size'] for row in files) if valid and len(failed) < len(spaces) else None,
            'files': files, 'failed': failed, 'pids': pids,
            'observed_at': datetime.now().astimezone()}
