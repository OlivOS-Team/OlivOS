# -*- encoding: utf-8 -*-
"""只运行假核心/假发行物；不 import OlivOS，不访问真实 bot 安装。"""

import ast
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import psutil
import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
import olivos_booter as booter  # noqa: E402

NEW_IDENTITY = {'tag': '1.0.9-beta.10', 'svn': 308, 'platform': 'windows-x64-gui'}
UPDATE_REQUEST_ID = '9' * 32
# Windows/ARM 冷启动子进程可能超过 5 秒；只放宽测试等待，不改启动器自身预算。
SUBPROCESS_STARTUP_TIMEOUT = 20


@pytest.fixture(autouse=True)
def isolated_installation(tmp_path, monkeypatch):
    """覆盖全仓 fixture，确保启动器测试连 import OlivOS 的副作用都不触发。"""
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(REPO))
    monkeypatch.setenv('PYTHONPATH', str(REPO))
    monkeypatch.setattr(booter, '_CONTEXT', None)
    monkeypatch.delenv(booter._SESSION_ENV, raising=False)
    monkeypatch.delenv(booter._NONCE_ENV, raising=False)


@pytest.fixture
def core(tmp_path, monkeypatch):
    monkeypatch.setattr(booter, '_container', lambda: False)
    target = tmp_path / 'installed.exe'
    target.write_bytes(b'old')
    root, nonce, manifest = booter._new_session([str(target)], ['--no-gui'], True)
    monkeypatch.setenv(booter._SESSION_ENV, root)
    monkeypatch.setenv(booter._NONCE_ENV, nonce)
    generation = 'a' * 32
    booter._write(root, 'core-launch.json', nonce, {'generation': generation, 'launcher': booter._identity()})
    booter._join_core(generation)
    try:
        yield SimpleNamespace(root=root, nonce=nonce, manifest=manifest, generation=generation, target=target)
    finally:
        if os.path.isdir(root):
            shutil.rmtree(root)


def candidate(*, executable=False):
    directory = Path(booter.new_update_directory())
    path = directory / 'OlivOS.exe'
    if executable and os.name == 'nt':
        shutil.copyfile(sys.executable, path)
    else:
        path.write_bytes(b'new')
    return path


@pytest.mark.parametrize('explicit,compiled,frozen,expected', [
    (False, False, False, None), (True, False, False, 9),
    (False, True, False, 9), (False, False, True, 9),
])
def test_default_and_explicit_dispatch(monkeypatch, explicit, compiled, frozen, expected):
    monkeypatch.setattr(sys, 'frozen', frozen, raising=False)
    calls = []
    monkeypatch.setattr(booter, '_supervise', lambda entry, argv, compiled: calls.append(argv) or 9)
    argv = ['--basic-conf', 'a path.json'] + (['--booter'] if explicit else [])
    assert booter.bootstrap(argv, entry=[sys.executable], compiled=compiled) == expected
    assert calls == ([['--basic-conf', 'a path.json']] if expected == 9 else [])


@pytest.mark.parametrize('option', ['--help', '-h', '--version', '--reset-webui-password'])
def test_one_shot_bypasses_frozen_booter(monkeypatch, option):
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(booter, '_supervise', lambda *args: pytest.fail('one-shot spawned a core'))
    argv = ['--booter', option]
    assert booter.bootstrap(argv) is None
    assert argv == [option]


def test_internal_core_dispatch_and_double_bootstrap_do_not_recurse(core, monkeypatch):
    argv = ['--booter', booter._CORE + core.generation, '--basic-conf', 'keep.json']
    assert booter.bootstrap(argv, entry=[sys.executable], compiled=True) is None
    assert argv == ['--basic-conf', 'keep.json']
    monkeypatch.setattr(booter, '_supervise', lambda *args: pytest.fail('core recursively spawned booter'))
    assert booter.bootstrap(argv, entry=[sys.executable], compiled=True) is None
    assert booter.runtime_info()['managed'] is True


@pytest.mark.parametrize('marker', [booter._TEMP, booter._TAKEOVER])
def test_internal_update_modes_dispatch_without_importing_package(monkeypatch, marker):
    calls = []
    monkeypatch.setattr(booter, '_temporary_update', lambda *args: calls.append(args) or 12)
    monkeypatch.setattr(booter, '_takeover', lambda *args: calls.append(args) or 12)
    assert booter.bootstrap([marker + 'b' * 32], entry=[sys.executable], compiled=True) == 12
    assert calls[0][0] == 'b' * 32


@pytest.mark.parametrize('argv', [[booter._CORE + 'a' * 32], ['--olivos-booter-core'],
                                  [booter._CORE + 'a' * 32, booter._TEMP + 'b' * 32]])
def test_unauthorized_or_multiple_internal_markers_are_rejected(argv):
    with pytest.raises(booter.BooterError):
        booter.bootstrap(argv, entry=[sys.executable], compiled=True)


@pytest.mark.parametrize('argv', [['--multiprocessing-fork'], ['-c', 'worker'], ['-m', 'worker']])
def test_multiprocessing_markers_do_not_dispatch(core, monkeypatch, argv):
    monkeypatch.setattr(booter, '_supervise', lambda *args: pytest.fail('worker spawned booter'))
    assert booter.bootstrap(argv, compiled=True) is None


def test_inherited_environment_and_forked_context_are_not_core_authority(core, monkeypatch):
    monkeypatch.setattr(booter, '_CONTEXT', None)
    assert booter.runtime_info()['managed'] is False
    assert booter.mark_ready() is False
    assert booter.bootstrap([], compiled=False) is None
    booter._join_core(core.generation)
    current = booter._identity()
    monkeypatch.setattr(booter, '_identity', lambda *args: dict(current, pid=current['pid'] + 1))
    assert booter.runtime_info()['managed'] is False


def test_named_multiprocessing_child_is_bypassed(core, monkeypatch):
    import multiprocessing
    monkeypatch.setattr(multiprocessing, 'current_process', lambda: SimpleNamespace(name='Worker-1'))
    assert booter.bootstrap([booter._CORE + core.generation], compiled=True) is None


def test_source_entry_preserves_interpreter_flags(monkeypatch, tmp_path):
    script = tmp_path / 'main.py'
    monkeypatch.setattr(sys, 'orig_argv', [sys.executable, '-OO', '-X', 'utf8', '-Wignore', str(script), '--booter'],
                        raising=False)
    assert booter._entry(None, False) == [sys.executable, '-OO', '-X', 'utf8', '-Wignore', str(script)]
    monkeypatch.setattr(sys, 'orig_argv', [sys.executable, '-O', '-m', 'example', '--booter'])
    assert booter._entry(None, False) == [sys.executable, '-O', '-m', 'example']


def test_old_python_entry_uses_interpreter_flags(monkeypatch, tmp_path):
    monkeypatch.delattr(sys, 'orig_argv', raising=False)
    monkeypatch.setattr(sys, 'argv', [str(tmp_path / 'main.py')])
    monkeypatch.setattr(subprocess, '_args_from_interpreter_flags', lambda: ['-B', '-O'])
    assert booter._entry(None, False) == [sys.executable, '-B', '-O', str(tmp_path / 'main.py')]


def test_nuitka_uses_original_distribution_not_sys_executable(monkeypatch, tmp_path):
    original = tmp_path / 'distribution.exe'
    original.write_bytes(b'fake')
    monkeypatch.setattr(sys, 'argv', [str(original)])
    monkeypatch.setattr(sys, 'executable', str(tmp_path / 'unpacked.exe'))
    assert booter._entry(None, True) == [str(original)]


@pytest.mark.parametrize('entry', [[], ['relative.exe'], ['cmd', '/c', 'main'], [sys.executable, 7]])
def test_ambiguous_explicit_entry_rejected(entry):
    with pytest.raises(booter.BooterError, match='explicit argv'):
        booter._entry(entry, False)


@pytest.mark.parametrize('argv', [
    ['--basic-conf', 'a path.json', '--patch-conf', 'p.json', '--lang=en-US', '--no-gui'],
    ['--noblock', '--no-gui'],
])
def test_restart_noblock_keeps_all_arguments_once(argv):
    result = booter._args(['--booter'] + argv, restart=True)
    assert result.count('--noblock') == 1
    assert [arg for arg in result if arg != '--noblock'] == [arg for arg in argv if arg != '--noblock']
    assert booter._args(result, restart=True) == result


def test_private_session_and_atomic_records(core):
    booter._check_private(core.root)
    booter._check_private(os.path.join(core.root, 'session.json'))
    booter._write(core.root, 'independent.json', core.nonce, {'count': 1})
    assert booter._read(core.root, 'independent.json', core.nonce)['count'] == 1
    assert not any(name.startswith('.record-') for name in os.listdir(core.root))
    with pytest.raises(booter.BooterError, match='nonce'):
        booter._read(core.root, 'independent.json', 'bad')


@pytest.mark.skipif(os.name != 'nt', reason='Windows file ownership')
@pytest.mark.parametrize('target', ['directory', 'new_lock', 'existing_lock'])
def test_administrators_owned_private_paths_are_secured_only_when_created(tmp_path, monkeypatch, target):
    import builtins
    import ctypes
    from ctypes import wintypes

    root = tmp_path / 'session'
    root.mkdir()
    booter._private(str(root))
    advapi = ctypes.WinDLL('advapi32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    pointer = ctypes.c_void_p
    advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(pointer), pointer,
    ]
    advapi.SetFileSecurityW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, pointer]
    kernel.LocalFree.argtypes = [pointer]

    def administrators_owner(path):
        descriptor = pointer()
        assert advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            'O:BA', 1, ctypes.byref(descriptor), None)
        try:
            if not advapi.SetFileSecurityW(str(path), 1, descriptor):
                pytest.skip('The test token cannot assign Administrators ownership')
        finally:
            kernel.LocalFree(descriptor)

    lock = root / 'io.lock'
    if target == 'directory':
        administrators_owner(root)
        booter._private(str(root))
        booter._check_private(str(root))
    elif target == 'existing_lock':
        lock.write_bytes(b'')
        administrators_owner(lock)
        with pytest.raises(booter.BooterError):
            with booter._record_lock(str(root)):
                pytest.fail('An existing foreign-owned lock was accepted')
    else:
        original_open = builtins.open

        def elevated_creation(path, mode='r', *args, **kwargs):
            created = Path(path) == lock and not lock.exists()
            stream = original_open(path, mode, *args, **kwargs)
            if created:
                administrators_owner(lock)
            return stream

        monkeypatch.setattr(builtins, 'open', elevated_creation)
        with booter._record_lock(str(root)):
            pass
        booter._check_private(str(lock))


