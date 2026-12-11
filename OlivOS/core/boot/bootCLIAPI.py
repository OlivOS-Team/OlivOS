# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/core/boot/bootCLIAPI.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   命令行启动编排：参数解析、密码重置与启动错误上报
'''

# here put the import lib

import argparse
import os
import sys
import traceback
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ..L10N import L10NAPI

modelName = 'bootCLIAPI'

DEFAULT_BASIC_CONF = './conf/basic.json'
DEFAULT_PATCH_CONF = './conf/config.json'


class StartupArgumentError(ValueError):
    '''命令行参数错误；由入口转换为退出码 2，不写启动错误日志。'''


class StartupArgumentParser(argparse.ArgumentParser):
    def _localize_builtin(self, text):
        language = getattr(self, '_olivos_language', None)
        for source in ('usage: ', 'options:', 'positional arguments:'):
            translated = L10NAPI.t(source, language=language)
            text = text.replace(source, translated, 1)
        return text

    def format_help(self):
        return self._localize_builtin(super().format_help())

    def format_usage(self):
        return self._localize_builtin(super().format_usage())

    def error(self, message):
        self.print_usage(sys.stderr)
        raise StartupArgumentError(message)

    def _print_message(self, message, file=None):
        if not message:
            return
        file = file or sys.stderr
        try:
            file.write(message)
        except UnicodeEncodeError:
            # 非 UTF-8 的重定向标准流（例如 Windows cp1252）不能编码中文帮助文本。
            encoding = getattr(file, 'encoding', None) or 'utf-8'
            file.write(message.encode(encoding, 'backslashreplace').decode(encoding))


@dataclass(frozen=True)
class StartupOptions(object):
    basic_conf: str = DEFAULT_BASIC_CONF
    patch_conf: str = DEFAULT_PATCH_CONF
    noblock: bool = False
    no_gui: bool = False
    language: str = None


def _language_from_argv(argv):
    language = None
    for index, argument in enumerate(argv):
        if argument == '--lang' and index + 1 < len(argv):
            language = argv[index + 1]
        elif argument.startswith('--lang='):
            language = argument.split('=', 1)[1]
    return language


def _message(source, *spec, language=None):
    return L10NAPI.t(source, *list(spec), language=language or L10NAPI.get_language())


def apply_language(argv):
    requested = _language_from_argv(argv)
    if requested is not None:
        return L10NAPI.set_language(requested)
    environment = os.environ.get(L10NAPI.LANGUAGE_ENV)
    if environment is not None:
        return L10NAPI.set_language(environment)
    return True


def build_parser(version=None, language=None):
    language = language or L10NAPI.get_language()

    def message(source, *spec):
        return _message(source, *spec, language=language)

    parser = StartupArgumentParser(
        prog='OlivOS',
        description=message('OlivOS - Witness Union'),
        allow_abbrev=False,
        add_help=False,
    )
    parser._olivos_language = language
    parser.add_argument(
        '-h', '--help', action='help',
        help=message('show this help message and exit'),
    )
    parser.add_argument(
        '--basic-conf', metavar='PATH', default=DEFAULT_BASIC_CONF,
        help=message('Base config path (default: {0})', DEFAULT_BASIC_CONF),
    )
    parser.add_argument(
        '--patch-conf', metavar='PATH', default=DEFAULT_PATCH_CONF,
        help=message('Patch config path (default: {0})', DEFAULT_PATCH_CONF),
    )
    parser.add_argument(
        '--booter', action='store_true',
        help=message('Run under the restart launcher (default for executable builds)'),
    )
    parser.add_argument(
        '--noblock', action='store_true',
        help=message('Skip the multi-account login window'),
    )
    parser.add_argument(
        '--no-gui', action='store_true',
        help=message('Skip the login window, native tray/terminal and all native windows; '
                     'keep WebUI and console output'),
    )
    parser.add_argument(
        '--lang', metavar='LANGUAGE', choices=L10NAPI.available_languages(),
        help=message('Interface language (supported: {0})', ', '.join(L10NAPI.available_languages())),
    )
    parser.add_argument(
        '--reset-webui-password', action='store_true',
        help=message('Reset the WebUI password (must be used alone)'),
    )
    if version:
        parser.add_argument(
            '--version', action='version', version=version,
            help=message("show program's version number and exit"),
        )
    return parser


def parse_startup_args(argv=None, version=None):
    if argv is None:
        argv = sys.argv[1:]
    argv = list(argv)
    language = _language_from_argv(argv) or L10NAPI.get_language()
    namespace, _unknown = build_parser(version, language=language).parse_known_args(argv)
    return StartupOptions(
        basic_conf=namespace.basic_conf,
        patch_conf=namespace.patch_conf,
        noblock=bool(namespace.noblock),
        no_gui=bool(namespace.no_gui),
        language=namespace.lang,
    )


def _version_text():
    from OlivOS.core.info import infoAPI
    return 'OlivOS ' + infoAPI.OlivOS_Version_Title


def _cli_exit(code):
    '''带标记的 CLI 退出；入口层据此跳过启动错误日志。'''
    error = SystemExit(code)
    error.olivos_cli = True
    raise error


def _reset_password(argv):
    if argv != ['--reset-webui-password']:
        print(_message('Usage: run main.py --reset-webui-password in the instance directory'),
              file=sys.stderr)
        _cli_exit(2)
    try:
        from OlivOS.webUI import authAPI
        authAPI.reset_command()
    except (OSError, ValueError, EOFError, KeyboardInterrupt) as error:
        # 交互重置不启动机器人，不生成可能包含输入上下文的异常日志。
        message = (_message('Password reset cancelled.')
                   if isinstance(error, (EOFError, KeyboardInterrupt)) else str(error))
        print(message, file=sys.stderr)
        _cli_exit(2)
    _cli_exit(0)


def run(argv=None):
    '''纯编排：reset → 参数解析 → Entity.start()；异常向上抛出。'''
    argv = list(sys.argv[1:] if argv is None else argv)
    apply_language(argv)
    if '--reset-webui-password' in argv:
        _reset_password(argv)

    try:
        options = parse_startup_args(argv, version=_version_text())
    except StartupArgumentError as error:
        print(_message('Argument error: {0}', error), file=sys.stderr)
        print(_message('Use main.py --help to list available arguments.'), file=sys.stderr)
        _cli_exit(2)

    if not os.path.exists('./conf'):
        os.makedirs('./conf')
    from . import bootAPI
    bootAPI.Entity(
        basic_conf=options.basic_conf,
        patch_conf=options.patch_conf,
        noblock=options.noblock,
        no_gui=options.no_gui,
    ).start()


def report_startup_error():
    '''启动失败兜底；与 main.py 的 stdlib-only 版本保持一致。'''
    # 启动阶段日志组件可能尚未可用，直接保存异常，不依赖消息队列。
    details = traceback.format_exc()
    message = _message('OlivOS failed to start or run. Check the error log.')
    try:
        log_dir = Path('logfile').resolve()
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / datetime.now().strftime('startup-error-%Y%m%d-%H%M%S-%f.log')
        log_path.write_text(details, encoding='utf-8')
        message += '\n\n' + _message('Error log: {0}', log_path)
    except OSError:
        message += '\n\n' + _message(
            'Failed to save the error log; check directory write permissions.')
    error = sys.exc_info()[1]
    message += '\n\n%s: %s' % (type(error).__name__, error)
    if sys.stderr is not None:
        try:
            sys.stderr.write(details)
        except (OSError, ValueError):
            pass
    if sys.platform == 'win32' and getattr(sys, 'frozen', False):
        import ctypes
        ctypes.windll.user32.MessageBoxW(
            None, message, _message('OlivOS startup error'), 0x10)


def _should_report_startup_error(error, argv):
    return (
        error.code is not None
        and error.code != 0
        and not getattr(error, 'olivos_cli', False)
        and '--reset-webui-password' not in argv
    )


def main(argv=None):
    '''pip 入口：run + 启动错误上报 + 退出码。'''
    import multiprocessing
    import subprocess
    import olivos_booter
    multiprocessing.freeze_support()
    argv = list(sys.argv[1:] if argv is None else argv)
    entry = [sys.executable] + subprocess._args_from_interpreter_flags() + ['-m', 'OlivOS']
    try:
        result = olivos_booter.bootstrap(argv, entry=entry)
        if result is not None:
            _cli_exit(result)
        run(argv)
    except SystemExit as error:
        if _should_report_startup_error(error, argv):
            report_startup_error()
        raise
    except Exception:
        report_startup_error()
        sys.exit(1)
