"""Run the before and after SQL once each and compare the rows they return.

The rows are compared directly, like EXCEPT ALL in both directions, plus their order.
Both statements read the same read-only snapshot, so concurrent changes cannot matter.
"""

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from common.db_objects import _connect
from common.sql_parser import parse_sql

from .auto_tuning.rules import inspect_select


ROW_LIMIT = 10_000
SHOWN_ROWS = 100            # Differing rows kept for display, per side.
STATEMENT_SECONDS = 600
SAME, ORDER, DIFFERENT, COLUMNS = 'same', 'order', 'different', 'columns'
# smallint, integer, bigint, oid, real, double precision, numeric
_NUMBERS = {21, 23, 20, 26, 700, 701, 1700}


class ComparisonCancelled(Exception):
    pass


@dataclass(frozen=True, slots=True)
class ResultRows:
    """Values as PostgreSQL writes them; None is NULL."""
    names: tuple[str, ...]
    types: tuple[int, ...]
    rows: tuple[tuple, ...]
    # More rows exist than were read.
    truncated: bool = False


@dataclass(frozen=True, slots=True)
class ResultComparison:
    status: str
    before: ResultRows
    after: ResultRows
    # First row number, from 1, where the results differ when read from the top.
    first_row: int | None = None
    # (row number, values) of rows without a counterpart on the other side.
    only_before: tuple = ()
    only_after: tuple = ()
    only_before_count: int = 0
    only_after_count: int = 0
    # The original SQL has an ORDER BY, so its order is part of the result.
    ordered: bool = False

    @property
    def truncated(self):
        return self.before.truncated or self.after.truncated

    @property
    def certain(self):
        """Different first rows prove nothing when both results go on beyond the limit."""
        return self.status in (SAME, ORDER, COLUMNS) or not (self.before.truncated and self.after.truncated)


def _single_select(sql):
    """The statement without its terminator and anything after it, and whether it is sorted."""
    shape = inspect_select(sql)
    statement = parse_sql(sql)[0]
    start, length = statement.stmt_location or 0, statement.stmt_len or 0
    return (sql[start:start + length] if length else sql[start:]).strip().rstrip(';'), shape.ordered


def _comparable(result):
    """1.0 and 1.00 are the same number, although PostgreSQL writes them differently."""
    numeric = [oid in _NUMBERS for oid in result.types]

    def value(text, is_number):
        if text is None or not is_number:
            return text
        try:
            number = Decimal(text)
        except InvalidOperation:
            return text
        return number if number.is_finite() else text
    return [tuple(map(value, row, numeric)) for row in result.rows]


def _unmatched(rows, others):
    """Indexes of the rows left over after pairing equal rows, duplicates counted."""
    remaining = Counter(others)
    result = []
    for index, row in enumerate(rows):
        if remaining[row]:
            remaining[row] -= 1
        else:
            result.append(index)
    return result


def compare_rows(before, after, *, ordered=False):
    if before.names != after.names:
        return ResultComparison(COLUMNS, before, after, ordered=ordered)
    left, right = _comparable(before), _comparable(after)
    first = next((index for index, pair in enumerate(zip(left, right), 1) if pair[0] != pair[1]),
                 None if len(left) == len(right) else min(len(left), len(right)) + 1)
    if first is None and before.truncated == after.truncated:
        return ResultComparison(SAME, before, after, ordered=ordered)
    lost, added = _unmatched(left, right), _unmatched(right, left)
    if not lost and not added and before.truncated == after.truncated:
        return ResultComparison(ORDER, before, after, first, ordered=ordered)
    return ResultComparison(
        DIFFERENT, before, after, first if first is not None else len(left) + 1,
        tuple((index + 1, before.rows[index]) for index in lost[:SHOWN_ROWS]),
        tuple((index + 1, after.rows[index]) for index in added[:SHOWN_ROWS]), len(lost), len(added), ordered)


def read_rows(cursor, sql):
    """Up to ROW_LIMIT rows; one more is requested to see whether the result goes on."""
    cursor.execute(f'SELECT * FROM (\n{sql}\n) q LIMIT {ROW_LIMIT + 1}')
    result, encoding = cursor.pgresult, cursor.connection.info.encoding
    rows = [tuple(None if (value := result.get_value(row, column)) is None else bytes(value).decode(encoding)
                  for column in range(result.nfields)) for row in range(min(result.ntuples, ROW_LIMIT))]
    return ResultRows(tuple(item.name for item in cursor.description),
                      tuple(item.type_code for item in cursor.description), tuple(rows), result.ntuples > ROW_LIMIT)


class ComparisonSession:
    """One comparison; cancel() may be called from another thread."""

    def __init__(self, profile, before_sql, after_sql, on_event=None):
        self.before_sql, self.ordered = _single_select(before_sql)
        self.after_sql, _ordered = _single_select(after_sql)
        self._profile, self._on_event = profile, on_event or (lambda _name: None)
        self._connection, self._cancelled = None, False

    def cancel(self):
        self._cancelled = True
        if self._connection is not None:
            self._connection.cancel()

    def _read(self, cursor, name, sql):
        if self._cancelled:
            raise ComparisonCancelled
        self._on_event(name)
        return read_rows(cursor, sql)

    def run(self):
        from psycopg.errors import QueryCanceled
        self._on_event('connect')
        self._connection = _connect(self._profile)
        try:
            with self._connection.transaction(), self._connection.cursor() as cursor:
                cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
                cursor.execute(f'SET LOCAL statement_timeout = {STATEMENT_SECONDS * 1000}')
                before = self._read(cursor, 'before', self.before_sql)
                after = self._read(cursor, 'after', self.after_sql)
        except QueryCanceled:
            if self._cancelled:
                raise ComparisonCancelled from None
            raise
        finally:
            self._connection.close()
        if self._cancelled:
            raise ComparisonCancelled
        self._on_event('compare')
        return compare_rows(before, after, ordered=self.ordered)
