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
import json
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

CONFIG_CLI_FLAGS = (
    '--config-list',
    '--config-get',
    '--config-set',
    '--config-reset',
    '--config-validate',
    '--config-import',
)


def has_config_cli_flag(argv):
    '''检测参数列表是否包含离线配置命令。'''
    return any(
        item in CONFIG_CLI_FLAGS or any(item.startswith(flag + '=') for flag in CONFIG_CLI_FLAGS)
        for item in argv
    )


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
    parser.add_argument(
        '--config-list', action='store_true',
        help=message('List registered config items and exit'),
    )
    parser.add_argument(
        '--config-get', metavar='KEY',
        help=message('Read a config item by schema key or dot path and exit'),
    )
    parser.add_argument(
        '--config-set', metavar='KEY=VALUE', action='append', default=[],
        help=message('Set a config item (repeatable) and exit'),
    )
    parser.add_argument(
        '--config-reset', metavar='KEY', action='append', default=[],
        help=message('Reset a config item by removing its patch key (repeatable) and exit'),
    )
    parser.add_argument(
        '--config-validate', action='store_true',
        help=message('Validate the patch config file for safe restart and exit'),
    )
    parser.add_argument(
        '--config-import', metavar='PATH',
        help=message('Validate and import a full config.json from PATH or "-" (stdin) and exit'),
    )
    parser.add_argument(
        '--revision', metavar='HASH',
        help=message('Expected file SHA-256 revision (or "missing") for config writes'),
    )
    parser.add_argument(
        '--json', dest='json_output', action='store_true',
        help=message('Print config command output as JSON'),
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
    return 'OlivOS %s(%s) - %s' % (
        infoAPI.OlivOS_Version,
        str(infoAPI.OlivOS_SVN),
        L10NAPI.t('Contingency Protocol'),
    )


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


def _write_cli_output(text, stream=None):
    target = stream or sys.stdout
    try:
        target.write(text)
    except UnicodeEncodeError:
        encoding = getattr(target, 'encoding', None) or 'utf-8'
        target.write(text.encode(encoding, 'backslashreplace').decode(encoding))


def _emit_cli_json(payload):
    _write_cli_output(json.dumps(payload, indent=2, ensure_ascii=False) + '\n', sys.stdout)


def _emit_cli_warnings(warnings, dangerous_changes=()):
    for item in warnings:
        _write_cli_output(
            _message('Warning [{0}]: {1}', item.get('path') or '<root>', item.get('message', '')) + '\n',
            sys.stderr,
        )
    for item in dangerous_changes:
        _write_cli_output(
            _message('Dangerous change [{0}]: {1}', item.get('path') or '<root>', item.get('message', '')) + '\n',
            sys.stderr,
        )
        if item.get('recovery_hint'):
            _write_cli_output(
                _message('Recovery: {0}', item['recovery_hint']) + '\n',
                sys.stderr,
            )


def _config_cli_fail(message, code, *, json_output=False, extra=None):
    if json_output:
        payload = {'ok': False, 'error': message}
        if extra:
            payload.update(extra)
        _emit_cli_json(payload)
    else:
        _write_cli_output(message + '\n', sys.stderr)
    _cli_exit(code)


def _run_config_cli(argv):
    from . import bootSettingsAPI

    language = _language_from_argv(argv) or L10NAPI.get_language()
    try:
        namespace, unknown = build_parser(language=language).parse_known_args(argv)
    except StartupArgumentError as error:
        _config_cli_fail(_message('Argument error: {0}', error), 2, json_output='--json' in argv)

    json_output = bool(namespace.json_output)
    if unknown:
        _config_cli_fail(
            _message('Unknown arguments for config command: {0}', ' '.join(unknown)),
            2,
            json_output=json_output,
        )
    if namespace.noblock or namespace.no_gui or namespace.booter:
        _config_cli_fail(
            _message('Config commands cannot be combined with --noblock, --no-gui, or --booter'),
            2,
            json_output=json_output,
        )

    modes = []
    if namespace.config_list:
        modes.append('list')
    if namespace.config_get is not None:
        modes.append('get')
    if namespace.config_validate:
        modes.append('validate')
    if namespace.config_import is not None:
        modes.append('import')
    if namespace.config_set or namespace.config_reset:
        modes.append('write')
    if len(modes) != 1:
        _config_cli_fail(
            _message('Specify exactly one config action (--config-list, --config-get, '
                     '--config-set/--config-reset, --config-validate, or --config-import)'),
            2,
            json_output=json_output,
        )

    mode = modes[0]
    basic_path = namespace.basic_conf
    patch_path = namespace.patch_conf

    try:
        if mode == 'list':
            state = bootSettingsAPI.read_settings_state(basic_path, patch_path)
            if state['error'] is not None:
                _config_cli_fail(state['error'], 2, json_output=json_output, extra={'code': 'corrupt'})
            if json_output:
                _emit_cli_json({
                    'ok': True,
                    'revision': state['revision'],
                    'patch_path': state['patch_path'],
                    'basic_exists': state['basic_exists'],
                    'items': state['items'],
                    'schema': state['schema'],
                    'warnings': state['warnings'],
                })
            else:
                for key, item in state['items'].items():
                    override = f" (env: {item['overridden_by']})" if item['overridden_by'] else ''
                    _write_cli_output(
                        f"{key} = {json.dumps(item['configured'], ensure_ascii=False)}"
                        f" [default: {json.dumps(item['default'], ensure_ascii=False)}]{override}\n",
                        sys.stdout,
                    )
                _emit_cli_warnings(state['warnings'])
            _cli_exit(0)

        if mode == 'get':
            key = namespace.config_get
            state = bootSettingsAPI.read_settings_state(basic_path, patch_path)
            if state['error'] is not None:
                _config_cli_fail(state['error'], 2, json_output=json_output, extra={'code': 'corrupt'})
            if key in state['items']:
                item = state['items'][key]
                value = item['configured']
                detail = item
            else:
                path, entry = bootSettingsAPI.resolve_setting_path(key)
                if entry is not None and entry['key'] in state['items']:
                    detail = state['items'][entry['key']]
                    value = detail['configured']
                else:
                    found_merged, merged_val = bootSettingsAPI._get_nested(state['merged_config'], path)
                    patch_doc = state['patch_document'] if isinstance(state['patch_document'], dict) else {}
                    found_patch, patch_val = bootSettingsAPI._get_nested(patch_doc, path)
                    if not found_merged and not found_patch:
                        _config_cli_fail(
                            _message('Config key [{0}] was not found', key),
                            2,
                            json_output=json_output,
                            extra={'code': 'not_found'},
                        )
                    value = merged_val if found_merged else patch_val
                    detail = {
                        'persisted': patch_val if found_patch else None,
                        'configured': value,
                        'default': None,
                        'overridden_by': None,
                    }
            if json_output:
                _emit_cli_json({
                    'ok': True,
                    'key': key,
                    'revision': state['revision'],
                    'value': value,
                    **detail,
                })
            else:
                if isinstance(value, str):
                    _write_cli_output(value + '\n', sys.stdout)
                else:
                    _write_cli_output(json.dumps(value, ensure_ascii=False) + '\n', sys.stdout)
            _cli_exit(0)

        if mode == 'validate':
            raw = bootSettingsAPI.read_raw_state(basic_path, patch_path)
            validation = raw['validation']
            if json_output:
                _emit_cli_json({
                    'ok': validation['ok'],
                    'revision': raw['revision'],
                    'exists': raw['exists'],
                    'path': raw['path'],
                    'errors': validation['errors'],
                    'warnings': validation['warnings'],
                    'dangerous_changes': validation['dangerous_changes'],
                    'has_sensitive_fields': raw['has_sensitive_fields'],
                })
            else:
                if validation['ok']:
                    _write_cli_output(_message('Config validation passed: {0}', raw['path']) + '\n', sys.stdout)
                else:
                    for item in validation['errors']:
                        loc = ''
                        if 'line' in item and 'column' in item:
                            loc = f" (line {item['line']}, column {item['column']})"
                        _write_cli_output(
                            _message('Error [{0}]{1}: {2}', item.get('path') or '<root>', loc,
                                     item.get('message', '')) + '\n',
                            sys.stderr,
                        )
                _emit_cli_warnings(validation['warnings'], validation['dangerous_changes'])
            _cli_exit(0 if validation['ok'] else 2)

        if mode == 'import':
            source = namespace.config_import
            if source == '-':
                raw_text = sys.stdin.read()
            else:
                raw_bytes = Path(source).read_bytes()
                try:
                    if raw_bytes.startswith(b'\xef\xbb\xbf'):
                        raise ValueError(_message(
                            'Config JSON must use UTF-8 without BOM; save it without BOM and retry'
                        ))
                    raw_text = raw_bytes.decode('utf-8')
                except UnicodeDecodeError as error:
                    _config_cli_fail(
                        _message('Config file is not valid UTF-8: {0}', str(error)),
                        2,
                        json_output=json_output,
                        extra={'code': 'invalid_encoding'},
                    )
            saved = bootSettingsAPI.save_raw_text(
                text=raw_text,
                revision=namespace.revision,
                basic_conf_path=basic_path,
                patch_conf_path=patch_path,
            )
            if json_output:
                _emit_cli_json({
                    'ok': True,
                    'revision': saved['revision'],
                    'warnings': saved['warnings'],
                    'dangerous_changes': saved['dangerous_changes'],
                    'has_sensitive_fields': saved['has_sensitive_fields'],
                })
            else:
                _emit_cli_warnings(saved['warnings'], saved['dangerous_changes'])
                _write_cli_output(_message('Config saved: {0}', patch_path) + '\n', sys.stdout)
            _cli_exit(0)

        # mode == 'write'
        basic_conf, _ = bootSettingsAPI.load_basic_conf(basic_path)
        changes = {}
        for assignment in namespace.config_set:
            if '=' not in assignment:
                _config_cli_fail(
                    _message('Invalid --config-set format [{0}]; expected KEY=VALUE', assignment),
                    2,
                    json_output=json_output,
                )
            key, raw_value = assignment.split('=', 1)
            key = key.strip()
            changes[key] = bootSettingsAPI.parse_cli_value(key, raw_value, basic_conf=basic_conf)
        resets = [item.strip() for item in namespace.config_reset]
        saved = bootSettingsAPI.save_form_changes(
            revision=namespace.revision,
            changes=changes,
            reset=resets,
            basic_conf_path=basic_path,
            patch_conf_path=patch_path,
        )
        if json_output:
            _emit_cli_json({
                'ok': True,
                'revision': saved['revision'],
                'warnings': saved['warnings'],
                'dangerous_changes': saved['dangerous_changes'],
                'has_sensitive_fields': saved['has_sensitive_fields'],
            })
        else:
            _emit_cli_warnings(saved['warnings'], saved['dangerous_changes'])
            _write_cli_output(_message('Config saved: {0}', patch_path) + '\n', sys.stdout)
        _cli_exit(0)
    except bootSettingsAPI.SettingsConflictError as error:
        _config_cli_fail(str(error), 2, json_output=json_output, extra={'code': error.code})
    except bootSettingsAPI.SettingsValidationError as error:
        if not json_output:
            for item in error.result['errors']:
                _write_cli_output(
                    _message('Error [{0}]: {1}', item.get('path') or '<root>', item.get('message', '')) + '\n',
                    sys.stderr,
                )
            _emit_cli_warnings(error.result['warnings'], error.result['dangerous_changes'])
        _config_cli_fail(
            str(error),
            2,
            json_output=json_output,
            extra={
                'code': 'validation_failed',
                'errors': error.result['errors'],
                'warnings': error.result['warnings'],
                'dangerous_changes': error.result['dangerous_changes'],
            },
        )
    except ValueError as error:
        _config_cli_fail(str(error), 2, json_output=json_output, extra={'code': 'invalid_argument'})
    except OSError as error:
        _config_cli_fail(str(error), 1, json_output=json_output, extra={'code': 'io_error'})


def run(argv=None):
    '''纯编排：reset / config CLI → 参数解析 → Entity.start()；异常向上抛出。'''
    argv = list(sys.argv[1:] if argv is None else argv)
    apply_language(argv)
    if '--reset-webui-password' in argv:
        _reset_password(argv)
    if has_config_cli_flag(argv):
        _run_config_cli(argv)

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
        and not has_config_cli_flag(argv)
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
