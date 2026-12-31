# -*- mode: python ; coding: utf-8 -*-

import sys
import os
import runpy
import subprocess
from pathlib import Path

block_cipher = None

is_windows = sys.platform.startswith('win')
is_linux = sys.platform.startswith('linux')
is_mac = sys.platform.startswith('darwin')
is_debug = os.getenv('OLIVOS_DEBUG') == '1'
is_cli = os.getenv('OLIVOS_CLI') == '1'

print(
    f"is_windows: {is_windows}\n"
    f"is_linux: {is_linux}\n"
    f"is_mac: {is_mac}\n"
    f"is_debug: {is_debug}\n"
    f"is_cli: {is_cli}\n"
)

# 将发行身份和频道写进 PYZ，不依赖运行环境、文件名或宿主机架构。
root = Path(SPECPATH)
identity_source = runpy.run_path(str(root / 'tools/build/release_identity.py'))['identity_source'](root, os.environ)
identity_module = Path(workpath) / '_olivos_release_identity.py'
if not identity_module.exists() or identity_module.read_text(encoding='utf-8') != identity_source:
    identity_module.write_text(identity_source, encoding='utf-8')

# Windows GUI release（console=False）由 hook.py 将 stdout/stderr 置空；CLI 与 debug 构建保留输出。
build_flags_source = 'HIDE_STDIO = %r\n' % (is_windows and not is_cli and not is_debug)
build_flags_module = Path(workpath) / '_olivos_build_flags.py'
if not build_flags_module.exists() or build_flags_module.read_text(encoding='utf-8') != build_flags_source:
    build_flags_module.write_text(build_flags_source, encoding='utf-8')

update_files = []
if is_windows and os.environ.get('OLIVOS_RELEASE_PLATFORM', '').startswith('windows-'):
    # 仅把文件替换助手放进发行包；OlivOS 本身继续以调用者权限启动。
    compiler = Path(os.environ['SystemRoot']) / 'Microsoft.NET/Framework/v4.0.30319/csc.exe'
    helper = Path(workpath) / 'OlivOS.Update.exe'
    subprocess.run([str(compiler), '/nologo', '/target:winexe', '/platform:anycpu', '/optimize+',
                    '/out:' + str(helper), str(root / 'tools/build/OlivOS.Update.cs')], check=True)
    update_files.append((str(helper), '.'))

a = Analysis(
    ['main.py'],
    pathex=['./', str(identity_module.parent)],
    binaries=[],
    datas=update_files,
    hiddenimports=[
        'olivos_booter',
        '_olivos_release_identity',
        '_olivos_build_flags',
        'websockets.legacy.auth',
        'websockets.legacy.client',
        'websockets.legacy.server',
        'cryptography',
        'cryptography.hazmat.primitives.asymmetric.ed25519'
    ],
    hookspath=['./hook'],
    runtime_hooks=['OlivOS/hook.py'] if is_cli else [],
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
