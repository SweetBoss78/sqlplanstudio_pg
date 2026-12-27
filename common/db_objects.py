"""PostgreSQL 오브젝트 식별과 읽기 전용 메타데이터 조회."""

from dataclasses import dataclass
from .i18n import msg
import re

from .db_profiles import PostgreSQLProfile


_IDENTIFIER = r'(?:"(?:[^"]|"")+"|[^\W\d][\w$]*)'
_QUALIFIED = re.compile(rf'\s*({_IDENTIFIER})\s*(?:\.\s*({_IDENTIFIER})\s*)?', re.UNICODE)
OBJECT_TYPES = {
    "r": "table", "p": "partitioned table", "i": "index", "I": "partitioned index",
    "v": "view", "m": "materialized view", "S": "sequence", "f": "foreign table",
}


def parse_object_identifier(value: str) -> tuple[str | None, str]:
    match = _QUALIFIED.fullmatch(value)
    if match is None:
        raise ValueError(msg('객체명 또는 스키마.객체명을 입력하세요. 대소문자를 구분하는 이름은 큰따옴표로 감싸세요.'))
    def normalize(part: str) -> str:
        return part[1:-1].replace('""', '"') if part.startswith('"') else part.lower()
    first, second = match.groups()
    return (normalize(first), normalize(second)) if second else (None, normalize(first))


@dataclass(frozen=True)
class DBObject:
    oid: int
    schema: str
    name: str
    kind: str

    @property
    def display_name(self) -> str:
        def quote(value: str) -> str:
            return '"' + value.replace('"', '""') + '"'
        return f"{quote(self.schema)}.{quote(self.name)}"


@dataclass(frozen=True)
class ObjectSection:
    title: str
    headers: tuple[str, ...]
    rows: tuple[tuple, ...]


@dataclass(frozen=True)
class ObjectInfo:
    selected: DBObject
    table_name: str
    sections: tuple[ObjectSection, ...]


def _connect(profile: PostgreSQLProfile):
    import psycopg
    profile.validate()
    connection = psycopg.connect(
        **profile.connection_parameters(), connect_timeout=10, autocommit=True,
        options="-c default_transaction_read_only=on -c statement_timeout=30000",
    )
    if getattr(profile, 'search_path', None) is not None:
        from .db_search_path import SET_SEARCH_PATH_SQL
        try:
            connection.execute(SET_SEARCH_PATH_SQL, (profile.search_path,))
        except BaseException:
            connection.close()
            raise
    return connection


def lookup_objects(profile: PostgreSQLProfile, schema: str | None, name: str) -> list[DBObject]:
    with _connect(profile) as connection, connection.cursor() as cursor:
        cursor.execute("""
            SELECT c.oid, n.nspname, c.relname, c.relkind
            FROM pg_catalog.pg_class c
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            WHERE c.relname = %s AND (%s::text IS NULL OR n.nspname = %s)
              AND c.relkind IN ('r', 'p', 'i', 'I', 'v', 'm', 'S', 'f')
            ORDER BY n.nspname, c.relname
        """, (name, schema, schema))
        objects = [DBObject(*row) for row in cursor.fetchall()]
        if schema is None and getattr(profile, 'search_path', None) is not None:
            cursor.execute('SELECT pg_catalog.to_regclass(%s)::oid', ('"' + name.replace('"', '""') + '"',))
            visible_oid = cursor.fetchone()[0]
            objects = [obj for obj in objects if obj.oid == visible_oid]
        return objects


