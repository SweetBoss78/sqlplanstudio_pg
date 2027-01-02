"""Read-only measurements and result comparison offered to the tuning AI.

The AI never holds a connection. Every statement passes these checks first:
one SELECT, only tables of the original SQL, and no new volatile function.
"""

from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime
import re
import threading

from common.db_objects import _connect

from .index_proposal import INDEX_DETAILS, index_information
from ..result_comparison import COLUMNS, ORDER, ResultComparison, compare_rows, read_rows
from ..result_comparison import SAME as SAME_ROWS
from .evidence import index_fit, load_ranking
from .presentation import RESULT_LIMIT, annotate_plan, line_range, plan_outline, result_text, size, table_details
from ..sql_rewrite_comments import ensure_change_comments, inline_single_change_comments
from .past_reports import find_reports, report_details
from .rules import RejectedSQL, inspect_select, rule_warnings


EXPLAIN = 'EXPLAIN (ANALYZE, BUFFERS)\n'
MINIMUM_REASON = 10
# Results of comparing an attempt with the original.
SAME, UNVERIFIED = 'same', 'unverified'


class BaselineError(ValueError):
    pass


class TuningCancelled(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Limits:
    """User settings. A statement over statement_seconds is stopped and only explained."""
    repeats: int = 2
    statement_seconds: float = 180
    candidates: int = 5
    analyses: int = 8
    total_seconds: float = 1000

    def __post_init__(self):
        for name, low, high in (('repeats', 1, 5), ('statement_seconds', 1, 3600), ('candidates', 1, 20),
                                ('analyses', 0, 50), ('total_seconds', 30, 7200)):
            if not low <= getattr(self, name) <= high:
                raise ValueError(f'{name} must be between {low} and {high}.')

    @property
    def maximum_executions(self):
        """Shown before starting. A comparison may read the candidate once and then both again."""
        return self.repeats * (1 + self.candidates) + self.analyses + 3 * self.candidates + 3


@dataclass(frozen=True, slots=True)
class Measurement:
    """milliseconds is None when the statement was only explained."""
    milliseconds: float | None
    buffers: int | None
    plan: str
    cost: float = 0.
    started_at: datetime | None = None

    @property
    def executed(self):
        return self.milliseconds is not None


@dataclass(slots=True)
class Attempt:
    number: int
    sql: str
    reason: str
    change: str
    measurement: Measurement | None = None
    comparison: str = 'not_checked'
    compared_rows: int = 0
    # The comparison behind the verdict; of a large result only the first rows are compared.
    compared_result: ResultComparison | None = None
    compared_at: datetime | None = None
    warnings: list = field(default_factory=list)
    error: str = ''
    # Why the AI finally kept or dropped it.
    decision: str = ''

    @property
    def verified(self):
        return self.comparison == SAME and self.measurement is not None and self.measurement.executed


@dataclass(slots=True)
class Step:
    """One action of the AI in the order it happened, with the reason given beforehand."""
    tool: str
    reason: str
    sql: str = ''
    outcome: str = ''
    attempt: int | None = None
    # The AI's plan for the whole tuning, when it made or changed one with this step.
    plan: str = ''


def parse_measurement(plan):
    elapsed = re.search(r'^Execution Time: ([\d.]+) ms', plan, re.M)
    cost = re.search(r'cost=[\d.]+\.\.([\d.]+)', plan)
    buffers = None
    if elapsed:
        line = re.search(r'^\s*Buffers: (.*)$', plan, re.M)
        buffers = sum(int(value) for group in re.findall(r'shared((?: (?:hit|read)=\d+)+)', line[1])
                      for value in re.findall(r'=(\d+)', group)) if line else 0
    return Measurement(float(elapsed[1]) if elapsed else None, buffers, plan, float(cost[1]) if cost else 0.)


def _difference_hint(result):
    """Where a rewrite went wrong, for the AI: positions and counts, never the row values."""
    before, after = result.before, result.after
    if before.names != after.names:
        return {'original_columns': before.names, 'rewrite_columns': after.names}
    if before.types != after.types:
        return {'columns_with_another_data_type': [
            name for name, old, new in zip(before.names, before.types, after.types) if old != new]}
    hint = {'first_different_row': result.first_row, 'rows_only_in_original': result.only_before_count,
            'rows_only_in_rewrite': result.only_after_count}
    after = dict(result.only_after)
    pairs = [(values, after[number]) for number, values in result.only_before if number in after]
    if pairs:
        hint['columns_differing_at_the_same_row_number'] = [
            name for index, name in enumerate(result.before.names) if any(old[index] != new[index] for old, new in pairs)]
    return hint


def _body(sql):
    return sql.strip().rstrip(';').rstrip()


class TuningSession:
    def __init__(self, profile, sql, rules, *, limits=Limits(), on_event=None):
        self.sql, self.rules, self.limits = _body(sql), rules, limits
        self.shape = inspect_select(self.sql)
        self.attempts, self.steps = [], []
        self.baseline = None
        self.tables = []
        # Earlier tuning reports the AI may open, when the user wants that.
        self.past_reports = None
        # Reasons why "same" says little about other data: 'empty' or all-NULL column names.
        self.weak_evidence = []
        self._analyses = 0
        # Results too long for one answer, kept for read_lines.
        self._texts = []
        # The original's rows, up to the comparison limit.
        self._original = None
        self._comparable = True
        self._on_event = on_event or (lambda *_: None)
        self._lock = threading.Lock()
        self._cancelled = self._closed_to_ai = False
        self._connection = _connect(profile)

    def close(self):
        self._connection.close()

    def cancel(self):
        """Safe from another thread: stops the statement now running on the server."""
        self._cancelled = True
        self._connection.cancel()

    def stop_tools(self):
        """After the AI ended, also by timeout: no further calls, and none left running."""
        self._closed_to_ai = True
        if not self._lock.acquire(blocking=False):
            self._connection.cancel()
            self._lock.acquire()
        self._lock.release()

    # -- database access -------------------------------------------------

    @contextmanager
    def _snapshot(self, seconds):
        """One read-only view of the data; the time limit ends with the transaction."""
        from psycopg.errors import QueryCanceled
        if self._cancelled:
            raise TuningCancelled
        try:
            with self._connection.transaction(), self._connection.cursor() as cursor:
                cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
                cursor.execute(f'SET LOCAL statement_timeout = {max(1, int(seconds * 1000))}')
                yield cursor
        except QueryCanceled:
            if self._cancelled:
                raise TuningCancelled from None
            raise

    def _fetch(self, sql, parameters=None, *, seconds=30):
        with self._snapshot(seconds) as cursor:
            cursor.execute(sql, parameters)
            return cursor.fetchall()

    def _measure(self, sql, seconds):
        started = datetime.now().astimezone()
        plan = '\n'.join(row[0] for row in self._fetch(EXPLAIN + sql, seconds=seconds))
        return replace(parse_measurement(plan), started_at=started)

    def _estimate(self, sql):
        return parse_measurement('\n'.join(row[0] for row in self._fetch('EXPLAIN\n' + sql)))

    def _best_measurement(self, sql, seconds):
        """Repeating removes most of the cold-cache difference between attempts."""
        return min((self._measure(sql, seconds) for _ in range(self.limits.repeats)),
                   key=lambda item: item.milliseconds)

    def _unsafe_functions(self, functions, *, built_in):
        """Functions with a volatile variant; with built_in also those PostgreSQL itself does not provide.

        Extensions such as pgvector overload sum and avg, so other schemas alone prove nothing.
        """
        if not functions:
            return set()
        names = {name.rsplit('.', 1)[-1] for name in functions}
        rows = self._fetch("""SELECT p.proname FROM pg_catalog.pg_proc p
            WHERE p.proname = ANY(%s) GROUP BY p.proname
            HAVING bool_and(p.provolatile <> 'v')
                AND (NOT %s OR bool_or(p.pronamespace = 'pg_catalog'::regnamespace))""",
            (list(names), built_in))
        safe = {row[0] for row in rows}
        return {name for name in functions if name.rsplit('.', 1)[-1] not in safe}

    def _check(self, sql):
        sql = _body(sql)
        shape = inspect_select(sql)
        extra = shape.tables - self.shape.tables
        if extra:
            raise RejectedSQL('Only tables of the original SQL may be read: ' + ', '.join(sorted(extra)))
        unsafe = self._unsafe_functions(shape.functions - self.shape.functions, built_in=True)
        if unsafe:
            raise RejectedSQL('Volatile or user-defined functions may not be added: ' + ', '.join(sorted(unsafe)))
        return sql, shape

    # -- comparison ------------------------------------------------------

    def _judge(self, cursor, attempt):
        """Verdict on one rewrite against the original's rows read before."""
        original, attempt.compared_at = self._original, datetime.now()
        candidate = read_rows(cursor, attempt.sql)
        result = attempt.compared_result = compare_rows(original, candidate, ordered=self.shape.ordered)
        if result.status == COLUMNS or original.types != candidate.types:
            return 'different_columns'
        if len(original.rows) != len(candidate.rows) or original.truncated != candidate.truncated:
            return 'different_count'
        if result.status == ORDER:
            return 'different_order' if self.shape.ordered else SAME
        if result.status == SAME_ROWS:
            return SAME
        # Without an ORDER BY the first rows of two equal large results may differ: that rejects nothing.
        return 'different_rows' if result.certain or self.shape.ordered else UNVERIFIED

    def _compare_now(self, attempt):
        """Both results from the same snapshot, so concurrent changes cannot matter."""
        with self._snapshot(self.limits.statement_seconds) as cursor:
            self._original = read_rows(cursor, self.sql)
            return self._judge(cursor, attempt)

    def _compare(self, attempt):
        from psycopg.errors import QueryCanceled
        if not self._comparable:
            return UNVERIFIED
        try:
            if self._original is None:
                return self._compare_now(attempt)
            with self._snapshot(self.limits.statement_seconds) as cursor:
                verdict = self._judge(cursor, attempt)
            # The data may have changed since the original was read: judge both together.
            return verdict if verdict == SAME else self._compare_now(attempt)
        except QueryCanceled:
            attempt.compared_result = None
            if self._original is None:
                self._comparable = False  # The original itself is too slow; do not try again.
            return UNVERIFIED

    def _find_weak_evidence(self):
        """An empty result, or columns without any value, prove little when they are equal."""
        from psycopg import Error
        if self._original is None:
            return
        if not self._original.rows:
            self.weak_evidence = ['empty']
            return
        try:
            rows = self._fetch(f'''SELECT e.key FROM (SELECT to_jsonb(q) AS j FROM (
{self.sql}
) q LIMIT 1000) r, jsonb_each(r.j) e GROUP BY e.key HAVING bool_and(e.value = 'null'::jsonb) ORDER BY 1''',
                               seconds=self.limits.statement_seconds)
            self.weak_evidence = [row[0] for row in rows]
        except Error:
            pass  # Only an extra hint; the comparison itself is already done.

    # -- preparation -----------------------------------------------------

    def prepare(self):
        """Everything the application does by itself before the AI starts."""
        from psycopg import Error
        from psycopg.errors import QueryCanceled
        self._on_event('baseline', None)
        try:
            try:
                self.baseline = self._best_measurement(self.sql, self.limits.statement_seconds)
            except QueryCanceled:
                self.baseline = self._estimate(self.sql)
                self._comparable = False
            if self._comparable and self._unsafe_functions(self.shape.functions, built_in=False):
                self._comparable = False
            self._on_event('baseline_done', self.baseline)
            self._on_event('metadata', None)
            # Rewrites may only read these tables, so the names stay valid for every attempt.
            self.tables = [{'name_in_sql': name, **self._table_info(name)} for name in sorted(self.shape.tables)]
        except Error as error:
            raise BaselineError(str(error).strip()) from None
        self._on_event('metadata_done', self.tables)

    def _table_info(self, table):
        oid = self._fetch('SELECT pg_catalog.to_regclass(%s)::oid', (table,))[0][0]
        if oid is None:
            return {'table': table, 'error': 'Not found.'}
        name, kind, schema, relation, estimated, size, view = self._fetch("""SELECT c.oid::regclass::text, c.relkind::text,
                (SELECT n.nspname FROM pg_catalog.pg_namespace n WHERE n.oid = c.relnamespace), c.relname,
                c.reltuples::bigint, round(pg_catalog.pg_table_size(c.oid) / 1048576.0, 1)::float8,
                CASE WHEN c.relkind IN ('v', 'm') THEN pg_catalog.pg_get_viewdef(c.oid) END
            FROM pg_catalog.pg_class c WHERE c.oid = %s""", (oid,))[0]
        columns = self._fetch("""SELECT a.attname, pg_catalog.format_type(a.atttypid, a.atttypmod), a.attnotnull,
                s.n_distinct, s.null_frac, s.correlation
            FROM pg_catalog.pg_attribute a
            JOIN pg_catalog.pg_class c ON c.oid = a.attrelid
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            LEFT JOIN pg_catalog.pg_stats s ON s.schemaname = n.nspname AND s.tablename = c.relname
                AND s.attname = a.attname AND s.inherited = (c.relkind = 'p')
            WHERE a.attrelid = %s AND a.attnum > 0 AND NOT a.attisdropped ORDER BY a.attnum""", (oid,))
        # An index that is unique, backs a constraint or belongs to a partitioned index cannot simply be replaced.
        indexes = self._fetch(INDEX_DETAILS, (oid,))
        constraints = self._fetch("""SELECT pg_catalog.pg_get_constraintdef(k.oid)
            FROM pg_catalog.pg_constraint k WHERE k.conrelid = %s ORDER BY 1""", (oid,))
        info = {'table': name, 'relation_schema': schema, 'relation_name': relation, 'kind': kind, 'estimated_rows': estimated, 'size_mb': size,
                'columns': [dict(zip(('name', 'type', 'not_null', 'n_distinct', 'null_fraction', 'correlation'), row))
                            for row in columns],
                **index_information(indexes),
                'constraints': [row[0] for row in constraints]}
        if view:
            info['view_definition'] = view
        return info

    def find_past_reports(self, folder):
        self._on_event('past_reports', None)
        try:
            self.past_reports = find_reports(folder, self.sql, lambda: self._cancelled)
        except OSError:
            self.past_reports = ()  # The folder has just disappeared; tuning works without it.
        self._on_event('past_reports_done', len(self.past_reports))

    def ai_started(self):
        self._on_event('ai_started', {'sql': len(self.sql.splitlines()), 'plan': len(self.baseline.plan.splitlines()),
                                      'tables': len(self.tables),
                                      'reports': None if self.past_reports is None else len(self.past_reports)})

    # -- tools -----------------------------------------------------------

    def explain(self, sql, step):
        """Estimated plan; the statement is not executed."""
        sql = self._check(sql)[0]
        result = self._estimate(sql)
        step.outcome = f'cost={result.cost:g}'
        return {'estimated_cost': result.cost, 'index_fit': index_fit(sql, self.tables),
                'plan': annotate_plan(sql, result.plan)}

    def analyze(self, sql, step):
        """Execute any part or variant once, to find where the time goes."""
        from psycopg.errors import QueryCanceled
        sql = self._check(sql)[0]
        if self._analyses >= self.limits.analyses:
            raise RejectedSQL('The analyze limit is reached. Use explain, or decide with what is known.')
        self._analyses += 1
        try:
            result = self._measure(sql, self.limits.statement_seconds)
        except QueryCanceled:
            result = self._estimate(sql)
            step.outcome = 'time_limit'
            return {'stopped_after_seconds': self.limits.statement_seconds, 'estimated_plan': annotate_plan(sql, result.plan)}
        step.outcome = f'{result.milliseconds:g} ms, {result.buffers} buffers'
        return {'milliseconds': result.milliseconds, 'buffers': result.buffers,
                'load_ranking': load_ranking(sql, result.plan), 'plan': annotate_plan(sql, result.plan)}

    def _marked(self, sql):
        """Add neutral change notes where the AI left them out; the SQL itself stays as submitted."""
        if not any(rule.id == 'mark_changes' for rule in self.rules):
            return sql
        marked = inline_single_change_comments(ensure_change_comments(self.sql, sql))
        try:
            inspect_select(marked)
        except RejectedSQL:
            return sql
        return marked

    def try_rewrite(self, sql, step, change=''):
        """Measure a complete replacement and compare its full result with the original."""
        from psycopg import Error
        from psycopg.errors import QueryCanceled
        if len(self.attempts) >= self.limits.candidates:
            raise RejectedSQL('The attempt limit is reached. Finish with the best attempt.')
        sql, shape = self._check(sql)
        sql = self._marked(sql)
        attempt = Attempt(len(self.attempts) + 1, sql, step.reason, str(change).strip()[:500],
                          warnings=rule_warnings(self.shape, shape, self.rules))
        self.attempts.append(attempt)
        step.attempt = attempt.number
        self._on_event('attempt', attempt)
        seconds = self.limits.statement_seconds
        if self.baseline.executed:
            # Much slower than the original is already a failure; do not load the server further.
            seconds = min(seconds, max(5., self.baseline.milliseconds / 1000 * 2))
        try:
            try:
                attempt.measurement = self._best_measurement(sql, seconds)
                attempt.comparison = self._compare(attempt)
                attempt.compared_rows = len(self._original.rows) if attempt.comparison == SAME else 0
            except QueryCanceled:
                attempt.measurement = self._estimate(sql)
                attempt.error = f'Stopped after {seconds:g} seconds.'
                attempt.comparison = UNVERIFIED
        except Error as error:
            attempt.error = str(error).strip()[:600]
        measured = attempt.measurement
        step.outcome = attempt.error or (
            f'{measured.milliseconds:g} ms, {measured.buffers} buffers, {attempt.comparison}')
        self._on_event('attempt_done', attempt)
        result = {'attempt': attempt.number, 'result_check': attempt.comparison,
                  'compared_rows': attempt.compared_rows, 'rule_warnings': attempt.warnings,
                  'original': {'milliseconds': self.baseline.milliseconds, 'buffers': self.baseline.buffers,
                               'estimated_cost': self.baseline.cost}}
        if measured is not None:
            result.update(milliseconds=measured.milliseconds, buffers=measured.buffers,
                          estimated_cost=measured.cost, load_ranking=load_ranking(sql, measured.plan),
                          index_fit=index_fit(sql, self.tables), plan=annotate_plan(sql, measured.plan))
        if attempt.compared_result is not None and attempt.compared_result.truncated:
            result['only_first_rows_compared'] = True
        if attempt.comparison.startswith('different') and attempt.compared_result is not None:
            result['difference'] = _difference_hint(attempt.compared_result)
        if attempt.error:
            result['error'] = attempt.error
        return result

    def table_details(self, tables, step):
        """What the first message left out of the tables; already read, so no database access."""
        names = [str(name)[:200] for name in tables][:50] if isinstance(tables, list) else [str(tables)[:200]]
        step.outcome = ', '.join(names)
        return table_details(self.tables, names)

    def past_tuning(self, file, step):
        """One earlier report from the list in the first message; no database access."""
        item = next((item for item in self.past_reports or () if item.name == str(file).strip()), None)
        if item is None:
            raise RejectedSQL('Unknown file. Use a file name exactly as listed in past_tunings.')
        step.outcome = item.name
        return report_details(item)

    def read_lines(self, text_id, from_line, to_line, step):
        """A part of a long result measured before; nothing is executed again."""
        number, first, last = int(text_id), int(from_line), int(to_line)
        if not 1 <= number <= len(self._texts):
            raise RejectedSQL('Unknown text_id.')
        text = self._texts[number - 1]
        lines, shown = line_range(text, first, last)
        total = len(text.splitlines())
        step.outcome = f'{max(first, 1)}–{shown} / {total}'
        return {'text_id': number, 'total_lines': total, 'next_line': shown + 1 if shown < min(last, total) else None,
                'lines': lines}

    def answer(self, name, arguments):
        """call() as text that every CLI shows completely; read_lines gives what did not fit."""
        result = self.call(name, arguments)
        text = result_text(result)
        if size(text) <= RESULT_LIMIT:
            return text
        key = next((key for key in ('plan', 'estimated_plan') if key in result), None)
        if key is not None:
            plan = result.pop(key)
            self._texts.append(plan)
            result.update(text_id=len(self._texts), total_lines=len(plan.splitlines()),
                          note='The plan is too long for one answer. Use read_lines for the lines you need.')
            result['plan_outline'] = plan_outline(self.sql, plan, RESULT_LIMIT - size(result_text(result)) - 500)
            text = result_text(result)
            if size(text) <= RESULT_LIMIT:
                return text
        self._texts.append(text)
        lines, shown = line_range(text, 1, len(text.splitlines()))
        return result_text({'text_id': len(self._texts), 'total_lines': len(text.splitlines()), 'next_line': shown + 1,
                            'note': 'The result is too long for one answer. Continue with read_lines.', 'lines': lines})

    def call(self, name, arguments):
        """Entry point for the AI. Nothing runs until the reason for it is on record."""
        if name not in TOOLS:
            raise RejectedSQL('Unknown tool.')
        arguments = dict(arguments)
        reason = str(arguments.pop('reason', '')).strip()[:2000]
        if len(reason) < MINIMUM_REASON:
            raise RejectedSQL('Nothing was executed. First state in "reason" what you concluded so far '
                              'and why this is the right next action.')
        with self._lock:  # One connection: parallel calls would also distort measurements.
            if self._closed_to_ai:
                raise RejectedSQL('The tuning session has ended.')
            step = Step(name, reason, str(arguments.get('sql', '')), plan=str(arguments.pop('plan', '')).strip()[:3000])
            self.steps.append(step)
            self._on_event('step', step)
            try:
                return getattr(self, name)(step=step, **arguments)
            except Exception as error:
                step.outcome = step.outcome or 'rejected: ' + str(error).strip()[:300]
                raise
            finally:
                self._on_event('step_done', step)

    # -- outcome ---------------------------------------------------------

    def _improves(self, attempt):
        before, after = self.baseline, attempt.measurement
        if not before.executed:
            # The original exceeded the limit: finishing within it is an improvement in itself.
            return after.executed or after.cost < before.cost * .9
        return after.executed and (after.milliseconds < before.milliseconds * .9 or
            after.buffers < before.buffers * .9 and after.milliseconds <= before.milliseconds * 1.05)

    def best(self, recommended=None):
        """Fastest attempt that clearly beats the original; verified ones always come first.

        The AI's own choice wins only when it is about as fast: it can then favor
        the smaller change, but never a less verified or clearly slower SQL.
        """
        def rank(item):
            measured = item.measurement
            return (not item.verified, bool(item.warnings), not measured.executed)

        def speed(item):
            return item.measurement.milliseconds if item.measurement.executed else item.measurement.cost
        choices = [item for item in self.attempts if item.measurement is not None
                   and item.comparison in (SAME, UNVERIFIED) and self._improves(item)]
        fastest = min(choices, key=lambda item: (*rank(item), speed(item)), default=None)
        for item in choices:
            if (item.number == recommended and rank(item) <= rank(fastest)
                    and speed(item) <= speed(fastest) * 1.15 + 1):
                return item
        return fastest

    def confirm_best(self, recommended=None):
        """Compare the chosen SQL with the original once more, in one snapshot, before offering it."""
        while (chosen := self.best(recommended)) is not None and chosen.verified:
            if self._confirm(chosen):
                break
        self._on_event('final_check_done', chosen)
        return chosen

    def index_candidate(self, recommended):
        """The AI's choice when it is not faster by itself, but may let a proposed index work."""
        return next((item for item in self.attempts if item.number == recommended and item.verified
                     and self.baseline.executed
                     and item.measurement.milliseconds <= self.baseline.milliseconds * 1.2), None)

    def confirm_candidate(self, attempt):
        confirmed = self._confirm(attempt)
        self._on_event('final_check_done', attempt if confirmed else None)
        return confirmed

    def _confirm(self, chosen):
        from psycopg import Error
        self._on_event('final_check', chosen)
        try:
            chosen.comparison = self._compare_now(chosen)
            chosen.compared_rows = len(self._original.rows)
        except Error:
            chosen.compared_result = None
            chosen.comparison = UNVERIFIED
        if chosen.verified:
            self._find_weak_evidence()
        return chosen.verified


def _schema(description, **properties):
    required = list(properties)
    return {'description': description, 'inputSchema': {
        'type': 'object', 'properties': properties, 'required': required, 'additionalProperties': False}}


_REASON = {'type': 'string', 'description': 'Written before acting and kept in the tuning report: what the evidence so '
                                            'far shows, and why this action follows from it.'}
_PLAN = {'type': 'string', 'description': 'Shown to the user at once. With your first action: your tuning plan as a short '
                                          'numbered list, one step per line. Later: the revised plan if it changed, '
                                          'otherwise an empty string.'}
TOOLS = {
    'explain': _schema('Estimated plan of one SELECT without executing it. Cheap; not counted.',
                       reason=_REASON, plan=_PLAN, sql={'type': 'string'}),
    'analyze': _schema('Execute one SELECT once with EXPLAIN (ANALYZE, BUFFERS). Use it on fragments or ideas '
                       'to find where the time goes. Counted against a limit.', reason=_REASON, plan=_PLAN, sql={'type': 'string'}),
    'try_rewrite': _schema('Submit a COMPLETE replacement of the original SQL. It is measured and its full result is '
                           'compared with the original.', reason=_REASON, plan=_PLAN,
                           change={'type': 'string', 'description': 'What was changed in the SQL, in one sentence.'},
                           sql={'type': 'string'}),
    'table_details': _schema('All columns with types and statistics, and view definitions, of tables of the original SQL. '
                             'Ask for every table you need in one call.', reason=_REASON,
                             tables={'type': 'array', 'items': {'type': 'string'}}),
    'read_lines': _schema('Lines of a long result that was only shown in part. Nothing is executed again.', reason=_REASON,
                          text_id={'type': 'integer'}, from_line={'type': 'integer'}, to_line={'type': 'integer'}),
    'past_tuning': _schema('Before and after SQL, bottleneck and improvements of one earlier tuning listed in past_tunings. '
                           'Nothing is executed.', reason=_REASON, file={'type': 'string'}),
}