def test_process_reuse_and_malformed_identity_rejected(core):
    identity = booter._identity()
    assert booter._alive(identity)
    assert not booter._alive(dict(identity, create_time=identity['create_time'] - 10))
    with pytest.raises(booter.BooterError, match='identity'):
        booter._alive({'pid': True, 'create_time': float('nan')})
    booter._write(core.root, 'core-status.json', core.nonce,
                  {'generation': core.generation, 'process': dict(identity, create_time=1), 'ready': True})
    assert not booter.runtime_info()['managed']


def test_launch_claim_rejects_other_process_identity(core):
    booter._write(core.root, 'core-launch.json', core.nonce,
                  {'generation': core.generation, 'launcher': dict(booter._identity(), create_time=1)})
    with pytest.raises(booter.BooterError, match='does not belong'):
        booter._join_core(core.generation)


@pytest.mark.parametrize('relative', ['../outside.json', '../../outside.json'])
def test_control_path_escape_rejected(core, relative):
    with pytest.raises(booter.BooterError, match='outside'):
        booter._write(core.root, relative, core.nonce, {'x': 1})


def test_session_path_cannot_be_shared_tmp(tmp_path):
    with pytest.raises(booter.BooterError, match='session'):
        booter._session_path(str(tmp_path))


def test_symlink_candidate_rejected(core, tmp_path):
    directory = Path(booter.new_update_directory())
    path = directory / 'linked.exe'
    outside = tmp_path / 'outside.exe'
    outside.write_bytes(b'new')
    try:
        path.symlink_to(outside)
    except OSError:
        pytest.skip('Windows account cannot create symbolic links')
    booter.mark_ready()
    with pytest.raises(booter.BooterError, match='Links'):
        booter.prepare_update(path)
    assert booter._CONTEXT['pending'] is None


def test_prepare_requires_ready_and_does_not_exit(core):
    path = candidate()
    with pytest.raises(booter.BooterError, match='report ready'):
        booter.prepare_update(path)
    assert booter._CONTEXT['pending'] is None
    assert not path.parent.exists()
    assert core.target.read_bytes() == b'old'


@pytest.mark.parametrize('invalid,exception,expected', [
    ('missing', FileNotFoundError, r'(?i)OlivOS\.exe'),
    ('directory', booter.BooterError, 'regular file'),
    ('locked', booter.BooterError, 'update lock'),
])
def test_candidate_file_and_lock_precheck_failure_keeps_core_alive(core, invalid, exception, expected):
    path = candidate()
    other_stage = candidate()
    booter.mark_ready()
    if invalid in ('missing', 'directory'):
        path.unlink()
        if invalid == 'directory':
            path.mkdir()
            booter._private(str(path))
    else:
        Path(str(core.target) + '.olivos-update-lock').write_text('existing update')
    with pytest.raises(exception, match=expected):
        booter.prepare_update(path)
    assert booter._CONTEXT['pending'] is None
    assert booter.runtime_info()['managed']
    assert booter._read(core.root, 'core-request.json', core.nonce, optional=True) is None
    assert core.target.read_bytes() == b'old'
    assert not Path(str(core.target) + '.bak').exists()
    assert not path.parent.exists()
    assert other_stage.read_bytes() == b'new'


def test_update_request_write_failure_does_not_block_retry(core, monkeypatch):
    path = candidate()
    booter.mark_ready()
    write = booter._write
    attempts = []

    def write_request(root, name, nonce, values):
        if name == 'core-request.json':
            attempts.append(values['transaction_id'])
            if len(attempts) == 1:
                raise PermissionError('fixture cannot publish request')
            write(root, 'core-response.json', nonce, {'transaction_id': attempts[-1], 'state': 'ready'})
        write(root, name, nonce, values)

    monkeypatch.setattr(booter, '_write', write_request)
    with pytest.raises(PermissionError):
        booter.prepare_update(path)
    assert not path.parent.exists()
    assert booter.prepare_update(candidate()) == {'transaction_id': attempts[-1], 'ready': True}


@pytest.mark.parametrize('race', ['waiting', 'timeout'])
def test_old_preparation_waiter_never_cancels_its_retry(core, monkeypatch, race):
    path = candidate()
    booter.mark_ready()
    context = booter._CONTEXT
    retry = 'd' * 32
    contexts = []

    def current(required=False):
        contexts.append(required)
        if len(contexts) == 2:
            context['pending'] = retry
        return context

    def clock():
        # 不按调用次数返回时钟：macOS 内部多一次 monotonic 调用会打乱序列，
        # 让 timeout 分支误入循环并走到取消路径。
        if race == 'timeout':
            context['pending'] = retry
        return 0

    monkeypatch.setattr(booter, '_core_context', current)
    monkeypatch.setattr(booter, '_PREPARE_TIMEOUT', 0 if race == 'timeout' else 1)
    monkeypatch.setattr(booter.time, 'monotonic', clock)
    monkeypatch.setattr(booter.time, 'sleep', lambda delay: None)
    with pytest.raises(booter.BooterError, match='cancelled' if race == 'waiting' else 'Timed out'):
        booter.prepare_update(path)
    assert context['pending'] == retry
    assert booter._read(core.root, 'cancel-' + retry + '.json', core.nonce, optional=True) is None


def test_candidate_outside_known_stage_rejected(core, tmp_path):
    path = tmp_path / 'uncontrolled.exe'
    path.write_bytes(b'new')
    booter.mark_ready()
    with pytest.raises(booter.BooterError, match='outside'):
        booter.prepare_update(path)
    unregistered = Path(core.root) / 'stage-not-registered'
    unregistered.mkdir()
    booter._private(str(unregistered))
    path = unregistered / 'candidate.exe'
    path.write_bytes(b'new')
    with pytest.raises(booter.BooterError, match='missing'):
        booter.prepare_update(path)


def test_stage_owner_and_write_permission_precheck(core, monkeypatch):
    path = candidate()
    booter.mark_ready()
    stage_name = os.path.join(path.parent.name, 'stage.json')
    booter._write(core.root, stage_name, core.nonce, {'owner': dict(booter._identity(), create_time=1)})
    with pytest.raises(booter.BooterError, match='different core'):
        booter.prepare_update(path)
    assert path.exists()
    booter._write(core.root, stage_name, core.nonce, {'owner': booter._identity()})
    monkeypatch.setattr(os, 'access', lambda *args: False)
    with pytest.raises(booter.BooterError, match='writable'):
        booter.prepare_update(path)
    assert not path.parent.exists()


@pytest.mark.skipif(os.name != 'nt', reason='Windows replacement permissions')
@pytest.mark.parametrize('denied', ['directory', 'target', 'backup'])
def test_update_refuses_unreplaceable_files_before_stopping(core, denied):
    booter.mark_ready()
    path = candidate()
    backup = Path(str(core.target) + '.bak')
    backup.write_bytes(b'previous')
    parent = core.target.parent

    def acl(file, *args):
        subprocess.run(['icacls', str(file), *args], check=True, stdout=subprocess.DEVNULL)

    restricted = core.target if denied == 'target' else backup
    try:
        acl(parent, '/deny', '*S-1-1-0:(WD)' if denied == 'directory' else '*S-1-1-0:(DC)')
        if denied != 'directory':
            acl(restricted, '/deny', '*S-1-1-0:(DE)')  # 只拒绝 DELETE，保留读取和同步权限。
        with pytest.raises(booter.UpdatePermissionError):
            booter.prepare_update(path)
        assert booter.runtime_info()['ready']
        assert core.target.read_bytes() == b'old'
        assert backup.read_bytes() == b'previous'
        assert not path.parent.exists()
    finally:
        acl(parent, '/remove:d', '*S-1-1-0')
        if denied != 'directory':
            acl(restricted, '/remove:d', '*S-1-1-0')


def test_writable_installation_skips_windows_consent(core, monkeypatch):
    monkeypatch.setattr(booter, '_can_request_elevation', lambda: pytest.fail('unexpected elevation check'))
    assert not booter._requires_elevation(str(core.target))
    assert candidate().is_file()


@pytest.mark.skipif(os.name != 'nt', reason='Windows file ownership')
def test_current_owner_can_secure_lock_without_write_owner(tmp_path, monkeypatch):
    import ctypes
    import win32api
    import win32con
    import win32security as security

    host = install_host(tmp_path)
    token = security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    user = security.GetTokenInformation(token, security.TokenUser)[0]
    load = ctypes.WinDLL
    advapi = load('advapi32', use_last_error=True)
    set_security = advapi.SetFileSecurityW
    set_security.argtypes = [ctypes.c_wchar_p, ctypes.c_ulong, ctypes.c_void_p]

    def modify_only(path, flags, descriptor):
        owner = security.GetFileSecurity(path, security.OWNER_SECURITY_INFORMATION).GetSecurityDescriptorOwner()
        if flags & 1 and owner == user:
            ctypes.set_last_error(5)
            return False
        return set_security(path, flags, descriptor)

    advapi.SetFileSecurityW = modify_only
    monkeypatch.setattr(ctypes, 'WinDLL', lambda name, **kw: advapi if name == 'advapi32' else load(name, **kw))
    booter._install(host)
    assert Path(host['target']).read_bytes() == b'new'
    assert Path(host['target'] + '.bak').read_bytes() == b'old'
    assert not Path(host['target'] + '.olivos-update-lock').exists()


@pytest.mark.skipif(os.name != 'nt', reason='Windows executable preflight')
def test_local_coordinator_rejects_invalid_candidate_before_stopping(core):
    booter.mark_ready()
    path = candidate()
    host = dict(target=str(core.target), stage=str(path.parent), candidate=str(path))
    with pytest.raises(booter.BooterError, match='Invalid Windows update executable'):
        booter._stage_coordinator(host)
    assert booter.runtime_info()['ready'] and core.target.read_bytes() == b'old'
    assert not Path(booter._updater_path(host)).exists()


