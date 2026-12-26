"""One-shot, read-only PostgreSQL table, index and column statistics."""
from datetime import datetime
from collections import defaultdict

from common.db_objects import _connect, parse_object_identifier
from .index_definition import parse_index_definition
from .table_statistics import fetch_table_statistics


def fetch_stat_usage(profile, identifier, progress=lambda text:None, interrupted=lambda:False,*,base_snapshot=None):
    from psycopg import sql
    from psycopg.rows import dict_row
    schema,name=parse_object_identifier(identifier)
    qualified=sql.Identifier(schema,name) if schema else sql.Identifier(name)
    warnings=[]
    with _connect(profile) as connection, connection.cursor(row_factory=dict_row) as cursor:
        def rows(statement,params=()):
            if interrupted():
                raise InterruptedError()
            cursor.execute(statement,params)
            return cursor.fetchall()

        progress('Table statistics')
        found=rows('SELECT c.oid,c.relkind,n.nspname,c.relname FROM pg_catalog.pg_class c '
            'JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE c.oid=pg_catalog.to_regclass(%s)',
            (qualified.as_string(connection),))
        if not found:
            raise ValueError('Table not found in the selected search path: '+identifier)
        target=found[0]
        if target['relkind'] not in ('r','p','m','f'):
            raise ValueError('Select a table or materialized view, not an index or alias.')
        oid=target['oid']
        if base_snapshot and 'table' in base_snapshot:
            if base_snapshot['target']['oid']!=oid:
                raise ValueError('Object changed or was removed. Please look it up again.')
            table=base_snapshot['table']
            if 'partition_count' in base_snapshot['target']:
                target['partition_count']=base_snapshot['target']['partition_count']
        else:
            table=fetch_table_statistics(cursor,target,interrupted)
        progress('Index statistics')
        indexes=rows('''SELECT c.oid AS index_oid,n.nspname AS schema,c.relname AS index,
            pg_catalog.pg_get_indexdef(c.oid) AS definition,
            pg_catalog.pg_relation_size(c.oid) AS size_bytes,
            x.indisunique AS "unique",x.indisprimary AS "primary",x.indisvalid AS valid,
            s.idx_scan,s.idx_tup_read,s.idx_tup_fetch,i.idx_blks_read,i.idx_blks_hit
            FROM pg_catalog.pg_index x JOIN pg_catalog.pg_class c ON c.oid=x.indexrelid
            JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
            LEFT JOIN pg_catalog.pg_stat_all_indexes s ON s.indexrelid=c.oid
            LEFT JOIN pg_catalog.pg_statio_all_indexes i ON i.indexrelid=c.oid
            WHERE x.indrelid=%s ORDER BY c.relname''',(oid,))
        if target['relkind']=='p':
            children=rows('''SELECT root.indexrelid AS parent_index_oid,n.nspname AS schema,c.relname AS index,
                tn.nspname||'.'||tab.relname AS partition,
                pg_catalog.pg_get_indexdef(c.oid) AS definition,
                pg_catalog.pg_relation_size(c.oid) AS size_bytes,
                x.indisunique AS "unique",x.indisprimary AS "primary",x.indisvalid AS valid,
                s.idx_scan,s.idx_tup_read,s.idx_tup_fetch,i.idx_blks_read,i.idx_blks_hit
                FROM pg_catalog.pg_index root
                CROSS JOIN LATERAL pg_catalog.pg_partition_tree(root.indexrelid) t
                JOIN pg_catalog.pg_class c ON c.oid=t.relid
                JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                JOIN pg_catalog.pg_index x ON x.indexrelid=c.oid
                JOIN pg_catalog.pg_class tab ON tab.oid=x.indrelid
                JOIN pg_catalog.pg_namespace tn ON tn.oid=tab.relnamespace
                LEFT JOIN pg_catalog.pg_stat_all_indexes s ON s.indexrelid=c.oid
                LEFT JOIN pg_catalog.pg_statio_all_indexes i ON i.indexrelid=c.oid
                WHERE root.indrelid=%s AND t.level>0 AND t.isleaf
                ORDER BY n.nspname,c.relname''',(oid,))
            by_parent=defaultdict(list)
            for child in children:
                by_parent[child['parent_index_oid']].append(child)
            for index in indexes:
                index['children']=by_parent[index['index_oid']]
                for key in ('size_bytes','idx_scan','idx_tup_read','idx_tup_fetch','idx_blks_read','idx_blks_hit'):
                    values=[child[key] for child in index['children'] if child[key] is not None]
                    index[key]=sum(values) if values else None if index['children'] else 0
        for index in [item for root in indexes for item in (root,*root.get('children',()))]:
            try:
                index['structure']=parse_index_definition(index['definition'])
                index['columns']=index['structure']['columns']
            except Exception:
                index['columns']='N/A'
                index['structure']=None
                warnings.append('Could not parse index definition: '+index['index'])
        columns=rows('SELECT attnum,attname,atttypid FROM pg_catalog.pg_attribute WHERE attrelid=%s AND attnum>0 '
                     'AND NOT attisdropped ORDER BY attnum',(oid,))
        column_metadata=base_snapshot.get('column_metadata') if base_snapshot else None
        if column_metadata is None:
            metadata=rows('''SELECT a.attname,pg_catalog.format_type(a.atttypid,a.atttypmod) AS data_type,
                pg_catalog.col_description(a.attrelid,a.attnum) AS comment,
                s.n_distinct,s.correlation,s.most_common_vals::text AS most_common_values,
                s.most_common_freqs::text AS most_common_freqs
                FROM pg_catalog.pg_attribute a
                LEFT JOIN pg_catalog.pg_stats s ON s.schemaname=%s AND s.tablename=%s
                    AND s.attname=a.attname AND s.inherited=%s
                WHERE a.attrelid=%s AND a.attnum>0 AND NOT a.attisdropped''',
                (target['nspname'],target['relname'],target['relkind']=='p',oid))
            column_metadata={item['attname']:item for item in metadata}
        target['text_compatible_columns']=frozenset(item['attname'] for item in columns if item['atttypid'] in (25,1043))
        target['column_names']=frozenset(item['attname'] for item in columns)
        return dict(target=target,table=table,indexes=indexes,
            columns=[dict(attnum=item['attnum'],column=item['attname'],
                metadata=column_metadata.get(item['attname'],{})) for item in columns],
            sql_paths=[],compounds=[],statements=[],warnings=warnings,collected=datetime.now().astimezone(),
            analyzed=False,limited=False,plan_count=None)
