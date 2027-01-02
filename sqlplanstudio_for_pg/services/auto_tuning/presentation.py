"""How evidence is written for the AI: original SQL and plan texts in XML sections, everything else as YAML.

Nothing here reads the database.
"""

import re

from common.db_objects import parse_object_identifier
from common.sql_parser import ast, parse_sql, walk

from ...models import AnalysisInput
from ..plan_analysis import analyze_plan


# Every CLI shows a tool result of this many bytes completely without any special setting. The limits are
# about 25,000 tokens (Claude Code) and 40,000 bytes (Codex); the first message has none.
RESULT_LIMIT = 30_000
# Only a plan far beyond any normal size is cut, and then the AI is told.
PLAN_LIMIT = 300_000
NOTABLE_SHARE = .01
MISESTIMATE, MISESTIMATE_ROWS = 10, 100
# Asking for a few columns costs more than sending them.
FEW_COLUMNS = 5
FLOW_WIDTH = 160
KINDS = {'r': 'table', 'p': 'partitioned table', 'v': 'view', 'm': 'materialized view', 'f': 'foreign table'}
_PLAIN = re.compile(r'[^\W\d][\w ./()+*=<>~%-]*|-?\d+(?:\.\d+)?')
_RESERVED = {'true', 'false', 'null', 'yes', 'no', 'on', 'off', 'y', 'n'}


# -- YAML ----------------------------------------------------------------

def _scalar(value):
    if value is None:
        return 'null'
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, (int, float)):
        return str(int(value)) if value == int(value) else str(value)
    text = str(value)
    # Text that looks like a number or a keyword must stay text.
    if (_PLAIN.fullmatch(text) and not text[0].isdigit() and text[0] != '-' and text == text.strip()
            and text.lower() not in _RESERVED):
        return text
    if '"' in text and not re.search(r"['\\\r\n\t]", text):
        return f"'{text}'"
    return '"' + text.replace('\\', '\\\\').replace('"', '\\"').replace('\r', '').replace('\n', '\\n').replace('\t', '\\t') + '"'


def _is_scalar(value):
    return not isinstance(value, (dict, list, tuple))


def _flow(value):
    """One-line form, or None when the value is nested deeper or too long to read."""
    if isinstance(value, dict):
        parts = [f'{key}: {_scalar(item)}' for key, item in value.items()] if all(map(_is_scalar, value.values())) else None
        return None if parts is None else '{' + ', '.join(parts) + '}'
    if all(map(_is_scalar, value)):
        text = '[' + ', '.join(map(_scalar, value)) + ']'
        # Names are read faster in one line, however many there are.
        return text if len(text) <= FLOW_WIDTH or all(len(str(item)) <= 40 for item in value) else None
    return None


def to_yaml(value, indent=0):
    space, lines = ' ' * indent, []
    if isinstance(value, dict):
        for key, item in value.items():
            if _is_scalar(item):
                text = str(item)
                if '\n' in text:
                    lines.append(f'{space}{key}: |-')
                    lines += [f'{space}  {line}'.rstrip() for line in text.splitlines()]
                else:
                    lines.append(f'{space}{key}: {_scalar(item)}')
            elif (flow := _flow(item)) is not None:
                lines.append(f'{space}{key}: {flow}')
            else:
                lines += [f'{space}{key}:', to_yaml(item, indent + 2)]
    else:
        for item in value:
            if _is_scalar(item):
                lines.append(f'{space}- {_scalar(item)}')
            elif (flow := _flow(item)) is not None:
                lines.append(f'{space}- {flow}')
            else:
                lines.append(f'{space}- ' + to_yaml(item, indent + 2).lstrip())
    return '\n'.join(lines)


def section(name, value):
    text = value if isinstance(value, str) else to_yaml(value)
    return f'<{name}>\n{text}\n</{name}>'


def result_text(result):
    """A tool result: its key figures first, then one section for each larger part."""
    figures, parts = {}, []
    for key, value in result.items():
        if value is None or value == [] or value == '':
            continue
        if key in ('plan', 'estimated_plan', 'plan_outline', 'lines', 'load_ranking', 'index_fit', 'tables', 'difference',
                   'before_sql', 'after_sql'):
            parts.append(section(key, value))
        else:
            figures[key] = value
    return '\n\n'.join(([section('result', figures)] if figures else []) + parts)


