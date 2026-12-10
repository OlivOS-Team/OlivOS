# -*- mode: python ; coding: utf-8 -*-

import sys
import os

sys.path.insert(0, SPECPATH)
from tools.build.build_identity import prepare_build_info

block_cipher = None

is_windows = sys.platform.startswith('win')
is_linux = sys.platform.startswith('linux')
is_mac = sys.platform.startswith('darwin')
is_debug = os.getenv('OLIVOS_DEBUG') == '1'
is_cli = os.getenv('OLIVOS_CLI') == '1'
prepare_build_info('pyinstaller', cli=is_cli, debug=is_debug, root=SPECPATH)

print(
    f"is_windows: {is_windows}\n"
    f"is_linux: {is_linux}\n"
    f"is_mac: {is_mac}\n"
    f"is_debug: {is_debug}\n"
    f"is_cli: {is_cli}\n"
)

a = Analysis(
    ['main.py'],
    pathex=['./'],
    binaries=[],
    datas=[],
    hiddenimports=[
        'olivos_booter',
        'olivos_build_info',
        'websockets.legacy.auth',
        'websockets.legacy.client',
        'websockets.legacy.server',
        'cryptography',
        'cryptography.hazmat.primitives.asymmetric.ed25519'
    ],
    hookspath=['./hook'],
    runtime_hooks=['OlivOS/hook_pack_cli.py'] if is_cli else [],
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
if is_windows and not is_cli:
    splash = Splash(
        './resource/intro.jpg',
        binaries=a.binaries,
        datas=a.datas,
        text_pos=None,
        text_size=12,
        minify_script=True,
        always_on_top=True,
    )
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.zipfiles,
        a.datas,
        splash,
        splash.binaries,
        [],
        name='OlivOS',
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=True,
        upx_exclude=[],
        runtime_tmpdir='./runtime/',
        console=is_debug,
        icon='resource/favoricon.ico'
    )
else:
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
        runtime_tmpdir='./',
        console=True,
        icon='resource/favoricon.ico'
    )
