"""阶段 0：main.py 当前入口行为基线。

用假 OlivOS.bootCLIAPI.run 运行 main.py，锁定参数透传与最外层兜底，不启动任何组件。
"""

import runpy
import sys
# 模拟 sys.platform 前初始化 spawn，避免缓存错误类型的解释器路径。
from multiprocessing import spawn
from pathlib import Path
from types import SimpleNamespace

import pytest
import olivos_booter


MAIN_PATH = Path(__file__).resolve().parents[1] / 'main.py'


def _run_main(monkeypatch, argv):
    records = {}

    def fake_run(run_argv=None):
        records['argv'] = run_argv

    fake_olivos = SimpleNamespace(
        bootCLIAPI=SimpleNamespace(run=fake_run),
    )
    monkeypatch.setitem(sys.modules, 'OlivOS', fake_olivos)
    monkeypatch.setattr(sys, 'argv', argv)
    runpy.run_path(str(MAIN_PATH), run_name='__main__')
    return records


@pytest.mark.parametrize('extra_args', [[], ['--unknown-flag'], ['--noblock']])
def test_main_delegates_argv_to_boot_cli(monkeypatch, tmp_path, extra_args):
    monkeypatch.chdir(tmp_path)
    records = _run_main(monkeypatch, ['main.py', *extra_args])

    assert records['argv'] == extra_args


def test_main_keeps_outer_startup_error_handler(monkeypatch, tmp_path):
    executable = spawn.get_executable()
    monkeypatch.chdir(tmp_path)
    dialogs = []
    monkeypatch.setattr(olivos_booter, 'bootstrap', lambda *args, **kwargs: None)

    def fail_run(run_argv=None):
        raise ValueError('fixture startup failure')

    monkeypatch.setitem(sys.modules, 'OlivOS', SimpleNamespace(
        bootCLIAPI=SimpleNamespace(run=fail_run)))
    monkeypatch.setitem(sys.modules, 'ctypes', SimpleNamespace(windll=SimpleNamespace(
        user32=SimpleNamespace(MessageBoxW=lambda *args: dialogs.append(args)))))
    monkeypatch.setattr(sys, 'platform', 'win32')
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(sys, 'stderr', None)
    monkeypatch.setattr(sys, 'argv', ['main.py'])

    with pytest.raises(SystemExit) as result:
        runpy.run_path(str(MAIN_PATH), run_name='__main__')

    assert result.value.code == 1
    assert len(dialogs) == 1
    assert len(list((tmp_path / 'logfile').glob('startup-error-*.log'))) == 1
    assert spawn.get_executable() == executable
