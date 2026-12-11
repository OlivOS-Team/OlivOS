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
import ssl
import sys
import sysconfig
from pathlib import Path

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

    from PyInstaller.archive.readers import CArchiveReader

    executable, = (path for path in package.iterdir() if path.is_file() and path.name in (
        'OlivOS', 'OlivOS.exe', 'OlivOS_debug.exe',
    ))
    archive = CArchiveReader(str(executable))
    # Python 3.7 构建使用 PyInstaller 5，归档名列表和提取结果与 6 不同。
    names = archive.contents() if hasattr(archive, 'contents') else archive.toc
    name, = (n for n in names if os.path.normpath(n) == os.path.normpath('certifi/cacert.pem'))
    data = archive.extract(name)
    return data[1] if isinstance(data, tuple) else data


if __name__ == '__main__':
    pem = packaged_ca(sys.argv[1])
    if pem != Path(requests.certs.where()).read_bytes():
        sys.exit('产物的根证书包与构建时 Requests 的默认根证书包不符。')
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cadata=pem.decode('ascii'))
    if not context.get_ca_certs():
        sys.exit('产物中没有可用于 TLS 验证的根证书。')
    print(f'certifi {certifi.__version__}: OK')
