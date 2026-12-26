"""Optional, parse-local leading-index-key checks against Index Cond only."""

import re

from common.db_objects import _connect, parse_object_identifier
from common.sql_highlighter import sql_token_spans
from common.i18n import tr
from ..models import AnalysisWarning


_IDENT = r'(?:"(?:[^"]|"")+"|[^\W\d][\w$]*)'
_REFERENCE = re.compile(rf'{_IDENT}(?:\s*\.\s*{_IDENT})*')
_SCAN = re.compile(r'^(?:(?:Parallel )?Index (?:Only )?Scan(?: Backward)? using |Bitmap Index Scan on )', re.I)
_RESOLVE_SQL = """
SELECT tab.oid
FROM pg_catalog.pg_index ix
JOIN pg_catalog.pg_class idx ON idx.oid = ix.indexrelid
JOIN pg_catalog.pg_class tab ON tab.oid = ix.indrelid
JOIN pg_catalog.pg_namespace ns ON ns.oid = tab.relnamespace
WHERE idx.relname = %s AND (%s::text IS NULL OR ns.nspname = %s)
  AND (%s::text IS NULL OR tab.relname = %s)
  AND (%s::text IS NOT NULL OR idx.oid = pg_catalog.to_regclass(%s))
"""
_KEYS_SQL = """
SELECT idx.oid, ns.nspname, tab.relname, keys.pos,
       pg_catalog.pg_get_indexdef(ix.indexrelid, keys.pos, true), att.attname,
       idx.relname, pg_catalog.pg_get_indexdef(ix.indexrelid),
       pg_catalog.pg_get_expr(ix.indpred, ix.indrelid)
FROM pg_catalog.pg_index ix
JOIN pg_catalog.pg_class idx ON idx.oid = ix.indexrelid
JOIN pg_catalog.pg_class tab ON tab.oid = ix.indrelid
JOIN pg_catalog.pg_namespace ns ON ns.oid = tab.relnamespace
CROSS JOIN LATERAL pg_catalog.generate_series(1, ix.indnkeyatts::int) keys(pos)
LEFT JOIN pg_catalog.pg_attribute att
  ON att.attrelid = tab.oid AND att.attnum = ix.indkey[keys.pos - 1]
WHERE tab.oid = %s
ORDER BY idx.oid, keys.pos
"""


def _unquote(value):
    return value[1:-1].replace('""', '"') if value.startswith('"') else value.lower()


def _condition(node):
    return ' '.join(line.strip().partition('Index Cond:')[2].strip()
                    for line in node.raw_lines if line.strip().startswith('Index Cond:'))


def _columns(condition, node):
    # Mask literal values/comments so a column name inside a value cannot match.
    chars = list(condition)
    for kind, start, end in sql_token_spans([condition])[0]:
        if kind in ('string', 'comment'):
            chars[start:end] = ' ' * (end - start)
    text = ''.join(chars)
    aliases = set()
    if node.relation_name:
        _schema, relation = parse_object_identifier(node.relation_name)
        aliases.add(relation)
        suffix = node.op_name.rsplit(node.relation_name, 1)[-1].strip()
        if re.fullmatch(_IDENT, suffix):
            aliases.add(_unquote(suffix))
    columns = set()
    for match in _REFERENCE.finditer(text):
        parts = re.findall(_IDENT, match.group())
        # Ignore function identifiers, type names and references to outer aliases.
        if text[match.end():].lstrip().startswith('(') or text[:match.start()].rstrip().endswith('::'):
            continue
        if len(parts) > 1 and _unquote(parts[-2]) not in aliases:
            continue
        columns.add(_unquote(parts[-1]))
    return tuple(sorted(columns))


