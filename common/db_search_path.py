"""Parameter-bound session search_path, without changing role/database settings."""

SET_SEARCH_PATH_SQL = "SELECT pg_catalog.set_config('search_path', %s, false)"
