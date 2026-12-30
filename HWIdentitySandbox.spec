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
    datas=[
        ('src/hw_identity_sandbox/ui/assets', 'hw_identity_sandbox/ui/assets'),
        ('src/hw_identity_sandbox/resources/app.ico', 'hw_identity_sandbox/resources'),
    ],
    # backup_crypto imports these lazily for passphrase backups, so name them
    # explicitly to make sure PyInstaller bundles the AES-GCM/scrypt backend.
    hiddenimports=[
        'cryptography.exceptions',
        'cryptography.hazmat.primitives.ciphers.aead',
        'cryptography.hazmat.primitives.kdf.scrypt',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # The runtime uses only the standard library modules imported by the app.
    # Excluding unused heavy modules keeps the one-file executable smaller.
    excludes=[
        'unittest', 'doctest', 'pydoc', 'pydoc_data', 'test', 'lib2to3',
        'email', 'http', 'xml', 'xmlrpc', 'html', 'ftplib', 'imaplib',
        'smtplib', 'poplib', 'nntplib', 'telnetlib', 'webbrowser',
        'socketserver', 'wsgiref', 'sqlite3', 'multiprocessing', 'concurrent',
        'venv', 'ensurepip', 'idlelib', 'turtle', 'turtledemo', 'distutils',
        'setuptools', 'pkg_resources',
    ],
    noarchive=False,
    optimize=1,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='HWIdentitySandbox',
    icon='src/hw_identity_sandbox/resources/app.ico',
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
