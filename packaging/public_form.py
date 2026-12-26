"""Remove this developer's own default values from the report form."""

import json
from pathlib import Path
import sys

PERSONAL_FIELDS = ('module_name', 'program_name', 'sql_map_id', 'schema',
                   'schema_name', 'requester', 'tuner', 'tuning_summary')


def public_form(text):
    form = json.loads(text)
    for field in form['fields']:
        if field['id'] in PERSONAL_FIELDS:
            field.pop('default', None)
        if field['id'] == 'system_name':
            field['default'] = ''
    return json.dumps(form, ensure_ascii=False, indent=2)


if __name__ == '__main__':
    # Git clean filter: the working file keeps its defaults, commits never contain them.
    sys.stdout.buffer.write(public_form(sys.stdin.buffer.read().decode('utf-8-sig')).encode('utf-8'))
