"""Open program documentation and book information in the default browser."""

from .i18n import tr, action as ui_action

from collections.abc import Callable

from PySide6.QtCore import QSize, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMenu, QToolButton, QWidget
from common.ui_theme import on_theme_changed
from .mascot_graphics import mascot_icon


HELP_LINKS = (
    (tr('ui.help_menu.about_sql_plan_studio_d0476310'), "https://sweetdatastory.oopy.io/447d0a52-19e4-803d-9843-d5940bf98a5e"),
    (tr('ui.help_menu.sql_tuner_for_postgresql_book_a7b6bce0'), "https://sweetdatastory.oopy.io/312d0a52-19e4-8067-a22b-c799b86e0285"),
)


def create_help_button(parent: QWidget, show_status: Callable[[str], None]) -> QToolButton:
    button = QToolButton(parent)
    button.setObjectName("railButton")
    def refresh_icon():
        button.setIcon(mascot_icon())
    refresh_icon()
    on_theme_changed(button, refresh_icon)
    button.setIconSize(QSize(32, 32))
    button.setFixedSize(38, 38)
    button.setAccessibleName(tr('ui.help_menu.about_and_help_bf3f8150'))
    button.setToolTip(tr('ui.help_menu.about_manual_sql_tuner_book_70b87ad9'))
    button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    button.setStyleSheet("QToolButton::menu-indicator { image: none; width: 0; height: 0; }")
    menu = QMenu(button)

    def open_link(url: str) -> None:
        if not QDesktopServices.openUrl(QUrl(url)):
            show_status(tr('ui.help_menu.could_not_open_the_default_web_browser_check_you_d6cc00c4'))

    for index, (label, url) in enumerate(HELP_LINKS):
        if index == 1:
            menu.addSeparator()
        action = menu.addAction(label)
        action.triggered.connect(lambda _checked=False, target=url: open_link(target))
    button.setMenu(menu)
    return button
