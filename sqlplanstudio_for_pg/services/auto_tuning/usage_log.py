"""One line per tuning run with its token usage, for comparing runs. No SQL and no connection data."""

import csv
from datetime import datetime

from ... import paths


COLUMNS = ('finished_at', 'model', 'input_tokens', 'cached_input_tokens', 'output_tokens', 'reasoning_tokens',
           'ai_steps', 'rewrites', 'buffers_before', 'buffers_after', 'seconds', 'ai_error')


def usage_path():
    return paths.LOG_DIRECTORY / 'ai_token_usage.csv'


def append_usage(model, outcome, seconds):
    """Unknown values stay empty; a run without reported usage is still listed."""
    usage, best, path = outcome.usage, outcome.best, usage_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8-sig' if not path.exists() else 'utf-8', newline='') as file:
        writer = csv.writer(file)
        if not file.tell():
            writer.writerow(COLUMNS)
        writer.writerow((
            datetime.now().strftime('%Y-%m-%d %H:%M:%S'), model,
            *((usage.input, usage.cached, usage.output, usage.reasoning) if usage else (None,) * 4),
            len(outcome.steps), len(outcome.attempts), outcome.baseline.buffers,
            best.measurement.buffers if best is not None and best.measurement is not None else None,
            round(seconds), outcome.ai_error))
