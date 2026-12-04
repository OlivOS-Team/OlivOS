# -*- mode: python ; coding: utf-8 -*-

block_cipher = None

a = Analysis(
    ['cli_main.py'],
    pathex=['./'],
    binaries=[],
    datas=[],
    hiddenimports=[
        'websockets.legacy.auth',
        'websockets.legacy.client',
        'websockets.legacy.server',
        'cryptography',
        'cryptography.hazmat.primitives.asymmetric.ed25519'
    ],
    hookspath=['./hook'],
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False
)
pyz = PYZ(
    a.pure,
    a.zipped_data,
    cipher=block_cipher
)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='OlivOS',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir='./runtime/',
    console=True,
    icon='resource/favoricon.ico'
)
