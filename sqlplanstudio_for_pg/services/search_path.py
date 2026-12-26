"""Read search-path choices and attach a runtime-only session override."""

from dataclasses import dataclass, fields
from common.db_profiles import PostgreSQLProfile


@dataclass(frozen=True, slots=True)
class SessionProfile(PostgreSQLProfile):
    search_path: str | None = None


def session_profile(profile, search_path):
    if profile is None or search_path is None:
        return profile
    return SessionProfile(**{field.name: getattr(profile, field.name)
                             for field in fields(PostgreSQLProfile)}, search_path=search_path)


def prioritized_search_path(selected, schemas):
    """Move the selected schema first, retaining the other effective entries."""
    ordered = list(dict.fromkeys([selected, *schemas]))
    return ', '.join('"' + schema.replace('"', '""') + '"' for schema in ordered)


def read_search_paths(profile, *, on_server_version=None, on_execution_settings=None):
    import psycopg
    with psycopg.connect(**profile.connection_parameters(), connect_timeout=10, autocommit=True,
                        options='-c default_transaction_read_only=on -c statement_timeout=10000') as connection:
        if on_server_version is not None:
            on_server_version(connection.info.server_version)
        with connection.cursor() as cursor:
            cursor.execute("""SELECT pg_catalog.current_setting('search_path'),
                                     pg_catalog.current_schema(),
                                     pg_catalog.current_schemas(false)""")
            default, current_schema, schemas = cursor.fetchone()
            if on_execution_settings is not None:
                from common.sql_execution_options import BY_NAME, CATALOG_SQL, catalog_values
                cursor.execute(CATALOG_SQL, (list(BY_NAME),))
                values = catalog_values(cursor.fetchall())
                if 'statement_timeout' in values:
                    # The metadata connection uses 10s; disposable SQL execution
                    # connections explicitly start with statement_timeout=0.
                    values['statement_timeout']['value'] = '0ms'
                on_execution_settings(values)
            # PostgreSQL resolves $user and skips missing/inaccessible schemas,
            # preserving the configured search order (no alphabetical sorting).
            return default, current_schema, list(schemas)
