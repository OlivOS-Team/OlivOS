import json
import runpy
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import olivos_booter
from tools.build import nuitka_build


ROOT = Path(__file__).resolve().parents[1]


def run_pyinstaller_spec(workpath, specpath=ROOT):
    options = {}

    def analysis(*args, **kwargs):
        options.update(kwargs)
        return SimpleNamespace(pure=[], zipped_data=[], scripts=[], binaries=[], datas=[], zipfiles=[])

    namespace = runpy.run_path(str(ROOT / 'OlivOS.spec'), init_globals={
        'Analysis': analysis, 'PYZ': lambda *a, **k: None,
        'Splash': lambda *a, **k: SimpleNamespace(binaries=[]), 'EXE': lambda *a, **k: k,
        'SPECPATH': str(specpath), 'workpath': str(workpath),
    })
    return options, namespace['exe']


@pytest.mark.parametrize('system,cli,debug', [
    ('Windows', False, False), ('Windows', False, True), ('Windows', True, False),
    ('Linux', False, False), ('Darwin', False, False),
])
def test_pyinstaller_includes_booter_and_preserves_console_mode(monkeypatch, tmp_path, system, cli, debug):
    monkeypatch.setattr(sys, 'platform', {'Windows': 'win32', 'Linux': 'linux', 'Darwin': 'darwin'}[system])
    monkeypatch.setenv('OLIVOS_DEBUG', '1' if debug else '0')
    monkeypatch.setenv('OLIVOS_CLI', '1' if cli else '0')
    monkeypatch.delenv('OLIVOS_RELEASE_PLATFORM', raising=False)
    analysis, exe = run_pyinstaller_spec(tmp_path)
    assert 'olivos_booter' in analysis['hiddenimports']
    assert analysis['runtime_hooks'] == (['OlivOS/hook_pack_cli.py'] if cli else [])
    assert exe['console'] is (debug if system == 'Windows' and not cli else True)


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows installer compiler')
@pytest.mark.parametrize('kind', ['gui', 'cli'])
def test_windows_release_includes_separate_installer_without_elevating_app(tmp_path, monkeypatch, kind):
    monkeypatch.setenv('OLIVOS_RELEASE_PLATFORM', 'windows-x64-' + kind)
    monkeypatch.setenv('OLIVOS_CLI', '1' if kind == 'cli' else '0')
    analysis, exe = run_pyinstaller_spec(tmp_path)
    helper = tmp_path / 'OlivOS.Update.exe'
    assert (str(helper), '.') in analysis['datas']
    with helper.open('rb') as stream:
        assert stream.read(2) == b'MZ'
    assert not exe.get('uac_admin')


@pytest.fixture
def simulated_pyinstaller(monkeypatch, tmp_path):
    project = tmp_path / 'source'
    version = project / 'OlivOS/core/info/infoAPI.py'
    version.parent.mkdir(parents=True)
    version.write_text("OlivOS_Version = '9.9.9'\nOlivOS_SVN = 701\n", encoding='utf-8')
    generator = project / 'tools/build/release_identity.py'
    generator.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / 'tools/build/release_identity.py', generator)
    for channel, tag in [('latest', 'v1.0.8'), ('beta', 'preview/candidate')]:
        (project / (channel + '.json')).write_text(json.dumps({
            'channel': channel, 'tag': tag, 'version': '9.9.9', 'svn': 701,
        }), encoding='utf-8')
    output = tmp_path / 'build'
    output.mkdir()

    def build(ref_type, tag, target, *, actions=False):
        monkeypatch.setenv('GITHUB_ACTIONS', 'true' if actions else 'false')
        monkeypatch.setenv('GITHUB_REF_TYPE', ref_type)
        monkeypatch.setenv('GITHUB_REF_NAME', tag)
        monkeypatch.setenv('OLIVOS_RELEASE_PLATFORM', target)
        # 仅模拟元数据，不为每个矩阵项调用 Windows 编译器。
        with patch('subprocess.run'):
            analysis, _ = run_pyinstaller_spec(output, project)
        module = '_olivos_release_identity'
        assert module in analysis['hiddenimports']
        generated = runpy.run_path(str(Path(analysis['pathex'][-1]) / (module + '.py')))
        monkeypatch.setitem(sys.modules, module, SimpleNamespace(**generated))

    return build


