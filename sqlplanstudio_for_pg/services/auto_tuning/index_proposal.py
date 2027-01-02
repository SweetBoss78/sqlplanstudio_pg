"""Turn the AI's index proposals into what the user can run: a new index, or a change of an existing one.

The AI decides what to propose and estimates the effect. Whether the proposal meets the user's rules, whether an existing index can be changed, the script for it and
the list of current indexes come from the catalog information already read, never from the AI.
"""

from dataclasses import dataclass
import re

from common.sql_parser import ParseError, parse_sql

from ..index_definition import parse_index_definition
from .rule_definitions import INDEX_MAXIMUM, INDEX_SAVED_MS, INDEX_TIME_RATIO


MAXIMUM = 5
INDEX_DETAILS = """SELECT pg_catalog.pg_get_indexdef(i.indexrelid), i.indisvalid,
                pg_catalog.quote_ident(c.relname), pg_catalog.quote_ident(n.nspname),
                NOT (i.indisunique OR c.relispartition OR EXISTS (
                    SELECT 1 FROM pg_catalog.pg_constraint k WHERE k.conindid = i.indexrelid))
            FROM pg_catalog.pg_index i
            JOIN pg_catalog.pg_class c ON c.oid = i.indexrelid
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            WHERE i.indrelid = %s ORDER BY 1"""
_CREATE = re.compile(r'CREATE\s+(UNIQUE\s+)?INDEX\s+(?:CONCURRENTLY\s+)?(?:IF\s+NOT\s+EXISTS\s+)?'
                     r'(?:(?:"(?:[^"]|"")+"|\w+)\s+)?ON\s+(.+)', re.IGNORECASE | re.DOTALL)


def index_information(rows):
    """The index part of a table's information, from the rows of INDEX_DETAILS."""
    return {'indexes': [definition + ('' if valid else ' -- INVALID') for definition, valid, *_ in rows],
            'index_details': [dict(zip(('definition', 'valid', 'name', 'schema', 'changeable'), row)) for row in rows]}


@dataclass(frozen=True, slots=True)
class IndexProposal:
    definition: str
    reason: str
    # Set only when an existing index is changed.
    replaces: str = ''
    before: str = ''
    after: str = ''
    script: tuple[str, ...] = ()
    # The old keys do not lead the new ones, so other SQL may lose its access path.
    reordered: bool = False
    # The AI's estimate for the tuned SQL, next to its measured time; None when there is none.
    current_ms: float | None = None
    expected_ms: float | None = None
    # Number of the attempt that can use the index when the original SQL cannot; otherwise 0.
    rewrite: int = 0


@dataclass(frozen=True, slots=True)
class DroppedIndex:
    """A proposal of the AI that breaks a rule this application can check."""
    definition: str
    rule: str
    current_ms: float | None = None
    expected_ms: float | None = None


@dataclass(frozen=True, slots=True)
class TableIndexes:
    table: str
    definitions: tuple[str, ...]


def _parsed(definition):
    try:
        relation = parse_sql(definition)[0].stmt.relation
        return parse_index_definition(definition), relation.schemaname or '', relation.relname
    except (ParseError, ValueError, RecursionError, AttributeError, IndexError, TypeError):
        return None


def _table(tables, schema, name):
    return next((item for item in tables if 'index_details' in item and item['relation_name'] == name
                 and schema in ('', item['relation_schema'])), None)


def _leads(old, new):
    keys = [key['text'] for key in old['keys']]
    return keys == [key['text'] for key in new['keys']][:len(keys)]


def _extends(old, new):
    """The new index can do everything the old one does, and more."""
    columns = {key['name'] for key in new['keys']} | set(new['include'])
    return (old['method'] == new['method'] == 'btree' and not old['partial'] and not new['partial']
            and len(old['keys']) < len(new['keys']) and _leads(old, new) and columns.issuperset(old['include']))


def _plain(name):
    return name.strip().rsplit('.', 1)[-1].strip('"').lower()


def _appends(old, new):
    """The old index stays as it is, and only gets more key columns at the end."""
    return (_leads(old, new) and len(old['keys']) < len(new['keys']) and old['method'] == new['method']
            and old['predicate'] == new['predicate']
            and {key['name'] for key in new['keys']}.union(new['include']).issuperset(old['include']))


