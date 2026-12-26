"""Conservative, query-scope-aware column usage from PostgreSQL's parse tree."""
import json
import re

from pglast.parser import parse_sql_json


CATEGORIES = ('SELECT', 'WRITE', 'FILTER', 'EQUALITY', 'RANGE', 'LIKE', 'NULL', 'JOIN', 'GROUP BY', 'ORDER BY', 'HAVING')


def analyze_column_usage(sql, target_oid, resolve_relation, *, locations=None, compound_groups=None,index_groups=None):
    """Return distinct (column, purpose) observations and unresolved reference count.

    resolve_relation(schema, table) returns (oid, column names) or None. Derived
    outputs are deliberately not guessed; their defining query is inspected.
    compound_groups optionally collects complete predicate-column sets for each
    query block and table binding, with Boolean operators retained as a caveat.
    """
    tree=json.loads(parse_sql_json(sql))
    observations=set()
    unresolved=0
    matched=False
    scope_aliases={}
    span_cache={}
    raw_sql=sql.encode('utf-8') if locations is not None else b''

    def span(location):
        # PostgreSQL locations are UTF-8 bytes; QTextCursor uses UTF-16 units.
        if location is None or location<0:
            return None
        if location not in span_cache:
            prefix=raw_sql[:location].decode('utf-8')
            identifier=r'(?:"(?:[^"]|"")*"|[^\W\d][\w$]*|\*)'
            match=re.match(identifier+r'(?:\s*\.\s*'+identifier+r')*',sql[len(prefix):])
            start=len(prefix.encode('utf-16-le'))//2
            span_cache[location]=(start,start+len(match[0].encode('utf-16-le'))//2) if match else None
        return span_cache[location]

    def strings(fields):
        return [field['String']['sval'] for field in fields if 'String' in field]

    def logic_operators(node):
        result=set()
        if isinstance(node,list):
            for child in node:
                result.update(logic_operators(child))
        elif isinstance(node,dict) and not any(key in node for key in ('SelectStmt','InsertStmt','UpdateStmt','DeleteStmt')):
            if 'BoolExpr' in node:
                operator=node['BoolExpr'].get('boolop','').removesuffix('_EXPR')
                if operator:
                    result.add(operator)
            for child in node.values():
                result.update(logic_operators(child))
        return result

    def binding_for(scope,value,qualifier=None):
        aliases=scope_aliases.get(id(scope),{})
        if qualifier is not None:
            return id(scope),aliases.get(qualifier,qualifier)
        names={aliases.get(key,key) for key,item in scope.items() if item and item[0]==value[0]}
        return (id(scope),next(iter(names))) if len(names)==1 else None

    def add_condition(groups,binding,column,purposes,clause,logic,seek=None):
        if groups is None or binding is None:
            return
        group=groups.setdefault(binding,dict(columns={},clauses=set(),logic=set(),seek={}))
        kinds=set(purposes)&{'EQUALITY','RANGE','LIKE','NULL','JOIN'}
        group['columns'].setdefault(column,set()).update(kinds or {'FILTER'})
        group['clauses'].add(clause)
        group['logic'].update(logic or {'AND'})
        group['seek'].setdefault(column,set()).add(seek if clause!='HAVING' and seek else 'CHECK')

    def query(select, outer=(), ctes=frozenset()):
        nonlocal matched,unresolved
        scope={}
        aliases={}
        scope_aliases[id(scope)]=aliases
        conditions={} if compound_groups is not None or index_groups is not None else None
        cte_names=set(ctes)
        cte_nodes=select.get('withClause',{}).get('ctes',[])
        cte_names.update(node['CommonTableExpr']['ctename'] for node in cte_nodes)
        for node in cte_nodes:
            visit(node['CommonTableExpr'].get('ctequery'),(),outer,cte_names)

        def relation(node):
            if not isinstance(node,dict):
                return []
            if 'RangeVar' in node:
                item=node['RangeVar']
                name=item['relname']
                alias=item.get('alias',{}).get('aliasname',name)
                resolved=None if not item.get('schemaname') and name in cte_names else resolve_relation(item.get('schemaname'),name)
                scope[alias]=resolved
                aliases[alias]=alias
                if locations is not None and resolved and resolved[0]==target_oid:
                    if token:=span(item.get('location')):
                        locations.setdefault('tables',set()).add(token)
                if resolved and item.get('schemaname'):
                    scope[item['schemaname']+'.'+name]=resolved
                    aliases[item['schemaname']+'.'+name]=alias
                return [resolved]
            if 'JoinExpr' in node:
                item=node['JoinExpr']
                left,right=relation(item.get('larg')),relation(item.get('rarg'))
                joins.append((item,left,right))
                return left+right
            if 'RangeSubselect' in node:
                item=node['RangeSubselect']
                alias=item.get('alias',{}).get('aliasname','')
                scope[alias]=None
                subqueries.append((item.get('subquery'),bool(item.get('lateral'))))
                return [None]
            # Functions and other range sources make unqualified references ambiguous.
            alias=next((value.get('alias',{}).get('aliasname')
                        for value in node.values() if isinstance(value,dict)),None)
            scope[alias or '<unknown>']=None
            return [None]

        joins,subqueries=[],[]
        for node in select.get('fromClause',[]):
            relation(node)
        if any(value and value[0]==target_oid for value in scope.values()):
            matched=True
        scopes=(scope,)+outer
        for item,lateral in subqueries:
            visit(item,(),scopes if lateral else outer,cte_names)
        for item,left,right in joins:
            visit(item.get('quals'),('JOIN',),scopes,cte_names,conditions,'JOIN',logic_operators(item.get('quals')))
            for field in item.get('usingClause',[]):
                name=field.get('String',{}).get('sval')
                for value in left+right:
                    if value and value[0]==target_oid and name in value[1]:
                        observations.add((name,'JOIN'))
                        add_condition(conditions,binding_for(scope,value),name,('JOIN',),'JOIN',{'AND'},'EQ')
            if item.get('isNatural'):
                unresolved+=1
        for key,purpose in (('targetList','SELECT'),('whereClause','FILTER'),
                            ('groupClause','GROUP BY'),('sortClause','ORDER BY'),('havingClause','HAVING')):
            clause={'whereClause':'WHERE','havingClause':'HAVING'}.get(key)
            node=select.get(key)
            visit(node,(purpose,),scopes,cte_names,conditions if clause else None,clause,logic_operators(node) if clause else ())
        if conditions is not None:
            for group in conditions.values():
                columns=tuple(sorted(group['columns']))
                pattern=dict(columns=columns,
                    clauses=tuple(sorted(group['clauses'])),logic=' / '.join(sorted(group['logic'])),
                    predicates=tuple((column,tuple(sorted(group['columns'][column]))) for column in columns),
                    seek_predicates=tuple((column,tuple(sorted(group['seek'][column]))) for column in columns))
                if index_groups is not None:
                    index_groups.append(pattern)
                if compound_groups is not None and len(columns)>=2:
                    compound_groups.append(pattern)
        for key in ('larg','rarg'):
            visit(select.get(key),(),outer,cte_names)

    def modification(kind, statement, outer, ctes):
        nonlocal matched
        target=statement.get('relation',{})
        name=target.get('relname')
        resolved=resolve_relation(target.get('schemaname'),name) if name else None
        if resolved and resolved[0]==target_oid:
            matched=True
            # INSERT without a column list and DELETE affect rows, not an
            # inferred list of referenced columns; do not invent observations.
            writes=statement.get('cols',[]) if kind=='InsertStmt' else statement.get('targetList',[])
            for item in writes:
                column=item.get('ResTarget',{}).get('name')
                if column in resolved[1]:
                    observations.add((column,'WRITE'))
                    if locations is not None:
                        if token:=span(item['ResTarget'].get('location')):
                            locations.setdefault('columns',{}).setdefault(column,set()).add(token)
        # Analyze FROM/USING, predicates, RHS expressions and RETURNING using
        # the same scope rules as SELECT. Never execute these SQL texts.
        synthetic=dict(fromClause=[{'RangeVar':target}]+statement.get('fromClause',statement.get('usingClause',[])),
                       targetList=statement.get('targetList',[])+statement.get('returningList',[]),
                       whereClause=statement.get('whereClause'),withClause=statement.get('withClause',{})) if name else {}
        query(synthetic,outer,ctes)
        visit(statement.get('selectStmt'),(),outer,ctes)

    def record(fields,purposes,scopes,location,conditions=None,clause=None,logic=(),seek=None):
        nonlocal unresolved
        names=strings(fields)
        star=any('A_Star' in field for field in fields)
        candidates=[]
        binding=None
        if len(names)>=2 or star and names:
            qualifier='.'.join(names[:-1] if not star else names)
            for scope in scopes:
                if qualifier in scope:
                    value=scope[qualifier]
                    if value:
                        candidates=[value]
                        binding=binding_for(scope,value,qualifier)
                    else:
                        unresolved+=1
                    break
        else:
            column=names[-1] if names else None
            for scope in scopes:
                values=list({value[0]:value for value in scope.values() if value}.values())
                eligible=[value for value in values if star or column in value[1]]
                if eligible or any(value is None for value in scope.values()):
                    if len(eligible)==1 and all(value is not None for value in scope.values()):
                        candidates=eligible
                        binding=binding_for(scope,eligible[0])
                    else:
                        unresolved+=1
                    break
        for oid,columns in candidates:
            if oid!=target_oid:
                continue
            for column in columns if star else names[-1:]:
                if column in columns:
                    if clause:
                        add_condition(conditions,binding,column,purposes,clause,logic,seek)
                    if locations is not None:
                        if token:=span(location):
                            locations.setdefault('columns',{}).setdefault(column,set()).add(token)
                    for purpose in purposes:
                        if purpose in CATEGORIES:
                            observations.add((column,purpose))

    def reference_binding(node,scopes):
        ref=node.get('ColumnRef',{}) if isinstance(node,dict) else {}
        names=strings(ref.get('fields',[]))
        if not names:
            return None
        for scope in scopes:
            if len(names)>1:
                qualifier='.'.join(names[:-1])
                if qualifier in scope:
                    value=scope[qualifier]
                    return binding_for(scope,value,qualifier) if value else None
            else:
                eligible=list({value[0]:value for value in scope.values() if value and names[0] in value[1]}.values())
                if eligible or any(value is None for value in scope.values()):
                    return binding_for(scope,eligible[0]) if len(eligible)==1 and all(scope.values()) else None
        return None

    def independent(node,binding,scopes):
        if isinstance(node,list):
            return all(independent(child,binding,scopes) for child in node)
        if isinstance(node,dict):
            if any(key in node for key in ('FuncCall','SubLink','SelectStmt')):
                return False
            if 'ColumnRef' in node:
                other=reference_binding(node,scopes)
                return other is not None and other!=binding
            return all(independent(child,binding,scopes) for child in node.values())
        return True

    def visit(node,purposes,scopes,ctes,conditions=None,clause=None,logic=(),seek=None):
        if isinstance(node,list):
            for child in node:
                visit(child,purposes,scopes,ctes,conditions,clause,logic)
        elif isinstance(node,dict):
            for kind in ('InsertStmt','UpdateStmt','DeleteStmt'):
                if kind in node:
                    modification(kind,node[kind],scopes,ctes)
                    return
            if 'SelectStmt' in node:
                query(node['SelectStmt'],scopes,ctes)
                return
            if 'ColumnRef' in node:
                record(node['ColumnRef'].get('fields',[]),purposes,scopes,node['ColumnRef'].get('location'),conditions,clause,logic,seek)
                return
            if 'A_Expr' in node:
                expression=node['A_Expr']
                operator=''.join(strings(expression.get('name',[])))
                kind=str(expression.get('kind',''))
                category=('LIKE' if operator in ('~~','~~*','!~~','!~~*') or 'LIKE' in kind
                          else 'RANGE' if operator in ('<','>','<=','>=') or 'BETWEEN' in kind
                          else 'EQUALITY' if operator in ('=','<>','!=') or 'IN'==kind.removeprefix('AEXPR_') else None)
                if category and any(p in purposes for p in ('FILTER','JOIN','HAVING')):
                    purposes=purposes+(category,)
                left=expression.get('lexpr',{}).get('ColumnRef',{})
                right=expression.get('rexpr',{}).get('ColumnRef',{})
                left_names,right_names=strings(left.get('fields',[])),strings(right.get('fields',[]))
                if (any(p in purposes for p in ('FILTER','JOIN','HAVING')) and
                        len(left_names)>1 and len(right_names)>1 and left_names[:-1]!=right_names[:-1]):
                    purposes=purposes+('JOIN',)
            if 'NullTest' in node and 'FILTER' in purposes:
                purposes=('NULL',)
            for tag,child in node.items():
                if tag in ('A_Expr','NullTest') and isinstance(child,dict):
                    op=''.join(strings(child.get('name',[])))
                    kind=child.get('kind','')
                    mode=('EQ' if op=='=' and kind in ('AEXPR_OP','AEXPR_IN') else
                          'RANGE' if kind=='AEXPR_OP' and op in ('<','<=','>','>=') or kind=='AEXPR_BETWEEN' else None)
                    if tag=='NullTest':
                        mode='EQ' if child.get('nulltesttype')=='IS_NULL' else 'RANGE'
                    for key,value in child.items():
                        direct=isinstance(value,dict) and 'ColumnRef' in value
                        binding=reference_binding(value,scopes) if direct else None
                        other=child.get('rexpr') if key=='lexpr' else child.get('lexpr')
                        safe=bool(mode and binding and (tag=='NullTest' or independent(other,binding,scopes)))
                        visit(value,purposes,scopes,ctes,conditions,clause,logic,mode if safe else None)
                else:
                    visit(child,purposes,scopes,ctes,conditions,clause,logic)

    visit(tree,(),(),frozenset())
    return matched,observations,unresolved
