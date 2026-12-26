"""ACCESS PATH (SQL): conditions each recorded SQL offers for finding this table's rows.

Independent of any plan. Equal conditions form one row, compared with the leading
keys of the existing B-tree indexes. Same rules as OSLER for PG V2 (sql_access.py).
"""
from collections import defaultdict

from .sql_conditions.analyzer import analyze_sql


TEXT_CASTS={'text','varchar'}
PURPOSE_ORDER={'equality':0,'null':1,'range':2,'like':3,'other':4}
STATEMENT_ORDER={'SELECT':0,'INSERT':1,'UPDATE':2,'DELETE':3}
NO_VALUE={'IS NULL','IS NOT NULL','IS TRUE'}
OPERATOR_TEXT={'~~':'LIKE','~~*':'ILIKE','!~~':'NOT LIKE','!~~*':'NOT ILIKE'}


class SqlAccessPaths:
    """Collects conditions query by query, then ranks the merged paths."""

    def __init__(self,target,resolver):
        self._target,self._resolver=target,resolver
        self._paths={}
        self.failed=self.untraced=0

    def add(self,item):
        analysis=analyze_sql(item['query'],self._resolver)
        if analysis.status!='success':
            self.failed+=1
            return
        self.untraced+=bool(analysis.conditions_untraced)
        by_reference=defaultdict(list)
        for condition in analysis.conditions:
            by_reference[condition.reference_id].append(condition)
        for reference in analysis.references:
            if 'read' in reference.roles and reference.oid==self._target['oid']:
                self._add_path(item,analysis.statement_type,by_reference[reference.reference_id])

    def _add_path(self,item,statement,conditions):
        names={attnum:name for name,attnum in self._resolver.columns(self._target['oid']).items()}
        usable,alternatives,others,equal,ranged,columns=[],[],[],set(),set(),set()
        for condition in sorted(conditions,key=lambda c:(c.operator=='IS NOT NULL',PURPOSE_ORDER[c.purpose],
                                                       c.attnum,c.operator,c.value)):
            column=names.get(condition.attnum,f'#{condition.attnum}')
            columns.add(column)
            harmless=condition.cast is None or (condition.cast in TEXT_CASTS
                and column in self._target['text_compatible_columns'])
            reason=condition.blocked or (None if harmless else 'expression')
            # (column with cast, operator, kind of the compared value)
            term=(f'{column}::{condition.cast}' if condition.cast else column,
                OPERATOR_TEXT.get(condition.operator,condition.operator),
                None if condition.operator in NO_VALUE else condition.value)
            if reason=='or':
                alternatives.append(term)
            elif reason is not None:
                others.append((term,reason))
            else:
                usable.append(term)
                if condition.purpose=='equality' or condition.operator=='IS NULL':
                    equal.add(column)
                elif condition.purpose=='range':
                    ranged.add(column)
        key=(statement,tuple(dict.fromkeys(usable)),tuple(dict.fromkeys(alternatives)))
        path=self._paths.setdefault(key,dict(statement=statement,terms=key[1],alternatives=key[2],
            equal=equal,ranged=ranged,others={},columns=set(),statements={}))
        path['others'].update(dict.fromkeys(others))
        path['columns']|=columns
        path['statements'][item['queryid']]=item

    def result(self,indexes):
        candidates=[(index['index'],[key['name'] for key in index['structure']['keys']],bool(index['unique']))
            for index in indexes if index.get('structure') and index['structure']['method']=='btree'
            and not index['structure']['partial'] and index.get('valid',True)]
        for path in self._paths.values():
            items=path['statements'].values()
            path.update(others=tuple(path['others']),columns=tuple(sorted(path['columns'])),
                queryids=frozenset(path.pop('statements')),sqls=len(items),
                calls=sum(int(item['calls']) for item in items),
                exec_time=sum(float(item['total_exec_time']) for item in items),
                index=_best_index(candidates,path['equal'],path['ranged']))
        return sorted(self._paths.values(),key=_display_order)


def _display_order(path):
    """Statement type, conditions (none first), matching index; then the slowest first."""
    conditions=[[tuple(part or '' for part in term) for term in path[key]] for key in ('terms','alternatives')]
    statement=path['statement'].upper()
    return (STATEMENT_ORDER.get(statement,len(STATEMENT_ORDER)),statement,conditions,
        path['index'][0] if path['index'] else '',-path['exec_time'],-path['calls'])


def _matched_keys(keys,equal,ranged):
    """Leading keys the conditions can narrow; a range key is the last one counted."""
    count=0
    for key in keys:
        if key in equal:
            count+=1
            continue
        return count+(key in ranged)
    return count


def _best_index(indexes,equal,ranged):
    """(name, matched keys, total keys), or None when no leading key matches."""
    ranked=[(_matched_keys(keys,equal,ranged),unique,-len(keys),name) for name,keys,unique in indexes]
    matched,_unique,size,name=max(ranked,default=(0,False,0,''))
    return (name,matched,-size) if matched else None
