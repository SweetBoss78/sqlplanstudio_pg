"""Find bind parameters in SQL copied from a DB, an APM or program source, read their values and fill them in.

Covers $1 (PostgreSQL), ? and ?1 (JDBC, JPA), :1 and :name, and #{name} (MyBatis).
"""

import re
from dataclasses import dataclass

from common.sql_parser import QUOTED_KEYWORDS


AUTO, TEXT, NUMBER, DATETIME = 'auto', 'text', 'number', 'datetime'
CONTEXT_CHARS = 24

_TOKEN = re.compile(r'''
    (?P<space>\s+|--[^\n]*)
  | (?P<comment>/\*)
  | (?P<string>[eE]'(?:[^'\\]|\\.|'')*(?:'|\Z)|'(?:[^']|'')*(?:'|\Z)|(?P<tag>\$(?:[^\W\d]\w*)?\$).*?(?:(?P=tag)|\Z))
  | (?P<name>"(?:[^"]|"")*(?:"|\Z)|[^\W\d][\w$]*)
  | (?P<number>\d+(?:\.\d+)?|\.\d+)
  | (?P<dollar>\$\d+)
  | (?P<mybatis>\#\{\s*[\w.\[\]]+[^}]*\})
  | (?P<other>::|:=|@\?|\?\?|\|\|)
  | (?P<colon>:(?:\d+|[^\W\d]\w*))
  | (?P<question>\?\d*)
  | (?P<symbol>.)
''', re.X | re.S)
_NUMERIC = re.compile(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?')
_DATE = re.compile(r'\d{4}-\d{1,2}-\d{1,2}')
_MOMENT = re.compile(r'\d{4}-\d{1,2}-\d{1,2}(?:[ T]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?\s*(?P<zone>Z|[+-]\d{2}(?::?\d{2})?)?)?')
_TYPE_NAMES = {'date', 'time', 'timestamp', 'timestamptz', 'interval', 'numeric', 'integer', 'bigint', 'text'}
_NUMBER_AFTER = {'limit', 'offset', 'first', 'next', 'then', 'else'}


@dataclass(frozen=True)
class Occurrence:
    start: int
    end: int
    previous: str   # neighbouring tokens; they decide how a value must be written
    following: str


@dataclass(frozen=True)
class Parameter:
    label: str
    number: int | None  # position in a value list, when the parameter carries one
    occurrences: tuple[Occurrence, ...]
    context: str


@dataclass(frozen=True)
class Value:
    text: str
    kind: str = AUTO

    @property
    def entered(self):
        return bool(self.text.strip()) or self.kind == TEXT


def _tokens(sql):
    result, index = [], 0
    while index < len(sql):
        match = _TOKEN.match(sql, index)
        kind, end = match.lastgroup, match.end()
        if kind == 'tag':
            kind = 'string'
        if kind == 'comment':
            depth = 1
            while depth and end < len(sql):
                pair = sql[end:end + 2]
                depth += (pair == '/*') - (pair == '*/')
                end += 2 if pair in ('/*', '*/') else 1
        elif kind != 'space':
            result.append((kind, index, end, sql[index:end]))
        index = end
    return result


def _is_operand(token):
    kind, _start, _end, text = token
    return (kind in ('string', 'number', 'dollar', 'colon', 'question', 'mybatis') or text in (')', ']')
            or kind == 'name' and text.lower() not in QUOTED_KEYWORDS)


def _is_parameter(tokens, index, brackets):
    kind, _start, end, text = tokens[index]
    if kind in ('dollar', 'mybatis'):
        return True
    previous = tokens[index - 1] if index else None
    if kind == 'colon':
        # array[1:2] is a slice, ARRAY[:a, :b] holds parameters.
        return not brackets or not text[1:].isdigit() and previous[3] in ('[', ',')
    if kind != 'question':
        return False
    if text != '?' or previous is None or not _is_operand(previous):
        return True
    following = tokens[index + 1] if index + 1 < len(tokens) else None
    if following is None:
        return True
    # jsonb operators: data ? 'key', data ?| array[...], data ?& array[...]
    return not (following[0] in ('string', 'dollar', 'question', 'colon') or following[3] == '('
                or following[1] == end and following[3] in ('|', '&'))


def find_parameters(sql):
    """Parameters in the order their values are listed: by number, otherwise as they appear."""
    tokens, found, brackets = _tokens(sql), {}, 0
    for index, (kind, start, end, text) in enumerate(tokens):
        brackets += (text == '[') - (text == ']')
        if not _is_parameter(tokens, index, brackets):
            continue
        key = ('?', start) if text == '?' else text
        if kind == 'mybatis':
            key = '#{' + re.match(r'#\{\s*([\w.\[\]]+)', text).group(1) + '}'
        found.setdefault(key, []).append(Occurrence(
            start, end, tokens[index - 1][3].lower() if index else '',
            tokens[index + 1][3].lower() if index + 1 < len(tokens) else ''))
    result = []
    for position, (key, occurrences) in enumerate(found.items(), 1):
        plain = isinstance(key, tuple)
        digits = '' if plain else key[1:]
        first = occurrences[0]
        begin = max(0, first.start - CONTEXT_CHARS)
        while 0 < begin < first.start and re.match(r'[\w$.]{2}', sql[begin - 1:begin + 1]):
            begin += 1  # Do not start in the middle of a word.
        before = ' '.join(sql[begin:first.start].split())
        after = ' '.join(sql[first.end:first.end + CONTEXT_CHARS].split())
        shown = '?' if plain else key
        result.append(Parameter(f'? ({position})' if plain else key,
                                int(digits) if digits.isdecimal() else None, tuple(occurrences),
                                f'{before} {shown} {after}'.strip()))
    if result and all(item.number is not None for item in result):
        result.sort(key=lambda item: item.number)
    return tuple(result)


def _split(text):
    """Split at commas outside quotes; without commas, at line breaks and tabs."""
    items, start, quote = [], 0, ''
    separators = ','
    for attempt in range(2):
        items, start, quote, index = [], 0, '', 0
        while index < len(text):
            char = text[index]
            if quote:
                if char == quote:
                    if text[index + 1:index + 2] == quote:
                        index += 1
                    else:
                        quote = ''
            elif char in '\'"' and re.search(r'(?:^|=)\s*$', text[start:index]):
                quote = char
            elif char in separators:
                items.append(text[start:index])
                start = index + 1
            index += 1
        items.append(text[start:])
        if len(items) > 1 or attempt:
            break
        separators = '\n\t'
    return [item.strip() for item in items]


def _value(item):
    if len(item) > 1 and item[0] in '\'"' and item[-1] == item[0]:
        return Value(item[1:-1].replace(item[0] * 2, item[0]), TEXT)
    return Value(item)


_TYPED = r'(?:null|.*?\([A-Z]\w*(?:\[\])?\))'


def _java_values(text):
    """MyBatis log: a(String), 5(Integer), null. Text values may contain commas themselves."""
    if not re.search(r'\([A-Z]\w*(?:\[\])?\)', text) or not re.fullmatch(rf'{_TYPED}(?:,\s*{_TYPED})*', text, re.S):
        return None
    result = []
    for match in re.finditer(rf'({_TYPED})(?:,\s*|\Z)', text, re.S):
        typed = re.fullmatch(r'(.*)\((\w+)(?:\[\])?\)', match.group(1), re.S)
        result.append(Value('NULL') if typed is None else
                      Value(typed.group(1), TEXT if typed.group(2) == 'String' else AUTO))
    return result


def read_values(text, parameters):
    """Return ({parameter index: Value}, number of values read) from a pasted value list."""
    text = re.sub(r'^.*?\bparameters:\s*', '', text.strip(), count=1, flags=re.I | re.S)
    if len(text) > 1 and text[0] == '[' and text[-1] == ']':
        text = text[1:-1].strip()
    if not text:
        return {}, 0
    values = _java_values(text)
    if values is None:
        items = _split(text)
        named = [re.match(r'([$:?]?\w+|#\{[^}]+\})\s*=\s*(.*)\Z', item, re.S) for item in items]
        if all(named):
            names = {item.label.strip(':#{}').lower(): index for index, item in enumerate(parameters)}
            if any(item.label.startswith('? ') for item in parameters):
                names = {f'${index}': index - 1 for index in range(1, len(parameters) + 1)}
            targets = [names.get(match.group(1).strip(':#{}').lower()) for match in named]
            if any(target is not None for target in targets):
                result = {}
                for target, match in zip(targets, named):
                    if target is not None:
                        value = _value(match.group(2))
                        # The PostgreSQL log quotes every value, numbers included.
                        result[target] = Value(value.text) if match.group(1)[0] == '$' and value.text else value
                return result, len(items)
        values = [_value(item) for item in items]
    numbers = [item.number for item in parameters]
    if None not in numbers and min(numbers, default=0) > 0 and len(values) >= max(numbers):
        return {index: values[number - 1] for index, number in enumerate(numbers)}, len(values)
    return dict(enumerate(values[:len(parameters)])), len(values)


def is_valid(value):
    text = value.text.strip()
    if value.kind == NUMBER:
        return text.upper() == 'NULL' or _NUMERIC.fullmatch(text) is not None
    if value.kind == DATETIME:
        return text.upper() == 'NULL' or _MOMENT.fullmatch(text) is not None
    return value.entered


def _quoted(text):
    return "'" + text.replace("'", "''") + "'"


def _number(text):
    return f'({text})' if text[0] in '+-' else text  # "- -5" would start a comment.


def _moment(text):
    zone = _MOMENT.fullmatch(text).group('zone')
    return ('DATE ' if _DATE.fullmatch(text) else 'TIMESTAMPTZ ' if zone else 'TIMESTAMP ') + _quoted(text)


def literal(value, occurrence):
    """Write a value as SQL.

    A quoted constant takes the type of the column it is compared with, as a bind does, so that is the
    default. Beside an operator, or where no column decides the type, numbers and dates are written as such.
    """
    text = value.text.strip()
    if value.kind == TEXT:
        return _quoted(value.text)
    if text.upper() == 'NULL':
        return 'NULL'
    if occurrence.previous in _TYPE_NAMES:
        return _quoted(text)  # DATE ?, INTERVAL ?
    if value.kind == NUMBER:
        return _number(text)
    if value.kind == DATETIME:
        return _moment(text)
    arithmetic = occurrence.previous in tuple('+-*/%') or occurrence.following in tuple('+-*/%')
    if _NUMERIC.fullmatch(text) and (arithmetic or occurrence.previous in _NUMBER_AFTER):
        return _number(text)
    if arithmetic and _MOMENT.fullmatch(text):
        return _moment(text)
    return _quoted(text)


def parameter_edits(sql, parameters, values):
    """Return (start, end, text) replacements that write the values into the SQL, in order."""
    edits = []
    for parameter, value in zip(parameters, values, strict=True):
        for occurrence in parameter.occurrences:
            text = literal(value, occurrence)
            if re.match(r'\w', sql[occurrence.start - 1:occurrence.start] or ' '):
                text = ' ' + text
            if re.match(r'\w', sql[occurrence.end:occurrence.end + 1] or ' '):
                text += ' '
            edits.append((occurrence.start, occurrence.end, text))
    return sorted(edits)
