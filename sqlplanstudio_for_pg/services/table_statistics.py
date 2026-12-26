"""Physical table statistics shared by metadata and performance views."""

def _aggregate_table_statistics(parts):
    """Sum physical leaf statistics; never double-count parent estimates."""
    if not parts:
        return {}
    result={}
    for key in parts[0]:
        values=[part[key] for part in parts if part[key] is not None]
        if key.startswith('last_') or key=='stats_reset':
            result[key]=max(values) if values else None
        elif key=='estimated_rows' and any(value<0 for value in values):
            result[key]=None  # At least one partition has no row estimate yet.
        else:
            result[key]=sum(values) if values else None
    return result


def fetch_table_statistics(cursor,target,interrupted=lambda:False):
    def rows(statement,params):
        if interrupted():
            raise InterruptedError()
        cursor.execute(statement,params)
        return cursor.fetchall()
    oid=target['oid']
    relation_ids=[oid]
    if target['relkind']=='p':
        partitions=rows('SELECT relid::oid AS relid FROM pg_catalog.pg_partition_tree(%s) WHERE isleaf',(oid,))
        relation_ids=[part['relid'] for part in partitions]
        target['partition_count']=len(relation_ids)
    table_parts=rows('''SELECT c.reltuples AS estimated_rows, c.relpages AS estimated_pages,
        pg_catalog.pg_relation_size(c.oid) AS heap_bytes,
        pg_catalog.pg_indexes_size(c.oid) AS index_bytes,
        pg_catalog.pg_total_relation_size(c.oid) AS total_bytes,
        s.seq_scan,s.seq_tup_read,s.idx_scan,s.idx_tup_fetch,
        s.n_tup_ins,s.n_tup_upd,s.n_tup_del,s.n_tup_hot_upd,s.n_live_tup,s.n_dead_tup,
        s.n_mod_since_analyze,s.last_vacuum,s.last_autovacuum,s.last_analyze,s.last_autoanalyze,
        s.vacuum_count,s.autovacuum_count,s.analyze_count,s.autoanalyze_count,
        i.heap_blks_read,i.heap_blks_hit,i.idx_blks_read,i.idx_blks_hit,
        i.toast_blks_read,i.toast_blks_hit, d.stats_reset
        FROM pg_catalog.pg_class c
        LEFT JOIN pg_catalog.pg_stat_all_tables s ON s.relid=c.oid
        LEFT JOIN pg_catalog.pg_statio_all_tables i ON i.relid=c.oid
        LEFT JOIN pg_catalog.pg_stat_database d ON d.datname=current_database()
        WHERE c.oid=ANY(%s::oid[])''',(relation_ids,))
    if target['relkind']=='p':
        table=_aggregate_table_statistics(table_parts)
    else:
        table=table_parts[0]
    return table
