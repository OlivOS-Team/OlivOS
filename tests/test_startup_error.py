"""Exercise the entry point without starting any real bot processes."""

import runpy
import sys
# 模拟 sys.platform 前初始化 spawn，避免缓存错误类型的解释器路径。
from multiprocessing import spawn
from pathlib import Path
from types import SimpleNamespace

import pytest
import olivos_booter


@pytest.mark.parametrize('log_writable', [True, False])
@pytest.mark.parametrize('error', [
    ValueError('test startup configuration error'), SystemExit(2),
    SystemExit('test startup failure'), SystemExit(0), SystemExit(None), KeyboardInterrupt(),
])
def test_windowed_startup_failure_is_visible(tmp_path, monkeypatch, log_writable, error):
    entry = Path(__file__).resolve().parents[1] / 'main.py'
    executable = spawn.get_executable()
    dialogs = []
    monkeypatch.setattr(olivos_booter, 'bootstrap', lambda *args, **kwargs: None)

    def fail_start(argv=None):
        raise error

    monkeypatch.setitem(sys.modules, 'OlivOS', SimpleNamespace(
        bootCLIAPI=SimpleNamespace(run=fail_start)))
    monkeypatch.setitem(sys.modules, 'ctypes', SimpleNamespace(windll=SimpleNamespace(
        user32=SimpleNamespace(MessageBoxW=lambda *args: dialogs.append(args)))))
    monkeypatch.setenv('OLIVOS_LANGUAGE', 'zh-CN')
    monkeypatch.setattr(sys, 'platform', 'win32')
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(sys, 'stderr', None)
    if not log_writable:
        (tmp_path / 'logfile').write_text('occupied', encoding='utf-8')
    expected = KeyboardInterrupt if isinstance(error, KeyboardInterrupt) else SystemExit
    with pytest.raises(expected) as result:
        runpy.run_path(str(entry), run_name='__main__')
    assert spawn.get_executable() == executable
    if isinstance(error, KeyboardInterrupt) or isinstance(error, SystemExit) and error.code in (None, 0):
        assert not dialogs
        assert not list((tmp_path / 'logfile').glob('startup-error-*.log'))
        return
    assert result.value.code == (error.code if isinstance(error, SystemExit) else 1)
    assert len(dialogs) == 1
    assert f'{type(error).__name__}: {error}' in dialogs[0][1]
    if log_writable:
        logs = list((tmp_path / 'logfile').glob('startup-error-*.log'))
        assert len(logs) == 1
        assert 'Traceback' in logs[0].read_text(encoding='utf-8')
        assert str(logs[0]) in dialogs[0][1]
    else:
        assert '错误日志保存失败' in dialogs[0][1]


def test_launcher_initialization_failure_uses_startup_error_reporting(tmp_path, monkeypatch):
    entry = Path(__file__).resolve().parents[1] / 'main.py'

    def fail_bootstrap(*args, **kwargs):
        raise PermissionError('fixture launcher session creation denied')

    monkeypatch.setattr(olivos_booter, 'bootstrap', fail_bootstrap)
    with pytest.raises(SystemExit) as result:
        runpy.run_path(str(entry), run_name='__main__')
    assert result.value.code == 1
    logs = list((tmp_path / 'logfile').glob('startup-error-*.log'))
    assert len(logs) == 1
    assert 'fixture launcher session creation denied' in logs[0].read_text(encoding='utf-8')


def test_windowed_import_failure_is_reported_without_olivos(tmp_path, monkeypatch):
    entry = Path(__file__).resolve().parents[1] / 'main.py'
    executable = spawn.get_executable()
    dialogs = []
    monkeypatch.setattr(olivos_booter, 'bootstrap', lambda *args, **kwargs: None)

    monkeypatch.setitem(sys.modules, 'OlivOS', None)
    monkeypatch.setitem(sys.modules, 'ctypes', SimpleNamespace(windll=SimpleNamespace(
        user32=SimpleNamespace(MessageBoxW=lambda *args: dialogs.append(args)))))
    monkeypatch.setenv('OLIVOS_LANGUAGE', 'zh-CN')
    monkeypatch.setattr(sys, 'platform', 'win32')
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(sys, 'stderr', None)

    with pytest.raises(SystemExit) as result:
        runpy.run_path(str(entry), run_name='__main__')

    assert result.value.code == 1
    assert len(dialogs) == 1
    assert 'ImportError' in dialogs[0][1] or 'ModuleNotFoundError' in dialogs[0][1]
    logs = list((tmp_path / 'logfile').glob('startup-error-*.log'))
    assert len(logs) == 1
    assert 'Traceback' in logs[0].read_text(encoding='utf-8')
    assert spawn.get_executable() == executable
