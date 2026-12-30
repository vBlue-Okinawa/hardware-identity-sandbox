# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the one-file, windowed Windows executable.

Build from the project root with:
    .venv\\Scripts\\python.exe -m PyInstaller --noconfirm --clean HWIdentitySandbox.spec
or run scripts\\build.ps1.
"""

a = Analysis(
    ['packaging/launcher.py'],
    pathex=['src'],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='HWIdentitySandbox',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version='packaging/version_info.txt',
)
