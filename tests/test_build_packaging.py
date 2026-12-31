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
    assert '_olivos_build_flags' in analysis['hiddenimports']
    assert analysis['runtime_hooks'] == (['OlivOS/hook.py'] if cli else [])
    flags = runpy.run_path(str(tmp_path / '_olivos_build_flags.py'))
    assert flags['HIDE_STDIO'] is (system == 'Windows' and not cli and not debug)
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
    assert {'OlivOS', 'OlivOS.core', 'OlivOS.adapter', 'OlivOS.webUI'} <= set(setup.call_args[1]['packages'])
    assert set(setup.call_args[1]) == {'packages', 'include_package_data', 'package_data'}
    assert config['project']['scripts']['olivos'] == 'OlivOS.core.boot.bootCLIAPI:main'
    assert config['project']['requires-python'] == '>=3.7'


def test_pyproject_metadata_uses_spdx_license_without_duplicates():
    from setuptools.config.pyprojecttoml import read_configuration

    config = read_configuration(str(ROOT / 'pyproject.toml'), expand=False)
    project = config['project']
    assert project['license'] == 'AGPL-3.0-only'
    assert project['license-files'] == ['LICENSE']
    assert 'License :: OSI Approved :: GNU Affero General Public License v3' not in project['classifiers']
    assert 'Operating System :: OS Independent' in project['classifiers']
    assert 'setuptools>=77' in config['build-system']['requires']


def _dependency_environment(python_version, *, python_full_version=None, sys_platform='linux',
                            platform_machine='x86_64', implementation='CPython'):
    return {
        'python_version': python_version,
        'python_full_version': python_full_version or '%s.0' % python_version,
        'sys_platform': sys_platform,
        'os_name': 'nt' if sys_platform == 'win32' else 'posix',
        'platform_machine': platform_machine,
        'platform_python_implementation': implementation,
    }


def _active_dependency_specs(requirements, environment):
    from packaging.markers import default_environment
    from packaging.requirements import Requirement

    marker_environment = default_environment()
    marker_environment.update(environment)
    active = {}
    for raw in requirements:
        requirement = Requirement(raw)
        if requirement.marker is not None and not requirement.marker.evaluate(marker_environment):
            continue
        active.setdefault(requirement.name.lower(), []).append(str(requirement.specifier))
    return active


