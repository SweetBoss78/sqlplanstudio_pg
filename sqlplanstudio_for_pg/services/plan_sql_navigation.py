"""Find the next table/alias declaration inside the caret's SQL statement."""

import re

from common.db_objects import parse_object_identifier
from common.sql_highlighter import sql_token_spans
from .sql_statement_range import StatementIndex


_ID = r'(?:"(?:[^"]|"")+"|[^\W\d][\w$]*)'
_REL = rf'{_ID}(?:\s*\.\s*{_ID})?'
_PLAN = re.compile(rf'\bon\s+(?:ONLY\s+)?(?P<table>{_REL})\s+(?P<alias>{_ID})(?=\s|\(|$)', re.I)
# Look ahead so a projection such as ",o.shop_id\nFROM" cannot consume
# FROM as a candidate alias and hide the real table declaration after it.
_DECL = re.compile(rf'(?=(?:\bFROM\b|\bJOIN\b|,)\s*(?:ONLY\s+)?'
                   rf'(?P<table>{_REL})\s+(?:AS\s+)?(?P<alias>{_ID})(?![\w$]))', re.I)


def _alias(text):
    return text[1:-1].replace('""', '"') if text.startswith('"') else text.lower()


def plan_sql_search_text(operation):
    """Visible search term; retain structured matching for AS/alias suffixes."""
    plan = _PLAN.search(operation)
    if plan is None:
        return None
    alias = plan['alias']
    if not alias.startswith('"'):
        alias = re.sub(r'_\d+$', '', alias)
    return f'{plan["table"]} {alias}'


def next_plan_sql_match(document, caret_utf16, operation):
    plan = _PLAN.search(operation)
    if plan is None:
        return None
    statement = StatementIndex(document).at(caret_utf16)
    if statement is None:
        return None
    encoded = document.encode('utf-16-le')
    sql = encoded[statement.start * 2:statement.end * 2].decode('utf-16-le')
    # Preserve offsets while removing text that cannot contain SQL declarations.
    masked = []
    lines = sql.split('\n')
    for line, spans in zip(lines, sql_token_spans(lines)):
        chars = list(line)
        for kind, start, end in spans:
            if kind in ('string', 'comment'):
                chars[start:end] = ' ' * (end - start)
        masked.append(''.join(chars))
    schema, table = parse_object_identifier(re.sub(r'\s*\.\s*', '.', plan['table']))
    alias = _alias(plan['alias'])
    fallback = re.sub(r'_\d+$', '', alias)
    exact, inferred = [], []
    for match in _DECL.finditer('\n'.join(masked)):
        candidate_schema, candidate_table = parse_object_identifier(
            re.sub(r'\s*\.\s*', '.', match['table']))
        if candidate_table != table or (schema and candidate_schema and schema != candidate_schema):
            continue
        candidate_alias = _alias(match['alias'])
        if candidate_alias == alias:
            exact.append((match.start('table'), match.end('alias')))
        elif fallback != alias and candidate_alias == fallback:
            inferred.append((match.start('table'), match.end('alias')))
    matches = exact or inferred
    if not matches:
        return None
    positions = [(statement.start + len(sql[:start].encode('utf-16-le')) // 2,
                  statement.start + len(sql[:end].encode('utf-16-le')) // 2)
                 for start, end in matches]
    return next((span for span in positions if span[0] >= caret_utf16), positions[0])
