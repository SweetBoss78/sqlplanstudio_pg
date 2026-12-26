"""Shared utilities for DB monitoring and SQL tuning."""

from importlib import import_module

__all__ = ["connect_postgresql", "CsvUpload", "upload_csv_files"]


def __getattr__(name: str):
    """기존 DB 공개 API는 유지하되 해당 기능을 요청할 때만 로드한다."""
    modules = {
        "connect_postgresql": ".database",
        "CsvUpload": ".data_upload",
        "upload_csv_files": ".data_upload",
    }
    if name not in modules:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(modules[name], __name__), name)
    globals()[name] = value
    return value
