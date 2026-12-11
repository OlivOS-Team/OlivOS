# -*- mode: python ; coding: utf-8 -*-

import sys
import os
import re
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

# 发行矩阵的身份写进 PYZ，不依赖运行环境、文件名或宿主机架构。
release_platform = os.getenv('OLIVOS_RELEASE_PLATFORM', '')
ref_type = os.getenv('GITHUB_REF_TYPE')
release_tag = os.getenv('GITHUB_REF_NAME', '') if ref_type == 'tag' else ''
ci_build = ref_type == 'branch' and os.getenv('GITHUB_ACTIONS') == 'true'
version_pattern = r'(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}'
release_identity = None
if release_platform in {
    'windows-x64-gui', 'windows-arm64-gui', 'windows-x64-cli', 'windows-arm64-cli',
    'linux-x64-cli', 'linux-arm64-cli', 'macos-x64-cli', 'macos-arm64-cli',
} and (ci_build or (len(release_tag) <= 64 and re.fullmatch(version_pattern + r'(?:-beta\.[1-9][0-9]*)?', release_tag))):
    code = (Path(SPECPATH) / 'OlivOS/core/info/infoAPI.py').read_text(encoding='utf-8')
    svn = re.search(r'^OlivOS_SVN[ \t]*=[ \t]*([0-9]+)[ \t]*(?:#.*)?$', code, re.MULTILINE)
    if svn is None:
        raise ValueError('Cannot read the release SVN from infoAPI.py')
    if ci_build:
        version = re.search(r'''^OlivOS_Version[ \t]*=[ \t]*['"]([^'"]+)['"]''', code, re.MULTILINE)
        if version is None or len(version[1]) > 61 or not re.fullmatch(version_pattern, version[1]):
            raise ValueError('Cannot read the CI build version from infoAPI.py')
        release_tag = version[1] + '-ci'
    release_identity = {'tag': release_tag, 'svn': int(svn[1]), 'platform': release_platform}
elif release_platform and os.getenv('GITHUB_REF_TYPE') == 'tag':
    print(f'Self-update identity not supported for tag {release_tag!r}, target {release_platform!r}')

identity_module = Path(workpath) / '_olivos_release_identity.py'
identity_source = 'IDENTITY = %r\n' % release_identity
if not identity_module.exists() or identity_module.read_text(encoding='utf-8') != identity_source:
    identity_module.write_text(identity_source, encoding='utf-8')

a = Analysis(
    ['main.py'],
    pathex=['./', str(identity_module.parent)],
    binaries=[],
    datas=[],
    hiddenimports=[
        'olivos_booter',
        '_olivos_release_identity',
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
