"""第一阶段 A：库内 CLI 入口的单元与子进程基线。"""

import io
import os
import subprocess
import sys
# 模拟 sys.platform 前初始化 spawn，避免缓存错误类型的解释器路径。
from multiprocessing import spawn
from pathlib import Path
from types import SimpleNamespace

import pytest

import OlivOS
from OlivOS.core.boot import bootCLIAPI
import main as main_module
from main import cli_argv


ROOT = Path(__file__).resolve().parents[1]
MAIN_PATH = ROOT / 'main.py'


def test_cli_entry_defaults_to_no_gui(monkeypatch):
    monkeypatch.setenv('OLIVOS_CLI', '1')
    assert cli_argv([]) == ['--no-gui']
    assert cli_argv(['--noblock']) == ['--noblock', '--no-gui']
    assert cli_argv(['--no-gui']) == ['--no-gui']
    assert cli_argv(['--reset-webui-password']) == ['--reset-webui-password']


def test_cli_entry_keeps_gui_default_without_marker(monkeypatch):
    monkeypatch.delenv('OLIVOS_CLI', raising=False)
    assert cli_argv([]) == []
    assert cli_argv(['--noblock']) == ['--noblock']


def test_main_forwards_cli_default_to_boot_cli(monkeypatch):
    calls = []
    monkeypatch.setenv('OLIVOS_CLI', '1')
    monkeypatch.setattr(bootCLIAPI, 'run', lambda argv: calls.append(argv))

    main_module.main([])

    assert calls == [['--no-gui']]


def test_pip_launcher_initialization_failure_uses_startup_error_reporting(tmp_path, monkeypatch):
    import olivos_booter

    def fail_bootstrap(*args, **kwargs):
        raise PermissionError('fixture pip launcher session creation denied')

    monkeypatch.setattr(olivos_booter, 'bootstrap', fail_bootstrap)
    with pytest.raises(SystemExit) as result:
        bootCLIAPI.main([])
    assert result.value.code == 1
    logs = list((tmp_path / 'logfile').glob('startup-error-*.log'))
    assert len(logs) == 1
    assert 'fixture pip launcher session creation denied' in logs[0].read_text(encoding='utf-8')


def test_parse_startup_args_defaults():
    options = bootCLIAPI.parse_startup_args([])
    assert options.basic_conf == bootCLIAPI.DEFAULT_BASIC_CONF
    assert options.patch_conf == bootCLIAPI.DEFAULT_PATCH_CONF
    assert options.noblock is False
    assert options.no_gui is False


def test_parse_startup_args_reads_paths_and_noblock():
    options = bootCLIAPI.parse_startup_args([
        '--basic-conf', './custom/basic.json',
        '--patch-conf', './custom/patch.json',
        '--noblock',
    ])
    assert options.basic_conf == './custom/basic.json'
    assert options.patch_conf == './custom/patch.json'
    assert options.noblock is True


def test_parse_startup_args_reads_no_gui():
    options = bootCLIAPI.parse_startup_args(['--no-gui'])
    assert options.no_gui is True


def test_parse_startup_args_ignores_unknown_and_abbreviations():
    options = bootCLIAPI.parse_startup_args(['--nobloc', '--unknown'])
    assert options.noblock is False


def test_parse_startup_args_rejects_missing_value():
    with pytest.raises(bootCLIAPI.StartupArgumentError):
        bootCLIAPI.parse_startup_args(['--basic-conf'])


def test_parse_startup_args_version_exits_zero(capsys):
    with pytest.raises(SystemExit) as result:
        bootCLIAPI.parse_startup_args(['--version'], version='OlivOS test-version')
    assert result.value.code == 0
    assert 'OlivOS test-version' in capsys.readouterr().out


def test_parser_help_survives_non_utf8_stdout(monkeypatch):
    stream = io.TextIOWrapper(io.BytesIO(), encoding='ascii', errors='strict')
    monkeypatch.setattr(sys, 'stdout', stream)
    parser = bootCLIAPI.build_parser(version='OlivOS test-version')

    parser.print_help()
    stream.flush()

    output = stream.buffer.getvalue().decode('ascii')
    assert '--basic-conf' in output
    assert '\\u' in output


def _install_fake_entity(monkeypatch):
    records = {}

    class FakeEntity:
        def __init__(self, **kwargs):
            records['kwargs'] = kwargs

        def start(self):
            records['started'] = True

    monkeypatch.setattr(OlivOS.bootAPI, 'Entity', FakeEntity)
    return records


