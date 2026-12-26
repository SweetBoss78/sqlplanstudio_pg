"""Stop a commit whose staged files contain this developer's private values."""

import re
import subprocess
import sys

from privacy_check import EMAIL, PATTERNS, PUBLIC_EMAILS, ROOT, private_values

DENIED = ('/data/', '/logs/', 'DialogHistory/', 'private_words.txt', '.env', '.key')


def _git(*arguments):
    return subprocess.run(('git', *arguments), cwd=ROOT, check=True, capture_output=True).stdout


def main():
    names = _git('diff', '--cached', '--name-only', '--diff-filter=ACMR', '-z').decode('utf-8').split('\0')
    needles = [(label, value.encode('utf-8').lower()) for value, label in private_values().items()]
    found = []
    for name in filter(None, names):
        if any(part in '/' + name for part in DENIED):
            found.append(('File that must stay local', name))
        content = _git('show', ':' + name)
        found += [(label, name) for label, value in needles if value in content.lower()]
        if not name.endswith(('.ttf', '.ico', '.png')):
            text = content.decode('utf-8', 'replace')
            found += [(label, name) for label, pattern in PATTERNS.items() if re.search(pattern, text)]
            if any(match.lower() not in PUBLIC_EMAILS for match in EMAIL.findall(text)):
                found.append(('E-mail address', name))
    for label, name in found:
        print(f'PRIVATE DATA: {label} -> {name}')
    return 1 if found else 0


if __name__ == '__main__':
    sys.exit(main())
