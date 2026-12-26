"""Separate bundled read-only resources from per-user writable data."""

import os
from pathlib import Path
import sys


def user_data_directory(app_name: str, source_directory: Path) -> Path:
    if not getattr(sys, 'frozen', False):
        return source_directory / 'data'
    base = Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData' / 'Local'))
    return base / 'DBForge' / app_name


def editable_resource(source: Path, data_directory: Path) -> Path:
    if not getattr(sys, 'frozen', False):
        return source
    target = data_directory / 'resources' / source.name
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        # Exclusive creation preserves an existing user's customized template.
        content = source.read_bytes()
        try:
            with target.open('xb') as stream:
                stream.write(content)
        except FileExistsError:
            pass
    return target
