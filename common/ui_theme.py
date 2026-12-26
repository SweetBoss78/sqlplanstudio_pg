"""Shared theme tokens and opt-in live theming; legacy apps keep their QSS."""

from pathlib import Path
import json
import re
from .ui_settings import read_ui_settings, update_ui_settings

from PyQt6.QtCore import QObject, QTemporaryDir, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication


RESOURCES_DIR = Path(__file__).resolve().parent / "resources"


WORKSPACE_STYLE = """
QMainWindow, QWidget#workspace { background: #ffffff; }
QWidget { color: #183153; }
QFrame#workspaceTopBar { background: #f8fafc; border: none; border-bottom: 1px solid #dce5f0; }
QFrame#navigationRail { background: #ffffff; border: none; border-right: 1px solid #dce5f0; }
QToolButton#railButton {
    background: #f1f5f9; border: 1px solid #dce5f0; border-radius: 7px;
    color: #405574; font-weight: 400;
}
QToolButton#railButton:hover { background: #e8edf3; border-color: #aebed2; }
QToolButton#railButton:pressed, QToolButton#railButton:checked { background: #dfe6ef; border-color: #aebed2; }
QToolButton#railButton:disabled { color: #97a4b7; border-color: #e2e8f0; background: #f8fafc; }
QToolButton#railButton[navigationTab="true"] {
    background: transparent; border: none; border-bottom: 2px solid transparent;
    border-radius: 0; color: #64748b; font-weight: 400;
}
QToolButton#railButton[navigationTab="true"]:checked {
    background: transparent; border-bottom-color: #245dff; color: #245dff; font-weight: 600;
}
QToolButton#railButton[navigationTab="true"]:hover { background: transparent; color: #245dff; }
QToolButton#railButton[navigationTab="true"]:disabled {
    background: transparent; border-bottom-color: transparent; color: #97a4b7;
}
QToolButton#sqlMoreButton {
    background: #f1f5f9; border: 1px solid #d6dfeb; border-radius: 5px;
    padding: 0; color: #405574; font-size: 18px;
}
QToolButton#sqlMoreButton:hover { background: #e8edf3; border-color: #aebed2; }
QToolButton#sqlMoreButton:pressed { background: #dfe6ef; }
QToolButton#sqlMoreButton:disabled { color: #97a4b7; border-color: #e2e8f0; background: #f8fafc; }
QToolButton#sqlMoreButton::menu-indicator { image: none; width: 0; height: 0; }
QTabWidget::pane { background: #ffffff; border: 1px solid #e0e5eb; }
QTabWidget[attachedBody="true"]::pane { border-top: none; top: 0px; }
QTabWidget#mainNavigation::pane { border: none; top: 0px; }
QTabBar { background: transparent; border: none; border-radius: 0; }
QTabBar::tab {
    background: transparent; border: none; border-bottom: 2px solid transparent; border-radius: 0;
    padding: 6px 12px; margin: 0 6px 0 0; min-height: 18px; color: #64748b;
}
QTabBar::tab:selected { background: transparent; color: #245dff; border-bottom-color: #245dff; font-weight: 600; }
QTabBar::tab:hover:!selected { background: transparent; color: #245dff; }
QTabBar::tab:disabled { background: transparent; color: #97a4b7; border-bottom-color: transparent; }
QPushButton {
    background: #f1f5f9; color: #405574; border: 1px solid #d6dfeb; border-radius: 5px; font-weight: 400;
    padding: 5px 12px; min-height: 18px;
}
QPushButton:hover { background: #e8edf3; border-color: #aebed2; }
QPushButton:pressed { background: #dfe6ef; }
QPushButton:focus { border-color: #94a3b8; }
QPushButton:disabled, QToolButton:disabled { color: #97a4b7; border-color: #e2e8f0; background: #f8fafc; }
QPushButton[textAction="true"],
QPushButton[textAction="true"]:hover,
QPushButton[textAction="true"]:pressed,
QPushButton[textAction="true"]:disabled {
    background: transparent; border: none; padding: 2px 4px;
}
QPushButton[textAction="true"]:hover { color: #245dff; }
QPushButton[textAction="true"]:pressed { color: #183153; }
QPushButton#executionCancelButton,
QPushButton#executionCancelButton:hover,
QPushButton#executionCancelButton:pressed,
QPushButton#executionCancelButton:disabled {
    background: transparent; border: none; padding: 0; min-height: 0;
}
QLineEdit, QComboBox, QSpinBox, QDateEdit {
    background: #ffffff; border: 1px solid #d6dfeb; border-radius: 4px;
    padding: 4px 7px; min-height: 20px; selection-background-color: #dbeafe; selection-color: #183153;
}
QComboBox { background: #ffffff; border-color: #aebed2; padding-right: 34px; }
QComboBox:hover { border-color: #7e9fc7; }
QComboBox:focus { border-color: #4b7cff; }
QComboBox::drop-down {
    subcontrol-origin: padding; subcontrol-position: top right; width: 26px;
    background: #f1f5f9; border: none; border-left: 1px solid #aebed2;
    border-top-right-radius: 3px; border-bottom-right-radius: 3px;
}
QComboBox::drop-down:hover { background: #e7eef8; }
QComboBox::down-arrow { image: url("__COMBO_ARROW__"); width: 10px; height: 6px; }
QComboBox:disabled { background: #f8fafc; color: #97a4b7; border-color: #e2e8f0; }
QComboBox::drop-down:disabled { background: #f8fafc; border-left-color: #e2e8f0; }
QComboBox QAbstractItemView {
    background: #ffffff; border: 1px solid #aebed2;
    selection-background-color: #e3edff; selection-color: #17365c;
}
QFrame[editorCard="true"] { border: 1px solid #dfe3e8; background: #ffffff; }
QWidget[editorHeader="true"] { background: #fafafa; border: none; border-bottom: 1px solid #e1e4e8; }
QLabel[sectionTitle="true"] { color: #405574; background: transparent; border: none; }
QLabel#sectionDot { color: #0ea5e9; background: transparent; border: none; }
QPlainTextEdit, QTextBrowser, QTextEdit[bulletEditor="true"] {
    background: #ffffff; color: #102747; border: 1px solid #e0e5eb;
    selection-background-color: #dbeafe; selection-color: #102747;
}
QPlainTextEdit[codeEditor="true"] { border: none; }
QSplitter::handle { background: #f1f5f9; }
QSplitter::handle:hover { background: #dce9fa; }
QTreeView, QTableView {
    background: #ffffff; alternate-background-color: #f8fafc; border: 1px solid #dce5f0;
    gridline-color: #edf0f5; selection-background-color: #e3edff; selection-color: #17365c;
}
QTreeView::item, QTableView::item { padding: 4px; }
QHeaderView::section { background: #f5f7fa; color: #405574; border: none; border-right: 1px solid #e1e7ef; border-bottom: 1px solid #dce5f0; padding: 7px; }
QScrollBar:vertical { background: #fafafa; width: 11px; margin: 0; }
QScrollBar:horizontal { background: #fafafa; height: 11px; margin: 0; }
QScrollBar::handle { background: #b7bec7; border-radius: 4px; min-height: 24px; min-width: 24px; }
QScrollBar::handle:hover { background: #929dab; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QStatusBar { background: #ffffff; color: #64748b; border-top: 1px solid #edf0f5; }
QStatusBar::item { border: none; }
""".replace("__COMBO_ARROW__", (RESOURCES_DIR / "combo_arrow.svg").as_posix())


