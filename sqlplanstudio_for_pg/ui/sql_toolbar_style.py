"""SQL toolbar hierarchy without changing the other desktop applications."""

from pathlib import Path
from PySide6.QtCore import QEvent, QObject, QSize, QTimer
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import QSizePolicy,QToolButton
from common.ui_fonts import font_manager
from common.ui_icons import svg_icon
from common.ui_theme import on_theme_changed, theme_color, theme_rgba, themed_style
from .sql_action_button import neutral_action_surface as _neutral_surface


class _ActionHeightSync(QObject):
    """Keep the primary and secondary execution actions the same height."""
    def __init__(self,*buttons):
        super().__init__(buttons[0])
        self.buttons=buttons
        self._height_rule=''
        self.timer=QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._sync)
        for button in buttons:
            button.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Fixed)
            button.installEventFilter(self)
        if font_manager() is not None:
            font_manager().changed.connect(self.timer.start)
        self.timer.start(0)

    def eventFilter(self,watched,event):
        if event.type() in (QEvent.Type.FontChange,QEvent.Type.StyleChange,
                            QEvent.Type.Show,QEvent.Type.PolishRequest,QEvent.Type.Resize):
            self.timer.start(0)
        return super().eventFilter(watched,event)

    def _sync(self):
        for button in self.buttons:
            button.ensurePolished()
        # QSS min/max-height constrain the content box, while setFixedHeight
        # constrains the outer widget. Lock both boxes instead of trusting the
        # icon-dependent native QToolButton size hint.
        content_height=max(20,*(button.fontMetrics().height() for button in self.buttons),
                           *(button.iconSize().height() if not button.icon().isNull() else 0
                             for button in self.buttons))
        height=content_height+12  # 5px vertical padding + 1px border on each side.
        rule=(f'\nQToolButton {{min-height:{content_height}px;max-height:{content_height}px;'
              'padding-top:5px;padding-bottom:5px;}')
        for button in self.buttons:
            style=button.styleSheet()
            if self._height_rule:
                style=style.replace(self._height_rule,'')
            if button.styleSheet()!=style+rule:
                button.setStyleSheet(style+rule)
            if button.minimumHeight()!=height or button.maximumHeight()!=height:
                button.setFixedHeight(height)
        self._height_rule=rule


def style_primary_action(button, icon_name):
    """Use the Analyze hierarchy for a dialog's main AI action."""
    def refresh():
        accent = QColor(theme_color('accent'))
        path = Path(__file__).resolve().parents[1] / 'resources' / 'tabler' / (icon_name + '.svg')
        button.setIcon(svg_icon(path, {'#52647b': theme_color('on_active'),
                                       'currentColor': theme_color('on_active')}))
        button.setIconSize(QSize(18, 18))
        button.setStyleSheet(f'''
            QPushButton {{ background: {accent.name()}; color: {theme_color('on_active')};
                border: 1px solid {accent.name()}; border-radius: 5px;
                padding: 5px 12px; min-height: 18px; font-weight: 700; }}
            QPushButton:hover {{ background: {accent.lighter(110).name()}; }}
            QPushButton:pressed {{ background: {theme_color('active')}; }}
            QPushButton:disabled {{ background: {theme_color('disabled')};
                color: {theme_color('disabled_text')}; border-color: {theme_color('border')}; }}
        ''')
    on_theme_changed(button, refresh)
    refresh()


def dialog_button_style(colors):
    """Scoped application style for ordinary buttons in all Qt dialogs."""
    surface, border = _neutral_surface(colors)
    return f'''
        QDialog QPushButton[checkable="false"], QDialog QToolButton[checkable="false"] {{
            background: {surface.name()}; color: {colors['text']};
            border: 1px solid {border.name()}; border-radius: 5px; font-weight: 700;
        }}
        QDialog QPushButton[checkable="false"] {{ padding: 5px 12px; min-height: 18px; }}
        QDialog QToolButton[checkable="false"] {{ padding: 3px; }}
        QDialog QPushButton[checkable="false"]:hover, QDialog QToolButton[checkable="false"]:hover,
        QDialog QPushButton[checkable="false"]:focus, QDialog QToolButton[checkable="false"]:focus {{
            border-color: {colors['accent']};
        }}
        QDialog QPushButton[checkable="false"]:pressed, QDialog QToolButton[checkable="false"]:pressed {{
            background: {colors['hover']}; color: {colors['text']};
        }}
        QDialog QPushButton[checkable="false"]:disabled, QDialog QToolButton[checkable="false"]:disabled {{
            background: {colors['disabled']}; color: {colors['disabled_text']}; border-color: {colors['border']};
        }}
        QDialog QPushButton[textAction="true"], QDialog QPushButton[textAction="true"]:hover,
        QDialog QPushButton[textAction="true"]:pressed {{ background: transparent; border: none;
            color: {colors['accent']}; padding: 2px 4px; }}
        QDialog QPushButton[textAction="true"]:disabled {{ background: transparent; border: none;
            color: {colors['disabled_text']}; }}
        QDialog QTabBar QToolButton[checkable="false"] {{ background: {colors['header']}; border: none; padding: 0; }}
    '''


