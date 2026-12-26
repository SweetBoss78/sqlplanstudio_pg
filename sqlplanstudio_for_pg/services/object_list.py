"""Read-only object lists; partition metrics aggregate physical leaf tables."""
from common.db_objects import _connect


def fetch_object_list(profile,kind,schema=None,interrupted=lambda:False):
    from psycopg.rows import dict_row
    with _connect(profile) as connection,connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute('SET statement_timeout = 10000')
        def rows(statement,params=()):
            if interrupted():
                raise InterruptedError()
            cursor.execute(statement,params)
            result=cursor.fetchall()
            if interrupted():
                raise InterruptedError()
            return result
        if kind=='schemas':
            context=rows('SELECT current_schema() AS selected,current_database() AS database')[0]
            schemas=rows("SELECT nspname FROM pg_catalog.pg_namespace WHERE "
                "pg_catalog.has_schema_privilege(oid,'USAGE') AND "
                "(nspname !~ '^pg_' AND nspname<>'information_schema' OR nspname=current_schema()) "
                "ORDER BY nspname")
            return dict(context,schemas=[row['nspname'] for row in schemas])
        if kind=='tables':
            return rows('''WITH RECURSIVE chosen AS (
                SELECT c.oid,c.relname,c.relkind,n.nspname,
                    pg_catalog.obj_description(c.oid,'pg_class') AS comment
                FROM pg_catalog.pg_class c
                JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname=%s AND c.relkind IN ('r','p','m','f')
            ), family(root,relid) AS (
                SELECT oid,oid FROM chosen
                UNION ALL
                SELECT f.root,i.inhrelid FROM family f
                JOIN pg_catalog.pg_class parent ON parent.oid=f.relid AND parent.relkind='p'
                JOIN pg_catalog.pg_inherits i ON i.inhparent=f.relid
            ), totals AS (
                SELECT f.root,
                    sum(pg_catalog.pg_total_relation_size(c.oid)) AS size_bytes,
                    sum(s.n_live_tup) AS live_tuples,sum(s.n_dead_tup) AS dead_tuples,
                    sum(s.seq_scan) AS seq_scans,
                    sum(CASE WHEN s.relid IS NOT NULL THEN coalesce(s.idx_scan,0) END) AS index_scans
                FROM family f JOIN pg_catalog.pg_class c ON c.oid=f.relid
                LEFT JOIN pg_catalog.pg_stat_all_tables s ON s.relid=c.oid
                WHERE c.relkind<>'p' GROUP BY f.root
            ) SELECT c.*,coalesce(t.size_bytes,0) AS size_bytes,
                t.live_tuples,t.dead_tuples,t.seq_scans,t.index_scans,
                t.seq_scans+t.index_scans AS scans,
                round(100.0*t.live_tuples/nullif(t.live_tuples+t.dead_tuples,0),2) AS live_pct,
                round(100.0*t.dead_tuples/nullif(t.live_tuples+t.dead_tuples,0),2) AS dead_pct
                FROM chosen c LEFT JOIN totals t ON t.root=c.oid ORDER BY c.relname''',(schema,))
        if kind=='functions':
            return rows('''SELECT p.oid,p.proname AS name,p.prokind,n.nspname,
                pg_catalog.pg_get_function_identity_arguments(p.oid) AS arguments,
                pg_catalog.pg_get_function_result(p.oid) AS returns,
                l.lanname AS language,pg_catalog.obj_description(p.oid,'pg_proc') AS comment
                FROM pg_catalog.pg_proc p
                JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
                JOIN pg_catalog.pg_language l ON l.oid=p.prolang
                WHERE n.nspname=%s AND p.prokind IN ('f','p','w')
                ORDER BY p.proname,arguments''',(schema,))
        raise ValueError('Unsupported object list kind.')