def _load_themes():
    data = json.loads((Path(__file__).with_name('themes.json')).read_text(encoding='utf-8'))
    themes = data['themes']
    required = set(themes['white']['colors'])
    for theme in themes.values():
        if set(theme['colors']) != required or any(not re.fullmatch(r'#[0-9A-Fa-f]{6}', v) for v in theme['colors'].values()):
            raise ValueError('Invalid theme color definitions')
    return themes


THEMES = _load_themes()
_manager = None


def theme_manager():
    return _manager


def theme_color(role, fallback=None):
    if _manager is not None:
        return _manager.colors[role]
    return fallback if fallback is not None else THEMES['white']['colors'][role]


def theme_rgba(role, alpha, fallback=None):
    color = QColor(theme_color(role, fallback))
    return f'rgba({color.red()}, {color.green()}, {color.blue()}, {alpha})'


class _ThemeBinding(QObject):
    def __init__(self, widget, callback):
        super().__init__(widget)
        self.callback = callback
        _manager.changed.connect(self.refresh)

    @pyqtSlot()
    def refresh(self):
        self.callback()


def on_theme_changed(widget, callback):
    """Lifetime-bound subscription; no shared-app changes unless opted in."""
    if _manager is not None:
        binding = _ThemeBinding(widget, callback)
        bindings = getattr(widget, '_theme_bindings', [])
        bindings.append(binding)
        widget._theme_bindings = bindings


