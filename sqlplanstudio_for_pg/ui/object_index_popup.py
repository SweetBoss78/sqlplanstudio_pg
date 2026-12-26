"""Small interactive index list anchored to an editor context-menu position."""
from PyQt6.QtCore import QEvent, Qt, pyqtSignal
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QTextBrowser, QVBoxLayout

from common.ui_fonts import apply_code_font, set_font_role
from common.ui_theme import themed_style
from .i18n import tr
from .code_tooltip import code_tooltip_html
from .plan_index_tooltips import access_columns_for, index_is_used
from ..services.index_key_display import unused_key_spans


class ObjectIndexPopup(QDialog):
    analysis_requested = pyqtSignal()

    def __init__(self, info, parent=None, *, used_indexes=(), index_access=None):
        super().__init__(parent, Qt.WindowType.Popup)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(tr('object_indexes.view'))
        self.resize(660, 330)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)
        title = QLabel(info.table_name)
        self._drag_header = title
        self._drag_offset = None
        title.setCursor(Qt.CursorShape.SizeAllCursor)
        title.setToolTip(tr('object_indexes.drag'))
        title.installEventFilter(self)
        title.setTextFormat(Qt.TextFormat.PlainText)
        set_font_role(title, 'header')
        header = QHBoxLayout()
        header.addWidget(title)
        header.addSpacing(8)
        analysis = QPushButton(tr('stat_usage.title'))
        analysis.setAutoDefault(False)
        analysis.setFlat(True)
        analysis.setProperty('textAction', True)
        font = analysis.font()
        font.setUnderline(True)
        analysis.setFont(font)
        themed_style(analysis, 'QPushButton {background:transparent;color:@accent@;border:none;padding:0 2px;}'
            'QPushButton:hover {color:@text@;}'
            'QPushButton:focus {color:@text@;}')
        analysis.clicked.connect(self._open_analysis)
        header.addWidget(analysis)
        header.addStretch()
        layout.addLayout(header)
        listing = QTextBrowser()
        listing.setOpenLinks(False)
        listing.setLineWrapMode(QTextBrowser.LineWrapMode.NoWrap)
        listing.setFrameShape(QFrame.Shape.NoFrame)
        apply_code_font(listing)
        parts = []
        highlighted = []
        dimmed = []
        char_offset = 0
        line_count = 0
        for section in info.sections:
            if section.title != 'Index':
                continue
            for row in section.rows:
                values = dict(zip(section.headers, row))
                definition = values.get('Definition') or values.get('Index', row[0])
                definition = str(definition).strip()
                parts.append(definition)
                count = len(definition.split('\n'))
                if index_is_used(str(values.get('Index', row[0])), used_indexes, schema=info.selected.schema):
                    highlighted.extend(range(line_count, line_count + count))
                    columns = access_columns_for(str(values.get('Index', row[0])), index_access or {},
                                                 schema=info.selected.schema)
                    dimmed.extend((char_offset + start, char_offset + end)
                                  for start, end in unused_key_spans(definition, columns))
                line_count += count
                char_offset += len(definition) + 1
        text = '\n'.join(parts) or tr('object_indexes.empty')
        listing.setHtml(code_tooltip_html(text, highlight_lines=highlighted, dim_spans=dimmed))
        self._content_width = max(360, title.sizeHint().width() + analysis.sizeHint().width() + 50,
            max((listing.fontMetrics().horizontalAdvance(line) for line in text.splitlines()), default=0) + 60)
        self._content_height = max(120, int(listing.document().size().height()) + 60)
        layout.addWidget(listing, 1)
        themed_style(self, 'QDialog {background:@header@;color:@text@;border:1px solid @border@;}'
            'QTextBrowser {background:@header@;color:@text@;border:none;}')

    def eventFilter(self, watched, event):
        if watched is self._drag_header:
            if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                return True
            if event.type() == QEvent.Type.MouseMove and self._drag_offset is not None:
                if event.buttons() & Qt.MouseButton.LeftButton:
                    self.move(event.globalPosition().toPoint() - self._drag_offset)
                    return True
                self._drag_offset = None
            if event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
                self._drag_offset = None
                return True
        return super().eventFilter(watched, event)

    def _open_analysis(self):
        self.close()
        self.analysis_requested.emit()

    def show_near(self, position):
        screen = QGuiApplication.screenAt(position) or QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            self.resize(min(self._content_width, area.width()),
                        min(self._content_height, 460, area.height()))
            self.move(max(area.left(), min(position.x(), area.right() - self.width() + 1)),
                      max(area.top(), min(position.y(), area.bottom() - self.height() + 1)))
        else:
            self.move(position)
        self.show()