def test_dependency_markers_cover_legacy_and_modern_pythons():
    from setuptools.config.pyprojecttoml import read_configuration

    project = read_configuration(str(ROOT / 'pyproject.toml'), expand=False)['project']
    dependencies = project['dependencies']
    assert set(project['optional-dependencies']) == {'build', 'dev', 'extend', 'nuitka', 'pack', 'pyinstaller', 'test'}
    assert {
        'Programming Language :: Python :: 3.7',
        'Programming Language :: Python :: 3.10',
        'Programming Language :: Python :: 3.11',
        'Programming Language :: Python :: 3.12',
        'Programming Language :: Python :: 3.13',
        'Programming Language :: Python :: 3.14',
        'Programming Language :: Python :: 3.15',
    } <= set(project['classifiers'])

    py37_win = _active_dependency_specs(dependencies, _dependency_environment(
        '3.7', python_full_version='3.7.5', sys_platform='win32', platform_machine='AMD64'))
    assert '==2.0.2' in py37_win['flask']
    assert '==2.2.5' not in py37_win['flask']
    assert py37_win['werkzeug'] == ['==2.2.2']
    assert 'gevent' not in py37_win
    assert '==3.4.8' in py37_win['cryptography']
    assert py37_win['pillow'] == ['==9.3.0']
    assert py37_win['setuptools'] == ['<82']
    assert py37_win['pywin32'] == ['']
    assert 'pywin32-ctypes' not in py37_win

    py310 = _active_dependency_specs(dependencies, _dependency_environment('3.10'))
    assert py310['pillow'] == ['==9.3.0']
    assert 'gevent' not in py310
    assert py310['setuptools'] == ['<82']
    assert py310['cryptography'] == ['']
    assert '==2.0.2' not in py310['flask']
    assert '==2.2.5' in py310['flask']
    assert py310['werkzeug'] == ['==2.2.2']
    assert 'pywin32' not in py310

    py311 = _active_dependency_specs(dependencies, _dependency_environment('3.11'))
    assert py311['pillow'] == ['==9.3.0']
    assert 'gevent' not in py311
    assert py311['setuptools'] == ['<82']
    assert '==2.2.5' in py311['flask']
    assert py311['werkzeug'] == ['==2.2.2']
    assert 'pywin32' not in py311

    py313 = _active_dependency_specs(dependencies, _dependency_environment('3.13'))
    assert '==2.2.5' in py313['flask']
    assert py313['werkzeug'] == ['==2.2.2']

    py314 = _active_dependency_specs(dependencies, _dependency_environment('3.14'))
    assert '==2.2.5' in py314['flask']
    assert py314['werkzeug'] == ['==2.3.8']

    py315 = _active_dependency_specs(dependencies, _dependency_environment('3.15'))
    assert py315['pillow'] == ['>=12.3.0']
    assert 'gevent' not in py315
    assert py315['setuptools'] == ['']
    assert '==2.2.5' in py315['flask']
    assert py315['werkzeug'] == ['==2.3.8']

    pypy_win = _active_dependency_specs(dependencies, _dependency_environment(
        '3.11', sys_platform='win32', platform_machine='AMD64', implementation='PyPy'))
    assert pypy_win['pillow'] == ['>=11.2.1', '==12.3.0']
    assert 'gevent' not in pypy_win
    assert pypy_win['psutil'] == ['', '==7.2.2']
    assert pypy_win['cryptography'] == ['', '==50.0.1']
    assert pypy_win['brotli'] == ['', '==1.2.1']
    assert pypy_win['pywin32-ctypes'] == ['']
    assert 'pywin32' not in pypy_win
    assert 'pyjson5' not in pypy_win
    assert 'pywebview' not in pypy_win
    assert 'grpcio' not in pypy_win
    assert 'grpcio-tools' not in pypy_win

    arm64_py37 = _active_dependency_specs(dependencies, _dependency_environment(
        '3.7', python_full_version='3.7.5', sys_platform='win32', platform_machine='ARM64'))
    assert arm64_py37.get('pillow', []) == []
    assert arm64_py37['cryptography'] == ['==3.4.8']

    arm64_py310 = _active_dependency_specs(dependencies, _dependency_environment(
        '3.10', sys_platform='win32', platform_machine='ARM64'))
    assert arm64_py310['pillow'] == ['==10.4.0']
    assert arm64_py310['cryptography'] == ['==46.0.0']

    arm64_py311 = _active_dependency_specs(dependencies, _dependency_environment(
        '3.11', sys_platform='win32', platform_machine='ARM64'))
    assert arm64_py311['pillow'] == ['==10.4.0']
    assert arm64_py311['cryptography'] == ['==46.0.0']


@pytest.mark.parametrize('python_version', ['3.7', '3.10', '3.11', '3.12', '3.13', '3.14', '3.15'])
def test_pypy_dependency_pins_do_not_apply_to_cpython(python_version):
    from setuptools.config.pyprojecttoml import read_configuration

    project = read_configuration(str(ROOT / 'pyproject.toml'), expand=False)['project']
    full_version = '3.7.5' if python_version == '3.7' else '%s.0' % python_version
    environment = _dependency_environment(python_version, python_full_version=full_version)
    active = _active_dependency_specs(project['dependencies'], environment)

    assert 'gevent' not in active
    assert '==12.3.0' not in active.get('pillow', [])
    assert '==7.2.2' not in active.get('psutil', [])
    assert '==50.0.1' not in active.get('cryptography', [])
    assert '==1.2.1' not in active.get('brotli', [])
    for name in ('pyjson5', 'pywebview', 'grpcio', 'grpcio-tools'):
        assert name in active

    extend = _active_dependency_specs(
        project['optional-dependencies']['extend'], environment)
    assert set(extend) == {
        'gevent', 'lxml', 'pyyaml', 'openpyxl', 'js2py', 'httpx', 'prompt-toolkit', 'regex', 'rich', 'openai'
    }
    assert '==26.9.0' not in extend.get('gevent', [])
    assert '==6.2.1' not in extend.get('lxml', [])
    assert '==0.27.2' not in extend.get('httpx', [])
    assert '==2026.12.28' not in extend.get('regex', [])
    assert '==1.39.0' not in extend.get('openai', [])


