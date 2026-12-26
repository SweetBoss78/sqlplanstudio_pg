"""Minimal metadata shared by Choice checking and explanations."""

import json


def checker_object(info):
    columns, indexes = [], []
    for section in info.sections:
        for row in section.rows:
            values = dict(zip(section.headers, row))
            if section.title == 'Column':
                columns.append({'column_name': values['Column'], 'data_type': values['Type'],
                                'nullable': values['Nullable']})
            elif section.title == 'Index':
                indexes.append(values['Definition'])
    return {'table_name': info.selected.display_name, 'columns': columns, 'index_defs': indexes}


def metadata_payload(text):
    return json.loads(text) if text else {'tables': []}
