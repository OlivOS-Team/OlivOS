import runpy
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from tools.build import nuitka_build


ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('system,cli,debug', [
    ('Windows', False, False), ('Windows', False, True), ('Windows', True, False),
    ('Linux', False, False), ('Darwin', False, False),
])
def test_pyinstaller_includes_booter_and_preserves_console_mode(monkeypatch, system, cli, debug):
    monkeypatch.setattr(sys, 'platform', {'Windows': 'win32', 'Linux': 'linux', 'Darwin': 'darwin'}[system])
    monkeypatch.setenv('OLIVOS_DEBUG', '1' if debug else '0')
    monkeypatch.setenv('OLIVOS_CLI', '1' if cli else '0')
    analyses = []

    def analysis(*args, **kwargs):
        analyses.append(kwargs)
        return SimpleNamespace(pure=[], zipped_data=[], scripts=[], binaries=[], datas=[], zipfiles=[])

    namespace = runpy.run_path(str(ROOT / 'OlivOS.spec'), init_globals={
        'Analysis': analysis, 'PYZ': lambda *a, **k: None,
        'Splash': lambda *a, **k: SimpleNamespace(binaries=[]), 'EXE': lambda *a, **k: k,
    })
    assert 'olivos_booter' in analyses[0]['hiddenimports']
    assert analyses[0]['runtime_hooks'] == (['OlivOS/hook_pack_cli.py'] if cli else [])
    assert namespace['exe']['console'] is (debug if system == 'Windows' and not cli else True)


@pytest.mark.parametrize('cli', [False, True])
def test_nuitka_includes_booter_and_preserves_cli_mode(monkeypatch, cli):
    monkeypatch.setattr(nuitka_build, 'cli_mode', cli)
    plan = nuitka_build.BuildPlan(1, False, 'test', None, None)
    command = nuitka_build.build_command(plan, [])
    assert '--include-module=olivos_booter' in command
    assert '--windows-console-mode=%s' % ('force' if cli else 'attach') in command
    assert ('--force-runtime-environment-variable=OLIVOS_CLI=1' in command) is cli


def test_pip_includes_booter_without_replacing_packages(monkeypatch):
    from setuptools.config.pyprojecttoml import read_configuration

    monkeypatch.chdir(ROOT)
    config = read_configuration(str(ROOT / 'pyproject.toml'), expand=False)
    with patch('setuptools.setup') as setup:
        runpy.run_path(str(ROOT / 'setup.py'))
    assert config['tool']['setuptools']['py-modules'] == ['olivos_booter']
    assert setup.call_args[1]['py_modules'] == ['olivos_booter']
    assert {'OlivOS', 'OlivOS.core', 'OlivOS.adapter', 'OlivOS.webUI'} <= set(setup.call_args[1]['packages'])
    assert setup.call_args[1]['entry_points']['console_scripts'] == ['olivos = OlivOS.core.boot.bootCLIAPI:main']


@pytest.mark.parametrize('platform_name', ['windows', 'linux', 'macos'])
def test_workflows_deliver_pack_booter(platform_name):
    text = (ROOT / '.github/workflows' / ('build-task-%s.yml' % platform_name)).read_text(encoding='utf-8')
    if platform_name == 'windows':
        assert 'cp ./olivos_booter.py ./OlivOS-PKG/' in text
    else:
        assert './main.py ./olivos_booter.py ./OlivOS-PKG/' in text
    assert './tests/test_release_ca.py' in text
