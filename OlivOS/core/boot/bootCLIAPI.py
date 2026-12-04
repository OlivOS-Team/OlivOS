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

modelName = 'bootCLIAPI'

DEFAULT_BASIC_CONF = './conf/basic.json'
DEFAULT_PATCH_CONF = './conf/config.json'


class StartupArgumentError(ValueError):
    '''命令行参数错误；由入口转换为退出码 2，不写启动错误日志。'''


class StartupArgumentParser(argparse.ArgumentParser):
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


def build_parser(version=None):
    parser = StartupArgumentParser(
        prog='OlivOS',
        description='OlivOS - Witness Union',
        allow_abbrev=False,
    )
    parser.add_argument(
        '--basic-conf', metavar='PATH', default=DEFAULT_BASIC_CONF,
        help='基础配置路径（默认 %(default)s）',
    )
    parser.add_argument(
        '--patch-conf', metavar='PATH', default=DEFAULT_PATCH_CONF,
        help='补丁配置路径（默认 %(default)s）',
    )
    parser.add_argument(
        '--noblock', action='store_true',
        help='跳过启动时的多账号登录界面',
    )
    parser.add_argument(
        '--no-gui', action='store_true',
        help='跳过登录界面、原生托盘/终端和所有原生窗口，保留 WebUI 与命令行输出',
    )
    parser.add_argument(
        '--reset-webui-password', action='store_true',
        help='重置 WebUI 密码（仅支持单独使用）',
    )
    if version:
        parser.add_argument('--version', action='version', version=version)
    return parser


def parse_startup_args(argv=None, version=None):
    if argv is None:
        argv = sys.argv[1:]
    namespace, _unknown = build_parser(version).parse_known_args(list(argv))
    return StartupOptions(
        basic_conf=namespace.basic_conf,
        patch_conf=namespace.patch_conf,
        noblock=bool(namespace.noblock),
        no_gui=bool(namespace.no_gui),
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
        print('用法：在对应实例目录执行 main.py --reset-webui-password', file=sys.stderr)
        _cli_exit(2)
    try:
        from OlivOS.webUI import authAPI
        authAPI.reset_command()
    except (OSError, ValueError, EOFError, KeyboardInterrupt) as error:
        # 交互重置不启动机器人，不生成可能包含输入上下文的异常日志。
        message = '密码重置已取消。' if isinstance(error, (EOFError, KeyboardInterrupt)) else str(error)
        print(message, file=sys.stderr)
        _cli_exit(2)
    _cli_exit(0)


def run(argv=None):
    '''纯编排：reset → 参数解析 → Entity.start()；异常向上抛出。'''
    argv = list(sys.argv[1:] if argv is None else argv)
    if '--reset-webui-password' in argv:
        _reset_password(argv)

    try:
        options = parse_startup_args(argv, version=_version_text())
    except StartupArgumentError as error:
        print('参数错误：%s' % error, file=sys.stderr)
        print('使用 main.py --help 查看可用参数。', file=sys.stderr)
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
    message = 'OlivOS 启动或运行失败，请查看错误日志。'
    try:
        log_dir = Path('logfile').resolve()
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / datetime.now().strftime('startup-error-%Y%m%d-%H%M%S-%f.log')
        log_path.write_text(details, encoding='utf-8')
        message += '\n\n错误日志：%s' % log_path
    except OSError:
        message += '\n\n错误日志保存失败，请检查目录写入权限。'
    error = sys.exc_info()[1]
    message += '\n\n%s: %s' % (type(error).__name__, error)
    if sys.stderr is not None:
        try:
            sys.stderr.write(details)
        except (OSError, ValueError):
            pass
    if sys.platform == 'win32' and getattr(sys, 'frozen', False):
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, 'OlivOS 启动错误', 0x10)


def _should_report_startup_error(error, argv):
    return (
        error.code is not None
        and error.code != 0
        and not getattr(error, 'olivos_cli', False)
        and '--reset-webui-password' not in argv
    )


def main(argv=None):
    '''pip 入口：run + 启动错误上报 + 退出码。'''
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        run(argv)
    except SystemExit as error:
        if _should_report_startup_error(error, argv):
            report_startup_error()
        raise
    except Exception:
        report_startup_error()
        sys.exit(1)