@pytest.mark.parametrize('actions,ref_type,name,version,channel', [
    (True, 'tag', 'v1.0.8', 'v1.0.8', 'latest'),
    (True, 'tag', 'preview/candidate', 'preview/candidate', 'beta'),
    (True, 'branch', '292/merge', '9.9.9-ci', 'ci'),
])
@pytest.mark.parametrize('target', [
    'windows-x64-gui', 'windows-x64-cli', 'windows-arm64-gui', 'windows-arm64-cli',
    'linux-x64-cli', 'linux-arm64-cli', 'macos-x64-cli', 'macos-arm64-cli',
])
def test_pyinstaller_bakes_release_tag_code_svn_and_matrix_target(
        monkeypatch, simulated_pyinstaller, target, actions, ref_type, name, version, channel):
    simulated_pyinstaller(ref_type, name, target, actions=actions)
    monkeypatch.setenv('GITHUB_REF_NAME', '2.0.0')
    monkeypatch.setenv('OLIVOS_RELEASE_PLATFORM', 'windows-x86-gui')
    monkeypatch.setattr(sys, 'platform', 'linux' if target.startswith('windows') else 'win32')
    monkeypatch.setattr(sys, 'argv', ['renamed.exe', '--no-gui'])
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    expected = {'tag': version, 'svn': 701, 'platform': target}
    observed = olivos_booter.release_identity()
    assert observed == expected
    assert olivos_booter.release_channel() == channel
    observed['tag'] = '2.0.0'
    assert olivos_booter.release_identity() == expected


@pytest.mark.parametrize('channel, suffix', [('latest', 'rc'), ('beta', 'beta')])
def test_tagged_build_follows_manifest_without_core_version_change(
        tmp_path, monkeypatch, simulated_pyinstaller, channel, suffix):
    manifest = tmp_path / 'source' / (channel + '.json')
    data = json.loads(manifest.read_text(encoding='utf-8'))
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    for number in (2, 10):
        tag = f"{data['version']}-{suffix}.{number}"
        manifest.write_text(json.dumps(dict(data, tag=tag)), encoding='utf-8')
        simulated_pyinstaller('tag', tag, 'linux-x64-cli', actions=True)
        monkeypatch.delenv('GITHUB_REF_NAME')
        assert olivos_booter.release_identity()['tag'] == tag
        assert olivos_booter.release_channel() == channel


@pytest.mark.parametrize('ref_type,tag,target,actions', [
    ('branch', '1.0.8', 'windows-x64-gui', False),
    ('branch', '292/merge', '', True),
    ('branch', 'main', 'windows-x86-gui', True),
    ('tag', '1.0.8', '', True),
    ('tag', '1.0.8', 'windows-x86-gui', True),
    ('tag', '1.0.8-rc.1', 'windows-x64-gui', True),
])
def test_pyinstaller_development_build_does_not_reuse_release_identity(
    monkeypatch, simulated_pyinstaller, ref_type, tag, target, actions,
):
    simulated_pyinstaller('tag', 'v1.0.8', 'windows-x64-gui')
    monkeypatch.setattr(sys, 'frozen', False, raising=False)
    assert olivos_booter.release_identity() is None
    monkeypatch.setattr(sys, 'frozen', True)
    assert olivos_booter.release_identity() == {'tag': 'v1.0.8', 'svn': 701, 'platform': 'windows-x64-gui'}
    simulated_pyinstaller(ref_type, tag, target, actions=actions)
    assert olivos_booter.release_identity() is None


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
