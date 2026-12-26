"""SQL Plan Studio UI catalog and persisted startup language."""

from pathlib import Path

from common.i18n import ActionText, MessageCatalog, activate
from common.ui_settings import read_ui_settings, update_ui_settings


LOCALES = Path(__file__).resolve().parents[1] / 'resources/locales'
from ..paths import SETTINGS_PATH
LANGUAGES = {'en': 'English', 'ko': '한국어', 'ja': '日本語', 'zh_CN': '简体中文'}


def _initial_locale():
    try:
        setting = read_ui_settings(SETTINGS_PATH)
        locale = setting.get('ui_locale', 'en') if isinstance(setting, dict) else 'en'
        if isinstance(locale, str) and locale in LANGUAGES and (LOCALES / f'{locale}.json').is_file():
            return locale
    except (OSError, ValueError):
        pass
    return 'en'


def save_locale(locale):
    """Save next-start language without rebuilding or discarding current work."""
    if locale not in LANGUAGES:
        raise ValueError('Unsupported UI locale')
    # Validate the complete catalog before changing settings.
    MessageCatalog(LOCALES, locale)
    update_ui_settings(SETTINGS_PATH, {'ui_locale': locale})


catalog = MessageCatalog(LOCALES, _initial_locale())


def tr(key, **values):
    return catalog.text(key, **values)


def action(key, **values):
    return ActionText(tr(key, **values), key)


def enable_i18n():
    # Applied before constructing shared dialogs. No OS settings are changed.
    from PyQt6.QtCore import QLibraryInfo, QLocale, QTranslator
    from PyQt6.QtWidgets import QApplication
    QLocale.setDefault(QLocale(catalog.locale))
    app = QApplication.instance()
    if catalog.locale != 'en':
        translator = QTranslator(app)
        if translator.load(QLocale(catalog.locale), 'qtbase', '_', QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
            app.installTranslator(translator)
            app._ui_qt_translator = translator
    activate(catalog)
