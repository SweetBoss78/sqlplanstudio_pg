"""Where an automatically saved tuning report goes, and what it is called."""

from datetime import datetime
from pathlib import Path
import sys
import tempfile

from common.i18n import msg

from ..paths import PACKAGE_DIRECTORY
from .auto_tuning.settings import load_tuning_settings


FOLDER_NAME = 'TuningReports'


def program_directory() -> Path:
    """The folder holding the EXE, or run_tuningbooster.bat when run from source."""
    return Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else PACKAGE_DIRECTORY.parent


def default_report_folder() -> Path:
    return program_directory() / FOLDER_NAME


def report_folder(settings_path: Path) -> Path:
    """The folder chosen in the AI tuning window, or the default one."""
    chosen = load_tuning_settings(settings_path).report_folder
    return Path(chosen) if chosen else default_report_folder()


def past_report_folder(settings) -> Path | None:
    """Where the AI may look for earlier tuning reports; None when it should not."""
    if not settings.use_past_reports:
        return None
    return Path(settings.past_folder) if settings.past_folder else default_report_folder()


def default_report_name() -> str:
    return msg('튜닝결과서') + datetime.now().strftime('_%Y%m%d_%H%M%S')


def prepare_report_folder(folder: Path) -> None:
    """Create the folder and prove that a file can be written there; raises OSError."""
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryFile(dir=folder):
        pass


def available_path(folder: Path, name: str) -> Path:
    """Never an existing file: a number is added instead."""
    path, number = folder / f'{name}.html', 1
    while path.exists():
        number += 1
        path = folder / f'{name}_{number}.html'
    return path
