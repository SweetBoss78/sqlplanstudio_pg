"""Local Tabler outline icons shared by the desktop tools."""

from pathlib import Path

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QToolButton
from .ui_theme import theme_manager, theme_color, themed_style


TABLER_DIR = Path(__file__).resolve().parent / "resources" / "tabler"
_icon_cache = {}
_icon_sources = {}


def svg_icon(path, replacements):
    path = Path(path)
    key = (str(path), tuple(sorted(replacements.items())))
    if key not in _icon_cache:
        data = path.read_bytes()
        for old, new in replacements.items():
            data = data.replace(old.encode('ascii'), new.encode('ascii'))
        renderer = QSvgRenderer(QByteArray(data))
        pixmap = QPixmap(48, 48)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()
        _icon_cache[key] = QIcon(pixmap)
    return QIcon(_icon_cache[key])


def tabler_icon(name, *, directory=None):
    path = (Path(directory) if directory is not None else TABLER_DIR) / f"{name}.svg"
    if theme_manager() is None:
        return QIcon(str(path))
    key = (str(path), theme_color('secondary'), theme_color('accent'), theme_color('disabled_text'), theme_color('on_active'))
    if key not in _icon_cache:
        icon = QIcon()
        for mode, role in ((QIcon.Mode.Normal, 'secondary'), (QIcon.Mode.Active, 'accent'),
                           (QIcon.Mode.Selected, 'on_active'), (QIcon.Mode.Disabled, 'disabled_text')):
            rendered = svg_icon(path, {'#52647b': theme_color(role), 'currentColor': theme_color(role)})
            icon.addPixmap(rendered.pixmap(48, 48), mode, QIcon.State.Off)
            checked = svg_icon(path, {'#52647b': theme_color('on_active'), 'currentColor': theme_color('on_active')})
            icon.addPixmap(checked.pixmap(48, 48), mode, QIcon.State.On)
        _icon_cache[key] = icon
    result = QIcon(_icon_cache[key])
    _icon_sources[result.cacheKey()] = (name, path.parent)
    return result


def refresh_theme_icons(app):
    from PySide6.QtWidgets import QAbstractButton
    for widget in app.allWidgets():
        if isinstance(widget, QAbstractButton):
            source = _icon_sources.get(widget.icon().cacheKey())
            if source:
                widget.setIcon(tabler_icon(source[0], directory=source[1]))


def tabler_pixmap(name, *, size=28, color=None):
    if color is None:
        return tabler_icon(name).pixmap(size, size)
    stroke = QColor(color)
    if not stroke.isValid():
        raise ValueError("Invalid icon color")
    data = (TABLER_DIR / f"{name}.svg").read_bytes().replace(b"#52647b", stroke.name().encode("ascii"))
    renderer = QSvgRenderer(QByteArray(data))
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return pixmap


def set_button_icon(button, name, *, icon_only=False, tooltip=None, size=18, directory=None):
    button.setIcon(tabler_icon(name, directory=directory))
    button.setIconSize(QSize(size, size))
    if tooltip:
        button.setToolTip(tooltip)
    if icon_only:
        button.setText("")
        button.setAccessibleName(tooltip or name)
        button.setFixedSize(28, 28)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        if isinstance(button, QToolButton):
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        button.setStyleSheet("""
            QPushButton, QToolButton {
                background: transparent; border: none; border-radius: 4px;
                padding: 3px; min-width: 0; min-height: 0;
            }
            QPushButton:hover, QToolButton:hover { background: #e8eef7; }
            QPushButton:pressed, QToolButton:pressed,
            QPushButton:checked, QToolButton:checked { background: #dce7f5; }
        """)
        themed_style(button, """
            QPushButton, QToolButton { background: transparent; border: none; border-radius: 4px; padding: 3px; min-width: 0; min-height: 0; }
            QPushButton:hover, QToolButton:hover { background: @hover@; }
            QPushButton:pressed, QToolButton:pressed, QPushButton:checked, QToolButton:checked { background: @active@; color: @on_active@; }
        """)
