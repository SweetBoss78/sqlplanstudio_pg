"""Compound access predicates from one non-executing generic plan per SQL."""
import json

from pglast import ast, parse_sql
from pglast.stream import RawStream
from pglast.visitors import Visitor

from .column_usage import analyze_column_usage
from .condition_shape import shape

# A write that reads no rows of the table, such as INSERT ... VALUES.
NO_SCAN='NO_SCAN'


_WRITES={'InsertStmt':'insert','UpdateStmt':'update','DeleteStmt':'delete'}


def explainable_statement(query):
    """Return (SQL text, statement type) that a plain EXPLAIN may plan, never execute."""
    statements=parse_sql(query)
    if len(statements)!=1:
        raise ValueError('Only a single statement can be planned')
    statement=statements[0].stmt
    while isinstance(statement,ast.ExplainStmt):
        statement=statement.query
    kind='select' if isinstance(statement,ast.SelectStmt) else _WRITES.get(type(statement).__name__)
    if kind is None:
        raise ValueError('Only SELECT, INSERT, UPDATE and DELETE statements are included')
    top=statement
    class Check(Visitor):
        def visit(self,ancestors,node):
            if node is not top and isinstance(node,(ast.InsertStmt,ast.UpdateStmt,ast.DeleteStmt,ast.MergeStmt)):
                raise ValueError('Data-modifying CTE is excluded')
            if isinstance(node,ast.SelectStmt) and (node.intoClause or node.lockingClause):
                raise ValueError('SELECT INTO / row locking is excluded')
    Check()(statement)
    return RawStream()(statement),kind


class _CompatibleTextCasts(Visitor):
    def __init__(self,alias,columns):
        super().__init__()
        self.alias,self.columns=alias,columns

    def visit_TypeCast(self,ancestors,node):
        names=tuple(part.sval for part in node.typeName.names or () if isinstance(part,ast.String))
        if names not in (('text',),('pg_catalog','text')) or not isinstance(node.arg,ast.ColumnRef):
            return
        fields=node.arg.fields or ()
        if (all(isinstance(part,ast.String) for part in fields) and fields
                and fields[-1].sval in self.columns
                and (len(fields)==1 or len(fields)==2 and fields[0].sval==self.alias)):
            return node.arg


def _compatible_expression(expression,alias,columns):
    if not expression:
        return ''
    statement=parse_sql('SELECT 1 WHERE '+expression)[0].stmt
    _CompatibleTextCasts(alias,columns)(statement)
    return RawStream()(statement.whereClause)


class _CanonicalAlias(Visitor):
    def __init__(self,alias):
        super().__init__()
        self.alias=alias

    def visit_ColumnRef(self,ancestors,node):
        fields=node.fields or ()
        if len(fields)==2 and isinstance(fields[0],ast.String) and fields[0].sval==self.alias:
            node.fields=(fields[-1],)


class _TargetReference(Visitor):
    def __init__(self):
        super().__init__()
        self.found=False

    def visit_ColumnRef(self,ancestors,node):
        if len(node.fields or ())==1:
            self.found=True


def _index_seek_predicates(expression,alias):
    """Classify direct Index Cond keys; residual Filter never adds seek keys."""
    if not expression:
        return ()
    statement=parse_sql('SELECT 1 WHERE '+expression)[0].stmt
    _CanonicalAlias(alias)(statement)
    roles={}
    uncertain=False
    def direct(node):
        if isinstance(node,ast.ColumnRef) and len(node.fields or ())==1 and isinstance(node.fields[0],ast.String):
            return node.fields[0].sval
        return None
    class Predicates(Visitor):
        def visit_BoolExpr(self,ancestors,node):
            nonlocal uncertain
            if node.boolop.name!='AND_EXPR':
                uncertain=True

        def visit_A_Expr(self,ancestors,node):
            operator=''.join(part.sval for part in node.name or () if isinstance(part,ast.String))
            kind=node.kind.name
            mode='EQ' if operator=='=' and kind in ('AEXPR_OP','AEXPR_OP_ANY','AEXPR_IN') else (
                'RANGE' if kind=='AEXPR_OP' and operator in ('<','<=','>','>=') or kind=='AEXPR_BETWEEN' else None)
            if mode:
                for operand,other in ((node.lexpr,node.rexpr),(node.rexpr,node.lexpr)):
                    name=direct(operand)
                    refs=_TargetReference()
                    if other is not None:
                        refs(other)
                    if name and not refs.found:
                        roles.setdefault(name,set()).add(mode)

        def visit_NullTest(self,ancestors,node):
            name=direct(node.arg)
            if name:
                roles.setdefault(name,set()).add('EQ' if node.nulltesttype.name=='IS_NULL' else 'RANGE')
    Predicates()(statement)
    if uncertain:
        for modes in roles.values():
            modes.add('CHECK')
    return tuple((name,tuple(sorted(modes))) for name,modes in sorted(roles.items()))