def test_optional_dependency_markers_match_python_support():
    from setuptools.config.pyprojecttoml import read_configuration

    extras = read_configuration(str(ROOT / 'pyproject.toml'), expand=False)['project']['optional-dependencies']
    py37 = _active_dependency_specs(extras['test'], _dependency_environment('3.7', python_full_version='3.7.5'))
    assert set(py37) == {'pytest', 'tinycss2'}
    py310_test = _active_dependency_specs(extras['test'], _dependency_environment('3.10'))
    assert set(py310_test) == {'pytest', 'pytest-cov', 'selenium', 'tinycss2'}

    openai_370 = _active_dependency_specs(extras['extend'], _dependency_environment('3.7', python_full_version='3.7.0'))
    assert 'openai' not in openai_370
    openai_375 = _active_dependency_specs(extras['extend'], _dependency_environment('3.7', python_full_version='3.7.5'))
    assert any('>=0.28.1' in spec for spec in openai_375['openai'])

    # gevent 已移出核心依赖，仅保留在 extend 供插件生态与现有打包使用。
    py37_extend = _active_dependency_specs(
        extras['extend'], _dependency_environment('3.7', python_full_version='3.7.5'))
    assert '==21.12.0' in py37_extend['gevent']
    py310_extend = _active_dependency_specs(extras['extend'], _dependency_environment('3.10'))
    assert py310_extend['gevent'] == ['==25.5.1']
    py311_extend = _active_dependency_specs(extras['extend'], _dependency_environment('3.11'))
    assert py311_extend['gevent'] == ['']
    py315_extend = _active_dependency_specs(extras['extend'], _dependency_environment('3.15'))
    assert py315_extend['gevent'] == ['']
    assert '==21.12.0' not in py315_extend['gevent']
    pypy311_extend = _active_dependency_specs(
        extras['extend'], _dependency_environment('3.11', implementation='PyPy'))
    assert pypy311_extend['gevent'] == ['', '==26.9.0']

    pypy_extend = _active_dependency_specs(extras['extend'], _dependency_environment(
        '3.11', sys_platform='win32', platform_machine='AMD64', implementation='PyPy'))
    assert set(pypy_extend) == {
        'gevent', 'lxml', 'pyyaml', 'openpyxl', 'js2py', 'httpx', 'prompt-toolkit', 'regex', 'rich', 'openai',
    }
    assert pypy_extend['gevent'] == ['', '==26.9.0']
    assert pypy_extend['lxml'] == ['', '==6.2.1']
    assert pypy_extend['httpx'] == ['', '==0.27.2']
    assert pypy_extend['regex'] == ['', '==2026.12.28']
    assert any('==1.39.0' in spec for spec in pypy_extend['openai'])

    build_py37 = _active_dependency_specs(extras['build'], _dependency_environment('3.7', python_full_version='3.7.5'))
    assert build_py37['pyinstaller'] == ['==5.6.2']
    assert build_py37['nuitka'] == ['==2.8.10']
    assert any('<82' in spec for spec in build_py37['setuptools'])
    build_py311 = _active_dependency_specs(extras['build'], _dependency_environment('3.11'))
    assert build_py311['pyinstaller'] == ['==6.22.3']
    assert build_py311['nuitka'] == ['==2.8.10']
    assert any('<82' in spec for spec in build_py311['setuptools'])
    build_py312 = _active_dependency_specs(extras['build'], _dependency_environment('3.12'))
    assert build_py312['nuitka'] == ['==2.8.10']
    assert build_py312['setuptools'] == ['>=63.2.0']
    build_py314 = _active_dependency_specs(extras['build'], _dependency_environment('3.14'))
    assert build_py314['nuitka'] == ['==4.4.4']
    build_py315 = _active_dependency_specs(extras['build'], _dependency_environment('3.15'))
    assert build_py315['pyinstaller'] == ['==6.22.3']
    assert build_py315['nuitka'] == ['==4.4.4']
    assert build_py315['setuptools'] == ['>=63.2.0']


@pytest.mark.parametrize('platform_name', ['windows', 'linux', 'macos'])
def test_workflows_deliver_pack_booter(platform_name):
    text = (ROOT / '.github/workflows' / ('build-task-%s.yml' % platform_name)).read_text(encoding='utf-8')
    if platform_name == 'windows':
        assert 'cp ./olivos_booter.py ./OlivOS-PKG/' in text
    else:
        assert './main.py ./olivos_booter.py ./OlivOS-PKG/' in text
    assert './tests/test_release_ca.py' in text
