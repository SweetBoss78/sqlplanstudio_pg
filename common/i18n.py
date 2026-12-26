"""JSON UI catalogs with English fallback; shared screens opt in per process.

UI language is separate from SQL, AI prompts, report content and user templates.
"""

import json
from pathlib import Path
import re
from string import Formatter


COMMON_LOCALES = Path(__file__).with_name('locales')
_active_catalog = None


def _read_catalog(path):
    value = json.loads(path.read_text(encoding='utf-8-sig'))
    messages = value['messages']
    if not isinstance(messages, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in messages.items()):
        raise ValueError(f'Invalid UI catalog: {path.name}')
    return messages


def _placeholders(text):
    return {name for _, name, _, _ in Formatter().parse(text) if name is not None}


class MessageCatalog:
    def __init__(self, directory, locale='en'):
        self.directory = Path(directory)
        self.set_locale(locale)

    def set_locale(self, locale):
        locale = locale.replace('-', '_')
        if not re.fullmatch(r'[a-z]{2,3}(?:_[A-Za-z0-9]{2,8})?', locale):
            raise ValueError('Invalid UI locale')
        english = {}
        for folder in (COMMON_LOCALES, self.directory):
            english.update(_read_catalog(folder / 'en.json'))
        messages = dict(english)
        if locale != 'en':
            for folder in (COMMON_LOCALES, self.directory):
                candidate = folder / f'{locale}.json'
                if candidate.is_file():
                    for key, text in _read_catalog(candidate).items():
                        if key not in english:
                            raise ValueError(f'Unknown UI message: {key}')
                        if _placeholders(text) != _placeholders(english[key]):
                            raise ValueError(f'UI placeholder mismatch: {key}')
                        messages[key] = text
        self.locale = locale
        self.messages = messages

    def text(self, key, **values):
        return self.messages[key].format(**values)


def activate(catalog):
    """Enable translations for shared widgets in the calling application only."""
    global _active_catalog
    _active_catalog = catalog


def enabled():
    return _active_catalog is not None


def tr(key, *, fallback=None, **values):
    if _active_catalog is not None:
        if key in _active_catalog.messages or fallback is None:
            return _active_catalog.text(key, **values)
    if fallback is not None:
        return fallback.format(**values)
    return _read_catalog(COMMON_LOCALES / 'en.json')[key].format(**values)


def action_key(text):
    """Read an explicit message ID, never infer an action from displayed text."""
    return getattr(text, 'message_id', None)


class ActionText(str):
    def __new__(cls, text, message_id):
        obj = super().__new__(cls, text)
        obj.message_id = message_id
        return obj


def action(key, *, fallback=None, **values):
    return ActionText(tr(key, fallback=fallback, **values), key)