def extract_plan_compounds(payload,target,resolve,statement='select'):
    """Return readable plan text and per-operation condition groups/line spans.

    JSON supplies exact schema/table identity; the readable text is rendered
    from that same plan, so line references do not require a second EXPLAIN.
    """
    if isinstance(payload,str):
        payload=json.loads(payload)
    root=payload[0]['Plan']
    lines=[]
    operations=[]
    spans={}
    entries=[]
    def walk(node,depth=0):
        start=len(lines)+1
        label=node['Node Type']
        if node.get('Parallel Aware'):
            label='Parallel '+label
        if node.get('Scan Direction')=='Backward':
            label+=' Backward'
        if node.get('Index Name'):
            label+=' using '+node['Index Name']
        if node.get('Relation Name'):
            label+=' on '+'.'.join(filter(None,(node.get('Schema'),node['Relation Name'])))
            if node.get('Alias'):
                label+=' '+node['Alias']
        if 'Total Cost' in node:
            label+=f" (cost={node.get('Startup Cost',0):.2f}..{node['Total Cost']:.2f} rows={node.get('Plan Rows',0)} width={node.get('Plan Width',0)})"
        lines.append('  '*depth+('->  ' if depth else '')+label)
        for key,value in node.items():
            if key in ('Plans','Node Type','Parallel Aware','Async Capable','Scan Direction',
                       'Index Name','Relation Name','Schema','Alias','Startup Cost','Total Cost','Plan Rows','Plan Width'):
                continue
            if isinstance(value,(str,int,float,bool,list)):
                text=', '.join(map(str,value)) if isinstance(value,list) else str(value)
                lines.append('  '*depth+'      '+key+': '+text)
        end=len(lines)
        spans[id(node)]=(start,end)
        entries.append(node)
        for child in node.get('Plans',()):
            walk(child,depth+1)
    walk(root)
    def bitmap_leaves(node):
        if node['Node Type']=='Bitmap Index Scan':
            return [node]
        return [leaf for child in node.get('Plans',()) for leaf in bitmap_leaves(child)]
    relations=target.get('access_relations',{(target['nspname'],target['relname'])})
    query_class='select' if statement=='select' else 'cud'
    def modified(node):
        return any((item.get('Schema'),item.get('Relation Name')) in relations
            for item in (node,*node.get('Target Tables',())))
    writers=[node for node in entries if node['Node Type']=='ModifyTable' and modified(node)]
    # Rows an INSERT reads are never the rows it writes, even from the same table.
    scan_role='write_target' if writers and statement!='insert' else 'read'
    def add_operation(scan,heap=None):
        owner=heap if heap is not None else scan
        alias=owner.get('Alias',target['relname'])
        compatible=target.get('text_compatible_columns',())
        index_cond=_compatible_expression(scan.get('Index Cond',''),alias,compatible)
        filter_cond=_compatible_expression(owner.get('Filter',''),alias,compatible)
        def quote(value):
            return '"'+value.replace('"','""')+'"'
        source='.'.join(map(quote,(target['nspname'],target['relname'])))+' AS '+quote(alias)
        condition=' AND '.join('('+part+')' for part in (index_cond,filter_cond) if part)
        groups=[]
        if condition:
            analyze_column_usage('SELECT 1 FROM '+source+' WHERE '+condition,target['oid'],resolve,index_groups=groups)
        columns=tuple(sorted({column for group in groups for column in group['columns']}))
        start,end=spans[id(scan)]
        marked=set(range(start,end+1))
        if heap is not None:
            first,last=spans[id(heap)]
            marked.update(range(first,last+1))
        operations.append(dict(columns=columns,query_class=query_class,statement=statement,role=scan_role,
            operation=owner['Node Type'],index=scan.get('Index Name',''),index_schema=owner.get('Schema',target['nspname']),
            index_cond=shape(scan.get('Index Cond')) or '',filter_cond=shape(owner.get('Filter')) or '',
            originals=(scan.get('Index Cond',''),owner.get('Filter','')),
            index_seek_predicates=_index_seek_predicates(index_cond,alias),
            line=start,lines=tuple(sorted(marked))))
    for node in entries:
        if (node.get('Schema'),node.get('Relation Name')) not in relations:
            continue
        if node['Node Type'] in ('Seq Scan','Index Scan','Index Only Scan','Tid Scan','Tid Range Scan','Sample Scan','Foreign Scan'):
            add_operation(node)
        elif node['Node Type']=='Bitmap Heap Scan':
            leaves=bitmap_leaves(node)
            if leaves:
                for leaf in leaves:
                    add_operation(leaf,node)
            else:
                add_operation(node)
    if writers and not any(item['role']=='write_target' for item in operations):
        start,end=spans[id(writers[0])]
        operations.append(dict(columns=(),query_class=query_class,statement=statement,role='write_target',
            operation=NO_SCAN,index='',index_schema=target['nspname'],index_cond='',filter_cond='',originals=('',''),
            index_seek_predicates=(),line=start,lines=tuple(range(start,end+1))))
    return '\n'.join(lines),operations
