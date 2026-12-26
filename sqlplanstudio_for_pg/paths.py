"""Application paths, preserving development locations outside frozen builds."""

from pathlib import Path
import sys

from common.app_paths import editable_resource, user_data_directory

PACKAGE_DIRECTORY = Path(__file__).resolve().parent
DATA_DIRECTORY = user_data_directory('SQLPlanStudio', PACKAGE_DIRECTORY)
SETTINGS_PATH = DATA_DIRECTORY / 'ui_settings.json'
LOG_DIRECTORY = (DATA_DIRECTORY / 'logs' if getattr(sys, 'frozen', False)
                 else PACKAGE_DIRECTORY / 'logs') / 'sql_execution'


def editable_resource_path(name):
    return editable_resource(PACKAGE_DIRECTORY / 'resources' / name, DATA_DIRECTORY)
