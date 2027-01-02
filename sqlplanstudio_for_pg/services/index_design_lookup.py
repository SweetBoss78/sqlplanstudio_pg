"""Read-only lookups for the AI index design: changeable indexes and the recorded access paths."""

from common.db_objects import _connect

from .auto_tuning.index_proposal import INDEX_DETAILS, index_information
from .sql_history_usage import fetch_column_usage
from .stat_usage import fetch_stat_usage


def fetch_index_table(profile, selected):
    """The table as the index proposal check expects it."""
    with _connect(profile) as connection, connection.cursor() as cursor:
        cursor.execute(INDEX_DETAILS, (selected.oid,))
        return {'relation_schema': selected.schema, 'relation_name': selected.name, 'kind': selected.kind,
                **index_information(cursor.fetchall())}


def fetch_sql_access_paths(profile, selected, progress=lambda text: None, interrupted=lambda: False):
    """ACCESS PATH (SQL) only: no plans are made, and table and column statistics are left out."""
    known = {'target': {'oid': selected.oid}, 'table': {}, 'column_metadata': {}}
    data = fetch_stat_usage(profile, selected.display_name, progress, interrupted, base_snapshot=known)
    return fetch_column_usage(profile, data, progress, interrupted)
