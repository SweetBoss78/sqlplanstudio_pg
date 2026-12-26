"""Report wording shared by generation, rule-based notes and report loading."""

import json
from pathlib import Path

from common.ui_settings import read_ui_settings
from ..paths import SETTINGS_PATH


RESOURCES = Path(__file__).resolve().parents[1] / 'resources'
LANGUAGES = ('en', 'ko', 'ja', 'zh_CN')
MESSAGES = json.loads((RESOURCES / 'report_text.json').read_text(encoding='utf-8'))['messages']


def _startup_locale():
    try:
        locale = read_ui_settings(SETTINGS_PATH).get('ui_locale', 'en')
    except (OSError, ValueError):
        return 'en'
    return locale if isinstance(locale, str) and locale in LANGUAGES else 'en'


# Matches the UI's restart-based language selection; pending changes do not alter open reports.
LOCALE = _startup_locale()


def text(key, *, locale=None, **values):
    translations = MESSAGES[key]
    return translations.get(locale or LOCALE, translations['en']).format(**values)


def variants(key):
    return tuple(dict.fromkeys(MESSAGES[key].values()))
