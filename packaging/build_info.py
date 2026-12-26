"""Version-derived names shared by the spec and the distribution audit."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sqlplanstudio_for_pg.product import PRODUCT_NAME, VERSION

DIST_NAME = f'sqlplanstudio_pg_v{VERSION}'
ARCHIVE_NAME = DIST_NAME
SOURCE_URL = 'https://github.com/SweetBoss78/sqlplanstudio_pg'


def windows_version_info():
    """Details shown in the EXE's Windows file properties."""
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo)
    numbers = tuple(([int(part) for part in VERSION.split('.')] + [0] * 4)[:4])
    fields = {'CompanyName': 'Sweet Data Story', 'FileDescription': PRODUCT_NAME, 'FileVersion': VERSION,
              'InternalName': 'SQLPlanStudio', 'OriginalFilename': DIST_NAME + '.exe',
              'ProductName': PRODUCT_NAME, 'ProductVersion': VERSION}
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
        kids=[StringFileInfo([StringTable('040904B0', [StringStruct(*item) for item in fields.items()])]),
              VarFileInfo([VarStruct('Translation', [0x0409, 1200])])])