def themed_style(widget, template, *, fallback=None):
    """Bind @role@ placeholders without interfering with CSS braces."""
    def apply():
        text = re.sub(r'@([a-z_]+)@', lambda m: theme_color(m[1]), template)
        widget.setStyleSheet(text)
    if _manager is None:
        if fallback is not None:
            widget.setStyleSheet(fallback)
        return
    apply()
    on_theme_changed(widget, apply)


def build_workspace_style(colors, *, arrow_path=None):
    # Preserve the established geometry while replacing role-specific colors.
    groups = {
        'app': ['#ffffff'], 'text': ['#183153', '#102747', '#17365c'],
        'secondary': ['#405574', '#64748b'], 'header': ['#f8fafc', '#f1f5f9', '#fafafa', '#f5f7fa'],
        'border': ['#dce5f0', '#d6dfeb', '#e0e5eb', '#dfe3e8', '#e1e4e8', '#e1e7ef', '#edf0f5', '#aebed2'],
        'hover': ['#e8edf3', '#dfe6ef', '#e7eef8'],
        'disabled_text': ['#97a4b7'], 'disabled': ['#e2e8f0'],
        'accent': ['#245dff', '#0ea5e9', '#4b7cff', '#7e9fc7', '#94a3b8'],
        'selection': ['#dbeafe', '#e3edff', '#dce9fa'],
        'scrollbar': ['#b7bec7', '#929dab'],
    }
    mapping = {old: colors[role] for role, old_values in groups.items() for old in old_values}
    style = re.sub(r'#[0-9a-fA-F]{6}', lambda m: mapping.get(m[0].lower(), m[0]), WORKSPACE_STYLE)
    if arrow_path is not None:
        style = style.replace((RESOURCES_DIR / 'combo_arrow.svg').as_posix(), arrow_path)
    c = colors
    style += f'''
QMainWindow, QWidget#workspace {{ background: {c['app']}; }}
QDialog, QMessageBox, QMenu {{ background: {c['panel']}; color: {c['text']}; }}
QToolTip {{ background: {c['header']}; color: {c['text']}; border: 1px solid {c['border']}; padding: 5px; }}
QTabWidget::pane, QFrame[editorCard="true"] {{ background: {c['panel']}; }}
QPlainTextEdit, QTextEdit, QTextBrowser, QLineEdit, QComboBox, QSpinBox, QDateEdit {{
 background: {c['input']}; color: {c['text']}; selection-background-color: {c['selection']}; selection-color: {c['text']}; }}
QPlainTextEdit, QTextEdit, QTextBrowser {{
 selection-background-color: {c['text_selection_bg']}; selection-color: {c['text_selection_fg']}; }}
QTreeView, QTableView, QListView {{ background: {c['panel']}; color: {c['text']};
 alternate-background-color: {c['alternate']}; border: 1px solid {c['border']};
 selection-background-color: {c['selection']}; selection-color: {c['text']}; }}
QTreeView::item:selected, QTableView::item:selected, QListView::item:selected {{
 background: {c['selection']}; color: {c['text']}; border-bottom: 1px solid {c['accent']}; }}
QComboBox QAbstractItemView {{ background: {c['panel']}; color: {c['text']};
 selection-background-color: {c['selection']}; selection-color: {c['text']}; border: 1px solid {c['border']}; }}
QMenu {{ border: 1px solid {c['border']}; padding: 4px; }}
QMenu::item {{ padding: 6px 22px; }}
QMenu::item:selected {{ background: {c['selection']}; color: {c['text']}; }}
QMenu::item:disabled {{ color: {c['disabled_text']}; }}
QMenu::separator {{ height: 1px; background: {c['border']}; margin: 4px; }}
QGroupBox {{ border: 1px solid {c['border']}; border-radius: 4px; margin-top: 12px; padding-top: 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 8px; padding: 0 4px; color: {c['secondary']}; }}
QPushButton, QToolButton#railButton, QToolButton#sqlMoreButton {{ border-color: {c['button_border']}; }}
QPushButton:hover, QToolButton#railButton:hover, QToolButton#sqlMoreButton:hover {{ border-color: {c['accent'] if c['button_border'] != c['border'] else c['border']}; }}
QPushButton:pressed, QToolButton#railButton:pressed, QToolButton#railButton:checked {{ background: {c['active']}; color: {c['on_active']}; }}
QPushButton:focus, QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDateEdit:focus {{ border-color: {c['accent']}; }}
QPushButton:disabled, QToolButton:disabled, QLineEdit:disabled, QComboBox:disabled {{ background: {c['disabled']}; color: {c['disabled_text']}; }}
QCheckBox, QRadioButton {{ spacing: 6px; color: {c['text']}; }}
QCheckBox:disabled, QRadioButton:disabled, QLabel:disabled {{ color: {c['disabled_text']}; }}
QProgressBar {{ background: {c['header']}; color: {c['text']}; border: 1px solid {c['border']}; border-radius: 4px; }}
QProgressBar::chunk {{ background: {c['accent']}; }}
QPushButton[iconOnly="true"] {{ background: transparent; border: none; }}
QPushButton[iconOnly="true"]:hover {{ background: {c['hover']}; }}
'''
    return style