# -- plan ----------------------------------------------------------------

def _mark(node):
    """The figures that need arithmetic, only where they matter; '' for an unremarkable line."""
    parts = []
    if (node.exclusive_share or 0) >= NOTABLE_SHARE or (node.exclusive_buffers_share or 0) >= NOTABLE_SHARE:
        parts.append(f'self_ms={node.exclusive_end_ms or 0:.1f} ({(node.exclusive_share or 0) * 100:.0f}%)')
        parts.append(f'self_buffers={node.exclusive_buffers or 0} ({(node.exclusive_buffers_share or 0) * 100:.0f}%)')
    estimated, actual = node.estimated_rows, node.actual_rows
    if (estimated is not None and actual is not None and not node.never_executed
            and max(estimated, actual) >= MISESTIMATE_ROWS
            and max(estimated, actual) >= MISESTIMATE * max(min(estimated, actual), 1)):
        parts.append(f'rows_estimated/actual={estimated:g}/{actual:g}')
    return f'  [app: {" ".join(parts)}]' if parts else ''


def annotate_plan(sql, plan):
    """The unchanged plan text with the application's figures at the end of notable lines."""
    try:
        nodes = analyze_plan(AnalysisInput(sql, plan)).nodes
    except (ValueError, RecursionError):
        nodes = ()
    lines = plan.splitlines()
    for node in nodes:
        if 0 < node.start_line <= len(lines):
            lines[node.start_line - 1] += _mark(node)
    text = '\n'.join(lines)
    if len(text) > PLAN_LIMIT:
        kept = text[:PLAN_LIMIT].rsplit('\n', 1)[0]
        text = f'{kept}\n[app: the plan is too long; its last {len(lines) - kept.count(chr(10)) - 1} lines are not shown]'
    return text


def size(text):
    return len(text.encode('utf-8'))


def numbered(lines, first):
    return '\n'.join(f'{number}| {line}' for number, line in enumerate(lines, first))


def plan_outline(sql, plan, limit):
    """The lines that matter most with the nodes above them, numbered like the complete annotated plan given."""
    lines = plan.splitlines()
    try:
        nodes = analyze_plan(AnalysisInput(sql, re.sub(r'  \[app: [^\]]*\]$', '', plan, flags=re.M))).nodes
    except (ValueError, RecursionError):
        nodes = ()
    known = {node.id: node for node in nodes}

    def weight(node):
        # Estimated plans have no measured shares: follow the most expensive branches instead.
        return (max(node.exclusive_share or 0, node.exclusive_buffers_share or 0), bool(_mark(node)), node.total_cost or 0)
    chosen, used = set(), 0
    for node in sorted(nodes, key=weight, reverse=True):
        wanted, parent = set(node.source_line_numbers), known.get(node.parent_id)
        while parent is not None:
            wanted.add(parent.start_line)
            parent = known.get(parent.parent_id)
        wanted = {number for number in wanted - chosen if number <= len(lines)}
        # Room for the line number and a possible note about the gap before it.
        cost = sum(size(lines[number - 1]) + 45 for number in wanted)
        if used + cost > limit:
            break
        chosen |= wanted
        used += cost
    result, previous = [], 0
    for number in (*sorted(chosen), len(lines) + 1):
        if number > previous + 1:
            result.append(f'... lines {previous + 1}-{number - 1} not shown')
        if number <= len(lines):
            result.append(numbered((lines[number - 1],), number))
        previous = number
    return '\n'.join(result)


def line_range(text, first, last):
    """(numbered lines, last line shown), as many as one tool result can hold."""
    lines, shown, used = text.splitlines(), [], 0
    first = min(max(first, 1), max(len(lines), 1))
    for line in lines[first - 1:max(last, first)]:
        used += size(line) + 10
        if shown and used > RESULT_LIMIT - 500:
            break
        shown.append(line)
    return numbered(shown, first), first + len(shown) - 1


# -- tables --------------------------------------------------------------

def _named(identifier):
    return parse_object_identifier(identifier)[1]


