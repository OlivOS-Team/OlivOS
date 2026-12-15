# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   tests/test_stdio_recovery.py
@Author    :   Desom-fu
@Contact   :   desom233@outlook.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   核心标准流失效探测净化与组件子进程启动兜底回归测试
'''

import builtins
import errno
import gc
import importlib.util
import io
import json
import multiprocessing
import multiprocessing.util
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import OlivOS
from OlivOS.core.boot import bootRuntimeAPI
from boot_runtime_support import FakeProc, install_boot_harness


class _BrokenFlushStream(object):
    '''模拟死 pty 等写入/刷新报 OSError 的假标准流（不关联真实 fd）。'''

    def __init__(self, err=errno.EIO, fail_after=0, encoding='utf-8'):
        self.err = err
        self.fail_after = fail_after
        self.encoding = encoding
        self.closed = False
        self.flush_calls = 0

    def fileno(self):
        raise io.UnsupportedOperation('fake stream has no OS fd')

    def write(self, text):
        return len(text)

    def flush(self):
        self.flush_calls += 1
        if self.flush_calls > self.fail_after:
            raise OSError(self.err, 'Input/output error')


@pytest.fixture(autouse=True)
def _close_sanitized_streams(monkeypatch):
    '''用例结束后关闭净化新打开的 devnull 句柄，避免测试进程泄漏句柄。'''
    original_stdout = sys.stdout
    original_stderr = sys.stderr
    try:
        yield
    finally:
        for current, original in ((sys.stdout, original_stdout), (sys.stderr, original_stderr)):
            if current is not original and current is not None and not getattr(current, 'closed', True):
                close_stream = getattr(current, 'close', None)
                if bootRuntimeAPI._stream_closes_fd(current) and callable(close_stream):
                    try:
                        close_stream()
                    except OSError:
                        pass


@pytest.mark.parametrize('broken_target,expected', [
    ('stdout', ['stdout']),
    ('stderr', ['stderr']),
    ('both', ['stdout', 'stderr']),
])
def test_sanitize_stdio_replaces_eio_streams_and_unblocks_multiprocessing_flush(
    monkeypatch, broken_target, expected
):
    healthy_out = io.StringIO()
    healthy_err = io.StringIO()
    broken_out = _BrokenFlushStream(errno.EIO)
    broken_err = _BrokenFlushStream(errno.EIO)

    monkeypatch.setattr(sys, 'stdout', broken_out if broken_target in ('stdout', 'both') else healthy_out)
    monkeypatch.setattr(sys, 'stderr', broken_err if broken_target in ('stderr', 'both') else healthy_err)

    # 净化前 multiprocessing._flush_std_streams() 必因 EIO 失败。
    with pytest.raises(OSError) as exc_info:
        multiprocessing.util._flush_std_streams()
    assert exc_info.value.errno == errno.EIO

    repaired = bootRuntimeAPI.sanitize_stdio()
    assert repaired == expected
    if broken_target == 'stdout':
        assert sys.stdout is not broken_out
        assert sys.stderr is healthy_err
    elif broken_target == 'stderr':
        assert sys.stdout is healthy_out
        assert sys.stderr is not broken_err
    else:
        assert sys.stdout is not broken_out
        assert sys.stderr is not broken_err

    # 净化后标准流可正常写入与 flush，不再阻断 fork 前的 _flush_std_streams。
    sys.stdout.write('ok\n')
    sys.stderr.write('ok\n')
    multiprocessing.util._flush_std_streams()


def test_sanitize_stdio_leaves_none_closed_and_transient_streams_untouched(monkeypatch):
    closed_stream = io.StringIO()
    closed_stream.close()
    monkeypatch.setattr(sys, 'stdout', None)
    monkeypatch.setattr(sys, 'stderr', closed_stream)
    assert bootRuntimeAPI.sanitize_stdio() == []
    assert sys.stdout is None
    assert sys.stderr is closed_stream

    transient_stream = _BrokenFlushStream(errno.EAGAIN)
    healthy_err = io.StringIO()
    monkeypatch.setattr(sys, 'stdout', transient_stream)
    monkeypatch.setattr(sys, 'stderr', healthy_err)
    assert bootRuntimeAPI.sanitize_stdio() == []
    assert sys.stdout is transient_stream
    assert sys.stderr is healthy_err


def test_sanitize_stdio_rebinds_expected_os_fd_via_dup2(monkeypatch):
    class _StdFdBrokenStream(object):
        encoding = 'utf-8'
        closed = False
        buffer = SimpleNamespace(raw=SimpleNamespace(closefd=False))

        def fileno(self):
            return 1

        def flush(self):
            raise OSError(errno.EIO, 'Input/output error')

    dup2_calls = []
    close_calls = []
    open_calls = []
    reopened = io.StringIO()
    real_open = builtins.open

    def fake_open(file, *args, **kwargs):
        if file == 1:
            open_calls.append((file, args, kwargs))
            return reopened
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(sys, 'stdout', _StdFdBrokenStream())
    monkeypatch.setattr(sys, 'stderr', io.StringIO())
    # 仅在 sanitize_stdio 调用期间替换全局 os.* 与 builtins.open，避免干扰 pytest FDCapture。
    with monkeypatch.context() as mp:
        mp.setattr(bootRuntimeAPI.os, 'open', lambda path, flags: 77)
        mp.setattr(bootRuntimeAPI.os, 'dup2', lambda src, dst: dup2_calls.append((src, dst)))
        mp.setattr(bootRuntimeAPI.os, 'close', lambda fd: close_calls.append(fd))
        mp.setattr(builtins, 'open', fake_open)
        repaired = bootRuntimeAPI.sanitize_stdio()

    assert repaired == ['stdout']
    assert dup2_calls == [(77, 1)]
    assert close_calls == [77]
    assert len(open_calls) == 1 and open_calls[0][2].get('closefd') is False
    assert sys.stdout is reopened


@pytest.mark.parametrize('closefd,preclose_fd', [
    (True, True),
    (True, False),
    (False, True),
])
def test_sanitize_stdio_real_fd_ownership_and_inheritable(closefd, preclose_fd):
    '''使用真实 OS fd 1 验证旧流 closefd=True 被 GC 后新流仍可写可 flush，且 fd 1 保持可继承。'''
    orig_stdout = sys.stdout
    saved_fd = os.dup(1)
    placeholder_fd0 = None
    old_stream = None
    try:
        # 确保 fd 0 处于占用状态，这样关闭 fd 1 后 os.open(os.devnull) 会复用 fd 1 触发同号碰撞分支。
        try:
            os.fstat(0)
        except OSError:
            placeholder_fd0 = os.open(os.devnull, os.O_RDONLY)

        if preclose_fd:
            old_stream = open(1, 'w', encoding='utf-8', closefd=closefd)
            os.close(1)
        else:
            r_fd, w_fd = os.pipe()
            try:
                os.close(r_fd)
                os.dup2(w_fd, 1)
            finally:
                os.close(w_fd)
            old_stream = os.fdopen(1, 'w', encoding='utf-8')
            old_stream.write('trigger broken pipe flush')

        sys.stdout = old_stream
        repaired = bootRuntimeAPI.sanitize_stdio()
        assert 'stdout' in repaired
        assert sys.stdout is not old_stream
        assert sys.stdout.fileno() == 1

        # 显式释放旧流并触发 GC，验证不会误关刚重绑定的 fd 1。
        old_stream = None
        gc.collect()

        assert os.get_inheritable(1) is True
        assert os.fstat(1) is not None
        sys.stdout.write('still writable after gc\n')
        sys.stdout.flush()
    finally:
        current = sys.stdout
        sys.stdout = orig_stdout
        if current is not orig_stdout and current is not None and not getattr(current, 'closed', True):
            try:
                current.close()
            except OSError:
                pass
        if old_stream is not None and not getattr(old_stream, 'closed', True):
            try:
                old_stream.close()
            except OSError:
                pass
        os.dup2(saved_fd, 1)
        os.close(saved_fd)
        if placeholder_fd0 is not None:
            try:
                os.close(placeholder_fd0)
            except OSError:
                pass


@pytest.mark.parametrize('failure_point', [
    'os_open',
    'builtin_open',
    'os_fdopen',
    'os_close',
    'finally_close',
])
def test_open_safe_devnull_stream_handles_oserror_without_leaking(monkeypatch, failure_point):
    class _NonOwningStdStream(object):
        encoding = 'utf-8'
        closed = False
        buffer = SimpleNamespace(raw=SimpleNamespace(closefd=False))

    close_calls = []
    reopened = io.StringIO()
    real_open = builtins.open

    def fake_open(file, *args, **kwargs):
        if file == 1:
            if failure_point == 'builtin_open':
                raise OSError(errno.EMFILE, 'Too many open files')
            return reopened
        return real_open(file, *args, **kwargs)

    def fake_os_open(path, flags):
        if failure_point == 'os_open':
            raise OSError(errno.EMFILE, 'Too many open files')
        return 77

    def fake_fdopen(fd, *args, **kwargs):
        raise OSError(errno.EMFILE, 'Too many open files')

    def fake_close(fd):
        close_calls.append(fd)
        if failure_point in ('os_close', 'finally_close'):
            raise OSError(errno.EBADF, 'Bad file descriptor')

    # fd 传非标准 fd（2 ≠ expected 1）走 os.fdopen 分支；fd 为 None 现在会走重绑标准 fd 分支。
    fd_arg = {'builtin_open': 1, 'os_close': 1, 'os_fdopen': 2, 'finally_close': 2}.get(failure_point)
    with monkeypatch.context() as mp:
        mp.setattr(bootRuntimeAPI.os, 'open', fake_os_open)
        mp.setattr(bootRuntimeAPI.os, 'dup2', lambda src, dst: None)
        mp.setattr(bootRuntimeAPI.os, 'close', fake_close)
        mp.setattr(bootRuntimeAPI.os, 'fdopen', fake_fdopen)
        mp.setattr(builtins, 'open', fake_open)
        result = bootRuntimeAPI._open_safe_devnull_stream(_NonOwningStdStream(), fd_arg, 1)

    if failure_point == 'os_close':
        assert result is reopened
        assert close_calls == [77]
    else:
        assert isinstance(result, bootRuntimeAPI._NullTextStream)
        result.write('fallback ok\n')
        result.flush()
        if failure_point == 'os_open':
            assert close_calls == []
        else:
            assert close_calls == [77]


@pytest.mark.parametrize('revents,fstat_errno,should_repair', [
    (0x10, None, True),          # POLLHUP：空缓冲区的死 pty
    (0x08, None, True),          # POLLERR：对端关闭的坏管道/终端
    (0x20, errno.EBADF, True),   # POLLNVAL 且 fstat 报 EBADF：真正失效的 fd
    (0x20, errno.EINTR, False),  # POLLNVAL 但 fstat 遇瞬态错误：按未损坏处理
    (0x20, None, False),         # POLLNVAL 但 fstat 正常：不误伤 macOS 特殊设备
    (0x04, None, False),         # POLLOUT：健康可写终端
])
def test_sanitize_stdio_detects_empty_buffer_hungup_pty_via_posix_poll(
    monkeypatch, revents, fstat_errno, should_repair
):
    class _EmptyBufferStream(object):
        encoding = 'utf-8'
        closed = False

        def fileno(self):
            return 99

        def flush(self):
            return None

    class _FakePoller(object):
        def register(self, fd, eventmask):
            assert fd == 99

        def poll(self, timeout):
            return [(99, revents)]

    real_fstat = os.fstat

    def fake_fstat(fd):
        if fd == 99:
            if fstat_errno is not None:
                raise OSError(fstat_errno, 'Simulated fstat error')
            return SimpleNamespace()
        return real_fstat(fd)

    stream = _EmptyBufferStream()
    monkeypatch.setattr(sys, 'stdout', stream)
    monkeypatch.setattr(sys, 'stderr', io.StringIO())
    with monkeypatch.context() as mp:
        mp.setattr(bootRuntimeAPI.os, 'name', 'posix')
        mp.setattr(bootRuntimeAPI.os, 'fstat', fake_fstat)
        mp.setattr(bootRuntimeAPI.select, 'poll', _FakePoller, raising=False)
        mp.setattr(bootRuntimeAPI.select, 'POLLOUT', 0x04, raising=False)
        mp.setattr(bootRuntimeAPI.select, 'POLLERR', 0x08, raising=False)
        mp.setattr(bootRuntimeAPI.select, 'POLLHUP', 0x10, raising=False)
        mp.setattr(bootRuntimeAPI.select, 'POLLNVAL', 0x20, raising=False)
        repaired = bootRuntimeAPI.sanitize_stdio()

    assert repaired == (['stdout'] if should_repair else [])
    assert (sys.stdout is not stream) is should_repair


def test_start_component_sanitizes_eio_stdio_and_starts_processing_worker(monkeypatch):
    monkeypatch.setattr(sys, 'stdout', _BrokenFlushStream(errno.EIO))
    monkeypatch.setattr(sys, 'stderr', _BrokenFlushStream(errno.EIO))

    records = {
        'instances': [], 'constructed': [], 'started': [], 'terminated': [],
        'parent_terminated': [], 'logs': [], 'lifecycle': [],
    }

    class _FlushCheckingProc(FakeProc):
        def start_unity(self, mode='threading'):
            if mode == 'processing':
                # 复现 POSIX multiprocessing.popen_fork.Popen.__init__ 的前置 flush。
                multiprocessing.util._flush_std_streams()
            return super().start_unity(mode)

    ctx = bootRuntimeAPI.BootContext(
        config={'system': {'proc_mode': 'auto'}, 'models': {}},
        control=SimpleNamespace(),
        queues={},
    )
    proc = _FlushCheckingProc(Proc_name='OlivOS_plugin', Proc_type='plugin', _records=records)

    handle = ctx.start_component('OlivOS_plugin', proc, model_conf={'type': 'plugin'})
    assert ctx.proc_handles['OlivOS_plugin'] is handle
    assert ctx.component_state('OlivOS_plugin') == 'running'
    assert records['started'] == [('OlivOS_plugin', 'processing')]


def test_start_component_retries_once_when_stdio_breaks_mid_start(monkeypatch):
    # 首次 flush（启动前预检）通过，第二次 flush（进入 start_unity 后）才触发 EIO。
    flaky_out = _BrokenFlushStream(errno.EIO, fail_after=1)
    monkeypatch.setattr(sys, 'stdout', flaky_out)
    monkeypatch.setattr(sys, 'stderr', io.StringIO())

    attempts = []
    records = {
        'instances': [], 'constructed': [], 'started': [], 'terminated': [],
        'parent_terminated': [], 'logs': [], 'lifecycle': [],
    }

    class _RaceProc(FakeProc):
        def start_unity(self, mode='threading'):
            attempts.append(mode)
            multiprocessing.util._flush_std_streams()
            return super().start_unity(mode)

    ctx = bootRuntimeAPI.BootContext(
        config={'system': {'proc_mode': 'auto'}, 'models': {}},
        control=SimpleNamespace(),
        queues={},
    )
    proc = _RaceProc(Proc_name='OlivOS_plugin', Proc_type='plugin', _records=records)

    handle = ctx.start_component('OlivOS_plugin', proc, model_conf={'type': 'plugin'})
    assert handle is ctx.proc_handles['OlivOS_plugin']
    assert attempts == ['processing', 'processing']
    assert sys.stdout is not flaky_out


def test_start_component_propagates_unrelated_oserror_without_retrying(monkeypatch):
    monkeypatch.setattr(sys, 'stdout', io.StringIO())
    monkeypatch.setattr(sys, 'stderr', io.StringIO())

    attempts = []

    class _FailingProc(object):
        Proc_type = 'plugin'

        def start_unity(self, mode='threading'):
            attempts.append(mode)
            raise OSError(errno.ENOMEM, 'Cannot allocate memory')

    ctx = bootRuntimeAPI.BootContext(
        config={'system': {'proc_mode': 'auto'}, 'models': {}},
        control=SimpleNamespace(),
        queues={},
    )
    with pytest.raises(OSError) as exc_info:
        ctx.start_component('OlivOS_plugin', _FailingProc(), model_conf={'type': 'plugin'})
    assert exc_info.value.errno == errno.ENOMEM
    assert attempts == ['processing']


@pytest.mark.parametrize('entry_kind', ['proc_templet_start', 'proc_start'])
def test_api_process_start_sanitizes_before_launch(monkeypatch, entry_kind):
    '''直接调用 Proc_templet.start() 与 Proc_start() 时，启动前应主动净化损坏的标准流。'''
    broken_out = _BrokenFlushStream(errno.EIO)
    broken_err = _BrokenFlushStream(errno.EIO)
    monkeypatch.setattr(sys, 'stdout', broken_out)
    monkeypatch.setattr(sys, 'stderr', broken_err)

    created = []

    class _FakeProcess(object):
        def __init__(self, name=None, target=None, args=()):
            self.name = name
            self.target = target
            self.args = args
            self.daemon = False
            self.start_calls = 0
            created.append(self)

        def start(self):
            self.start_calls += 1
            multiprocessing.util._flush_std_streams()

    monkeypatch.setattr(multiprocessing, 'Process', _FakeProcess)

    proc = OlivOS.API.Proc_templet(Proc_name='direct_api_probe', Proc_type='plugin')
    handle = proc.start() if entry_kind == 'proc_templet_start' else OlivOS.API.Proc_start(proc)

    assert len(created) == 1
    assert handle is created[0]
    assert handle.start_calls == 1
    assert handle.name == 'direct_api_probe'
    assert handle.daemon is proc.deamon
    expected_target = proc.run_total if entry_kind == 'proc_templet_start' else proc.run
    assert handle.target == expected_target
    assert sys.stdout is not broken_out
    assert sys.stderr is not broken_err


@pytest.mark.parametrize('entry_kind', ['proc_templet_start', 'proc_start'])
def test_api_process_start_retries_once_when_stdio_breaks_mid_start(monkeypatch, entry_kind):
    '''直接调用 Proc_templet.start() 与 Proc_start() 时，启动中途才 EIO 应净化后重建并重试一次。'''
    flaky_out = _BrokenFlushStream(errno.EIO, fail_after=1)
    monkeypatch.setattr(sys, 'stdout', flaky_out)
    monkeypatch.setattr(sys, 'stderr', io.StringIO())

    created = []

    class _FakeProcess(object):
        def __init__(self, name=None, target=None, args=()):
            self.name = name
            self.target = target
            self.args = args
            self.daemon = False
            self.start_calls = 0
            created.append(self)

        def start(self):
            self.start_calls += 1
            multiprocessing.util._flush_std_streams()

    monkeypatch.setattr(multiprocessing, 'Process', _FakeProcess)

    proc = OlivOS.API.Proc_templet(Proc_name='direct_race_probe', Proc_type='plugin')
    handle = proc.start() if entry_kind == 'proc_templet_start' else OlivOS.API.Proc_start(proc)

    assert len(created) == 2
    assert [inst.start_calls for inst in created] == [1, 1]
    assert handle is created[1]
    assert handle.daemon is proc.deamon
    assert sys.stdout is not flaky_out


@pytest.mark.parametrize('entry_kind', ['proc_templet_start', 'proc_start'])
def test_api_process_start_propagates_unrelated_oserror_without_retrying(monkeypatch, entry_kind):
    monkeypatch.setattr(sys, 'stdout', io.StringIO())
    monkeypatch.setattr(sys, 'stderr', io.StringIO())

    created = []

    class _FailingProcess(object):
        def __init__(self, name=None, target=None, args=()):
            self.daemon = False
            created.append(self)

        def start(self):
            raise OSError(errno.ENOMEM, 'Cannot allocate memory')

    monkeypatch.setattr(multiprocessing, 'Process', _FailingProcess)

    proc = OlivOS.API.Proc_templet(Proc_name='direct_oom_probe', Proc_type='plugin')
    with pytest.raises(OSError) as exc_info:
        if entry_kind == 'proc_templet_start':
            proc.start()
        else:
            OlivOS.API.Proc_start(proc)

    assert exc_info.value.errno == errno.ENOMEM
    assert len(created) == 1


def test_start_component_with_proc_templet_does_not_nest_retries(monkeypatch):
    '''经 BootContext 启动 Proc_templet 时内外层共用单次恢复守卫，不会发生嵌套多次重试。'''
    created = []

    class _AlwaysFailingProcess(object):
        def __init__(self, name=None, target=None, args=()):
            self.daemon = False
            self.start_calls = 0
            created.append(self)

        def start(self):
            self.start_calls += 1
            sys.stdout = _BrokenFlushStream(errno.EIO)
            multiprocessing.util._flush_std_streams()

    monkeypatch.setattr(sys, 'stdout', io.StringIO())
    monkeypatch.setattr(sys, 'stderr', io.StringIO())
    monkeypatch.setattr(multiprocessing, 'Process', _AlwaysFailingProcess)

    ctx = bootRuntimeAPI.BootContext(
        config={'system': {'proc_mode': 'auto'}, 'models': {}},
        control=SimpleNamespace(),
        queues={},
    )
    proc = OlivOS.API.Proc_templet(Proc_name='nested_retry_probe', Proc_type='plugin')

    with pytest.raises(OSError) as exc_info:
        ctx.start_component('nested_retry_probe', proc, model_conf={'type': 'plugin'})

    assert exc_info.value.errno == errno.EIO
    assert len(created) == 2
    assert [inst.start_calls for inst in created] == [1, 1]
    assert getattr(bootRuntimeAPI._STDIO_RECOVERY_STATE, 'active', False) is False


def test_proc_templet_start_recovers_from_eio_and_starts_real_process(monkeypatch):
    broken_out = _BrokenFlushStream(errno.EIO)
    broken_err = _BrokenFlushStream(errno.EIO)
    monkeypatch.setattr(sys, 'stdout', broken_out)
    monkeypatch.setattr(sys, 'stderr', broken_err)

    ctx = bootRuntimeAPI.BootContext(
        config={'system': {'proc_mode': 'auto'}, 'models': {}},
        control=SimpleNamespace(),
        queues={},
    )
    proc = OlivOS.API.Proc_templet(Proc_name='stdio_recovery_probe', Proc_type='plugin')
    handle = ctx.start_component('stdio_recovery_probe', proc, model_conf={'type': 'plugin'})
    try:
        assert sys.stdout is not broken_out
        assert sys.stderr is not broken_err
        multiprocessing.util._flush_std_streams()
        handle.join(timeout=15.0)
        assert not handle.is_alive()
        assert handle.exitcode == 0
    finally:
        if handle.is_alive():
            handle.terminate()
            handle.join(timeout=5.0)


def test_entity_start_sanitizes_broken_stdio_and_initializes_plugin_component(monkeypatch, tmp_path):
    from OlivOS.core.boot import bootLifecycleAPI

    harness = install_boot_harness(monkeypatch)
    broken_out = _BrokenFlushStream(errno.EIO)
    broken_err = _BrokenFlushStream(errno.EIO)
    monkeypatch.setattr(sys, 'stdout', broken_out)
    monkeypatch.setattr(sys, 'stderr', broken_err)

    class _FlushCheckingPlugin(FakeProc):
        default_type = 'plugin'

        def start_unity(self, mode='threading'):
            if mode == 'processing':
                multiprocessing.util._flush_std_streams()
            return super().start_unity(mode)

    monkeypatch.setattr(
        OlivOS.pluginAPI,
        'shallow',
        lambda *args, **kwargs: _FlushCheckingPlugin(*args, _records=harness.records, **kwargs),
    )
    contexts = []
    monkeypatch.setattr(bootLifecycleAPI, 'tick', lambda ctx: contexts.append(ctx))

    basic = tmp_path / 'basic.json'
    patch = tmp_path / 'patch.json'
    basic.write_text(json.dumps(harness.config), encoding='utf-8')
    patch.write_text('{}', encoding='utf-8')

    with pytest.raises(KeyboardInterrupt):
        OlivOS.bootAPI.Entity(basic_conf=str(basic), patch_conf=str(patch)).start()

    assert sys.stdout is not broken_out
    assert sys.stderr is not broken_err
    assert contexts and contexts[-1].startup_failed is False
    assert ('plugin', 'processing') in harness.records['started']


def test_main_module_ignores_oserror_during_cli_stdio_reconfigure(monkeypatch):
    reconfigure_calls = []

    class _BrokenReconfigureStream(object):
        def reconfigure(self, **kwargs):
            reconfigure_calls.append(kwargs)
            raise OSError(errno.EIO, 'Input/output error')

    monkeypatch.setenv('OLIVOS_CLI', '1')
    monkeypatch.setattr(sys, 'stdout', _BrokenReconfigureStream())
    monkeypatch.setattr(sys, 'stderr', _BrokenReconfigureStream())

    main_path = Path(__file__).resolve().parents[1] / 'main.py'
    spec = importlib.util.spec_from_file_location('_olivos_main_reconfigure_probe', str(main_path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert reconfigure_calls == [{'errors': 'replace'}, {'errors': 'replace'}]
    assert callable(module.main)


def test_preload_print_sanitizes_stdio_on_oserror(monkeypatch):
    broken_out = _BrokenFlushStream(errno.EIO)

    def broken_write(_text):
        raise OSError(errno.EIO, 'Input/output error')

    broken_out.write = broken_write
    monkeypatch.setattr(sys, 'stdout', broken_out)
    monkeypatch.setattr(sys, 'stderr', io.StringIO())

    OlivOS.bootAPI.preLoadPrint('OlivOS - Witness Union')

    assert sys.stdout is not broken_out
    OlivOS.bootAPI.preLoadPrint('after sanitize')


@pytest.mark.skipif(os.name == 'nt', reason='POSIX PTY only')
def test_posix_real_dead_pty_sanitize_recovers_stdout_after_gc():
    '''在真实 POSIX 死 PTY fd 1 上验证净化后：旧 closefd=True 流被 GC 释放，sys.stdout 仍可写可 flush。'''
    orig_stdout = sys.stdout
    saved_fd = os.dup(1)
    master_fd, slave_fd = os.openpty()
    os.close(master_fd)
    old_stream = None
    try:
        os.dup2(slave_fd, 1)
        os.close(slave_fd)
        slave_fd = None
        old_stream = os.fdopen(1, 'w', encoding='utf-8')
        sys.stdout = old_stream
        try:
            old_stream.write('trigger buffered data on dead pty\n')
            old_stream.flush()
        except OSError:
            pass
        assert 'stdout' in bootRuntimeAPI.sanitize_stdio()
        assert sys.stdout is not old_stream
        assert sys.stdout.fileno() == 1

        old_stream = None
        gc.collect()

        assert os.get_inheritable(1) is True
        sys.stdout.write('ok after gc\n')
        sys.stdout.flush()
        multiprocessing.util._flush_std_streams()
    finally:
        current = sys.stdout
        sys.stdout = orig_stdout
        if current is not orig_stdout and current is not None and not getattr(current, 'closed', True):
            try:
                current.close()
            except OSError:
                pass
        if old_stream is not None and not getattr(old_stream, 'closed', True):
            try:
                old_stream.close()
            except OSError:
                pass
        if slave_fd is not None:
            try:
                os.close(slave_fd)
            except OSError:
                pass
        os.dup2(saved_fd, 1)
        os.close(saved_fd)


@pytest.mark.skipif(not sys.platform.startswith('linux'), reason='Linux fork PTY integration only')
def test_linux_real_dead_pty_allows_fork_after_sanitize(monkeypatch):
    master_fd, slave_fd = os.openpty()
    os.close(master_fd)
    slave_stream = None
    worker = None
    try:
        slave_stream = os.fdopen(slave_fd, 'w', encoding='utf-8')
        slave_fd = None
        monkeypatch.setattr(sys, 'stdout', slave_stream)
        try:
            slave_stream.write('trigger buffered data on dead pty\n')
            slave_stream.flush()
        except OSError:
            pass
        assert 'stdout' in bootRuntimeAPI.sanitize_stdio()
        fork_ctx = multiprocessing.get_context('fork')
        worker = fork_ctx.Process(target=bool, args=(True,))
        worker.start()
        worker.join(timeout=10.0)
        assert not worker.is_alive()
        assert worker.exitcode == 0
    finally:
        if worker is not None and worker.is_alive():
            worker.terminate()
            worker.join(timeout=5.0)
        if slave_stream is not None:
            try:
                slave_stream.close()
            except OSError:
                pass
        elif slave_fd is not None:
            try:
                os.close(slave_fd)
            except OSError:
                pass


def test_sanitize_stdio_repairs_aliased_stdout_and_stderr(monkeypatch):
    broken = _BrokenFlushStream(errno.EIO)
    monkeypatch.setattr(sys, 'stdout', broken)
    monkeypatch.setattr(sys, 'stderr', broken)
    reopened = {}

    def fake_open(file, *args, **kwargs):
        stream = io.StringIO()
        reopened[file] = stream
        return stream

    with monkeypatch.context() as mp:
        mp.setattr(bootRuntimeAPI.os, 'open', lambda path, flags: 77)
        mp.setattr(bootRuntimeAPI.os, 'dup2', lambda src, dst: None)
        mp.setattr(bootRuntimeAPI.os, 'close', lambda fd: None)
        mp.setattr(builtins, 'open', fake_open)
        repaired = bootRuntimeAPI.sanitize_stdio()
    assert repaired == ['stdout', 'stderr']
    assert sys.stdout is sys.stderr
    assert sys.stdout is not broken
    sys.stdout.write('ok\n')
    sys.stdout.flush()


def test_sanitize_stdio_without_fileno_rebinds_expected_os_fd(monkeypatch):
    class _NoFilenoBrokenStream(object):
        encoding = 'utf-8'
        closed = False

        def flush(self):
            raise OSError(errno.EIO, 'Input/output error')

        def fileno(self):
            raise io.UnsupportedOperation('fake stream has no OS fd')

    dup2_calls = []
    reopened = io.StringIO()
    real_open = builtins.open

    def fake_open(file, *args, **kwargs):
        if file == 1:
            return reopened
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(sys, 'stdout', _NoFilenoBrokenStream())
    monkeypatch.setattr(sys, 'stderr', io.StringIO())
    with monkeypatch.context() as mp:
        mp.setattr(bootRuntimeAPI.os, 'open', lambda path, flags: 77)
        mp.setattr(bootRuntimeAPI.os, 'dup2', lambda src, dst: dup2_calls.append((src, dst)))
        mp.setattr(bootRuntimeAPI.os, 'close', lambda fd: None)
        mp.setattr(builtins, 'open', fake_open)
        repaired = bootRuntimeAPI.sanitize_stdio()
    assert repaired == ['stdout']
    assert dup2_calls == [(77, 1)]
    assert sys.stdout is reopened


def test_sanitize_stdio_without_fileno_marks_reused_std_fd_inheritable(monkeypatch):
    class _NoFilenoBrokenStream(object):
        encoding = 'utf-8'
        closed = False

        def flush(self):
            raise OSError(errno.EIO, 'Input/output error')

        def fileno(self):
            raise io.UnsupportedOperation('fake stream has no OS fd')

    inheritable_calls = []
    reopened = io.StringIO()
    real_open = builtins.open

    def fake_open(file, *args, **kwargs):
        if file == 1:
            return reopened
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(sys, 'stdout', _NoFilenoBrokenStream())
    monkeypatch.setattr(sys, 'stderr', io.StringIO())
    with monkeypatch.context() as mp:
        mp.setattr(bootRuntimeAPI.os, 'open', lambda path, flags: 1)
        mp.setattr(bootRuntimeAPI.os, 'dup2', lambda src, dst: pytest.fail('should not dup2'))
        mp.setattr(bootRuntimeAPI.os, 'set_inheritable',
                   lambda fd, flag: inheritable_calls.append((fd, flag)))
        mp.setattr(builtins, 'open', fake_open)
        repaired = bootRuntimeAPI.sanitize_stdio()
    assert repaired == ['stdout']
    assert inheritable_calls == [(1, True)]
    assert sys.stdout is reopened


def test_run_with_stdio_recovery_does_not_retry_unrelated_oserror(monkeypatch):
    calls = []
    broken = _BrokenFlushStream(errno.EIO)

    def action():
        calls.append(1)
        if len(calls) == 1:
            monkeypatch.setattr(sys, 'stdout', broken)
            raise OSError(errno.ENOMEM, 'Cannot allocate memory')
        return 'retried'

    with pytest.raises(OSError) as exc_info:
        bootRuntimeAPI.run_with_stdio_recovery(action)
    assert exc_info.value.errno == errno.ENOMEM
    assert len(calls) == 1
