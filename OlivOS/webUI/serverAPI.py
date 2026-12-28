# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/webUI/serverAPI.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   None
'''

# Control 总线订阅者；Flask REST 与 WebSocket 共用一个监听端口。

import asyncio
import copy
import errno
import hashlib
import io
import json
import os
import queue
import secrets
import tempfile
import threading
import time
from collections import OrderedDict, deque
from pathlib import Path

from aiohttp import WSMsgType, web
import psutil
from flask import Flask, g, request
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Response

import OlivOS
from OlivOS.core.core import accountAPI

from . import assetAPI, authAPI, localAPI, pageAPI, pluginFileAPI, resourceAPI, tkBridgeAPI
from OlivOS.core.L10N import L10NAPI
BUFFER_LIMIT = 500
HTTP_BODY_LIMIT = 10 * 1024 * 1024
UPLOAD_BODY_LIMIT = 100 * 1024 * 1024
# 插件页面 iframe 保活数量上限：实测每个约 11MB，首个会拉起独立渲染进程（约 90MB）
PLUGIN_PAGE_CACHE = 10
PLUGIN_PAGE_CACHE_MAX = 20
_NICKNAME_QUEUE_LIMIT = 128
_NICKNAME_TIMEOUT = 60
_NICKNAME_REFRESH = 300
_NICKNAME_STALE_RETRIES = 3
_NICKNAME_RETRY_DELAY = 2
TERMINAL_TYPES = {
    'napcat': 'napcat_lib_exe_model',
    'gocqhttp': 'gocqhttp_lib_exe_model',
    'walleq': 'walleq_lib_exe_model',
    'cwcb': 'cwcb_lib_exe_model',
    'opqbot': 'opqbot_lib_exe_model',
    'virtual_terminal': 'terminal_link',
}
DEFAULT_SERVER = {
    'auto': False, 'type': 'http', 'host': '127.0.0.1', 'port': 20480,
    'token_path': './conf/webui_token.txt', 'static_path': './data/webui/static', 'buffer_limit': BUFFER_LIMIT,
    'auth_path': './conf/webui_auth.json',
    'plugin_page_cache': PLUGIN_PAGE_CACHE,
}
ACTIVE_LISTENERS = {}


def port_unavailable(error):
    """判断绑定失败是否只表示该端口不可用，可以顺延到下一个端口。"""
    if error.errno in (errno.EADDRINUSE, 10048):
        return True
    # Windows 对系统保留端口或被独占绑定的端口返回 WSAEACCES，而不是 WSAEADDRINUSE。
    return os.name == 'nt' and (error.errno == errno.EACCES or getattr(error, 'winerror', None) == 10013)


def apply_environment_config(config):
    """环境变量覆盖监听配置，仅影响当前进程，不写回配置文件。"""
    host = os.environ.get('OLIVOS_WEBUI_HOST')
    if isinstance(host, str) and host.strip():
        config['host'] = host.strip()

    port = os.environ.get('OLIVOS_WEBUI_PORT')
    if port is not None:
        try:
            port_value = int(port)
        except (TypeError, ValueError):
            port_value = None
        if port_value is not None and 0 <= port_value <= 65535:
            config['port'] = port_value
    return config


def _runtime_password_display(runtime):
    """从运行期组件中取原生 GUI 的密码展示入口；没有原生界面时返回 None。"""
    for proc in (runtime or {}).values():
        display = getattr(proc, 'request_webui_password', None)
        if callable(display):
            return display
    return None


class server(OlivOS.API.Proc_templet):
    def __init__(self, Proc_name='OlivOS_webUI', scan_interval=0.02, dead_interval=1,
                 rx_queue=None, tx_queue=None, control_queue=None, logger_proc=None,
                 bot_info_dict=None, server_conf=None, account_path='./conf/account.json',
                 runtime=None, root_path=None, boot_config=None, startup_boot_config=None,
                 basic_conf_path='./conf/basic.json', patch_conf_path='./conf/config.json'):
        super().__init__(Proc_name, 'webUI', scan_interval, dead_interval, rx_queue, tx_queue,
                         control_queue, logger_proc)
        self.root = Path(root_path or os.getcwd()).resolve()
        self.config = apply_environment_config(dict(DEFAULT_SERVER, **(server_conf or {})))
        self.configured_port = int(self.config['port'])
        self.account_path = self.root / account_path
        self.basic_conf_path = (
            Path(basic_conf_path) if Path(basic_conf_path).is_absolute()
            else self.root / basic_conf_path
        )
        self.patch_conf_path = (
            Path(patch_conf_path) if Path(patch_conf_path).is_absolute()
            else self.root / patch_conf_path
        )
        self.runtime = runtime if runtime is not None else {}
        self.boot_config = boot_config if boot_config is not None else {}
        self.startup_boot_config = (
            startup_boot_config if startup_boot_config is not None else self.boot_config
        )
        self.started_at = time.monotonic()
        self.instance_id = secrets.token_hex(16)
        self.lock = threading.RLock()
        self.plugin_fs_lock = threading.RLock()
        self.plugin_stage = pluginFileAPI.StageStore(self.root)
        self.tk_bridge = tkBridgeAPI.WebBridge(self)
        self.qr_bind_manager = OlivOS.qqGuildv2QrBindAPI.QrBindManager()
        self.accounts = copy.deepcopy(bot_info_dict or {})
        self._account_nicknames = {}
        self._nickname_queue = OrderedDict()
        self._nickname_pending = None
        self.limit = max(8, min(int(self.config['buffer_limit']), 4096))
        # 配置写坏时退回默认值，避免 WebUI 连带整个实例启动失败
        try:
            plugin_page_cache = int(self.config['plugin_page_cache'])
        except (TypeError, ValueError):
            plugin_page_cache = PLUGIN_PAGE_CACHE
        self.plugin_page_cache = max(1, min(plugin_page_cache, PLUGIN_PAGE_CACHE_MAX))
        self.streams = {'logs': deque(maxlen=self.limit), 'events': deque(maxlen=self.limit)}
        self.log_levels = {level: deque(maxlen=self.limit) for level in OlivOS.diagnoseAPI.level_dict}
        self.sequence = 0
        self.terminals = {}
        self.plugins = {}
        self.plugin_order = []
        self.plugin_priority = {}
        self.plugin_sources = {}
        self.plugin_shadowed = []
        self.plugin_files_changed_at = 0
        self.plugin_schedule_status = None
        self.plugin_pages = []
        self.plugin_roots = {}
        self.plugin_webui_paths = {}
        self.retired_plugin_roots = set()
        self.update_available = False
        self.instance_operation = None
        self.update_state = None
        self.update_sample_at = 0
        self.pending = {}
        self.sessions = {}
        self.browser_tokens = OrderedDict()
        self.login_tickets = OrderedDict()
        self.failures = OrderedDict()
        self.stop_event = threading.Event()
        self.ready = threading.Event()
        self.error = None
        self.listen_path = self.root / 'data/webui/listen.json'
        self.loop = None
        self.sockets = set()
        self.local_manager = None
        self.credentials = None
        password_display = _runtime_password_display(self.runtime)
        try:
            if password_display is None:
                self.credentials = authAPI.initialize(self.root, self.config)
            else:
                self.credentials = authAPI.initialize(
                    self.root, self.config, password_display=password_display)
        except ValueError as error:
            self.error = L10NAPI.t(
                'WebUI auth initialization failed: {0}; other components will continue',
                str(error),
            )
            authAPI.report_runtime_failure('webUI.auth')
        except OSError as error:
            detail = str(error).strip()
            if detail:
                self.error = L10NAPI.t(
                    'WebUI auth initialization failed: {0}; check auth file permissions or run --reset-webui-password; other components will continue',  # noqa: E501
                    detail,
                )
            else:
                self.error = L10NAPI.t('WebUI auth initialization failed; check auth file permissions or run --reset-webui-password; other components will continue')  # noqa: E501
            authAPI.report_runtime_failure('webUI.auth')
        static_override = os.environ.get('OLIVOS_WEBUI_STATIC')
        if static_override:
            self.static_path = Path(static_override).resolve()
            try:
                self.static_assets = assetAPI.load(self.static_path)
            except ValueError as exc:
                raise ValueError(L10NAPI.t('The frontend asset manifest is missing from OLIVOS_WEBUI_STATIC')) from exc
        else:
            bundled_static = Path(__file__).resolve().parent / 'static'
            try:
                bundled_assets = assetAPI.load(bundled_static)
            except ValueError:
                bundled_assets = None
            if bundled_assets is not None and not assetAPI.missing(bundled_static, bundled_assets):
                # 源码形态直接服务仓库前端资源，避免吃到过期的嵌入 blob。
                self.static_path = bundled_static
                self.static_assets = bundled_assets
            else:
                from . import staticData
                self.static_path = staticData.releaseBase64Data(self.root / self.config['static_path'])
                self.static_assets = assetAPI.load(self.static_path)
        incomplete = assetAPI.missing(self.static_path, self.static_assets)
        if incomplete:
            prefix = L10NAPI.t('Frontend assets are missing from OLIVOS_WEBUI_STATIC') if static_override else L10NAPI.t('WebUI frontend assets are incomplete')  # noqa: E501
            raise ValueError(L10NAPI.t('{0}: {1}', prefix, ', '.join(incomplete)))
        self.app = Flask(__name__, static_folder=None)
        self.app.config['MAX_CONTENT_LENGTH'] = UPLOAD_BODY_LIMIT

        @self.app.before_request
        def select_request_language():
            # 浏览器语言只影响本次 HTTP 请求的提示文本，不改变进程级配置。
            requested = request.headers.get('X-OlivOS-Language')
            if requested not in L10NAPI.available_languages():
                requested = request.accept_languages.best_match(L10NAPI.available_languages())
            g.olivos_language_token = L10NAPI.use_request_language(requested)

        @self.app.teardown_request
        def restore_process_language(_error):
            L10NAPI.reset_request_language(g.pop('olivos_language_token', None))

        pageAPI.register_routes(self)

    def authenticate(self, token, address, origin=None, host=None, password=None, ticket=None):
        """来源不限；密码只在登录时验证，API/WS 只接受本次运行签发的凭据。"""
        now = time.monotonic()
        with self.lock:
            # 旧页面恢复连接会并发发送运行期凭据；失效仅需重新登录，不能累加密码错误。
            # 请求若同时提交密码/一次性凭证，仍执行下面的正常认证限流。
            if (password is None and ticket is None and isinstance(token, str)
                    and token.startswith('webui.') and not self.browser_valid(token)):
                return 401
            attempts = self.failures.get(address, deque())
            while attempts and now - attempts[0] > 60:
                attempts.popleft()
            if len(attempts) >= 10:
                return 429
            if self.credentials is None:
                return 401
            valid = self.browser_valid(token)
            if password is not None:
                valid = authAPI.verify(password, self.credentials)
            elif ticket is not None:
                key = self.credential_key(ticket)
                valid = self.login_tickets.pop(key, 0) > now
            if valid:
                self.failures.pop(address, None)
                return 200
            attempts.append(now)
            self.failures[address] = attempts
            self.failures.move_to_end(address)
            while len(self.failures) > 1024:
                self.failures.popitem(last=False)
            return 401

    @staticmethod
    def authentication_error(status, token=''):
        if status == 429:
            return L10NAPI.t('Too many attempts; try again in one minute')
        if not token:
            return L10NAPI.t('No login credential was provided; enter the WebUI password and retry')
        if token.startswith('webui.'):
            return L10NAPI.t('The browser login credential has expired; sign in again with the WebUI password')
        return L10NAPI.t('The login credential is invalid; please sign in again')

    @staticmethod
    def credential_key(value):
        return hashlib.sha256(value.encode('utf-8')).hexdigest() if isinstance(value, str) else ''

    def browser_valid(self, token):
        return self.browser_tokens.get(self.credential_key(token), 0) > time.monotonic()

    def new_browser_token(self):
        now = time.monotonic()
        self.browser_tokens = OrderedDict((key, expiry) for key, expiry in self.browser_tokens.items() if expiry > now)
        while len(self.browser_tokens) >= 128:
            self.browser_tokens.popitem(last=False)
        token = 'webui.' + secrets.token_urlsafe(32)
        self.browser_tokens[self.credential_key(token)] = now + 12 * 3600
        return token

    def renew_browser_token(self, token):
        """续期同时刷新淘汰顺序，避免长期活跃的凭据被容量挤出缓存。"""
        key = self.credential_key(token)
        if key not in self.browser_tokens:
            return False
        self.browser_tokens[key] = time.monotonic() + 12 * 3600
        self.browser_tokens.move_to_end(key)
        return True

    async def _close_sockets(self, sockets, *, code=1000, message=b'', timeout=2.0):
        # 并发关闭并设置超时；超时取消时 aiohttp 会直接关闭底层 transport，避免串行阻塞停机。
        targets = list(sockets)
        if not targets:
            return
        await asyncio.gather(
            *(asyncio.wait_for(socket.close(code=code, message=message), timeout=timeout)
              for socket in targets),
            return_exceptions=True,
        )

    async def close_authenticated_sockets(self, sockets=None):
        await self._close_sockets(
            self.sockets if sockets is None else sockets,
            code=1008,
            message=b'Login expired',
        )

    def reset_password(self, record):
        with self.lock:
            authAPI.reset_offline(self.root, self.config, record)
            self.credentials = record
            self.browser_tokens.clear()
            self.sessions.clear()
            self.login_tickets.clear()
            self.failures.clear()
            # 在锁内快照要撤销的连接：重置后新建的登录不会被误关。
            retired = list(self.sockets)
            self.sockets.clear()
            self.tk_bridge.revoke()
        self.qr_bind_manager.cancel_all()
        if retired and self.loop and self.loop.is_running():
            try:
                # 本机管理线程等待连接关闭确认后，才向终端/托盘报告操作完成。
                asyncio.run_coroutine_threadsafe(
                    self.close_authenticated_sockets(retired), self.loop
                ).result(timeout=5)
            except (TimeoutError, RuntimeError):
                # 密码与登录状态已经提交，关连接慢只是收尾不及时，不能报成重置失败。
                self.log(3, L10NAPI.t('Timed out closing old WebUI connections; the password was updated'))
        self.log(2, L10NAPI.t('The WebUI password was updated locally; existing logins are invalid'))

    def local_action(self, message):
        if message.get('action') == 'reset':
            self.reset_password(authAPI.validate_record(message.get('record')))
            return {}
        if message.get('action') == 'open':
            with self.lock:
                now = time.monotonic()
                self.login_tickets = OrderedDict((key, expiry) for key, expiry in self.login_tickets.items()
                                                 if expiry > now)
                while len(self.login_tickets) >= 32:
                    self.login_tickets.popitem(last=False)
                ticket = secrets.token_urlsafe(32)
                self.login_tickets[self.credential_key(ticket)] = now + 60
                return {'url': listener_url(self.config) + '/#login_ticket=' + ticket}
        raise ValueError(L10NAPI.t('Unknown local management operation'))

    def log_access(self, method, route, status, address, started_at, error=None, origin=None, host=None):
        if status < 400:
            return
        # 只记录路由模板，不记录请求正文、查询参数、认证头或 Cookie。
        entry = {'method': method, 'route': route, 'status': status, 'remote': address,
                 'duration_ms': round((time.monotonic() - started_at) * 1000, 2)}
        if error:
            entry['error'] = error
        self.log(3, 'WebUI HTTP ' + json.dumps(entry, ensure_ascii=False))

    def new_session(self):
        with self.lock:
            now = time.monotonic()
            self.sessions = {key: expiry for key, expiry in self.sessions.items() if expiry > now}
            if len(self.sessions) >= 128:
                self.sessions.pop(next(iter(self.sessions)))
            session = secrets.token_urlsafe(32)
            self.sessions[session] = now + 12 * 3600
            return session

    def session_valid(self, session):
        with self.lock:
            return self.sessions.get(session, 0) > time.monotonic()

    def update_snapshot(self):
        with self.lock:
            state = self.update_state
            if state and state.get('speed_bps') and time.monotonic() - self.update_sample_at >= 3:
                return dict(state, speed_bps=0)
            return state

    def _record_update(self, event):
        # 与事件共用序号和锁。只有主控已接受的安装能开始新任务，旁路检查、忙碌拒绝不能抢占它。
        request_id = event.get('request_id')
        if not request_id:
            return
        phase = event.get('phase') if event.get('operation') == 'update' else None
        current = self.update_state
        if phase == 'preparing':
            current = {'request_id': request_id, 'instance_id': self.instance_id, 'source': event.get('source'),
                       'started_at': event.get('started_at')}
        elif not current or current['request_id'] != request_id or current['status'] == 'cancelled':
            return
        elif event.get('started_at') is not None and event['started_at'] != current['started_at']:
            return
        elif current['status'] == 'cancelling' and phase != 'cancelled':
            return
        if phase:
            status = 'checking' if phase == 'preparing' else phase
        elif event['type'] == 'update_install_result':
            if event.get('status') != 'installing' or current['status'] == 'stopping':
                return
            status = 'saving'
        elif event['type'] == 'update_progress':
            status = event['status']
            last = current['status']
            if last in ('saving', 'stopping', 'authorizing') or (last == 'preparing' and status != 'authorizing'):
                return
            if status == 'checking' and last != 'checking':
                return
            if status == 'downloading':
                attempt, downloaded = event.get('attempt'), event.get('downloaded')
                if type(attempt) is not int or attempt < 1 or type(downloaded) is not int or downloaded < 0:
                    return
                previous = current.get('attempt', 0)
                if attempt < previous or (attempt == previous and (
                        last == 'extracting' or downloaded < current.get('downloaded', 0))):
                    return
                total = event.get('total')
                if type(total) is not int or total <= 0 or downloaded > total:
                    total = None
                current = dict(current, attempt=attempt, downloaded=downloaded, total=total,
                               percent=downloaded * 100 // total if total else None,
                               speed_bps=event.get('speed_bps'))
                self.update_sample_at = time.monotonic()
        else:
            return
        fields = ('install_tag', 'channel', 'install_status', 'reason', 'save_timeout', 'recovery_timeout')
        state = dict(current, sequence=event['sequence'], status=status)
        state.update((key, event[key]) for key in fields if key in event)
        if status != 'downloading':
            state.pop('speed_bps', None)
        self.update_state = state

    def publish(self, stream, item):
        with self.lock:
            self.sequence += 1
            item = dict(item, sequence=self.sequence)
            if stream == 'events' and item.get('type') in (
                    'instance_lifecycle', 'update_progress', 'update_install_result'):
                self._record_update(item)
            self.streams.setdefault(stream, deque(maxlen=self.limit)).append(item)
            if stream == 'logs' and item.get('level', 2) in self.log_levels:
                self.log_levels[item.get('level', 2)].append(item)

    def snapshot(self, stream, since=0, session=None, level=None):
        with self.lock:
            if stream == 'logs' and level is not None:
                selected = (level,) if isinstance(level, int) else level
                source = sorted(
                    (item for value in selected for item in self.log_levels.get(value, ())),
                    key=lambda item: item['sequence'],
                )[-self.limit:]
            else:
                source = self.streams.get(stream, ())
            return [copy.deepcopy(item) for item in source
                    if item['sequence'] > since and (not item.get('session') or item['session'] == session)]

    def send_control(self, action, key=None):
        if self.Proc_info.control_queue is None:
            raise RuntimeError(L10NAPI.t('The Control bus is not ready'))
        self.Proc_info.control_queue.put(OlivOS.API.Control.packet(action, key), block=False)

    def _account_nickname_snapshot(self):
        with self.lock:
            return {bot_hash: name for bot_hash, (name, _) in self._account_nicknames.items() if name}

    def _set_runtime_accounts(self, accounts):
        # 同一 hash 可对应不同型号/凭据；只保留完全未变的账号的昵称和请求。
        pending = self._nickname_pending
        tracked = self._account_nicknames.keys() | self._nickname_queue.keys()
        if pending:
            tracked.add(pending[1].hash)
        for bot_hash in tracked:
            old, new = self.accounts.get(bot_hash), accounts.get(bot_hash)
            if old is not None and new is not None and (
                accountAPI._nickname_lookup_config(old) == accountAPI._nickname_lookup_config(new)
            ):
                if pending and pending[1] is old:
                    request_id, _, owner, deadline, attempts = pending
                    self._nickname_pending = request_id, new, owner, deadline, attempts
            else:
                previous, _ = self._account_nicknames.pop(bot_hash, ('', 0))
                if previous:
                    self._publish_account_nickname(bot_hash, '')
                self._nickname_queue.pop(bot_hash, None)
        self.accounts = accounts

    def _request_account_nicknames(self, owner, online):
        now = time.monotonic()
        pending = self._nickname_pending
        pending_hash = None
        if (pending and self.accounts.get(pending[1].hash) is pending[1]
                and self.browser_tokens.get(pending[2], 0) > now):
            pending_hash = pending[1].hash
        for bot_hash, bot in self.accounts.items():
            if len(self._nickname_queue) >= _NICKNAME_QUEUE_LIMIT and bot_hash not in self._nickname_queue:
                continue
            if (not bot.enable or bot_hash not in online or bot_hash == pending_hash
                    or now < self._account_nicknames.get(bot_hash, ('', 0))[1]):
                continue
            _, ready_at, attempts = self._nickname_queue.get(bot_hash, (owner, now, 0))
            self._nickname_queue[bot_hash] = owner, ready_at, attempts
        self._maintain_account_nicknames()

    def _maintain_account_nicknames(self):
        with self.lock:
            now = time.monotonic()
            if self._nickname_pending:
                _, bot, owner, deadline, _ = self._nickname_pending
                if now < deadline:
                    return
                self._nickname_pending = None
                if self.accounts.get(bot.hash) is bot and self.browser_tokens.get(owner, 0) > now:
                    self._cache_account_nickname(bot.hash, None, now)
            for bot_hash, (owner, ready_at, attempts) in list(self._nickname_queue.items()):
                bot = self.accounts.get(bot_hash)
                if bot is None or not bot.enable or self.browser_tokens.get(owner, 0) <= now:
                    del self._nickname_queue[bot_hash]
                    continue
                if ready_at > now:
                    continue
                request_id = secrets.token_hex(16)
                deadline = now + _NICKNAME_TIMEOUT
                try:
                    self.send_control('send', {
                        'target': {'type': 'plugin', 'fliter': 'control_only'},
                        'data': {'action': 'account_nickname_request', 'request_id': request_id, 'hash': bot_hash,
                                 'signature': accountAPI._nickname_lookup_signature(bot, request_id),
                                 'deadline': deadline},
                    })
                except (queue.Full, RuntimeError):
                    return
                del self._nickname_queue[bot_hash]
                self._nickname_pending = request_id, bot, owner, deadline, attempts
                break

    def _cache_account_nickname(self, bot_hash, name, now):
        previous = self._account_nicknames.get(bot_hash, ('', 0))[0]
        current = previous if name is None else name
        self._account_nicknames[bot_hash] = current, now + _NICKNAME_REFRESH
        if current != previous:
            self._publish_account_nickname(bot_hash, current)

    def _publish_account_nickname(self, bot_hash, name):
        self.publish('events', {'type': 'account_nicknames', 'hash': bot_hash, 'nickname': name})

    def _receive_account_nickname(self, data):
        with self.lock:
            if self._nickname_pending is None:
                return
            request_id, bot, owner, deadline, attempts = self._nickname_pending
            if data.get('request_id') != request_id or data.get('hash') != bot.hash:
                return
            self._nickname_pending = None
            now = time.monotonic()
            if (now < deadline and self.browser_tokens.get(owner, 0) > now
                    and self.accounts.get(bot.hash) is bot):
                outcome = data.get('outcome')
                if outcome == 'stale_config':
                    # 插件进程可能正在换代；不以旧进程的拒绝污染缓存，每批最多重试三次。
                    if (attempts < _NICKNAME_STALE_RETRIES and bot.hash not in self._nickname_queue
                            and len(self._nickname_queue) < _NICKNAME_QUEUE_LIMIT):
                        self._nickname_queue[bot.hash] = owner, now + _NICKNAME_RETRY_DELAY, attempts + 1
                elif outcome == 'identity_mismatch':
                    self._cache_account_nickname(bot.hash, '', now)
                else:
                    name = data.get('nickname')
                    name = name.strip()[:256] if isinstance(name, str) else ''
                    self._cache_account_nickname(bot.hash, name or None, now)
            self._maintain_account_nicknames()

    def prune_plugin_cache(self):
        with self.lock:
            if not self.retired_plugin_roots:
                return
            try:
                resourceAPI.prune_cache(self.root, self.retired_plugin_roots)
                self.retired_plugin_roots.clear()
            except (OSError, ValueError) as error:
                # Windows 正在发送的文件可能暂时占用；响应关闭后再次回收。
                self.log(3, L10NAPI.t('WebUI cache cleanup failed: {0}', error))

    def consume(self, packet):
        if not isinstance(packet, OlivOS.API.Control.packet) or packet.action != 'send':
            return
        data = (packet.key or {}).get('data', {})
        action = data.get('action')
        if action == 'logger' and data.get('event') == 'log':
            log = data.get('data', {})
            entry = log.get('data', {})
            text = log.get('str', entry.get('log_message', ''))
            self.publish('logs', {'level': entry.get('log_level', 2), 'time': entry.get('log_time'),
                                  'text': text,
                                  'op_text': OlivOS.diagnoseAPI.format_log_message(text, 'op'),
                                  'cq_text': OlivOS.diagnoseAPI.format_log_message(text, 'cq')})
        elif action == 'account_update':
            with self.lock:
                old_accounts = self.accounts
                self._set_runtime_accounts(copy.deepcopy(data.get('data', {})))
                for key in list(self.terminals):
                    bot = self.accounts.get(key[1])
                    previous = old_accounts.get(key[1])
                    if (bot is None or not bot.enable or previous is None
                            or previous.platform != bot.platform):
                        self.terminals.pop(key)
                        self.streams.pop('/'.join(key), None)
            self.publish('events', {'type': 'accounts'})
        elif action == 'update_data':
            update = data.get('data', {})
            with self.lock:
                for field, attribute in (
                    ('shallow_plugin_data_dict', 'plugins'),
                    ('shallow_plugin_order_list', 'plugin_order'),
                    ('shallow_plugin_priority_dict', 'plugin_priority'),
                    ('shallow_plugin_webui_list', 'plugin_pages'),
                ):
                    if field in update:
                        setattr(self, attribute, copy.deepcopy(update[field]))
                if not update.get('priority_only') or 'shallow_plugin_source_dict' in update:
                    self.plugin_sources = copy.deepcopy(update.get('shallow_plugin_source_dict', {}))
                if not update.get('priority_only') or 'shallow_plugin_shadowed_list' in update:
                    self.plugin_shadowed = copy.deepcopy(update.get('shallow_plugin_shadowed_list', []))
                if (update.get('ready') and not update.get('priority_only')
                        and update.get('load_started', 0) >= self.plugin_files_changed_at):
                    self.plugin_files_changed_at = 0
                roots = update.get('shallow_plugin_webui_roots', {})
                if roots or update.get('ready'):
                    self.retired_plugin_roots.update(set(self.plugin_roots.values()) - set(roots.values()))
                    self.retired_plugin_roots.difference_update(roots.values())
                    self.plugin_roots = copy.deepcopy(roots)
                    self.plugin_webui_paths = copy.deepcopy(update.get('shallow_plugin_webui_paths', {}))
                    self.prune_plugin_cache()
                if update.get('ready') is False and not update.get('priority_only'):
                    self.tk_bridge.invalidate()
                elif 'tk_bridge' in update:
                    self.tk_bridge.update(update['tk_bridge'])
            self.publish('events', {'type': 'plugins', 'ready': update.get('ready', False),
                                    'priority_only': update.get('priority_only', False),
                                    'started_at': update.get('load_started', 0)})
        elif action in TERMINAL_TYPES and data.get('hash'):
            bot_hash = data['hash']
            with self.lock:
                bot = self.accounts.get(bot_hash)
                if (bot is None or not bot.enable
                        or data.get('account_platform', bot.platform) != bot.platform):
                    return
                if data.get('event') != 'init' and (action, bot_hash) not in self.terminals:
                    return
                terminal = self.terminals.setdefault((action, bot_hash), {'model': action, 'hash': bot_hash})
                event = data.get('event')
                if event == 'qrcode':
                    path = (self.root / data.get('path', '')).resolve()
                    if not pageAPI.within(path, self.root / 'conf') and not pageAPI.within(path, self.root / 'data'):
                        return
                    terminal['qrcode'] = str(path)
                    terminal['qrcode_time'] = time.time()
                elif event == 'qrcode_url':
                    if pageAPI.safe_url(data.get('url', '')):
                        terminal['qrcode_url'] = data['url']
            if event == 'log':
                user_conf = data.get('user_conf')
                self.publish(f'{action}/{bot_hash}', {
                    'type': 'log', 'text': str(data.get('data', '')),
                    'name': data.get('name'), 'time': time.time(),
                    'user_id': user_conf.get('user_id') if isinstance(user_conf, dict) else None,
                })
            elif event in ('qrcode', 'qrcode_url', 'init'):
                self.publish('events', {'type': event, 'model': action, 'hash': bot_hash,
                                        'url': terminal.get('qrcode_url')})
        elif action == 'update_check_result':
            status = data.get('status')
            with self.lock:
                if status in ('available', 'latest', 'ahead', 'error', 'unsupported'):
                    self.update_available = status == 'available'
            fields = ('request_id', 'started_at', 'status', 'channel', 'current_tag',
                      'candidate_id', 'tag', 'install_tag', 'error')
            self.publish('events', {**{key: data[key] for key in fields
                                       if key in data and (key != 'request_id' or data[key] is not None)},
                                    'type': action})
        elif action == 'update_progress':
            fields = ('request_id', 'started_at', 'status', 'downloaded', 'total', 'attempt', 'speed_bps',
                      'install_tag', 'channel')
            self.publish('events', {**{key: data[key] for key in fields if key in data},
                                    'type': action, 'instance_id': self.instance_id})
        elif action == 'update_install_result':
            fields = ('request_id', 'started_at', 'status', 'install_tag', 'save_timeout', 'recovery_timeout')
            self.publish('events', {**{key: data[key] for key in fields if key in data},
                                    'type': action, 'instance_id': self.instance_id})
        elif action == 'instance_lifecycle':
            lifecycle = data.get('data', {})
            with self.lock:
                if lifecycle.get('reason') != 'instance_busy':
                    self.instance_operation = lifecycle
                self.publish('events', dict(lifecycle, type='instance_lifecycle'))
        elif action == 'plugin_schedule_status':
            with self.lock:
                self.plugin_schedule_status = data.get('data')
            self.publish('events', {'type': 'plugin_schedule_status'})
        elif action == 'plugin_schedule_lifecycle_rejected':
            self.publish('events', dict(data.get('data', {}), type=action))
        elif action == 'tk_bridge_status':
            self.tk_bridge.update(data.get('data'))
            self.publish('events', {'type': 'tk_bridge_status'})
        elif action == 'tk_bridge_reply':
            self.tk_bridge.receive(data)
        elif action == 'account_nickname_reply':
            self._receive_account_nickname(data)
        elif action == 'webui_reply' and self.session_valid(data.get('session')):
            self.publish('events', {'type': 'plugin_reply', 'namespace': data.get('namespace'),
                                    'request_id': data.get('request_id'), 'payload': data.get('payload'),
                                    'session': data['session']})
        elif action == 'webui_open_page' and pageAPI.safe_url(data.get('url', '')):
            self.publish('events', {'type': 'open_page', 'title': data.get('title'), 'url': data['url']})

    def on_control_rx(self, packet):
        # 常规 send 会同时进入两个队列，只有 control_only 的账号更新在这里消费。
        if (isinstance(packet, OlivOS.API.Control.packet) and isinstance(packet.key, dict)
                and packet.key.get('target', {}).get('fliter') == 'control_only'):
            self.consume(packet)

    def _cancel_pending_accounts(self):
        error = ({'error': L10NAPI.t('Timed out waiting for the account commit; refresh and verify the saved result')}, 503)  # noqa: E501
        with self.lock:
            for pending in self.pending.values():
                if pending['result'] is None:
                    pending['result'] = error
                pending['done'].set()

    def submit_accounts(self, body):
        request_id = secrets.token_hex(16)
        pending = {'body': body, 'done': threading.Event(), 'result': None}
        error = ({'error': L10NAPI.t('Timed out waiting for the account commit; refresh and verify the saved result')}, 503)  # noqa: E501
        with self.lock:
            if self.stop_event.is_set():
                return error
            self.pending[request_id] = pending
        try:
            self.send_control('webui_accounts', {'name': self.Proc_name, 'request_id': request_id})
            if not pending['done'].wait(15):
                return error
            return pending['result']
        finally:
            with self.lock:
                self.pending.pop(request_id, None)

    def commit_accounts(self, request_id, basic_models):
        """只由 boot 主循环调用，和 nativeGUI 的写操作串行。"""
        with self.lock:
            pending = self.pending.get(request_id)
            if pending is None or pending['done'].is_set():
                return
            try:
                current = pageAPI.load_accounts(self)
                if pending['body'].get('revision') != pageAPI.account_revision(current):
                    pending['result'] = ({'error': L10NAPI.t('The account was changed by another window; refresh and retry')}, 409)  # noqa: E501
                    return
                accounts = pageAPI.parse_accounts(pending['body'], current)
                accounts = OlivOS.accountAPI.accountFix(
                    basic_models, accounts, self, active_procs=self.runtime
                )
                self.account_path.parent.mkdir(parents=True, exist_ok=True)
                if self.account_path.exists():
                    backup = self.account_path.with_name(self.account_path.name + '.webui-backup')
                    backup.write_bytes(self.account_path.read_bytes())
                descriptor, temporary = tempfile.mkstemp(
                    prefix='.webui-', suffix='.json', dir=str(self.account_path.parent),
                )
                os.close(descriptor)
                try:
                    OlivOS.accountAPI.Account.save(temporary, self, accounts)
                    os.replace(temporary, self.account_path)
                finally:
                    if os.path.exists(temporary):
                        os.unlink(temporary)
                self._set_runtime_accounts(accounts)
                # 直接依次排列，避免把保存和后续协议重建拆到不同 HTTP 线程。
                self.send_control('call_account_update', {'data': accounts})
                self.send_control('call_system_stop_type_event', {'action': ['account_update']})
                self.send_control('call_system_event', {'action': ['account_update']})
                pending['result'] = (pageAPI.account_response(accounts), 200)
            except (ValueError, TypeError, KeyError) as error:
                pending['result'] = ({'error': str(error)}, 400)
            except OSError:
                pending['result'] = ({'error': L10NAPI.t('Failed to save the account file; check file permissions and disk space')}, 500)  # noqa: E501
            finally:
                pending['done'].set()

    def terminal_input(self, model, bot_hash, data):
        if (model, bot_hash) not in self.terminals or bot_hash not in self.accounts:
            raise ValueError(L10NAPI.t('The terminal does not exist'))
        if not self.accounts[bot_hash].enable:
            raise ValueError(L10NAPI.t('The account is disabled'))
        text = data.get('data')
        if not isinstance(text, str) or not text or len(text) > 8192:
            raise ValueError(L10NAPI.t('Terminal input must be 1–8192 characters'))
        packet = {'action': 'input', 'data': text}
        if model == 'virtual_terminal':
            packet['user_conf'] = data.get('user_conf') or {}
            if not isinstance(packet['user_conf'], dict):
                raise ValueError(L10NAPI.t('The virtual terminal user config must be an object'))
        self.send_control('send', {'target': {'type': TERMINAL_TYPES[model], 'hash': bot_hash,
                                              'fliter': 'rx_only'}, 'data': packet})

    async def websocket(self, request):
        started_at = time.monotonic()
        parts = request.path.strip('/').split('/')
        route = request.path if parts in (['ws', 'logs'], ['ws', 'events']) else '/ws/<subscription>'

        def reject(message, status):
            self.log_access(request.method, route, status, request.remote, started_at, message,
                            request.headers.get('Origin'), request.host)
            headers = {'Retry-After': '60'} if status == 429 else None
            return web.json_response({'error': message}, status=status, headers=headers)

        protocols = [part.strip() for part in request.headers.get('Sec-WebSocket-Protocol', '').split(',')]
        token = next((part[6:] for part in protocols if part.startswith('token.')), '')
        with self.lock:
            status = self.authenticate(token, request.remote)
            revision = self.credentials['revision'] if self.credentials else None
        if status != 200:
            return reject(self.authentication_error(status, token), status)
        session = request.query.get('session')
        level = None
        try:
            cursor = int(request.query.get('since', '0'))
            if cursor < 0:
                raise ValueError
        except ValueError:
            return reject(L10NAPI.t('The subscription cursor is invalid'), 400)
        if parts == ['ws', 'logs']:
            stream = 'logs'
            try:
                level = pageAPI.parse_log_levels(request.query.get('level', ''))
            except ValueError:
                return reject(L10NAPI.t('The log level or cursor is invalid'), 400)
        elif parts == ['ws', 'events'] and self.session_valid(session):
            stream = 'events'
        elif len(parts) == 4 and parts[:2] == ['ws', 'terminal'] and tuple(parts[2:]) in self.terminals:
            stream = '/'.join(parts[2:])
        else:
            return reject(L10NAPI.t('The subscription does not exist'), 404)
        socket = web.WebSocketResponse(protocols=['olivos'], heartbeat=30, max_msg_size=16384)
        await socket.prepare(request)
        self.log_access(request.method, route, 101, request.remote, started_at)
        with self.lock:
            valid = self.browser_valid(token) and revision == self.credentials['revision']
            if valid:
                self.sockets.add(socket)
        if not valid:
            await socket.close(code=1008, message=b'Login expired')
            return socket

        async def push():
            nonlocal cursor
            # 第一帧为历史，随后每 50ms 批量发送；慢客户端不会积累无界队列。
            first = True
            while not socket.closed:
                with self.lock:
                    valid = self.browser_valid(token)
                if not valid:
                    await socket.close(code=1008, message=b'Login expired')
                    break
                items = self.snapshot(stream, cursor, session, level)
                if items or first:
                    if items:
                        cursor = items[-1]['sequence']
                    await asyncio.wait_for(socket.send_json({
                        'type': 'history' if first else 'batch', 'items': items, 'limit': self.limit,
                    }), 10)
                    first = False
                await asyncio.sleep(0.05)

        task = asyncio.create_task(push())
        try:
            async for message in socket:
                if message.type == WSMsgType.TEXT:
                    try:
                        data = json.loads(message.data)
                        if stream in ('logs', 'events') or not isinstance(data, dict):
                            raise ValueError(L10NAPI.t('This subscription does not accept input'))
                        self.terminal_input(parts[2], parts[3], data)
                    except (ValueError, RuntimeError):
                        await socket.send_json({'type': 'error', 'error': L10NAPI.t('Terminal input is invalid or the account is disabled')})  # noqa: E501
                elif message.type == WSMsgType.ERROR:
                    break
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            self.sockets.discard(socket)
        return socket

    async def http(self, request):
        if request.path.startswith('/ws/'):
            return await self.websocket(request)
        started_at = time.monotonic()
        upload = request.method == 'POST' and request.path in (pluginFileAPI.STAGE_URL, '/api/plugin_event')
        limit = UPLOAD_BODY_LIMIT if upload else HTTP_BODY_LIMIT
        too_large = {'error': L10NAPI.t('Request body exceeds the {0} MiB limit', limit // (1024 * 1024))}
        route = request.path if upload else '<body-limit>'
        remote = getattr(request, 'remote', '')
        host_header = getattr(request, 'host', None)
        if request.content_length is not None and request.content_length > limit:
            self.log_access(request.method, route, 413, remote, started_at, too_large['error'],
                            request.headers.get('Origin'), host_header)
            return web.json_response(too_large, status=413)
        # 上传体与插件事件体超过 1 MiB 后转入临时文件，避免同时在 aiohttp 和 Flask 中缓存整份请求。
        buffer = tempfile.SpooledTemporaryFile(max_size=1024 * 1024) if upload else io.BytesIO()
        with buffer as body:
            length = 0
            async for chunk in request.content.iter_chunked(64 * 1024):
                length += len(chunk)
                if length > limit:
                    self.log_access(request.method, route, 413, remote, started_at, too_large['error'],
                                    request.headers.get('Origin'), host_header)
                    return web.json_response(too_large, status=413)
                body.write(chunk)
            body.seek(0)
            return await self._dispatch_http(request, body, length)

    async def _dispatch_http(self, request, body, length):
        # aiohttp 负责同端口 WS 握手；所有 HTTP 路由、认证和响应仍由 Flask 执行。
        builder = EnvironBuilder(path=request.path, base_url=f'{request.scheme}://{request.host}',
                                 query_string=request.query_string, method=request.method,
                                 headers=list(request.headers.items()), input_stream=body,
                                 content_length=length, environ_base={'REMOTE_ADDR': request.remote or ''})
        try:
            environ = builder.get_environ()
            # aiohttp 已移除传输分块；WSGI 必须使用重新计算的 Content-Length。
            environ.pop('HTTP_TRANSFER_ENCODING', None)
            if request.transport is not None:
                environ['olivos.tk_bridge.local'] = request.transport.get_extra_info('sockname')
                environ['olivos.tk_bridge.peer'] = request.transport.get_extra_info('peername')
            response = await asyncio.get_running_loop().run_in_executor(
                None, lambda: Response.from_app(self.app, environ, buffered=True))
            try:
                return web.Response(status=response.status_code, headers=list(response.headers.items()),
                                    body=response.get_data())
            finally:
                response.close()
        finally:
            builder.close()

    async def serve(self):
        self.loop = asyncio.get_running_loop()
        with authAPI.instance_lock(self.root):
            await self._serve_locked()

    async def _serve_locked(self):
        app = web.Application(client_max_size=UPLOAD_BODY_LIMIT)
        app.router.add_route('*', '/{path:.*}', self.http)
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        listener = None
        try:
            self.plugin_stage.clean_residue()
            self.local_manager = localAPI.LocalServer(self.root, self.local_action)
            self.local_manager.start()
            # 构造和启动之间，离线重置可能已更新凭据。
            with self.lock:
                self.credentials = authAPI.read_record(authAPI.auth_path(self.root, self.config))
            requested_port = int(self.config['port'])
            if not 0 <= requested_port <= 65535:
                raise ValueError(L10NAPI.t('The WebUI port must be between 0 and 65535'))
            for port in range(requested_port, 65536):
                site = web.TCPSite(runner, self.config['host'], port)
                try:
                    await site.start()
                    break
                except OSError as error:
                    if site in runner.sites:
                        await site.stop()
                    if not port_unavailable(error) or port == 65535:
                        raise
            self.config['port'] = runner.addresses[0][1]
            self.tk_bridge.listen(runner.addresses)
            self.listen_path.parent.mkdir(parents=True, exist_ok=True)
            listener = {
                'host': self.config['host'], 'port': self.config['port'], 'pid': os.getpid(),
                'created': psutil.Process().create_time(),
            }
            descriptor, temporary = tempfile.mkstemp(prefix='.listen-', suffix='.json', dir=self.listen_path.parent)
            try:
                with os.fdopen(descriptor, 'w', encoding='utf-8') as output:
                    json.dump(listener, output)
                os.replace(temporary, self.listen_path)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
            ACTIVE_LISTENERS[self.root] = listener
            if requested_port != self.config['port']:
                self.log(2, L10NAPI.t('WebUI listen port changed from {0} to {1}', requested_port, self.config['port']))
            self.ready.set()
            self.log(2, L10NAPI.t('WebUI started: http://{0}:{1}; auth file: {2}', self.config['host'], self.config['port'], self.config['auth_path']))  # noqa: E501
            next_bridge_maintenance = time.monotonic()
            next_stage_maintenance = next_bridge_maintenance + 30
            while not self.stop_event.is_set():
                for _ in range(256):
                    try:
                        packet = self.Proc_info.rx_queue.get_nowait()
                    except (queue.Empty, AttributeError):
                        break
                    self.consume(packet)
                now = time.monotonic()
                if now >= next_bridge_maintenance:
                    self.tk_bridge.maintain()
                    self._maintain_account_nicknames()
                    next_bridge_maintenance = now + 0.25
                if now >= next_stage_maintenance and self.plugin_fs_lock.acquire(blocking=False):
                    try:
                        self.plugin_stage.expire()
                        next_stage_maintenance = now + 30
                    finally:
                        self.plugin_fs_lock.release()
                await asyncio.sleep(self.Proc_info.scan_interval)
        finally:
            self._cancel_pending_accounts()
            self.qr_bind_manager.close()
            self.tk_bridge.stop()
            if self.local_manager is not None:
                self.local_manager.close()
                await asyncio.to_thread(self.local_manager.worker.join, 4)
            if listener is not None and ACTIVE_LISTENERS.get(self.root) == listener:
                ACTIVE_LISTENERS.pop(self.root, None)
            await self._close_sockets(list(self.sockets))
            await runner.cleanup()
            with self.plugin_fs_lock:
                self.plugin_stage.clear()
            try:
                current = json.loads(self.listen_path.read_text(encoding='utf-8'))
                if listener is not None and current == listener:
                    self.listen_path.unlink()
            except (OSError, ValueError):
                pass

    def run(self):
        if self.error is not None:
            self.log(4, self.error)
            self.ready.set()
            return
        bind_host = self.config['host']
        if bind_host not in ('127.0.0.1', 'localhost', '::1') and not bind_host.startswith('127.'):
            # 没有 TLS 终止时，绑定到非回环地址等于把密码和会话暴露在同网段上。
            self.log(3, L10NAPI.t('WebUI is bound to a non-loopback address; the password and data use plaintext HTTP; use only on a trusted network'))  # noqa: E501
        try:
            if os.name == 'nt':
                # 仅 WebUI 使用 Selector，避开 Proactor 在浏览器刷新断连时的 shutdown 异常。
                # 不修改全局事件循环策略，其他协议端继续使用自己的事件循环。
                loop = asyncio.SelectorEventLoop()
                asyncio.set_event_loop(loop)
                try:
                    loop.run_until_complete(self.serve())
                finally:
                    pending = asyncio.all_tasks(loop)
                    for task in pending:
                        task.cancel()
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                    loop.run_until_complete(loop.shutdown_asyncgens())
                    if hasattr(loop, 'shutdown_default_executor'):
                        loop.run_until_complete(loop.shutdown_default_executor())
                    asyncio.set_event_loop(None)
                    loop.close()
            else:
                asyncio.run(self.serve())
        except (OSError, ValueError) as error:
            self.error = str(error)
            self.log(4, L10NAPI.t('WebUI startup failed: {0}', self.error))
            self.ready.set()

    def on_terminate(self):
        self.stop_event.set()
        self._cancel_pending_accounts()
        self.qr_bind_manager.close()
        self.tk_bridge.stop()
        if getattr(self, 'plugin_market', None) is not None:
            self.plugin_market.shutdown()
        if self.local_manager is not None:
            self.local_manager.close()


def forward_packet(packet, proc_dict):
    """旁路分发原生 UI 数据；已有独立 WebUI 目标的消息不重复转发。"""
    if not isinstance(packet.key, dict) or packet.key.get('target', {}).get('type') != 'nativeWinUI':
        return
    if packet.key.get('data', {}).get('action') in (
            'logger', 'update_check_result', 'update_progress', 'update_install_result'):
        return
    for proc in list(proc_dict.values()):
        if getattr(proc, 'Proc_type', None) == 'webUI' and proc.Proc_info.rx_queue is not None:
            proc.Proc_info.rx_queue.put(packet, block=False)


def listener_valid(active, root):
    """只查询本机进程与监听信息，不在托盘线程发起网络请求。"""
    try:
        if not isinstance(active, dict) or not isinstance(active.get('host'), str):
            return False
        pid, port = active['pid'], active['port']
        if type(pid) is not int or type(port) is not int or not 1 <= port <= 65535:
            return False
        process = psutil.Process(pid)
        if process.create_time() != active['created']:
            return False
        if pid == os.getpid():
            return ACTIVE_LISTENERS.get(root) == active
        # 子进程中的原生界面通过操作系统确认端口仍由该进程监听。
        return any(connection.status == psutil.CONN_LISTEN and connection.laddr.port == port
                   for connection in process.connections(kind='tcp'))
    except (OSError, ValueError, KeyError, TypeError, psutil.Error):
        return False


def load_local_config(root, strict=False):
    root = Path(root)
    config = dict(DEFAULT_SERVER)
    enabled = True
    for path in ('./conf/basic.json', './conf/config.json'):
        try:
            document = json.loads((root / path).read_text(encoding='utf-8'))
            model = document.get('models', {}).get('OlivOS_webUI', {})
            config.update(model.get('server', {}))
            enabled = model.get('enable', enabled)
        except FileNotFoundError:
            continue
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            if strict:
                raise ValueError(L10NAPI.t('Unable to read the instance config; the password was not reset. Check conf/basic.json and conf/config.json')) from None  # noqa: E501
    apply_environment_config(config)
    return config, enabled


def active_listener(root):
    root = Path(root).resolve()
    try:
        active = json.loads((root / 'data/webui/listen.json').read_text(encoding='utf-8'))
        if listener_valid(active, root):
            return active
    except (OSError, ValueError, KeyError, TypeError):
        pass


def listener_url(config):
    host = config['host']
    if host == '0.0.0.0':
        host = '127.0.0.1'
    elif host == '::':
        host = '::1'
    if ':' in host and not host.startswith('['):
        host = f'[{host}]'
    return f"http://{host}:{config['port']}"


def browser_url(root_path=None):
    root = Path(root_path or os.getcwd()).resolve()
    config, enabled = load_local_config(root)
    active = active_listener(root)
    if active:
        config.update(host=active['host'], port=active['port'])
    return listener_url(config) if enabled else None


def local_login_url(root_path=None):
    return localAPI.request(Path(root_path or os.getcwd()).resolve(), {'action': 'open'})['url']
