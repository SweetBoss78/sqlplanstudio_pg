"""Single vertical settings menu backed by the existing actions and submenus."""
from PySide6.QtCore import QSize,Qt
from PySide6.QtWidgets import QMenu,QToolButton

from common.ui_icons import tabler_icon
from common.ui_theme import on_theme_changed,theme_manager,themed_style
from .i18n import tr


def create_workspace_settings(parent,*,checklist,language,theme,fonts,help_button):
    button=QToolButton(parent)
    button.setObjectName('railButton')
    button.setAccessibleName(tr('workspace.settings'))
    button.setToolTip(tr('workspace.settings'))
    button.setIconSize(QSize(21,21))
    button.setFixedSize(38,38)
    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
    button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    themed_style(button,'QToolButton::menu-indicator {image:none;width:0;height:0;} '
        'QToolButton#railButton:pressed {background:@selection@;color:@text@;border:1px solid @accent@;}')
    menu=QMenu(button)
    menu.setToolTipsVisible(True)
    checklist_action=menu.addAction(tr('workspace.settings.checklist'))
    checklist_action.triggered.connect(lambda:checklist.click())
    menu.addSeparator()
    language_menu,theme_menu=language.menu(),theme.menu()
    menu.addMenu(language_menu)
    menu.addMenu(theme_menu)
    fonts_action=menu.addAction(tr('fonts.title'))
    fonts_action.triggered.connect(lambda:fonts.click())
    menu.addSeparator()
    help_menu=help_button.menu()
    menu.addMenu(help_menu)

    def refresh():
        button.setIcon(tabler_icon('settings'))
        for action,source in ((checklist_action,checklist),(fonts_action,fonts)):
            action.setIcon(source.icon())
            action.setEnabled(source.isEnabled())
            action.setToolTip(source.toolTip())
        language_menu.setTitle(tr('language.select')+' · '+language.text())
        language_menu.setToolTip(language.toolTip())
        language_menu.setEnabled(language.isEnabled())
        language_menu.setIcon(language.icon())
        selected=theme_manager().theme_id
        theme_menu.setTitle(tr('workspace.settings.theme')+' · '+tr('theme.'+selected))
        theme_menu.setIcon(theme.icon())
        theme_menu.setEnabled(theme.isEnabled())
        help_menu.setTitle(tr('ui.help_menu.about_and_help_bf3f8150'))
        help_menu.setIcon(help_button.icon())
        help_menu.setEnabled(help_button.isEnabled())

    menu.aboutToShow.connect(refresh)
    on_theme_changed(button,refresh)
    button.setMenu(menu)
    for source in (checklist,language,theme,fonts,help_button):
        source.setParent(parent)
        source.hide()
    refresh()
    return button