@pytest.mark.skipif(os.name != 'nt', reason='Windows consent API')
def test_cancelled_windows_consent_keeps_core_and_backup(core, monkeypatch):
    import pywintypes
    from win32com.shell import shell

    booter.mark_ready()
    path = candidate()
    backup = Path(str(core.target) + '.bak')
    backup.write_bytes(b'previous')
    monkeypatch.setattr(booter, '_can_request_elevation', lambda: True)
    monkeypatch.setattr(booter, '_windows_update_access', lambda *args: False)
    assert booter._requires_elevation(str(core.target))
    transaction = 'c' * 32
    directory = Path(core.root) / ('txn-' + transaction)
    directory.mkdir()
    booter._private(str(directory))
    current = booter._identity()
    host = dict(old_parent=current, core=current, target=str(core.target), stage=str(path.parent),
                transaction_id=transaction, elevate=True, candidate=str(path))
    monkeypatch.setattr(booter, '_authenticate_transaction', lambda *args: (core.root, core.nonce, host, {}))
    calls = []

    def decline(**kwargs):
        calls.append((kwargs['lpVerb'], Path(kwargs['lpFile']).name))
        raise pywintypes.error(1223, 'ShellExecuteEx', 'cancelled')

    monkeypatch.setattr(shell, 'ShellExecuteEx', decline)
    assert booter._temporary_update(transaction, booter._updater_path(host)) == 1
    assert calls == [('runas', 'OlivOS.Update.exe')]
    assert booter._tx_read(core.root, core.nonce, transaction, 'temp-status.json')['reason'] == 'uac_cancelled'
    assert booter.runtime_info()['ready']
    assert core.target.read_bytes() == b'old' and backup.read_bytes() == b'previous'
    assert not (directory / 'takeover-launch.json').exists()


def test_candidate_startup_precheck_error_keeps_core_alive(core, monkeypatch):
    path = candidate(executable=True)
    booter.mark_ready()
    errors = []

    def prepare():
        try:
            booter.prepare_update(path)
        except booter.BooterError as error:
            errors.append(str(error))

    def unavailable(*args, **kwargs):
        raise OSError('test candidate is not executable')

    monkeypatch.setattr(booter, '_popen', unavailable)
    thread = threading.Thread(target=prepare)
    thread.start()
    deadline = time.monotonic() + 5
    while booter._read(core.root, 'core-request.json', core.nonce, optional=True) is None:
        assert time.monotonic() < deadline
        thread.join(0.01)
    assert booter._serve_request(core.root, core.nonce, core.manifest, core.generation, None, os.environ) is None
    thread.join(5)
    assert not thread.is_alive()
    assert errors == ['Candidate preflight could not be started']
    assert booter.runtime_info()['managed'] and booter._CONTEXT['pending'] is None
    assert core.target.read_bytes() == b'old'
    assert not path.parent.exists()
    assert not list(Path(core.root).glob('txn-*'))


@pytest.mark.parametrize('before_start', [True, False])
def test_stop_update_disposes_unstarted_or_pending_preflight(core, monkeypatch, before_start):
    booter.mark_ready()
    path = candidate()
    stop = threading.Event()
    if before_start:
        stop.set()
    else:
        # 在宿主收到预检请求、但还没启动安装器时点停止。
        write = booter._write

        def stop_on_prepare(root, name, nonce, values):
            write(root, name, nonce, values)
            if name == 'core-request.json' and values['action'] == 'prepare':
                stop.set()

        monkeypatch.setattr(booter, '_write', stop_on_prepare)
    with pytest.raises(booter.UpdateCancelled):
        booter.prepare_update(path, cancelled=stop)
    request = booter._read(core.root, 'core-request.json', core.nonce, optional=True)
    if before_start:
        assert request is None
    else:
        assert request['action'] == 'cancel' and request['candidate'] == str(path)
        assert booter._serve_request(core.root, core.nonce, core.manifest, core.generation, None, os.environ) is None
    assert booter._CONTEXT['pending'] is None and booter.runtime_info()['ready']
    assert not path.parent.exists() and core.target.read_bytes() == b'old'
    with pytest.raises(booter.BooterError, match='ready update'):
        booter.exit_reason('update')


def test_cancel_is_separate_command_and_update_exit_requires_ready(core):
    booter.mark_ready()
    transaction = 'b' * 32
    booter._CONTEXT['pending'] = transaction
    assert booter.cancel_update()
    request = booter._read(core.root, 'core-request.json', core.nonce)
    assert request['action'] == 'cancel' and request['transaction_id'] == transaction
    with pytest.raises(booter.BooterError, match='ready update'):
        booter.exit_reason('update')
    with pytest.raises(SystemExit) as exited:
        booter.exit_reason('restart')
    assert exited.value.code == booter.RESTART_EXIT
    assert exited.value.olivos_cli is True


def test_immediate_prepare_after_cancel_keeps_supervisor_and_cancels_old_helper(core, monkeypatch):
    booter.mark_ready()
    old, new = 'b' * 32, 'c' * 32
    original = candidate()
    directory = Path(core.root) / ('txn-' + old)
    directory.mkdir()
    booter._private(str(directory))
    booter._CONTEXT['pending'] = old
    assert booter.cancel_update()
    path = candidate(executable=True)
    request = {'action': 'prepare', 'transaction_id': new, 'generation': core.generation,
               'candidate': str(path), 'core': booter._identity()}
    booter._write(core.root, 'core-request.json', core.nonce, request)
    monkeypatch.setattr(booter, '_popen', lambda *args, **kwargs: SimpleNamespace(pid=os.getpid()))

    def reaped(**kwargs):
        assert booter._tx_read(core.root, core.nonce, old, 'command.json')['decision'] == 'cancel'
        assert original.exists()
        return 0

    monkeypatch.setattr(booter, '_wait_release', lambda *args, **kwargs: None)
    old_pending = {'transaction_id': old, 'launcher': booter._identity(), 'process': SimpleNamespace(wait=reaped),
                   'candidate': str(original), 'stage': str(original.parent)}
    pending = booter._serve_request(core.root, core.nonce, core.manifest, core.generation, old_pending, os.environ)
    assert pending['transaction_id'] == new
    assert not directory.exists() and not original.parent.exists()
    assert path.exists()


def test_cancelled_unstarted_stage_cannot_be_reused_and_is_cleaned_before_retry(core, monkeypatch):
    booter.mark_ready()
    original = candidate()
    transaction = 'a' * 32
    current = booter._identity()
    marker = os.path.join(original.parent.name, 'stage.json')
    booter._write(core.root, marker, core.nonce, {'owner': current, 'transaction_id': transaction})
    booter._write(core.root, 'core-request.json', core.nonce, {'transaction_id': transaction,
                  'action': 'prepare', 'candidate': str(original), 'generation': core.generation, 'core': current})
    booter._CONTEXT['pending'] = transaction
    assert booter.cancel_update()
    with pytest.raises(booter.BooterError, match='assigned to a transaction'):
        booter.prepare_update(original)
    assert original.exists()

    retry = candidate(executable=True)
    booter._write(core.root, 'core-request.json', core.nonce, {'transaction_id': 'c' * 32,
                  'action': 'prepare', 'candidate': str(retry), 'generation': core.generation, 'core': current})
    monkeypatch.setattr(booter, '_popen', lambda *args, **kwargs: SimpleNamespace(pid=os.getpid()))
    pending = booter._serve_request(core.root, core.nonce, core.manifest, core.generation, None, os.environ)
    assert Path(pending['stage']) == retry.parent and retry.exists()
    if os.name == 'nt':
        assert Path(pending['candidate']).read_bytes() == core.target.read_bytes()
        assert not (retry.parent / 'OlivOS.Update.exe').exists()
    else:
        assert pending['candidate'] == str(retry)
    assert not original.parent.exists()


def test_update_exit_records_explicit_transaction(core):
    transaction = 'b' * 32
    booter._CONTEXT['pending'] = transaction
    booter._write(core.root, 'core-response.json', core.nonce, {'transaction_id': transaction, 'state': 'ready'})
    with pytest.raises(SystemExit) as exited:
        booter.exit_reason('update')
    assert exited.value.code == booter.UPDATE_EXIT
    assert booter._read(core.root, 'core-status.json', core.nonce)['transaction_id'] == transaction


def test_external_stop_request_requires_matching_generation(core):
    booter._write(core.root, 'core-control.json', core.nonce,
                  {'generation': 'old-generation', 'action': 'stop'})
    assert not booter.stop_requested()
    booter._write(core.root, 'core-control.json', core.nonce,
                  {'generation': core.generation, 'action': 'stop'})
    assert booter.stop_requested()


def test_source_and_docker_do_not_support_self_update(core, monkeypatch):
    monkeypatch.setattr(booter, '_container', lambda: True)
    root, nonce, manifest = booter._new_session([str(core.target)], [], True)
    try:
        assert not manifest['update_supported']
    finally:
        shutil.rmtree(root)
    root, nonce, manifest = booter._new_session([sys.executable], [], False)
    try:
        assert not manifest['update_supported']
    finally:
        shutil.rmtree(root)


def test_frozen_environment_uses_public_pyinstaller_flags_without_private_changes():
    env = {'_PYI_ARCHIVE_FILE': 'private', '_PYI_PARENT_PROCESS_LEVEL': '2', 'SECRET': 'not-logged',
           'LD_LIBRARY_PATH': 'unpacked', 'LD_LIBRARY_PATH_ORIG': 'original'}
    result = booter._launch_env(env, temporary=True, independent=True, packager='pyinstaller')
    assert result['PYINSTALLER_RESET_ENVIRONMENT'] == '1'
    assert result['PYINSTALLER_SUPPRESS_SPLASH_SCREEN'] == '1'
    assert result['_PYI_ARCHIVE_FILE'] == 'private' and result['_PYI_PARENT_PROCESS_LEVEL'] == '2'
    assert result['SECRET'] == 'not-logged'
    assert env.get('PYINSTALLER_RESET_ENVIRONMENT') is None


