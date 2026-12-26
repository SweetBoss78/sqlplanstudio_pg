"""Consistent PostgreSQL-oriented scalar and array text for result views/copy."""
import json


def _json_default(value):
    # Psycopg's standard JSON loader uses Python primitives. Preserve useful
    # text if an application has installed a custom JSON loader (e.g. Decimal).
    return str(value)


def postgres_value_text(value, *, type_oid=None):
    if value is None:
        return 'NULL'
    if type_oid in (114, 3802):  # json / jsonb, including JSON arrays.
        return json.dumps(value, ensure_ascii=False, default=_json_default)
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, default=_json_default)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return '\\x' + bytes(value).hex()
    if isinstance(value, (list, tuple)):
        def element(item):
            if isinstance(item, (list, tuple)):
                return postgres_value_text(item)
            if item is None:
                return 'NULL'
            text = postgres_value_text(item)
            if (not text or text.upper() == 'NULL' or
                    any(char in text for char in ',{}"\\') or any(char.isspace() for char in text)):
                return '"' + text.replace('\\', '\\\\').replace('"', '\\"') + '"'
            return text
        return '{' + ','.join(element(item) for item in value) + '}'
    return str(value)


def query_cell_text(result, row, column):
    types = getattr(result, 'type_oids', ())
    return postgres_value_text(result.rows[row][column],
                               type_oid=types[column] if column < len(types) else None)
