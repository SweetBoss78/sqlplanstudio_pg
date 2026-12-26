"""Conservative display evidence from existing plans and index DDL; no DB calls."""
import re

from common.sql_highlighter import sql_token_spans
from .index_definition import parse_index_definition
from .index_scan_check import _columns, _condition


def collect_index_access(result):
    by_id = {node.id: node for node in result.nodes}
    access = {}
    for node in result.nodes:
        if not node.index_name:
            continue
        relation = node
        while not relation.relation_name and relation.parent_id in by_id:
            relation = by_id[relation.parent_id]
        columns = _columns(_condition(node), relation)
        access.setdefault(node.index_name, set()).update(columns)
    return {name: tuple(sorted(columns)) for name, columns in access.items()}


def unused_key_spans(definition, used_columns):
    """Locate unused simple key components; leave expressions/unknown DDL intact."""
    if used_columns is None:
        return ()
    try:
        keys = parse_index_definition(definition)['keys']
    except Exception:
        return ()  # A display hint must never prevent the index list opening.
    masked = list(definition)
    lines = definition.splitlines(keepends=True)
    offset = 0
    for line, spans in zip(lines, sql_token_spans(lines)):
        for kind, start, end in spans:
            if kind in ('identifier', 'string', 'comment'):
                masked[offset + start:offset + end] = ' ' * (end - start)
        offset += len(line)
    masked = ''.join(masked)
    opening = re.search(r'\bUSING\b[^()]*\(', masked, re.I)
    if opening is None:
        return ()
    start, depth, groups = opening.end(), 1, []
    for position in range(start, len(masked)):
        char = masked[position]
        if char == '(':
            depth += 1
        elif char == ')':
            depth -= 1
            if depth == 0:
                groups.append((start, position))
                break
        elif char == ',' and depth == 1:
            groups.append((start, position))
            start = position + 1
    if len(groups) != len(keys):
        return ()
    return tuple((start, end) for key, (start, end) in zip(keys, groups)
                 if key['name'] is not None and key['name'] not in used_columns)