def style_sql_actions(analyze, execute, before, after, utilities, *, neutral_actions=()):
    analyze._action_height_sync=_ActionHeightSync(analyze,execute)
    def refresh():
        surface, border = _neutral_surface({key: theme_color(key) for key in ('header', 'panel', 'button_border')})
        disabled = ('background: ' + theme_color('disabled') + '; color: '
                    + theme_color('disabled_text') + '; border-color: ' + theme_color('border') + ';')
        accent = QColor(theme_color('accent'))
        for button,name,foreground in ((analyze,'analyze_activity','on_active'),(execute,'execute_play','text')):
            activity=QIcon()
            path=Path(__file__).resolve().parents[1]/'resources'/(name+'.svg')
            for mode,role in ((QIcon.Mode.Normal,foreground),(QIcon.Mode.Active,foreground),
                              (QIcon.Mode.Selected,foreground),(QIcon.Mode.Disabled,'disabled_text')):
                rendered=svg_icon(path,{'#52647b':theme_color(role)})
                activity.addPixmap(rendered.pixmap(18,18),mode)
            button.setIcon(activity)
            button.setIconSize(QSize(18,18))
        analyze.setStyleSheet(f'''
            QToolButton {{ background: transparent; color: {theme_color('on_active')};
                border: 1px solid transparent; border-radius: 5px;
                padding: 5px 28px 5px 12px; min-height: 18px; font-weight: 700; }}
            QToolButton:hover, QToolButton:pressed, QToolButton:disabled {{
                background: transparent; border-color: transparent; }}
            QToolButton::menu-button {{ subcontrol-origin: padding;
                subcontrol-position: top right; width: 22px; border: none;
                border-left: 1px solid {theme_rgba('on_active',65)};
                border-top-right-radius: 4px; border-bottom-right-radius: 4px; }}
            QToolButton::menu-button:hover {{ background: {accent.lighter(120).name()}; }}
            QToolButton::menu-arrow {{ width: 10px; height: 7px; }}
        ''')
        for button, selector in (((execute, 'QToolButton'),)
                                 + tuple((item, 'QPushButton') for item in neutral_actions)):
            padding = '5px 28px 5px 12px' if button is execute else '5px 12px'
            style = f'''
                {selector} {{ background: {surface.name()}; color: {theme_color('text')};
                    border: 1px solid {border.name()}; border-radius: 5px;
                    padding: {padding}; min-height: 18px; font-weight: 700; }}
                {selector}:hover, {selector}:focus {{ border-color: {theme_color('accent')}; }}
                {selector}:pressed {{ background: {theme_color('hover')}; }}
                {selector}:disabled {{ {disabled} }}
            '''
            if button is execute:
                style += f'''
                    QToolButton::menu-button {{ subcontrol-origin: padding;
                        subcontrol-position: top right; width: 22px; border: none;
                        border-top-right-radius: 4px; border-bottom-right-radius: 4px; }}
                    QToolButton::menu-button:hover {{ background: {theme_color('hover')}; }}
                    QToolButton::menu-arrow {{ width: 10px; height: 7px; }}
                '''
            button.setStyleSheet(style)
        for button, tone in ((before, 'before'), (after, 'after')):
            if button is None:
                continue
            button.setStyleSheet(f'''
                QPushButton {{ background: {theme_color(tone + '_bg')}; color: {theme_color(tone + '_fg')};
                    border: 1px solid {theme_rgba(tone + '_fg', 110)}; border-radius: 5px;
                    padding: 5px 12px; min-height: 18px; font-weight: 700; }}
                QPushButton:hover, QPushButton:focus {{ border-color: {theme_color(tone + '_fg')}; }}
                QPushButton:pressed {{ border: 2px solid {theme_color(tone + '_fg')}; padding: 4px 11px; }}
                QPushButton:disabled {{ {disabled} }}
            ''')
        for button in utilities:
            padding = '0' if isinstance(button, QToolButton) else '5px 8px'
            button.setStyleSheet(f'''
                QPushButton, QToolButton {{ background: transparent; color: {theme_color('text')};
                    border: none; border-radius: 5px; padding: {padding}; font-weight: 700; }}
                QPushButton:hover, QToolButton:hover {{ background: {theme_color('hover')}; }}
                QPushButton:disabled, QToolButton:disabled {{ color: {theme_color('disabled_text')}; }}
                QToolButton::menu-indicator {{ image: none; width: 0; height: 0; }}
            ''')
    on_theme_changed(analyze, refresh)
    refresh()
    analyze._action_height_sync._sync()


def emphasize_settings_text(*buttons):
    for button in buttons:
        # Preserve each menu's existing indicator, geometry and icon treatment.
        themed_style(button, button.styleSheet() + '''
            QToolButton#railButton { color: @text@; }
            QToolButton#railButton:disabled { color: @disabled_text@; }
        ''')