def fetch_object_info(
    profile: PostgreSQLProfile, selected: DBObject, *, section_names: tuple[str, ...] | None = None,
    include_value_statistics: bool = False,
) -> ObjectInfo:
    if selected.kind not in ("r", "p", "i", "I", "v", "m", "f"):
        raise ValueError(msg('이 객체 유형의 상세 조회는 지원하지 않습니다.'))
    sections = []
    with _connect(profile) as connection, connection.cursor() as cursor:
        # 후보 선택 이후 삭제·재생성된 객체를 잘못 조회하지 않는다.
        cursor.execute("""
            SELECT c.oid FROM pg_catalog.pg_class c
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            WHERE c.oid = %s AND n.nspname = %s AND c.relname = %s AND c.relkind = %s
        """, (selected.oid, selected.schema, selected.name, selected.kind))
        if cursor.fetchone() is None:
            raise ValueError(msg('객체가 변경되었거나 삭제되었습니다. 다시 조회하세요.'))
        table_oid = selected.oid
        if selected.kind in ("i", "I"):
            cursor.execute("SELECT indrelid FROM pg_catalog.pg_index WHERE indexrelid = %s", (selected.oid,))
            owner = cursor.fetchone()
            if owner is None:
                raise ValueError(msg('인덱스의 소속 테이블을 찾을 수 없습니다.'))
            table_oid = owner[0]

        def section(title: str, sql: str) -> tuple[tuple, ...]:
            if title != "Table" and section_names is not None and title not in section_names:
                return ()
            cursor.execute(sql, (table_oid,))
            rows = tuple(cursor.fetchall())
            sections.append(ObjectSection(title, tuple(item.name for item in cursor.description), rows))
            return rows

        table_rows = section("Table", """
            SELECT n.nspname AS "Schema", c.relname AS "Table", c.relkind AS "Kind",
                   round(pg_catalog.pg_table_size(c.oid) / 1048576.0, 2) AS "Table MB",
                   round(pg_catalog.pg_indexes_size(c.oid) / 1048576.0, 2) AS "Index MB",
                   c.reltuples AS "Est.Rows", c.relispartition AS "Partition Child",
                   (SELECT count(*) FROM pg_catalog.pg_inherits WHERE inhparent = c.oid) AS "Children",
                   pg_catalog.pg_get_partkeydef(c.oid) AS "Partition Key",
                   (SELECT string_agg(format('%%I.%%I', pn.nspname, pc.relname), ', ')
                    FROM pg_catalog.pg_inherits inh
                    JOIN pg_catalog.pg_class pc ON pc.oid = inh.inhparent
                    JOIN pg_catalog.pg_namespace pn ON pn.oid = pc.relnamespace
                    WHERE inh.inhrelid = c.oid) AS "Parent",
                   greatest(st.last_analyze, st.last_autoanalyze) AS "Last Analyzed",
                   greatest(st.last_vacuum, st.last_autovacuum) AS "Last Vacuum",
                   st.n_dead_tup AS "Dead Tuple", st.n_live_tup AS "Live Tuple",
                   pg_catalog.obj_description(c.oid, 'pg_class') AS "Comment"
            FROM pg_catalog.pg_class c
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            LEFT JOIN pg_catalog.pg_stat_all_tables st ON st.relid = c.oid
            WHERE c.oid = %s
        """)
        if not table_rows:
            raise ValueError(msg('테이블 정보를 찾을 수 없습니다.'))
        table_name = DBObject(table_oid, table_rows[0][0], table_rows[0][1], table_rows[0][2]).display_name
        section("Index", """
            SELECT idx.relname AS "Index", am.amname AS "Method", ix.indisprimary AS "Primary",
                   ix.indisunique AS "Unique", ix.indisvalid AS "Valid",
                   round(pg_catalog.pg_relation_size(idx.oid) / 1048576.0, 2) AS "Index MB",
                   pg_catalog.pg_get_indexdef(idx.oid) AS "Definition"
            FROM pg_catalog.pg_index ix
            JOIN pg_catalog.pg_class idx ON idx.oid = ix.indexrelid
            JOIN pg_catalog.pg_am am ON am.oid = idx.relam
            WHERE ix.indrelid = %s ORDER BY idx.relname
        """)
        value_statistics = ('s.most_common_vals::text AS "Most Common Values", '
                            's.most_common_freqs::text AS "Most Common Freqs", '
                            if include_value_statistics else '')
        inherited_statistics = "s.inherited = (c.relkind = 'p')" if include_value_statistics else 'NOT s.inherited'
        section("Column", f"""
            SELECT a.attnum AS "Position", a.attname AS "Column",
                   pg_catalog.format_type(a.atttypid, a.atttypmod) AS "Type",
                   NOT a.attnotnull AS "Nullable",
                   pg_catalog.pg_get_expr(d.adbin, d.adrelid) AS "Default",
                   a.attidentity AS "Identity", a.attgenerated AS "Generated",
                   s.n_distinct AS "n_distinct", s.correlation AS "Correlation",
                   {value_statistics}
                   pg_catalog.col_description(a.attrelid, a.attnum) AS "Comment"
            FROM pg_catalog.pg_attribute a
            JOIN pg_catalog.pg_class c ON c.oid = a.attrelid
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            LEFT JOIN pg_catalog.pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
            LEFT JOIN pg_catalog.pg_stats s ON s.schemaname = n.nspname
                AND s.tablename = c.relname AND s.attname = a.attname AND {inherited_statistics}
            WHERE a.attrelid = %s AND a.attnum > 0 AND NOT a.attisdropped ORDER BY a.attnum
        """)
    return ObjectInfo(selected, table_name, tuple(
        item for item in sections if section_names is None or item.title in section_names
    ))
