"""SQLPlanStudio uses the shared DBForge desktop theme."""

from .i18n import tr, action as ui_action

from pathlib import Path
from PySide6.QtCore import QSize
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import QMenu, QToolButton
from common.ui_theme import WORKSPACE_STYLE, THEMES, theme_manager, theme_color, on_theme_changed
from common.ui_icons import svg_icon

__all__ = ["WORKSPACE_STYLE"]


def create_theme_button(parent, show_status):
    button = QToolButton(parent)
    button.setObjectName('railButton')
    button.setFixedSize(38, 38)
    button.setIconSize(QSize(23, 23))
    button.setAccessibleName(tr('ui.theme.theme_select_ui_theme_ee3b5e40'))
    button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    button.setStyleSheet('QToolButton::menu-indicator { image: none; width: 0; height: 0; }')
    menu = QMenu(button)
    group = QActionGroup(menu)
    group.setExclusive(True)
    actions = {}
    def choose(theme_id):
        try:
            theme_manager().apply(theme_id, save=True)
        except (OSError, ValueError):
            show_status(tr('ui.theme.theme_applied_but_its_setting_could_not_be_saved_93511237'))
    for identifier, theme in THEMES.items():
        action = menu.addAction(tr('theme.' + identifier))
        action.setCheckable(True)
        group.addAction(action)
        action.triggered.connect(lambda _checked=False, value=identifier: choose(value))
        actions[identifier] = action
    button.setMenu(menu)
    def refresh():
        selected = theme_manager().theme_id
        actions[selected].setChecked(True)
        button.setToolTip(tr('theme.selected', name=tr('theme.' + selected)))
        button.setIcon(svg_icon(Path(__file__).resolve().parents[1] / 'resources/theme.svg', {'#52647b': theme_color('secondary')}))
    on_theme_changed(button, refresh)
    refresh()
    return button
