"""A compact collapsible section in the continuous report editor."""

from math import ceil

from PySide6.QtCore import Qt,Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QToolButton, QVBoxLayout, QWidget
from common.ui_panels import PANEL_HEADER_HEIGHT
from common.ui_theme import themed_style


def fit_height(editor, minimum, maximum):
    """Make a rich text editor as tall as its content, within limits."""
    def fit(*_):
        margins = editor.contentsMargins()
        content = editor.document().documentLayout().documentSize().height()
        editor.setFixedHeight(max(minimum, min(maximum, ceil(content) + margins.top() + margins.bottom() + 8)))
    editor.document().documentLayout().documentSizeChanged.connect(fit)
    fit()


class ReportSectionShortcut(QToolButton):
    double_clicked=Signal()

    def __init__(self,text,tooltip,parent=None):
        super().__init__(parent)
        self.setText(text)
        self.setToolTip(tooltip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        themed_style(self,'QToolButton {background:transparent;color:@text@;border:none;'
            'border-bottom:2px solid transparent;padding:4px 8px 2px 8px;font-weight:600;} '
            'QToolButton:hover {background:@hover@;color:@accent@;} '
            'QToolButton[current="true"] {color:@accent@;border-bottom-color:@accent@;}')

    def set_current(self,current):
        if self.property('current')!=current:
            self.setProperty('current',current)
            self.style().unpolish(self)
            self.style().polish(self)

    def mouseDoubleClickEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            event.accept()
            self.double_clicked.emit()
        else:
            super().mouseDoubleClickEvent(event)


class ReportSection(QWidget):
    def __init__(self, title, body, parent=None):
        super().__init__(parent)
        self.setObjectName('reportSectionBox')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        themed_style(self, 'QWidget#reportSectionBox { background: @panel@; '
                     'border: 1px solid @button_border@; border-radius: 0; }')
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.setSpacing(0)
        header = QWidget()
        header.setProperty('editorHeader', True)
        header.setFixedHeight(PANEL_HEADER_HEIGHT)
        self.header_actions = QHBoxLayout(header)
        self.header_actions.setContentsMargins(10, 4, 10, 4)
        self.header_actions.setSpacing(8)
        self.toggle = QToolButton()
        self.toggle.setText(title)
        self.toggle.setProperty('sectionTitle', True)
        self.toggle.setCheckable(True)
        self.toggle.setChecked(True)
        self.toggle.setArrowType(Qt.ArrowType.DownArrow)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self.toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        themed_style(self.toggle, 'QToolButton { background: transparent; color: @text@; '
                     'border: none; padding: 2px 0; font-weight: 700; text-align: left; } '
                     'QToolButton:hover { color: @accent@; }')
        self.header_actions.addWidget(self.toggle, 0, Qt.AlignmentFlag.AlignLeft)
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        themed_style(self.summary,'color:@secondary@;border:none;background:transparent;')
        self.summary.hide()
        self.header_actions.addWidget(self.summary)
        self.header_actions.addStretch(1)
        self.body = QWidget()
        self.body.setObjectName('reportSectionBody')
        self.body.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        themed_style(self.body, 'QWidget#reportSectionBody { background: @alternate@; border: none; }')
        content = QVBoxLayout(self.body)
        content.setContentsMargins(16, 12, 12, 12)
        content.setSpacing(0)
        content.addWidget(body)
        layout.addWidget(header)
        layout.addWidget(self.body)
        self.toggle.toggled.connect(self._toggle)

    def _toggle(self, expanded):
        self.body.setVisible(expanded)
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)

    def set_title(self, title):
        self.toggle.setText(title)

    def expand(self):
        self.toggle.setChecked(True)

    def set_summary(self,text):
        self.summary.setText(text)
        self.summary.setVisible(bool(text))
