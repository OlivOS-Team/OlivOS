# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   tests/test_release_ca.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   发布前离线校验产物中的 HTTPS 根证书包
'''

import os
import re
import ssl
import sys
import sysconfig
from pathlib import Path
from types import CodeType

import certifi
import requests


def test_host_dependency_rejects_stale_certifi(monkeypatch):
    import runpy
    from unittest.mock import patch

    from packaging.requirements import Requirement
    from setuptools.config.pyprojecttoml import read_configuration

    root = Path(__file__).resolve().parents[1]
    monkeypatch.chdir(root)
    project = read_configuration(str(root / 'pyproject.toml'), expand=False)['project']
    with patch('setuptools.setup') as setup:
        runpy.run_path('setup.py')
    for dependencies in (project['dependencies'], setup.call_args[1]['install_requires']):
        ca, = (r for r in map(Requirement, dependencies) if r.name == 'certifi')
        assert ca.marker is None
        assert '2020.6.20' not in ca.specifier
        assert '2026.11.20' in ca.specifier
        assert all(bound.operator == '>=' for bound in ca.specifier)


def packaged_pyinstaller_archive():
    from PyInstaller.archive.readers import CArchiveReader

    executable, = (path for path in Path('OlivOS-PKG').iterdir() if path.is_file() and path.name in (
        'OlivOS', 'OlivOS.exe', 'OlivOS_debug.exe',
    ))
    return CArchiveReader(str(executable))


def packaged_ca(build_type):
    # CLI 构建复用相同的 PyInstaller/Nuitka 产物布局。
    build_type = build_type.split('-', 1)[0]
    package = Path('OlivOS-PKG')
    if build_type == 'pack':
        relative = Path(sysconfig.get_path('purelib')).relative_to(sys.prefix)
        return (package / 'python' / relative / 'certifi' / 'cacert.pem').read_bytes()
    if build_type == 'nuitka':
        # 此目录是 Nuitka 生成单文件时实际压入的数据来源。
        bundle, = Path('dist').glob('*.dist/certifi/cacert.pem')
        return bundle.read_bytes()
    if build_type != 'pyinstaller':
        raise ValueError(f'无法检查未知构建类型：{build_type}')

    archive = packaged_pyinstaller_archive()
    # Python 3.7 构建使用 PyInstaller 5，归档名列表和提取结果与 6 不同。
    names = archive.contents() if hasattr(archive, 'contents') else archive.toc
    name, = (n for n in names if os.path.normpath(n) == os.path.normpath('certifi/cacert.pem'))
    data = archive.extract(name)
    return data[1] if isinstance(data, tuple) else data


def verify_release_identity(build_type):
    platform = os.environ.get('OLIVOS_RELEASE_PLATFORM')
    if not platform:
        return
    if build_type not in ('pyinstaller', 'pyinstaller-cli'):
        raise ValueError('Release identity requires a PyInstaller release artifact')

    expected = None
    tag = os.environ.get('GITHUB_REF_NAME', '')
    ref_type = os.environ.get('GITHUB_REF_TYPE')
    ci_build = ref_type == 'branch' and os.environ.get('GITHUB_ACTIONS') == 'true'
    version_pattern = r'(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}'
    supported_tag = ref_type == 'tag' and len(tag) <= 64 and re.fullmatch(
        version_pattern + r'(?:-beta\.[1-9][0-9]*)?', tag)
    if platform in ('windows-x64-gui', 'windows-arm64-gui', 'windows-x64-cli', 'windows-arm64-cli',
                    'linux-x64-cli', 'linux-arm64-cli', 'macos-x64-cli', 'macos-arm64-cli'):
        if supported_tag or ci_build:
            source = Path('OlivOS/core/info/infoAPI.py').read_text(encoding='utf-8')
            svn, = re.findall(r'^OlivOS_SVN[ \t]*=[ \t]*([0-9]+)[ \t]*(?:#.*)?$', source, flags=re.MULTILINE)
            if ci_build:
                version, = re.findall(r'''^OlivOS_Version[ \t]*=[ \t]*['"]([^'"]+)['"]''', source, flags=re.MULTILINE)
                if len(version) > 61 or not re.fullmatch(version_pattern, version):
                    raise ValueError('Invalid CI build version in infoAPI.py')
                tag = version + '-ci'
            expected = {'tag': tag, 'svn': int(svn), 'platform': platform}
            expected_build_type = 'pyinstaller-cli' if platform.startswith('windows-') and platform.endswith('-cli') \
                else 'pyinstaller'
            if build_type != expected_build_type:
                raise ValueError('Release platform variant does not match the build type')

    archive = packaged_pyinstaller_archive()
    pyz_name, = (name for name, entry in archive.toc.items() if entry[-1] == 'z')
    pyz = archive.open_embedded_archive(pyz_name)
    # 只比较编译后的常量赋值代码，不执行归档中的任何模块。
    if '_olivos_release_identity' not in pyz.toc:
        raise ValueError('Packaged release identity module is missing')
    code = pyz.extract('_olivos_release_identity')
    if (not isinstance(code, CodeType) or code != compile('IDENTITY = %r\n' % expected, code.co_filename,
                                                          'exec', dont_inherit=True)):
        raise ValueError(f'Packaged release identity does not match build identity: {expected!r}')
    print(f'Embedded release identity: {expected!r}: OK')


def release_verification_inputs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('OLIVOS_RELEASE_PLATFORM', 'windows-arm64-cli')
    monkeypatch.setenv('GITHUB_REF_TYPE', 'tag')
    monkeypatch.setenv('GITHUB_REF_NAME', '1.0.8-beta.10')
    monkeypatch.delenv('GITHUB_ACTIONS', raising=False)
    version = tmp_path / 'OlivOS/core/info/infoAPI.py'
    version.parent.mkdir(parents=True)
    version.write_text("OlivOS_Version = '1.0.8'\nOlivOS_SVN = 308\n", encoding='utf-8')
    return {'tag': '1.0.8-beta.10', 'svn': 308, 'platform': 'windows-arm64-cli'}


def test_packaged_release_metadata_rejects_wrong_identity_and_does_not_execute_code(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import pytest

    expected = release_verification_inputs(tmp_path, monkeypatch)
    module = '_olivos_release_identity'
    data = {}
    embedded = SimpleNamespace(toc=data, extract=data.__getitem__)
    archive = SimpleNamespace(toc={'ignored': (0, 0, 0, 0, 'x'), 'PYZ.pyz': (0, 0, 0, 0, 'z')},
                              open_embedded_archive=lambda name: embedded)
    monkeypatch.setattr(sys.modules[__name__], 'packaged_pyinstaller_archive', lambda: archive)

    def compile_identity(identity):
        data[module] = compile('IDENTITY = %r\n' % identity, module + '.py', 'exec', dont_inherit=True)

    with pytest.raises(ValueError, match='module is missing'):
        verify_release_identity('pyinstaller-cli')
    compile_identity(expected)
    verify_release_identity('pyinstaller-cli')
    with pytest.raises(ValueError, match='variant'):
        verify_release_identity('pyinstaller')

    for wrong in (dict(expected, tag='1.0.8-beta.9'), dict(expected, svn=307),
                  dict(expected, platform='windows-x64-cli'), None):
        compile_identity(wrong)
        with pytest.raises(ValueError, match='does not match'):
            verify_release_identity('pyinstaller-cli')

    data[module] = compile('IDENTITY = %r\nopen("marker", "w").close()\n' % expected, module + '.py', 'exec')
    with pytest.raises(ValueError, match='does not match'):
        verify_release_identity('pyinstaller-cli')
    assert not (tmp_path / 'marker').exists()

    for ref_type, tag in (('branch', '1.0.8'), ('tag', '1.0.8-rc.1')):
        monkeypatch.setenv('GITHUB_REF_TYPE', ref_type)
        monkeypatch.setenv('GITHUB_REF_NAME', tag)
        compile_identity(expected)
        with pytest.raises(ValueError, match='does not match'):
            verify_release_identity('pyinstaller-cli')
        compile_identity(None)
        verify_release_identity('pyinstaller-cli')

    monkeypatch.setenv('GITHUB_ACTIONS', 'true')
    monkeypatch.setenv('GITHUB_REF_TYPE', 'branch')
    monkeypatch.setenv('GITHUB_REF_NAME', '292/merge')
    with pytest.raises(ValueError, match='does not match'):
        verify_release_identity('pyinstaller-cli')
    compile_identity(dict(expected, tag='1.0.8-ci'))
    verify_release_identity('pyinstaller-cli')


def test_packaged_release_metadata_reads_real_pyz_archive_without_bootloader(tmp_path, monkeypatch):
    import pytest

    writers = pytest.importorskip('PyInstaller.archive.writers')
    readers = pytest.importorskip('PyInstaller.archive.readers')
    if not hasattr(readers.CArchiveReader, 'open_embedded_archive'):
        pytest.skip('Requires the release PyInstaller archive reader')

    expected = release_verification_inputs(tmp_path, monkeypatch)
    module = '_olivos_release_identity'
    filename = module + '.py'
    package = tmp_path / 'OlivOS-PKG'
    package.mkdir()
    pyz = tmp_path / 'PYZ.pyz'

    def write_archive(identity):
        bytecode = compile('IDENTITY = %r\n' % identity, filename, 'exec', dont_inherit=True)
        writers.ZlibArchiveWriter(str(pyz), [(module, filename, 'PYMODULE')], {module: bytecode})
        writers.CArchiveWriter(str(package / 'OlivOS.exe'), [('PYZ.pyz', str(pyz), False, 'z')], 'python311.dll')

    write_archive(expected)
    verify_release_identity('pyinstaller-cli')
    write_archive(dict(expected, platform='windows-arm64-gui'))
    with pytest.raises(ValueError, match='does not match'):
        verify_release_identity('pyinstaller-cli')


if __name__ == '__main__':
    pem = packaged_ca(sys.argv[1])
    if pem != Path(requests.certs.where()).read_bytes():
        sys.exit('产物的根证书包与构建时 Requests 的默认根证书包不符。')
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cadata=pem.decode('ascii'))
    if not context.get_ca_certs():
        sys.exit('产物中没有可用于 TLS 验证的根证书。')
    print(f'certifi {certifi.__version__}: OK')
    verify_release_identity(sys.argv[1])
