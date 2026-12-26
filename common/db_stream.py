"""Bounded PostgreSQL single-row protocol on a disposable connection.

Keep wire-protocol handling isolated: single-row mode returns column metadata
even for an empty result, which AsyncCursor.stream() in psycopg 3.3.6 omits.
The caller always closes this connection, including unread results at the cap.
"""


async def fetch_limited(connection, sql, limit, on_phase=None, *, drain_on_limit=False,
                        on_column_types=None):
    from psycopg import errors, generators, pq
    from psycopg.adapt import Transformer

    rows = []
    columns = ()
    encoding = connection.info.encoding
    async with connection.lock:
        pgconn = connection.pgconn
        # Extended protocol accepts exactly one statement. No LIMIT, DECLARE,
        # server-side cursor, or second execution is introduced.
        pgconn.send_query_params(sql.encode(encoding),None)
        pgconn.set_single_row_mode()
        await connection.wait(generators.send(pgconn))
        transformer = Transformer.from_context(connection)
        first = True
        while True:
            result = await connection.wait(generators.fetch(pgconn))
            if result is None:
                return columns,tuple(rows),False
            if result.status not in (pq.ExecStatus.SINGLE_TUPLE,pq.ExecStatus.TUPLES_OK):
                if result.status in (pq.ExecStatus.FATAL_ERROR,pq.ExecStatus.BAD_RESPONSE):
                    raise errors.error_from_result(result,encoding=encoding)
                raise errors.ProgrammingError('Execute requires a query returning rows.')
            if first:
                columns = tuple(result.fname(i).decode(encoding) for i in range(result.nfields))
                if on_column_types is not None:
                    on_column_types(tuple(result.ftype(i) for i in range(result.nfields))
                                    if hasattr(result, 'ftype') else ())
                if on_phase is not None:
                    on_phase('fetching')
            if result.status == pq.ExecStatus.TUPLES_OK:
                first = False
                continue
            transformer.set_pgresult(result,set_loaders=first)
            first = False
            rows.append(transformer.load_row(0,tuple))
            if len(rows) >= limit:
                # Do not fetch an extra row merely to decide if more exist.
                # Stop server work. Explicit transactions also need protocol
                # synchronization below before their final ROLLBACK.
                try:
                    await connection.cancel_safe(timeout=5)
                except errors.Error:
                    if drain_on_limit:
                        raise
                    # Always close in fetch_query's finally, even on cancel failure.
                    pass
                if drain_on_limit:
                    # Reach protocol idle before issuing the transaction end.
                    # Discard queued rows without decoding or retaining them.
                    while (remaining := await connection.wait(generators.fetch(pgconn))) is not None:
                        if remaining.status in (pq.ExecStatus.FATAL_ERROR, pq.ExecStatus.BAD_RESPONSE):
                            error = errors.error_from_result(remaining, encoding=encoding)
                            if not isinstance(error, errors.QueryCanceled):
                                raise error
                return columns,tuple(rows),True
