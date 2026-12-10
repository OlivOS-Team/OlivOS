import ast
import builtins
import hashlib
import json
import runpy
import sys
import types
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest

from tools.build import build_identity, nuitka_build


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def isolated_installation(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def source_root(tmp_path):
    info = tmp_path / 'OlivOS/core/info/infoAPI.py'
    info.parent.mkdir(parents=True)
    info.write_text("OlivOS_Version = '9.8.7'\nOlivOS_SVN = 456\n", encoding='utf-8')
    return tmp_path


def mock_runtime(monkeypatch, system='Windows', machine='AMD64', python_platform='win-amd64', bits=64):
    monkeypatch.setattr(build_identity.platform, 'system', lambda: system)
    monkeypatch.setattr(build_identity.platform, 'machine', lambda: machine)
    monkeypatch.setattr(build_identity.platform, 'python_implementation', lambda: 'CPython')
    monkeypatch.setattr(build_identity.sysconfig, 'get_platform', lambda: python_platform)
    monkeypatch.setattr(build_identity.struct, 'calcsize', lambda _: bits // 8)
    monkeypatch.setattr(sys, 'version_info', (3, 11, 9, 'final', 0))


@pytest.mark.parametrize('system,packager,cli,debug,variant', [
    ('Windows', 'pyinstaller', False, False, 'gui'),
    ('Windows', 'pyinstaller', False, True, 'console'),
    ('Windows', 'pyinstaller', True, False, 'cli'),
    ('Windows', 'pyinstaller', True, True, 'cli'),
    ('Windows', 'nuitka', False, False, 'console'),
    ('Windows', 'nuitka', True, False, 'cli'),
    ('Linux', 'pyinstaller', False, False, 'console'),
    ('Linux', 'nuitka', False, False, 'console'),
    ('Darwin', 'pyinstaller', False, False, 'console'),
    ('Darwin', 'nuitka', False, False, 'console'),
])
def test_executable_identity_matches_build_mode(source_root, monkeypatch, system, packager, cli, debug, variant):
    mock_runtime(monkeypatch, system)
    info = build_identity.make_build_info(packager, cli=cli, debug=debug, root=source_root)
    assert info == {
        'protocol': 1, 'os': system, 'arch': 'x86_64', 'variant': variant, 'packager': packager,
        'python_implementation': 'CPython', 'python_version': '3.11', 'debug': debug,
        'version': '9.8.7', 'svn': 456, 'layout': 'onefile',
    }


@pytest.mark.parametrize('machine,arch', [
    ('AMD64', 'x86_64'), ('x64', 'x86_64'), ('x86_64', 'x86_64'),
    ('ARM64', 'arm64'), ('aarch64', 'arm64'), ('386', 'x86'), ('i386', 'x86'), ('i686', 'x86'),
])
def test_architecture_aliases(machine, arch):
    assert build_identity.normalize_arch(machine) == arch


@pytest.mark.parametrize('system,machine,python_platform,bits,arch', [
    ('Windows', 'AMD64', 'win32', 32, 'x86'),
    ('Windows', 'ARM64', 'win-amd64', 64, 'x86_64'),
    ('Windows', 'ARM64', 'win-arm64', 64, 'arm64'),
    ('Linux', 'x86_64', 'linux-x86_64', 32, 'x86'),
    ('Linux', 'aarch64', 'linux-aarch64', 64, 'arm64'),
    ('Darwin', 'arm64', 'macosx-11.0-arm64', 64, 'arm64'),
])
def test_identity_uses_interpreter_architecture(source_root, monkeypatch, system, machine, python_platform, bits, arch):
    mock_runtime(monkeypatch, system, machine, python_platform, bits)
    assert build_identity.make_build_info('pyinstaller', root=source_root)['arch'] == arch


@pytest.mark.parametrize('machine', ['riscv64', 'armv7l', 'unknown'])
def test_unknown_architecture_is_not_fabricated(machine):
    with pytest.raises(ValueError, match='Unsupported executable architecture'):
        build_identity.normalize_arch(machine)


@pytest.mark.parametrize('packager', ['source', 'pack'])
def test_source_and_pack_have_no_executable_identity(source_root, packager):
    output = source_root / 'olivos_build_info.py'
    output.write_text("BUILD_INFO = {'stale': True}\n", encoding='utf-8')
    assert build_identity.prepare_build_info(packager, root=source_root) == {}
    assert build_identity.read_build_info(output) == {}
    with pytest.raises(ValueError):
        build_identity.write_manifest(source_root, output)


def test_checked_in_build_info_is_empty():
    assert runpy.run_path(str(ROOT / 'olivos_build_info.py'))['BUILD_INFO'] == {}


def test_version_is_read_statically_without_import_or_execution(source_root, monkeypatch):
    (source_root / 'OlivOS/__init__.py').write_text("raise AssertionError('imported')\n", encoding='utf-8')
    info = source_root / 'OlivOS/core/info/infoAPI.py'
    info.write_text(
        "raise AssertionError('executed')\nOlivOS_Version = '9.8.7'\nOlivOS_SVN = 456\n"
        "open('unexpected-file', 'w').close()\n", encoding='utf-8')
    original = builtins.__import__

    def guarded_import(name, *args, **kwargs):
        if name == 'OlivOS' or name.startswith('OlivOS.'):
            raise AssertionError('Imported OlivOS while reading version')
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, '__import__', guarded_import)
    assert build_identity.read_version(source_root) == ('9.8.7', 456)
    assert not (source_root / 'unexpected-file').exists()
    assert not (source_root / 'plugin').exists()
    assert not (source_root / 'lib').exists()


@pytest.mark.parametrize('text', [
    "OlivOS_Version = '1'\n", "OlivOS_Version = str(1)\nOlivOS_SVN = 2\n",
    "OlivOS_Version = '1'\nOlivOS_SVN = True\n",
])
def test_invalid_static_version_is_rejected(source_root, text):
    (source_root / 'OlivOS/core/info/infoAPI.py').write_text(text, encoding='utf-8')
    with pytest.raises(ValueError):
        build_identity.read_version(source_root)


@pytest.mark.parametrize('minor,implementation', [(7, 'CPython'), (11, 'CPython'), (11, 'PyPy')])
def test_python_identity_is_actual_runtime(source_root, monkeypatch, minor, implementation):
    mock_runtime(monkeypatch)
    monkeypatch.setattr(sys, 'version_info', (3, minor, 5, 'final', 0))
    monkeypatch.setattr(build_identity.platform, 'python_implementation', lambda: implementation)
    info = build_identity.prepare_build_info('pyinstaller', root=source_root)
    assert info['python_version'] == '3.%d' % minor
    assert info['python_implementation'] == implementation
    assert build_identity.read_build_info(source_root / 'olivos_build_info.py') == info


@pytest.mark.parametrize('system,cli,debug,variant', [
    ('Windows', False, False, 'gui'), ('Windows', False, True, 'console'),
    ('Windows', True, False, 'cli'), ('Linux', False, False, 'console'), ('Darwin', False, False, 'console'),
])
def test_pyinstaller_spec_generates_identity_and_includes_early_modules(
        source_root, monkeypatch, system, cli, debug, variant):
    mock_runtime(monkeypatch, system)
    monkeypatch.setattr(sys, 'platform', {'Windows': 'win32', 'Linux': 'linux', 'Darwin': 'darwin'}[system])
    monkeypatch.setattr(sys, 'path', sys.path[:])
    monkeypatch.setenv('OLIVOS_DEBUG', '1' if debug else '0')
    monkeypatch.setenv('OLIVOS_CLI', '1' if cli else '0')
    analyses = []

    def analysis(*args, **kwargs):
        analyses.append(kwargs)
        return types.SimpleNamespace(pure=[], zipped_data=[], scripts=[], binaries=[], datas=[], zipfiles=[])

    namespace = runpy.run_path(str(ROOT / 'OlivOS.spec'), init_globals={
        'SPECPATH': str(source_root), 'Analysis': analysis, 'PYZ': lambda *a, **k: None,
        'Splash': lambda *a, **k: types.SimpleNamespace(binaries=[]), 'EXE': lambda *a, **k: k,
    })
    info = build_identity.read_build_info(source_root / 'olivos_build_info.py')
    assert info['variant'] == variant
    assert info['debug'] is debug
    assert {'olivos_booter', 'olivos_build_info'} <= set(analyses[0]['hiddenimports'])
    assert analyses[0]['runtime_hooks'] == (['OlivOS/hook_pack_cli.py'] if cli else [])
    assert namespace['exe']['console'] is (debug if system == 'Windows' and not cli else True)


@pytest.mark.parametrize('cli', [False, True])
def test_nuitka_prepares_identity_before_compilation(source_root, monkeypatch, cli):
    mock_runtime(monkeypatch)
    monkeypatch.setattr(nuitka_build, 'cli_mode', cli)
    monkeypatch.setenv('OLIVOS_DEBUG', '0')
    monkeypatch.setattr(nuitka_build, 'get_all_site_packages', lambda: [])
    monkeypatch.setattr(nuitka_build, 'resolve_build_plan',
                        lambda: nuitka_build.BuildPlan(1, False, 'test', None, None))
    monkeypatch.setattr(nuitka_build, 'ccache_environment', lambda: ({}, None))

    def run(cmd, env, jobs):
        info = build_identity.read_build_info(source_root / 'olivos_build_info.py')
        assert info['variant'] == ('cli' if cli else 'console')
        assert info['packager'] == 'nuitka'
        assert '--include-module=olivos_booter' in cmd
        assert '--include-module=olivos_build_info' in cmd
        assert '--windows-console-mode=%s' % ('force' if cli else 'attach') in cmd
        assert ('--force-runtime-environment-variable=OLIVOS_CLI=1' in cmd) is cli
        return 0

    monkeypatch.setattr(nuitka_build, 'run_build_with_retry', run)
    nuitka_build.build_with_site_packages()


@pytest.mark.parametrize('system,packager,cli,debug,name', [
    ('Windows', 'pyinstaller', False, False, 'OlivOS.exe'),
    ('Windows', 'pyinstaller', True, False, 'OlivOS.exe'),
    ('Windows', 'pyinstaller', False, True, 'OlivOS_debug.exe'),
    ('Windows', 'nuitka', False, False, 'OlivOS.exe'),
    ('Windows', 'nuitka', True, False, 'OlivOS.exe'),
    ('Linux', 'pyinstaller', False, False, 'OlivOS'),
    ('Linux', 'nuitka', False, False, 'OlivOS.bin'),
    ('Darwin', 'pyinstaller', False, False, 'OlivOS'),
])
def test_sidecar_contains_identity_and_exact_executable_hash(
        source_root, monkeypatch, system, packager, cli, debug, name):
    mock_runtime(monkeypatch, system)
    info = build_identity.prepare_build_info(packager, cli=cli, debug=debug, root=source_root)
    package = source_root / 'OlivOS-PKG'
    package.mkdir()
    content = b'OlivOS executable\0' * 70000
    (package / name).write_bytes(content)
    build_identity.main(['manifest', '--package', str(package),
                         '--build-info', str(source_root / 'olivos_build_info.py')])
    manifest = json.loads((package / build_identity.MANIFEST_NAME).read_text(encoding='utf-8'))
    digest = hashlib.sha256(content).hexdigest()
    assert manifest == {'build_info': info, 'executable': {'name': name, 'size': len(content), 'sha256': digest}}
    assert (package / build_identity.CHECKSUM_NAME).read_text(encoding='utf-8') == '%s  %s\n' % (digest, name)
    assert 'url' not in json.dumps(manifest).lower()


@pytest.mark.parametrize('key,value', [
    ('protocol', True), ('os', 'win32'), ('arch', 'AMD64'), ('packager', 'pack'),
    ('layout', 'onedir'), ('svn', True), ('debug', 0), ('python_version', '3.11.9'),
])
def test_manifest_rejects_invalid_identity(source_root, monkeypatch, key, value):
    mock_runtime(monkeypatch)
    info = build_identity.make_build_info('pyinstaller', root=source_root)
    info[key] = value
    with pytest.raises(ValueError):
        build_identity.validate_build_info(info)


@pytest.mark.parametrize('names', [[], ['OlivOS.exe', 'OlivOS_debug.exe']])
def test_manifest_requires_exactly_one_executable(source_root, monkeypatch, names):
    mock_runtime(monkeypatch)
    build_identity.prepare_build_info('pyinstaller', root=source_root)
    package = source_root / 'OlivOS-PKG'
    package.mkdir()
    for name in names:
        (package / name).write_bytes(b'executable')
    with pytest.raises(ValueError, match='exactly one'):
        build_identity.write_manifest(package, source_root / 'olivos_build_info.py')
    assert not (package / build_identity.MANIFEST_NAME).exists()


def make_release(source_root, monkeypatch, altered=False):
    mock_runtime(monkeypatch)
    build_identity.prepare_build_info('pyinstaller', root=source_root)
    package = source_root / 'OlivOS-PKG'
    package.mkdir()
    executable = package / 'OlivOS.exe'
    executable.write_bytes(b'release-executable')
    manifest = build_identity.write_manifest(package, source_root / 'olivos_build_info.py')
    if altered:
        executable.write_bytes(b'changed-executable')
    archive = source_root / 'OlivOS-Win-9.8.7.zip'
    with zipfile.ZipFile(archive, 'w') as output:
        for path in package.iterdir():
            output.write(path, './' + path.name)
    return archive, manifest


def test_release_sidecar_hashes_final_zip_and_preserves_identity(source_root, monkeypatch):
    archive, original = make_release(source_root, monkeypatch)
    before = archive.read_bytes()
    build_identity.main(['release', str(archive)])
    manifest = json.loads(Path(str(archive) + '.build.json').read_text(encoding='utf-8'))
    digest = hashlib.sha256(before).hexdigest()
    assert manifest['build_info'] == original['build_info']
    assert manifest['executable'] == original['executable']
    assert manifest['archive'] == {'name': archive.name, 'size': len(before), 'sha256': digest}
    assert Path(str(archive) + '.sha256').read_text(encoding='utf-8') == '%s  %s\n' % (digest, archive.name)
    assert archive.read_bytes() == before


def test_release_rejects_executable_changed_after_manifest(source_root, monkeypatch):
    archive, _ = make_release(source_root, monkeypatch, altered=True)
    with pytest.raises(ValueError, match='does not match build metadata'):
        build_identity.release_sidecar(archive)
    assert not Path(str(archive) + '.build.json').exists()


def test_pip_includes_root_modules_without_replacing_packages(monkeypatch):
    from setuptools.config.pyprojecttoml import read_configuration

    monkeypatch.chdir(ROOT)
    config = read_configuration(str(ROOT / 'pyproject.toml'), expand=False)
    with patch('setuptools.setup') as setup:
        runpy.run_path(str(ROOT / 'setup.py'))
    modules = ['olivos_booter', 'olivos_build_info']
    assert config['tool']['setuptools']['py-modules'] == modules
    assert setup.call_args[1]['py_modules'] == modules
    assert {'OlivOS', 'OlivOS.core', 'OlivOS.adapter', 'OlivOS.webUI'} <= set(setup.call_args[1]['packages'])
    assert setup.call_args[1]['entry_points']['console_scripts'] == ['olivos = OlivOS.core.boot.bootCLIAPI:main']


@pytest.mark.parametrize('filename', ['OlivOS.exe', 'OlivOS_debug.exe', 'OlivOS'])
@pytest.mark.parametrize('pyinstaller_major', [5, 6])
def test_certifi_archive_check_still_reads_executable_with_manifest(tmp_path, monkeypatch, filename, pyinstaller_major):
    from test_release_ca import packaged_ca

    package = tmp_path / 'OlivOS-PKG'
    package.mkdir()
    executable = package / filename
    executable.write_bytes(b'archive')
    (package / 'build-metadata.json').write_text('{}', encoding='utf-8')
    (package / 'SHA256SUMS').write_text('checksum', encoding='utf-8')
    calls = []
    reader = types.ModuleType('PyInstaller.archive.readers')

    class Archive:
        def __init__(self, path):
            calls.append(Path(path))
            self.toc = {'certifi/cacert.pem': ()}
            if pyinstaller_major == 5:
                self.contents = lambda: list(self.toc)

        def extract(self, name):
            assert name == 'certifi/cacert.pem'
            return (0, b'root-certificate') if pyinstaller_major == 5 else b'root-certificate'

    reader.CArchiveReader = Archive
    monkeypatch.setitem(sys.modules, 'PyInstaller.archive.readers', reader)
    assert packaged_ca('pyinstaller-cli') == b'root-certificate'
    assert calls == [executable.relative_to(tmp_path)]


@pytest.mark.parametrize('platform_name', ['windows', 'linux', 'macos'])
def test_workflows_deliver_pack_modules_and_executable_sidecars(platform_name):
    text = (ROOT / '.github/workflows' / ('build-task-%s.yml' % platform_name)).read_text(encoding='utf-8')
    if platform_name == 'windows':
        assert 'cp ./olivos_booter.py ./OlivOS-PKG/' in text
        assert 'cp ./olivos_build_info.py ./OlivOS-PKG/' in text
    else:
        assert './main.py ./olivos_booter.py ./olivos_build_info.py ./OlivOS-PKG/' in text
    assert 'build_identity.py generate --packager pack' in text
    assert 'build_identity.py manifest' in text
    assert 'build-metadata-${{ inputs.name }}' in text
    assert './OlivOS-PKG/build-metadata.json' in text
    assert './OlivOS-PKG/SHA256SUMS' in text
    assert text.index('build_identity.py manifest') < text.index('./tests/test_release_ca.py')


def test_release_workflow_hashes_only_after_all_archives_are_packed():
    text = (ROOT / '.github/workflows/build.yml').read_text(encoding='utf-8')
    assert text.index('python3 ./tools/build/build_identity.py release ./*.zip') > text.rindex('cp ./OlivOS-')
    assert './*.zip.build.json' in text
    assert './*.zip.sha256' in text


@pytest.mark.parametrize('relative', [
    'olivos_build_info.py', 'tools/build/build_identity.py',
    'tools/build/nuitka_build.py', 'tests/test_build_identity.py',
])
def test_build_identity_code_has_python37_compatible_syntax(relative):
    ast.parse((ROOT / relative).read_text(encoding='utf-8'), feature_version=(3, 7))
