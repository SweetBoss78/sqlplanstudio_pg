"""Extract PostgreSQL relation names locally, preserving lexical CTE scopes."""
import json


class SQLTableError(ValueError):
    def __init__(self, reason, detail=''):
        self.reason = reason
        super().__init__(detail)


def extract_sql_tables(sql: str) -> list[str]:
    try:
        from pglast.parser import parse_sql_json
    except ImportError as error:
        raise SQLTableError('unavailable') from error
    try:
        document = json.loads(parse_sql_json(sql))
    except Exception as error:
        raise SQLTableError('parse', str(error)[:240]) from error

    result, seen = [], set()

    def relation(item, ctes=frozenset(), *, target=False):
        name, schema = item.get('relname'), item.get('schemaname')
        if not name or (not target and schema is None and name in ctes):
            return
        if item.get('catalogname'):
            raise SQLTableError('catalog', 'Cross-database relation names are not supported.')
        key = schema, name
        if key not in seen:
            seen.add(key)
            quote = lambda value: '"' + value.replace('"', '""') + '"'
            result.append(f'{quote(schema)}.{quote(name)}' if schema is not None else quote(name))

    def query(kind, statement, outer):
        clause = statement.get('withClause') or {}
        definitions = [item['CommonTableExpr'] for item in clause.get('ctes', ())]
        names = {item['ctename'] for item in definitions}
        visible = set(outer)
        if clause.get('recursive'):
            visible.update(names)
        for item in definitions:
            walk(item.get('ctequery'), frozenset(visible))
            # Without RECURSIVE, a CTE sees earlier definitions, not itself or
            # later definitions. The enclosing body sees every local CTE.
            visible.add(item['ctename'])
        visible.update(names)
        scope = frozenset(visible)
        for key, value in statement.items():
            if key in ('withClause', 'intoClause'):
                continue
            if key == 'relation' and kind in ('InsertStmt', 'UpdateStmt', 'DeleteStmt', 'MergeStmt'):
                # A DML target is a real relation even if a CTE has that name.
                relation(value, target=True)
            else:
                walk(value, scope)

    def walk(node, ctes):
        if isinstance(node, (list, tuple)):
            for item in node:
                walk(item, ctes)
        elif isinstance(node, dict):
            if any(kind in node for kind in ('DoStmt', 'ExecuteStmt', 'CreateFunctionStmt')):
                raise SQLTableError('unsupported',
                                    'Stored program bodies and EXECUTE require an explicit table list.')
            if 'RangeVar' in node:
                relation(node['RangeVar'], ctes)
                return
            if 'IntoClause' in node:
                return
            for kind in ('SelectStmt', 'InsertStmt', 'UpdateStmt', 'DeleteStmt', 'MergeStmt'):
                if kind in node:
                    query(kind, node[kind], ctes)
                    return
            for value in node.values():
                walk(value, ctes)

    walk(document, frozenset())
    return result
