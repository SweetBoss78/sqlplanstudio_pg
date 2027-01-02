"""Checks of the SQL that this application enforces itself; the rule texts are in rule_definitions."""

from collections import Counter
from dataclasses import dataclass

from common.sql_parser import ParseError, ast, parse_sql, walk

from ..sql_tables import SQLTableError, extract_sql_tables
from .rule_definitions import DEFAULT_RULES, TuningRule  # noqa: F401 - used through this module


class RejectedSQL(ValueError):
    """The SQL was not sent to the database; the message tells the AI why."""


@dataclass(frozen=True, slots=True)
class StatementShape:
    tables: frozenset
    functions: frozenset
    cross_joins: int
    ordered: bool


def inspect_select(sql):
    """Accept exactly one plain SELECT and describe what matters for the rules."""
    try:
        statements = parse_sql(sql)
    except (ParseError, RecursionError) as error:
        raise RejectedSQL(f'Syntax error: {str(error)[:300]}') from None
    if len(statements) != 1 or not isinstance(statements[0].stmt, ast.SelectStmt):
        raise RejectedSQL('Exactly one SELECT statement is required (no EXPLAIN, SET, DML or DDL).')
    counts, functions = Counter(), set()
    for node in walk(statements[0]):
        if isinstance(node, (ast.InsertStmt, ast.UpdateStmt, ast.DeleteStmt, ast.MergeStmt)):
            raise RejectedSQL('Data-changing statements are not allowed, also inside WITH.')
        if isinstance(node, ast.SelectStmt) and (node.intoClause or node.lockingClause):
            raise RejectedSQL('SELECT INTO and FOR UPDATE/SHARE are not allowed.')
        if isinstance(node, ast.FuncCall):
            functions.add('.'.join(part.sval for part in node.funcname))
        elif isinstance(node, ast.JoinExpr) and node.jointype.name == 'JOIN_INNER' and not (
                node.quals or node.usingClause or node.isNatural):
            counts['cross'] += 1
    try:
        tables = frozenset(extract_sql_tables(sql))
    except SQLTableError as error:
        raise RejectedSQL(str(error) or 'The tables in this SQL could not be identified.') from None
    return StatementShape(tables, frozenset(functions), counts['cross'],
                          bool(statements[0].stmt.sortClause))


def rule_warnings(original, candidate, rules):
    """Avoidance rules are judged, not blocked: they only rank below clean attempts.

    A WITH clause is left to the AI, because the rule allows it when it keeps the change small and fast.
    """
    if not any(rule.id == 'avoid_cross_join_cte' and rule.enabled for rule in rules):
        return []
    if candidate.cross_joins > original.cross_joins:
        return ['Added a CROSS JOIN, which the user wants to avoid.']
    return []