@pytest.mark.parametrize('original', [None, '0', '1'])
def test_formal_core_restores_splash_setting_after_temporary_launches(original):
    env = {} if original is None else {'PYINSTALLER_SUPPRESS_SPLASH_SCREEN': original}
    temporary = booter._launch_env(env, temporary=True, independent=True, packager='pyinstaller')
    takeover = booter._launch_env(temporary, temporary=True, independent=True, packager='pyinstaller')
    core_env = booter._launch_env(takeover, independent=True, packager='pyinstaller')
    assert core_env.get('PYINSTALLER_SUPPRESS_SPLASH_SCREEN') == original
    assert booter._SPLASH_ENV not in core_env
    assert env.get('PYINSTALLER_SUPPRESS_SPLASH_SCREEN') == original


def test_nuitka_independent_launch_removes_only_confirmed_parent_environment():
    env = {'NUITKA_ONEFILE_PARENT': '42', 'NUITKA_ONEFILE_START': 'time', 'NUITKA_ONEFILE_DIRECTORY': 'old',
           'NUITKA_ORIGINAL_ARGV0': 'old.exe', 'KEEP': 'yes'}
    result = booter._launch_env(env, independent=True, packager='nuitka')
    assert result == {'KEEP': 'yes', 'PYINSTALLER_RESET_ENVIRONMENT': '1'}


@pytest.mark.parametrize('temporary,gui,console,hidden', [
    (True, False, True, False), (True, False, False, True), (True, True, True, True),
    (False, True, False, True), (False, False, True, False),
])
@pytest.mark.parametrize('detach_stdio', [False, True])
def test_windows_update_preserves_console_visibility(monkeypatch, temporary, gui, console, hidden, detach_stdio):
    calls = []
    if gui:
        monkeypatch.setattr(sys, 'stdout', None)
    monkeypatch.setattr(booter, '_has_windows_console', lambda: console)
    monkeypatch.setattr(subprocess, 'Popen', lambda command, **kwargs: calls.append((command, kwargs)))
    booter._popen([sys.executable], os.getcwd(), {}, temporary=temporary, detach_stdio=detach_stdio)
    options = calls[0][1]
    assert options['shell'] is False
    if os.name == 'nt':
        assert bool(options['creationflags'] & subprocess.CREATE_NO_WINDOW) == hidden
        assert options['creationflags'] & subprocess.CREATE_NEW_PROCESS_GROUP
        assert 'stdin' not in options and 'stdout' not in options and 'stderr' not in options
    else:
        assert options['start_new_session'] is True
        if detach_stdio:
            assert options['stdin'] is subprocess.DEVNULL
            assert options['stdout'] is subprocess.DEVNULL
            assert options['stderr'] is subprocess.DEVNULL
        else:
            assert 'stdin' not in options and 'stdout' not in options and 'stderr' not in options


@pytest.mark.parametrize('detach_stdio', [False, True])
def test_posix_popen_detaches_stdio_only_when_requested(monkeypatch, detach_stdio):
    calls = []
    monkeypatch.setattr(booter.os, 'name', 'posix')
    monkeypatch.setattr(subprocess, 'Popen', lambda command, **kwargs: calls.append((command, kwargs)))
    booter._popen([sys.executable], os.getcwd(), {}, temporary=True, detach_stdio=detach_stdio)
    options = calls[0][1]
    assert options['shell'] is False
    assert options['start_new_session'] is True
    assert 'creationflags' not in options
    if detach_stdio:
        assert options['stdin'] is subprocess.DEVNULL
        assert options['stdout'] is subprocess.DEVNULL
        assert options['stderr'] is subprocess.DEVNULL
    else:
        assert 'stdin' not in options and 'stdout' not in options and 'stderr' not in options


def _capture_posix_popen_options(monkeypatch, real_popen, command, cwd, env, **kwargs):
    captured = []
    with monkeypatch.context() as mp:
        mp.setattr(subprocess, 'Popen', lambda cmd, **opts: captured.append((cmd, opts)))
        mp.setattr(booter.os, 'name', 'posix')
        real_popen(command, cwd, env, **kwargs)
    return captured[0][1]


def test_serve_request_updater_spawn_detaches_stdio_on_posix(core, monkeypatch):
    booter.mark_ready()
    path = candidate(executable=True)
    transaction = 'a' * 32
    booter._write(core.root, 'core-request.json', core.nonce, {
        'action': 'prepare', 'transaction_id': transaction, 'generation': core.generation,
        'candidate': str(path), 'core': booter._identity(),
    })
    real_popen = booter._popen
    popen_calls = []

    def record_popen(command, cwd, env, **kwargs):
        popen_calls.append((command, cwd, env, kwargs))
        return SimpleNamespace(pid=os.getpid())

    monkeypatch.setattr(booter, '_popen', record_popen)
    pending = booter._serve_request(core.root, core.nonce, core.manifest, core.generation, None, os.environ)
    assert pending is not None and pending['transaction_id'] == transaction
    assert len(popen_calls) == 1
    command, cwd, env, kwargs = popen_calls[0]
    assert kwargs == {'temporary': True, 'detach_stdio': True}
    options = _capture_posix_popen_options(monkeypatch, real_popen, command, cwd, env, **kwargs)
    assert options['start_new_session'] is True
    assert options['stdin'] is subprocess.DEVNULL
    assert options['stdout'] is subprocess.DEVNULL
    assert options['stderr'] is subprocess.DEVNULL


def test_temporary_update_takeover_spawn_detaches_stdio_on_posix(core, monkeypatch):
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    transaction = 'b' * 32
    directory = Path(core.root) / ('txn-' + transaction)
    directory.mkdir()
    booter._private(str(directory))
    current = booter._identity()
    host = {
        'old_parent': current, 'core': dict(current, pid=current['pid'] + 1),
        'core_launcher': current, 'old_outer': [], 'target': str(core.target),
        'entry': [str(core.target)], 'argv': ['--noblock'], 'cwd': str(core.target.parent),
    }
    monkeypatch.setattr(booter, '_authenticate_transaction', lambda *args: (core.root, core.nonce, host, {}))
    monkeypatch.setattr(booter, '_check_candidate', lambda *args: None)
    monkeypatch.setattr(booter, '_alive', lambda identity: True)

    def read_transaction(root, nonce, tx, name, optional=False):
        if name == 'command.json':
            return {'decision': 'commit'}
        if name == 'takeover-status.json':
            return {'state': 'accepted', 'process': current}
        return None

    monkeypatch.setattr(booter, '_tx_read', read_transaction)
    booter._write(core.root, 'core-status.json', core.nonce,
                  {'exit_reason': booter.UPDATE_EXIT, 'transaction_id': transaction})
    monkeypatch.setattr(booter, '_wait_release', lambda *args, **kwargs: None)
    monkeypatch.setattr(booter, '_install', lambda value: None)
    monkeypatch.setattr(booter, '_belongs_to_launch', lambda *args: True)
    real_popen = booter._popen
    popen_calls = []

    def record_popen(command, cwd, env, **kwargs):
        popen_calls.append((command, cwd, env, kwargs))
        return SimpleNamespace(pid=os.getpid(), poll=lambda: None)

    monkeypatch.setattr(booter, '_popen', record_popen)
    assert booter._temporary_update(transaction, str(core.target)) == 0
    assert len(popen_calls) == 1
    command, cwd, env, kwargs = popen_calls[0]
    assert kwargs == {'detach_stdio': True}
    options = _capture_posix_popen_options(monkeypatch, real_popen, command, cwd, env, **kwargs)
    assert options['start_new_session'] is True
    assert options['stdin'] is subprocess.DEVNULL
    assert options['stdout'] is subprocess.DEVNULL
    assert options['stderr'] is subprocess.DEVNULL


def test_supervise_core_spawn_preserves_inherited_stdio_across_restarts(core, monkeypatch):
    current = booter._identity()
    real_popen = booter._popen
    popen_calls = []
    exit_codes = [booter.RESTART_EXIT, 0]

    def launch(command, cwd, env, **kwargs):
        popen_calls.append((command, cwd, env, kwargs))
        code = exit_codes[len(popen_calls) - 1]
        generation = command[-1].split('=', 1)[1]
        status = {'generation': generation, 'process': current, 'ready': True}
        if code == booter.RESTART_EXIT:
            status['exit_reason'] = booter.RESTART_EXIT
        booter._write(core.root, 'core-status.json', core.nonce, status)
        return SimpleNamespace(pid=os.getpid(), poll=lambda: code, wait=lambda: code)

    monkeypatch.setattr(booter, '_new_session', lambda *args: (core.root, core.nonce, core.manifest))
    monkeypatch.setattr(booter, '_popen', launch)
    monkeypatch.setattr(booter.signal, 'signal', lambda *args: None)
    assert booter._supervise([str(core.target)], [], True) == 0
    assert len(popen_calls) == 2
    for command, cwd, env, kwargs in popen_calls:
        assert kwargs.get('detach_stdio', False) is False
        options = _capture_posix_popen_options(monkeypatch, real_popen, command, cwd, env, **kwargs)
        assert options['start_new_session'] is True
        assert 'stdin' not in options and 'stdout' not in options and 'stderr' not in options


def install_host(tmp_path, old=b'old', new=b'new'):
    target = tmp_path / 'formal.exe'
    target.write_bytes(old)
    staged = tmp_path / 'candidate.exe'
    staged.write_bytes(new)
    return {'target': str(target), 'candidate': str(staged), 'transaction_id': 'c' * 32}


def test_single_backup_is_preserved_across_updates_without_rollback(tmp_path):
    host = install_host(tmp_path)
    os.utime(host['target'], (1600000000, 1600000000))
    os.utime(host['candidate'], (1700000000, 1700000000))
    booter._install(host)
    assert Path(host['target']).read_bytes() == b'new'
    backup = Path(host['target'] + '.bak')
    assert backup.read_bytes() == b'old'
    assert backup.stat().st_mtime == 1600000000
    assert Path(host['target']).stat().st_mtime == 1700000000
    Path(host['candidate']).write_bytes(b'next')
    booter._install(host)
    assert backup.read_bytes() == b'new'
    assert Path(host['target']).read_bytes() == b'next'
    assert len(list(tmp_path.glob('*.bak'))) == 1
    assert not list(tmp_path.glob('.olivos-candidate-*'))
    assert not list(tmp_path.glob('*.olivos-update-lock'))


