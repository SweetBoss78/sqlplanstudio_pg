"""Bounded native overview rendering for plain-text editors."""
import math
import re

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import QWidget
from common.ui_theme import on_theme_changed, theme_color

from .i18n import tr


class EditorMinimap(QWidget):
    WIDTH = 88
    ROW_HEIGHT = 5.
    STROKE_HEIGHT = 2.

    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self._image = None
        self._building = None
        self._drag_offset = None
        self._word_match_lines = ()
        self._word_match_rows = None
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tr('editor.minimap.hint'))
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(120)
        self._debounce.timeout.connect(self._begin)
        self._chunks = QTimer(self)
        self._chunks.setInterval(0)
        self._chunks.timeout.connect(self._build_chunk)
        editor.document().contentsChange.connect(self._contents_changed)
        editor.updateRequest.connect(lambda _rect, _dy:self.update())
        editor.verticalScrollBar().valueChanged.connect(self.update)
        editor.cursorPositionChanged.connect(self.update)
        editor.selectionChanged.connect(self.update)
        self._refresh_theme()
        on_theme_changed(self,self._refresh_theme)

    def _refresh_theme(self):
        self._background=QColor(theme_color('header'))
        self._ink=QColor(theme_color('secondary'))
        self._viewport_color=QColor(theme_color('secondary'))
        self._accent=QColor(theme_color('accent'))
        self._border=QColor(theme_color('border'))
        self._match_color=QColor(theme_color('minimap_match'))
        self._match_height = 3 if self._background.lightnessF() > .7 else 2
        self._word_match_rows = None
        # Discard the previous palette's cached strokes before rebuilding.
        self._image=None
        self.invalidate()

    def _contents_changed(self, _position, removed, added):
        if removed or added:
            self.invalidate()

    def invalidate(self, *_):
        self._chunks.stop()
        self._building = None
        self._debounce.stop()
        if self.isHidden():
            return
        self._debounce.start()
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self.invalidate()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._debounce.stop()
        self._chunks.stop()
        self._building = None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._word_match_rows = None
        self.invalidate()

    def set_word_match_lines(self, lines):
        value = tuple(sorted(set(lines)))
        if value != self._word_match_lines:
            self._word_match_lines = value
            self._word_match_rows = None
            self.update()

    def _begin(self):
        if self.width() <= 0 or self.height() <= 0:
            return
        # Bound both pixel memory and text samples even for very large plans.
        height = min(self.height(), 4096)
        self._building = QImage(self.width(), height, QImage.Format.Format_ARGB32_Premultiplied)
        self._building.fill(self._background)
        self._count = max(1,self.editor.blockCount())
        self._step = min(self.ROW_HEIGHT,height/self._count)
        self._stride = max(1,math.ceil(self._count/max(1,height*2)))
        self._line = 0
        self._revision = self.editor.document().revision()
        self._phase = 'measure'
        self._max_columns = 80
        self._chunks.start()

    def _build_chunk(self):
        if self._building is None:
            self._chunks.stop()
            return
        document = self.editor.document()
        if document.revision() != self._revision:
            self.invalidate()
            return
        if self._phase == 'measure':
            for _ in range(48):
                if self._line >= self._count:
                    break
                text = document.findBlockByNumber(self._line).text().expandtabs(4).rstrip()
                self._max_columns = max(self._max_columns,len(text))
                self._line += self._stride
            if self._line >= self._count:
                self._phase = 'paint'
                self._line = 0
            return
        painter = QPainter(self._building)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._ink)
        column_width = max(1,self.width()-6)/self._max_columns
        stroke_height = max(1., min(self.STROKE_HEIGHT, self._step * .65))
        # A small batch yields back to the event loop instead of copying the document.
        for _ in range(48):
            if self._line >= self._count:
                break
            block = document.findBlockByNumber(self._line)
            text = block.text().expandtabs(4).rstrip()
            y = round(self._line*self._step)
            # One muted stroke per occupied pixel range, never glyphs or keywords.
            # Fit the longest displayed line, including indentation, into the map.
            left = right = None
            for run in re.finditer(r'\S+',text):
                start = 3+math.floor(run.start()*column_width)
                end = min(self.width()-3,3+math.ceil(run.end()*column_width))
                if left is not None and start > right:
                    painter.drawRect(QRectF(left,y,max(1,right-left),stroke_height))
                    left = None
                if left is None:
                    left,right = start,end
                else:
                    right = max(right,end)
            if left is not None:
                painter.drawRect(QRectF(left,y,max(1,right-left),stroke_height))
            self._line += self._stride
        painter.end()
        if self._line >= self._count:
            self._chunks.stop()
            self._image = self._building
            self._building = None
            self.update()

    def _visible_range(self):
        first = self.editor.firstVisibleBlock().blockNumber()
        last = self.editor.cursorForPosition(QPoint(0,max(0,self.editor.viewport().height()-1))).blockNumber()
        return max(0,first),max(first,last)

    def _scale(self):
        return min(self.ROW_HEIGHT, min(self.height(),4096)/max(1,self.editor.blockCount()))

    def _thumb(self):
        first,last = self._visible_range()
        scale = self._scale()
        return QRectF(1,first*scale,max(1,self.width()-2),max(4,(last-first+1)*scale))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(event.rect(),self._background)
        if self._image is not None and self.editor.document().characterCount() > 1:
            painter.drawImage(0,0,self._image)
        fill = QColor(self._accent)
        fill.setAlpha(35)
        painter.setBrush(fill)
        painter.setPen(QPen(self._viewport_color,1))
        painter.drawRect(self._thumb())
        cursor = self.editor.textCursor()
        scale = self._scale()
        first = self.editor.document().findBlock(cursor.selectionStart()).blockNumber()
        last_position = max(cursor.selectionStart(), cursor.selectionEnd() - 1)
        last = self.editor.document().findBlock(last_position).blockNumber()
        center = (first + last) * scale / 2 + min(self.STROKE_HEIGHT, scale) / 2
        height = max(6., (last - first + 1) * scale)
        selected = QRectF(2, max(1., min(center - height / 2, self.height() - height - 1)),
                          max(1, self.width() - 4), min(height, max(1, self.height() - 2)))
        selection_fill = QColor(self._accent)
        selection_fill.setAlpha(95)
        painter.setBrush(selection_fill)
        painter.setPen(QPen(self._accent, 2))
        painter.drawRect(selected)
        painter.fillRect(QRectF(selected.left(), selected.top(), 4, selected.height()), self._accent)
        if self._word_match_rows is None:
            # Cache pixel positions: repeated cursor/scroll paints never scan
            # the document or re-project every text occurrence.
            self._word_match_rows = sorted({min(max(0, self.height() - self._match_height), round(line * scale))
                                            for line in self._word_match_lines})
        marker = QColor(self._match_color)
        marker.setAlpha(255)
        for y in self._word_match_rows:
            painter.fillRect(QRectF(3, y, max(1, self.width() - 6), self._match_height), marker)
        painter.setPen(self._border)
        painter.drawLine(0,0,0,self.height())

    def _navigate(self, y):
        scale = max(.000001,self._scale())
        first,last = self._visible_range()
        offset = self._drag_offset if self._drag_offset is not None else (last-first+1)*scale/2
        target = round((y-offset)/scale)
        bar = self.editor.verticalScrollBar()
        bar.setValue(max(bar.minimum(),min(bar.maximum(),target)))
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            thumb = self._thumb()
            self._drag_offset = event.position().y()-thumb.top() if thumb.contains(event.position()) else None
            self._navigate(event.position().y())
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._navigate(event.position().y())
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_offset = None
        event.accept()

    def wheelEvent(self, event):
        bar = self.editor.verticalScrollBar()
        delta = event.pixelDelta().y()/max(1,self.editor.fontMetrics().height()) if not event.pixelDelta().isNull() else event.angleDelta().y()/120*3
        bar.setValue(round(bar.value()-delta))
        event.accept()
