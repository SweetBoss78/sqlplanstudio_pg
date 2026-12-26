"""Search a finished build for this developer's private values.

Values are read from local files only while checking. Reports name the kind of
value and the file that contains it, never the value itself.
"""

import json
import os
from pathlib import Path
import re
import types

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'sqlplanstudio_for_pg'
WORDS_PATH = Path(__file__).with_name('private_words.txt')
# Published on purpose: the sample database name and the contact address.
PUBLIC_VALUES = {'startdbpg', 'localhost', '127.0.0.1', 'postgres', 'postgresql', 'sqlplanstudio'}
PUBLIC_EMAILS = {'sweetdatastory@gmail.com'}
MINIMUM_LENGTH = 5
OWN_PARTS = ('_internal/sqlplanstudio_for_pg/', '_internal/common/', 'code:sqlplanstudio_for_pg', 'code:common')
PATTERNS = {
    'API key format': r'\b(?:sk-[\w-]{16,}|AIza[\w-]{20,}|AKIA[A-Z0-9]{12,}|gh[pousr]_\w{20,})',
    'DB connection string': r'postgres(?:ql)?://[^\s:/]+:[^\s@]+@',
    'AWS host': r'[\w-]+\.[\w.-]*amazonaws\.com',
    'Windows user path': r'[A-Za-z]:[\\/]{1,2}Users[\\/]{1,2}\w+',
}
EMAIL = re.compile(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+')


def private_values():
    """Map each private value to a printable description of where it came from."""
    values = {}

    def add(label, value):
        value = str(value or '').strip().strip('"\'')
        if len(value) >= MINIMUM_LENGTH and value.lower() not in PUBLIC_VALUES:
            values.setdefault(value, label)

    # The parent folder is optional: it is read only while this project still sits inside a workspace.
    for path in (folder / name for folder in (ROOT, ROOT.parent)
                 for name in ('db.env', 'telegram.env', 'ai_api_keys.key')):
        name = path.name
        if not path.is_file():
            continue
        for line in path.read_text(encoding='utf-8-sig', errors='replace').splitlines():
            if not line.strip() or line.lstrip().startswith('#'):
                continue
            key, separator, value = line.partition('=')
            add(f'{name} {key.strip()}' if separator else name, value if separator else line)
            for token in re.findall(r'[\w-]{20,}', line):
                add(f'{name} token', token)
    user_data = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'DBForge' / 'SQLPlanStudio'
    for path in (APP / 'data' / 'db_connections.json', user_data / 'db_connections.json'):
        if path.is_file():
            for profile in json.loads(path.read_text(encoding='utf-8')).get('profiles', ()):
                for key in ('name', 'host', 'user', 'database'):
                    add(f'DB profile {key}', profile.get(key))
    form = json.loads((APP / 'resources' / 'basicinfoinput.json').read_text(encoding='utf-8'))
    for field in form['fields']:
        if field['id'] in ('tuner', 'requester', 'sql_map_id'):
            value = str(field.get('default') or '').strip()
            if len(value) >= 3:
                values.setdefault(value, 'Report form ' + field['id'])
    add('Windows user name', os.environ.get('USERNAME'))
    add('Computer name', os.environ.get('COMPUTERNAME'))
    if WORDS_PATH.is_file():
        for number, line in enumerate(WORDS_PATH.read_text(encoding='utf-8-sig').splitlines(), 1):
            word = line.strip()
            if word and not word.startswith('#'):
                values.setdefault(word, f'private_words.txt line {number}')
    return values


def _code_strings(code):
    yield code.co_filename
    yield from code.co_names
    for constant in code.co_consts:
        if isinstance(constant, types.CodeType):
            yield from _code_strings(constant)
        elif isinstance(constant, str):
            yield constant
        elif isinstance(constant, (tuple, frozenset)):
            yield from (item for item in constant if isinstance(item, str))


def _contents(distribution, executable):
    """Yield files on disk, then the Python modules compressed inside the EXE."""
    from PyInstaller.archive.readers import CArchiveReader
    for path in sorted(distribution.rglob('*')):
        if path.is_file():
            yield path.relative_to(distribution).as_posix(), path.read_bytes()
    archive = CArchiveReader(str(executable))
    modules = 0
    for name in archive.toc:
        if name.lower().endswith('.pyz'):
            package = archive.open_embedded_archive(name)
            for module in package.toc:
                code = package.extract(module)
                if isinstance(code, types.CodeType):
                    modules += 1
                    yield 'code:' + module, '\n'.join(_code_strings(code)).encode('utf-8', 'replace')
    if not modules:
        raise RuntimeError('Privacy check could not read the modules inside the EXE.')


def find_private_data(distribution, executable):
    needles = [(label, value.encode('utf-8').lower(), value.encode('utf-16-le').lower())
               for value, label in private_values().items()]
    found = set()
    for name, content in _contents(distribution, executable):
        lowered = content.lower()
        found.update((label, name) for label, utf8, utf16 in needles if utf8 in lowered or utf16 in lowered)
        if name.startswith(OWN_PARTS) and not name.endswith(('.ttf', '.ico', '.png')):
            text = content.decode('utf-8', 'replace')
            found.update((label, name) for label, pattern in PATTERNS.items() if re.search(pattern, text))
            if any(match.lower() not in PUBLIC_EMAILS for match in EMAIL.findall(text)):
                found.add(('E-mail address', name))
    return sorted(found), len(needles)
