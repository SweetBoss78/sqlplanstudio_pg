"""On-demand column usage parsed from the SQL recorded in pg_stat_statements."""
from datetime import datetime
from collections import Counter, defaultdict

from common.db_objects import _connect
from .access_path_usage import GENERIC_PLAN_PREFIX,fetch_access_paths
from .column_usage import analyze_column_usage
from .index_fit import assess_index_fit
from .sql_access_paths import SqlAccessPaths
from .sql_conditions.analyzer import Resolution


class _ConditionResolver:
    """Name lookup for the condition analyzer, sharing the column usage cache."""
    def __init__(self,lookup):
        self._lookup=lookup
        self._columns={}

    def resolve(self,schema,name):
        found=self._lookup(schema,name)
        if found is None:
            return Resolution('not_found',schema_name=schema)
        oid,columns=found
        self._columns[oid]=columns
        return Resolution('resolved',oid,schema)

    def columns(self,oid):
        return self._columns.get(oid)


def analyze_sql_history(profile,data,progress=lambda text:None,interrupted=lambda:False):
    """Fill the statistics snapshot with column usage, then generic-plan access paths."""
    return fetch_access_paths(profile,fetch_column_usage(profile,data,progress,interrupted),progress,interrupted)


def fetch_column_usage(profile,data,progress=lambda text:None,interrupted=lambda:False):
    from psycopg import sql
    from psycopg.rows import dict_row
    target,indexes=data['target'],data['indexes']
    oid=target['oid']
    with _connect(profile) as connection, connection.cursor(row_factory=dict_row) as cursor:
        def rows(statement,params=()):
            if interrupted():
                raise InterruptedError()
            cursor.execute(statement,params)
            return cursor.fetchall()

        cache={}
        def resolve(schema,name):
            key=(schema,name)
            if key not in cache:
                relation=sql.Identifier(schema,name) if schema else sql.Identifier(name)
                result=rows('SELECT c.oid,a.attname,a.attnum FROM pg_catalog.pg_class c '
                    'JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped '
                    'WHERE c.oid=pg_catalog.to_regclass(%s)',(relation.as_string(connection),))
                cache[key]=(result[0]['oid'],{item['attname']:item['attnum'] for item in result}) if result else None
            return cache[key]
        usages=defaultdict(Counter)
        calls=Counter()
        statements=[]
        sql_paths=SqlAccessPaths(target,_ConditionResolver(resolve))
        predicate_roles=defaultdict(set)
        skipped=unresolved=0
        progress('pg_stat_statements')
        extension=rows("SELECT n.nspname FROM pg_catalog.pg_extension e JOIN pg_catalog.pg_namespace n "
                       "ON n.oid=e.extnamespace WHERE e.extname='pg_stat_statements'")
        if not extension:
            raise ValueError('pg_stat_statements is not installed in this database. SQL history analysis is unavailable.')
        try:
            candidates=rows(sql.SQL('''SELECT queryid, max(query) AS query, sum(calls) AS calls,
                sum(total_exec_time) AS total_exec_time FROM {}.pg_stat_statements
                WHERE dbid=(SELECT oid FROM pg_catalog.pg_database WHERE datname=current_database())
                AND query IS NOT NULL AND strpos(lower(query),lower(%s))>0
                AND NOT starts_with(query,%s)
                GROUP BY queryid ORDER BY sum(total_exec_time) DESC LIMIT 1001''').format(
                    sql.Identifier(extension[0]['nspname'])),(target['relname'],GENERIC_PLAN_PREFIX))
        except InterruptedError:
            raise
        except Exception as error:
            raise ValueError('pg_stat_statements could not be read: '+str(error)) from error
        total_exec_time=rows(sql.SQL('''SELECT coalesce(sum(total_exec_time),0) AS total FROM {}.pg_stat_statements
            WHERE dbid=(SELECT oid FROM pg_catalog.pg_database WHERE datname=current_database())
            AND NOT starts_with(query,%s)''').format(sql.Identifier(extension[0]['nspname'])),
            (GENERIC_PLAN_PREFIX,))[0]['total']
        limited=len(candidates)>1000
        candidates=candidates[:1000]
        for number,item in enumerate(candidates,1):
            if interrupted():
                raise InterruptedError()
            progress(f'Column Usage · {number}/{len(candidates)}')
            locations={}
            index_groups=[]
            try:
                matched,observations,unknown=analyze_column_usage(item['query'],oid,resolve,
                    locations=locations,index_groups=index_groups)
            except InterruptedError:
                raise
            except Exception:
                skipped+=1
                continue
            if not matched:
                continue
            unresolved+=unknown
            statements.append(item)
            try:
                sql_paths.add(item)
            except Exception:
                sql_paths.failed+=1
            touched=set()
            for column,purpose in observations:
                usages[column][purpose]+=1
                touched.add(column)
            for column in touched:
                calls[column]+=int(item['calls'])
                usages[column]['SQLs']+=1
            item['columns']=tuple(sorted(touched))
            item['locations']=locations
            for group in index_groups:
                for column,kinds in group['seek_predicates']:
                    predicate_roles[column].update(kinds)
                    if 'OR' in group['logic'] or 'NOT' in group['logic']:
                        predicate_roles[column].add('CHECK')
    column_rows=[]
    for item in data['columns']:
        name=item['column']
        modes=set(predicate_roles[name])
        if len(modes)>1:
            modes.add('CHECK')
        fit=assess_index_fit(indexes,(name,),((name,tuple(sorted(modes))),) if modes else ())
        column_rows.append(dict(attnum=item['attnum'],column=name,metadata=item['metadata'],
            calls=calls[name],index_fit=fit,**usages[name]))
    return dict(data,columns=column_rows,statements=statements,analyzed=True,
        sql_paths=sql_paths.result(indexes),sql_untraced=sql_paths.untraced,sql_failed=sql_paths.failed,
        total_exec_time=float(total_exec_time),
        collected=datetime.now().astimezone(),candidates=len(candidates),limited=limited,
        skipped=skipped,unresolved=unresolved)
