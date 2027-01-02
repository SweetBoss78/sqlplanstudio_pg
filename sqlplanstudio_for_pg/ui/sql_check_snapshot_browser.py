"""Paint compact finding markers independently of the SQL table's layout."""

from collections import defaultdict

from PySide6.QtCore import QRectF, Qt, QUrl
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen, QTextCursor
from PySide6.QtWidgets import QTextBrowser

from common.ui_fonts import font_for_role
from common.ui_theme import theme_color


class CheckSnapshotBrowser(QTextBrowser):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._markers = {}
        self._number_positions = {}
        self._selected_marker = None
        self._hit_rects = []

    def set_findings(self, findings, selected):
        self._markers = defaultdict(list)
        for finding_id, finding in findings.items():
            if isinstance(finding.get('line'), int):
                self._markers[finding['line']].append(finding_id)
        self._selected_marker = selected
        self._number_positions = {}
        block = self.document().firstBlock()
        while block.isValid():
            fragment = block.begin()
            while not fragment.atEnd():
                text = fragment.fragment()
                if text.isValid():
                    for name in text.charFormat().anchorNames():
                        if name.startswith('checker-sql-number-'):
                            number = int(name.rsplit('-', 1)[1])
                            if number in self._markers:
                                self._number_positions[number] = text.position()
                fragment += 1
            block = block.next()
        self.viewport().update()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = font_for_role('line_numbers')
        painter.setFont(font)
        metrics = QFontMetricsF(font)
        self._hit_rects = []
        for number, position in self._number_positions.items():
            cursor = QTextCursor(self.document())
            cursor.setPosition(position)
            rect = self.cursorRect(cursor)
            if rect.bottom() < 0 or rect.top() > self.viewport().height():
                continue
            # HTML's gutter has six pixels of padding. Compact circles may
            # extend underneath the number, but never into the SQL column.
            right = rect.left() + metrics.horizontalAdvance(str(number))
            left = self.document().documentMargin() + 4 - self.horizontalScrollBar().value()
            painter.save()
            gutter = QRectF(left, rect.top(), max(0, right - left), rect.height())
            painter.setClipRect(gutter)
            painter.fillRect(gutter, QColor(theme_color('header')))
            size = max(4, min(10, rect.height() - 2))
            count = len(self._markers[number])
            step = min(size - 1, max(1, (right - left - size) / max(1, count - 1)))
            for index, finding_id in enumerate(self._markers[number]):
                circle = QRectF(left + index * step, rect.center().y() - size / 2, size, size)
                painter.setBrush(QColor(theme_color('checker_bullet')))
                painter.setPen(QPen(QColor(theme_color('checker_bullet_selected')), 2)
                               if finding_id == self._selected_marker else Qt.PenStyle.NoPen)
                painter.drawEllipse(circle.adjusted(1, 1, -1, -1))
                visible = circle.intersected(gutter)
                if not visible.isEmpty():
                    self._hit_rects.append((visible, finding_id))
            # Draw the line number last, above any circles extending beneath it.
            painter.setPen(QColor(theme_color('secondary')))
            painter.drawText(QRectF(rect.left(), rect.top(), metrics.horizontalAdvance(str(number)) + 2,
                                   rect.height()), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                             str(number))
            painter.restore()
        painter.end()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            for rect, finding_id in reversed(self._hit_rects):
                if rect.contains(event.position()):
                    self.anchorClicked.emit(QUrl(f'finding:{finding_id}'))
                    event.accept()
                    return
        super().mouseReleaseEvent(event)