def test_post_install_lock_cleanup_failure_returns_warning_without_rollback(tmp_path, monkeypatch):
    host = install_host(tmp_path)
    unlink = os.unlink

    def deny_lock(path, *args, **kwargs):
        if str(path) == host['target'] + '.olivos-update-lock':
            raise PermissionError('fixture lock cleanup denied')
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(os, 'unlink', deny_lock)
    warning = booter._install(host)
    assert 'lock cleanup failed' in warning
    assert Path(host['target']).read_bytes() == b'new'
    assert Path(host['target'] + '.bak').read_bytes() == b'old'


def test_failed_replacement_does_not_restore_or_retry(tmp_path, monkeypatch):
    host = install_host(tmp_path)
    calls = []
    original_replace = os.replace

    def denied(source, target):
        if str(target) == host['target']:
            calls.append((source, target))
            raise PermissionError('fake file occupied')
        return original_replace(source, target)

    monkeypatch.setattr(os, 'replace', denied)
    with pytest.raises(PermissionError):
        booter._install(host)
    assert len(calls) == 1
    assert Path(host['target']).read_bytes() == b'old'
    assert Path(host['target'] + '.bak').read_bytes() == b'old'
    assert not list(tmp_path.glob('.olivos-candidate-*'))


def test_transaction_cleanup_never_deletes_other_stages_or_shared_resources(core, tmp_path, monkeypatch):
    path = candidate()
    untouched = candidate()
    shared = tmp_path / 'resource'
    shared.mkdir()
    (shared / 'keep').write_text('keep')
    transaction = 'd' * 32
    transaction_dir = Path(core.root) / ('txn-' + transaction)
    transaction_dir.mkdir()
    booter._private(str(transaction_dir))
    (transaction_dir / 'temporary').write_text('test')
    host = {'candidate': str(path), 'stage': str(path.parent), 'core': booter._identity(),
            'old_parent': booter._identity(), 'transaction_id': transaction}
    with pytest.raises(booter.BooterError, match='still owned'):
        booter._cleanup_transaction(core.root, core.nonce, host)
    monkeypatch.setattr(booter, '_alive', lambda identity: False)
    booter._cleanup_transaction(core.root, core.nonce, host)
    assert not path.parent.exists() and not transaction_dir.exists()
    assert untouched.exists() and (shared / 'keep').read_text() == 'keep'
    with pytest.raises(booter.BooterError):
        booter._safe_remove_tree(core.root, str(shared))


def test_release_wait_observes_old_bootloader_and_pid_reuse(monkeypatch):
    identity = booter._identity()
    observations = iter([True, True, False])
    pauses = []
    monkeypatch.setattr(booter, '_alive', lambda item: next(observations))
    monkeypatch.setattr(time, 'sleep', lambda delay: pauses.append(delay))
    booter._wait_release([identity])
    assert pauses == [booter._POLL, booter._POLL]


def test_signal_rechecks_process_creation_time_before_delivery(monkeypatch):
    identity = {'pid': 123, 'create_time': 100.0}
    delivered = []
    process = SimpleNamespace(pid=123, create_time=lambda: 101.0, send_signal=lambda signum: delivered.append(signum))
    monkeypatch.setattr(booter._psutil(), 'Process', lambda pid: process)
    assert not booter._signal_verified(identity, 15)
    assert delivered == []
    process.create_time = lambda: 100.0
    assert booter._signal_verified(identity, 15)
    assert delivered == [15]


def test_release_timeout_does_not_kill_unknown_process(monkeypatch):
    identity = booter._identity()
    monkeypatch.setattr(booter, '_alive', lambda item: True)
    monkeypatch.setattr(os, 'kill', lambda *args: pytest.fail('release wait killed a process'))
    with pytest.raises(booter.BooterError, match='no process was killed'):
        booter._wait_release([identity], timeout=0)


def test_unknown_target_occupant_blocks_replacement(monkeypatch):
    monkeypatch.setattr(booter, '_target_occupants', lambda target: [booter._identity()])
    with pytest.raises(booter.BooterError, match='release'):
        booter._wait_release([], target='formal.exe', timeout=0)


HELPER = r'''
import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, REPO)
import olivos_booter as b
# Windows CI 的进程启动可能明显慢于本地；这里只缩短真实预算，不改变路径语义。
b._PREPARE_TIMEOUT = 30
b._RELEASE_TIMEOUT = 5
b._READY_TIMEOUT = 30
base = Path(os.environ['TEST_BASE'])
argv = sys.argv[1:]
dist = None
if argv[:1] == ['--dist']:
    dist = argv[1]
    argv = argv[2:]
original_popen = b._popen
if dist:
    sys.frozen = True
    artifact = Path(dist).read_bytes()
    if os.name == 'nt' and artifact.startswith(b'MZ'):
        # 仅借用本地 Python 的 PE 作为候选数据。实际启动的始终是隔离测试脚本。
        assert not any(arg.startswith(b._TEMP) for arg in argv), 'candidate ran as Windows installer'
        artifact = b'new'
    if artifact == b'old':
        identity = dict(NEW_IDENTITY, tag='1.0.9-beta.9')
    elif artifact == b'new':
        identity = NEW_IDENTITY
    else:
        identity = json.loads(artifact)
    sys.modules['_olivos_release_identity'] = SimpleNamespace(IDENTITY=identity)
    b._container = lambda: False
    def fake_distribution(command, cwd, env, **kwargs):
        assert command[0] != sys.executable
        return original_popen([sys.executable, __file__, '--dist', command[0]] + command[1:], cwd, env, **kwargs)
    b._popen = fake_distribution
    entry = [dist]
    if os.environ.get('TEST_PREPARE_ERROR') and any(item.startswith(b._TEMP) for item in argv):
        if os.environ['TEST_PREPARE_ERROR'] == 'lock':
            private = b._private
            def deny_lock(path):
                if Path(path).parent == base and Path(path).name.startswith('.olivos-write-probe-'):
                    raise b.BooterError('SetFileSecurityW failed (WinError 5)')
                private(path)
            b._private = deny_lock
        else:
            def denied(*args):
                raise PermissionError('fixture ownership preservation denied')
            b._copy_permissions = denied
else:
    entry = [sys.executable, '-B', '-O', __file__]
def event(name, **values):
    with (base / 'events.lock').open('a+b') as lock:
        lock.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            with (base / 'events.jsonl').open('a', encoding='utf-8') as stream:
                stream.write(json.dumps(dict(event=name, **values)) + '\n')
        finally:
            lock.seek(0)
            if os.name == 'nt':
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
if '--booter' in argv:
    event('host', pid=os.getpid())
    if os.environ.get('TEST_SELF_TERM'):
        import signal
        import threading
        def stop_host():
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                events = base / 'events.jsonl'
                if events.exists() and '"event": "core"' in events.read_text():
                    signal.raise_signal(signal.SIGTERM)
                    return
                time.sleep(.01)
        threading.Thread(target=stop_host, daemon=True).start()
code = b.bootstrap(argv, entry=entry)
if code is not None:
    event('updater_exit' if any(item.startswith(b._TEMP) for item in argv) else 'host_exit', code=code)
    raise SystemExit(code)
assert b.runtime_info()['managed']
assert 'OlivOS' not in sys.modules
if dist:
    if artifact == b'old':
        b.mark_ready()
        directory = Path(b.new_update_directory())
        staged = directory / 'OlivOS.exe'
        if os.name == 'nt':
            import shutil
            shutil.copyfile(sys.executable, staged)
        else:
            staged.write_bytes(b'new')
        event('old_ready', stage=str(directory))
        try:
            result = b.prepare_update(staged, request_id=UPDATE_REQUEST_ID)
        except b.BooterError as error:
            if not os.environ.get('TEST_PREPARE_ERROR'):
                raise
            info = b.runtime_info()
            event('rejected', error=str(error), old_ready=info['ready'], receipt=info.get('update_request_id'),
                  staged_removed=not directory.exists(), transactions_removed=not list(directory.parent.glob('txn-*')))
            raise SystemExit(0)
        event('prepared', transaction=result['transaction_id'], receipt=b.runtime_info().get('update_request_id'))
        if os.environ.get('TEST_CANCEL'):
            assert b.cancel_update()
            event('cancelled')
            time.sleep(.2)
            raise SystemExit(0)
        if os.environ.get('TEST_RAW_UPDATE'):
            raise SystemExit(76)
        b.exit_reason('update')
    else:
        event('new_core', pid=os.getpid())
        if os.environ.get('TEST_NEW_FAIL'):
            raise SystemExit(1)
        b.mark_ready()
        event('new_ready', identity=b.release_identity(), receipt=b.runtime_info().get('update_request_id'))
        raise SystemExit(0)
else:
    b.mark_ready()
    counter = base / 'counter'
    count = int(counter.read_text()) if counter.exists() else 0
    counter.write_text(str(count + 1))
    event('core', pid=os.getpid(), argv=argv, optimized=sys.flags.optimize, cwd=os.getcwd(),
          secret=os.environ['TEST_SECRET'])
    if '--stop-test' in argv:
        import signal
        signal.signal(signal.SIGTERM, lambda *args: None)
        if os.environ.get('TEST_STOP_NEVER'):
            while True:
                time.sleep(1)
        deadline = time.monotonic() + 45
        while not b.stop_requested():
            if time.monotonic() >= deadline:
                event('stop_timeout')
                raise SystemExit(128 + signal.SIGTERM)
            time.sleep(.01)
        event('stopped')
        raise SystemExit(75)
    if count < int(os.environ.get('TEST_RESTARTS', '0')):
        b.exit_reason('restart')
    raise SystemExit(int(os.environ.get('TEST_EXIT', '0')))
'''


def helper_program(tmp_path):
    path = tmp_path / 'fake_core.py'
    path.write_text('REPO = %r\nNEW_IDENTITY = %r\nUPDATE_REQUEST_ID = %r\n' %
                    (str(REPO), NEW_IDENTITY, UPDATE_REQUEST_ID) + HELPER, encoding='utf-8')
    return path


