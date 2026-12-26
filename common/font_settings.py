"""Validated, serializable typography defaults shared by Qt and HTML."""

from copy import deepcopy
import json


LANGUAGES = ('en', 'ko', 'ja', 'zh_CN')
FALLBACKS = {'ko': 'Malgun Gothic', 'ja': 'Yu Gothic', 'zh_CN': 'Microsoft YaHei'}
DEFAULT_FONTS = {
    'version': 1,
    'ui': {'latin': 'Segoe UI', **FALLBACKS, 'size': 10, 'secondary_size': 9},
    'code': {'latin': 'Consolas', **FALLBACKS, 'size': 10, 'line_number_size': 9},
    'document': {'latin': 'Segoe UI', **FALLBACKS, 'size': 11, 'table_size': 10,
                 'h1_size': 20, 'h2_size': 15, 'h3_size': 12},
}


def normalize_fonts(value):
    result = deepcopy(DEFAULT_FONTS)
    if not isinstance(value, dict):
        return result
    for group in ('ui', 'code', 'document'):
        supplied = value.get(group)
        if not isinstance(supplied, dict):
            continue
        for key, default in result[group].items():
            chosen = supplied.get(key)
            if isinstance(default, str):
                if isinstance(chosen, str) and chosen.strip() and len(chosen) <= 128 and not any(ord(c) < 32 for c in chosen):
                    result[group][key] = chosen.strip()
            elif type(chosen) in (int, float) and 6 <= chosen <= 72:
                result[group][key] = float(chosen)
    return result


def font_families(settings, group, locale='en', installed=None):
    """Keep Latin first, prioritizing the selected language for shared Han glyphs."""
    preferences = settings[group]
    order = [locale] if locale in FALLBACKS else []
    order.extend(language for language in FALLBACKS if language not in order)
    names = [preferences['latin'], *(preferences[language] for language in order)]
    defaults = [DEFAULT_FONTS[group]['latin'], *(FALLBACKS[language] for language in order)]
    if installed is not None:
        available = {name.casefold(): name for name in installed}
        names = [available[chosen.casefold()] if chosen.casefold() in available else available[default.casefold()]
                 for chosen, default in zip(names, defaults)
                 if chosen.casefold() in available or default.casefold() in available]
    return list(dict.fromkeys(names))


def typography_css(settings, locale='en', installed=None):
    settings = normalize_fonts(settings)
    def families(group):
        names = font_families(settings, group, locale, installed)
        generic = 'monospace' if group == 'code' else 'sans-serif'
        return ', '.join([*(json.dumps(name, ensure_ascii=False).replace('<', r'\3c ') for name in names), generic])
    document, code = settings['document'], settings['code']
    return f'''
body {{ font-family: {families('document')}; font-size: {document['size']:g}pt; line-height: 1.5; }}
table {{ font-family: {families('document')}; font-size: {document['table_size']:g}pt; }}
th {{ font-weight: 700; text-align: center; }}
h1 {{ font-size: {document['h1_size']:g}pt; font-weight: 700; }}
h2 {{ font-size: {document['h2_size']:g}pt; font-weight: 700; }}
h3 {{ font-size: {document['h3_size']:g}pt; font-weight: 700; }}
summary {{ font-size: {document['h2_size']:g}pt; font-weight: 700; }}
details details > summary {{ font-size: {document['h3_size']:g}pt; }}
code, pre {{ font-family: {families('code')}; font-size: {code['size']:g}pt; line-height: 1.4; }}
.code-line::before {{ font-size: {code['line_number_size']:g}pt; }}
'''
