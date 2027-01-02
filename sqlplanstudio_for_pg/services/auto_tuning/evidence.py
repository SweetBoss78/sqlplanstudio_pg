"""What the application's own analysis adds to a plan and a SQL before the AI reads them.

Everything here is computed locally from texts already at hand: no database access.
It is only a help, so a plan or SQL that cannot be analyzed yields an empty list.
"""

from collections import defaultdict
import re

from common.db_objects import parse_object_identifier

from ...models import AnalysisInput, NodeKind
from ..index_definition import parse_index_definition
from ..plan_analysis import analyze_plan
from ..sql_access_paths import NO_VALUE, OPERATOR_TEXT, TEXT_CASTS, _best_index
from ..sql_checklist import (CHECK_LEVELS, ChecklistError, load_checklist_text, load_disabled_rules,
                             parse_checklist)
from ..sql_conditions.analyzer import Resolution, analyze_sql


TOP_OPERATIONS = 5


def load_ranking(sql, plan):
    """Plan operations with the most own time or own buffers, children excluded.

    Equal scans below one parent, such as the partitions of an Append, count as one entry:
    each may be small while together they are the bottleneck.
    """
    try:
        nodes = analyze_plan(AnalysisInput(sql, plan)).nodes
    except (ValueError, RecursionError):
        return []
    groups = defaultdict(list)
    for node in nodes:
        if node.kind == NodeKind.OPERATION and (node.exclusive_end_ms is not None or node.exclusive_buffers is not None):
            scan = re.split(r' on | using ', node.op_name)[0] if node.relation_name else None
            groups[(node.parent_id, scan) if scan else node.id].append(node)

    def total(group, field):
        return sum(getattr(node, field) or 0 for node in group)
    entries = list(groups.values())
    top = []
    for field in ('exclusive_end_ms', 'exclusive_buffers'):
        for group in sorted(entries, key=lambda item: -total(item, field))[:TOP_OPERATIONS]:
            if total(group, field) > 0 and group not in top:
                top.append(group)
    top.sort(key=lambda group: (-total(group, 'exclusive_end_ms'), -total(group, 'exclusive_buffers')))
    result = []
    for group in top:
        first = group[0]
        entry = {'plan_line': first.start_line, 'operation': ' '.join(first.op_name.split()),
                 'own_ms': round(total(group, 'exclusive_end_ms'), 1),
                 'own_time_percent': round(total(group, 'exclusive_share') * 100, 1),
                 'own_buffers': total(group, 'exclusive_buffers'),
                 'own_buffers_percent': round(total(group, 'exclusive_buffers_share') * 100, 1),
                 'rows': round(total(group, 'rows_x_loops')), 'loops': max(node.loops or 0 for node in group)}
        if len(group) > 1:
            entry['similar_operations_summed'] = len(group)
        if removed := total(group, 'remove_filter_x_loops') + total(group, 'join_filter_x_loops'):
            entry['rows_removed_by_filter'] = round(removed)
        result.append(entry)
    return result


class _Tables:
    """Name lookup for the condition analyzer, from the table information already read."""

    def __init__(self, tables):
        self.items = [item for item in tables if 'columns' in item]
        self._names = {}
        for oid, item in enumerate(self.items):
            schema, name = parse_object_identifier(item['name_in_sql'])
            self._names[schema, name] = oid

    def resolve(self, schema, name):
        oid = self._names.get((schema, name))
        return Resolution('not_found', schema_name=schema) if oid is None else Resolution('resolved', oid, schema)

    def columns(self, oid):
        return {column['name']: number for number, column in enumerate(self.items[oid]['columns'], 1)}


def _btree_keys(table):
    """(definition name, key columns, unique) of every index whose leading keys can be compared."""
    result = []
    for definition in table['indexes']:
        try:
            parsed = parse_index_definition(definition)
        except (ValueError, RecursionError):
            continue
        if parsed['method'] == 'btree' and not parsed['partial'] and not definition.endswith(' -- INVALID'):
            name = re.search(r'INDEX (.+?) ON ', definition)
            result.append((name[1] if name else definition, [key['name'] for key in parsed['keys']],
                           definition.startswith('CREATE UNIQUE')))
    return result


def _fit(indexes, conditions):
    equal = {name for name, item in conditions if item.purpose == 'equality' or item.operator == 'IS NULL'}
    ranged = {name for name, item in conditions if item.purpose == 'range'}
    best = _best_index(indexes, equal, ranged)
    return {'index': best[0], 'leading_keys_used': f'{best[1]}/{best[2]}'} if best else None


def searchable_columns(sql, tables):
    """(columns whose conditions can search an index, columns whose conditions cannot) as (table, column) pairs."""
    usable, blocked = set(), set()
    for entry in index_fit(sql, tables):
        usable.update((entry['table'], text.split(' ', 1)[0].split('::')[0]) for text in entry['usable'])
        blocked.update((entry['table'], item['condition'].split(' ', 1)[0].split('::')[0]) for item in entry['not_usable'])
    return usable, blocked - usable


def index_fit(sql, tables):
    """For every table reference: which conditions can search an index, which cannot, and the best B-tree index."""
    try:
        lookup = _Tables(tables)
        analysis = analyze_sql(sql, lookup)
    except (ValueError, RecursionError):
        return []
    if analysis.status != 'success':
        return []
    conditions = defaultdict(list)
    for item in analysis.conditions:
        conditions[item.reference_id].append(item)
    result = []
    for reference in analysis.references:
        if reference.oid is None or not conditions[reference.reference_id]:
            continue
        table = lookup.items[reference.oid]
        columns, usable, blocked = table['columns'], [], []
        for item in conditions[reference.reference_id]:
            column = columns[item.attnum - 1]
            text = f'{column["name"]}{"::" + item.cast if item.cast else ""} ' \
                   f'{OPERATOR_TEXT.get(item.operator, item.operator)}'
            if item.operator not in NO_VALUE:
                text += f' ({item.value})'
            harmless = item.cast is None or (item.cast in TEXT_CASTS
                                             and column['type'].startswith(('text', 'character varying')))
            reason = item.blocked or (None if harmless else 'expression')
            if reason:
                blocked.append({'condition': text, 'reason': reason})
            else:
                usable.append((column['name'], item, text))
        indexes = _btree_keys(table)
        fixed = [(name, item) for name, item, _text in usable if item.value != 'join']
        entry = {'table': table['table'], 'alias': reference.alias,
                 'usable': list(dict.fromkeys(text for *_rest, text in usable)),
                 'not_usable': [value for number, value in enumerate(blocked) if value not in blocked[:number]],
                 'best_index_without_join_values': _fit(indexes, fixed)}
        if len(fixed) < len(usable):
            entry['best_index_as_inner_side_of_nested_loop'] = _fit(indexes, [item[:2] for item in usable])
        result.append(entry)
    return result


def mandatory_checks():
    """Mandatory SQL Checker rules the user has not turned off, as one line each."""
    try:
        questions = parse_checklist(load_checklist_text())['questions']
    except ChecklistError:
        return []
    disabled = load_disabled_rules()
    return [f'{identifier} {item["title"]} [{"·".join(item["impact_types"])}]: '
            + ' '.join(item['options'][0]['description'].split())
            for identifier, item in questions.items()
            if item['check_level'] == CHECK_LEVELS[0] and identifier not in disabled]