def _read_events(path):
    if not path.exists():
        return []
    events = []
    for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            pass
    return events


def run_helper(tmp_path, env=None, frozen=False, argv=None, timeout=60):
    path = helper_program(tmp_path)
    command = [sys.executable, str(path)]
    target = tmp_path / 'formal.exe'
    if frozen:
        target.write_bytes(b'old')
        command += ['--dist', str(target)]
    command += ['--booter'] + (argv or [])
    environment = dict(os.environ, TEST_BASE=str(tmp_path), TEST_SECRET='sentinel-not-for-logging')
    env = env or {}
    environment.update(env)
    output_path = tmp_path / 'helper-output.log'
    with output_path.open('w', encoding='utf-8') as output:
        process = subprocess.Popen(command, cwd=str(tmp_path), env=environment,
                                   stdout=output, stderr=subprocess.STDOUT)
        try:
            returncode = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            events_path = tmp_path / 'events.jsonl'
            events = _read_events(events_path)
            try:
                children = psutil.Process(process.pid).children(recursive=True)
            except psutil.Error:
                children = []
            for child in children:
                try:
                    child.kill()
                except psutil.Error:
                    pass
            try:
                process.kill()
            except OSError:
                pass
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            output.flush()
            try:
                detail = output_path.read_text(encoding='utf-8', errors='replace')[-2000:]
            except OSError:
                detail = '<output unavailable>'
            pytest.fail('fake booter helper timed out: events=%r output=%s' % (
                [event.get('event') for event in events[-8:]], detail))
    result = subprocess.CompletedProcess(command, returncode)
    output_text = output_path.read_text(encoding='utf-8', errors='replace')
    result.stderr = output_text
    events_path = tmp_path / 'events.jsonl'
    events = [json.loads(line) for line in events_path.read_text().splitlines()] if events_path.exists() else []
    # updater/新宿主是独立进程，旧宿主退出后仅等待测试的完成事件；不启动真实发行物。
    no_replacement = ('TEST_CANCEL', 'TEST_RAW_UPDATE', 'TEST_PREPARE_ERROR')
    if frozen and not any(key in env for key in no_replacement):
        deadline = time.monotonic() + 60
        while not any(event['event'] == 'new_ready' or event['event'] == 'new_core'
                      and env.get('TEST_NEW_FAIL') for event in events):
            assert time.monotonic() < deadline, result.stderr
            time.sleep(.02)
            events = [json.loads(line) for line in events_path.read_text().splitlines()]
        # 新 core 后仍有新宿主的退出事件；确保测试临时目录不在运行进程中。
        while len([event for event in events if event['event'] == 'host_exit']) < 2:
            assert time.monotonic() < deadline, result.stderr
            time.sleep(.02)
            events = [json.loads(line) for line in events_path.read_text().splitlines()]
    return result, events, target


@pytest.mark.parametrize('code', [0, 1, 2, 75, 76])
def test_subprocess_only_explicit_restart_exit_relaunches(tmp_path, code):
    result, events, target = run_helper(tmp_path, env={'TEST_EXIT': str(code)})
    assert result.returncode == code
    assert len([event for event in events if event['event'] == 'core']) == 1
    assert 'sentinel-not-for-logging' not in result.stderr


def test_subprocess_restart_preserves_cwd_env_flags_and_noblock(tmp_path):
    result, events, target = run_helper(tmp_path, env={'TEST_RESTARTS': '2'},
                                        argv=['--basic-conf', 'a path.json', '--lang=en-US'])
    assert result.returncode == 0, result.stderr
    cores = [event for event in events if event['event'] == 'core']
    assert len(cores) == 3
    assert cores[0]['argv'] == ['--basic-conf', 'a path.json', '--lang=en-US']
    for event in cores[1:]:
        assert event['argv'] == cores[0]['argv'] + ['--noblock']
    assert all(event['optimized'] == 1 and event['cwd'] == str(tmp_path)
               and event['secret'] == 'sentinel-not-for-logging' for event in cores)
    assert 'sentinel-not-for-logging' not in result.stderr


def test_subprocess_update_handshake_no_mutual_wait_and_transaction_cleanup(tmp_path):
    result, events, target = run_helper(tmp_path, env={}, frozen=True)
    assert result.returncode == 0, result.stderr
    assert target.read_bytes() == (Path(sys.executable).read_bytes() if os.name == 'nt' else b'new')
    assert not list(tmp_path.glob('*.olivos-update-lock'))
    assert not list(tmp_path.glob('.olivos-*-probe-*'))
    assert Path(str(target) + '.bak').read_bytes() == b'old'
    names = [event['event'] for event in events]
    assert names.index('prepared') < names.index('new_core') < names.index('new_ready')
    assert next(event for event in events if event['event'] == 'prepared')['receipt'] is None
    ready = next(event for event in events if event['event'] == 'new_ready')
    assert ready['identity'] == NEW_IDENTITY
    assert ready['receipt'] == UPDATE_REQUEST_ID
    assert not Path(next(event['stage'] for event in events if event['event'] == 'old_ready')).exists()
    assert len(list(tmp_path.glob('*.bak'))) == 1


@pytest.mark.parametrize('failure,expected', [
    ('copy', 'Update filesystem or process operation failed'),
    pytest.param('lock', 'Cannot secure the Windows update lock: SetFileSecurityW failed (WinError 5)',
                 marks=pytest.mark.skipif(os.name != 'nt', reason='Windows lock security')),
])
def test_subprocess_preflight_filesystem_error_cleans_stage_and_keeps_old_core(tmp_path, failure, expected):
    backup = tmp_path / 'formal.exe.bak'
    backup.write_bytes(b'previous')
    result, events, target = run_helper(tmp_path, env={'TEST_PREPARE_ERROR': failure}, frozen=True)
    assert result.returncode == 0, result.stderr
    assert target.read_bytes() == b'old' and backup.read_bytes() == b'previous'
    assert not list(tmp_path.glob('.olivos-*-probe-*'))
    rejected = next(event for event in events if event['event'] == 'rejected')
    assert rejected['error'] == expected
    assert rejected['old_ready'] and rejected['staged_removed'] and rejected['transactions_removed']
    assert not any(event['event'] in ('prepared', 'new_core') for event in events)
    root = Path(next(event['stage'] for event in events if event['event'] == 'old_ready')).parent
    assert (root / 'booter-error.json').is_file()
    shutil.rmtree(root)


def test_subprocess_update_cancel_keeps_old_core_and_executable(tmp_path):
    result, events, target = run_helper(tmp_path, env={'TEST_CANCEL': '1'}, frozen=True)
    assert result.returncode == 0, result.stderr
    assert target.read_bytes() == b'old'
    assert not Path(str(target) + '.bak').exists()
    assert not any(event['event'] == 'new_core' for event in events)
    assert any(event['event'] == 'cancelled' for event in events)


def test_subprocess_raw_update_exit_without_reason_does_not_upgrade(tmp_path):
    result, events, target = run_helper(tmp_path, env={'TEST_RAW_UPDATE': '1'}, frozen=True)
    assert result.returncode == 76, result.stderr
    assert target.read_bytes() == b'old'
    assert not Path(str(target) + '.bak').exists()
    assert 'without a ready transaction' in result.stderr


def test_subprocess_new_core_failure_never_rolls_back_or_retries(tmp_path):
    result, events, target = run_helper(tmp_path, env={'TEST_NEW_FAIL': '1'}, frozen=True)
    assert result.returncode == 0, result.stderr
    assert target.read_bytes() == (Path(sys.executable).read_bytes() if os.name == 'nt' else b'new')
    assert Path(str(target) + '.bak').read_bytes() == b'old'
    assert len([event for event in events if event['event'] == 'new_core']) == 1
    assert [event['code'] for event in events if event['event'] == 'host_exit'] == [0, 1]


def test_subprocess_external_term_is_cooperative_and_blocks_restart(tmp_path):
    import signal
    # Windows os.kill(SIGTERM) 等价于强杀，假宿主用 raise_signal 注入真实 Python handler。
    result, events, target = run_helper(tmp_path, env={'TEST_SELF_TERM': '1'}, argv=['--stop-test'])
    assert result.returncode == 128 + signal.SIGTERM, result.stderr
    assert any(event['event'] == 'stopped' for event in events)
    assert len([event for event in events if event['event'] == 'core']) == 1


def test_subprocess_helper_timeout_fails_fast_and_reaps_core(tmp_path):
    # core 永不响应 stop 时，run_helper 必须快速失败并清理它，不能等 CI 取消。
    with pytest.raises(pytest.fail.Exception, match='fake booter helper timed out'):
        run_helper(tmp_path, env={'TEST_STOP_NEVER': '1'}, argv=['--stop-test'],
                   timeout=SUBPROCESS_STARTUP_TIMEOUT)
    events = _read_events(tmp_path / 'events.jsonl')
    pid = next(event['pid'] for event in events if event['event'] == 'core')
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        try:
            process = psutil.Process(pid)
            status = process.status()
        except psutil.Error:
            break
        if status == getattr(psutil, 'STATUS_ZOMBIE', 'zombie'):
            break
        time.sleep(.05)
    else:
        pytest.fail('fake core {0} is still running after helper timeout'.format(pid))


def test_real_subprocess_bootloader_release_is_waited_without_kill(tmp_path):
    helper = tmp_path / 'fake_outer.py'
    ready, release = tmp_path / 'outer-ready', tmp_path / 'outer-release'
    helper.write_text(
        'import sys, time\nfrom pathlib import Path\n'
        'Path(sys.argv[1]).write_text("ready")\n'
        'while not Path(sys.argv[2]).exists():\n    time.sleep(.01)\n', encoding='utf-8')
    process = subprocess.Popen([sys.executable, str(helper), str(ready), str(release)])
    completed = threading.Event()
    errors = []
    try:
        deadline = time.monotonic() + SUBPROCESS_STARTUP_TIMEOUT
        while not ready.exists():
            assert time.monotonic() < deadline
            time.sleep(.01)
        identity = booter._identity(process.pid)

        def wait_outer():
            try:
                booter._wait_release([identity], timeout=SUBPROCESS_STARTUP_TIMEOUT)
                completed.set()
            except Exception as error:
                errors.append(error)

        thread = threading.Thread(target=wait_outer)
        thread.start()
        assert not completed.wait(.1)
        release.write_text('release')
        assert process.wait(timeout=SUBPROCESS_STARTUP_TIMEOUT) == 0
        thread.join(SUBPROCESS_STARTUP_TIMEOUT)
        assert completed.is_set() and not errors
    finally:
        release.write_text('release')
        process.wait(timeout=SUBPROCESS_STARTUP_TIMEOUT)