def _fully_read(sql):
    """Relation names whose columns cannot be told from the SQL text: *, whole rows and NATURAL joins."""
    names = set()
    nodes = list(walk(parse_sql(sql)))
    aliases = {}
    for node in nodes:
        if isinstance(node, ast.RangeVar):
            for name in {node.relname, node.alias.aliasname if node.alias else node.relname}:
                aliases.setdefault(name, set()).add(node.relname)

    def relations(items):
        # Subqueries name their own columns, so only direct tables count.
        for item in items or ():
            if isinstance(item, ast.RangeVar):
                yield item.relname
            elif isinstance(item, ast.JoinExpr):
                yield from relations((item.larg, item.rarg))
    for node in nodes:
        if isinstance(node, ast.JoinExpr) and node.isNatural:
            names.update(relations((node,)))
        elif isinstance(node, ast.ColumnRef):
            first, last = node.fields[0], node.fields[-1]
            if isinstance(last, ast.A_Star) and len(node.fields) > 1:
                names |= aliases.get(node.fields[-2].sval, set())
            elif len(node.fields) == 1 and not isinstance(first, ast.A_Star):
                names |= aliases.get(first.sval, set())
        elif isinstance(node, ast.SelectStmt) and any(
                isinstance(target.val, ast.ColumnRef) and isinstance(target.val.fields[0], ast.A_Star)
                for target in node.targetList or ()):
            names.update(relations(node.fromClause))
    return names


def _columns(columns):
    return [{key: round(value, 4) if isinstance(value, float) else value for key, value in column.items() if value is not None} for column in columns]


def _heading(table):
    """The name to write in SQL, and the relation it stands for when that differs."""
    # Quotes are kept only where PostgreSQL needs them.
    item = {'name': re.sub(r'"([a-z_][a-z0-9_]*)"', r'\1', table['name_in_sql'])}
    if table.get('table') and table['table'] != item['name']:
        item['relation'] = table['table']
    return item


def table_overview(tables, sql):
    """Every index, but details only for columns that the SQL, an index or a constraint uses.

    Returns (tables, whether anything was left out that the AI may ask for).
    """
    try:
        everything = _fully_read(sql)
    except (ValueError, RecursionError, AttributeError):
        everything = None
    result, reduced = [], False
    for table in tables:
        if 'columns' not in table:
            result.append(_heading(table) | {'error': table.get('error', '')})
            continue
        text = '\n'.join((sql, *(definition.split(' USING ', 1)[-1] for definition in table['indexes']),
                          *table['constraints'])).lower()
        words = set(re.findall(r'\w+', text))
        others = [column['name'] for column in table['columns']
                  if column['name'].lower() not in words
                  and (re.fullmatch(r'\w+', column['name']) or column['name'].lower() not in text)]
        if everything is None or _named(table['name_in_sql']) in everything or len(others) <= FEW_COLUMNS:
            others = []
        item = _heading(table) | {
            'kind': KINDS.get(table['kind'], table['kind']), 'estimated_rows': table['estimated_rows'],
            # The parent of partitions stores nothing itself.
            **({} if table['kind'] == 'p' else {'size_mb': table['size_mb']}),
            'indexes': table['indexes'], 'constraints': table['constraints'],
            'columns': _columns(column for column in table['columns'] if column['name'] not in others)}
        if others:
            item['other_columns_without_details'] = others
        if table.get('view_definition'):
            item['view_definition'] = 'available with table_details'
        reduced = reduced or bool(others) or 'view_definition' in item
        result.append({key: value for key, value in item.items() if value != []})
    return result, reduced


def table_details(tables, names):
    """Complete column details for the requested tables; unknown names are listed as such."""
    def key(name):
        return name.replace('"', '').strip().lower()
    found, unknown = [], []
    for name in dict.fromkeys(names):
        table = next((item for item in tables if key(name) in (
            key(item['name_in_sql']), key(item.get('table', '')), key(item['name_in_sql']).rsplit('.', 1)[-1])), None)
        if table is None or 'columns' not in table:
            unknown.append(name)
        elif table not in found:
            found.append(table)
    result = {'tables': [_heading(table) | {'columns': _columns(table['columns'])}
                         | ({'view_definition': table['view_definition']} if table.get('view_definition') else {})
                         for table in found]}
    if unknown:
        result.update(unknown_tables=unknown, available_tables=[_heading(table)['name'] for table in tables])
    return result
