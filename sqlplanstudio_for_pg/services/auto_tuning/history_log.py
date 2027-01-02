"""Add the original and the chosen SQL of an AI tuning to the SQL history."""

from datetime import timedelta

from ..execution_log import append_execution_log
from .session import EXPLAIN


ORIGINAL, FINAL = 'Original', 'Final'


def append_history(profile, sql, measurement, role):
    """Only a real execution belongs in the history; a failed write must not stop the tuning."""
    if measurement is None or not measurement.executed or measurement.started_at is None:
        return
    seconds = measurement.milliseconds / 1000
    try:
        append_execution_log(
            started_at=measurement.started_at, finished_at=measurement.started_at + timedelta(seconds=seconds),
            profile=profile, operation='Analyze', sql=EXPLAIN + sql, elapsed=seconds, plan=measurement.plan,
            ai_tuning=role)
    except (OSError, UnicodeError):
        pass
