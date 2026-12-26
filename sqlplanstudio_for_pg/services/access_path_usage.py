"""On-demand generic-plan access paths, reusing the statistics snapshot metadata."""
from common.db_objects import _connect
from .plan_compound_usage import explainable_statement,extract_plan_compounds
from .index_fit import assess_used_index_seek
from .sql_access_paths import STATEMENT_ORDER
from .index_definition import parse_index_definition

# pg_stat_statements records these lookups too; the history analysis skips them.
GENERIC_PLAN_PREFIX='EXPLAIN (GENERIC_PLAN, VERBOSE, FORMAT JSON) '


def _display_order(group):
    """Index (none first), seek, operation, conditions; writes start with type and role."""
    writes=group['query_class']=='cud'
    statement=group['statement'].upper()
    return ((STATEMENT_ORDER.get(statement,len(STATEMENT_ORDER)),statement,group['role']) if writes else (),
        group['index'] or '',group['index_seek']['seek'],group['operation'],group['index_cond'] or '',
        group['filter_cond'] or '',-group['exec_time'],-group['calls'])


def _path_key(group):
    return tuple(group[name] for name in ('query_class','statement','role','operation','index_schema','index',
        'index_cond','filter_cond'))


def access_path_queries(statements,key):
    """One row per SQL, retaining every matching operation's plan location."""
    queries=[]
    for item in statements:
        operations=[operation for operation in item.get('plan_operations',()) if operation['key']==key]
        if not operations:
            continue
        starts=tuple(sorted({operation['line'] for operation in operations}))
        selected=dict(operations[0],line=starts[0],
            lines=tuple(sorted({line for operation in operations for line in operation['lines']})),
            operation=' / '.join(sorted({operation['operation'] for operation in operations})),
            operation_lines=starts,operation_count=len(operations))
        queries.append(dict(item,selected_operation=selected))
    return queries


def fetch_access_paths(profile,data,progress=lambda text:None,interrupted=lambda:False):
    from psycopg import sql
    from psycopg.rows import dict_row
    target,indexes=dict(data['target']),list(data['indexes'])
    statements=[dict(item) for item in data['statements']]
    compounds={}
    parent_indexes={}
    def resolve(schema,name):
        if schema==target['nspname'] and name==target['relname']:
            return target['oid'],target['column_names']
        return None
    with _connect(profile) as connection, connection.cursor(row_factory=dict_row) as cursor:
        if target.get('relkind')=='p':
            # Plans scan leaf partitions, not the selected partitioned parent.
            cursor.execute('''SELECT n.nspname,c.relname FROM pg_catalog.pg_partition_tree(%s) t
                JOIN pg_catalog.pg_class c ON c.oid=t.relid
                JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace''',(target['oid'],))
            target['access_relations']=frozenset((row['nspname'],row['relname']) for row in cursor.fetchall())
            cursor.execute('''SELECT n.nspname AS schema,c.relname AS index,
                pg_catalog.pg_get_indexdef(c.oid) AS definition
                FROM pg_catalog.pg_partition_tree(%s) t
                JOIN pg_catalog.pg_index i ON i.indrelid=t.relid
                JOIN pg_catalog.pg_class c ON c.oid=i.indexrelid
                JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                WHERE t.level>0''',(target['oid'],))
            for index in cursor.fetchall():
                try:
                    index['structure']=parse_index_definition(index['definition'])
                    index['columns']=index['structure']['columns']
                except Exception:
                    index['structure']=None
                    index['columns']='N/A'
                indexes.append(index)
            # Use index inheritance, not name suffixes, to identify one logical
            # access path across partitions (including nested partitioning).
            cursor.execute('''SELECT child_ns.nspname AS child_schema,child.relname AS child_index,
                root_ns.nspname AS parent_schema,root.relname AS parent_index
                FROM pg_catalog.pg_index i
                JOIN pg_catalog.pg_class root ON root.oid=i.indexrelid
                JOIN pg_catalog.pg_namespace root_ns ON root_ns.oid=root.relnamespace
                CROSS JOIN LATERAL pg_catalog.pg_partition_tree(i.indexrelid) t
                JOIN pg_catalog.pg_class child ON child.oid=t.relid
                JOIN pg_catalog.pg_namespace child_ns ON child_ns.oid=child.relnamespace
                WHERE i.indrelid=%s''',(target['oid'],))
            parent_indexes={(row['child_schema'],row['child_index']):
                (row['parent_schema'],row['parent_index']) for row in cursor.fetchall()}
        plan_failed=plan_skipped=plan_count=0
        failure_examples=[]
        for number,item in enumerate(statements,1):
            if interrupted():
                raise InterruptedError()
            progress(f'Access Path Analysis · GENERIC_PLAN · {number}/{len(statements)}')
            item['compound_keys']=set()
            item['plan_operations']=[]
            try:
                query,statement=explainable_statement(item['query'])
            except Exception:
                plan_skipped+=1
                continue
            try:
                if connection.info.server_version<160000:
                    raise ValueError('GENERIC_PLAN requires PostgreSQL 16 or later')
                # Isolated read-only planning; no ANALYZE, so nothing (writes included) executes.
                # Bound each lookup so a locked/expensive plan cannot hold the UI indefinitely.
                with connection.transaction():
                    cursor.execute('SET LOCAL statement_timeout = 3000')
                    cursor.execute(sql.SQL(GENERIC_PLAN_PREFIX)+sql.SQL(query),prepare=False)
                    payload=cursor.fetchone()
                item['generic_plan'],operations=extract_plan_compounds(next(iter(payload.values())),target,resolve,statement)
                item['plan_operations']=operations
                plan_count+=1
                for group in operations:
                    parent_index=parent_indexes.get((group['index_schema'],group['index']))
                    if parent_index is not None:
                        group['physical_index']=group['index']
                        group['index_schema'],group['index']=parent_index
                    key=group['key']=_path_key(group)
                    aggregate=compounds.setdefault(key,dict(group,sqls=0,calls=0,exec_time=0.0,operations=0,
                        index_conditions={},filters={},physical_indexes=set()))
                    for name,text in zip(('index_conditions','filters'),group['originals']):
                        if text:
                            aggregate[name][text]=None
                    if 'physical_index' in group:
                        aggregate['physical_indexes'].add(group['physical_index'])
                    aggregate['operations']+=1
                    if key not in item['compound_keys']:
                        aggregate['sqls']+=1
                        aggregate['calls']+=int(item['calls'])
                        aggregate['exec_time']+=float(item['total_exec_time'])
                        item['compound_keys'].add(key)
            except InterruptedError:
                raise
            except Exception as error:
                plan_failed+=1
                if len(failure_examples)<5:
                    failure_examples.append(str(item['queryid'])+': '+str(error).split('\n')[0])
        index_by_name={(index['schema'],index['index']):index for index in indexes}
        for group in compounds.values():
            group['index_seek']=assess_used_index_seek(index_by_name.get((group['index_schema'],group['index'])),group['index_seek_predicates'])
    return dict(data,statements=statements,
        compounds=sorted(compounds.values(),key=_display_order),
        plan_count=plan_count,plan_failed=plan_failed,plan_skipped=plan_skipped,
        plan_errors=tuple(failure_examples))
