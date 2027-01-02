# -*- mode: python ; coding: utf-8 -*-
"""Allowlist-based onedir build. Never collect application data or logs."""
from pathlib import Path
import sys
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, copy_metadata

root = Path(SPECPATH)
sys.path.insert(0, str(root / 'packaging'))
from build_info import DIST_NAME, windows_version_info
from public_form import public_form
resources = root / 'sqlplanstudio_for_pg' / 'resources'
destination = 'sqlplanstudio_for_pg/resources'
datas = []
for directory in ('locales', 'fonts', 'tabler', 'mascot'):
    datas.append((str(resources / directory), destination + '/' + directory))
for path in resources.iterdir():
    if path.suffix in ('.svg', '.ico'):
        datas.append((str(path), destination))
for name in ('sample_queries.xml', 'sql_check_list_setting.json', 'sql_rewrite_prompts.xml',
             'ai_index_design_prompts.xml', 'report_text.json'):
    datas.append((str(resources / name), destination))

# Report form definitions may contain developer-specific default values.
form = public_form((resources / 'basicinfoinput.json').read_text(encoding='utf-8'))
staging = root / 'build' / 'sqlplanstudio_defaults'
staging.mkdir(parents=True, exist_ok=True)
form_path = staging / 'basicinfoinput.json'
form_path.write_text(form, encoding='utf-8')
datas.append((str(form_path), destination))
datas.extend([(str(root / 'common' / 'locales'), 'common/locales'),
              (str(root / 'common' / 'resources'), 'common/resources'),
              (str(root / 'common' / 'themes.json'), 'common')])
for distribution in ('PySide6-Essentials', 'shiboken6',
                     'psycopg', 'psycopg-binary', 'markdown-it-py', 'postgast', 'protobuf'):
    datas.extend(copy_metadata(distribution))
# The SQL parser reads its message descriptor from a data file at import time.
datas.extend(collect_data_files('postgast', includes=['*.desc']))

a = Analysis([str(root / 'packaging' / 'sqlplanstudio_entry.py')], pathex=[str(root)],
             binaries=collect_dynamic_libs('postgast'), datas=datas,
             hiddenimports=['google._upb._message'], hookspath=[],
             hooksconfig={}, runtime_hooks=[], excludes=['tkinter', 'PyQt6', 'PyQt5',
                 'common.ui_html_preview', 'PySide6.QtQuickWidgets', 'PySide6.QtQuick', 'PySide6.QtQml'],
             noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=DIST_NAME,
          version=windows_version_info(),
          debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
          console=False, icon=str(resources / 'sqlplanstudio.ico'))
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name=DIST_NAME)
