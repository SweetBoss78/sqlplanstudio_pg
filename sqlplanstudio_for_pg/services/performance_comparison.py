"""Read saved snapshot summaries and calculate reduction from the baseline."""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation


@dataclass(frozen=True)
class PerformanceMetrics:
    time: Decimal | None
    buffers: int | None
    buffer_detail: str


def read_metrics(summary):
    time, buffers = summary
    try:
        seconds = Decimal(time.removesuffix(' Sec').strip())
        if not seconds.is_finite() or seconds < 0:
            seconds = None
    except InvalidOperation:
        seconds = None
    total, separator, detail = buffers.partition(' (')
    try:
        count = int(total.replace(',', '').strip())
        if count < 0:
            count = None
    except ValueError:
        count = None
    return PerformanceMetrics(seconds, count, '(' + detail if separator else '')


def reduction_percent(before, after):
    """Positive means less time/I/O; undefined when baseline is absent or zero."""
    if before is None or after is None or before <= 0:
        return None
    return (Decimal(before) - Decimal(after)) / Decimal(before) * 100
