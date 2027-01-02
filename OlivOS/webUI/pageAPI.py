# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/webUI/pageAPI.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   None
'''

# 账号、日志、终端与插件页面；业务写入统一交给 Control 主循环。

import copy
import hashlib
import json
import os
import queue
import re
import secrets
import subprocess
import sys
import tempfile
import time
from collections import deque
from pathlib import Path
from urllib.parse import urlsplit

from flask import abort, g, jsonify, request, send_file, send_from_directory

import OlivOS
import olivos_booter

from . import pluginFileAPI, pluginMarketAPI, resourceAPI, settingsAPI, themeAPI, themeBundleAPI, tkBridgeAPI

MASK = '********'
# WebUI 前端与 PWA manifest 支持的语言（文案统一来自 L10NDataAPI）。
WEBUI_LANGUAGES = ('zh-CN', 'en-US')
# 轮询与上报类协议没有长连接，超过该时间未收到活动即视为离线。
ACTIVITY_ONLINE_WINDOW = 180
SECRET_KEY = re.compile(r'password|token|secret|(?:^|_)key$|cookie|authorization', re.I)
ENTRY_FIELDS = {
    'edit_root_Entry_ID': 'id', 'edit_root_Entry_Password': 'password',
    'edit_root_Entry_Server_host': 'server.host', 'edit_root_Entry_Server_port': 'server.port',
    'edit_root_Entry_Server_access_token': 'server.access_token',
}


# 插件页 iframe 的沙箱能力，一次配齐「常规浏览器能做的事」，避免缺一个补一个。
# 刻意不含两个 token：
#   allow-same-origin —— 插件页与宿主 WebUI 同源，给了它就能读宿主的 token、
#     localStorage 与 DOM，沙箱会彻底失效；
#   allow-top-navigation —— 会把宿主 WebUI 整页导航走。
# 注意：iframe 的 sandbox 属性（webUI/static/app.js 的 pluginSandbox）必须使用同一份
# 列表 —— CSP 头的 sandbox 指令与 iframe 属性是两套独立机制，浏览器取更严格的那个。
# 只列两套机制都合法的 token。注意不要加 allow-downloads-without-user-activation：
# `allow-downloads` 本身已允许「无用户手势也能下载」，而那个 token 既不在 CSP sandbox
# 的合法值列表里、也不是 iframe 的合法 token，写进 iframe 属性浏览器会直接报
# 「is an invalid sandbox flag」。
PLUGIN_SANDBOX = (
    'sandbox allow-scripts allow-forms allow-modals allow-downloads '
    'allow-popups allow-popups-to-escape-sandbox allow-pointer-lock '
    'allow-orientation-lock allow-presentation '
    'allow-top-navigation-by-user-activation '
    'allow-storage-access-by-user-activation; '
)


def within(path, root):
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except ValueError:
        return False


def open_directory(path):
    # 交给运行 OlivOS 的机器上的文件管理器打开，浏览器无法直接访问本地目录。
    target = str(path)
    if os.name == 'nt':
        os.startfile(target)
        return
    if sys.platform == 'darwin':
        command = ['open', target]
    else:
        # 没有桌面会话时 xdg-open 必然失败，提前给出原因而不是假装打开成功
        if not os.environ.get('DISPLAY') and not os.environ.get('WAYLAND_DISPLAY'):
            raise OSError(OlivOS.L10NAPI.t('The environment running OlivOS has no desktop session; cannot open the file manager'))  # noqa: E501
        command = ['xdg-open', target]
    try:
        process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as error:
        raise OSError(OlivOS.L10NAPI.t('Unable to open the system file manager: {0}', error)) from error
    try:
        # 失败时 opener 会立刻返回非 0；成功时它可能驻留为文件管理器本身，故超时即视为已交付
        code = process.wait(timeout=1)
    except subprocess.TimeoutExpired:
        return
    if code != 0:
        raise OSError(OlivOS.L10NAPI.t(
            'The system file manager returned {0}; a desktop environment may be unavailable', code))


def safe_url(value):
    if not isinstance(value, str):
        return False
    try:
        parsed = urlsplit(value)
        return parsed.scheme in ('http', 'https') and bool(parsed.hostname) and not parsed.username
    except ValueError:
        return False


def redact(value, key=''):
    if SECRET_KEY.search(key) and value not in ('', None):
        return MASK
    if isinstance(value, dict):
        return {name: redact(item, name) for name, item in value.items()}
    if isinstance(value, list):
        return [redact(item) for item in value]
    # 连接 URL 可能内嵌凭据，避免通过非 token 字段返回。
    if (isinstance(value, str) and '://' in value
            and re.search(r'://[^/]*@|[?&](?:token|access_token|key)=', value, re.I)):
        return MASK
    return value


def restore(value, previous=None):
    if value == MASK:
        if previous is None:
            raise ValueError(OlivOS.L10NAPI.t('New accounts cannot use masked placeholders'))
        return copy.deepcopy(previous)
    if isinstance(value, dict):
        previous = previous if isinstance(previous, dict) else {}
        result = copy.deepcopy(previous)
        for key, item in value.items():
            if key == '_source_index':
                continue
            result[key] = restore(item, previous.get(key))
        return result
    if isinstance(value, list):
        previous = previous if isinstance(previous, list) else []
        result = []
        for i, item in enumerate(value):
            source_index = item.get('_source_index', i) if isinstance(item, dict) else i
            if isinstance(source_index, bool) or not isinstance(source_index, int) or source_index < -1:
                raise ValueError(OlivOS.L10NAPI.t('Invalid signing server source index'))
            old = previous[source_index] if 0 <= source_index < len(previous) else None
            result.append(restore(item, old))
        return result
    return value


def account_dict(bot):
    return {
        'id': bot.id, 'password': bot.password, 'sdk_type': bot.platform['sdk'],
        'platform_type': bot.platform['platform'], 'model_type': bot.platform['model'],
        'server': {'auto': bot.post_info.auto, 'type': bot.post_info.type, 'host': bot.post_info.host,
                   'port': bot.post_info.port, 'access_token': bot.post_info.access_token},
        'extends': copy.deepcopy(bot.extends), 'enable': getattr(bot, 'enable', True), 'debug': bot.debug_mode,
    }


def account_revision(accounts):
    ordered = [dict(account_dict(bot), hash=key) for key, bot in accounts.items()]
    content = json.dumps(ordered, sort_keys=True)
    return hashlib.sha256(content.encode()).hexdigest()


def account_response(accounts):
    return {'account': [dict(account_dict(bot), hash=key, id=str(bot.id)) for key, bot in accounts.items()],
            'revision': account_revision(accounts)}


class _AccountReadLogger:
    def __init__(self, host):
        self.host = host

    def log(self, level, message, *args):
        # 网页读取配置不属于账号初始化，仍保留警告和错误。
        if level != 2:
            self.host.log(level, message, *args)


def load_accounts(host):
    # Account.load 对坏文件回落空列表，WebUI 必须阻止随后覆盖损坏的用户文件。
    if host.account_path.exists():
        try:
            raw = json.loads(host.account_path.read_text(encoding='utf-8'))
            if not isinstance(raw.get('account'), list):
                raise ValueError
        except (ValueError, AttributeError) as error:
            raise ValueError(OlivOS.L10NAPI.t(
                'The account file format is invalid; repair the original file first'
            )) from error
        return OlivOS.accountAPI.Account.load(str(host.account_path), _AccountReadLogger(host), strict=True)
    return copy.deepcopy(host.accounts)


def account_schema():
    metadata = OlivOS.accountMetadataAPI.getAccountEditorMetadata()
    hierarchy = {}
    for platform, sdks in metadata['platform_sdk_model_list'].items():
        for sdk, models in sdks.items():
            hierarchy.setdefault(sdk, {})[platform] = list(models)
    presets = []
    for title in metadata['type_list']:
        if title == '自定义':
            continue
        platform, sdk, model, auto, connection = OlivOS.accountMetadataAPI.accountTypeMappingList[title]
        models = hierarchy.setdefault(sdk, {}).setdefault(platform, [])
        if model not in models:
            models.append(model)
        slots = metadata['type_mapping_list_Entry_slot'].get(title, {})
        slot_labels = metadata['type_mapping_list_Entry_slot_label'].get(title, {})
        presets.append({
            'title': title,
            'label': metadata['type_label_list'].get(title, title),
            'platform_type': platform, 'sdk_type': sdk, 'model_type': model,
            'server': {'auto': auto == 'True', 'type': connection},
            'fields': [{'name': ENTRY_FIELDS[value], 'title': label,
                        'label': slot_labels.get(label, label)} for label, value in slots.items()],
            'extends': [{'name': name, 'title': label,
                         'label': metadata['type_extends_note_label_list'].get(title, {}).get(label, label)}
                        for label, name in metadata['type_extends_note_list'].get(title, {}).items()],
            'note': metadata['type_note_list'].get(title, ''),
            'note_label': metadata['type_note_label_list'].get(title, ''),
            'qsign': title in metadata['type_qsign_array_note_list'],
            'webhook': sdk == 'qqGuildv2_link' and connection == 'post',
        })
    return {'hierarchy': hierarchy, 'presets': presets,
            'qqguild_qr_account': OlivOS.qqGuildv2QrBindAPI.build_qqguild_v2_ws_account('', ''),
            'server_types': OlivOS.accountMetadataAPI.accountTypeDataList_server_type,
            'qsign_protocols': OlivOS.accountMetadataAPI.accountQsignProtocols,
            'qsign_protocol_labels': metadata['qsign_protocol_label_list'],
            'custom_label': metadata['type_label_list'].get('自定义', '自定义'),
            'qsign_limit': 10,
            'fields': [{'name': 'id', 'title': 'ID'}, {'name': 'password', 'title': 'PASSWORD'},
                       {'name': 'server.host', 'title': 'HOST'}, {'name': 'server.port', 'title': 'PORT'},
                       {'name': 'server.access_token', 'title': 'TOKEN'}]}


def _parse_account_row(row, previous, hierarchy, replace_hashes=()):
    if not isinstance(row, dict):
        raise ValueError(OlivOS.L10NAPI.t('Account must be an object'))
    old = None
    replacing = False
    if previous is not None:
        old_hash = row.get('hash')
        if old_hash is not None and not isinstance(old_hash, str):
            raise ValueError(OlivOS.L10NAPI.t('The account hash must be a string'))
        old = previous.get(old_hash)
        if old_hash and old is None:
            raise ValueError(OlivOS.L10NAPI.t('The original account does not exist; refresh and retry'))
        replacing = old_hash in replace_hashes
    row = restore(row, account_dict(old) if old is not None and not replacing else None)
    connection = row.get('server', {})
    if not isinstance(connection, dict):
        raise ValueError(OlivOS.L10NAPI.t('server must be an object'))
    sdk, platform, model = (row.get(key) for key in ('sdk_type', 'platform_type', 'model_type'))
    if not all(isinstance(value, str) for value in (sdk, platform, model)):
        raise ValueError(OlivOS.L10NAPI.t('SDK, platform and model must be strings'))
    if model not in hierarchy.get(sdk, {}).get(platform, []):
        if not old or (sdk, platform, model) != tuple(old.platform[key] for key in ('sdk', 'platform', 'model')):
            raise ValueError(OlivOS.L10NAPI.t('The SDK, platform and model combination is invalid'))
    for value in (row.get('enable', True), row.get('debug', False), connection.get('auto', False)):
        if not isinstance(value, bool):
            raise ValueError(OlivOS.L10NAPI.t('enable, debug and auto must be booleans'))
    if connection.get('type') not in OlivOS.accountMetadataAPI.accountTypeDataList_server_type:
        raise ValueError(OlivOS.L10NAPI.t('Invalid connection type'))
    raw_id = row.get('id', '')
    raw_password = row.get('password', '')
    raw_host = connection.get('host', '')
    raw_port = connection.get('port', '')
    raw_token = connection.get('access_token', '')
    if not isinstance(raw_host, str):
        raise ValueError(OlivOS.L10NAPI.t('Host address must be a string'))
    if (any(isinstance(value, bool) for value in (raw_id, raw_password, raw_port, raw_token))
            or not isinstance(raw_id, (str, int))
            or not isinstance(raw_password, (str, int))
            or not isinstance(raw_port, (str, int))
            or (raw_token is not None and not isinstance(raw_token, (str, int)))):
        raise ValueError(OlivOS.L10NAPI.t('Account fields must be strings or integers'))
    try:
        fields = OlivOS.accountAPI.normalizeAccountFields({
            'id': str(raw_id), 'password': raw_password,
            'server_auto': str(connection.get('auto', False)), 'server_type': connection['type'],
            'host': raw_host, 'port': str(raw_port),
            'access_token': raw_token or '',
            'platform_sdk': sdk, 'platform_platform': platform, 'platform_model': model,
        })
    except (AttributeError, UnicodeError) as error:
        raise ValueError(OlivOS.L10NAPI.t('The account field format is invalid')) from error
    if (previous is None or replacing) and MASK in fields.values():
        raise ValueError(OlivOS.L10NAPI.t('New accounts cannot use masked placeholders'))
    if (fields['id'] == '' or (isinstance(fields['id'], str) and not fields['id'].strip())
            or not fields['host'] or fields['port'] == '' or not fields['access_token']):
        raise ValueError(OlivOS.L10NAPI.t('Fill in the required fields such as account, host and port'))
    try:
        port = int(fields['port'])
    except (ValueError, TypeError) as error:
        raise ValueError(OlivOS.L10NAPI.t('Port or intents must be integers')) from error
    is_intents = model.endswith('intents') or (sdk == 'mhyVila_link' and model == 'sandbox')
    if port < 0 or (not is_intents and port > 65535):
        raise ValueError(OlivOS.L10NAPI.t('Port must be between 0 and 65535'))
    account_id = fields['id']
    try:
        account_id = int(account_id)
    except ValueError:
        pass
    try:
        bot = OlivOS.API.bot_info_T(
            id=account_id, password=fields['password'],
            server_auto=connection.get('auto', False), server_type=connection['type'],
            host=fields['host'], port=port, access_token=fields['access_token'],
            platform_sdk=sdk, platform_platform=platform, platform_model=model,
        )
    except UnicodeError as error:
        raise ValueError(OlivOS.L10NAPI.t('The account ID format is invalid')) from error
    bot.extends = row.get('extends', {})
    if not isinstance(bot.extends, dict):
        raise ValueError(OlivOS.L10NAPI.t('extends must be a JSON object'))
    qsign = bot.extends.get('qsign-server', [])
    if not isinstance(qsign, list) or len(qsign) > 10 or any(
        not isinstance(item, dict) or not all(isinstance(item.get(key, ''), str) for key in ('addr', 'key'))
        for item in qsign
    ):
        raise ValueError(OlivOS.L10NAPI.t('Signing servers must be a list of at most 10 address and KEY entries'))
    bot.enable, bot.debug_mode = row.get('enable', True), row.get('debug', False)
    errors = OlivOS.accountAPI._validate_account_config(account_dict(bot))
    if errors:
        if old is not None and not replacing and (sdk, platform, model) == tuple(
            old.platform[key] for key in ('sdk', 'platform', 'model')
        ):
            errors = [
                (field, reason) for field, reason in errors
                if field not in ('platform_type', 'sdk_type', 'model_type')
            ]
        if errors:
            field, reason = errors[0]
            raise ValueError(f'{field}：{reason}' if field else reason)
    return bot


def parse_accounts(body, previous):
    if not isinstance(body, dict) or not isinstance(body.get('account'), list):
        raise ValueError(OlivOS.L10NAPI.t('Request must contain an account array'))
    replace_hashes = body.get('replace_hashes', [])
    if not isinstance(replace_hashes, list) or not all(isinstance(key, str) for key in replace_hashes):
        raise ValueError(OlivOS.L10NAPI.t('replace_hashes must be an array of strings'))
    replace_hashes = set(replace_hashes)
    result = {}
    hierarchy = account_schema()['hierarchy']
    for row in body['account']:
        bot = _parse_account_row(row, previous, hierarchy, replace_hashes)
        if bot.hash in result:
            raise ValueError(OlivOS.L10NAPI.t('Duplicate account IDs under the same SDK and platform are not allowed'))
        result[bot.hash] = bot
    return result


def _strip_import_metadata(row):
    if not isinstance(row, dict):
        return row
    # 外部文件不能引用本机已有账号或签名服务器的凭据。
    row = {key: value for key, value in row.items() if key != 'hash'}
    extends = row.get('extends')
    if isinstance(extends, dict) and isinstance(extends.get('qsign-server'), list):
        row['extends'] = extends.copy()
        row['extends']['qsign-server'] = [
            {key: value for key, value in item.items() if key != '_source_index'}
            if isinstance(item, dict) else item for item in extends['qsign-server']
        ]
    return row


def preview_import_accounts(payload):
    if isinstance(payload, dict) and 'payload' in payload:
        payload = payload['payload']
    if isinstance(payload, dict):
        rows = payload.get('account', [payload])
    else:
        rows = payload
    if not isinstance(rows, list) or not rows:
        raise ValueError(OlivOS.L10NAPI.t('Import content must be an account object or a non-empty account array'))

    hierarchy = account_schema()['hierarchy']
    items, last_valid = [], {}
    for source_index, row in enumerate(rows):
        item = {'source_index': source_index, 'valid': False, 'key': None, 'account': None, 'error': None}
        try:
            bot = _parse_account_row(_strip_import_metadata(row), None, hierarchy)
            account = dict(account_dict(bot), id=str(bot.id))
        except ValueError as error:
            item['error'] = str(error)
        except RecursionError:
            item['error'] = OlivOS.L10NAPI.t('Account fields are nested too deeply')
        else:
            item.update(valid=True, key=bot.hash, account=account)
            last_valid[bot.hash] = source_index
        items.append(item)
    retained = [item for item in items if not item['valid'] or last_valid[item['key']] == item['source_index']]
    return {'items': retained, 'batch_duplicates': len(items) - len(retained)}


def parse_log_levels(value):
    if not value:
        return None
    try:
        selected = tuple(sorted({int(item) for item in value.split(',')}))
    except (ValueError, AttributeError) as error:
        raise ValueError(OlivOS.L10NAPI.t('Invalid log level')) from error
    if any(level not in OlivOS.diagnoseAPI.level_dict for level in selected):
        raise ValueError(OlivOS.L10NAPI.t('Invalid log level'))
    return selected


def log_tail(path, limit, level):
    if not path.exists():
        return []
    # 从尾部按块读取，避免日志文件变大后每次请求扫描整个文件。
    selected = (level,) if isinstance(level, int) else level
    markers = [f' - [{OlivOS.diagnoseAPI.level_dict[item]}] - '.encode() for item in selected] if selected else [b'\n']
    with path.open('rb') as source:
        source.seek(0, 2)
        position, chunks, lines = source.tell(), [], 0
        while position > 0 and lines <= limit * 8 and sum(map(len, chunks)) < 2 * 1024 * 1024:
            size = min(position, 16384)
            position -= size
            source.seek(position)
            chunk = source.read(size)
            chunks.append(chunk)
            lines += sum(chunk.count(marker) for marker in markers)
    output = deque(maxlen=limit)
    current_level = None
    levels = {name: number for number, name in OlivOS.diagnoseAPI.level_dict.items()}
    for line in b''.join(reversed(chunks)).decode('utf-8', errors='replace').splitlines():
        match = re.match(r'^\[([^\]]+)\] - \[(TRACE|DEBUG|NOTE|INFO|WARN|ERROR|FATAL)\] - (.*)', line)
        if match:
            current_level = levels[match[2]]
        if current_level is not None and (selected is None or current_level in selected):
            output.append({'level': current_level, 'time': match[1] if match else None,
                           'text': match[3] if match else line})
    return list(output)


def _record_activity(host, online, known, last_seen_map):
    # 时间戳 0 = 本次运行未收到上报；负值 = 明确离线（如心跳 status.online=false）。
    now = time.monotonic()
    for bot_hash, last_seen in last_seen_map.items():
        bot = host.accounts.get(bot_hash)
        if bot is None or not bot.enable:
            continue
        known.add(bot_hash)
        if last_seen > 0 and now - last_seen <= ACTIVITY_ONLINE_WINDOW:
            online.add(bot_hash)


def _account_connection_state(host):
    online = set()
    known = set()
    activity_maps = []
    for proc in list(host.runtime.values()):
        if getattr(proc, 'Proc_type', None) == 'qqGuildv2_webhook':
            for bot in proc.Proc_data.get('bot_info_dict', {}).values():
                if not isinstance(bot, OlivOS.API.bot_info_T) or not bot.enable:
                    continue
                if not OlivOS.qqGuildv2SDK.is_qqGuildv2_webhook_account(bot):
                    continue
                known.add(bot.hash)
                if proc.webhook_online:
                    online.add(bot.hash)
            continue
        if hasattr(proc, 'account_activity'):
            activity_maps.append(proc.account_activity())
            continue
        bot_info = getattr(proc, 'bot_info', None)
        if bot_info is None:
            bot_info = getattr(proc, 'status_bot_info', None)
        if bot_info is None:
            bot_info = getattr(proc, 'Proc_data', {}).get('bot_info_dict')
        if isinstance(bot_info, OlivOS.API.bot_info_T):
            bots = [bot_info]
        elif isinstance(bot_info, dict):
            bots = list(bot_info.values())
        else:
            bots = []
        for bot in bots:
            if not isinstance(bot, OlivOS.API.bot_info_T) or not bot.enable:
                continue
            if hasattr(proc, 'ws_conn'):
                known.add(bot.hash)
                connection = proc.ws_conn
                if connection is not None and (getattr(connection, 'open', False)
                                               or getattr(getattr(connection, 'state', None), 'name', '') == 'OPEN'):
                    online.add(bot.hash)
            elif 'ws_obj' in getattr(proc, 'Proc_data', {}).get('extend_data', {}):
                known.add(bot.hash)
                connection = proc.Proc_data['extend_data']['ws_obj']
                # websocket-client 用 sock.connected 表示状态，aiohttp 用 closed。
                if connection is not None and (
                    getattr(getattr(connection, 'sock', None), 'connected', False)
                    or getattr(connection, 'closed', None) is False
                ):
                    online.add(bot.hash)
            elif hasattr(proc, 'active_links'):
                # 反向 WebSocket 或共享长连接，连接数大于零即为在线。
                known.add(bot.hash)
                if proc.active_links > 0:
                    online.add(bot.hash)
            elif proc.Proc_type == 'terminal_link' and bot.platform['model'] == 'default':
                known.add(bot.hash)
                if ('virtual_terminal', bot.hash) in host.terminals:
                    online.add(bot.hash)
    http_post = getattr(OlivOS.flaskServerAPI, 'http_post_activity', None)
    if callable(http_post):
        activity_maps.append(http_post())
    # 多份活动表先按事件时刻合并再统一判定在线：online 集合只增不减，
    # 先处理到的旧在线记录会把后到的明确离线盖掉。
    merged_activity = {}
    for activity_map in activity_maps:
        for bot_hash, last_seen in activity_map.items():
            previous = merged_activity.get(bot_hash)
            if previous is None or abs(last_seen) > abs(previous):
                merged_activity[bot_hash] = last_seen
    _record_activity(host, online, known, merged_activity)
    return online, known


def _local_update_viewer():
    # 只用于提示在哪台电脑确认 UAC。代理头不能证明来源本地，也不参与权限判断。
    if any(name in request.headers for name in ('Forwarded', 'X-Forwarded-For', 'X-Real-IP', 'X-Forwarded-Host')):
        return False
    return tkBridgeAPI._loopback((request.remote_addr or '', 0))


def instance_status(host):
    from OlivOS.core.boot import bootLifecycleAPI

    with host.lock:
        operation, update = host.instance_operation, host.update_snapshot()
    return dict(olivos_booter.runtime_info(), operation=operation, update=update, instance_id=host.instance_id,
                save_timeout=bootLifecycleAPI.save_budget(host.boot_config, list(host.runtime.values())),
                update_recovery_timeout=olivos_booter.update_recovery_timeout())


def _version_fields():
    # 保留 version 的原始 API 语义，构建标签只取当前发行包，不读取目标更新源。
    identity = OlivOS.updateAPI.update_identity()
    return {'version': OlivOS.infoAPI.OlivOS_Version_Short,
            'svn': OlivOS.infoAPI.OlivOS_SVN,
            'version_slogan': OlivOS.L10NAPI.t('Contingency Protocol'),
            'current_tag': OlivOS.updateAPI.current_tag(identity),
            'release_tag': identity['tag'] if identity else None}


def runtime_status(host, include_windows=False):
    online, known = _account_connection_state(host)
    accounts = host.accounts
    enabled = {key for key, bot in accounts.items() if bot.enable}
    unknown = enabled - known
    unknown_accounts = [
        {'id': str(bot.id), 'platform_type': bot.platform['platform'],
         'sdk_type': bot.platform['sdk'], 'model_type': bot.platform['model']}
        for key, bot in accounts.items() if key in unknown
    ]
    account_connections = {
        key: ('disabled' if not bot.enable else 'online' if key in online
              else 'offline' if key in known else 'unknown')
        for key, bot in accounts.items()
    }
    status = {**_version_fields(),
              'accounts': len(accounts), 'enabled': len(enabled),
              'online': len(online & enabled), 'unknown': len(unknown),
              'unknown_accounts': unknown_accounts, 'account_connections': account_connections,
              'account_nicknames': host._account_nickname_snapshot(),
              'uptime': int(time.monotonic() - host.started_at), 'update_available': host.update_available,
              'plugin_page_cache': getattr(host, 'plugin_page_cache', 10)}
    status['statistics'] = statistics_snapshot(host, include_windows=include_windows)
    status['instance'] = instance_status(host)
    return status


def statistics_snapshot(host, include_windows=False):
    """读取统计组件的线程内快照；组件缺失或采样失败时返回可渲染的降级结构。"""
    for proc in list(getattr(host, 'runtime', {}).values()):
        if getattr(proc, 'Proc_type', None) != 'statistics':
            continue
        snapshot = getattr(proc, 'snapshot', None)
        if not callable(snapshot):
            break
        try:
            data = snapshot(include_windows=True) if include_windows else snapshot()
        except TypeError:
            # 兼容测试替身或第三方统计组件只实现无参 snapshot() 的情况。
            try:
                data = snapshot()
            except Exception:
                break
        except Exception:
            break
        if isinstance(data, dict):
            return data
    try:
        return OlivOS.statisticsAPI.unavailable_snapshot()
    except Exception:
        return {'available': False, 'reason': 'statistics_unavailable', 'sampled_at': 0,
                'performance': None, 'traffic': None}


def statistics_process_snapshot(host):
    """按需读取 OlivOS 进程与线程树，避免把线程明细塞进周期性状态快照。"""
    for proc in list(getattr(host, 'runtime', {}).values()):
        if getattr(proc, 'Proc_type', None) != 'statistics':
            continue
        snapshot = getattr(proc, 'process_tree_snapshot', None)
        if not callable(snapshot):
            break
        try:
            data = snapshot()
        except Exception:
            break
        if isinstance(data, dict):
            return data
    return {
        'available': False,
        'reason': 'statistics_unavailable',
        'sampled_at': 0,
        'root_pid': None,
        'process_count': 0,
        'thread_count': 0,
        'roots': [],
    }


def statistics_process_detail(host, pid, create_time=None):
    """按需读取单个 OlivOS 进程的文件、连接与完整内存详情。"""
    for proc in list(getattr(host, 'runtime', {}).values()):
        if getattr(proc, 'Proc_type', None) != 'statistics':
            continue
        snapshot = getattr(proc, 'process_detail_snapshot', None)
        if not callable(snapshot):
            break
        try:
            data = snapshot(pid, create_time=create_time)
        except Exception:
            break
        if isinstance(data, dict):
            return data
    return {
        'available': False,
        'reason': 'statistics_unavailable',
        'pid': pid,
        'sampled_at': 0,
        'open_files': None,
        'connections': None,
        'memory_full': None,
        'memory_maps': None,
        'errors': [],
    }


PLUGIN_PRIORITY_PATH = 'conf/plugin_priority.json'
PLUGIN_PRIORITY_LIMIT = 2 ** 31
PLUGIN_ACCOUNTS_PATH = 'conf/plugin_accounts.json'
# API.getBotHash 生成 32 位十六进制 MD5；同时兼容 64 位十六进制 SHA-256。
PLUGIN_ACCOUNT_HASH_RE = re.compile(r'^(?:[0-9a-f]{32}|[0-9a-f]{64})$')


def load_plugin_priority_document(host):
    """
    读取用户优先级覆盖文件，返回 (document, error)。

    document 保留文件里的全部字段，供读-改-写使用；文件缺失时给出空文档，
    损坏时 document 为 None，避免 WebUI 随后覆盖用户原文件。
    """
    path = host.root / PLUGIN_PRIORITY_PATH
    if not path.exists():
        return {'version': 1, 'plugins': {}}, None
    try:
        document = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(document, dict) or not isinstance(document.get('plugins', {}), dict):
            raise ValueError
    except (OSError, ValueError):
        return None, OlivOS.L10NAPI.t('The plugin priority file is invalid; repair conf/plugin_priority.json first')
    document.setdefault('version', 1)
    document.setdefault('plugins', {})
    return document, None


def plugin_priority_revision(document):
    return hashlib.sha256(json.dumps(document, sort_keys=True).encode()).hexdigest()


def save_plugin_priority_document(host, document):
    """原子写回优先级文件，并保留一份 .webui-backup。"""
    path = host.root / PLUGIN_PRIORITY_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.with_name(path.name + '.webui-backup').write_bytes(path.read_bytes())
    temporary = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent,
                                         prefix='.plugin-priority-', delete=False) as output:
            temporary = Path(output.name)
            json.dump(document, output, ensure_ascii=False, indent=4)
            output.write('\n')
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def load_plugin_accounts_document(host):
    """
    读取插件分账号配置文件，返回 (document, error)。

    document 保留文件里的全部字段，供读-改-写使用；文件缺失时给出空文档，
    损坏或存在非法条目/非法 hash 时 document 为 None，避免 WebUI 在歧义状态下覆盖原文件。
    """
    path = host.root / PLUGIN_ACCOUNTS_PATH
    if not path.exists():
        return {'version': 1, 'plugins': {}}, None
    try:
        document = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(document, dict):
            raise ValueError
        plugins = document.get('plugins', {})
        if not isinstance(plugins, dict):
            raise ValueError
        for namespace, entry in plugins.items():
            if not isinstance(namespace, str) or not namespace or not isinstance(entry, dict):
                raise ValueError
            if 'disabled_accounts' in entry:
                disabled = entry['disabled_accounts']
                if not isinstance(disabled, list):
                    raise ValueError
                for item in disabled:
                    if not isinstance(item, str) or not PLUGIN_ACCOUNT_HASH_RE.fullmatch(item):
                        raise ValueError
    except (OSError, ValueError):
        return None, OlivOS.L10NAPI.t(
            'The plugin accounts file is invalid; repair conf/plugin_accounts.json first'
        )
    document.setdefault('version', 1)
    document.setdefault('plugins', {})
    return document, None


def plugin_accounts_revision(document):
    return OlivOS.pluginAPI.plugin_accounts_revision(document)


def save_plugin_accounts_document(host, document):
    """原子写回插件分账号配置文件，并保留一份 .webui-backup。"""
    path = host.root / PLUGIN_ACCOUNTS_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.with_name(path.name + '.webui-backup').write_bytes(path.read_bytes())
    temporary = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent,
                                         prefix='.plugin-accounts-', delete=False) as output:
            temporary = Path(output.name)
            json.dump(document, output, ensure_ascii=False, indent=4)
            output.write('\n')
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def register_routes(host):
    app = host.app

    def cookie_name():
        # Cookie 不按端口隔离；同一主机上的多个 WebUI 必须使用不同名称。
        authority = request.host.lower().encode('utf-8')
        return 'olivos_webui_' + hashlib.sha256(authority).hexdigest()[:16]

    def session_response(session, browser_token):
        response = jsonify(session=session, cursor=host.sequence, browser_token=browser_token)
        response.set_cookie(cookie_name(), session, httponly=True, samesite='Strict',
                            secure=request.is_secure, path='/plugin/', max_age=12 * 3600)
        return response

    @app.before_request
    def authorize():
        g.webui_started_at = time.monotonic()
        if request.path == '/api/health':
            return None
        if request.path.startswith('/plugin/'):
            if not host.session_valid(request.cookies.get(cookie_name())):
                if request.headers.get('Sec-Fetch-Dest') in ('iframe', 'document'):
                    # 沙箱页不能读 Cookie，由父页面验证身份并最多重试一次。
                    message = OlivOS.L10NAPI.t(
                        'The plugin page login has expired; attempting to restore it. '
                        'If it does not recover, close this plugin page and open it again')
                    return ((
                        '<!doctype html><html lang="%s"><meta charset="utf-8">\n'
                        '<p>%s</p>\n'
                        "<script>window.parent.postMessage({type: 'olivos:plugin_auth_required'}, '*');</script>\n"
                        '</html>'
                    ) % (OlivOS.L10NAPI.get_language(), message), 401,
                        {'Content-Type': 'text/html; charset=utf-8'})
                return jsonify(error=OlivOS.L10NAPI.t('Please sign in to WebUI')), 401
            return None
        if request.path.startswith('/api/'):
            token = request.headers.get('X-Auth-Token', '')
            password = ticket = None
            if request.path == '/api/login' and request.method == 'POST':
                if request.content_length and not request.is_json:
                    return jsonify(error=OlivOS.L10NAPI.t('The login request must use application/json')), 415
                body = request.get_json(silent=True) if request.is_json else {}
                if not isinstance(body, dict) or ('password' in body and 'ticket' in body):
                    return jsonify(error=OlivOS.L10NAPI.t('The login request format is invalid')), 400
                password = body.get('password')
                ticket = body.get('ticket')
            with host.lock:
                status = host.authenticate(token, request.remote_addr, password=password, ticket=ticket)
                g.webui_auth_revision = host.credentials['revision'] if host.credentials else None
            if status != 200:
                if ticket is not None and status != 429:
                    g.webui_auth_error = OlivOS.L10NAPI.t(
                        'The one-time login ticket is invalid, used, or expired; '
                        'open WebUI again from the tray'
                    )
                elif password is not None and status != 429:
                    g.webui_auth_error = OlivOS.L10NAPI.t(
                        'The WebUI password is incorrect; try again. '
                        'Forgot your password? Reset it from the local tray or terminal'
                    )
                else:
                    g.webui_auth_error = host.authentication_error(status, token)
                response = jsonify(error=g.webui_auth_error)
                if status == 429:
                    response.headers['Retry-After'] = '60'
                return response, status
        return None

    @app.after_request
    def headers(response):
        host.log_access(request.method, request.url_rule.rule if request.url_rule else '<unmatched>',
                        response.status_code, request.remote_addr, g.webui_started_at,
                        getattr(g, 'webui_auth_error', None), request.headers.get('Origin'), request.host)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        if request.path.startswith('/plugin/'):
            # 插件是独立沙箱，拿不到宿主 token、存储和 DOM。
            # 沙箱能力集中在 PLUGIN_SANDBOX 里定义，避免出现「缺一个补一个」。
            response.headers['Content-Security-Policy'] = (
                PLUGIN_SANDBOX +
                "default-src 'self' data: blob:; "
                "img-src 'self' data: blob: https:; "
                "script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                "connect-src 'none'; frame-ancestors 'self'; base-uri 'none'; "
                "form-action 'none'"
            )
        else:
            response.headers['Content-Security-Policy'] = (
                "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' blob: data: https:; "
                "object-src 'none'; connect-src 'self' https:; frame-src 'self' https: http:; "
                "frame-ancestors 'none'; base-uri 'none'"
            )
        return response

    @app.errorhandler(ValueError)
    def invalid_request(error):
        return jsonify(error=str(error)), 400

    @app.errorhandler(OlivOS.qqGuildv2QrBindAPI.QrBindError)
    def qr_bind_error(error):
        return jsonify(error=str(error)), error.http_status

    @app.errorhandler(OSError)
    def io_error(error):
        return jsonify(error=OlivOS.L10NAPI.t('Unable to read the file; check the path and permissions')), 500

    @app.get('/')
    def index():
        return send_from_directory(str(host.static_path), host.static_assets['entry'])

    def manifest_language():
        # 前端会把当前语言写进查询参数；直接访问时按浏览器 Accept-Language 协商，非中/英默认英文。
        requested = request.args.get('lang')
        if requested in WEBUI_LANGUAGES:
            return requested
        if request.accept_languages:
            for tag, _quality in request.accept_languages:
                if tag and tag.strip() != '*':
                    return OlivOS.L10NAPI.normalize_language_tag(tag)
        return OlivOS.L10NAPI.get_language()

    def manifest_response(name, config):
        path = Path(host.static_path) / name
        manifest = json.loads(path.read_text(encoding='utf-8'))
        language = manifest_language()
        manifest['lang'] = language
        manifest['description'] = OlivOS.L10NAPI.t(
            'OlivOS Core Interaction Stack WebUI', language=language)
        response = app.response_class(
            json.dumps(manifest, ensure_ascii=False),
            mimetype=config['mimetype'],
        )
        response.headers['Content-Language'] = language
        response.headers['Vary'] = 'Accept-Language'
        return response

    def root_asset(name):
        config = host.static_assets['root'][name]
        if name == 'manifest.webmanifest':
            return manifest_response(name, config)
        response = send_from_directory(str(host.static_path), name, mimetype=config['mimetype'])
        response.headers.update(config.get('headers', {}))
        return response

    for asset_index, name in enumerate(host.static_assets['root']):
        app.add_url_rule('/' + name, endpoint='root_asset_' + str(asset_index),
                         view_func=root_asset, defaults={'name': name})

    theme_asset_cache = {'signature': None, 'data': None, 'css': None, 'behaviors': None}

    def theme_asset(name):
        mimetype = ('text/css; charset=utf-8' if name == 'themes.css'
                    else 'application/javascript; charset=utf-8')
        source_static = (Path(__file__).resolve().parent / 'static').resolve()
        try:
            source_mode = host.static_path.resolve() == source_static
        except OSError:
            source_mode = False
        root = getattr(host, 'root', None)
        try:
            themeBundleAPI.ensure_library(root)
        except ValueError as error:
            host.log(3, OlivOS.L10NAPI.t('Unable to create the theme library directory: {0}', error))
        library_signature = themeBundleAPI.library_signature(root)
        key = {'themeData.js': 'data', 'themes.css': 'css',
               'themeBehaviors.js': 'behaviors'}[name]
        static_path = Path(host.static_path) / name
        if source_mode and themeBundleAPI.available():
            signature = ('source', themeBundleAPI.source_signature(), library_signature)
            if theme_asset_cache['signature'] != signature:
                errors = []
                try:
                    merged = themeBundleAPI.render_bundles_with_library(
                        themeBundleAPI.render_bundles(), root=root, errors=errors)
                except ValueError:
                    abort(500)
                for theme_id, reason in errors:
                    host.log(3, OlivOS.L10NAPI.t(
                        'Skipped theme library entry [{0}]: {1}', theme_id, reason))
                theme_asset_cache.update(
                    signature=signature,
                    **dict(zip(('data', 'css', 'behaviors'), merged)))
            return app.response_class(theme_asset_cache[key], mimetype=mimetype)
        if static_path.is_file() and not library_signature:
            return send_from_directory(str(host.static_path), name, mimetype=mimetype)
        builtin = None
        if static_path.is_file():
            try:
                builtin = tuple(
                    (Path(host.static_path) / item).read_text(encoding='utf-8')
                    for item in ('themeData.js', 'themes.css', 'themeBehaviors.js'))
            except OSError:
                builtin = None
        if builtin is None and themeBundleAPI.available():
            try:
                builtin = themeBundleAPI.render_bundles()
            except ValueError:
                abort(404)
        if builtin is None:
            abort(404)
        static_signature = tuple(
            (item, (Path(host.static_path) / item).stat().st_mtime_ns,
             (Path(host.static_path) / item).stat().st_size)
            for item in ('themeData.js', 'themes.css', 'themeBehaviors.js')
            if (Path(host.static_path) / item).is_file())
        signature = ('static', static_signature, library_signature)
        if theme_asset_cache['signature'] != signature:
            errors = []
            merged = themeBundleAPI.render_bundles_with_library(builtin, root=root, errors=errors)
            for theme_id, reason in errors:
                host.log(3, OlivOS.L10NAPI.t(
                    'Skipped theme library entry [{0}]: {1}', theme_id, reason))
            theme_asset_cache.update(
                signature=signature, **dict(zip(('data', 'css', 'behaviors'), merged)))
        return app.response_class(theme_asset_cache[key], mimetype=mimetype)

    @app.get('/static/<name>')
    def assets(name):
        if (name in host.static_assets.get('theme', ()) or
                name in ('themeData.js', 'themes.css', 'themeBehaviors.js')):
            return theme_asset(name)
        if name not in host.static_assets['static']:
            abort(404)
        return send_from_directory(str(host.static_path), name)

    @app.get('/api/health')
    def health():
        return jsonify(status='OK', **_version_fields(),
                       language=OlivOS.L10NDataAPI.flagL10NSelection, instance_id=host.instance_id,
                       update_request_id=OlivOS.updateAPI.update_receipt(),
                       ready=olivos_booter.runtime_info()['ready'])

    @app.post('/api/login')
    def login():
        with host.lock:
            if g.webui_auth_revision != host.credentials['revision']:
                return jsonify(error=OlivOS.L10NAPI.t('The password has been updated; please sign in again')), 401
            token = request.headers.get('X-Auth-Token', '')
            if not host.browser_valid(token):
                token = host.new_browser_token()
            session = host.new_session()
            return session_response(session, token)

    @app.post('/api/session')
    def renew_session():
        # 此接口已经通过 Token 认证；只读 Cookie/插件访问本身不能续期。
        body = request.get_json(silent=True) or {}
        session = body.get('session') if isinstance(body, dict) else None
        with host.lock:
            if g.webui_auth_revision != host.credentials['revision']:
                return jsonify(error=OlivOS.L10NAPI.t('The password has been updated; please sign in again')), 401
            token = request.headers.get('X-Auth-Token', '')
            if not host.renew_browser_token(token):
                return jsonify(error=OlivOS.L10NAPI.t(
                    'The browser login credential has expired; '
                    'sign in again with the WebUI password'
                )), 401
            if isinstance(session, str) and session in host.sessions:
                host.sessions[session] = time.monotonic() + 12 * 3600
            else:
                session = host.new_session()
            return session_response(session, token)

    @app.post('/api/logout')
    def logout():
        body = request.get_json(silent=True) or {}
        with host.lock:
            host.sessions.pop(body.get('session'), None)
            owner = host.credential_key(request.headers.get('X-Auth-Token', ''))
            host.browser_tokens.pop(owner, None)
            host.tk_bridge.revoke(owner)
        response = jsonify(ok=True)
        response.delete_cookie(cookie_name(), path='/plugin/')
        return response

    @app.get('/api/status')
    def status():
        include_windows = request.args.get('windows') == '1'
        result = runtime_status(host, include_windows=include_windows)
        result['instance']['local_access'] = _local_update_viewer()
        return jsonify(result)

    @app.get('/api/performance/processes')
    def performance_processes():
        return jsonify(statistics_process_snapshot(host))

    @app.get('/api/performance/processes/<int:pid>')
    def performance_process_detail(pid):
        create_time = request.args.get('create_time', type=float)
        return jsonify(statistics_process_detail(host, pid, create_time))

    @app.route('/api/accounts', methods=['GET', 'POST'])
    def accounts():
        if request.method == 'GET':
            with host.lock:
                return jsonify(account_response(load_accounts(host)))
        body = request.get_json()
        if not isinstance(body, dict) or not isinstance(body.get('revision'), str):
            raise ValueError(OlivOS.L10NAPI.t('Read the account list and revision before saving'))
        with host.lock:
            parse_accounts(body, load_accounts(host))
        result, code = host.submit_accounts(body)
        return jsonify(result), code

    @app.post('/api/accounts/nicknames')
    def account_nicknames():
        with host.lock:
            token = request.headers.get('X-Auth-Token', '')
            if not host.browser_valid(token) or g.webui_auth_revision != host.credentials['revision']:
                return jsonify(error=OlivOS.L10NAPI.t('The login has expired; please sign in again')), 401
            online, _ = _account_connection_state(host)
            host._request_account_nicknames(host.credential_key(token), online)
        return jsonify(ok=True), 202

    @app.post('/api/accounts/import/preview')
    def account_import_preview():
        try:
            payload = request.get_json(silent=True)
        except RecursionError as error:
            raise ValueError(OlivOS.L10NAPI.t('Imported JSON is nested too deeply')) from error
        return jsonify(preview_import_accounts(payload))

    @app.post('/api/accounts/qqguild/qr-bind')
    def qr_bind_create():
        session = host.qr_bind_manager.create_session()
        with host.lock:
            if not host.browser_valid(request.headers['X-Auth-Token']):
                host.qr_bind_manager.cancel_session(session['bind_id'])
                return jsonify(error=OlivOS.L10NAPI.t('The login has expired; please sign in again')), 401
        return jsonify(session)

    @app.get('/api/accounts/qqguild/qr-bind/<bind_id>/qrcode')
    def qr_bind_png(bind_id):
        try:
            png = host.qr_bind_manager.get_qr_png(bind_id)
        except KeyError:
            return jsonify(error=OlivOS.L10NAPI.t('The QR code has expired; refresh')), 404
        return app.response_class(png, mimetype='image/png')

    @app.route('/api/accounts/qqguild/qr-bind/<bind_id>', methods=['GET', 'DELETE'])
    def qr_bind_result(bind_id):
        if request.method == 'DELETE':
            host.qr_bind_manager.cancel_session(bind_id)
            return jsonify(ok=True)
        result = host.qr_bind_manager.poll_session(bind_id)
        # 上游请求返回前用户可能已退出或重置密码；勿向已撤销的登录交付凭据。
        with host.lock:
            if not host.browser_valid(request.headers['X-Auth-Token']):
                return jsonify(error=OlivOS.L10NAPI.t('The login has expired; please sign in again')), 401
        return jsonify(result)

    @app.get('/api/accounts/schema')
    def schema():
        return jsonify(account_schema())

    @app.get('/api/accounts/webhook')
    def webhook():
        return jsonify(url=OlivOS.qqGuildv2WebhookServerAPI.get_qqGuildv2_webhook_listen_url(
            request.args.get('id', '')),
            certdir=OlivOS.qqGuildv2WebhookServerAPI.get_qqGuildv2_webhook_server_conf().get('certdir', './conf/ssl'))

    @app.get('/api/logs')
    def logs():
        try:
            limit = max(1, min(int(request.args.get('tail', host.limit)), host.limit))
            level = parse_log_levels(request.args.get('level', ''))
        except ValueError as error:
            raise ValueError(OlivOS.L10NAPI.t('Log level and limit must be integers')) from error
        with host.lock:
            items = host.snapshot('logs', level=level)[-limit:]
            cursor = host.sequence
        if not items:
            items = log_tail(host.root / 'logfile/OlivOS_logfile_unity.log', limit, level)
            for item in items:
                item['op_text'] = OlivOS.diagnoseAPI.format_log_message(item['text'], 'op')
                item['cq_text'] = OlivOS.diagnoseAPI.format_log_message(item['text'], 'cq')
        return jsonify(items=items, cursor=cursor, limit=host.limit)

    @app.route('/api/logs/display', methods=['GET', 'PUT'])
    def log_display():
        if request.method == 'PUT':
            body = request.get_json(silent=True)
            mode = body.get('format') if isinstance(body, dict) else None
            OlivOS.diagnoseAPI.save_log_display_mode(mode, host.root)
        return jsonify(format=OlivOS.diagnoseAPI.load_log_display_mode(host.root))

    @app.get('/api/terminals')
    def terminals():
        with host.lock:
            return jsonify(items=[{'model': model, 'hash': bot_hash, 'id': str(host.accounts[bot_hash].id),
                                   'qrcode': bool(data.get('qrcode')), 'qrcode_time': data.get('qrcode_time'),
                                   'qrcode_url': data.get('qrcode_url')}
                                  for (model, bot_hash), data in host.terminals.items()
                                  if bot_hash in host.accounts and host.accounts[bot_hash].enable])

    @app.get('/api/terminal/<model>/<bot_hash>/qrcode')
    def qrcode(model, bot_hash):
        with host.lock:
            terminal = host.terminals.get((model, bot_hash), {})
            path = terminal.get('qrcode')
        if not path or not Path(path).is_file() or Path(path).stat().st_size > 4 * 1024 * 1024:
            abort(404)
        if Path(path).suffix.lower() not in ('.png', '.jpg', '.jpeg', '.gif', '.bmp'):
            abort(404)
        return send_file(path)

    @app.get('/api/plugins')
    def plugins():
        document, error = load_plugin_priority_document(host)
        with host.lock:
            payload = {
                'shallow_plugin_data_dict': host.plugins,
                'shallow_plugin_order_list': host.plugin_order,
                'shallow_plugin_priority_dict': host.plugin_priority,
                'shallow_plugin_source_dict': host.plugin_sources,
                'shallow_plugin_shadowed_list': host.plugin_shadowed,
                'shallow_plugin_webui_list': host.plugin_pages,
                'revision': plugin_priority_revision(document) if document is not None else None,
                'priority_error': error,
            }
        return jsonify(payload)

    @app.get('/api/plugins/schedule')
    def plugin_schedule():
        settings = OlivOS.scheduleAPI.read_settings(host.root)
        with host.lock:
            active = host.plugin_schedule_status
        return jsonify(settings=settings, active=active, choices=OlivOS.scheduleAPI.timezone_choices())

    @app.put('/api/plugins/schedule')
    def save_plugin_schedule():
        body = request.get_json()
        if not isinstance(body, dict) or not isinstance(body.get('revision'), str):
            raise ValueError(OlivOS.L10NAPI.t('Read the scheduled task timezone before saving'))
        with host.lock:
            if g.webui_auth_revision != host.credentials['revision']:
                abort(401)
            try:
                settings = OlivOS.scheduleAPI.save_settings(host.root, body.get('timezone'), body['revision'])
            except OlivOS.scheduleAPI.ScheduleConflict as error:
                return jsonify(error=str(error)), 409
            except OSError:
                return jsonify(error=OlivOS.L10NAPI.t(
                    'Failed to save the scheduled task timezone; check file permissions and disk space'
                )), 500
            active = host.plugin_schedule_status
        return jsonify(settings=settings, active=active, choices=OlivOS.scheduleAPI.timezone_choices())

    tkBridgeAPI.register_routes(host)
    pluginFileAPI.register_routes(host)

    @app.put('/api/plugins/priority')
    def plugin_priority():
        body = request.get_json()
        if not isinstance(body, dict) or not isinstance(body.get('revision'), str):
            raise ValueError(OlivOS.L10NAPI.t('Read the plugin list and revision before saving'))
        changes = body.get('plugins')
        if not isinstance(changes, dict) or not changes:
            raise ValueError(OlivOS.L10NAPI.t('There are no priority changes to save'))
        for namespace, priority in changes.items():
            if not isinstance(namespace, str) or not namespace:
                raise ValueError(OlivOS.L10NAPI.t('Invalid plugin namespace'))
            if priority is not None and (
                type(priority) is not int or not 0 <= priority <= PLUGIN_PRIORITY_LIMIT
            ):
                raise ValueError(OlivOS.L10NAPI.t('Priority must be a non-negative integer'))
        document, error = load_plugin_priority_document(host)
        if document is None:
            return jsonify(error=error), 409
        if body['revision'] != plugin_priority_revision(document):
            return jsonify(error=OlivOS.L10NAPI.t(
                'Plugin priorities were changed by another window; refresh and retry'
            )), 409
        entries = document['plugins']
        for namespace, priority in changes.items():
            if priority is None:
                entries.pop(namespace, None)
                continue
            entry = entries.get(namespace)
            if isinstance(entry, dict):
                entry['priority'] = priority
            else:
                entries[namespace] = {'priority': priority}
        save_plugin_priority_document(host, document)
        host.send_control('send', {
            'target': {'type': 'plugin', 'fliter': 'control_only'},
            'data': {'action': 'plugin_priority_reload'},
        })
        return jsonify(ok=True, revision=plugin_priority_revision(document))

    @app.get('/api/plugins/accounts')
    def plugin_accounts_get():
        with host.lock:
            document, error = load_plugin_accounts_document(host)
            loaded_accounts = load_accounts(host)
            nicknames = host._account_nickname_snapshot()
        accounts_list = [
            {
                'hash': bot_hash,
                'id': str(bot.id),
                'platform': bot.platform['platform'],
                'sdk': bot.platform['sdk'],
                'model': bot.platform['model'],
                'enable': bool(getattr(bot, 'enable', True)),
                'nickname': nicknames.get(bot_hash) or None,
            }
            for bot_hash, bot in loaded_accounts.items()
        ]
        plugins_payload = {}
        if document is not None:
            for namespace, entry in document.get('plugins', {}).items():
                disabled = entry.get('disabled_accounts')
                if isinstance(disabled, list):
                    items = list(dict.fromkeys(disabled))
                    if items:
                        plugins_payload[namespace] = {'disabled_accounts': items}
        return jsonify(
            revision=plugin_accounts_revision(document) if document is not None else None,
            plugins=plugins_payload,
            accounts=accounts_list,
            accounts_error=error,
        )

    @app.put('/api/plugins/accounts')
    def plugin_accounts_put():
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or not isinstance(body.get('revision'), str):
            raise ValueError(OlivOS.L10NAPI.t('Read the plugin accounts config and revision before saving'))
        changes = body.get('plugins')
        if not isinstance(changes, dict) or not changes:
            raise ValueError(OlivOS.L10NAPI.t('There are no plugin account changes to save'))
        reload_plugins_flag = body.get('reload', False)
        if not isinstance(reload_plugins_flag, bool):
            raise ValueError(OlivOS.L10NAPI.t('reload must be a boolean'))
        normalized_changes = {}
        for namespace, entry in changes.items():
            if not isinstance(namespace, str) or not namespace:
                raise ValueError(OlivOS.L10NAPI.t('Invalid plugin namespace'))
            if not isinstance(entry, dict) or not isinstance(entry.get('disabled_accounts'), list):
                raise ValueError(OlivOS.L10NAPI.t('disabled_accounts must be a list of account hashes'))
            deduped = []
            seen = set()
            for item in entry['disabled_accounts']:
                if not isinstance(item, str) or not PLUGIN_ACCOUNT_HASH_RE.fullmatch(item):
                    raise ValueError(OlivOS.L10NAPI.t('Invalid account hash'))
                if item not in seen:
                    seen.add(item)
                    deduped.append(item)
            normalized_changes[namespace] = deduped
        with host.lock:
            document, error = load_plugin_accounts_document(host)
            if document is None:
                return jsonify(error=error), 409
            if body['revision'] != plugin_accounts_revision(document):
                return jsonify(error=OlivOS.L10NAPI.t(
                    'Plugin account settings were changed by another window; refresh and retry'
                )), 409
            entries = document['plugins']
            for namespace, deduped in normalized_changes.items():
                if not deduped:
                    entries.pop(namespace, None)
                    continue
                existing = entries.get(namespace)
                if isinstance(existing, dict):
                    existing['disabled_accounts'] = deduped
                else:
                    entries[namespace] = {'disabled_accounts': deduped}
            try:
                save_plugin_accounts_document(host, document)
            except OSError:
                return jsonify(error=OlivOS.L10NAPI.t(
                    'Failed to save plugin account settings; check file permissions and disk space'
                )), 500
            new_revision = plugin_accounts_revision(document)
        try:
            host.send_control('send', {
                'target': {'type': 'plugin', 'fliter': 'control_only'},
                'data': {'action': 'plugin_accounts_reload'},
            })
        except (RuntimeError, queue.Full) as error:
            host.log(3, OlivOS.L10NAPI.t(
                'Plugin account settings were saved to disk, but notifying the plugin loader failed: {0}',
                str(error),
            ))
            return jsonify(
                error=OlivOS.L10NAPI.t(
                    'Plugin account settings were saved to disk, '
                    'but notifying the plugin loader failed; reload plugins manually'
                ),
                revision=new_revision,
                saved=True,
                reload_sent=False,
            ), 503
        response_payload = {'ok': True, 'revision': new_revision}
        if reload_plugins_flag:
            started_at = time.time()
            try:
                host.send_control('restart_send', {'type': 'plugin', 'started_at': started_at})
            except (RuntimeError, queue.Full) as error:
                host.log(3, OlivOS.L10NAPI.t(
                    'Plugin account settings were saved to disk, but requesting a plugin reload failed: {0}',
                    str(error),
                ))
                return jsonify(
                    error=OlivOS.L10NAPI.t(
                        'Plugin account settings were saved to disk, '
                        'but requesting a plugin reload failed; reload plugins manually'
                    ),
                    revision=new_revision,
                    saved=True,
                    reload_sent=False,
                ), 503
            response_payload['reload'] = True
            response_payload['started_at'] = started_at
        return jsonify(response_payload)

    @app.post('/api/plugins/open')
    def open_plugins():
        # 固定打开插件目录，不接受客户端路径，避免越界读取宿主文件系统。
        directory = (host.root / 'plugin/app').resolve()
        if not directory.is_dir():
            raise ValueError(OlivOS.L10NAPI.t('The plugin directory does not exist'))
        try:
            open_directory(directory)
        except OSError as error:
            # 回传真实原因，避免落到「无法读取文件」这个与打开目录无关的通用处理器
            return jsonify(error=str(error)), 500
        return jsonify(ok=True, path=str(directory))

    @app.post('/api/plugins/reload')
    def reload_plugins():
        started_at = time.time()
        host.send_control('restart_send', {'type': 'plugin', 'started_at': started_at})
        return jsonify(ok=True, started_at=started_at), 202

    @app.post('/api/plugin_event')
    def plugin_event():
        body = request.get_json()
        if not isinstance(body, dict):
            raise ValueError(OlivOS.L10NAPI.t('The plugin event must be an object'))
        namespace, event = body.get('namespace'), body.get('event')
        if not isinstance(namespace, str) or namespace not in host.plugins:
            raise ValueError(OlivOS.L10NAPI.t('The plugin does not exist'))
        if not isinstance(event, str) or not event or len(event) > 256:
            raise ValueError(OlivOS.L10NAPI.t('Invalid event name'))
        data = {'action': 'plugin_menu', 'namespace': namespace, 'event': event}
        if 'session' in body:
            if not host.session_valid(body['session']):
                abort(401)
            request_id = body.get('request_id', '')
            if not isinstance(request_id, str) or len(request_id) > 128:
                raise ValueError(OlivOS.L10NAPI.t('Invalid request_id'))
            data['webui'] = {'session': body['session'], 'request_id': request_id, 'payload': body.get('payload')}
        host.send_control('send', {'target': {'type': 'plugin', 'fliter': 'rx_only'}, 'data': data})
        return jsonify(ok=True), 202

    @app.delete('/api/themes/<theme_id>')
    def delete_theme(theme_id):
        if not isinstance(theme_id, str) or not themeBundleAPI.THEME_ID_RE.match(theme_id):
            abort(404)
        if theme_id in themeBundleAPI.builtin_theme_ids():
            raise ValueError(OlivOS.L10NAPI.t('The built-in theme cannot be deleted'))
        try:
            themeAPI.uninstall(theme_id, force=True, root=getattr(host, 'root', None))
        except themeAPI.ThemeAPIError as error:
            raise ValueError(str(error)) from error
        host.publish('events', {'type': 'themes', 'operation': 'delete', 'theme_id': theme_id})
        return jsonify(ok=True, theme_id=theme_id)

    @app.get('/plugin/<namespace>/', defaults={'filename': 'index.html'})
    @app.get('/plugin/<namespace>/<path:filename>')
    def plugin_file(namespace, filename):
        with host.lock:
            directory = host.plugin_roots.get(namespace)
            if not directory or not resourceAPI.valid_namespace(namespace):
                abort(404)
            root = Path(directory)
            # 插件目录本身允许是链接（开发期 junction 到仓库），缓存目录必须全程真实。
            if not (resourceAPI.mounted(root, host.root / 'plugin/app', linked_root=True)
                    or resourceAPI.mounted(root, host.root / resourceAPI.CACHE_PATH / namespace)):
                abort(404)
            resources = host.plugin_webui_paths.get(namespace, [])
            try:
                name = resourceAPI.relative_path(filename)
                if not resourceAPI.allows(name, resources):
                    abort(404)
                path = resourceAPI.safe_path(root, name)
                if not within(path, root) or not path.is_file():
                    abort(404)
                # 在切换挂载与回收旧缓存之前打开响应文件。
                response = send_from_directory(str(root), name)
                response.direct_passthrough = False
                response.call_on_close(host.prune_plugin_cache)
                return response
            except (OSError, ValueError, RuntimeError):
                abort(404)

    def queue_update(action, attempt_id=None, **fields):
        request_id = attempt_id if attempt_id is not None else secrets.token_hex(16)
        started_at = time.time()
        host.send_control(action, dict(fields, request_id=request_id, started_at=started_at))
        return jsonify(ok=True, request_id=request_id, started_at=started_at), 202

    @app.get('/api/update/settings')
    def update_settings():
        return jsonify(OlivOS.updateAPI.update_settings(host.root))

    @app.put('/api/update/settings')
    def set_update_channel():
        body = request.get_json(silent=True)
        channel = body.get('channel') if isinstance(body, dict) else None
        if channel not in ('latest', 'beta'):
            raise ValueError(OlivOS.L10NAPI.t('Invalid update channel'))
        return queue_update('update_channel', channel=channel)

    @app.post('/api/update/check')
    def update_check():
        return queue_update('update_check')

    @app.post('/api/update/install')
    def update_install():
        body = request.get_json(silent=True)
        candidate_id = body.get('candidate_id') if isinstance(body, dict) else None
        if not isinstance(candidate_id, str) or not candidate_id.strip():
            raise ValueError(OlivOS.L10NAPI.t('Invalid update candidate'))
        attempt_id = body.get('attempt_id')
        if 'attempt_id' in body and (not isinstance(attempt_id, str) or not re.fullmatch(r'[0-9a-f]{32}', attempt_id)):
            raise ValueError(OlivOS.L10NAPI.t('Invalid update attempt'))
        source = 'webui_local' if _local_update_viewer() else 'webui_remote'
        return queue_update('update_install', attempt_id=attempt_id, candidate_id=candidate_id, source=source)

    @app.post('/api/update/cancel')
    def cancel_update():
        body = request.get_json(silent=True)
        if (not isinstance(body, dict) or not isinstance(body.get('request_id'), str) or not body['request_id']
                or type(body.get('started_at')) not in (int, float)):
            raise ValueError(OlivOS.L10NAPI.t('Invalid update attempt'))
        with host.lock:
            # 只接受主控已确认的本次安装；同一个标签页重试也不能取消后续任务。
            operation = host.instance_operation or {}
            if (operation.get('operation') != 'update'
                    or operation.get('phase') not in ('preparing', 'cancelling', 'saving')
                    or operation.get('request_id') != body['request_id']
                    or operation.get('started_at') != body['started_at']):
                return jsonify(error=OlivOS.L10NAPI.t('This update can no longer be stopped.'),
                               code='update_inactive'), 409
            if operation['phase'] != 'cancelling':
                host.send_control('update_cancel', {'request_id': operation['request_id'],
                                                    'started_at': operation['started_at']})
        return jsonify(ok=True), 202

    @app.post('/api/restart')
    def restart_total():
        with host.lock:
            instance = instance_status(host)
            if not instance.get('restart_supported'):
                return jsonify(error=OlivOS.L10NAPI.t('Restart requires the OlivOS launcher'),
                               code='restart_unsupported'), 409
            if not instance.get('ready'):
                return jsonify(error=OlivOS.L10NAPI.t('OlivOS is initializing; try again shortly'),
                               code='instance_initializing'), 409
            phase = (host.instance_operation or {}).get('phase')
            if phase in ('pending', 'preparing', 'cancelling', 'saving', 'stopping'):
                return jsonify(error=OlivOS.L10NAPI.t('OlivOS is already restarting or updating'),
                               code='instance_busy'), 409
            started_at = time.time()
            host.send_control('restart_total', {'started_at': started_at})
            host.instance_operation = {'operation': 'restart', 'phase': 'pending', 'started_at': started_at}
        return jsonify(ok=True, started_at=started_at, save_timeout=instance['save_timeout'],
                       recovery_timeout=instance['recovery_timeout']), 202

    @app.post('/api/exit')
    def exit_total():
        host.send_control('exit_total', host.Proc_name)
        return jsonify(ok=True), 202

    pluginMarketAPI.register_routes(host)
    settingsAPI.register_routes(host)
