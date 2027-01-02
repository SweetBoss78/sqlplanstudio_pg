"""Static distribution audit; never starts the app, DB, or AI clients."""

import hashlib
import json
from pathlib import Path
import shutil
import sys

from build_info import ARCHIVE_NAME, DIST_NAME, SOURCE_URL
from privacy_check import find_private_data

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / 'dist' / DIST_NAME
EXECUTABLE = DIST / f'{DIST_NAME}.exe'
DENIED = {'db_connections.json', 'ai_profiles.json', 'ui_settings.json', 'db.env'}


def file_hash(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    if not EXECUTABLE.is_file():
        raise RuntimeError('Distribution EXE is missing.')
    files = [path for path in DIST.rglob('*') if path.is_file()]
    for path in files:
        relative = path.relative_to(DIST)
        parts = [part.lower() for part in relative.parts]
        if (path.name.lower() in DENIED or path.suffix.lower() == '.env'
                or any(part in {'dialoghistory', 'activitymonitor_log', 'logs', 'backups'} for part in parts)):
            raise RuntimeError('Private/runtime file found: ' + relative.as_posix())
        if 'sqlplanstudio_for_pg' in parts and 'data' in parts:
            raise RuntimeError('Application data directory must not be bundled.')
        if 'webengine' in relative.as_posix().lower():
            raise RuntimeError('WebEngine must not be bundled: ' + relative.as_posix())
    base = DIST / '_internal'
    required = ['sqlplanstudio_for_pg/resources/sample_queries.xml',
                'sqlplanstudio_for_pg/resources/sql_check_list_setting.json',
                'sqlplanstudio_for_pg/resources/basicinfoinput.json', 'common/themes.json',
                'postgast/pg_query.dll', 'postgast/pg_query.desc']
    for name in required:
        if not (base / name).is_file():
            raise RuntimeError('Required distribution resource missing: ' + name)
    form = json.loads((base / 'sqlplanstudio_for_pg/resources/basicinfoinput.json').read_text(encoding='utf-8'))
    for field in form['fields']:
        if field['id'] in {'requester', 'tuner', 'schema_name', 'module_name', 'sql_map_id'} and field.get('default'):
            raise RuntimeError('Personal form default found: ' + field['id'])
    for name in ('LICENSE.txt', 'THIRD_PARTY_NOTICES.md'):
        shutil.copyfile(ROOT / 'packaging' / name, DIST / name)
    private, checked = find_private_data(DIST, EXECUTABLE)
    if private:
        for label, name in private:
            print(f'PRIVATE DATA: {label} -> {name}')
        raise RuntimeError(f'Private data found in {len(private)} place(s); the ZIP was not created.')
    print(f'Privacy check passed: {checked} private values not found.')
    (DIST / 'README.txt').write_text(
        'Tuning Booster for PostgreSQL\n\n'
        'Extract the entire folder, then run ' + EXECUTABLE.name + '. Do not move the EXE alone.\n'
        'Python installation is not required. This package is for Windows x64.\n'
        'Document previews use native Qt widgets; Qt WebEngine is not included.\n\n'
        'No developer DB/AI profiles, credentials, UI settings, or execution logs are included.\n'
        'Register your own DB and AI profiles on first use.\n'
        'Settings, editable templates and logs: %LOCALAPPDATA%\\DBForge\\SQLPlanStudio\n'
        'Passwords/API keys are stored in Windows Credential Manager for the current Windows user.\n'
        'Updates must not overwrite or delete that per-user data directory.\n'
        'Sample SQL and default checklist/prompts are included as application resources.\n'
        'Free software under the GNU GPL version 3; see LICENSE.txt and THIRD_PARTY_NOTICES.md.\n'
        f'Source code: {SOURCE_URL}\n'
        'The EXE was built and checked statically; GUI/DB/AI functionality was not smoke-tested.\n', encoding='utf-8')
    files = [path for path in DIST.rglob('*') if path.is_file()]
    manifest = {'format': 1, 'audit': 'Static file/path audit; no GUI, DB, or AI execution',
                'files': [{'path': p.relative_to(DIST).as_posix(), 'size': p.stat().st_size,
                           'sha256': file_hash(p)}
                          for p in sorted(files)]}
    (ROOT / 'dist' / f'{DIST_NAME}-manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    print(f'Distribution audit passed: {len(files)} files; no local DB/AI profile or runtime data files.')
    if '--zip' in sys.argv:
        archive = shutil.make_archive(str(ROOT / 'dist' / ARCHIVE_NAME),
                                      'zip', root_dir=ROOT / 'dist', base_dir=DIST_NAME)
        print('ZIP ready: ' + archive)


if __name__ == '__main__':
    main()
