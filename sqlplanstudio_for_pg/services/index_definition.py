"""Ordered index keys/expressions from PostgreSQL CREATE INDEX definitions."""
from common.sql_parser import ast, deparse_index, parse_sql, walk


def _column_names(expression):
    return frozenset(node.fields[-1].sval for node in walk(expression)
        if isinstance(node,ast.ColumnRef) and node.fields and isinstance(node.fields[-1],ast.String))


def index_columns(definition):
    return parse_index_definition(definition)['columns']


def parse_index_definition(definition):
    statement=parse_sql(definition)[0].stmt
    if not isinstance(statement,ast.IndexStmt):
        raise ValueError('Not a CREATE INDEX definition')
    texts,included,predicate=deparse_index(definition)
    result=', '.join(texts)
    if included:
        result+=' INCLUDE ('+', '.join(included)+')'
    keys=[dict(name=item.name,text=text,
        columns=frozenset((item.name,)) if item.name else _column_names(item.expr),
        custom=bool(item.collation or item.opclass)) for item,text in zip(statement.indexParams or (),texts)]
    return dict(columns=result,keys=tuple(keys),key_text=', '.join(key['text'] for key in keys),
        predicate=predicate,
        method=statement.accessMethod or 'btree',
        include=tuple(item.name for item in statement.indexIncludingParams or ()),
        partial=statement.whereClause is not None)