def check_index_scans(result, profile, *, progress=None):
    by_id = {node.id: node for node in result.nodes}
    nodes = [node for node in result.nodes if node.index_name and _SCAN.match(node.op_name)]
    if not nodes:
        return result
    if progress:
        progress(0, len(nodes))
    # One connection, one lookup per unique index in THIS parse; no global cache.
    cache = {}
    resolved = {}
    table_metadata = {}
    try:
        with _connect(profile) as connection, connection.cursor() as cursor:
            for position, node in enumerate(nodes):
                if progress:
                    progress(position, len(nodes))
                try:
                    schema, index = parse_object_identifier(node.index_name)
                    relation = node
                    if not relation.relation_name:
                        parent = by_id.get(node.parent_id)
                        while parent is not None:
                            if parent.relation_name:
                                relation = parent
                                break
                            parent = by_id.get(parent.parent_id)
                    table_schema, table = (parse_object_identifier(relation.relation_name)
                                           if relation.relation_name else (None, None))
                    schema = schema or table_schema
                    key = schema, table
                    # Known tables resolve once; bitmap-only plans fall back to
                    # resolving their index. All index definitions are then read
                    # once per table OID for this analysis.
                    resolve_key = key if table else (schema, None, index)
                    if resolve_key not in resolved:
                        if table:
                            table_name = '"' + table.replace('"', '""') + '"'
                            if schema:
                                table_name = '"' + schema.replace('"', '""') + '".' + table_name
                            cursor.execute('SELECT pg_catalog.to_regclass(%s)::oid', (table_name,))
                            resolved[resolve_key] = cursor.fetchone()[0]
                        else:
                            quoted_index = '"' + index.replace('"', '""') + '"'
                            cursor.execute(_RESOLVE_SQL, (index, schema, schema, table, table,
                                                          schema, quoted_index))
                            found = cursor.fetchall()
                            resolved[resolve_key] = found[0][0] if len(found) == 1 else None
                    table_oid = resolved[resolve_key]
                    if table_oid not in cache:
                        if table_oid is None:
                            cache[table_oid] = []
                        else:
                            cursor.execute(_KEYS_SQL, (table_oid,))
                            cache[table_oid] = cursor.fetchall()
                        grouped = {}
                        for row in cache[table_oid]:
                            grouped.setdefault(row[0], {'schema': row[1], 'table': row[2],
                                'name': row[6], 'definition': row[7], 'predicate': row[8]})
                        table_metadata[table_oid] = tuple(grouped.values())
                    node.index_metadata = table_metadata[table_oid]
                    rows = [row for row in cache[table_oid] if row[6] == index]
                    if not rows or len({row[0] for row in rows}) != 1:
                        node.index_scan_note = tr('plan.index_scan.unavailable')
                        result.warnings.append(AnalysisWarning('INDEX_METADATA_UNAVAILABLE',
                                               node.index_scan_note, node_id=node.id))
                        continue
                    node.index_key_definitions = tuple(row[4] for row in rows)
                    condition = _condition(node)
                    node.index_cond_columns = _columns(condition, relation)
                    used, unknown = 0, False
                    if condition:
                        for row in rows:
                            if row[5] is None:
                                unknown = True
                                break
                            if row[5] not in node.index_cond_columns:
                                break
                            used += 1
                    if unknown:
                        node.index_scan_note = tr('plan.index_scan.expression')
                        continue
                    node.index_prefix_count = used
                    node.index_key_count = len(rows)
                    node.index_coverage = f'[{used}/{len(rows)}]'
                    node.index_scan_note = tr('plan.index_coverage.result', n=used, m=len(rows))
                except ValueError:
                    node.index_scan_note = tr('plan.index_scan.unavailable')
    except Exception:
        # Metadata errors must not discard a successfully parsed execution plan.
        for node in nodes:
            if node.index_coverage is None and not node.index_scan_note:
                node.index_scan_note = tr('plan.index_scan.unavailable')
        result.warnings.append(AnalysisWarning('INDEX_METADATA_UNAVAILABLE',
                                              tr('plan.index_scan.unavailable')))
    for node in result.nodes:
        if not node.index_metadata and node.relation_name:
            try:
                schema, table = parse_object_identifier(node.relation_name)
                oid = resolved.get((schema, table))
                node.index_metadata = table_metadata.get(oid, ())
                if not node.index_metadata:
                    candidates = [items for items in table_metadata.values()
                                  if items and items[0]['table'] == table
                                  and (schema is None or items[0]['schema'] == schema)]
                    # Never guess between identically named tables in schemas.
                    if len(candidates) == 1:
                        node.index_metadata = candidates[0]
            except ValueError:
                pass
    if progress:
        progress(len(nodes), len(nodes))
    return result
