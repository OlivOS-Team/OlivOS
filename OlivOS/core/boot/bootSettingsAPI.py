# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/core/boot/bootSettingsAPI.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   启动设置注册表、四层校验、原子读写回滚与网络预览（无 WebUI/GUI 依赖）
'''

# here put the import lib

import copy
import hashlib
import http.client
import ipaddress
import json
import math
import os
import re
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

import psutil

from . import bootConfigAPI, bootDataAPI
from ..L10N import L10NAPI

modelName = 'bootSettingsAPI'

_SETTINGS_LOCK = threading.Lock()

DEFAULT_BASIC_CONF_PATH = './conf/basic.json'
DEFAULT_PATCH_CONF_PATH = './conf/config.json'
DEFAULT_PATCH_DOCUMENT = {'system': {'name': 'OlivOS'}}
ONEBOT_POST_XPATH = '/OlivOSMsgApi'

PATCH_SYSTEM_KEYS = (
    'name',
    'init',
    'event',
    'type_event',
    'control_queue',
    'interval',
    'proc_mode',
    'language',
    'save_timeout',
)

VALID_PROC_MODES = ('auto', 'threading', 'processing', 'webUI')
VALID_LOGGER_MODES = ('console', 'console_color', 'logfile', 'native', 'web')
VALID_LOGGER_LEVELS = (-1, 0, 1, 2, 3, 4, 5)
VALID_PLUGIN_TREADING_MODES = ('full', 'none')

# 与 webUI.serverAPI.DEFAULT_SERVER 保持一致，避免 core 层反向依赖 webUI。
WEBUI_DEFAULT_SERVER = {
    'auto': False,
    'type': 'http',
    'host': '127.0.0.1',
    'port': 20480,
    'token_path': './conf/webui_token.txt',
    'static_path': './data/webui/static',
    'buffer_limit': 500,
    'auth_path': './conf/webui_auth.json',
    'plugin_page_cache': 10,
}

# 与 qqGuildv2WebhookServerAPI 保持一致，避免 core 层引入 gevent/flask。
_WEBHOOK_CERT_NAMES = (
    'fullchain.pem',
    'fullchain.crt',
    'certificate.pem',
    'certificate.crt',
    'cert.pem',
    'cert.crt',
    'server.pem',
    'server.crt',
)
_WEBHOOK_KEY_NAMES = (
    'key.pem',
    'privkey.pem',
    'private.pem',
    'server.key',
    'key.key',
    'privkey.key',
    'private.key',
)

_HOSTNAME_LABEL_RE = re.compile(r'^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$')
_RESTART_AT_RE = re.compile(r'^(?:[01]\d|2[0-3]):[0-5]\d$')
_UTF8_BOM = b'\xef\xbb\xbf'

_ACCOUNT_DATA_MODEL_TYPES = (
    'account_config',
    'account_config_safe',
    'account_config_save',
)
_ACCOUNT_DATA_MODEL_NAMES = (
    'OlivOS_account_config',
    'OlivOS_account_config_safe',
    'OlivOS_account_config_save',
)

_DANGEROUS_WEBUI_SERVER_KEYS = (
    'auth_path',
    'token_path',
    'static_path',
)

_REQUIRED_SERVER_SUBKEYS = {
    'OlivOS_flask_post_rx': ('host', 'port'),
    'OlivOS_qqGuildv2_webhook': ('host', 'port', 'xpath'),
}

# 唯一真源：驱动表单渲染、校验规则与 CLI 帮助/类型解析。
SETTINGS_SCHEMA = (
    {
        'key': 'webui.host',
        'path': ('models', 'OlivOS_webUI', 'server', 'host'),
        'type': 'str',
        'default': '127.0.0.1',
        'env': 'OLIVOS_WEBUI_HOST',
        'group': 'webui',
        'advanced': False,
        'nullable': False,
    },
    {
        'key': 'webui.port',
        'path': ('models', 'OlivOS_webUI', 'server', 'port'),
        'type': 'int',
        'default': 20480,
        'min': 0,
        'max': 65535,
        'env': 'OLIVOS_WEBUI_PORT',
        'group': 'webui',
        'advanced': False,
        'nullable': False,
    },
    {
        'key': 'webui.buffer_limit',
        'path': ('models', 'OlivOS_webUI', 'server', 'buffer_limit'),
        'type': 'int',
        'default': 500,
        'min': 8,
        'max': 4096,
        'group': 'webui',
        'advanced': True,
        'nullable': False,
    },
    {
        'key': 'webui.plugin_page_cache',
        'path': ('models', 'OlivOS_webUI', 'server', 'plugin_page_cache'),
        'type': 'int',
        'default': 10,
        'min': 1,
        'max': 20,
        'group': 'webui',
        'advanced': True,
        'nullable': False,
    },
    {
        'key': 'onebot_post.host',
        'path': ('models', 'OlivOS_flask_post_rx', 'server', 'host'),
        'type': 'str',
        'default': '127.0.0.1',
        'group': 'onebot_post',
        'advanced': False,
        'nullable': False,
    },
    {
        'key': 'onebot_post.port',
        'path': ('models', 'OlivOS_flask_post_rx', 'server', 'port'),
        'type': 'int',
        'default': 55001,
        'min': 1,
        'max': 65535,
        'group': 'onebot_post',
        'advanced': False,
        'nullable': False,
    },
    {
        'key': 'qqguild_webhook.host',
        'path': ('models', 'OlivOS_qqGuildv2_webhook', 'server', 'host'),
        'type': 'str',
        'default': '0.0.0.0',
        'group': 'qqguild_webhook',
        'advanced': False,
        'nullable': False,
    },
    {
        'key': 'qqguild_webhook.port',
        'path': ('models', 'OlivOS_qqGuildv2_webhook', 'server', 'port'),
        'type': 'int',
        'default': 8080,
        'min': 1,
        'max': 65535,
        'group': 'qqguild_webhook',
        'advanced': False,
        'nullable': False,
    },
    {
        'key': 'qqguild_webhook.xpath',
        'path': ('models', 'OlivOS_qqGuildv2_webhook', 'server', 'xpath'),
        'type': 'str',
        'default': '/OlivOSQQGuildv2Webhook',
        'group': 'qqguild_webhook',
        'advanced': False,
        'nullable': False,
    },
    {
        'key': 'qqguild_webhook.certdir',
        'path': ('models', 'OlivOS_qqGuildv2_webhook', 'server', 'certdir'),
        'type': 'str',
        'default': './conf/ssl',
        'group': 'qqguild_webhook',
        'advanced': False,
        'nullable': True,
    },
    {
        'key': 'qqguild_webhook.cert',
        'path': ('models', 'OlivOS_qqGuildv2_webhook', 'server', 'cert'),
        'type': 'str',
        'default': './conf/ssl/cert.pem',
        'group': 'qqguild_webhook',
        'advanced': False,
        'nullable': True,
    },
    {
        'key': 'qqguild_webhook.key',
        'path': ('models', 'OlivOS_qqGuildv2_webhook', 'server', 'key'),
        'type': 'str',
        'default': './conf/ssl/key.pem',
        'group': 'qqguild_webhook',
        'advanced': False,
        'nullable': True,
    },
    {
        'key': 'system.language',
        'path': ('system', 'language'),
        'type': 'str',
        'default': None,
        'choices': ('zh-CN', 'en-US'),
        'env': 'OLIVOS_LANGUAGE',
        'group': 'language',
        'advanced': False,
        'nullable': True,
    },
    {
        'key': 'system.name',
        'path': ('system', 'name'),
        'type': 'str',
        'default': 'OlivOS',
        'group': 'general',
        'advanced': True,
        'nullable': False,
    },
    {
        'key': 'system.save_timeout',
        'path': ('system', 'save_timeout'),
        'type': 'number',
        'default': 120,
        'min': 0,
        'exclusive_min': True,
        'group': 'general',
        'advanced': True,
        'nullable': False,
    },
    {
        'key': 'update_check.enable',
        'path': ('models', 'OlivOS_update_check', 'enable'),
        'type': 'bool',
        'default': True,
        'group': 'general',
        'advanced': True,
        'nullable': False,
    },
    {
        'key': 'plugin.enable_auto_restart',
        'path': ('models', 'OlivOS_plugin', 'enable_auto_restart'),
        'type': 'bool',
        'default': True,
        'group': 'plugin',
        'advanced': False,
        'nullable': False,
    },
    {
        'key': 'plugin.restart_at',
        'path': ('models', 'OlivOS_plugin', 'restart_at'),
        'type': 'str_list',
        'default': [],
        'group': 'plugin',
        'advanced': False,
        'nullable': False,
    },
    {
        'key': 'plugin.restart_interval_minutes',
        'path': ('models', 'OlivOS_plugin', 'restart_interval_minutes'),
        'type': 'number',
        'default': 0,
        'group': 'plugin',
        'advanced': False,
        'nullable': False,
    },
    {
        'key': 'plugin.restart_gate',
        'path': ('models', 'OlivOS_plugin', 'restart_gate'),
        'type': 'int',
        'default': 10000,
        'min': 0,
        'group': 'plugin',
        'advanced': True,
        'nullable': False,
    },
    {
        'key': 'plugin.debug',
        'path': ('models', 'OlivOS_plugin', 'debug'),
        'type': 'bool',
        'default': False,
        'group': 'plugin',
        'advanced': True,
        'nullable': False,
    },
    {
        'key': 'logger.fliter',
        'path': ('models', 'OlivOS_logger', 'fliter'),
        'type': 'int_list',
        'default': [2, 3, 4, 5],
        'choices': VALID_LOGGER_LEVELS,
        'group': 'logger',
        'advanced': True,
        'nullable': False,
    },
    {
        'key': 'logger.mode',
        'path': ('models', 'OlivOS_logger', 'mode'),
        'type': 'str_list',
        'default': ['console_color', 'logfile', 'native', 'web'],
        'choices': VALID_LOGGER_MODES,
        'group': 'logger',
        'advanced': True,
        'nullable': False,
    },
)

SCHEMA_BY_KEY = {entry['key']: entry for entry in SETTINGS_SCHEMA}
SCHEMA_BY_PATH = {entry['path']: entry for entry in SETTINGS_SCHEMA}

# 按模型 type 声明启动期必需字段与静态/动态队列引用。
MODEL_REQUIREMENTS = {
    'sleep': {'required': (), 'static_queues': (), 'dynamic_rx': False, 'interval': False},
    'logger': {
        'required': ('interval', 'dead_interval', 'rx_queue', 'mode', 'fliter', 'control_queue'),
        'static_queues': ('rx_queue', 'control_queue'),
        'dynamic_rx': False,
        'interval': True,
    },
    'plugin': {
        'required': (
            'interval', 'dead_interval', 'rx_queue', 'tx_queue', 'control_queue',
            'debug', 'treading_mode', 'restart_gate', 'enable_auto_restart',
        ),
        'static_queues': ('rx_queue', 'tx_queue', 'control_queue'),
        'tx_queue_list': True,
        'dynamic_rx': False,
        'interval': True,
    },
    'account_config': {
        'required': ('logger_proc', 'data'),
        'static_queues': (),
        'dynamic_rx': False,
        'interval': False,
        'data_required': ('path',),
    },
    'account_config_safe': {
        'required': ('logger_proc', 'data'),
        'static_queues': (),
        'dynamic_rx': False,
        'interval': False,
        'data_required': ('path',),
    },
    'account_config_save': {
        'required': ('logger_proc', 'data'),
        'static_queues': (),
        'dynamic_rx': False,
        'interval': False,
        'data_required': ('path',),
    },
    'account_fix': {
        'required': ('logger_proc',),
        'static_queues': (),
        'dynamic_rx': False,
        'interval': False,
    },
    'statistics': {
        'required': (),
        'static_queues': (),
        'dynamic_rx': False,
        'interval': False,
    },
    'webUI': {
        'required': ('interval', 'dead_interval', 'rx_queue', 'logger_proc', 'server'),
        'static_queues': ('rx_queue',),
        'dynamic_rx': False,
        'interval': True,
        'server_dict': True,
        'require_account_config_path': True,
    },
    'post': {
        'required': ('interval', 'dead_interval', 'tx_queue', 'debug', 'logger_proc', 'server'),
        'static_queues': ('tx_queue',),
        'dynamic_rx': False,
        'interval': True,
        'server_dict': True,
        'server_required': ('host', 'port'),
    },
    'onebotV11_host': {
        'required': ('interval', 'dead_interval', 'rx_queue', 'tx_queue', 'logger_proc'),
        'static_queues': ('tx_queue',),
        'dynamic_rx': True,
        'interval': True,
    },
    'onebotV11_link': {
        'required': ('interval', 'dead_interval', 'rx_queue', 'tx_queue', 'logger_proc'),
        'static_queues': ('tx_queue',),
        'dynamic_rx': True,
        'interval': True,
    },
    'onebotV12_link': {
        'required': ('interval', 'dead_interval', 'rx_queue', 'tx_queue', 'logger_proc'),
        'static_queues': ('tx_queue',),
        'dynamic_rx': True,
        'interval': True,
    },
    'milky_auto': {
        'required': ('interval', 'dead_interval', 'rx_queue', 'tx_queue', 'logger_proc'),
        'static_queues': ('tx_queue',),
        'dynamic_rx': True,
        'interval': True,
    },
    'qqRed_link': {
        'required': ('interval', 'dead_interval', 'rx_queue', 'tx_queue', 'logger_proc'),
        'static_queues': ('tx_queue',),
        'dynamic_rx': True,
        'interval': True,
    },
    'terminal_link': {
        'required': ('interval', 'dead_interval', 'rx_queue', 'tx_queue', 'control_queue', 'logger_proc'),
        'static_queues': ('tx_queue', 'control_queue'),
        'dynamic_rx': True,
        'interval': True,
    },
    'dingtalk_link': {
        'required': ('interval', 'dead_interval', 'rx_queue', 'tx_queue', 'logger_proc'),
        'static_queues': ('tx_queue',),
        'dynamic_rx': True,
        'interval': True,
    },
    'qqGuild_link': {
        'required': ('interval', 'dead_interval', 'tx_queue', 'logger_proc'),
        'static_queues': ('tx_queue',),
        'dynamic_rx': False,
        'interval': True,
    },
    'qqGuildv2_link': {
        'required': ('interval', 'dead_interval', 'tx_queue', 'logger_proc'),
        'static_queues': ('tx_queue',),
        'dynamic_rx': False,
        'interval': True,
    },
    'qqGuildv2_webhook': {
        'required': ('interval', 'dead_interval', 'tx_queue', 'debug', 'logger_proc', 'server'),
        'static_queues': ('tx_queue',),
        'dynamic_rx': False,
        'interval': True,
        'server_dict': True,
        'server_required': ('host', 'port', 'xpath'),
    },
    'discord_link': {
        'required': ('interval', 'dead_interval', 'tx_queue', 'logger_proc'),
        'static_queues': ('tx_queue',),
        'dynamic_rx': False,
        'interval': True,
    },
    'kaiheila_link': {
        'required': ('interval', 'dead_interval', 'tx_queue', 'logger_proc'),
        'static_queues': ('tx_queue',),
        'dynamic_rx': False,
        'interval': True,
    },
    'xiaoheihe_link': {
        'required': ('interval', 'dead_interval', 'tx_queue', 'logger_proc'),
        'static_queues': ('tx_queue',),
        'dynamic_rx': False,
        'interval': True,
    },
    'mhyVila_link': {
        'required': ('interval', 'dead_interval', 'tx_queue', 'logger_proc'),
        'static_queues': ('tx_queue',),
        'dynamic_rx': False,
        'interval': True,
    },
    'biliLive_link': {
        'required': ('interval', 'dead_interval', 'rx_queue', 'tx_queue', 'logger_proc'),
        'static_queues': ('tx_queue',),
        'dynamic_rx': True,
        'interval': True,
    },
    'hackChat_link': {
        'required': ('interval', 'dead_interval', 'rx_queue', 'tx_queue', 'logger_proc'),
        'static_queues': ('tx_queue',),
        'dynamic_rx': True,
        'interval': True,
    },
    'OPQBot_link': {
        'required': ('interval', 'dead_interval', 'rx_queue', 'tx_queue', 'logger_proc'),
        'static_queues': ('tx_queue',),
        'dynamic_rx': True,
        'interval': True,
    },
    'telegram_poll': {
        'required': ('interval', 'dead_interval', 'tx_queue', 'logger_proc'),
        'static_queues': ('tx_queue',),
        'dynamic_rx': False,
        'interval': True,
    },
    'fanbook_poll': {
        'required': ('interval', 'dead_interval', 'tx_queue', 'logger_proc'),
        'static_queues': ('tx_queue',),
        'dynamic_rx': False,
        'interval': True,
    },
    'dodo_link': {
        'required': ('interval', 'dead_interval', 'tx_queue', 'logger_proc'),
        'static_queues': ('tx_queue',),
        'dynamic_rx': False,
        'interval': True,
    },
    'dodo_poll': {
        'required': ('interval', 'dead_interval', 'tx_queue', 'logger_proc'),
        'static_queues': ('tx_queue',),
        'dynamic_rx': False,
        'interval': True,
    },
    'dodobot_ea': {
        'required': ('interval', 'dead_interval', 'tx_queue', 'logger_proc'),
        'static_queues': ('tx_queue',),
        'dynamic_rx': False,
        'interval': True,
    },
    'dodobot_ea_tx': {
        'required': ('interval', 'dead_interval', 'rx_queue', 'tx_queue', 'logger_proc'),
        'static_queues': ('rx_queue', 'tx_queue'),
        'dynamic_rx': False,
        'interval': True,
    },
    'update_check': {'required': (), 'static_queues': (), 'dynamic_rx': False, 'interval': False},
    'multiLoginUI': {'required': ('logger_proc',), 'static_queues': (), 'dynamic_rx': False, 'interval': False},
    'multiLoginUI_asayc': {'required': (), 'static_queues': (), 'dynamic_rx': False, 'interval': False},
    'nativeWinUI': {
        'required': ('interval', 'dead_interval', 'rx_queue', 'control_queue', 'logger_proc'),
        'static_queues': ('rx_queue', 'control_queue'),
        'dynamic_rx': False,
        'interval': True,
    },
    'gocqhttp_lib_exe_model': {
        'required': (
            'interval', 'dead_interval', 'rx_queue', 'tx_queue',
            'control_queue', 'logger_proc', 'target_proc',
        ),
        'static_queues': ('tx_queue', 'control_queue'),
        'dynamic_rx': True,
        'interval': True,
        'check_target_proc': True,
    },
    'walleq_lib_exe_model': {
        'required': ('interval', 'dead_interval', 'rx_queue', 'tx_queue', 'control_queue', 'logger_proc'),
        'static_queues': ('tx_queue', 'control_queue'),
        'dynamic_rx': True,
        'interval': True,
    },
    'cwcb_lib_exe_model': {
        'required': ('interval', 'dead_interval', 'rx_queue', 'tx_queue', 'control_queue', 'logger_proc'),
        'static_queues': ('tx_queue', 'control_queue'),
        'dynamic_rx': True,
        'interval': True,
    },
    'opqbot_lib_exe_model': {
        'required': ('interval', 'dead_interval', 'rx_queue', 'tx_queue', 'control_queue', 'logger_proc'),
        'static_queues': ('tx_queue', 'control_queue'),
        'dynamic_rx': True,
        'interval': True,
    },
    'napcat_lib_exe_model': {
        'required': (
            'interval', 'dead_interval', 'rx_queue', 'tx_queue',
            'control_queue', 'logger_proc', 'target_proc',
        ),
        'static_queues': ('tx_queue', 'control_queue'),
        'dynamic_rx': True,
        'interval': True,
        'check_target_proc': True,
    },
    'astralqsign_lib_exe_model': {
        'required': ('tx_queue', 'control_queue', 'logger_proc', 'server'),
        'static_queues': ('tx_queue', 'control_queue'),
        'dynamic_rx': False,
        'interval': False,
        'server_dict': True,
    },
}


class SettingsError(Exception):
    '''设置读写通用异常基类。'''


class SettingsConflictError(SettingsError):
    '''乐观锁 revision 不匹配或文件状态冲突。'''

    def __init__(self, message, code='conflict'):
        super().__init__(message)
        self.code = code


class SettingsCorruptError(SettingsConflictError):
    '''现有配置文件已损坏，表单模式拒绝覆盖。'''

    def __init__(self, message):
        super().__init__(message, code='corrupt')


class SettingsValidationError(SettingsError):
    '''四层校验未通过，阻断保存。'''

    def __init__(self, message, result):
        super().__init__(message)
        self.result = result


class SettingsConfirmRequiredError(SettingsError):
    '''需要用户确认告警、危险变更或失联风险后才允许保存。'''

    def __init__(self, message, code, requires_confirm, validation, dangerous_changes=None):
        super().__init__(message)
        self.code = code
        self.requires_confirm = list(requires_confirm)
        self.validation = validation
        self.dangerous_changes = list(dangerous_changes or [])


class SettingsRollbackError(OSError):
    '''写入后自检失败（已完成或尝试回滚）。'''


class _DuplicateKeyError(ValueError):
    def __init__(self, key):
        super().__init__(key)
        self.key = key


def _make_issue(path, code, message, line=None, column=None):
    issue = {'path': path, 'code': code, 'message': message}
    if line is not None:
        issue['line'] = line
    if column is not None:
        issue['column'] = column
    return issue


def _is_number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _is_same_patch_type(basic_val, patch_val):
    if type(basic_val) is type(patch_val):
        return True
    return type(basic_val) in (int, float) and type(patch_val) in (int, float)


def _get_default_snapshot():
    return copy.deepcopy(bootDataAPI._DEFAULT_CONF_SNAPSHOT)


def schema_payload():
    '''返回可 JSON 序列化的 Schema 注册表列表。'''
    result = []
    for entry in SETTINGS_SCHEMA:
        item = {
            'key': entry['key'],
            'path': list(entry['path']),
            'path_str': '.'.join(entry['path']),
            'type': entry['type'],
            'default': copy.deepcopy(entry['default']),
            'group': entry['group'],
            'advanced': entry['advanced'],
            'nullable': entry['nullable'],
        }
        for extra in ('env', 'min', 'max', 'exclusive_min', 'choices'):
            if extra in entry:
                item[extra] = list(entry[extra]) if isinstance(entry[extra], tuple) else entry[extra]
        result.append(item)
    return result


def resolve_path(target, root_path=None):
    path = Path(target)
    if path.is_absolute():
        return path
    base = Path(root_path) if root_path is not None else Path.cwd()
    return base / path


def file_revision(path):
    target = Path(path)
    if not target.exists():
        return 'missing'
    return hashlib.sha256(target.read_bytes()).hexdigest()


def _reject_json_constant(value):
    raise ValueError(L10NAPI.t('JSON constant [{0}] is not allowed', value))


def load_strict_json_text(text):
    '''严格解析 JSON 文本：拒 BOM、拒 NaN/Infinity、拒重复键。'''
    if text.startswith('\ufeff'):
        raise ValueError(L10NAPI.t('Config JSON must use UTF-8 without BOM; save it without BOM and retry'))

    def reject_duplicates(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise _DuplicateKeyError(key)
            obj[key] = value
        return obj

    return json.loads(
        text,
        parse_constant=_reject_json_constant,
        object_pairs_hook=reject_duplicates,
    )


def load_strict_json_bytes(raw_bytes):
    if raw_bytes.startswith(_UTF8_BOM):
        raise ValueError(L10NAPI.t('Config JSON must use UTF-8 without BOM; save it without BOM and retry'))
    try:
        text = raw_bytes.decode('utf-8')
    except UnicodeDecodeError as error:
        raise ValueError(L10NAPI.t('Config file is not valid UTF-8: {0}', str(error))) from error
    return load_strict_json_text(text), text


def load_basic_conf(basic_conf_path=DEFAULT_BASIC_CONF_PATH, root_path=None):
    '''加载基础配置（只读副本）；缺失或无法读取时回退干净默认快照。'''
    path = resolve_path(basic_conf_path, root_path)
    if path.is_file():
        try:
            doc, _ = load_strict_json_bytes(path.read_bytes())
            if isinstance(doc, dict):
                return doc, True
        except (OSError, ValueError):
            try:
                doc = json.loads(path.read_text(encoding='utf-8'), parse_constant=_reject_json_constant)
                if isinstance(doc, dict):
                    return doc, True
            except (OSError, ValueError):
                pass
    return _get_default_snapshot(), False


def read_patch_state(patch_conf_path=DEFAULT_PATCH_CONF_PATH, root_path=None):
    '''读取补丁配置状态，区分 missing / ok / corrupt。'''
    path = resolve_path(patch_conf_path, root_path)
    if not path.exists():
        return {
            'path': path,
            'exists': False,
            'revision': 'missing',
            'document': None,
            'text': json.dumps(DEFAULT_PATCH_DOCUMENT, indent=4, ensure_ascii=False) + '\n',
            'parse_error': None,
            'parse_issue': None,
        }
    raw_bytes = path.read_bytes()
    revision = hashlib.sha256(raw_bytes).hexdigest()
    try:
        doc, text = load_strict_json_bytes(raw_bytes)
    except json.JSONDecodeError as error:
        decoded = raw_bytes.decode('utf-8', errors='replace')
        message = L10NAPI.t('Invalid JSON syntax at line {0}, column {1}: {2}',
                            error.lineno, error.colno, error.msg)
        return {
            'path': path,
            'exists': True,
            'revision': revision,
            'document': None,
            'text': decoded,
            'parse_error': message,
            'parse_issue': _make_issue('', 'invalid_json', message, error.lineno, error.colno),
        }
    except _DuplicateKeyError as error:
        decoded = raw_bytes.decode('utf-8', errors='replace')
        message = L10NAPI.t('Duplicate JSON key [{0}] is not allowed', error.key)
        return {
            'path': path,
            'exists': True,
            'revision': revision,
            'document': None,
            'text': decoded,
            'parse_error': message,
            'parse_issue': _make_issue(error.key, 'duplicate_key', message),
        }
    except ValueError as error:
        decoded = raw_bytes.decode('utf-8', errors='replace')
        message = str(error)
        return {
            'path': path,
            'exists': True,
            'revision': revision,
            'document': None,
            'text': decoded,
            'parse_error': message,
            'parse_issue': _make_issue('', 'invalid_json', message),
        }
    if not isinstance(doc, dict):
        message = L10NAPI.t('Config root must be a JSON object')
        return {
            'path': path,
            'exists': True,
            'revision': revision,
            'document': None,
            'text': text,
            'parse_error': message,
            'parse_issue': _make_issue('', 'invalid_root', message),
        }
    return {
        'path': path,
        'exists': True,
        'revision': revision,
        'document': doc,
        'text': text,
        'parse_error': None,
        'parse_issue': None,
    }


def _get_nested(mapping, path):
    node = mapping
    for part in path:
        if not isinstance(node, dict) or part not in node:
            return False, None
        node = node[part]
    return True, node


def _set_nested(mapping, path, value):
    node = mapping
    for part in path[:-1]:
        child = node.get(part)
        if not isinstance(child, dict):
            child = {}
            node[part] = child
        node = child
    node[path[-1]] = copy.deepcopy(value)


def _delete_nested_and_prune(mapping, path):
    '''删除目标键并向上清理变空的父容器（保留顶层 system 与未知键）。'''
    parents = []
    node = mapping
    for part in path[:-1]:
        if not isinstance(node, dict) or part not in node:
            return False
        parents.append((node, part))
        node = node[part]
    if not isinstance(node, dict) or path[-1] not in node:
        return False
    del node[path[-1]]
    for parent, key in reversed(parents):
        child = parent.get(key)
        if isinstance(child, dict) and not child:
            # 保留顶层 system 对象。
            if parent is mapping and key == 'system':
                continue
            del parent[key]
        else:
            break
    return True


def _validate_host_string(value):
    if not isinstance(value, str) or not value:
        return False
    if any(ch.isspace() for ch in value):
        return False
    if any(ch in value for ch in ('[', ']', '/', '?', '#')) or '://' in value:
        return False
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        pass
    if len(value) > 253 or value.startswith('.') or value.endswith('.'):
        return False
    labels = value.split('.')
    if not all(_HOSTNAME_LABEL_RE.match(label) for label in labels):
        return False
    # 拒绝纯数字或似 IPv4 的非法字面量（如 999.999.999.999）
    if labels[-1].isdigit():
        return False
    return True


def _unwrap_mapped_ip(text):
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def is_loopback_host(host):
    if not isinstance(host, str):
        return False
    text = host.strip().lower()
    if text.startswith('[') and text.endswith(']'):
        text = text[1:-1]
    if text.rstrip('.') == 'localhost':
        return True
    ip = _unwrap_mapped_ip(text)
    return bool(ip is not None and ip.is_loopback)


def _host_covers(bind_host, viewer_host):
    '''判定某监听地址是否可承接来源为 viewer_host 的连接。'''
    bind = (bind_host or '').strip().lower()
    viewer = (viewer_host or '').strip().lower()
    if bind.startswith('[') and bind.endswith(']'):
        bind = bind[1:-1]
    if viewer.startswith('[') and viewer.endswith(']'):
        viewer = viewer[1:-1]
    if not bind or not viewer:
        return False
    if bind == viewer:
        return True
    if viewer.rstrip('.') == 'localhost':
        if bind in ('0.0.0.0', '127.0.0.1', '::1', '::'):
            return True
        return False
    viewer_ip = _unwrap_mapped_ip(viewer)
    if viewer_ip is None:
        return bind in ('0.0.0.0', '::')
    if bind == '0.0.0.0':
        # 严格按 §8.2 语义：0.0.0.0 只保证覆盖 IPv4，不覆盖 IPv6 字面量。
        return viewer_ip.version == 4
    if bind == '::':
        # Windows 等平台默认 IPV6_V6ONLY，:: 不保证覆盖 IPv4 客户端。
        return viewer_ip.version == 6
    bind_ip = _unwrap_mapped_ip(bind)
    if bind_ip is None:
        return False
    return bind_ip == viewer_ip


def would_lose_current_access(viewer_host, old_host, new_host, old_enable=True, new_enable=True):
    '''判定修改 WebUI 监听地址或开关后，当前浏览器地址是否可能失联。'''
    if old_enable and new_enable is False:
        return True
    if new_enable is False:
        return False
    old_norm = (old_host or '').strip().lower()
    new_norm = (new_host or '').strip().lower()
    if old_norm == new_norm:
        return False
    return not _host_covers(new_norm, viewer_host)


def _format_url_host(host):
    text = str(host)
    if ':' in text and not text.startswith('['):
        return f'[{text}]'
    return text


def _detect_webhook_has_ssl(server_conf, root_path=None):
    def valid_pair(cert, key):
        if cert is None:
            return False
        cert_text = str(cert).strip()
        if not cert_text:
            return False
        cert_path = resolve_path(cert_text, root_path)
        if not cert_path.is_file():
            return False
        key_text = str(key).strip() if key is not None and str(key).strip() else cert_text
        key_path = resolve_path(key_text, root_path)
        return key_path.is_file()

    def scan_dir(bot_dir):
        if not bot_dir.is_dir():
            return False
        cert_file = None
        key_file = None
        for name in _WEBHOOK_CERT_NAMES:
            candidate = bot_dir / name
            if candidate.is_file():
                cert_file = candidate
                break
        for name in _WEBHOOK_KEY_NAMES:
            candidate = bot_dir / name
            if candidate.is_file():
                key_file = candidate
                break
        if cert_file is None or key_file is None:
            try:
                for entry in bot_dir.iterdir():
                    if not entry.is_file():
                        continue
                    low = entry.name.lower()
                    if key_file is None and (low.endswith('.key') or 'priv' in low or low in ('key.pem', 'key.key')):
                        key_file = entry
                    elif (
                        cert_file is None
                        and (low.endswith(('.crt', '.cer', '.pem', '.cert'))
                             and 'key' not in low and 'priv' not in low)
                    ):
                        cert_file = entry
            except OSError:
                return False
        if cert_file is not None and key_file is None:
            key_file = cert_file
        return valid_pair(str(cert_file) if cert_file else None, str(key_file) if key_file else None)

    certdir_text = server_conf.get('certdir')
    certdir = resolve_path(
        certdir_text.strip() if isinstance(certdir_text, str) and certdir_text.strip() else './conf/ssl',
        root_path,
    )
    if certdir.is_dir():
        try:
            for child in certdir.iterdir():
                if child.is_dir() and scan_dir(child):
                    return True
        except OSError:
            pass
    return valid_pair(server_conf.get('cert'), server_conf.get('key'))


def _normalize_xpath(xpath):
    text = '/OlivOSQQGuildv2Webhook'
    if isinstance(xpath, str) and xpath.strip():
        text = xpath.strip()
    if not text.startswith('/'):
        text = '/' + text
    if len(text) > 1 and text.endswith('/'):
        text = text[:-1]
    return text


def build_server_previews(merged_config, root_path=None):
    '''基于当前合并配置计算上报与 Webhook 预览地址（不读硬编码默认路径）。'''
    models = merged_config.get('models', {}) if isinstance(merged_config, dict) else {}
    post_server = (models.get('OlivOS_flask_post_rx') or {}).get('server') or {}
    post_host = post_server.get('host', '127.0.0.1')
    post_port = post_server.get('port', 55001)
    onebot_post_url = f'http://{_format_url_host(post_host)}:{post_port}{ONEBOT_POST_XPATH}'

    webhook_server = (models.get('OlivOS_qqGuildv2_webhook') or {}).get('server') or {}
    webhook_host = webhook_server.get('host', '0.0.0.0')
    webhook_port = webhook_server.get('port', 8080)
    webhook_xpath = _normalize_xpath(webhook_server.get('xpath'))
    webhook_certdir = webhook_server.get('certdir') or './conf/ssl'
    scheme = 'https' if _detect_webhook_has_ssl(webhook_server, root_path) else 'http'
    qqguild_webhook_url = f'{scheme}://{_format_url_host(webhook_host)}:{webhook_port}{webhook_xpath}/{{AppID}}'

    return {
        'onebot_post_url': onebot_post_url,
        'qqguild_webhook_url': qqguild_webhook_url,
        'qqguild_webhook_certdir': webhook_certdir,
    }


PUBLIC_IP_PROBES = (
    'https://api.ipify.org',
    'https://ifconfig.me/ip',
    'https://icanhazip.com',
)


def _is_public_unicast_ip(addr):
    return bool(
        addr.is_global
        and not addr.is_loopback
        and not addr.is_private
        and not addr.is_link_local
        and not addr.is_multicast
        and not addr.is_unspecified
        and not addr.is_reserved
    )


def detect_network_addresses():
    '''通过 psutil 探测网卡可用单播地址：区分公网与局域网地址，过滤回环/链路本地/未指定，IPv4 优先。'''
    public_v4 = []
    public_v6 = []
    lan_v4 = []
    lan_v6 = []
    seen = set()
    try:
        nic_map = psutil.net_if_addrs()
    except (OSError, psutil.Error):
        return {'addresses': [], 'public_addresses': [], 'lan_addresses': []}
    for addrs in nic_map.values():
        for info in addrs:
            raw = getattr(info, 'address', None)
            if not isinstance(raw, str) or not raw:
                continue
            text = raw.split('%', 1)[0].strip()
            try:
                addr = ipaddress.ip_address(text)
            except ValueError:
                continue
            if addr.is_loopback or addr.is_link_local or addr.is_unspecified or addr.is_multicast:
                continue
            normalized = str(addr)
            if normalized in seen:
                continue
            seen.add(normalized)
            is_public = _is_public_unicast_ip(addr)
            if addr.version == 4:
                (public_v4 if is_public else lan_v4).append(normalized)
            else:
                (public_v6 if is_public else lan_v6).append(normalized)
    public_v4.sort()
    public_v6.sort()
    lan_v4.sort()
    lan_v6.sort()
    all_v4 = sorted(public_v4 + lan_v4)
    all_v6 = sorted(public_v6 + lan_v6)
    return {
        'addresses': all_v4 + all_v6,
        'public_addresses': public_v4 + public_v6,
        'lan_addresses': lan_v4 + lan_v6,
    }


def detect_public_ip(timeout=3.0, urls=None):
    '''按需探测本机公网出口 IP（仅在用户主动触发时调用，严格校验全局单播地址）。'''
    candidates = tuple(urls) if urls is not None else PUBLIC_IP_PROBES
    for url in candidates:
        req = urllib.request.Request(url, headers={'User-Agent': 'OlivOS-WebUI'})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read(128).decode('ascii', errors='ignore').strip()
        except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
            continue
        if not raw or any(ch.isspace() for ch in raw):
            continue
        try:
            addr = ipaddress.ip_address(raw)
        except ValueError:
            continue
        if _is_public_unicast_ip(addr):
            return {'ip': str(addr), 'version': addr.version, 'error': None}
    return {
        'ip': None,
        'version': None,
        'error': L10NAPI.t('Unable to detect public IP automatically; check network access or enter it manually'),
    }


def _check_sensitive_fields(patch_doc, warnings):
    found, server = _get_nested(patch_doc, ('models', 'OlivOS_astralqsign_lib_exe_model', 'server'))
    if found and isinstance(server, dict) and 'token' in server:
        warnings.append(_make_issue(
            'models.OlivOS_astralqsign_lib_exe_model.server.token',
            'sensitive_token_present',
            L10NAPI.t('This config contains a sensitive token; avoid sharing screenshots or raw copies'),
        ))
        return True
    return False


def _detect_dangerous_changes(old_merged, new_merged):
    '''仅在相对当前磁盘状态发生危险变更时返回强警告清单。'''
    changes = []
    old_models = (old_merged or {}).get('models', {}) if isinstance(old_merged, dict) else {}
    new_models = (new_merged or {}).get('models', {}) if isinstance(new_merged, dict) else {}
    old_webui = old_models.get('OlivOS_webUI') if isinstance(old_models.get('OlivOS_webUI'), dict) else {}
    new_webui = new_models.get('OlivOS_webUI') if isinstance(new_models.get('OlivOS_webUI'), dict) else {}

    old_enable = old_webui.get('enable', True)
    new_enable = new_webui.get('enable', True)
    if old_enable is not False and new_enable is False:
        changes.append({
            'path': 'models.OlivOS_webUI.enable',
            'code': 'webui_disabled',
            'message': L10NAPI.t('Disabling OlivOS_webUI will make WebUI unreachable after restart'),
            'recovery_hint': 'python main.py --config-set models.OlivOS_webUI.enable=true',
        })

    old_server = dict(
        WEBUI_DEFAULT_SERVER,
        **(old_webui.get('server') if isinstance(old_webui.get('server'), dict) else {}),
    )
    new_server = dict(
        WEBUI_DEFAULT_SERVER,
        **(new_webui.get('server') if isinstance(new_webui.get('server'), dict) else {}),
    )
    if old_server.get('auth_path') != new_server.get('auth_path'):
        changes.append({
            'path': 'models.OlivOS_webUI.server.auth_path',
            'code': 'auth_path_changed',
            'message': L10NAPI.t(
                'Changing WebUI auth_path may trigger new password generation or fail without an interactive terminal'
            ),
            'recovery_hint': 'python main.py --config-reset models.OlivOS_webUI.server.auth_path',
        })
    if old_server.get('token_path') != new_server.get('token_path'):
        changes.append({
            'path': 'models.OlivOS_webUI.server.token_path',
            'code': 'token_path_changed',
            'message': L10NAPI.t('Changing WebUI token_path affects legacy token migration'),
            'recovery_hint': 'python main.py --config-reset models.OlivOS_webUI.server.token_path',
        })
    if old_server.get('static_path') != new_server.get('static_path'):
        changes.append({
            'path': 'models.OlivOS_webUI.server.static_path',
            'code': 'static_path_changed',
            'message': L10NAPI.t(
                'Changing WebUI static_path only affects packaged builds; source mode uses OlivOS/webUI/static'
            ),
            'recovery_hint': 'python main.py --config-reset models.OlivOS_webUI.server.static_path',
        })
    return changes


def _validate_layer1_skeleton(patch_doc, errors):
    if 'system' in patch_doc and not isinstance(patch_doc['system'], dict):
        errors.append(_make_issue(
            'system',
            'invalid_type',
            L10NAPI.t('Field [{0}] must be a JSON object', 'system'),
        ))
    if 'models' in patch_doc:
        models = patch_doc['models']
        if not isinstance(models, dict):
            errors.append(_make_issue(
                'models',
                'invalid_type',
                L10NAPI.t('Field [{0}] must be a JSON object', 'models'),
            ))
        else:
            for model_name, model_val in models.items():
                if not isinstance(model_val, dict):
                    errors.append(_make_issue(
                        f'models.{model_name}',
                        'invalid_type',
                        L10NAPI.t('Field [{0}] must be a JSON object', f'models.{model_name}'),
                    ))
    if 'queue' in patch_doc:
        queues = patch_doc['queue']
        if not isinstance(queues, list) or not all(isinstance(item, str) and item for item in queues):
            errors.append(_make_issue(
                'queue',
                'invalid_queue',
                L10NAPI.t('Field [queue] must be a list of non-empty strings'),
            ))
    # 防止 system.init / event / type_event 含畸形元素触发下游崩溃。
    system = patch_doc.get('system')
    if isinstance(system, dict):
        if 'init' in system:
            init_list = system['init']
            if not isinstance(init_list, list) or not all(isinstance(item, str) and item for item in init_list):
                errors.append(_make_issue(
                    'system.init',
                    'invalid_type',
                    L10NAPI.t('Field [{0}] must be a list of non-empty strings', 'system.init'),
                ))
        for table_name in ('event', 'type_event'):
            if table_name not in system:
                continue
            table = system[table_name]
            if not isinstance(table, dict):
                errors.append(_make_issue(
                    f'system.{table_name}',
                    'invalid_type',
                    L10NAPI.t('Field [{0}] must be a JSON object', f'system.{table_name}'),
                ))
            else:
                for event_name, model_list in table.items():
                    if not isinstance(model_list, list) or not all(
                        isinstance(item, str) and item for item in model_list
                    ):
                        errors.append(_make_issue(
                            f'system.{table_name}.{event_name}',
                            'invalid_type',
                            L10NAPI.t(
                                'Field [{0}] must be a list of non-empty strings',
                                f'system.{table_name}.{event_name}',
                            ),
                        ))


def _validate_layer2_patch_merge(patch_doc, basic_conf, errors, warnings):
    basic_system = basic_conf.get('system', {}) if isinstance(basic_conf.get('system'), dict) else {}
    patch_system = patch_doc.get('system')
    if isinstance(patch_system, dict):
        for key, value in patch_system.items():
            if key not in PATCH_SYSTEM_KEYS:
                warnings.append(_make_issue(
                    f'system.{key}',
                    'unknown_system_key',
                    L10NAPI.t('Field [system.{0}] is ignored by startup patch merge', key),
                ))
                continue
            if key == 'save_timeout':
                continue
            if key == 'language':
                if not isinstance(value, str):
                    errors.append(_make_issue(
                        'system.language',
                        'type_mismatch',
                        L10NAPI.t('Field [{0}] must be a string', 'system.language'),
                    ))
                continue
            if key in basic_system and not _is_same_patch_type(basic_system[key], value):
                errors.append(_make_issue(
                    f'system.{key}',
                    'type_mismatch',
                    L10NAPI.t(
                        'Field [system.{0}] type does not match base config ({1} vs {2}) and would be skipped',
                        key,
                        type(basic_system[key]).__name__,
                        type(value).__name__,
                    ),
                ))

    if 'queue' in patch_doc and 'queue' in basic_conf:
        if not _is_same_patch_type(basic_conf['queue'], patch_doc['queue']):
            errors.append(_make_issue(
                'queue',
                'type_mismatch',
                L10NAPI.t('Field [queue] type does not match base config and would be skipped'),
            ))

    basic_models = basic_conf.get('models', {}) if isinstance(basic_conf.get('models'), dict) else {}
    patch_models = patch_doc.get('models')
    if not isinstance(patch_models, dict):
        return
    for model_name, patch_model in patch_models.items():
        if not isinstance(patch_model, dict):
            continue
        if model_name not in basic_models or not isinstance(basic_models.get(model_name), dict):
            warnings.append(_make_issue(
                f'models.{model_name}',
                'unknown_model',
                L10NAPI.t('Model [{0}] is not in base config and is ignored during startup merge', model_name),
            ))
            continue
        basic_model = basic_models[model_name]
        for field, value in patch_model.items():
            if field in basic_model and not _is_same_patch_type(basic_model[field], value):
                errors.append(_make_issue(
                    f'models.{model_name}.{field}',
                    'type_mismatch',
                    L10NAPI.t(
                        'Field [models.{0}.{1}] type does not match base config ({2} vs {3}) and would be skipped',
                        model_name,
                        field,
                        type(basic_model[field]).__name__,
                        type(value).__name__,
                    ),
                ))
        patch_server = patch_model.get('server')
        basic_server = basic_model.get('server')
        if isinstance(patch_server, dict) and isinstance(basic_server, dict):
            required_server = _REQUIRED_SERVER_SUBKEYS.get(model_name, ())
            for req_key in required_server:
                if req_key not in patch_server:
                    errors.append(_make_issue(
                        f'models.{model_name}.server.{req_key}',
                        'missing_required_subkey',
                        L10NAPI.t(
                            'Shallow merge replaces models.{0}.server; required key [{1}] is missing',
                            model_name,
                            req_key,
                        ),
                    ))
            reference = dict(WEBUI_DEFAULT_SERVER, **basic_server) if model_name == 'OlivOS_webUI' else basic_server
            missing_optional = [key for key in reference if key not in patch_server and key not in required_server]
            if missing_optional:
                warnings.append(_make_issue(
                    f'models.{model_name}.server',
                    'partial_subobject',
                    L10NAPI.t(
                        'Shallow merge replaces models.{0}.server; missing keys: {1}',
                        model_name,
                        ', '.join(missing_optional),
                    ),
                ))
        patch_data = patch_model.get('data')
        basic_data = basic_model.get('data')
        if isinstance(patch_data, dict) and isinstance(basic_data, dict):
            is_account_data = (
                basic_model.get('type') in _ACCOUNT_DATA_MODEL_TYPES
                or model_name in _ACCOUNT_DATA_MODEL_NAMES
            )
            required_data = ('path',) if is_account_data else ()
            for req_key in required_data:
                if req_key not in patch_data:
                    errors.append(_make_issue(
                        f'models.{model_name}.data.{req_key}',
                        'missing_required_subkey',
                        L10NAPI.t(
                            'Shallow merge replaces models.{0}.data; required key [{1}] is missing',
                            model_name,
                            req_key,
                        ),
                    ))
            missing_optional = [key for key in basic_data if key not in patch_data and key not in required_data]
            if missing_optional:
                warnings.append(_make_issue(
                    f'models.{model_name}.data',
                    'partial_subobject',
                    L10NAPI.t(
                        'Shallow merge replaces models.{0}.data; missing keys: {1}',
                        model_name,
                        ', '.join(missing_optional),
                    ),
                ))


def _validate_layer3_merged(merged, errors, warnings):
    try:
        bootConfigAPI.validate_boot_config(merged)
    except ValueError as error:
        errors.append(_make_issue('', 'boot_config_invalid', str(error)))
        return

    system = merged['system']
    models = merged['models']
    queues = merged['queue']
    queue_set = set(queues)

    if any(not item for item in queues):
        errors.append(_make_issue(
            'queue',
            'invalid_queue',
            L10NAPI.t('Field [queue] must be a list of non-empty strings'),
        ))

    name = system.get('name')
    if not isinstance(name, str) or not name.strip():
        errors.append(_make_issue(
            'system.name',
            'invalid_system_name',
            L10NAPI.t('Field [system.name] must be a non-empty string'),
        ))

    control_queue = system.get('control_queue')
    if not isinstance(control_queue, str) or not control_queue:
        errors.append(_make_issue(
            'system.control_queue',
            'missing_control_queue',
            L10NAPI.t('Field [system.control_queue] must be a non-empty string in queue'),
        ))
    elif control_queue not in queue_set:
        errors.append(_make_issue(
            'system.control_queue',
            'dangling_queue',
            L10NAPI.t('Queue [{0}] referenced by [system.control_queue] is not in queue', control_queue),
        ))

    interval = system.get('interval')
    if not _is_number(interval) or interval <= 0:
        errors.append(_make_issue(
            'system.interval',
            'invalid_interval',
            L10NAPI.t('Field [system.interval] must be a finite number greater than 0'),
        ))

    if 'proc_mode' in system:
        proc_mode = system['proc_mode']
        if not isinstance(proc_mode, str) or proc_mode not in VALID_PROC_MODES:
            errors.append(_make_issue(
                'system.proc_mode',
                'invalid_proc_mode',
                L10NAPI.t('Field [system.proc_mode] must be one of: {0}', ', '.join(VALID_PROC_MODES)),
            ))

    if 'save_timeout' in system:
        save_timeout = system['save_timeout']
        if not _is_number(save_timeout) or save_timeout <= 0:
            errors.append(_make_issue(
                'system.save_timeout',
                'invalid_save_timeout',
                L10NAPI.t('Field [system.save_timeout] must be a finite number greater than 0'),
            ))

    if 'language' in system:
        language = system['language']
        available = L10NAPI.available_languages()
        if not isinstance(language, str) or language not in available:
            errors.append(_make_issue(
                'system.language',
                'invalid_language',
                L10NAPI.t('Field [system.language] must be one of: {0}', ', '.join(available)),
            ))

    # system.init 允许重复模型（如 OlivOS_account_config 故意出现两次），此处去重校验避免重复报错。
    seen_init = set()
    for model_name in system.get('init', []):
        if model_name in seen_init:
            continue
        seen_init.add(model_name)
        model_conf = models.get(model_name)
        if not isinstance(model_conf, dict) or not model_conf.get('enable'):
            continue
        model_type = model_conf.get('type')
        spec = MODEL_REQUIREMENTS.get(model_type)
        if spec is None:
            warnings.append(_make_issue(
                f'models.{model_name}.type',
                'unknown_model_type',
                L10NAPI.t('Model [{0}] has unknown type [{1}]; strict checks skipped', model_name, str(model_type)),
            ))
            continue

        for req_key in spec['required']:
            if req_key not in model_conf:
                errors.append(_make_issue(
                    f'models.{model_name}.{req_key}',
                    'missing_required_field',
                    L10NAPI.t('Enabled model [{0}] is missing required field [{1}]', model_name, req_key),
                ))

        if 'logger_proc' in spec['required'] and 'logger_proc' in model_conf:
            logger_proc = model_conf['logger_proc']
            if not isinstance(logger_proc, str) or logger_proc not in models:
                errors.append(_make_issue(
                    f'models.{model_name}.logger_proc',
                    'dangling_logger_proc',
                    L10NAPI.t(
                        'Model [{0}] logger_proc [{1}] does not exist in models',
                        model_name,
                        str(logger_proc),
                    ),
                ))

        if spec['interval']:
            if 'interval' in model_conf and (not _is_number(model_conf['interval']) or model_conf['interval'] < 0):
                errors.append(_make_issue(
                    f'models.{model_name}.interval',
                    'invalid_interval',
                    L10NAPI.t('Field [models.{0}.interval] must be a finite number >= 0', model_name),
                ))
            if 'dead_interval' in model_conf and (
                not _is_number(model_conf['dead_interval']) or model_conf['dead_interval'] <= 0
            ):
                errors.append(_make_issue(
                    f'models.{model_name}.dead_interval',
                    'invalid_interval',
                    L10NAPI.t('Field [models.{0}.dead_interval] must be a finite number > 0', model_name),
                ))

        if spec['dynamic_rx'] and 'rx_queue' in model_conf:
            rx_queue = model_conf['rx_queue']
            if not isinstance(rx_queue, str) or not rx_queue:
                errors.append(_make_issue(
                    f'models.{model_name}.rx_queue',
                    'invalid_queue_ref',
                    L10NAPI.t('Field [models.{0}.rx_queue] must be a non-empty string', model_name),
                ))

        for queue_field in spec['static_queues']:
            if queue_field not in model_conf:
                continue
            ref = model_conf[queue_field]
            if queue_field == 'tx_queue' and spec.get('tx_queue_list'):
                if not isinstance(ref, list) or not all(isinstance(item, str) and item for item in ref):
                    errors.append(_make_issue(
                        f'models.{model_name}.tx_queue',
                        'invalid_queue_ref',
                        L10NAPI.t(
                            'Field [models.{0}.tx_queue] must be a list of non-empty strings',
                            model_name,
                        ),
                    ))
                    continue
                for item in ref:
                    if item not in queue_set:
                        errors.append(_make_issue(
                            f'models.{model_name}.tx_queue',
                            'dangling_queue',
                            L10NAPI.t(
                                'Queue [{0}] referenced by [models.{1}.tx_queue] is not in queue',
                                item,
                                model_name,
                            ),
                        ))
            else:
                if not isinstance(ref, str) or not ref:
                    errors.append(_make_issue(
                        f'models.{model_name}.{queue_field}',
                        'invalid_queue_ref',
                        L10NAPI.t('Field [models.{0}.{1}] must be a non-empty string', model_name, queue_field),
                    ))
                elif ref not in queue_set:
                    errors.append(_make_issue(
                        f'models.{model_name}.{queue_field}',
                        'dangling_queue',
                        L10NAPI.t(
                            'Queue [{0}] referenced by [models.{1}.{2}] is not in queue',
                            ref,
                            model_name,
                            queue_field,
                        ),
                    ))

        if spec.get('server_dict') and 'server' in model_conf:
            if not isinstance(model_conf['server'], dict):
                errors.append(_make_issue(
                    f'models.{model_name}.server',
                    'invalid_type',
                    L10NAPI.t('Field [{0}] must be a JSON object', f'models.{model_name}.server'),
                ))
            else:
                for subkey in spec.get('server_required', ()):
                    if subkey not in model_conf['server']:
                        errors.append(_make_issue(
                            f'models.{model_name}.server.{subkey}',
                            'missing_required_subkey',
                            L10NAPI.t(
                                'Enabled model [{0}] is missing required field [server.{1}]',
                                model_name,
                                subkey,
                            ),
                        ))

        if spec.get('data_required') and 'data' in model_conf:
            if not isinstance(model_conf['data'], dict):
                errors.append(_make_issue(
                    f'models.{model_name}.data',
                    'invalid_type',
                    L10NAPI.t('Field [{0}] must be a JSON object', f'models.{model_name}.data'),
                ))
            else:
                for subkey in spec['data_required']:
                    val = model_conf['data'].get(subkey)
                    if not isinstance(val, str) or not val:
                        errors.append(_make_issue(
                            f'models.{model_name}.data.{subkey}',
                            'missing_required_subkey',
                            L10NAPI.t(
                                'Enabled model [{0}] is missing required field [data.{1}]',
                                model_name,
                                subkey,
                            ),
                        ))

        if spec.get('require_account_config_path'):
            acc_model = models.get('OlivOS_account_config')
            acc_data = acc_model.get('data') if isinstance(acc_model, dict) else None
            acc_path = acc_data.get('path') if isinstance(acc_data, dict) else None
            if not isinstance(acc_path, str) or not acc_path:
                errors.append(_make_issue(
                    'models.OlivOS_account_config.data.path',
                    'missing_account_config_path',
                    L10NAPI.t('Enabled WebUI requires models.OlivOS_account_config.data.path to be a non-empty string'),
                ))

        if spec.get('check_target_proc') and 'target_proc' in model_conf:
            target_proc = model_conf['target_proc']
            if not isinstance(target_proc, str) or target_proc not in models:
                errors.append(_make_issue(
                    f'models.{model_name}.target_proc',
                    'dangling_target_proc',
                    L10NAPI.t(
                        'Model [{0}] target_proc [{1}] does not exist in models',
                        model_name,
                        str(target_proc),
                    ),
                ))


def _check_listener_conflict(listeners, warnings):
    for idx in range(len(listeners)):
        name_a, host_a, port_a = listeners[idx]
        if port_a == 0:
            continue
        for jdx in range(idx + 1, len(listeners)):
            name_b, host_b, port_b = listeners[jdx]
            if port_b == 0 or port_a != port_b:
                continue
            ha = host_a.lower()
            hb = host_b.lower()
            if ha == hb or ha in ('0.0.0.0', '::') or hb in ('0.0.0.0', '::'):
                warnings.append(_make_issue(
                    f'models.{name_b}.server.port',
                    'port_conflict',
                    L10NAPI.t(
                        'Listener [{0}] ({1}:{2}) may conflict with [{3}] ({4}:{5})',
                        name_a,
                        host_a,
                        port_a,
                        name_b,
                        host_b,
                        port_b,
                    ),
                ))


def _validate_layer4_semantics(merged, errors, warnings, root_path=None):
    models = merged.get('models', {})
    init_set = set(merged.get('system', {}).get('init', []))
    active_listeners = []

    # OlivOS_webUI
    webui = models.get('OlivOS_webUI')
    if isinstance(webui, dict) and isinstance(webui.get('server'), dict):
        server = webui['server']
        host = server.get('host', WEBUI_DEFAULT_SERVER['host'])
        port = server.get('port', WEBUI_DEFAULT_SERVER['port'])
        if not _validate_host_string(host):
            errors.append(_make_issue(
                'models.OlivOS_webUI.server.host',
                'invalid_host',
                L10NAPI.t(
                    'Invalid listen host [{0}]; use an IPv4/IPv6 literal without brackets or a hostname',
                    str(host),
                ),
            ))
        elif webui.get('enable') and 'OlivOS_webUI' in init_set and not is_loopback_host(host):
            warnings.append(_make_issue(
                'models.OlivOS_webUI.server.host',
                'non_loopback_host',
                L10NAPI.t(
                    'WebUI listens on a non-loopback address using plaintext HTTP; '
                    'check firewall rules and avoid exposing it directly on the public internet'
                ),
            ))
        if type(port) is not int or not 0 <= port <= 65535:
            errors.append(_make_issue(
                'models.OlivOS_webUI.server.port',
                'invalid_port',
                L10NAPI.t(
                    'Field [{0}] must be an integer between {1} and {2}',
                    'models.OlivOS_webUI.server.port',
                    0,
                    65535,
                ),
            ))
        elif webui.get('enable') and 'OlivOS_webUI' in init_set and _validate_host_string(host):
            active_listeners.append(('OlivOS_webUI', host, port))
        if 'buffer_limit' in server:
            buffer_limit = server['buffer_limit']
            if type(buffer_limit) is not int or not 8 <= buffer_limit <= 4096:
                errors.append(_make_issue(
                    'models.OlivOS_webUI.server.buffer_limit',
                    'invalid_range',
                    L10NAPI.t(
                        'Field [{0}] must be an integer between {1} and {2}',
                        'models.OlivOS_webUI.server.buffer_limit',
                        8,
                        4096,
                    ),
                ))
        if 'plugin_page_cache' in server:
            cache_limit = server['plugin_page_cache']
            if type(cache_limit) is not int or not 1 <= cache_limit <= 20:
                errors.append(_make_issue(
                    'models.OlivOS_webUI.server.plugin_page_cache',
                    'invalid_range',
                    L10NAPI.t(
                        'Field [{0}] must be an integer between {1} and {2}',
                        'models.OlivOS_webUI.server.plugin_page_cache',
                        1,
                        20,
                    ),
                ))
        for path_key in _DANGEROUS_WEBUI_SERVER_KEYS:
            if path_key not in server:
                continue
            path_val = server[path_key]
            if not isinstance(path_val, str) or not path_val.strip():
                errors.append(_make_issue(
                    f'models.OlivOS_webUI.server.{path_key}',
                    'invalid_path',
                    L10NAPI.t(
                        'Field [{0}] must be a non-empty string',
                        f'models.OlivOS_webUI.server.{path_key}',
                    ),
                ))
        auth_val = server.get('auth_path', WEBUI_DEFAULT_SERVER['auth_path'])
        token_val = server.get('token_path', WEBUI_DEFAULT_SERVER['token_path'])
        if (
            isinstance(auth_val, str) and auth_val.strip()
            and isinstance(token_val, str) and token_val.strip()
        ):
            try:
                auth_resolved = resolve_path(auth_val, root_path).resolve()
                token_resolved = resolve_path(token_val, root_path).resolve()
            except (OSError, ValueError):
                auth_resolved = None
                token_resolved = None
            if auth_resolved is not None and auth_resolved == token_resolved:
                errors.append(_make_issue(
                    'models.OlivOS_webUI.server.token_path',
                    'same_auth_and_token_path',
                    L10NAPI.t(
                        'The new WebUI auth file and the legacy token file must not use the same path'
                    ),
                ))

    # OlivOS_flask_post_rx
    flask_post = models.get('OlivOS_flask_post_rx')
    if isinstance(flask_post, dict) and isinstance(flask_post.get('server'), dict):
        server = flask_post['server']
        host = server.get('host')
        port = server.get('port')
        host_ok = _validate_host_string(host)
        if 'host' in server and not host_ok:
            errors.append(_make_issue(
                'models.OlivOS_flask_post_rx.server.host',
                'invalid_host',
                L10NAPI.t(
                    'Invalid listen host [{0}]; use an IPv4/IPv6 literal without brackets or a hostname',
                    str(host),
                ),
            ))
        if 'port' in server and (type(port) is not int or not 1 <= port <= 65535):
            errors.append(_make_issue(
                'models.OlivOS_flask_post_rx.server.port',
                'invalid_port',
                L10NAPI.t(
                    'Field [{0}] must be an integer between {1} and {2}',
                    'models.OlivOS_flask_post_rx.server.port',
                    1,
                    65535,
                ),
            ))
        elif (
            flask_post.get('enable')
            and 'OlivOS_flask_post_rx' in init_set
            and host_ok
            and type(port) is int
        ):
            active_listeners.append(('OlivOS_flask_post_rx', host, port))

    # OlivOS_qqGuildv2_webhook
    webhook = models.get('OlivOS_qqGuildv2_webhook')
    if isinstance(webhook, dict) and isinstance(webhook.get('server'), dict):
        server = webhook['server']
        host = server.get('host')
        port = server.get('port')
        xpath = server.get('xpath')
        host_ok = _validate_host_string(host)
        if 'host' in server and not host_ok:
            errors.append(_make_issue(
                'models.OlivOS_qqGuildv2_webhook.server.host',
                'invalid_host',
                L10NAPI.t(
                    'Invalid listen host [{0}]; use an IPv4/IPv6 literal without brackets or a hostname',
                    str(host),
                ),
            ))
        if 'port' in server and (type(port) is not int or not 1 <= port <= 65535):
            errors.append(_make_issue(
                'models.OlivOS_qqGuildv2_webhook.server.port',
                'invalid_port',
                L10NAPI.t(
                    'Field [{0}] must be an integer between {1} and {2}',
                    'models.OlivOS_qqGuildv2_webhook.server.port',
                    1,
                    65535,
                ),
            ))
        elif (
            webhook.get('enable')
            and 'OlivOS_qqGuildv2_webhook' in init_set
            and host_ok
            and type(port) is int
        ):
            active_listeners.append(('OlivOS_qqGuildv2_webhook', host, port))
        if 'xpath' in server:
            if (
                not isinstance(xpath, str)
                or not xpath.startswith('/')
                or any(ch.isspace() or ch in ('?', '#') for ch in xpath)
            ):
                errors.append(_make_issue(
                    'models.OlivOS_qqGuildv2_webhook.server.xpath',
                    'invalid_xpath',
                    L10NAPI.t('Field [xpath] must start with "/" and contain no whitespace, "?" or "#"'),
                ))
        for ssl_key in ('certdir', 'cert', 'key'):
            if ssl_key not in server:
                continue
            ssl_val = server[ssl_key]
            if ssl_val is not None and not isinstance(ssl_val, str):
                errors.append(_make_issue(
                    f'models.OlivOS_qqGuildv2_webhook.server.{ssl_key}',
                    'invalid_type',
                    L10NAPI.t(
                        'Field [{0}] must be a string or null',
                        f'models.OlivOS_qqGuildv2_webhook.server.{ssl_key}',
                    ),
                ))
        cert = server.get('cert')
        key = server.get('key')
        default_webhook_server = bootDataAPI._DEFAULT_CONF_SNAPSHOT['models']['OlivOS_qqGuildv2_webhook']['server']
        # 仅当用户显式填写了非默认证书路径且文件不存在时告警，避免全新安装零配置产生噪音。
        if (
            isinstance(cert, str)
            and cert.strip()
            and cert.strip() != default_webhook_server['cert']
            and not resolve_path(cert.strip(), root_path).is_file()
        ):
            warnings.append(_make_issue(
                'models.OlivOS_qqGuildv2_webhook.server.cert',
                'ssl_file_missing',
                L10NAPI.t('Webhook SSL cert file [{0}] does not exist; HTTP fallback will be used', cert.strip()),
            ))
        if (
            isinstance(key, str)
            and key.strip()
            and key.strip() != default_webhook_server['key']
            and not resolve_path(key.strip(), root_path).is_file()
        ):
            warnings.append(_make_issue(
                'models.OlivOS_qqGuildv2_webhook.server.key',
                'ssl_file_missing',
                L10NAPI.t('Webhook SSL key file [{0}] does not exist; HTTP fallback will be used', key.strip()),
            ))

    _check_listener_conflict(active_listeners, warnings)

    # OlivOS_plugin
    plugin = models.get('OlivOS_plugin')
    if isinstance(plugin, dict):
        if 'enable_auto_restart' in plugin and type(plugin['enable_auto_restart']) is not bool:
            errors.append(_make_issue(
                'models.OlivOS_plugin.enable_auto_restart',
                'invalid_type',
                L10NAPI.t('Field [{0}] must be a boolean', 'models.OlivOS_plugin.enable_auto_restart'),
            ))
        if 'debug' in plugin and type(plugin['debug']) is not bool:
            errors.append(_make_issue(
                'models.OlivOS_plugin.debug',
                'invalid_type',
                L10NAPI.t('Field [{0}] must be a boolean', 'models.OlivOS_plugin.debug'),
            ))
        if 'restart_gate' in plugin:
            gate = plugin['restart_gate']
            if type(gate) is not int or gate < 0:
                errors.append(_make_issue(
                    'models.OlivOS_plugin.restart_gate',
                    'invalid_range',
                    L10NAPI.t('Field [models.OlivOS_plugin.restart_gate] must be a non-negative integer'),
                ))
        if 'restart_at' in plugin:
            restart_at = plugin['restart_at']
            if not isinstance(restart_at, list) or not all(
                isinstance(item, str) and _RESTART_AT_RE.match(item) for item in restart_at
            ):
                errors.append(_make_issue(
                    'models.OlivOS_plugin.restart_at',
                    'invalid_restart_at',
                    L10NAPI.t('Field [models.OlivOS_plugin.restart_at] must contain 24-hour HH:MM strings'),
                ))
        if 'restart_interval_minutes' in plugin:
            minutes = plugin['restart_interval_minutes']
            if not _is_number(minutes) or (minutes != 0 and minutes < 6):
                errors.append(_make_issue(
                    'models.OlivOS_plugin.restart_interval_minutes',
                    'invalid_restart_interval',
                    L10NAPI.t('Field [models.OlivOS_plugin.restart_interval_minutes] must be 0 or at least 6'),
                ))
        if 'treading_mode' in plugin and plugin['treading_mode'] not in VALID_PLUGIN_TREADING_MODES:
            errors.append(_make_issue(
                'models.OlivOS_plugin.treading_mode',
                'invalid_treading_mode',
                L10NAPI.t('Field [models.OlivOS_plugin.treading_mode] must be "full" or "none"'),
            ))

    # OlivOS_logger
    logger = models.get('OlivOS_logger')
    if isinstance(logger, dict):
        if 'fliter' in logger:
            fliter = logger['fliter']
            if not isinstance(fliter, list) or not all(
                type(item) is int and item in VALID_LOGGER_LEVELS for item in fliter
            ):
                errors.append(_make_issue(
                    'models.OlivOS_logger.fliter',
                    'invalid_logger_filter',
                    L10NAPI.t('Field [models.OlivOS_logger.fliter] must be a list of integers from -1 to 5'),
                ))
        if 'mode' in logger:
            mode = logger['mode']
            if not isinstance(mode, list) or not all(
                isinstance(item, str) and item in VALID_LOGGER_MODES for item in mode
            ):
                errors.append(_make_issue(
                    'models.OlivOS_logger.mode',
                    'invalid_logger_mode',
                    L10NAPI.t(
                        'Field [models.OlivOS_logger.mode] must contain only: {0}',
                        ', '.join(VALID_LOGGER_MODES),
                    ),
                ))
            else:
                if not mode:
                    warnings.append(_make_issue(
                        'models.OlivOS_logger.mode',
                        'empty_logger_mode',
                        L10NAPI.t('Logger output mode list is empty; no logs will be emitted'),
                    ))
                elif 'web' not in mode:
                    warnings.append(_make_issue(
                        'models.OlivOS_logger.mode',
                        'logger_web_disabled',
                        L10NAPI.t('Logger mode does not include "web"; WebUI logs will stop updating'),
                    ))


def _merge_config_copy(basic_conf, patch_doc):
    merged = copy.deepcopy(basic_conf)
    bootConfigAPI.get_patch_config(merged, patch_doc)
    bootConfigAPI.ensure_statistics_model(merged)
    return merged


def validate_patch_document(
    raw_text_or_dict,
    *,
    basic_conf=None,
    current_merged=None,
    source='webui',
    root_path=None,
):
    '''执行四层校验并返回结构化结果（不修改入参，不落盘）。'''
    del source  # 保留参数签名，兼容 WebUI / CLI 调用。
    base = copy.deepcopy(basic_conf) if basic_conf is not None else _get_default_snapshot()
    errors = []
    warnings = []
    dangerous_changes = []
    patch_doc = None
    merged_config = None
    has_sensitive_fields = False

    if isinstance(raw_text_or_dict, str):
        try:
            patch_doc = load_strict_json_text(raw_text_or_dict)
        except json.JSONDecodeError as error:
            message = L10NAPI.t('Invalid JSON syntax at line {0}, column {1}: {2}',
                                error.lineno, error.colno, error.msg)
            errors.append(_make_issue('', 'invalid_json', message, error.lineno, error.colno))
        except _DuplicateKeyError as error:
            message = L10NAPI.t('Duplicate JSON key [{0}] is not allowed', error.key)
            errors.append(_make_issue(error.key, 'duplicate_key', message))
        except ValueError as error:
            errors.append(_make_issue('', 'invalid_json', str(error)))
    elif isinstance(raw_text_or_dict, dict):
        patch_doc = copy.deepcopy(raw_text_or_dict)
    else:
        errors.append(_make_issue('', 'invalid_root', L10NAPI.t('Config root must be a JSON object')))

    if errors:
        return {
            'ok': False,
            'errors': errors,
            'warnings': warnings,
            'dangerous_changes': dangerous_changes,
            'has_sensitive_fields': has_sensitive_fields,
            'patch_document': None,
            'merged_config': None,
        }

    if not isinstance(patch_doc, dict):
        errors.append(_make_issue('', 'invalid_root', L10NAPI.t('Config root must be a JSON object')))
        return {
            'ok': False,
            'errors': errors,
            'warnings': warnings,
            'dangerous_changes': dangerous_changes,
            'has_sensitive_fields': has_sensitive_fields,
            'patch_document': None,
            'merged_config': None,
        }

    # 第 1 层：骨架检查
    _validate_layer1_skeleton(patch_doc, errors)
    # 敏感字段检测（原样保留，仅警告）
    has_sensitive_fields = _check_sensitive_fields(patch_doc, warnings)
    # 第 2 层：补丁合并规律检查
    if not errors:
        _validate_layer2_patch_merge(patch_doc, base, errors, warnings)
    # 第 3 层：模拟启动合并与严格骨架/引用检查
    if not errors:
        merged_config = _merge_config_copy(base, patch_doc)
        _validate_layer3_merged(merged_config, errors, warnings)
    # 第 4 层：业务字段语义与危险变更检查
    if not errors and merged_config is not None:
        _validate_layer4_semantics(merged_config, errors, warnings, root_path=root_path)
        baseline = current_merged if current_merged is not None else _merge_config_copy(base, DEFAULT_PATCH_DOCUMENT)
        dangerous_changes = _detect_dangerous_changes(baseline, merged_config)

    return {
        'ok': len(errors) == 0,
        'errors': errors,
        'warnings': warnings,
        'dangerous_changes': dangerous_changes,
        'has_sensitive_fields': has_sensitive_fields,
        'patch_document': patch_doc,
        'merged_config': merged_config,
    }


def fill_partial_subobjects(patch_document, basic_conf=None):
    '''补全浅合并子对象（models.*.server / data）中缺失的键，保留用户已有值与未知键。'''
    if not isinstance(patch_document, dict):
        return None, False
    base = copy.deepcopy(basic_conf) if basic_conf is not None else _get_default_snapshot()
    filled = copy.deepcopy(patch_document)
    changed = False
    basic_models = base.get('models', {}) if isinstance(base.get('models'), dict) else {}
    patch_models = filled.get('models')
    if not isinstance(patch_models, dict):
        return filled, False
    for model_name, patch_model in patch_models.items():
        if not isinstance(patch_model, dict) or not isinstance(basic_models.get(model_name), dict):
            continue
        basic_model = basic_models[model_name]
        for subkey in ('server', 'data'):
            patch_sub = patch_model.get(subkey)
            basic_sub = basic_model.get(subkey)
            if not isinstance(patch_sub, dict) or not isinstance(basic_sub, dict):
                continue
            reference = (
                dict(WEBUI_DEFAULT_SERVER, **basic_sub)
                if subkey == 'server' and model_name == 'OlivOS_webUI'
                else basic_sub
            )
            for key, default_val in reference.items():
                if key not in patch_sub:
                    patch_sub[key] = copy.deepcopy(default_val)
                    changed = True
    return filled, changed


def build_changes_summary(old_doc, new_doc):
    '''计算两个配置对象之间的结构化字段差异（仅返回变化项）。'''
    diffs = []

    def walk(old_val, new_val, prefix):
        if isinstance(old_val, dict) and isinstance(new_val, dict):
            keys = list(dict.fromkeys(list(old_val.keys()) + list(new_val.keys())))
            for key in keys:
                path = f'{prefix}.{key}' if prefix else str(key)
                if key not in old_val:
                    diffs.append({'path': path, 'action': 'add', 'old': None, 'new': copy.deepcopy(new_val[key])})
                elif key not in new_val:
                    diffs.append({'path': path, 'action': 'remove', 'old': copy.deepcopy(old_val[key]), 'new': None})
                else:
                    walk(old_val[key], new_val[key], path)
        elif type(old_val) is not type(new_val) or old_val != new_val:
            diffs.append({
                'path': prefix,
                'action': 'modify',
                'old': copy.deepcopy(old_val),
                'new': copy.deepcopy(new_val),
            })

    walk(old_doc if isinstance(old_doc, dict) else {}, new_doc if isinstance(new_doc, dict) else {}, '')
    return diffs


def resolve_env_override(key):
    '''检测某配置项当前是否被环境变量覆盖。'''
    if key == 'webui.host':
        value = os.environ.get('OLIVOS_WEBUI_HOST')
        if isinstance(value, str) and value.strip():
            return 'OLIVOS_WEBUI_HOST'
    elif key == 'webui.port':
        raw = os.environ.get('OLIVOS_WEBUI_PORT')
        if raw is not None:
            try:
                port = int(raw)
            except (TypeError, ValueError):
                port = None
            if port is not None and 0 <= port <= 65535:
                return 'OLIVOS_WEBUI_PORT'
    elif key == 'system.language':
        raw = os.environ.get(L10NAPI.LANGUAGE_ENV)
        if raw in L10NAPI.available_languages():
            return L10NAPI.LANGUAGE_ENV
    return None


def _build_items_map(
    patch_doc,
    merged_conf,
    basic_conf,
    runtime_webui=None,
    runtime_boot_config=None,
    runtime_webui_configured_port=None,
    basic_exists=False,
    runtime_startup_boot_config=None,
):
    items = {}
    has_cfg_post_auto, cfg_post_auto_raw = _get_nested(
        merged_conf, ('models', 'OlivOS_flask_post_rx', 'server', 'auto'),
    )
    cfg_post_auto = bool(cfg_post_auto_raw) if has_cfg_post_auto else True
    startup_ref = runtime_startup_boot_config if runtime_startup_boot_config is not None else runtime_boot_config
    has_start_post_auto, start_post_auto_raw = (
        _get_nested(startup_ref, ('models', 'OlivOS_flask_post_rx', 'server', 'auto'))
        if startup_ref is not None
        else (False, True)
    )
    start_post_auto = bool(start_post_auto_raw) if has_start_post_auto else True

    for entry in SETTINGS_SCHEMA:
        key = entry['key']
        path = entry['path']
        has_persisted, persisted_val = _get_nested(patch_doc, path) if isinstance(patch_doc, dict) else (False, None)
        has_configured, configured_val = (
            _get_nested(merged_conf, path) if isinstance(merged_conf, dict) else (False, None)
        )
        if not has_configured:
            configured_val = copy.deepcopy(entry['default'])
        has_basic, basic_val = _get_nested(basic_conf, path)
        base_val = copy.deepcopy(basic_val) if has_basic else copy.deepcopy(entry['default'])
        base_is_custom = bool(
            basic_exists
            and has_basic
            and (type(base_val) is not type(entry['default']) or base_val != entry['default'])
        )
        overridden_by = resolve_env_override(key)
        if runtime_webui is not None and key.startswith('webui.'):
            field = path[-1]
            effective_val = copy.deepcopy(runtime_webui.get(field, configured_val))
        elif runtime_boot_config is not None:
            has_eff, eff_val = _get_nested(runtime_boot_config, path)
            if has_eff:
                effective_val = copy.deepcopy(eff_val)
            else:
                effective_val = copy.deepcopy(entry['default'])
        else:
            effective_val = copy.deepcopy(configured_val)
        compare_val = effective_val
        auto_managed = False
        if (
            key == 'webui.port'
            and runtime_webui is not None
            and runtime_webui_configured_port is not None
        ):
            compare_val = runtime_webui_configured_port
        elif key in ('onebot_post.host', 'onebot_post.port'):
            auto_managed = bool(cfg_post_auto is True and (startup_ref is None or start_post_auto is True))
            if runtime_startup_boot_config is not None and cfg_post_auto == start_post_auto:
                has_start_val, start_val = _get_nested(runtime_startup_boot_config, path)
                compare_val = copy.deepcopy(start_val) if has_start_val else copy.deepcopy(entry['default'])
        pending_restart = (
            False
            if overridden_by is not None
            else (type(configured_val) is not type(compare_val) or configured_val != compare_val)
        )
        items[key] = {
            'persisted': copy.deepcopy(persisted_val) if has_persisted else None,
            'configured': copy.deepcopy(configured_val),
            'effective': effective_val,
            'default': copy.deepcopy(entry['default']),
            'base': base_val,
            'base_is_custom': base_is_custom,
            'auto_managed': auto_managed,
            'overridden_by': overridden_by,
            'pending_restart': pending_restart,
        }
    return items


def read_settings_state(
    basic_conf_path=DEFAULT_BASIC_CONF_PATH,
    patch_conf_path=DEFAULT_PATCH_CONF_PATH,
    root_path=None,
    runtime_webui=None,
    runtime_boot_config=None,
    runtime_webui_configured_port=None,
    runtime_startup_boot_config=None,
):
    '''读取表单模式完整状态（供 WebUI GET /api/settings 与 CLI 复用）。'''
    basic_conf, basic_exists = load_basic_conf(basic_conf_path, root_path)
    patch_state = read_patch_state(patch_conf_path, root_path)
    patch_doc = patch_state['document']
    if patch_state['parse_error'] is not None:
        merged_conf = _merge_config_copy(basic_conf, DEFAULT_PATCH_DOCUMENT)
        warnings = []
        has_sensitive = False
    else:
        effective_patch = patch_doc if patch_doc is not None else DEFAULT_PATCH_DOCUMENT
        validation = validate_patch_document(
            effective_patch,
            basic_conf=basic_conf,
            current_merged=_merge_config_copy(basic_conf, effective_patch),
            root_path=root_path,
        )
        merged_conf = validation['merged_config'] or _merge_config_copy(basic_conf, effective_patch)
        warnings = validation['warnings']
        has_sensitive = validation['has_sensitive_fields']
    items = _build_items_map(
        patch_doc if patch_doc is not None else {},
        merged_conf,
        basic_conf,
        runtime_webui=runtime_webui,
        runtime_boot_config=runtime_boot_config,
        runtime_webui_configured_port=runtime_webui_configured_port,
        basic_exists=basic_exists,
        runtime_startup_boot_config=runtime_startup_boot_config,
    )
    return {
        'revision': patch_state['revision'],
        'error': patch_state['parse_error'],
        'patch_path': str(patch_state['path']),
        'basic_exists': basic_exists,
        'items': items,
        'schema': schema_payload(),
        'warnings': warnings,
        'has_sensitive_fields': has_sensitive,
        'network': detect_network_addresses(),
        'server_previews': build_server_previews(merged_conf, root_path=root_path),
        'merged_config': merged_conf,
        'basic_conf': basic_conf,
        'patch_document': patch_doc,
    }


def read_raw_state(
    basic_conf_path=DEFAULT_BASIC_CONF_PATH,
    patch_conf_path=DEFAULT_PATCH_CONF_PATH,
    root_path=None,
):
    '''读取 Raw JSON 状态（含损坏原文件的文本、SHA-256 revision 与校验结果）。'''
    basic_conf, _ = load_basic_conf(basic_conf_path, root_path)
    patch_state = read_patch_state(patch_conf_path, root_path)
    if patch_state['parse_error'] is not None:
        validation = {
            'ok': False,
            'errors': [patch_state['parse_issue']],
            'warnings': [],
            'dangerous_changes': [],
            'has_sensitive_fields': False,
            'patch_document': None,
            'merged_config': None,
        }
        has_sensitive = False
    else:
        source_doc = patch_state['document'] if patch_state['document'] is not None else DEFAULT_PATCH_DOCUMENT
        current_merged = _merge_config_copy(basic_conf, source_doc)
        validation = validate_patch_document(
            patch_state['text'],
            basic_conf=basic_conf,
            current_merged=current_merged,
            root_path=root_path,
        )
        has_sensitive = validation['has_sensitive_fields']
    return {
        'revision': patch_state['revision'],
        'exists': patch_state['exists'],
        'path': str(patch_state['path']),
        'parse_error': patch_state['parse_error'],
        'has_sensitive_fields': has_sensitive,
        'text': patch_state['text'],
        'validation': {
            'ok': validation['ok'],
            'errors': validation['errors'],
            'warnings': validation['warnings'],
            'dangerous_changes': validation['dangerous_changes'],
        },
    }


def validate_raw_text(
    text,
    basic_conf_path=DEFAULT_BASIC_CONF_PATH,
    patch_conf_path=DEFAULT_PATCH_CONF_PATH,
    root_path=None,
):
    '''仅校验 Raw JSON 文本（不落盘），并返回格式化、补全与差异预览。'''
    basic_conf, _ = load_basic_conf(basic_conf_path, root_path)
    patch_state = read_patch_state(patch_conf_path, root_path)
    current_doc = patch_state['document'] if isinstance(patch_state['document'], dict) else {}
    current_merged = (
        _merge_config_copy(basic_conf, current_doc)
        if patch_state['parse_error'] is None
        else _merge_config_copy(basic_conf, DEFAULT_PATCH_DOCUMENT)
    )
    validation = validate_patch_document(
        text,
        basic_conf=basic_conf,
        current_merged=current_merged,
        root_path=root_path,
    )
    patch_doc = validation['patch_document']
    formatted_text = (
        json.dumps(patch_doc, indent=4, ensure_ascii=False) + '\n'
        if isinstance(patch_doc, dict)
        else None
    )
    can_fill_partial = False
    filled_text = None
    changes_summary = []
    if isinstance(patch_doc, dict):
        filled_doc, can_fill_partial = fill_partial_subobjects(patch_doc, basic_conf)
        if can_fill_partial:
            filled_text = json.dumps(filled_doc, indent=4, ensure_ascii=False) + '\n'
        changes_summary = build_changes_summary(current_doc, patch_doc)
    return {
        'ok': validation['ok'],
        'errors': validation['errors'],
        'warnings': validation['warnings'],
        'dangerous_changes': validation['dangerous_changes'],
        'has_sensitive_fields': validation['has_sensitive_fields'],
        'formatted_text': formatted_text,
        'can_fill_partial': can_fill_partial,
        'filled_text': filled_text,
        'changes_summary': changes_summary,
    }


def resolve_setting_path(key_or_path):
    '''将 schema key 或点路径解析为 (path_tuple, schema_entry_or_None)。'''
    if not isinstance(key_or_path, str) or not key_or_path.strip():
        raise ValueError(L10NAPI.t('Setting key must be a non-empty string'))
    text = key_or_path.strip()
    if text in SCHEMA_BY_KEY:
        entry = SCHEMA_BY_KEY[text]
        return entry['path'], entry
    parts = tuple(text.split('.'))
    if not all(parts):
        raise ValueError(L10NAPI.t('Invalid setting path [{0}]', text))
    return parts, SCHEMA_BY_PATH.get(parts)


def _apply_form_mutations(base_doc, basic_conf, changes, resets):
    '''在副本上应用表单修改（完整子对象写入）与重置（删键并清理空容器）。'''
    doc = copy.deepcopy(base_doc)
    merged = _merge_config_copy(basic_conf, doc)
    reset_paths = []
    explicit_change_paths = {resolve_setting_path(key)[0] for key in (changes or {})}
    explicit_post_auto = ('models', 'OlivOS_flask_post_rx', 'server', 'auto') in explicit_change_paths

    for key, value in (changes or {}).items():
        path, _entry = resolve_setting_path(key)
        if path == ('system', 'language') and value is None:
            reset_paths.append(path)
            _delete_nested_and_prune(doc, path)
            continue
        if (
            len(path) == 4
            and path[0] == 'models'
            and path[2] in ('server', 'data')
            and isinstance(basic_conf.get('models', {}).get(path[1], {}).get(path[2]), dict)
        ):
            model_name, subkey, leaf = path[1], path[2], path[3]
            basic_sub = basic_conf['models'][model_name][subkey]
            merged_sub = merged.get('models', {}).get(model_name, {}).get(subkey, {})
            if subkey == 'server' and model_name == 'OlivOS_webUI':
                full_sub = dict(WEBUI_DEFAULT_SERVER, **copy.deepcopy(merged_sub))
            else:
                full_sub = copy.deepcopy(basic_sub)
                if isinstance(merged_sub, dict):
                    full_sub.update(copy.deepcopy(merged_sub))
            existing_patch_sub = (
                doc.get('models', {}).get(model_name, {}).get(subkey)
                if isinstance(doc.get('models', {}), dict)
                and isinstance(doc.get('models', {}).get(model_name), dict)
                else None
            )
            if isinstance(existing_patch_sub, dict):
                full_sub.update(copy.deepcopy(existing_patch_sub))
            full_sub[leaf] = copy.deepcopy(value)
            if (
                model_name == 'OlivOS_flask_post_rx'
                and subkey == 'server'
                and leaf in ('host', 'port')
                and not explicit_post_auto
            ):
                full_sub['auto'] = False
            _set_nested(doc, (path[0], model_name, subkey), full_sub)
        else:
            _set_nested(doc, path, value)

    for key in (resets or []):
        path, _entry = resolve_setting_path(key)
        reset_paths.append(path)
        _delete_nested_and_prune(doc, path)

    # 针对所有基础配置中为 dict 的浅合并子对象（server / data）：
    # 若仅剩与参考字典一致的键（且无额外未知键）则整块清理；
    # 否则从参考字典补回被删除键，避免留下残缺子对象。
    for path in reset_paths:
        if len(path) != 4 or path[0] != 'models' or path[2] not in ('server', 'data'):
            continue
        model_name, subkey, leaf = path[1], path[2], path[3]
        has_sub, patch_sub = _get_nested(doc, ('models', model_name, subkey))
        has_basic_sub, basic_sub = _get_nested(basic_conf, ('models', model_name, subkey))
        if not has_sub or not isinstance(patch_sub, dict) or not has_basic_sub or not isinstance(basic_sub, dict):
            continue
        reference = (
            dict(WEBUI_DEFAULT_SERVER, **basic_sub)
            if subkey == 'server' and model_name == 'OlivOS_webUI'
            else dict(basic_sub)
        )
        if (
            model_name == 'OlivOS_flask_post_rx'
            and subkey == 'server'
            and not explicit_post_auto
            and 'auto' in reference
            and all(
                k in reference and type(v) is type(reference[k]) and v == reference[k]
                for k, v in patch_sub.items()
                if k != 'auto'
            )
        ):
            patch_sub['auto'] = copy.deepcopy(reference['auto'])
        all_match_reference = all(
            k in reference and type(v) is type(reference[k]) and v == reference[k]
            for k, v in patch_sub.items()
        )
        if all_match_reference:
            _delete_nested_and_prune(doc, ('models', model_name, subkey))
        elif leaf not in patch_sub and leaf in reference:
            patch_sub[leaf] = copy.deepcopy(reference[leaf])

    return doc


def _atomic_write_bytes(target, data, prefix='.config-'):
    '''在同一目录原子写入字节并 fsync，异常时清理临时文件。'''
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            'wb',
            dir=str(target.parent),
            prefix=prefix,
            suffix='.tmp',
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
        tmp_path = None
    finally:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _write_atomic_with_rollback(patch_path, document, basic_conf, original_bytes, existed):
    '''原子写入、备份 .webui-backup、写后读盘自检，失败自动回滚。'''
    patch_path.parent.mkdir(parents=True, exist_ok=True)
    backup_path = patch_path.with_name(patch_path.name + '.webui-backup')
    if existed and original_bytes is not None and not patch_path.name.endswith('.webui-backup'):
        _atomic_write_bytes(backup_path, original_bytes, prefix='.config-backup-')

    serialized = (json.dumps(document, indent=4, ensure_ascii=False) + '\n').encode('utf-8')
    _atomic_write_bytes(patch_path, serialized, prefix='.config-')

    # 写后立即读盘重新合并 + 校验，失败自动回滚到写入前状态。
    try:
        saved_doc, _ = load_strict_json_bytes(patch_path.read_bytes())
        merged = copy.deepcopy(basic_conf)
        bootConfigAPI.get_patch_config(merged, saved_doc)
        bootConfigAPI.ensure_statistics_model(merged)
        bootConfigAPI.validate_boot_config(merged)
    except Exception as error:
        rollback_error = None
        try:
            if existed and original_bytes is not None:
                _atomic_write_bytes(patch_path, original_bytes, prefix='.config-rollback-')
            elif patch_path.exists():
                patch_path.unlink()
        except OSError as exc:
            rollback_error = exc
        if rollback_error is not None:
            raise SettingsRollbackError(
                L10NAPI.t(
                    'Post-write config verification failed ({0}) and automatic rollback failed ({1}); '
                    'restore manually from {2}',
                    str(error),
                    str(rollback_error),
                    str(backup_path),
                )
            ) from error
        raise SettingsRollbackError(
            L10NAPI.t('Post-write config verification failed and was rolled back: {0}', str(error))
        ) from error

    return hashlib.sha256(patch_path.read_bytes()).hexdigest()


def _extract_webui_state(merged_conf):
    models = merged_conf.get('models', {}) if isinstance(merged_conf, dict) else {}
    webui = models.get('OlivOS_webUI') if isinstance(models.get('OlivOS_webUI'), dict) else {}
    server = dict(
        WEBUI_DEFAULT_SERVER,
        **(webui.get('server') if isinstance(webui.get('server'), dict) else {}),
    )
    return bool(webui.get('enable', True)), server.get('host', '127.0.0.1'), server.get('port', 20480)


def save_form_changes(
    *,
    revision=None,
    changes=None,
    reset=None,
    basic_conf_path=DEFAULT_BASIC_CONF_PATH,
    patch_conf_path=DEFAULT_PATCH_CONF_PATH,
    root_path=None,
    confirm_gate=None,
):
    '''线程安全地保存表单修改与重置项。'''
    with _SETTINGS_LOCK:
        basic_conf, _ = load_basic_conf(basic_conf_path, root_path)
        patch_state = read_patch_state(patch_conf_path, root_path)
        patch_path = patch_state['path']
        if patch_state['parse_error'] is not None:
            raise SettingsCorruptError(L10NAPI.t(
                'Config file is corrupted; repair it in the Raw JSON editor before using the form'
            ))
        if revision is not None and revision != patch_state['revision']:
            raise SettingsConflictError(L10NAPI.t(
                'Config file was changed by another window or process; refresh and retry'
            ))

        original_bytes = patch_path.read_bytes() if patch_state['exists'] else None
        base_doc = patch_state['document'] if patch_state['document'] is not None else copy.deepcopy(
            DEFAULT_PATCH_DOCUMENT
        )
        current_merged = _merge_config_copy(basic_conf, base_doc)
        candidate = _apply_form_mutations(base_doc, basic_conf, changes or {}, reset or [])
        validation = validate_patch_document(
            candidate,
            basic_conf=basic_conf,
            current_merged=current_merged,
            root_path=root_path,
        )
        if not validation['ok']:
            raise SettingsValidationError(
                validation['errors'][0]['message'],
                validation,
            )
        if confirm_gate is not None:
            confirm_gate(current_merged, validation['merged_config'], validation)

        new_revision = _write_atomic_with_rollback(
            patch_path,
            candidate,
            basic_conf,
            original_bytes,
            patch_state['exists'],
        )
        return {
            'revision': new_revision,
            'document': candidate,
            'merged_config': validation['merged_config'],
            'warnings': validation['warnings'],
            'dangerous_changes': validation['dangerous_changes'],
            'has_sensitive_fields': validation['has_sensitive_fields'],
        }


def save_raw_text(
    *,
    text,
    revision=None,
    basic_conf_path=DEFAULT_BASIC_CONF_PATH,
    patch_conf_path=DEFAULT_PATCH_CONF_PATH,
    root_path=None,
    confirm_gate=None,
):
    '''线程安全地保存 Raw JSON（允许携带损坏原文件 SHA-256 进行修复）。'''
    if not isinstance(text, str):
        raise ValueError(L10NAPI.t('Raw JSON text must be a string'))
    with _SETTINGS_LOCK:
        basic_conf, _ = load_basic_conf(basic_conf_path, root_path)
        patch_state = read_patch_state(patch_conf_path, root_path)
        patch_path = patch_state['path']
        if revision is not None and revision != patch_state['revision']:
            raise SettingsConflictError(L10NAPI.t(
                'Config file was changed by another window or process; refresh and retry'
            ))

        original_bytes = patch_path.read_bytes() if patch_state['exists'] else None
        current_doc = patch_state['document'] if isinstance(patch_state['document'], dict) else DEFAULT_PATCH_DOCUMENT
        current_merged = (
            _merge_config_copy(basic_conf, current_doc)
            if patch_state['parse_error'] is None
            else _merge_config_copy(basic_conf, DEFAULT_PATCH_DOCUMENT)
        )
        validation = validate_patch_document(
            text,
            basic_conf=basic_conf,
            current_merged=current_merged,
            root_path=root_path,
        )
        if not validation['ok']:
            raise SettingsValidationError(
                validation['errors'][0]['message'],
                validation,
            )
        if confirm_gate is not None:
            confirm_gate(current_merged, validation['merged_config'], validation)

        new_revision = _write_atomic_with_rollback(
            patch_path,
            validation['patch_document'],
            basic_conf,
            original_bytes,
            patch_state['exists'],
        )
        return {
            'revision': new_revision,
            'document': validation['patch_document'],
            'merged_config': validation['merged_config'],
            'warnings': validation['warnings'],
            'dangerous_changes': validation['dangerous_changes'],
            'has_sensitive_fields': validation['has_sensitive_fields'],
        }


def compute_restart_redirect(
    *,
    viewer_host,
    viewer_port,
    viewer_scheme='http',
    proxied=False,
    old_host='127.0.0.1',
    new_host='127.0.0.1',
    effective_port=20480,
    configured_port=20480,
    runtime_configured_port=None,
    port_env_overridden=False,
    new_enable=True,
    network_addresses=None,
):
    '''按 §8.2 判定重启后浏览器恢复策略。'''
    if new_enable is False:
        return {
            'mode': 'disabled',
            'host': viewer_host,
            'port': effective_port,
            'recovery_hint': 'python main.py --config-set models.OlivOS_webUI.enable=true',
        }
    expected_runtime_port = effective_port if runtime_configured_port is None else runtime_configured_port
    port_changed = (not port_env_overridden) and configured_port != expected_runtime_port
    if not port_changed:
        payload = {
            'mode': 'same',
            'host': viewer_host,
            'port': effective_port,
        }
        if is_loopback_host(old_host) and not is_loopback_host(new_host):
            addrs = network_addresses if network_addresses is not None else detect_network_addresses()['addresses']
            payload['lan_urls'] = [f'http://{_format_url_host(addr)}:{effective_port}' for addr in addrs]
        return payload
    if configured_port == 0:
        return {
            'mode': 'auto_port',
            'host': viewer_host,
            'port': 0,
        }
    if proxied or (viewer_port is not None and viewer_port != effective_port):
        return {
            'mode': 'proxied',
            'host': viewer_host,
            'port': configured_port,
        }
    target_host = _format_url_host(viewer_host or new_host)
    return {
        'mode': 'redirect',
        'host': viewer_host or new_host,
        'port': configured_port,
        'url': f'{viewer_scheme}://{target_host}:{configured_port}',
    }


def parse_cli_value(key_or_path, raw_value, basic_conf=None):
    '''解析 CLI --config-set KEY=VALUE：字符串项接受裸字符串，其他类型严格 JSON 解析。'''
    path, entry = resolve_setting_path(key_or_path)
    if entry is not None:
        if entry['type'] == 'str':
            if entry['nullable'] and raw_value == 'null':
                return None
            return raw_value
        try:
            parsed = load_strict_json_text(raw_value)
        except ValueError as error:
            raise ValueError(L10NAPI.t('Invalid JSON value for [{0}]: {1}', key_or_path, str(error))) from error
        if parsed is None and entry['nullable']:
            return None
        if entry['type'] == 'bool' and type(parsed) is not bool:
            raise ValueError(L10NAPI.t('Field [{0}] must be a boolean', key_or_path))
        if entry['type'] == 'int' and type(parsed) is not int:
            raise ValueError(L10NAPI.t('Field [{0}] must be an integer', key_or_path))
        if entry['type'] == 'number' and not _is_number(parsed):
            raise ValueError(L10NAPI.t('Field [{0}] must be a finite number', key_or_path))
        if entry['type'] == 'str_list' and (
            not isinstance(parsed, list) or not all(isinstance(item, str) for item in parsed)
        ):
            raise ValueError(L10NAPI.t('Field [{0}] must be a list of strings', key_or_path))
        if entry['type'] == 'int_list' and (
            not isinstance(parsed, list) or not all(type(item) is int for item in parsed)
        ):
            raise ValueError(L10NAPI.t('Field [{0}] must be a list of integers', key_or_path))
        return parsed

    base = basic_conf if basic_conf is not None else _get_default_snapshot()
    found, basic_val = _get_nested(base, path)
    if found and isinstance(basic_val, str):
        return raw_value
    try:
        return load_strict_json_text(raw_value)
    except ValueError as error:
        raise ValueError(L10NAPI.t('Invalid JSON value for [{0}]: {1}', key_or_path, str(error))) from error
