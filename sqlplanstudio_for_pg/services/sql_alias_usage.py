"""Conservative lexical alias binding with nested query and UNION scopes."""
from dataclasses import dataclass
import re

from common.sql_highlighter import sql_token_spans
from .sql_statement_range import StatementIndex

_ID = r'"(?:[^\"]|\"\")+"|[^\W\d][\w$]*'
_TOKEN = re.compile(_ID + r'|[^\s]', re.UNICODE)
_IDENTIFIER = re.compile('(?:'+_ID+r')\Z', re.UNICODE)
_RESERVED = set('SELECT FROM WHERE JOIN INNER LEFT RIGHT FULL CROSS OUTER NATURAL ON USING '
                'GROUP ORDER BY HAVING LIMIT OFFSET FETCH UNION INTERSECT EXCEPT WINDOW '
                'RETURNING FOR AS AND OR WHEN THEN ELSE END SET TABLESAMPLE'.split())


def _name(word):
    return word[1:-1].replace('""','"') if word.startswith('"') else word.lower()


def _keyword(word):
    return word.upper() if not word.startswith('"') else ''


@dataclass
class Token:
    text: str
    start: int
    end: int
    frame: int
    owner: tuple | None = None


def alias_usage_ranges(document: str, position_utf16: int):
    """Return UTF-16 reference ranges for the declaration under the pointer.

    Ignore strings/comments. A nested SELECT starts a scope, ordinary expression
    parentheses do not. Resolve correlated references unless an inner query
    redeclares the alias. Set-operation branches have independent bindings.
    """
    statement = StatementIndex(document).at(position_utf16)
    if statement is None:
        return []
    sql = document.encode('utf-16-le')[statement.start*2:statement.end*2].decode('utf-16-le')
    pointer = len(sql.encode('utf-16-le')[:max(0,position_utf16-statement.start)*2].decode('utf-16-le'))
    lines = sql.split('\n')
    masked = []
    for line, spans in zip(lines,sql_token_spans(lines)):
        chars = list(line)
        for kind,start,end in spans:
            if kind in ('comment','string'):
                chars[start:end] = ' '*(end-start)
        masked.append(''.join(chars))
    text = '\n'.join(masked)
    frames = [{'parent':None,'query':True,'open':-1,'close':None}]
    stack = [0]
    tokens = []
    opening = {}
    for match in _TOKEN.finditer(text):
        word = match.group()
        frame = stack[-1]
        index = len(tokens)
        tokens.append(Token(word,match.start(),match.end(),frame))
        if _keyword(word) == 'SELECT':
            frames[frame]['query'] = True
        if word == '(':
            child = len(frames)
            frames.append({'parent':frame,'query':False,'open':index,'close':None})
            opening[index] = child
            stack.append(child)
        elif word == ')' and len(stack)>1:
            frames[stack.pop()]['close'] = index
    branches = {}
    parents = {(0,0):None}
    opening_owner = {}
    for index,token in enumerate(tokens):
        frame = token.frame
        while not frames[frame]['query']:
            frame = frames[frame]['parent']
        if _keyword(token.text) in ('UNION','INTERSECT','EXCEPT') and token.frame == frame:
            branches[frame] = branches.get(frame,0)+1
        owner = (frame,branches.get(frame,0))
        token.owner = owner
        parents.setdefault(owner,opening_owner.get(frame))
        if index in opening:
            opening_owner[opening[index]] = owner
    declarations = []
    from_active = {}
    for index,token in enumerate(tokens):
        key = _keyword(token.text)
        context = (token.frame,token.owner)
        if key in ('SELECT','WHERE','ON','USING','GROUP','ORDER','HAVING','LIMIT','OFFSET',
                   'UNION','INTERSECT','EXCEPT','RETURNING','WINDOW'):
            from_active[context] = False
        begins = key in ('FROM','JOIN') or (token.text == ',' and from_active.get(context,False))
        if not begins or token.frame != token.owner[0]:
            continue
        from_active[context] = True
        cursor = index+1
        while cursor<len(tokens) and _keyword(tokens[cursor].text) in ('ONLY','LATERAL'):
            cursor += 1
        if cursor >= len(tokens):
            continue
        table_start = cursor
        implicit = None
        derived = tokens[cursor].text == '('
        if tokens[cursor].text == '(':
            child = opening.get(cursor)
            close = frames[child]['close'] if child is not None else None
            if close is None:
                continue
            cursor = close+1
        elif _IDENTIFIER.fullmatch(tokens[cursor].text):
            cursor += 1
            while cursor+1<len(tokens) and tokens[cursor].text == '.' and _IDENTIFIER.fullmatch(tokens[cursor+1].text):
                cursor += 2
            implicit = cursor-1
            if cursor<len(tokens) and tokens[cursor].text == '(':
                derived = True
                child = opening.get(cursor)
                close = frames[child]['close'] if child is not None else None
                if close is None:
                    continue
                cursor = close+1
                implicit = None
        else:
            continue
        explicit_as = cursor<len(tokens) and _keyword(tokens[cursor].text) == 'AS'
        if explicit_as:
            cursor += 1
        if (cursor>=len(tokens) or tokens[cursor].frame != token.frame
                or not _IDENTIFIER.fullmatch(tokens[cursor].text)
                or _keyword(tokens[cursor].text) in _RESERVED):
            if implicit is not None and not explicit_as:
                declarations.append((token.owner,_name(tokens[implicit].text),
                                     tokens[table_start].start,tokens[implicit].end))
            continue
        declarations.append((token.owner,_name(tokens[cursor].text),
                             tokens[cursor].start if derived else tokens[table_start].start,tokens[cursor].end))
    # The pointer must be on a declaration identifier, not arbitrary prose/conditions.
    clicked = next((token for token in tokens if token.start<=pointer<token.end
                    and _IDENTIFIER.fullmatch(token.text)),None)
    if clicked is None:
        clicked = next((token for token in tokens if token.start<pointer<=token.end
                        and _IDENTIFIER.fullmatch(token.text)),None)
    if clicked is None:
        return []
    selected = next((item for item in declarations if item[2]<=clicked.start<item[3]
                     and clicked.owner == item[0]),None)
    if selected is None:
        return []
    bindings = {}
    for declaration in declarations:
        bindings.setdefault(declaration[:2],[]).append(declaration)
    ranges = []
    for index,token in enumerate(tokens[:-2]):
        if index and tokens[index-1].text == '.':
            continue
        if (_name(token.text) != selected[1] or not _IDENTIFIER.fullmatch(token.text)
                or tokens[index+1].text != '.' or tokens[index+2].owner != token.owner
                or not (_IDENTIFIER.fullmatch(tokens[index+2].text) or tokens[index+2].text == '*')):
            continue
        if any(start<=token.start<end for _owner,_alias,start,end in declarations):
            continue
        owner = token.owner
        while owner is not None:
            candidates = bindings.get((owner,selected[1]),[])
            if candidates:
                if len(candidates)==1 and candidates[0] == selected:
                    ranges.append((token.start,tokens[index+2].end))
                break
            owner = parents.get(owner)
    # Linear UTF-16 map avoids repeatedly encoding prefixes for many references.
    offsets = [statement.start]
    for character in sql:
        offsets.append(offsets[-1]+(2 if ord(character)>0xffff else 1))
    return [(offsets[start],offsets[end]) for start,end in ranges]
