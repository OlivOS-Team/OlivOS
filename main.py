# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   main.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   OlivOS 启动引导：源码、PyInstaller、Nuitka、pack 绿色包的统一入口
'''

# here put the import lib

import os
import sys
import subprocess
import traceback
from datetime import datetime
from pathlib import Path

import olivos_booter

# Windows CLI 控制台可能使用 GBK；启动 banner 含 Unicode 字符，必须避免编码异常。
if os.getenv('OLIVOS_CLI') == '1' or '--no-gui' in sys.argv[1:]:
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(errors='replace')
        except (AttributeError, ValueError, OSError):
            pass


_CONFIG_CLI_FLAGS = (
    '--config-list',
    '--config-get',
    '--config-set',
    '--config-reset',
    '--config-validate',
    '--config-import',
)


def _has_config_cli_flag(argv):
    return any(
        item in _CONFIG_CLI_FLAGS or any(item.startswith(flag + '=') for flag in _CONFIG_CLI_FLAGS)
        for item in argv
    )


def cli_argv(argv=None):
    '''CLI 产物通过 OLIVOS_CLI 标记默认跳过本地 GUI。'''
    argv = list(sys.argv[1:] if argv is None else argv)
    if (
        os.getenv('OLIVOS_CLI') == '1'
        and '--reset-webui-password' not in argv
        and not _has_config_cli_flag(argv)
        and '--no-gui' not in argv
    ):
        return argv + ['--no-gui']
    return argv


def _startup_message(zh_cn, en_us):
    return en_us if os.getenv('OLIVOS_LANGUAGE', '').lower().startswith('en') else zh_cn


def _preselect_language(argv):
    '''在主程序导入前处理 --lang；import 失败时启动错误也能选择语言。'''
    for index, argument in enumerate(argv):
        language = None
        if argument == '--lang' and index + 1 < len(argv):
            language = argv[index + 1]
        elif argument.startswith('--lang='):
            language = argument.split('=', 1)[1]
        if language in ('zh-CN', 'en-US'):
            os.environ['OLIVOS_LANGUAGE'] = language


def report_startup_error():
    '''不依赖 OlivOS 的兜底上报：import 失败时仍然可用，与 bootCLIAPI 的同名实现保持一致。'''
    # 启动阶段日志组件可能尚未可用，直接保存异常，不依赖消息队列。
    details = traceback.format_exc()
    message = _startup_message(
        'OlivOS 启动或运行失败，请查看错误日志。',
        'OlivOS failed to start or run. Check the error log.',
    )
    try:
        log_dir = Path('logfile').resolve()
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / datetime.now().strftime('startup-error-%Y%m%d-%H%M%S-%f.log')
        log_path.write_text(details, encoding='utf-8')
        message += '\n\n' + _startup_message('错误日志：{0}', 'Error log: {0}').format(log_path)
    except OSError:
        message += '\n\n' + _startup_message(
            '错误日志保存失败，请检查目录写入权限。',
            'Failed to save the error log; check directory write permissions.',
        )
    error = sys.exc_info()[1]
    message += f'\n\n{type(error).__name__}: {error}'
    if sys.stderr is not None:
        try:
            sys.stderr.write(details)
        except (OSError, ValueError):
            pass
    if sys.platform == 'win32' and getattr(sys, 'frozen', False):
        import ctypes
        ctypes.windll.user32.MessageBoxW(
            None, message, _startup_message('OlivOS 启动错误', 'OlivOS startup error'), 0x10)


def main(argv=None):
    '''最外层引导：保留 import 失败兜底；CLI 编排在 OlivOS.bootCLIAPI。'''
    import multiprocessing
    multiprocessing.freeze_support()
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    compiled = '__compiled__' in globals()
    entry = None if compiled or getattr(sys, 'frozen', False) else (
        [sys.executable] + subprocess._args_from_interpreter_flags() + [str(Path(__file__).resolve())])
    argv = cli_argv(raw_argv)
    _preselect_language(argv)
    try:
        result = olivos_booter.bootstrap(raw_argv, entry=entry, compiled=compiled)
        if result is not None:
            error = SystemExit(result)
            error.olivos_cli = True
            raise error
        argv = cli_argv(raw_argv)
        import OlivOS

        OlivOS.bootCLIAPI.run(argv)
    except SystemExit as error:
        if (
            error.code is not None
            and error.code != 0
            and not getattr(error, 'olivos_cli', False)
            and '--reset-webui-password' not in argv
            and not _has_config_cli_flag(argv)
        ):
            report_startup_error()
        raise
    except Exception:
        report_startup_error()
        sys.exit(1)


if __name__ == '__main__':
    main()
