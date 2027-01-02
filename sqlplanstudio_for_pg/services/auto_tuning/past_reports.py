"""Earlier tuning reports as examples for the AI: a short list first, one report in full only on request."""

from dataclasses import dataclass
from pathlib import Path

from common.i18n import msg

from ..report_improvements import IMPROVEMENT_SECTIONS, NO_IMPROVEMENT
from ..report_load import LoadedReport, ReportLoadError, load_report
from ..sql_tables import SQLTableError, extract_sql_tables


# Older files are not even opened, so a folder that keeps growing does not slow the start.
NEWEST_FILES = 300
MAXIMUM_BYTES = 5_000_000
LISTED = 30
TEXT_LENGTH = 200


@dataclass(frozen=True, slots=True)
class PastReport:
    name: str
    report: LoadedReport
    verified: bool
    same_sql: bool
    shared_tables: tuple[str, ...]


def report_files(folder: Path):
    """The newest reports directly in the folder; raises OSError when it cannot be read."""
    files = []
    for path in folder.iterdir():
        if path.suffix.lower() in ('.html', '.htm', '.md') and path.is_file():
            status = path.stat()
            if status.st_size <= MAXIMUM_BYTES:
                files.append((status.st_mtime, path))
    return [path for _time, path in sorted(files, reverse=True)[:NEWEST_FILES]]


def _tables(sql):
    try:
        return {name.rsplit('.', 1)[-1].strip('"').lower() for name in extract_sql_tables(sql)}
    except SQLTableError:
        return set()  # For example an unfilled bind parameter.


def _plain(sql):
    return ' '.join(sql.strip().rstrip(';').split())


def find_reports(folder: Path, sql, stopped=lambda: False):
    """The most useful reports: the same SQL, then shared tables, then the newest.

    Of several reports about one SQL only the fastest stays, those with a confirmed result first.
    """
    tables, text, found = _tables(sql), _plain(sql), {}
    for path in report_files(folder):
        if stopped():
            break
        try:
            report = load_report(path)
        except (ReportLoadError, OSError, ValueError, RecursionError):
            continue  # Another kind of file.
        before = _plain(report.before_sql)
        if not report.after_sql.strip() or before == _plain(report.after_sql) or not _texts(report.causes):
            continue  # Nothing to learn from, or no cause to recognize it by.
        item = PastReport(path.name, report, _verified(report), before == text,
                          tuple(sorted(tables & _tables(report.before_sql))))
        if before not in found or _rank(item) < _rank(found[before]):
            found[before] = item
    # Stable: newest first among equals.
    return tuple(sorted(found.values(), key=lambda item: (not item.same_sql, -len(item.shared_tables)))[:LISTED])


def _verified(report):
    """The report says that both results were compared and are equal."""
    texts = [text for text, _indent in report.result_check or report.ai_tuning]
    return any(msg('결과가 같습니다.') in text or msg('결과 같음') in text for text in texts)


def _measured(plan):
    from .session import parse_measurement
    return parse_measurement(plan)


def _rank(item):
    milliseconds = _measured(item.report.after_plan).milliseconds
    return not item.verified, float('inf') if milliseconds is None else milliseconds


def _figures(plan):
    measured = _measured(plan)
    return None if measured.milliseconds is None else f'{measured.milliseconds:g} ms, {measured.buffers} buffers'


def _texts(entries):
    return [text for text, _indent in entries if text != NO_IMPROVEMENT and text not in IMPROVEMENT_SECTIONS]


def _short(texts):
    text = ' / '.join(texts)
    return text if len(text) <= TEXT_LENGTH else text[:TEXT_LENGTH].rstrip() + '…'


def _facts(item):
    report = item.report
    return {'same_sql': item.same_sql or None, 'shared_tables': list(item.shared_tables),
            'before': _figures(report.before_plan), 'after': _figures(report.after_plan),
            'result_check': 'same' if item.verified else report.result_check[0][0] if report.result_check else 'not recorded'}


def _kept(values):
    return {key: value for key, value in values.items() if value not in (None, [], '')}


def report_list(reports):
    """What the first message says about them: enough to recognize a similar cause."""
    return [{'file': item.name, 'cause': _short(_texts(item.report.causes))} for item in reports]


def report_details(item):
    report = item.report
    return _kept({**_facts(item), 'bottleneck': _texts(report.causes), 'improvements': _texts(report.improvements),
                  'before_sql': report.before_sql, 'after_sql': report.after_sql})
