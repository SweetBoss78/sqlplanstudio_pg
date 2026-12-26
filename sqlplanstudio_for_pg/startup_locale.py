"""Startup language: the user's saved choice, otherwise the Windows display language."""

import locale
import sys

from common.ui_settings import read_ui_settings
from .paths import SETTINGS_PATH

SUPPORTED_LOCALES = ('en', 'ko', 'ja', 'zh_CN')
_BY_LANGUAGE = {'ko': 'ko', 'ja': 'ja', 'zh': 'zh_CN'}


def system_locale():
    """Return a supported locale for the OS display language; English otherwise."""
    if sys.platform == 'win32':
        import ctypes
        name = locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage())
    else:
        name = locale.getlocale()[0]
    return _BY_LANGUAGE.get((name or '').split('_')[0].lower(), 'en')


def startup_locale():
    try:
        saved = read_ui_settings(SETTINGS_PATH).get('ui_locale')
    except (OSError, ValueError):
        saved = None
    return saved if isinstance(saved, str) and saved in SUPPORTED_LOCALES else system_locale()