def test_run_uses_default_paths_and_starts_entity(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    records = _install_fake_entity(monkeypatch)

    bootCLIAPI.run([])

    assert records['kwargs'] == {
        'basic_conf': './conf/basic.json',
        'patch_conf': './conf/config.json',
        'noblock': False,
        'no_gui': False,
    }
    assert records['started'] is True


def test_run_forwards_noblock_and_custom_paths(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    records = _install_fake_entity(monkeypatch)

    bootCLIAPI.run(['--basic-conf', './a.json', '--patch-conf', './b.json', '--noblock'])

    assert records['kwargs'] == {
        'basic_conf': './a.json',
        'patch_conf': './b.json',
        'noblock': True,
        'no_gui': False,
    }


def test_run_forwards_no_gui(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    records = _install_fake_entity(monkeypatch)

    bootCLIAPI.run(['--no-gui'])

    assert records['kwargs']['no_gui'] is True
    assert records['started'] is True


def test_run_argument_error_exits_2_without_starting(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    records = _install_fake_entity(monkeypatch)

    with pytest.raises(SystemExit) as result:
        bootCLIAPI.run(['--basic-conf'])

    assert result.value.code == 2
    assert getattr(result.value, 'olivos_cli', False) is True
    assert '参数错误' in capsys.readouterr().err
    assert 'started' not in records


def test_run_reset_password_exact_single_argument(monkeypatch):
    calls = []
    monkeypatch.setattr(OlivOS.webUI.authAPI, 'reset_command', lambda: calls.append(True))

    with pytest.raises(SystemExit) as result:
        bootCLIAPI.run(['--reset-webui-password'])

    assert result.value.code == 0
    assert calls == [True]


def test_run_reset_password_rejects_extra_arguments(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(OlivOS.webUI.authAPI, 'reset_command', lambda: calls.append(True))

    with pytest.raises(SystemExit) as result:
        bootCLIAPI.run(['--reset-webui-password', '--noblock'])

    assert result.value.code == 2
    assert calls == []
    assert '用法' in capsys.readouterr().err


def test_cli_main_reports_generic_failure(monkeypatch):
    reports = []

    def fail_run(argv=None):
        raise ValueError('fixture failure')

    monkeypatch.setattr(bootCLIAPI, 'run', fail_run)
    monkeypatch.setattr(bootCLIAPI, 'report_startup_error', lambda: reports.append(True))

    with pytest.raises(SystemExit) as result:
        bootCLIAPI.main([])

    assert result.value.code == 1
    assert reports == [True]


def test_cli_main_skips_report_for_marked_cli_exit(monkeypatch):
    reports = []

    def fail_run(argv=None):
        bootCLIAPI._cli_exit(2)

    monkeypatch.setattr(bootCLIAPI, 'run', fail_run)
    monkeypatch.setattr(bootCLIAPI, 'report_startup_error', lambda: reports.append(True))

    with pytest.raises(SystemExit) as result:
        bootCLIAPI.main([])

    assert result.value.code == 2
    assert reports == []


def test_cli_main_reports_failure_with_log_and_dialog(tmp_path, monkeypatch):
    executable = spawn.get_executable()
    assert isinstance(executable, str if sys.platform == 'win32' else bytes)
    monkeypatch.chdir(tmp_path)
    dialogs = []

    def fail_run(argv=None):
        raise ValueError('fixture failure')

    monkeypatch.setattr(bootCLIAPI, 'run', fail_run)
    monkeypatch.setattr(main_module.olivos_booter, 'bootstrap', lambda *args, **kwargs: None)
    monkeypatch.setitem(sys.modules, 'ctypes', SimpleNamespace(windll=SimpleNamespace(
        user32=SimpleNamespace(MessageBoxW=lambda *args: dialogs.append(args)))))
    monkeypatch.setattr(sys, 'platform', 'win32')
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(sys, 'stderr', None)

    with pytest.raises(SystemExit) as result:
        bootCLIAPI.main([])

    assert result.value.code == 1
    logs = list((tmp_path / 'logfile').glob('startup-error-*.log'))
    assert len(logs) == 1
    assert 'Traceback' in logs[0].read_text(encoding='utf-8')
    assert len(dialogs) == 1
    assert 'ValueError: fixture failure' in dialogs[0][1]
    assert spawn.get_executable() == executable


def _subprocess_env():
    env = dict(os.environ)
    env['PYTHONPATH'] = str(ROOT) + os.pathsep + env.get('PYTHONPATH', '')
    # CI 的 Windows 管道默认使用 cp1252，中文帮助/错误文本需要 UTF-8 才能原样传递。
    env['PYTHONIOENCODING'] = 'utf-8'
    return env


def _run_cli(*args, cwd):
    return subprocess.run(
        [sys.executable, *args],
        cwd=cwd, capture_output=True, text=True, encoding='utf-8',
        timeout=30, env=_subprocess_env(),
    )


def test_main_help_subprocess_does_not_start_bots(tmp_path):
    result = _run_cli(str(MAIN_PATH), '--help', cwd=tmp_path)

    assert result.returncode == 0
    assert '--basic-conf' in result.stdout
    assert '--patch-conf' in result.stdout
    assert '--noblock' in result.stdout
    assert '--no-gui' in result.stdout
    assert '--reset-webui-password' in result.stdout
    assert not (tmp_path / 'logfile').exists()


def test_main_version_subprocess_does_not_start_bots(tmp_path):
    result = _run_cli(str(MAIN_PATH), '--version', cwd=tmp_path)

    assert result.returncode == 0
    assert 'OlivOS' in result.stdout
    assert not (tmp_path / 'logfile').exists()


def test_main_missing_option_value_exits_2_without_log(tmp_path):
    result = _run_cli(str(MAIN_PATH), '--basic-conf', cwd=tmp_path)

    assert result.returncode == 2
    assert '参数错误' in result.stderr
    assert not (tmp_path / 'logfile').exists()


def test_python_m_olivos_help_subprocess(tmp_path):
    result = _run_cli('-m', 'OlivOS', '--help', cwd=tmp_path)

    assert result.returncode == 0
    assert '--basic-conf' in result.stdout
    assert not (tmp_path / 'logfile').exists()


def test_console_script_metadata_present():
    setup_source = (ROOT / 'setup.py').read_text(encoding='utf-8')
    pyproject_source = (ROOT / 'pyproject.toml').read_text(encoding='utf-8')
    assert 'olivos = OlivOS.core.boot.bootCLIAPI:main' in setup_source
    assert 'olivos = "OlivOS.core.boot.bootCLIAPI:main"' in pyproject_source