def _existing(table, new, named, used, append_only):
    """The index to change: the AI's choice when possible, else the longest one that the proposal extends."""
    choices = []
    for detail in table['index_details']:
        old = _parsed(detail['definition']) if detail['changeable'] and detail['name'] not in used else None
        if (old is not None and old[0]['columns'] != new['columns']
                and (not append_only or _appends(old[0], new))):
            choices.append((detail, old[0]))
    if named:
        for choice in choices:
            if _plain(choice[0]['name']) == _plain(named):
                return choice
    return max((choice for choice in choices if choice[0]['valid'] and _extends(choice[1], new)),
               key=lambda choice: len(choice[1]['keys']), default=None)


def _temporary_name(name):
    quoted = name.startswith('"')
    raw = name[1:-1].replace('""', '"') if quoted else name
    # PostgreSQL cuts names at 63 bytes.
    raw = raw.encode('utf-8')[:59].decode('utf-8', 'ignore') + '_new'
    return '"' + raw.replace('"', '""') + '"' if quoted else raw


def _script(definition, detail, table, qualified):
    created = _CREATE.fullmatch(definition)
    if created is None:
        return ()
    temporary, prefix = _temporary_name(detail['name']), detail['schema'] + '.' if qualified else ''
    # An index of a partitioned table cannot be dropped concurrently.
    drop = 'DROP INDEX' if table['kind'] == 'p' else 'DROP INDEX CONCURRENTLY'
    return (f'CREATE {"UNIQUE " if created[1] else ""}INDEX {temporary} ON {created[2]};',
            f'{drop} {prefix}{detail["name"]};',
            f'ALTER INDEX {prefix}{temporary} RENAME TO {detail["name"]};')


def _milliseconds(value):
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else None


def _worthwhile(current, expected):
    """Without a measured time or an estimate there is nothing to judge, so the proposal stays."""
    return (current is None or expected is None
            or expected <= current * INDEX_TIME_RATIO and current - expected >= INDEX_SAVED_MS)


def _needs_rewrite(item, name, new, searchable):
    """Decided from the conditions when they show it; joins and sorts are left to the AI's own statement."""
    if searchable is not None and new['keys'][0]['name']:
        (before, blocked), (after, _) = searchable
        column = name, new['keys'][0]['name']
        if column in before:
            return False
        if column in blocked and column in after:
            return True
    return item.get('needs_rewrite') is True


def index_proposals(answer, tables, *, rules=frozenset(), current_ms=None, attempt=0, searchable=None):
    """(proposals, current indexes of their tables, proposals dropped by a rule)

    rules holds the ids of the rules in use; current_ms is the measured time of the tuned SQL.
    attempt is the number of the tuned SQL, 0 for the original; searchable holds searchable_columns of both.
    """
    proposals, touched, used, dropped = [], {}, set(), []
    for item in answer.get('index_suggestions', ())[:MAXIMUM]:
        definition = ' '.join(str(item.get('definition', '')).split())[:1000].rstrip('; ')
        if not definition:
            continue
        reason = ' '.join(str(item.get('reason', '')).split())
        expected = _milliseconds(item.get('expected_milliseconds'))
        parsed = _parsed(definition)
        broken = ''
        if 'index_worthwhile' in rules and not _worthwhile(current_ms, expected):
            broken = 'index_worthwhile'
        elif 'index_no_function' in rules and parsed is not None and any(not key['name'] for key in parsed[0]['keys']):
            broken = 'index_no_function'
        elif 'index_limit' in rules and len(proposals) >= INDEX_MAXIMUM:
            broken = 'index_limit'
        if broken:
            dropped.append(DroppedIndex(definition + ';', broken, current_ms, expected))
            continue
        effect = {'current_ms': current_ms, 'expected_ms': expected}
        proposal = IndexProposal(definition + ';', reason, **effect)
        table = _table(tables, *parsed[1:]) if parsed is not None else None
        if table is not None:
            name = f'{table["relation_schema"]}.{table["relation_name"]}'
            touched.setdefault(name, TableIndexes(name, tuple(table['indexes'])))
            new = parsed[0]
            if attempt and _needs_rewrite(item, name, new, searchable):
                effect['rewrite'] = attempt
                proposal = IndexProposal(definition + ';', reason, **effect)
            choice = _existing(table, new, str(item.get('replaces') or ''), used,
                               'index_append_only' in rules) if 'change_existing_index' in rules else None
            script = _script(definition, choice[0], table, bool(parsed[1])) if choice else ()
            if script:
                detail, old = choice
                used.add(detail['name'])
                proposal = IndexProposal(definition + ';', reason, detail['name'], old['columns'], new['columns'],
                                         script, not _leads(old, new), **effect)
        proposals.append(proposal)
    return tuple(proposals), tuple(touched.values()), tuple(dropped)