def test_failed_candidate_copy_removes_only_its_partial_file(tmp_path, monkeypatch):
    host = install_host(tmp_path)
    unrelated = tmp_path / '.olivos-candidate-unrelated'
    unrelated.write_bytes(b'keep')

    def fail_copy(source, destination, length):
        destination.write(b'partial')
        raise OSError('fake disk full')

    monkeypatch.setattr(shutil, 'copyfileobj', fail_copy)
    with pytest.raises(OSError):
        booter._install(host)
    assert not (tmp_path / ('.olivos-candidate-' + host['transaction_id'])).exists()
    assert unrelated.read_bytes() == b'keep'
    assert Path(host['target']).read_bytes() == b'old'
    assert not Path(host['target'] + '.bak').exists()


def test_existing_same_name_candidate_is_not_deleted_on_failure(tmp_path):
    host = install_host(tmp_path)
    existing = tmp_path / ('.olivos-candidate-' + host['transaction_id'])
    existing.write_bytes(b'not-owned-by-this-copy')
    with pytest.raises(FileExistsError):
        booter._install(host)
    assert existing.read_bytes() == b'not-owned-by-this-copy'
    assert Path(host['target']).read_bytes() == b'old'


def test_final_update_handoff_honors_cancel_accepted_after_last_supervisor_poll(core, monkeypatch):
    transaction = 'e' * 32
    path = candidate()
    directory = Path(core.root) / ('txn-' + transaction)
    directory.mkdir()
    booter._private(str(directory))
    current = booter._identity()
    booter._tx_write(core.root, core.nonce, transaction, 'temp-status.json',
                     {'state': 'ready', 'process': current})

    def reaped(**kwargs):
        assert booter._tx_read(core.root, core.nonce, transaction, 'command.json')['decision'] == 'cancel'
        assert path.exists()
        return 0

    pending = {'transaction_id': transaction, 'ready': True, 'launcher': current,
               'process': SimpleNamespace(wait=reaped), 'candidate': str(path), 'stage': str(path.parent)}
    polls = []
    generation = []

    def poll():
        polls.append(None)
        if len(polls) == 1:
            return None
        booter._write(core.root, 'cancel-' + transaction + '.json', core.nonce,
                      {'transaction_id': transaction, 'generation': generation[0], 'core': current})
        booter._write(core.root, 'core-status.json', core.nonce, {
            'generation': generation[0], 'process': current, 'ready': True,
            'exit_reason': booter.UPDATE_EXIT, 'transaction_id': transaction,
        })
        return booter.UPDATE_EXIT

    def launch(command, *args, **kwargs):
        generation.append(command[-1].split('=', 1)[1])
        booter._write(core.root, 'core-status.json', core.nonce,
                      {'generation': generation[0], 'process': current, 'ready': True})
        return SimpleNamespace(pid=os.getpid(), poll=poll, wait=lambda: booter.UPDATE_EXIT)

    monkeypatch.setattr(booter, '_new_session', lambda *args: (core.root, core.nonce, core.manifest))
    monkeypatch.setattr(booter, '_popen', launch)
    monkeypatch.setattr(booter, '_serve_request', lambda *args: pending)
    monkeypatch.setattr(booter, '_poll_update', lambda root, nonce, value: value)
    monkeypatch.setattr(booter, '_wait_release', lambda *args, **kwargs: None)
    monkeypatch.setattr(booter.signal, 'signal', lambda *args: None)
    assert booter._supervise([str(core.target)], [], True) == booter.UPDATE_EXIT
    assert not directory.exists() and not path.parent.exists()


def test_updater_ready_identity_must_belong_to_authorized_launcher(core, monkeypatch):
    transaction = 'e' * 32
    path = candidate()
    directory = Path(core.root) / ('txn-' + transaction)
    directory.mkdir()
    booter._private(str(directory))
    booter._tx_write(core.root, core.nonce, transaction, 'temp-status.json',
                     {'state': 'ready', 'process': booter._identity()})
    monkeypatch.setattr(booter, '_belongs_to_launch', lambda identity, launcher: False)
    monkeypatch.setattr(booter, '_wait_release', lambda *args, **kwargs: None)
    pending = {'transaction_id': transaction, 'launcher': booter._identity(), 'ready': False,
               'process': SimpleNamespace(poll=lambda: None, wait=lambda **kwargs: 0),
               'deadline': time.monotonic() + 5, 'candidate': str(path), 'stage': str(path.parent)}
    assert booter._poll_update(core.root, core.nonce, pending) is None
    assert booter._read(core.root, 'core-response.json', core.nonce)['state'] == 'error'
    assert not directory.exists() and not path.parent.exists()


def test_authorized_updater_ready_is_forwarded_to_core(core, monkeypatch):
    path = candidate()
    transaction = 'e' * 32
    directory = Path(core.root) / ('txn-' + transaction)
    directory.mkdir()
    booter._private(str(directory))
    process = booter._identity()
    booter._tx_write(core.root, core.nonce, transaction, 'temp-status.json',
                     {'state': 'ready', 'process': process})
    monkeypatch.setattr(booter, '_belongs_to_launch', lambda identity, launcher: identity == launcher)

    pending = {'transaction_id': transaction, 'launcher': process, 'ready': False,
               'process': SimpleNamespace(poll=lambda: None), 'deadline': time.monotonic() + 5,
               'stage': str(path.parent), 'candidate': str(path)}
    assert booter._poll_update(core.root, core.nonce, pending) is pending
    assert pending['ready'] is True
    response = booter._read(core.root, 'core-response.json', core.nonce)
    assert (response['transaction_id'], response['state']) == (transaction, 'ready')


def test_transaction_cannot_redirect_installed_target(core, tmp_path):
    path = candidate()
    transaction = 'f' * 32
    directory = Path(core.root) / ('txn-' + transaction)
    directory.mkdir()
    booter._private(str(directory))
    host = {'target': str(tmp_path / 'unrelated.exe'), 'entry': core.manifest['entry'],
            'cwd': core.manifest['cwd'], 'old_outer': [], 'generation': core.generation,
            'core_launcher': booter._identity(), 'core': booter._identity(),
            'old_parent': core.manifest['parent'], 'candidate': str(path)}
    booter._tx_write(core.root, core.nonce, transaction, 'host.json', host)
    with pytest.raises(booter.BooterError, match='paths or process identities'):
        booter._authenticate_transaction(transaction, 'temp-launch.json', str(path))
    assert core.target.read_bytes() == b'old'


@pytest.mark.parametrize('cleanup_error', [False, True])
def test_takeover_ack_precedes_temporary_bootloader_wait_and_cleanup(core, monkeypatch, cleanup_error):
    path = candidate()
    transaction = 'e' * 32
    directory = Path(core.root) / ('txn-' + transaction)
    directory.mkdir()
    booter._private(str(directory))
    current = booter._identity()
    host = {'transaction_id': transaction, 'argv': ['--noblock']}
    temporary = dict(current, pid=current['pid'] + 1)
    outer = dict(current, pid=current['pid'] + 2)
    booter._tx_write(core.root, core.nonce, transaction, 'temp-status.json',
                     {'state': 'installed', 'process': temporary, 'outer': [outer]})
    booter._tx_write(core.root, core.nonce, transaction, 'temp-launch.json', {'launcher': outer})
    monkeypatch.setattr(booter, '_authenticate_transaction', lambda *args: (core.root, core.nonce, host, {}))
    calls = []

    def wait(identities):
        assert booter._tx_read(core.root, core.nonce, transaction, 'takeover-status.json')['state'] == 'accepted'
        assert temporary in identities and outer in identities
        calls.append('wait')

    def cleanup(*args):
        calls.append('cleanup')
        if cleanup_error:
            raise OSError('cleanup temporarily unavailable')

    monkeypatch.setattr(booter, '_wait_release', wait)
    monkeypatch.setattr(booter, '_cleanup_transaction', cleanup)
    monkeypatch.setattr(booter, '_supervise', lambda *args, **kwargs: calls.append('core') or 0)
    assert booter._takeover(transaction, str(path), [str(path)], True) == 0
    assert calls == ['wait', 'cleanup', 'core']


def test_disappearing_candidate_identity_is_a_preflight_error(monkeypatch):
    import psutil

    def vanished(pid):
        raise psutil.NoSuchProcess(pid)

    monkeypatch.setattr(booter, '_psutil', lambda: SimpleNamespace(
        Process=vanished, NoSuchProcess=psutil.NoSuchProcess, AccessDenied=psutil.AccessDenied,
    ))
    with pytest.raises(booter.BooterError, match='identity'):
        booter._identity(123456)


def test_host_closes_its_splash_before_starting_core(monkeypatch):
    calls = []
    monkeypatch.setenv('_PYI_SPLASH_IPC', '123')
    monkeypatch.setitem(sys.modules, 'pyi_splash', SimpleNamespace(
        is_alive=lambda: True, close=lambda: calls.append('close'),
    ))
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(booter, '_supervise', lambda *args: calls.append('start') or 0)
    assert booter.bootstrap([], entry=[sys.executable]) == 0
    assert calls == ['close', 'start']


