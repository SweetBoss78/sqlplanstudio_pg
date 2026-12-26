"""Resolved metadata and shared table totals for the unified analysis window."""
from common.db_objects import ObjectInfo,ObjectSection,_connect,fetch_object_info
from .table_statistics import fetch_table_statistics


def fetch_analysis_info(profile,selected):
    from psycopg import Error
    info=fetch_object_info(profile,selected,include_value_statistics=True)
    try:
        result,snapshot=_with_statistics(profile,selected,info)
    except Error:
        section=next(section for section in info.sections if section.title=='Table')
        table=dict(zip(section.headers,section.rows[0]))
        result=info
        snapshot=dict(target=dict(nspname=table['Schema'],relname=table['Table'],relkind=table['Kind']),
                      statistics_unavailable=True)
    column_section=next(section for section in info.sections if section.title=='Column')
    names={'Type':'data_type','Comment':'comment','n_distinct':'n_distinct','Correlation':'correlation',
           'Most Common Values':'most_common_values','Most Common Freqs':'most_common_freqs'}
    snapshot['column_metadata']={}
    for row in column_section.rows:
        values=dict(zip(column_section.headers,row))
        snapshot['column_metadata'][values['Column']]={key:values.get(header) for header,key in names.items()}
    return result,snapshot


def _with_statistics(profile,selected,info):
    from psycopg.rows import dict_row
    with _connect(profile) as connection,connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute('SELECT c.oid,c.relkind,n.nspname,c.relname FROM pg_catalog.pg_class c '
            'JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace '
            'WHERE c.oid=pg_catalog.to_regclass(%s)',(info.table_name,))
        target=cursor.fetchone()
        if target is None:
            raise ValueError('Object changed or was removed. Please look it up again.')
        if selected.kind in ('i','I'):
            cursor.execute('SELECT indrelid FROM pg_catalog.pg_index WHERE indexrelid=%s',(selected.oid,))
            owner=cursor.fetchone()
            if owner is None or owner['indrelid']!=target['oid']:
                raise ValueError('Object changed or was removed. Please look it up again.')
        elif selected.oid!=target['oid']:
            raise ValueError('Object changed or was removed. Please look it up again.')
        # Views have metadata but no physical table statistics.
        if target['relkind'] not in ('r','p','m','f'):
            return info,dict(target=target)
        table=fetch_table_statistics(cursor,target)
        sizes={}
        if target['relkind']=='p':
            cursor.execute('''SELECT root.relname AS index,
                COALESCE(sum(pg_catalog.pg_relation_size(child.oid)),0) AS bytes
                FROM pg_catalog.pg_index i
                JOIN pg_catalog.pg_class root ON root.oid=i.indexrelid
                LEFT JOIN LATERAL pg_catalog.pg_partition_tree(i.indexrelid) t
                    ON t.isleaf AND t.level>0
                LEFT JOIN pg_catalog.pg_class child ON child.oid=t.relid
                WHERE i.indrelid=%s GROUP BY root.relname''',(target['oid'],))
            sizes={row['index']:round(row['bytes']/1048576,2) for row in cursor.fetchall()}
    replacements={
        'Table MB':(round((table['total_bytes']-table['index_bytes'])/1048576,2)
                    if table.get('total_bytes') is not None and table.get('index_bytes') is not None else None),
        'Index MB':round(table['index_bytes']/1048576,2) if table.get('index_bytes') is not None else None,
        'Est.Rows':table.get('estimated_rows'),'Dead Tuple':table.get('n_dead_tup'),
        'Live Tuple':table.get('n_live_tup'),
        'Last Analyzed':max((value for key in ('last_analyze','last_autoanalyze')
                             if (value:=table.get(key)) is not None),default=None),
        'Last Vacuum':max((value for key in ('last_vacuum','last_autovacuum')
                           if (value:=table.get(key)) is not None),default=None),
    }
    sections=[]
    for section in info.sections:
        result=[]
        for row in section.rows:
            values=dict(zip(section.headers,row))
            if section.title=='Table':
                values.update(replacements)
            elif section.title=='Index' and values['Index'] in sizes:
                values['Index MB']=sizes[values['Index']]
            result.append(tuple(values[name] for name in section.headers))
        sections.append(ObjectSection(section.title,section.headers,tuple(result)))
    return ObjectInfo(info.selected,info.table_name,tuple(sections)),dict(target=target,table=table)
