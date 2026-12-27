"""JSON UI catalogs with English fallback; shared screens opt in per process.

UI language is separate from SQL, report content and user templates.
Messages written in Korean at their call site use msg(); their translations live
in source_text.json, keyed by the Korean text. AI output follows output_language().
"""

import json
from pathlib import Path
import re
from string import Formatter


COMMON_LOCALES = Path(__file__).with_name('locales')
_active_catalog = None
SOURCE_TEXT = 'source_text.json'
_SOURCE_LOCALES = ('en', 'ja', 'zh_CN')
AI_LANGUAGE_NAMES = {'en': 'English', 'ja': 'Japanese', 'zh_CN': 'Simplified Chinese'}


def _read_catalog(path):
    value = json.loads(path.read_text(encoding='utf-8-sig'))
    messages = value['messages']
    if not isinstance(messages, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in messages.items()):
        raise ValueError(f'Invalid UI catalog: {path.name}')
    return messages


def _read_source_text(path, locale):
    """Read {Korean text: [en, ja, zh_CN]}; unsupported locales use English."""
    column = _SOURCE_LOCALES.index(locale) if locale in _SOURCE_LOCALES else 0
    return {text: row[column] for text, row in json.loads(path.read_text(encoding='utf-8-sig')).items()}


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
        source = {}
        for folder in (COMMON_LOCALES, self.directory):
            candidate = folder / SOURCE_TEXT
            if locale != 'ko' and candidate.is_file():
                source.update(_read_source_text(candidate, locale))
        self.locale = locale
        self.messages = messages
        self.source_text = source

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


def msg(text, **values):
    """Translate a message whose source text is Korean; unknown text is kept as is."""
    if _active_catalog is not None:
        text = _active_catalog.source_text.get(text, text)
    return text.format(**values) if values else text


def output_language():
    """Language name for AI-written text, or None when the prompts' own Korean applies."""
    if _active_catalog is None or _active_catalog.locale == 'ko':
        return None
    return AI_LANGUAGE_NAMES.get(_active_catalog.locale, 'English')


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