def test_ready_candidate_is_revoked_after_process_disappears(core, monkeypatch):
    transaction = 'f' * 32
    path = candidate()
    directory = Path(core.root) / ('txn-' + transaction)
    directory.mkdir()
    booter._private(str(directory))
    current = booter._identity()
    booter._tx_write(core.root, core.nonce, transaction, 'temp-status.json',
                     {'state': 'ready', 'process': current})
    pending = {'transaction_id': transaction, 'ready': True, 'launcher': current,
               'process': SimpleNamespace(poll=lambda: 1, wait=lambda **kwargs: 1),
               'deadline': time.monotonic() + 100, 'candidate': str(path), 'stage': str(path.parent)}
    monkeypatch.setattr(booter, '_belongs_to_launch', lambda *args: False)
    monkeypatch.setattr(booter, '_wait_release', lambda *args, **kwargs: None)
    assert booter._poll_update(core.root, core.nonce, pending) is None
    assert booter._read(core.root, 'core-response.json', core.nonce)['state'] == 'error'
    assert not directory.exists() and not path.parent.exists()


def test_permission_preservation_failure_is_reported_before_old_core_stops(core, monkeypatch):
    transaction = 'c' * 32
    directory = Path(core.root) / ('txn-' + transaction)
    directory.mkdir()
    booter._private(str(directory))
    current = booter._identity()
    host = {'old_parent': current, 'core': current, 'target': str(core.target)}
    monkeypatch.setattr(booter, '_authenticate_transaction', lambda *args: (core.root, core.nonce, host, {}))
    monkeypatch.setattr(booter, '_check_candidate', lambda *args: None)

    def denied(*args):
        raise PermissionError('fixture ownership preservation denied')

    monkeypatch.setattr(booter, '_copy_permissions', denied)
    assert booter._temporary_update(transaction, str(core.target)) == 1
    assert booter._tx_read(core.root, core.nonce, transaction, 'temp-status.json')['state'] == 'error'
    assert not list(core.target.parent.glob('.olivos-write-probe-*'))
    assert core.target.read_bytes() == b'old'


@pytest.mark.parametrize('decision,expected,cleanup_warning', [
    ('commit', 0, False), ('commit', 0, True), (None, 1, False),
])
def test_commit_written_before_host_exit_is_read_again(core, monkeypatch, decision, expected, cleanup_warning):
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    transaction = 'c' * 32
    directory = Path(core.root) / ('txn-' + transaction)
    directory.mkdir()
    booter._private(str(directory))
    current = booter._identity()
    host = {'old_parent': current, 'core': dict(current, pid=current['pid'] + 1),
            'core_launcher': current, 'old_outer': [], 'target': str(core.target),
            'entry': [str(core.target)], 'argv': ['--noblock'],
            'cwd': str(core.target.parent)}
    monkeypatch.setattr(booter, '_authenticate_transaction', lambda *args: (core.root, core.nonce, host, {}))
    monkeypatch.setattr(booter, '_check_candidate', lambda *args: None)
    alive_calls = []

    def alive(identity):
        if identity == current:
            alive_calls.append(identity)
            return len(alive_calls) == 1
        return True

    monkeypatch.setattr(booter, '_alive', alive)
    command_reads = []

    def read_transaction(root, nonce, tx, name, optional=False):
        if name == 'command.json':
            command_reads.append(name)
            return {'decision': decision} if len(command_reads) > 1 and decision else None
        if name == 'takeover-status.json':
            return {'state': 'accepted', 'process': current}
        return None

    monkeypatch.setattr(booter, '_tx_read', read_transaction)
    booter._write(core.root, 'core-status.json', core.nonce,
                  {'exit_reason': booter.UPDATE_EXIT, 'transaction_id': transaction})
    installed = []
    monkeypatch.setattr(booter, '_wait_release', lambda *args, **kwargs: None)
    monkeypatch.setattr(booter, '_install', lambda value: installed.append(value) or (
        'fixture lock cleanup warning' if cleanup_warning else None))
    launches, reports = [], []

    def launch(command, cwd, env, **kwargs):
        launches.append(env)
        return SimpleNamespace(pid=os.getpid(), poll=lambda: None)

    monkeypatch.setattr(booter, '_popen', launch)
    monkeypatch.setattr(booter, '_report', lambda root, nonce, message: reports.append(message))
    monkeypatch.setattr(booter, '_belongs_to_launch', lambda *args: True)
    assert booter._temporary_update(transaction, str(core.target)) == expected
    assert len(installed) == (1 if decision else 0)
    assert len(command_reads) == 2
    if decision:
        assert launches[0]['PYINSTALLER_SUPPRESS_SPLASH_SCREEN'] == '1'
        if cleanup_warning:
            assert reports == ['fixture lock cleanup warning']


def test_windows_atomic_record_reader_does_not_block_replacement(core):
    booter._write(core.root, 'stress.json', core.nonce, {'count': 0})
    errors = []

    def writer():
        try:
            for count in range(40):
                booter._write(core.root, 'stress.json', core.nonce, {'count': count})
        except Exception:
            import traceback
            errors.append(traceback.format_exc())

    thread = threading.Thread(target=writer)
    thread.start()
    while thread.is_alive():
        assert type(booter._read(core.root, 'stress.json', core.nonce)['count']) is int
    thread.join(5)
    assert not errors, '\n'.join(errors)
    assert booter._read(core.root, 'stress.json', core.nonce)['count'] == 39


@pytest.mark.parametrize('action', ['timeout', 'cancel'])
def test_cancelled_preflight_reaps_unresponsive_candidate_without_stopping_core(core, monkeypatch, action):
    transaction = 'b' * 32
    path = candidate()
    directory = Path(core.root) / ('txn-' + transaction)
    directory.mkdir()
    booter._private(str(directory))
    core_identity = booter._identity()
    launcher = {'pid': 12345, 'create_time': 1.0}
    child = SimpleNamespace(pid=12346, create_time=lambda: 2.0)
    parent = SimpleNamespace(pid=12345, create_time=lambda: 1.0, children=lambda recursive: [child])
    waits, signals = [], []

    def wait(timeout):
        assert booter._tx_read(core.root, core.nonce, transaction, 'command.json')['decision'] == 'cancel'
        waits.append(timeout)
        if len(waits) == 1:
            raise subprocess.TimeoutExpired('fixture candidate', timeout)
        return 0

    pending = {'transaction_id': transaction, 'process': SimpleNamespace(poll=lambda: None, wait=wait),
               'launcher': launcher, 'ready': False, 'deadline': 0, 'candidate': str(path), 'stage': str(path.parent)}
    monkeypatch.setattr(booter, '_psutil', lambda: SimpleNamespace(Process=lambda pid: parent))
    monkeypatch.setattr(booter, '_signal_verified', lambda identity, signum: signals.append(identity) or True)

    def released(identities, target, timeout):
        assert {'pid': child.pid, 'create_time': child.create_time()} in identities and launcher in identities
        assert target == str(path) and path.exists()

    monkeypatch.setattr(booter, '_wait_release', released)
    if action == 'timeout':
        assert booter._poll_update(core.root, core.nonce, pending) is None
    else:
        booter._write(core.root, 'core-request.json', core.nonce, {
            'action': 'cancel', 'transaction_id': transaction,
            'generation': core.generation, 'core': core_identity,
        })
        assert booter._serve_request(core.root, core.nonce, core.manifest, core.generation, pending, os.environ) is None
    assert len(waits) == 2
    assert signals == [{'pid': 12346, 'create_time': 2.0}, launcher]
    assert not path.parent.exists() and not directory.exists()


def test_preflight_child_release_failure_retains_stage_and_diagnostics(core, monkeypatch):
    path = candidate()
    transaction = 'e' * 32
    directory = Path(core.root) / ('txn-' + transaction)
    directory.mkdir()
    booter._private(str(directory))
    launcher = {'pid': 12345, 'create_time': 1.0}
    child = {'pid': 12346, 'create_time': 2.0}
    booter._tx_write(core.root, core.nonce, transaction, 'temp-status.json',
                     {'state': 'error', 'process': child, 'error': 'fixture helper failed'})
    pending = {'transaction_id': transaction, 'launcher': launcher, 'ready': False,
               'deadline': time.monotonic() + 5, 'candidate': str(path), 'stage': str(path.parent),
               'process': SimpleNamespace(poll=lambda: 1, wait=lambda **kwargs: 1)}

    def still_running(identities, target, timeout):
        assert child in identities and launcher in identities
        raise booter.BooterError('fixture child remains alive')

    monkeypatch.setattr(booter, '_wait_release', still_running)
    with pytest.raises(booter.BooterError, match='child remains alive'):
        booter._poll_update(core.root, core.nonce, pending)
    assert path.exists()
    assert booter._tx_read(core.root, core.nonce, transaction, 'temp-status.json')['process'] == child
    assert booter._tx_read(core.root, core.nonce, transaction, 'command.json')['decision'] == 'cancel'
    assert booter._read(core.root, 'core-response.json', core.nonce)['error'] == 'fixture helper failed'
    assert core.target.read_bytes() == b'old'


@pytest.mark.parametrize('failing_record', ['core-status.json', 'core-launch.json'])
def test_control_channel_failure_waits_for_core_and_preserves_session(core, monkeypatch, failing_record):
    original_read, original_write = booter._read, booter._write
    waiting = []
    process = SimpleNamespace(pid=os.getpid(), poll=lambda: None, wait=lambda: waiting.append(True) or 0)

    def read(root, name, nonce, optional=False):
        if name == failing_record:
            raise PermissionError('fixture control channel denied')
        return original_read(root, name, nonce, optional=optional)

    def write(root, name, nonce, values):
        if name == failing_record:
            raise PermissionError('fixture control channel denied')
        return original_write(root, name, nonce, values)

    monkeypatch.setattr(booter, '_new_session', lambda *args: (core.root, core.nonce, core.manifest))
    monkeypatch.setattr(booter, '_popen', lambda *args, **kwargs: process)
    monkeypatch.setattr(booter, '_read', read)
    monkeypatch.setattr(booter, '_write', write)
    monkeypatch.setattr(booter.signal, 'signal', lambda *args: None)
    assert booter._supervise([str(core.target)], [], True) == 1
    assert waiting == [True]
    assert Path(core.root).is_dir()
    assert (Path(core.root) / 'booter-error.json').is_file()


def test_python37_syntax_and_no_package_import():
    source = (REPO / 'olivos_booter.py').read_text(encoding='utf-8')
    tree = ast.parse(source, feature_version=(3, 7))
    imported = [alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names]
    imported += [node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert not any(name == 'OlivOS' or name.startswith('OlivOS.') for name in imported)
