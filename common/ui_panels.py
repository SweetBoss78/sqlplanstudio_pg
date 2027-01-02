"""Shared dimensions and frames for panel headers."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QWidget
from .ui_theme import themed_style


PANEL_HEADER_HEIGHT = 44


def configure_result_body(widget, layout):
    """Use the same panel surface and content inset for result pages."""
    widget.setProperty('resultBody', True)
    widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    layout.setContentsMargins(8, 6, 8, 8)
    layout.setSpacing(6)
    themed_style(widget, 'QWidget[resultBody="true"] { background: @panel@; border: none; }')


def pill_label(text: str, parent: QWidget | None = None) -> QLabel:
    """Compact, theme-aware text tag that grows with the UI font."""
    label = QLabel(text, parent)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(False)
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    label.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
    themed_style(label, 'QLabel { background: @selection@; color: @accent@; '
                 'border: 1px solid @border@; border-radius: 12px; padding: 4px 10px; font-weight: 600; }')
    return label


def toolbar_group(*widgets: QWidget, spacing: int = 6) -> QWidget:
    """Keep related toolbar controls together without consuming spare space."""
    group = QWidget()
    group.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
    layout = QHBoxLayout(group)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(spacing)
    for widget in widgets:
        layout.addWidget(widget)
    return group


def header_separator(parent: QWidget | None = None) -> QFrame:
    separator = QFrame(parent)
    separator.setFixedSize(1, 20)
    separator.setStyleSheet("background: #dce3ec; border: none;")
    themed_style(separator, 'background: @border@; border: none;')
    return separator


def panel_header(*, background: str = "#fafafa", border: str = "#e1e4e8", parent: QWidget | None = None, tone: str | None = None) -> QFrame:
    header = QFrame(parent)
    header.setProperty("panelHeader", True)
    header.setFixedHeight(PANEL_HEADER_HEIGHT)
    header.setStyleSheet(
        f'QFrame[panelHeader="true"] {{ background: {background}; border: 1px solid {border}; border-radius: 0; }}'
    )
    role = f'{tone}_bg' if tone else 'header'
    themed_style(header, f'QFrame[panelHeader="true"] {{ background: @{role}@; border: 1px solid @border@; border-radius: 0; }}')
    return header
