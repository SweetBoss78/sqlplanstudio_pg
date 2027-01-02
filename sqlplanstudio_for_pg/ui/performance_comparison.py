"""Compact Before/After performance summary for the main toolbar."""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from common.i18n import MessageCatalog
from common.ui_fonts import set_font_role
from common.ui_theme import themed_style
from .i18n import tr
from ..services.performance_comparison import read_metrics, reduction_percent


_english = MessageCatalog(Path(__file__).resolve().parents[1] / 'resources/locales', 'en').text


class PerformanceSummary(QWidget):
    """Non-interactive Before/After metrics for the SQL panel header."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.labels = {}
        for before in (True, False):
            if not before:
                arrow = QLabel('→')
                set_font_role(arrow, 'header')
                layout.addWidget(arrow)
            label = QLabel()
            label.setTextFormat(Qt.TextFormat.PlainText)
            set_font_role(label, 'header')
            tone = 'before' if before else 'after'
            themed_style(label, f'color: @{tone}_fg@; background: @{tone}_bg@; border: none; border-radius: 3px; padding: 4px 7px;')
            self.labels[before] = label
            layout.addWidget(label)
        self.set_metrics({True: ('', ''), False: ('', '')})

    def set_metrics(self, summaries):
        metrics = {before: read_metrics(summaries[before]) for before in (True, False)}
        details = []
        for before, values in metrics.items():
            time = '—' if values.time is None else f'{values.time:.3f}'
            buffers = '—' if values.buffers is None else f'{values.buffers:,}'
            caption = tr('label.before' if before else 'label.after')
            self.labels[before].setText(f'{caption} Time(Sec): {time} · Buff: {buffers}')
            details.append(f'{caption}\nTime(Sec): {time}\nBuffers: {buffers}\n{values.buffer_detail}')
        changes = []
        for title, before, after in (
            ('Time', metrics[True].time, metrics[False].time),
            ('Buffers', metrics[True].buffers, metrics[False].buffers),
        ):
            percent = reduction_percent(before, after)
            direction = '↓' if percent is not None and percent > 0 else '↑' if percent is not None and percent < 0 else '='
            changes.append(title + ': —' if percent is None else f'{title} {direction} {abs(percent):.1f}%')
        self.setToolTip('\n\n'.join(details + ['Reduction\n' + '\n'.join(changes), _english('performance.formula')]))


