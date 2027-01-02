"""Date-based viewer for local Markdown SQL execution history."""

from datetime import datetime
import re

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (QDateEdit, QDialog, QHBoxLayout, QLabel, QListWidget,
                            QPlainTextEdit, QPushButton, QSplitter, QVBoxLayout)

from common.ui_fonts import apply_code_font
from ..services.execution_log import LOG_DIRECTORY
from ..services.execution_history import split_entries
from .i18n import tr, action as ui_action
from .icons import DialogFooter


def _split_entries(text):
    """Split only real entry headings, excluding headings inside SQL fences."""
    entries = list(split_entries(text.splitlines(keepends=True)))
    return entries or ([('Markdown', text)] if text.strip() else [])


class ExecutionHistoryDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr('history.title'))
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.resize(1100, 750)
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        controls.addWidget(QLabel(tr('history.date')))
        self.date = QDateEdit(QDate.currentDate())
        self.date.setCalendarPopup(True)
        self.date.setDisplayFormat('yyyy-MM-dd')
        days = sorted(p.stem for p in LOG_DIRECTORY.glob('*.md') if re.fullmatch(r'\d{8}', p.stem))
        if days:
            try:
                day = datetime.strptime(days[-1], '%Y%m%d').date()
                self.date.setDate(QDate(day.year, day.month, day.day))
            except ValueError:
                pass
        controls.addWidget(self.date)
        load = QPushButton(tr('history.load'))
        load.clicked.connect(self._load)
        controls.addWidget(load)
        controls.addStretch()
        layout.addLayout(controls)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.entries = QListWidget()
        self.entries.setMinimumWidth(240)
        self.entries.currentRowChanged.connect(self._select)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        apply_code_font(self.text)
        splitter.addWidget(self.entries)
        splitter.addWidget(self.text)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([300, 800])
        layout.addWidget(splitter, 1)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        footer = DialogFooter()
        footer.add_left_widget(self.status, stretch=1)
        footer.add_button(ui_action('action.close'), self.close)
        layout.addWidget(footer)
        self._records = []
        self._load()

    def _load(self):
        self._records = []
        self.entries.clear()
        self.text.clear()
        path = LOG_DIRECTORY / (self.date.date().toString('yyyyMMdd') + '.md')
        try:
            text = path.read_text(encoding='utf-8')
        except FileNotFoundError:
            self.status.setText(tr('history.empty') + '\n' + str(path))
            return
        except (OSError, UnicodeError):
            self.status.setText(tr('history.read_error') + '\n' + str(path))
            return
        self._records = _split_entries(text)
        self.entries.addItems([title for title, _ in self._records])
        self.status.setText(tr('history.count', count=len(self._records)) + '\n' + str(path))
        if self._records:
            self.entries.setCurrentRow(0)

    def _select(self, row):
        self.text.setPlainText(self._records[row][1] if 0 <= row < len(self._records) else '')