# Used until the user picks a theme.
DEFAULT_THEME = 'sweet_orange'


class ThemeManager(QObject):
    changed = pyqtSignal()

    def __init__(self, app, settings_path, *, style_extensions=()):
        super().__init__(app)
        self.app = app
        self.settings_path = Path(settings_path)
        self.style_extensions = list(style_extensions)
        self._arrow_directory = QTemporaryDir()
        self.theme_id = DEFAULT_THEME
        try:
            setting = read_ui_settings(self.settings_path)
            if isinstance(setting, dict) and isinstance(setting.get('theme_id'), str) and setting['theme_id'] in THEMES:
                self.theme_id = setting['theme_id']
        except (OSError, ValueError):
            pass
        self.colors = THEMES[self.theme_id]['colors']
        from .ui_window_frame import WindowFrameTheme
        self._window_frames = WindowFrameTheme(app, self.colors)

    def apply(self, theme_id, *, save=False):
        if theme_id not in THEMES:
            raise ValueError('Unknown theme')
        self.theme_id = theme_id
        self.colors = c = THEMES[theme_id]['colors']
        palette = QPalette()
        roles = {'Window': 'app', 'WindowText': 'text', 'Base': 'input', 'AlternateBase': 'alternate',
                 'ToolTipBase': 'header', 'ToolTipText': 'text', 'Text': 'text', 'Button': 'header',
                 'ButtonText': 'text', 'BrightText': 'on_active', 'Highlight': 'selection',
                 'HighlightedText': 'text', 'Link': 'accent', 'LinkVisited': 'uncertain',
                 'Light': 'hover', 'Midlight': 'header', 'Mid': 'border', 'Dark': 'border', 'Shadow': 'app',
                 'PlaceholderText': 'secondary'}
        for name, role in roles.items():
            palette.setColor(getattr(QPalette.ColorRole, name), QColor(c[role]))
        for name in ('WindowText', 'Text', 'ButtonText', 'PlaceholderText'):
            palette.setColor(QPalette.ColorGroup.Disabled, getattr(QPalette.ColorRole, name), QColor(c['disabled_text']))
        self.app.setPalette(palette)
        arrow_path = None
        if self._arrow_directory.isValid():
            arrow = Path(self._arrow_directory.path()) / f'combo_{theme_id}.svg'
            try:
                arrow.write_text((RESOURCES_DIR / 'combo_arrow.svg').read_text(encoding='utf-8').replace('#52647b', c['secondary']), encoding='utf-8')
                arrow_path = arrow.as_posix()
            except OSError:
                pass
        style = build_workspace_style(c, arrow_path=arrow_path)
        style += ''.join(provider(c) for provider in self.style_extensions)
        self.app.setStyleSheet(style)
        from .ui_icons import refresh_theme_icons
        refresh_theme_icons(self.app)
        self.changed.emit()
        self._window_frames.apply(c)
        for widget in self.app.allWidgets():
            widget.update()
        if save:
            self._save()

    def _save(self):
        update_ui_settings(self.settings_path, {'theme_id': self.theme_id})


def enable_themes(settings_path, *, style_extensions=()):
    """Enable the shared theme with optional, application-owned QSS additions."""
    global _manager
    if _manager is None:
        app = QApplication.instance()
        _manager = ThemeManager(app, settings_path, style_extensions=style_extensions)
        app.setStyle('Fusion')
        _manager.apply(_manager.theme_id)
    elif any(provider not in _manager.style_extensions for provider in style_extensions):
        _manager.style_extensions.extend(provider for provider in style_extensions
                                         if provider not in _manager.style_extensions)
        _manager.apply(_manager.theme_id)
    return _manager
