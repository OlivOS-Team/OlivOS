from pathlib import Path
from unittest.mock import Mock

import pytest

from tools.build import nuitka_build


def test_cgroup_v2_memory_and_cpu_limits(tmp_path):
    root = tmp_path / 'cgroup'
    root.mkdir()
    (root / 'memory.max').write_text('17179869184', encoding='ascii')
    (root / 'cpu.max').write_text('200000 100000', encoding='ascii')
    assert nuitka_build.cgroup_memory_limit(root) == 17179869184
    assert nuitka_build.cgroup_cpu_limit(root) == 2


def test_cgroup_v1_memory_and_cpu_limits(tmp_path):
    root = tmp_path / 'cgroup'
    (root / 'memory').mkdir(parents=True)
    (root / 'cpu').mkdir()
    (root / 'memory' / 'memory.limit_in_bytes').write_text('8589934592', encoding='ascii')
    (root / 'cpu' / 'cpu.cfs_quota_us').write_text('150000', encoding='ascii')
    (root / 'cpu' / 'cpu.cfs_period_us').write_text('100000', encoding='ascii')
    assert nuitka_build.cgroup_memory_limit(root) == 8589934592
    assert nuitka_build.cgroup_cpu_limit(root) == 2


def test_cgroup_unlimited_values_are_ignored(tmp_path):
    root = tmp_path / 'cgroup'
    (root / 'memory').mkdir(parents=True)
    (root / 'memory.max').write_text('max', encoding='ascii')
    (root / 'memory' / 'memory.limit_in_bytes').write_text(str(1 << 62), encoding='ascii')
    (root / 'cpu.max').write_text('max 100000', encoding='ascii')
    assert nuitka_build.cgroup_memory_limit(root) is None
    assert nuitka_build.cgroup_cpu_limit(root) is None


def test_cgroup_oom_kill_counter(tmp_path):
    root = tmp_path / 'cgroup'
    root.mkdir()
    (root / 'memory.events').write_text('oom 2\noom_kill 3\n', encoding='ascii')
    assert nuitka_build.cgroup_oom_kills(root) == 3
    (root / 'memory.events').unlink()
    (root / 'memory').mkdir()
    (root / 'memory' / 'memory.oom_control').write_text(
        'oom_kill_disable 0\nunder_oom 0\noom_kill 4\n', encoding='ascii')
    assert nuitka_build.cgroup_oom_kills(root) == 4


@pytest.mark.parametrize('memory, processors, low_memory, expected', [
    (16 * nuitka_build.GIB, 4, True, 2),
    (16 * nuitka_build.GIB, 4, False, 1),
    (32 * nuitka_build.GIB, 8, True, 5),
    (8 * nuitka_build.GIB, 4, True, 1),
    (64 * nuitka_build.GIB, 2, True, 2),
    (0, 8, True, 2),
])
def test_choose_jobs_respects_memory_and_cpu(memory, processors, low_memory, expected):
    assert nuitka_build.choose_jobs(memory, processors, low_memory) == expected


def test_explicit_jobs_override(monkeypatch):
    monkeypatch.setenv('OLIVOS_NUITKA_JOBS', '3')
    monkeypatch.setenv('OLIVOS_NUITKA_LOW_MEMORY', '1')
    plan = nuitka_build.resolve_build_plan()
    assert (plan.jobs, plan.low_memory, plan.source) == (3, True, 'env')


def test_auto_plan_uses_memory_and_cpu(monkeypatch):
    monkeypatch.delenv('OLIVOS_NUITKA_JOBS', raising=False)
    monkeypatch.setenv('OLIVOS_NUITKA_LOW_MEMORY', '1')
    monkeypatch.setattr(nuitka_build, 'system_memory_limit', lambda: 16 * nuitka_build.GIB)
    monkeypatch.setattr(nuitka_build, 'cgroup_cpu_limit', lambda: 4)
    plan = nuitka_build.resolve_build_plan()
    assert (plan.jobs, plan.low_memory, plan.source) == (2, True, 'auto')


