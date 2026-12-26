"""Conservative B-tree leading-prefix fit, not an execution-plan claim."""


def assess_used_index_seek(index,seek_predicates):
    """Evaluate the plan's chosen index, never choose another candidate."""
    if index is None:
        return dict(seek='—',columns='—',details='No index metadata for this scan.')
    structure=index.get('structure')
    columns=index.get('columns','N/A')
    if not structure or structure['method']!='btree':
        return dict(seek='?',columns=columns,details='Seek requires a parsed B-tree index definition.')
    keys=structure['keys']
    roles={name:set(modes) for name,modes in seek_predicates}
    count=0
    used=[]
    for key in keys:
        modes=roles.get(key['name'],set())
        if key['name'] is None or key['custom'] or 'CHECK' in modes:
            return dict(seek='?',columns=columns,details='Expression/custom keys or OR/NOT require separate analysis.')
        if 'EQ' in modes:
            count+=1
            used.append(key['name']+' [=]')
        elif 'RANGE' in modes:
            count+=1
            used.append(key['name']+' [><]')
            break
        else:
            break
    return dict(seek=f'{count}/{len(keys)}',columns=columns,
        details='Index Cond leading keys: '+(' → '.join(used) or 'none')+
        '\nIndex key order is used, not predicate order. Filter and INCLUDE do not extend Seek.')


def assess_index_fit(indexes,columns,seek_predicates,*,logic='AND'):
    columns=set(columns)
    roles={column:set(kinds) for column,kinds in seek_predicates}
    empty=dict(index='—',seek='—',path='—',status='No predicate',details='No predicate evidence for this column.')
    if not roles:
        return empty
    if not indexes:
        return dict(empty,status='No index',details='No indexes were found on this table.')
    uncertain='OR' in logic or 'NOT' in logic or any('CHECK' in roles.get(column,()) for column in columns)
    candidates=[]
    details=[]
    for index in indexes:
        structure=index.get('structure')
        name=index['index']
        if not index.get('valid',True):
            details.append(name+': invalid index (excluded)')
            continue
        if structure is None:
            candidates.append(dict(index=name,status='Review',seek='?',path='Definition not parsed',rank=(0,0,0),review=True))
            details.append(name+': definition requires review')
            continue
        keys=structure['keys']
        available=set(structure.get('include',()))
        for key in keys:
            available.update(key['columns'])
        if not columns&available:
            continue
        reasons=[]
        review=uncertain
        if structure['method']!='btree':
            review=True
            reasons.append('non-B-tree method')
        if structure['partial']:
            review=True
            reasons.append('partial-index predicate not proven')
        sought=[]
        equality=0
        stopped=False
        stop_reason=''
        path=[]
        for position,key in enumerate(keys):
            column=key['name']
            kinds=roles.get(column,set())
            if key['custom'] and column in columns:
                review=True
                reasons.append('custom collation/opclass')
            if column is None and key['columns']&columns:
                review=True
                reasons.append('expression key requires expression matching')
            if not stopped and column and not key['custom'] and kinds&{'EQ','RANGE'}:
                sought.append(column)
                if 'EQ' in kinds:
                    equality+=1
                    path.append(column+'[=]')
                else:
                    path.append(column+'[><]')
                    stopped=True
                    stop_reason='range'
            else:
                if not stopped:
                    stopped=True
                    unknown=bool(column in columns or key['columns']&columns)
                    stop_reason='review' if unknown else 'gap'
                    later_condition=any(item['columns']&columns for item in keys[position+1:])
                    marker='?' if unknown else 'GAP' if later_condition else '—'
                    path.append((column or key['text'])+'['+marker+']')
                elif column in columns:
                    marker={'range':'AFTER RANGE','gap':'AFTER GAP','review':'AFTER ?'}[stop_reason]
                    path.append(column+'['+marker+']')
                else:
                    path.append((column or key['text'])+'[—]')
        remaining=columns-set(sought)
        if remaining:
            reasons.append('not in seek prefix: '+', '.join(sorted(remaining)))
        if uncertain:
            reasons.append('OR/NOT, transformed or unresolved predicates need review')
        if columns&set(structure.get('include',())):
            reasons.append('INCLUDE columns do not extend the search prefix')
        if structure['method']!='btree':
            sought=[]
            path=['Method requires separate analysis']
        status='Review' if review else 'All predicates' if not remaining else 'Partial' if sought else 'No leading fit'
        candidate=dict(index=name,status=status,seek=f'{len(sought)}/{len(keys)}',path=' → '.join(path),
            rank=(len(set(sought)),equality,-len(keys)),review=review)
        candidates.append(candidate)
        details.append(name+' · '+status+' · '+candidate['seek']+'\n'+candidate['path']+
            ('\n'+'; '.join(dict.fromkeys(reasons)) if reasons else ''))
    confirmed=[item for item in candidates if not item['review'] and item['rank'][0]>0]
    if confirmed:
        rank=max(item['rank'] for item in confirmed)
        best=[item for item in confirmed if item['rank']==rank]
        result=dict(best[0])
        result['index']=', '.join(item['index'] for item in best)
    else:
        reviews=[item for item in candidates if item['review']]
        if reviews:
            result=dict(max(reviews,key=lambda item:item['rank']))
            result['index']='? '+result['index']
        elif candidates:
            result=dict(max(candidates,key=lambda item:item['rank']))
            result['index']='—'
        else:
            result=dict(empty,status='No matching key')
    result['details']='\n\n'.join(details) or 'No matching index keys were found.'
    return result
