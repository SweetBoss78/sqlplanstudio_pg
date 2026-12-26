"""Localized JSON form definitions; field IDs and option values remain stable."""

from dataclasses import replace
import json
from xml.etree import ElementTree

from .xml_forms import XmlFormError, parse_form


def _translations(value):
    if isinstance(value, str):
        return (value,)
    if not isinstance(value, dict) or not value or any(
        not isinstance(key, str) or not isinstance(text, str) for key, text in value.items()
    ):
        raise XmlFormError('Localized text must be a string or a language-to-text object.')
    return tuple(dict.fromkeys(value.values()))


def _text(value, locale):
    _translations(value)
    if isinstance(value, str):
        return value
    return value.get(locale, value.get('en', next(iter(value.values()))))


def parse_json_form(text, *, locale='en'):
    try:
        data = json.loads(text)
        if not isinstance(data, dict) or data.get('version') != 1 or not isinstance(data.get('fields'), list):
            raise XmlFormError('A version 1 form with a fields array is required.')
        root = ElementTree.Element('form', title=_text(data.get('title', 'Basic Information'), locale))
        aliases = {}
        for field in data['fields']:
            if not isinstance(field, dict):
                raise XmlFormError('Each field must be an object.')
            attributes = {key: field.get(key, default) for key, default in (('id', ''), ('type', 'text'))}
            for key in ('label', 'placeholder', 'tooltip'):
                attributes[key] = _text(field.get(key, ''), locale)
            default = field.get('default', '')
            if not isinstance(default, str):
                raise XmlFormError('Field defaults must be strings.')
            option_values, option_aliases = {}, []
            options = field.get('options', [])
            if not isinstance(options, list):
                raise XmlFormError('Options must be an array.')
            rendered = []
            for option in options:
                if isinstance(option, str):
                    value, label = option, option
                elif isinstance(option, dict) and isinstance(option.get('value'), str):
                    value, label = option['value'], option.get('label', option['value'])
                else:
                    raise XmlFormError('Options need a stable value and an optional localized label.')
                if not value or value in option_values:
                    raise XmlFormError('Option values must be unique and non-empty.')
                display = _text(label, locale)
                option_values[value] = display
                rendered.append(display)
                option_aliases.extend((alias, display) for alias in (*_translations(label), value))
            attributes['default'] = option_values.get(default, default) if 'default' in field else (rendered[0] if rendered else '')
            if any(not isinstance(value, str) for value in attributes.values()):
                raise XmlFormError('Field IDs and types must be strings.')
            node = ElementTree.SubElement(root, 'field', attributes)
            for label in rendered:
                ElementTree.SubElement(node, 'option').text = label
            aliases[attributes['id']] = (_translations(field.get('label', '')), tuple(option_aliases), tuple(option_values))
        definition = parse_form(ElementTree.tostring(root, encoding='unicode'))
        return replace(definition, fields=tuple(
            replace(field, label_aliases=aliases[field.id][0], option_aliases=aliases[field.id][1], option_values=aliases[field.id][2])
            for field in definition.fields
        ))
    except (ValueError, TypeError, KeyError) as error:
        if isinstance(error, XmlFormError):
            raise
        raise XmlFormError(f'Invalid JSON form: {error}') from error