@pytest.mark.parametrize('code, tail, expected', [
    (0, 'killed', False),
    (137, '', True),
    (-9, '', True),
    (1, 'gcc: Killed', True),
    (1, 'MemoryError', True),
    (2, 'scons: *** [module] Error 137', True),
    (1, 'compilation failed', False),
])
def test_is_memory_failure(code, tail, expected):
    assert nuitka_build.is_memory_failure(code, tail) is expected


def test_ccache_environment_defaults(monkeypatch, tmp_path):
    monkeypatch.setattr(nuitka_build.shutil, 'which', lambda name: '/usr/bin/ccache')
    for name in ('CCACHE_DIR', 'CCACHE_BASEDIR', 'CCACHE_MAXSIZE', 'CCACHE_COMPILERCHECK'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    env, path = nuitka_build.ccache_environment()
    assert path == '/usr/bin/ccache'
    assert env['CCACHE_DIR'] == str(Path.home() / '.ccache')
    assert env['CCACHE_BASEDIR'] == str(tmp_path)
    assert env['CCACHE_MAXSIZE'] == '2G'
    assert env['CCACHE_COMPILERCHECK'] == 'content'


def test_ccache_missing_is_non_fatal(monkeypatch):
    monkeypatch.setattr(nuitka_build.shutil, 'which', lambda name: None)
    env, path = nuitka_build.ccache_environment()
    assert path is None
    assert isinstance(env, dict)


def test_retry_reduces_jobs_on_memory_failure(monkeypatch):
    calls = []

    def run(cmd, env):
        calls.append(list(cmd))
        if len(calls) == 1:
            return 137, 'killed', 1.0
        return 0, '', 1.0

    monkeypatch.setattr(nuitka_build, 'run_nuitka', run)
    cmd = ['nuitka', '--jobs=2', 'main.py']
    assert nuitka_build.run_build_with_retry(cmd, {}, 2) == 0
    assert len(calls) == 2
    assert '--jobs=1' in cmd
    assert '--low-memory' in cmd


def test_retry_stops_on_non_memory_failure(monkeypatch):
    run = Mock(return_value=(1, 'syntax error', 1.0))
    monkeypatch.setattr(nuitka_build, 'run_nuitka', run)
    cmd = ['nuitka', '--jobs=2', 'main.py']
    assert nuitka_build.run_build_with_retry(cmd, {}, 2) == 1
    assert run.call_count == 1


def test_retry_uses_cgroup_oom_counter_when_output_is_silent(monkeypatch):
    monkeypatch.setattr(nuitka_build, 'cgroup_oom_kills',
                        Mock(side_effect=[0, 1, 1, 1]))
    run = Mock(side_effect=[(1, '', 1.0), (0, '', 1.0)])
    monkeypatch.setattr(nuitka_build, 'run_nuitka', run)
    cmd = ['nuitka', '--jobs=2', 'main.py']
    assert nuitka_build.run_build_with_retry(cmd, {}, 2) == 0
    assert '--jobs=1' in cmd


@pytest.mark.parametrize('platform', ['darwin', 'linux', 'win32'])
def test_onefile_native_gui_exclusions_are_macos_only(monkeypatch, platform):
    monkeypatch.setattr(nuitka_build.sys, 'platform', platform)
    plan = nuitka_build.BuildPlan(1, False, 'test', None, None)
    pyobjc = {
        'Foundation', 'AppKit', 'Cocoa', 'CoreFoundation', 'objc', 'PyObjCTools',
        'JavaScriptCore', 'WebKit', 'Quartz', 'Security', 'UniformTypeIdentifiers',
    }
    runtime = {'OlivOS', 'flask', 'certifi', 'tkinter', 'tzdata', 'openai'}

    command = nuitka_build.build_command(plan, sorted(pyobjc | runtime | {'webview', 'pystray'}))
    includes = {arg.split('=', 1)[1] for arg in command if arg.startswith('--include-package=')}
    excludes = {arg.split('=', 1)[1] for arg in command if arg.startswith('--nofollow-import-to=')}

    if platform == 'darwin':
        assert (pyobjc | {'webview', 'pystray'}) <= excludes
        assert includes == runtime
        assert not (runtime & excludes)
        assert {'--onefile', '--output-dir=./dist', '--output-filename=OlivOS'} <= set(command)
        assert '--mode=app' not in command
    else:
        assert includes == pyobjc | runtime | {'pystray'}
        assert not excludes
