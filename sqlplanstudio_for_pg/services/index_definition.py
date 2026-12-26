"""Ordered index keys/expressions from PostgreSQL CREATE INDEX definitions."""
from pglast import ast, parse_sql
from pglast.stream import RawStream
from pglast.visitors import Visitor


class _ExpressionColumns(Visitor):
    def __init__(self):
        super().__init__()
        self.names=set()

    def visit_ColumnRef(self,ancestors,node):
        if node.fields and isinstance(node.fields[-1],ast.String):
            self.names.add(node.fields[-1].sval)


def index_columns(definition):
    return parse_index_definition(definition)['columns']


def parse_index_definition(definition):
    statement=parse_sql(definition)[0].stmt
    if not isinstance(statement,ast.IndexStmt):
        raise ValueError('Not a CREATE INDEX definition')
    result=', '.join(RawStream()(item) for item in statement.indexParams or ())
    if statement.indexIncludingParams:
        result+=' INCLUDE ('+', '.join(RawStream()(item) for item in statement.indexIncludingParams)+')'
    keys=[]
    for item in statement.indexParams or ():
        refs=_ExpressionColumns()
        if item.expr is not None:
            refs(item.expr)
        keys.append(dict(name=item.name,text=RawStream()(item),
            columns=frozenset((item.name,)) if item.name else frozenset(refs.names),
            custom=bool(item.collation or item.opclass)))
    return dict(columns=result,keys=tuple(keys),key_text=', '.join(key['text'] for key in keys),
        predicate=RawStream()(statement.whereClause) if statement.whereClause is not None else '',
        method=statement.accessMethod or 'btree',
        include=tuple(item.name for item in statement.indexIncludingParams or ()),
        partial=statement.whereClause is not None)
