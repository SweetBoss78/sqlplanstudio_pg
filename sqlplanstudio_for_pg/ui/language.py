"""Language menu; changes apply on next launch so editor state is preserved."""

from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import QMenu, QMessageBox, QToolButton

from .i18n import LANGUAGES, catalog, save_locale, startup_locale, tr


def create_language_button(parent, show_status):
    button = QToolButton(parent)
    button.setObjectName('railButton')
    button.setFixedSize(44, 38)
    button.setText({'en': 'EN', 'ko': 'KO', 'ja': 'JA', 'zh_CN': 'ZH'}[catalog.locale])
    button.setAccessibleName(tr('language.select'))
    button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    button.setStyleSheet('QToolButton::menu-indicator { image: none; width: 0; height: 0; }')
    menu = QMenu(button)
    group = QActionGroup(menu)
    group.setExclusive(True)
    actions = {}
    selected = startup_locale()

    def refresh():
        actions[selected].setChecked(True)
        key = 'language.pending' if selected != catalog.locale else 'language.current'
        button.setToolTip(tr(key, name=LANGUAGES[selected]))

    def choose(locale):
        nonlocal selected
        if locale == selected:
            return
        try:
            save_locale(locale)
        except (OSError, ValueError, KeyError):
            refresh()
            QMessageBox.warning(parent, tr('language.select'), tr('language.save_failed'))
            return
        selected = locale
        refresh()
        message = tr('language.saved', name=LANGUAGES[locale]) if locale != catalog.locale else tr('language.restored')
        show_status(message)
        QMessageBox.information(parent, tr('language.select'), message)

    for locale, name in LANGUAGES.items():
        action = menu.addAction(name)
        action.setData(locale)
        action.setCheckable(True)
        group.addAction(action)
        action.triggered.connect(lambda _checked=False, value=locale: choose(value))
        actions[locale] = action
    button.setMenu(menu)
    refresh()
    return button
