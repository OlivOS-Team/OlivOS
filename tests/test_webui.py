# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   tests/test_webui.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   None
'''

# WebUI 使用临时账号、插件和日志，不启动真实机器人。

import asyncio
import base64
import copy
import json
import os
import queue
import re
import secrets
import socket
import struct
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import aiohttp
import pytest

import OlivOS
from OlivOS.adapter.qqGuild import qqGuildv2Policy as _policy
from OlivOS.core.boot import bootControlAPI
from OlivOS.webUI import assetAPI, pageAPI, serverAPI
from webui_test_support import QQBindRemote, make_host


QR_BIND = '/api/accounts/qqguild/qr-bind'


def account(account_id=10001):
    bot = OlivOS.API.bot_info_T(
        id=account_id, password=secrets.token_urlsafe(16),
        server_auto=True, server_type='websocket', host='NONEED', port=0,
        access_token=secrets.token_urlsafe(16), platform_sdk='terminal_link',
        platform_platform='terminal', platform_model='default')
    bot.extends = {'app_secret': secrets.token_urlsafe(16), 'setting': 'preserve',
                   'qsign-server': [{'addr': 'http://localhost:1', 'key': secrets.token_urlsafe(16)},
                                    {'addr': 'http://localhost:2', 'key': secrets.token_urlsafe(16)}]}
    return bot


@pytest.fixture
def host(tmp_path):
    bot = account()
    service = make_host(root_path=tmp_path, rx_queue=queue.Queue(), control_queue=queue.Queue(),
                        bot_info_dict={bot.hash: bot})
    service.account_path.parent.mkdir(parents=True, exist_ok=True)
    OlivOS.accountAPI.Account.save(str(service.account_path), service, service.accounts)
    yield service
    service.on_terminate()


@pytest.fixture
def client(host):
    client = host.app.test_client()
    client.environ_base['HTTP_X_AUTH_TOKEN'] = host.test_token
    return client


def send(host, data):
    host.consume(OlivOS.API.Control.packet('send', {'data': data}))


def test_theme_bundle_assets_are_served_from_sources(client):
    data = client.get('/static/themeData.js')
    css = client.get('/static/themes.css')
    behaviors = client.get('/static/themeBehaviors.js')
    assert data.status_code == 200
    assert css.status_code == 200
    assert behaviors.status_code == 200
    assert data.mimetype == 'application/javascript'
    assert css.mimetype == 'text/css'
    assert behaviors.mimetype == 'application/javascript'
    for body in (data.get_data(as_text=True), css.get_data(as_text=True)):
        assert 'theme:classic' in body
        assert 'theme:dense-ai' in body
        assert 'theme:golden-strawberry' in body
        assert 'theme:delicious-fruit' in body
        assert 'theme:lanota' in body
        assert 'theme:arcaea' in body
    behavior_body = behaviors.get_data(as_text=True)
    assert 'window.OlivOSThemeBehaviors' in behavior_body
    assert 'theme:golden-strawberry' in behavior_body
    assert 'theme:delicious-fruit' in behavior_body
    assert 'theme:lanota' in behavior_body
    assert 'theme:arcaea' in behavior_body


def test_api_errors_follow_request_language(host):
    client = host.app.test_client()
    english = client.post('/api/login', json={'password': 'wrong'},
                          headers={'X-OlivOS-Language': 'en-US'})
    assert english.status_code == 401
    assert 'incorrect' in english.json['error']
    chinese = client.post('/api/login', json={'password': 'wrong'},
                          headers={'Accept-Language': 'zh-CN'})
    assert chinese.status_code == 401
    assert '不正确' in chinese.json['error']
    assert OlivOS.L10NAPI.get_language() == 'zh-CN'


def test_auth_and_rate_limit(host):
    client = host.app.test_client()
    health = client.get('/api/health')
    assert health.status_code == 200
    assert health.json['instance_id'] == host.instance_id
    assert health.json['version'] == OlivOS.infoAPI.OlivOS_Version_Short
    assert health.json['version_slogan'] == OlivOS.infoAPI.OlivOS_Version_Slogan
    assert health.json['language'] == 'zh-CN'
    assert client.get('/').status_code == 200
    for _ in range(10):
        assert client.get('/api/status').status_code == 401
    assert client.get('/api/status').status_code == 429
    host.failures.clear()
    good = {'X-Auth-Token': host.test_token}
    assert client.get('/api/status', headers=good).status_code == 200
    assert client.get('/api/status', headers={**good, 'Origin': 'https://foreign.invalid'}).status_code == 200
    response = client.get('/api/status', headers=good)
    assert 'Access-Control-Allow-Origin' not in response.headers
    assert response.headers['Cache-Control'] == 'no-store'
    assert host.test_token not in response.get_data(as_text=True)


@pytest.mark.parametrize('path', [
    ['password'], ['server', 'access_token'], ['extends', 'app_secret'],
    ['extends', 'qsign-server', 0, 'key'],
])
def test_account_secrets_require_auth_and_are_not_cached(host, client, path):
    bot = next(iter(host.accounts.values()))
    expected = pageAPI.account_dict(bot)
    assert host.app.test_client().get('/api/accounts').status_code == 401
    response = client.get('/api/accounts')
    actual = response.json['account'][0]
    for key in path:
        actual, expected = actual[key], expected[key]
    assert actual == expected
    assert response.headers['Cache-Control'] == 'no-store'


def make_nickname_test_account(account_id=58801):
    bot = OlivOS.API.bot_info_T(
        id=account_id, platform_sdk='onebot', platform_platform='qq', platform_model='napcat_default',
        server_type='websocket_host', host='ws://127.0.0.1', port=58001, access_token='nickname-test-secret',
    )
    return bot


@pytest.mark.parametrize('model,returned_id,expected', [
    ('napcat_default', '58801', '星河小助手'),
    ('napcat_default', '58802', ''),
    ('milky_default', '58801', '星河小助手'),
    ('milky_default', '58802', ''),
])
def test_account_nickname_uses_current_connected_account(host, client, monkeypatch, model, returned_id, expected):
    bot = make_nickname_test_account()
    if model == 'milky_default':
        bot.platform['model'] = model
        bot.post_info.auto, bot.post_info.type, bot.post_info.host = True, 'auto', '127.0.0.1'
    offline = make_nickname_test_account(58802)
    host.accounts = {bot.hash: bot, offline.hash: offline}
    host.runtime['protocol'] = SimpleNamespace(account_activity=lambda: {bot.hash: time.monotonic()})
    control = host.Proc_info.control_queue
    path = '/api/accounts/nicknames'
    assert host.app.test_client().post(path).status_code == 401
    assert client.get('/api/accounts').status_code == 200
    assert client.get('/api/status').json['account_nicknames'] == {}
    assert control.empty()
    assert client.post(path).status_code == 202
    assert client.post(path).status_code == 202
    request = control.get_nowait()
    assert request.key['target'] == {'type': 'plugin', 'fliter': 'control_only'}
    assert request.key['data']['hash'] == bot.hash
    assert bot.post_info.access_token not in repr(request.key)
    assert control.empty()
    # 上次真实连接留下的缓存：若当前协议端明确返回外来 UIN，必须清掉，不能按普通失败保留。
    with host.lock:
        host._cache_account_nickname(bot.hash, '此前昵称', time.monotonic())
    assert client.get('/api/status').json['account_nicknames'] == {bot.hash: '此前昵称'}

    entered = threading.Event()
    release = threading.Event()
    sibling_packets = queue.Queue()
    proc = OlivOS.pluginAPI.shallow(control_queue=sibling_packets, bot_info_dict=host.accounts)
    seen = []

    def login_info(event):
        seen.append((event.bot_info.hash, threading.current_thread()))
        entered.set()
        assert release.wait(5)
        return {'active': True, 'data': {'id': returned_id, 'name': '星河小助手'}}

    adapter = OlivOS.milkySDK if model == 'milky_default' else OlivOS.onebotSDK
    monkeypatch.setattr(adapter.event_action, 'get_login_info', login_info)
    try:
        proc.on_control_rx(request)
        assert entered.wait(5)
        assert len(seen) == 1 and seen[0][0] == bot.hash and seen[0][1] is not threading.current_thread()
        proc.on_control_rx(request)
    finally:
        release.set()
    reply = sibling_packets.get(timeout=5)
    assert reply.key['target']['type'] == 'webUI'
    assert reply.key['data'].get('outcome') == (None if expected else 'identity_mismatch')
    host.consume(reply)
    expected_names = {bot.hash: expected} if expected else {}
    response = client.get('/api/status')
    assert response.json['account_nicknames'] == expected_names
    assert bot.post_info.access_token not in response.get_data(as_text=True)
    assert response.headers['Cache-Control'] == 'no-store'
    events = [item for item in host.snapshot('events') if item['type'] == 'account_nicknames']
    assert [(item['hash'], item['nickname']) for item in events] == [(bot.hash, '此前昵称'), (bot.hash, expected)]
    assert client.post(path).status_code == 202
    assert control.empty()
    assert sibling_packets.empty()


def test_account_nickname_rejects_old_plugin_credentials_and_retries(host, client, monkeypatch):
    old = make_nickname_test_account()
    current = copy.deepcopy(old)
    current.post_info.access_token = 'nickname-current-secret'
    OlivOS.accountAPI.Account.save(str(host.account_path), host, {current.hash: current})
    host.accounts = {old.hash: old}
    now = time.monotonic()
    monkeypatch.setattr(serverAPI.time, 'monotonic', lambda: now)
    host.runtime['protocol'] = SimpleNamespace(account_activity=lambda: {current.hash: now})
    with host.lock:
        host._cache_account_nickname(old.hash, '旧配置昵称', now)
    send(host, {'action': 'account_update', 'data': {current.hash: current}})
    assert client.get('/api/status').json['account_nicknames'] == {}
    assert ('', current.hash) in [(item.get('nickname'), item.get('hash')) for item in host.snapshot('events')]

    sibling_packets = queue.Queue()
    proc = OlivOS.pluginAPI.shallow(control_queue=sibling_packets, bot_info_dict={old.hash: old})
    control = host.Proc_info.control_queue
    seen = []

    def login_info(event):
        seen.append(event.bot_info.post_info.access_token)
        return {'active': True, 'data': {'id': current.id, 'name': '当前配置昵称'}}

    monkeypatch.setattr(OlivOS.onebotSDK.event_action, 'get_login_info', login_info)
    assert client.post('/api/accounts/nicknames').status_code == 202
    packet = control.get_nowait()
    data = packet.key['data']
    assert 'signature' in data and current.post_info.access_token not in repr(data)
    proc.on_control_rx(packet)
    reply = sibling_packets.get(timeout=5)
    assert reply.key['data']['outcome'] == 'stale_config'
    host.consume(reply)
    assert seen == [] and control.empty()
    assert client.get('/api/status').json['account_nicknames'] == {}

    now += serverAPI._NICKNAME_RETRY_DELAY
    host._maintain_account_nicknames()
    retry = control.get_nowait()
    assert retry.key['data']['request_id'] != data['request_id']
    assert retry.key['data']['signature'] != data['signature']
    proc = OlivOS.pluginAPI.shallow(control_queue=sibling_packets, bot_info_dict=pageAPI.load_accounts(host))
    proc.on_control_rx(retry)
    host.consume(sibling_packets.get(timeout=5))
    assert seen == [current.post_info.access_token]
    assert client.get('/api/status').json['account_nicknames'] == {current.hash: '当前配置昵称'}


def test_account_nickname_qq_webhook_refresh_reads_official_self_profile(host, client, monkeypatch):
    bot = OlivOS.API.bot_info_T(
        id=58801, platform_sdk='qqGuildv2_link', platform_platform='qqGuild', platform_model='public',
        server_type='post', access_token='nickname-qq-secret',
    )
    host.accounts = {bot.hash: bot}
    host.runtime['protocol'] = SimpleNamespace(account_activity=lambda: {bot.hash: time.monotonic()})
    sdk = OlivOS.qqGuildv2SDK
    stale = {'id': 'official-user-id', 'username': 'SDK 旧昵称'}
    monkeypatch.setitem(sdk.sdkSelfInfo, bot.hash, stale)

    def get_profile(query, method):
        assert method == 'GET' and query.route.endswith('/users/@me')
        assert query.bot_info.id == bot.id and query.bot_info.access_token == bot.post_info.access_token
        query.res_code = 200
        query.res = json.dumps({'id': 'official-user-id', 'username': '官方当前昵称'})

    monkeypatch.setattr(sdk.API.getMe, 'do_api', get_profile)
    assert client.post('/api/accounts/nicknames').status_code == 202
    sibling_packets = queue.Queue()
    proc = OlivOS.pluginAPI.shallow(control_queue=sibling_packets, bot_info_dict=host.accounts)
    proc.on_control_rx(host.Proc_info.control_queue.get_nowait())
    host.consume(sibling_packets.get(timeout=5))
    assert client.get('/api/status').json['account_nicknames'] == {bot.hash: '官方当前昵称'}
    assert sdk.sdkSelfInfo[bot.hash] is stale


@pytest.mark.parametrize('invalidated', ['logout', 'timeout', 'changed-model'])
def test_account_nickname_discards_stale_reply(host, client, monkeypatch, invalidated):
    bot = make_nickname_test_account()
    host.accounts = {bot.hash: bot}
    host.runtime['protocol'] = SimpleNamespace(account_activity=lambda: {bot.hash: time.monotonic()})
    assert client.post('/api/accounts/nicknames').status_code == 202
    request = host.Proc_info.control_queue.get_nowait().key['data']
    if invalidated == 'logout':
        assert client.post('/api/logout').status_code == 200
        client.environ_base['HTTP_X_AUTH_TOKEN'] = host.new_browser_token()
    elif invalidated == 'timeout':
        monkeypatch.setattr(serverAPI.time, 'monotonic', lambda: request['deadline'] + 1)
    else:
        changed = copy.deepcopy(bot)
        changed.platform['model'] = 'default'
        assert changed.hash == bot.hash
        send(host, {'action': 'account_update', 'data': {changed.hash: changed}})
    send(host, {'action': 'account_nickname_reply', 'request_id': request['request_id'],
                'hash': bot.hash, 'nickname': '过期结果'})
    assert client.get('/api/status').json['account_nicknames'] == {}
    assert all(item['type'] != 'account_nicknames' for item in host.snapshot('events'))


@pytest.mark.parametrize('method,suffix', [('POST', ''), ('GET', '/id/qrcode'), ('GET', '/id'), ('DELETE', '/id')])
def test_qqguild_bind_requires_browser_token(host, method, suffix):
    response = host.app.test_client().open(QR_BIND + suffix, method=method)
    assert response.status_code == 401
    assert response.headers['Cache-Control'] == 'no-store'


def test_qqguild_bind_releases_credentials_once_without_logging_or_saving(host, client, monkeypatch):
    remote = QQBindRemote(monkeypatch)
    records = []
    monkeypatch.setattr(host, 'log', lambda *args: records.append(args))
    before = host.account_path.read_bytes()
    created = client.post(QR_BIND)
    assert created.status_code == 200
    assert set(created.json) == {'bind_id', 'qr_url', 'expires_in', 'poll_interval'}
    assert created.json['qr_url'].startswith('https://q.qq.com/qqbot/openclaw/connect.html?')
    assert '&source=OlivOS' in created.json['qr_url']
    path = QR_BIND + '/' + created.json['bind_id']
    png = client.get(path + '/qrcode')
    assert png.mimetype == 'image/png' and png.data.startswith(b'\x89PNG\r\n\x1a\n')
    waiting = client.get(path)
    assert waiting.json['status'] == 1 and 'credentials' not in waiting.json
    remote.status = 2
    confirmed = client.get(path)
    assert confirmed.json['status'] == 2
    assert confirmed.json['credentials'] == [
        {'app_id': remote.app_id, 'app_secret': remote.app_secret, 'user_openid': 'fixture-openid'}
    ]
    replay = client.get(path)
    assert replay.json['status'] == 3 and 'credentials' not in replay.json
    assert client.get(path + '/qrcode').status_code == 404
    for response in (created, png, waiting, confirmed, replay):
        assert response.headers['Cache-Control'] == 'no-store'
    assert host.account_path.read_bytes() == before
    assert records and remote.app_secret not in repr(records)
    assert all(base64.b64encode(key).decode() not in repr(records) for key in remote.keys.values())


@pytest.mark.parametrize('end', ['cancel', 'expire', 'terminate', 'reset_password'])
def test_qqguild_bind_expired_or_cancelled_has_no_qr_or_credentials(host, client, monkeypatch, end):
    from OlivOS.webUI import authAPI

    remote = QQBindRemote(monkeypatch)
    path = QR_BIND + '/' + client.post(QR_BIND).json['bind_id']
    if end == 'cancel':
        response = client.delete(path)
        assert response.json == {'ok': True} and response.headers['Cache-Control'] == 'no-store'
    elif end == 'expire':
        remote.status = 3
    elif end == 'reset_password':
        host.reset_password(authAPI.password_record('rotated-qr-password'))
        login = host.app.test_client().post('/api/login', json={'password': 'rotated-qr-password'})
        assert login.status_code == 200
        client.environ_base['HTTP_X_AUTH_TOKEN'] = login.json['browser_token']
    else:
        host.on_terminate()
    result = client.get(path)
    assert result.json['status'] == 3 and 'credentials' not in result.json
    assert client.get(path + '/qrcode').status_code == 404
    if end == 'reset_password':
        # 密码重置仅取消旧会话，不影响新登录后的扫码服务。
        assert client.post(QR_BIND).status_code == 200


def test_qqguild_bind_upstream_error_is_sanitized(client, monkeypatch):
    remote = QQBindRemote(monkeypatch)
    monkeypatch.setattr(OlivOS.qqGuildv2QrBindAPI.requests, 'post', lambda *args, **kwargs:
                        remote.response({'retcode': 1, 'msg': remote.app_secret}))
    response = client.post(QR_BIND)
    assert response.status_code == 502 and response.json['error']
    assert response.headers['Cache-Control'] == 'no-store'
    assert remote.app_secret not in response.get_data(as_text=True)


def test_password_persisted_not_regenerated(host):
    other = make_host(root_path=host.root)
    assert other.credentials == host.credentials
    assert other.test_token != host.test_token
    assert (host.root / 'conf/webui_auth.json').is_file()


@pytest.mark.parametrize('token', ['1', '123456789'])
def test_user_token_can_be_short(tmp_path, token, monkeypatch):
    monkeypatch.setattr(serverAPI.authAPI, 'display_password', lambda *args, **kwargs: True)
    token_path = tmp_path / 'conf/webui_token.txt'
    token_path.parent.mkdir(parents=True)
    token_path.write_text(token, encoding='utf-8')
    service = serverAPI.server(root_path=tmp_path)
    try:
        client = service.app.test_client()
        assert client.post('/api/login', json={'password': token}).status_code == 200
        assert client.get('/api/status', headers={'X-Auth-Token': token}).status_code == 401
        assert client.get('/api/status', headers={'X-Auth-Token': 'wrong'}).status_code == 401
        assert not token_path.exists()
    finally:
        service.on_terminate()


@pytest.mark.parametrize('token', ['', ' \n\t'])
def test_empty_token_does_not_authorize_missing_credentials(tmp_path, token):
    token_path = tmp_path / 'conf/webui_token.txt'
    token_path.parent.mkdir(parents=True)
    token_path.write_text(token, encoding='utf-8')
    service = serverAPI.server(root_path=tmp_path)
    try:
        client = service.app.test_client()
        assert client.get('/api/status').status_code == 401
        assert client.get('/api/status', headers={'X-Auth-Token': ''}).status_code == 401
        # WebSocket 缺失凭据同样经过此认证入口。
        assert service.authenticate('', '127.0.0.1') == 401
        assert service.error is not None
        assert token_path.read_text(encoding='utf-8') == token
    finally:
        service.on_terminate()


@pytest.mark.parametrize('legacy_path', ['data/webui_token', 'data/webui_token.txt'])
def test_legacy_token_is_not_used(tmp_path, legacy_path):
    legacy = tmp_path / legacy_path
    legacy.parent.mkdir(parents=True)
    old_token = secrets.token_urlsafe(32)
    legacy.write_text(old_token, encoding='utf-8')
    service = make_host(root_path=tmp_path)
    assert service.test_token != old_token
    assert legacy.read_text(encoding='utf-8') == old_token
    assert (tmp_path / 'conf/webui_auth.json').is_file()
    assert not (tmp_path / 'conf/webui_token.txt').exists()
    # 旧令牌不能作为任何形式的凭据继续使用。
    assert service.app.test_client().get('/api/status', headers={'X-Auth-Token': old_token}).status_code == 401
    service.on_terminate()


def test_logo_is_available_before_login(host):
    client = host.app.test_client()
    response = client.get('/static/logo.png')
    assert response.status_code == 200
    assert response.mimetype == 'image/png'
    logo = Path(__file__).resolve().parents[1] / 'OlivOS/webUI/static/logo.png'
    assert response.data == logo.read_bytes()
    html = client.get('/').get_data(as_text=True)
    # 登录页不能泄露凭据文件的位置。
    assert 'conf/webui_token.txt' not in html and 'conf/webui_auth.json' not in html


def test_pwa_assets_are_public_and_manifest_is_valid(host):
    client = host.app.test_client()
    response = client.get('/manifest.webmanifest')
    assert response.status_code == 200
    assert response.mimetype == 'application/manifest+json'
    assert response.headers['Cache-Control'] == 'no-store'
    manifest = json.loads(response.get_data(as_text=True))
    assert manifest['id'] == '/'
    assert manifest['start_url'] == '/'
    assert manifest['scope'] == '/'
    assert manifest['display'] == 'standalone'
    assert manifest['lang'] == 'zh-CN'
    assert {icon['purpose'] for icon in manifest['icons']} == {'any', 'maskable'}
    for icon in manifest['icons']:
        icon_response = client.get(icon['src'])
        assert icon_response.status_code == 200
        assert icon_response.mimetype == 'image/png'

    static_files = client.get('/static/static-files.json')
    assert static_files.status_code == 200
    assert static_files.mimetype == 'application/json'
    document = json.loads(static_files.get_data(as_text=True))
    assert document['entry'] == 'index.html'
    assert 'static-files.json' in document['static']

    worker = client.get('/service-worker.js')
    assert worker.status_code == 200
    assert worker.mimetype == 'application/javascript'
    assert worker.headers['Service-Worker-Allowed'] == '/'
    assert worker.headers['Cache-Control'] == 'no-store'
    script = worker.get_data(as_text=True)
    assert '/static/static-files.json' in script
    for path in ('/api/', '/ws/', '/plugin/'):
        assert path in script


def test_index_declares_pwa_metadata(host):
    html = host.app.test_client().get('/').get_data(as_text=True)
    for fragment in (
        '<link rel="manifest" href="/manifest.webmanifest" />',
        '<link rel="apple-touch-icon" href="/static/apple-touch-icon.png" />',
        '<meta name="apple-mobile-web-app-capable" content="yes" />',
        '<meta name="apple-mobile-web-app-title" content="OlivOS" />',
        '<meta name="theme-color" content="#f5f6f8"',
        '<meta name="theme-color" content="#191b1f"',
    ):
        assert fragment in html


@pytest.mark.parametrize('name,size', [
    ('icon-192.png', 192),
    ('icon-512.png', 512),
    ('icon-maskable-512.png', 512),
    ('apple-touch-icon.png', 180),
])
def test_pwa_icon_dimensions(name, size):
    data = (Path(__file__).resolve().parents[1] / 'OlivOS/webUI/static' / name).read_bytes()
    assert data[:8] == b'\x89PNG\r\n\x1a\n'
    assert struct.unpack('>II', data[16:24]) == (size, size)


def test_all_rest_routes(client, host):
    for endpoint in ['/api/status', '/api/accounts', '/api/accounts/schema',
                     '/api/logs', '/api/plugins', '/api/terminals',
                     '/api/accounts/webhook?id=10001', '/api/performance/processes',
                     '/api/performance/processes/100']:
        response = client.get(endpoint)
        assert response.status_code == 200, endpoint
    # 统计已并入 /api/status，不再保留独立统计路由。
    assert client.get('/api/statistics').status_code == 404
    status = client.get('/api/status').json
    assert status['accounts'] == 1
    assert status['online'] == 0  # 启用不能冒充在线。
    for endpoint, action in [('/api/plugins/reload', 'restart_send'), ('/api/exit', 'exit_total')]:
        assert client.post(endpoint).status_code == 202
        assert host.Proc_info.control_queue.get_nowait().action == action


def test_update_routes_accept_only_backend_correlated_requests(client, host, monkeypatch):
    settings = {'channel': 'beta', 'supported': True, 'current_tag': '1.0.8-beta.1', 'error': None}
    monkeypatch.setattr(OlivOS.updateAPI, 'update_settings', lambda root: settings if root == host.root else None)
    assert client.get('/api/update/settings').json == settings
    attempt = '0123456789abcdef0123456789abcdef'
    for method, endpoint, fields, action, supplied_attempt in [
        ('POST', '/api/update/check', {}, 'update_check', True),
        ('PUT', '/api/update/settings', {'channel': 'latest'}, 'update_channel', True),
        ('POST', '/api/update/install', {'candidate_id': 'opaque'}, 'update_install', False),
        ('POST', '/api/update/install', {'candidate_id': 'opaque'}, 'update_install', True),
    ]:
        unauthenticated = host.app.test_client()
        assert unauthenticated.open(endpoint, method=method, json=fields).status_code == 401
        overrides = {'attempt_id': attempt} if supplied_attempt else {}
        reply = client.open(endpoint, method=method, json={
            **fields, **overrides, 'request_id': 'client', 'started_at': 0,
            'url': 'https://example.invalid/untrusted.zip',
        })
        assert reply.status_code == 202
        assert re.fullmatch(r'[0-9a-f]{32}', reply.json['request_id']) and reply.json['started_at'] > 0
        assert (reply.json['request_id'] == attempt) == (action == 'update_install' and supplied_attempt)
        packet = host.Proc_info.control_queue.get_nowait()
        assert packet.action == action
        if action == 'update_install':
            fields['source'] = 'webui_local'
        assert packet.key == dict(fields, request_id=reply.json['request_id'], started_at=reply.json['started_at'])
    assert host.app.test_client().get('/api/update/settings').status_code == 401
    for channel in (None, [], 'nightly'):
        assert client.put('/api/update/settings', json={'channel': channel}).status_code == 400
    for candidate in (None, [], '', '   '):
        assert client.post('/api/update/install', json={'candidate_id': candidate}).status_code == 400
    for attempt_id in (None, [], 'A' * 32, 'g' * 32, 'a' * 31, 'a' * 33, 'a' * 32 + '\n'):
        reply = client.post('/api/update/install', json={'candidate_id': 'opaque', 'attempt_id': attempt_id})
        assert reply.status_code == 400
    assert host.Proc_info.control_queue.empty()


@pytest.mark.parametrize('address,headers,local', [
    ('127.0.0.1', {}, True), ('::1', {}, True), ('::ffff:127.0.0.1', {}, True),
    ('192.0.2.2', {}, False), ('127.0.0.1', {'X-Forwarded-For': '127.0.0.1'}, False),
    ('::1', {'Forwarded': 'for=192.0.2.10'}, False), ('', {}, False),
])
def test_update_source_is_a_server_side_hint_only(client, host, address, headers, local):
    options = {'headers': headers, 'environ_overrides': {'REMOTE_ADDR': address}}
    assert client.get('/api/status', **options).json['instance']['local_access'] is local
    assert client.post('/api/update/install', json={'candidate_id': 'test', 'source': 'tray'},
                       **options).status_code == 202
    assert host.Proc_info.control_queue.get_nowait().key['source'] == ('webui_local' if local else 'webui_remote')


@pytest.mark.parametrize('phase', ['preparing', 'saving'])
def test_update_cancel_only_targets_accepted_install(client, host, phase):
    endpoint = '/api/update/cancel'
    job = {'request_id': 'tray-job', 'started_at': 12.5}
    assert client.post(endpoint, json=job).status_code == 409
    send(host, {'action': 'instance_lifecycle', 'data': dict(job, operation='update', phase=phase)})
    assert host.app.test_client().post(endpoint, json=job).status_code == 401
    for body in ([], {}, dict(job, started_at=True), dict(job, request_id=[])):
        assert client.post(endpoint, json=body).status_code == 400
    for stale in (dict(job, request_id='old'), dict(job, started_at=11)):
        assert client.post(endpoint, json=stale).json['code'] == 'update_inactive'
    assert client.post(endpoint, json=dict(job, operation='stop', source='tray')).status_code == 202
    packet = host.Proc_info.control_queue.get_nowait()
    assert packet.action == 'update_cancel' and packet.key == job
    for operation, stage in (('update', 'stopping'), ('update', 'cancelled'), ('restart', 'saving')):
        send(host, {'action': 'instance_lifecycle', 'data': dict(job, operation=operation, phase=stage)})
        response = client.post(endpoint, json=job, headers={'X-OlivOS-Language': 'en-US'})
        assert response.status_code == 409 and response.json['error'] == 'This update can no longer be stopped.'
    assert host.Proc_info.control_queue.empty()


def test_update_cancelling_survives_late_progress_and_refresh(client, host):
    job = {'request_id': 'current', 'started_at': 12.5}

    def lifecycle(phase, **fields):
        send(host, {'action': 'instance_lifecycle', 'data': dict(job, operation='update', phase=phase, **fields)})

    lifecycle('preparing', source='tray')
    lifecycle('cancelling')
    assert client.post('/api/update/cancel', json=job).status_code == 202
    assert host.Proc_info.control_queue.empty()
    send(host, dict(job, action='update_progress', status='downloading', attempt=1, downloaded=512, total=1024))
    send(host, dict(job, action='update_install_result', status='installing'))
    assert client.get('/api/status').json['instance']['update']['status'] == 'cancelling'
    lifecycle('cancelled', reason='user_cancelled')
    send(host, dict(job, action='update_progress', status='authorizing'))
    final = client.get('/api/status').json['instance']['update']
    assert (final['status'], final['reason'], final['source']) == ('cancelled', 'user_cancelled', 'tray')


def test_update_snapshot_survives_history_eviction_and_rejects_stale_progress(client, host):
    job = {'request_id': 'current', 'started_at': 12.5}

    def lifecycle(phase, **fields):
        send(host, {'action': 'instance_lifecycle', 'data': dict(job, operation='update', phase=phase, **fields)})

    def progress(**fields):
        send(host, {**job, 'action': 'update_progress', 'status': 'downloading', 'attempt': 1,
                    'downloaded': 512, 'total': 1024, 'install_tag': 'preview-3', 'channel': 'beta', **fields})

    def snapshot():
        return client.get('/api/status').json['instance']['update']

    lifecycle('preparing', source='tray')
    progress(speed_bps=256, candidate_id='private', url='private', error='private')
    initial = snapshot()
    assert (initial['source'], initial['install_tag'], initial['channel']) == ('tray', 'preview-3', 'beta')
    assert (initial['downloaded'], initial['total'], initial['percent'], initial['speed_bps']) == (512, 1024, 50, 256)
    assert 'private' not in json.dumps(initial)
    assert 'update' not in host.app.test_client().get('/api/health').json
    progress(request_id='other', downloaded=900)
    progress(downloaded=100)
    send(host, {'action': 'update_install_result', 'request_id': 'other', 'status': 'busy'})
    for _ in range(host.limit):
        host.publish('events', {'type': 'init'})
    assert snapshot() == initial
    host.update_sample_at -= 4
    assert snapshot()['speed_bps'] == 0
    progress(attempt=2, downloaded=0, total=None)
    retry = snapshot()
    assert retry['attempt'] == 2 and retry['downloaded'] == 0
    assert retry['percent'] is None and retry['speed_bps'] is None
    progress(downloaded=1024)
    assert snapshot() == retry
    lifecycle('cancelled', install_status='download_failed')
    progress(attempt=3)
    assert snapshot()['install_status'] == 'download_failed' and snapshot()['status'] == 'cancelled'


def test_status_returns_statistics_snapshot_and_degrades_without_monitor(client, host):
    # 统计组件未启动时 /api/status 仍返回 200，前端据此显示提示而不是中断仪表盘。
    missing = client.get('/api/status').json['statistics']
    assert missing['available'] is False
    assert missing['reason'] == 'statistics_unavailable'

    from types import SimpleNamespace
    # /api/status 只透传统计快照；性能页需要的容量、时间戳和分项历史不能另开路由。
    snapshot = {
        'available': True,
        'sampled_at': 123.0,
        'performance': {
            'cpu': {'percent': 12.5},
            'history': {
                'capacity': 120,
                'timestamps': [120.0, 121.0],
                'cpu_percent': [10.0, 12.5],
                'load_1': [0.8, 1.25],
                'swap_percent': [0.0, 0.0],
                'disk_percent': [20.0, 20.0],
                'disk_read_bps': [0.0, 1024.0],
                'disk_write_bps': [0.0, 2048.0],
                'process_cpu_percent': [1.0, 2.0],
                'process_threads': [None, None],
                'process_handles': [None, None],
            },
        },
        'traffic': {'inbound_total': 3, 'bucket_seconds': 5.0, 'history_capacity': 60},
    }
    host.runtime['statistics'] = SimpleNamespace(Proc_type='statistics', snapshot=lambda: snapshot)
    assert client.get('/api/status').json['statistics'] == snapshot


def test_status_only_attaches_performance_windows_when_requested(client, host):
    # 默认 /api/status 保持仪表盘契约；只有性能页显式携带 windows=1 才返回长窗口。
    from types import SimpleNamespace

    def snapshot(include_windows=False):
        data = {
            'available': True,
            'sampled_at': 123.0,
            'performance': {'cpu': {'percent': 12.5}, 'history': {'capacity': 120}},
            'traffic': {'inbound_total': 3, 'history': []},
        }
        if include_windows:
            data['performance']['windows'] = {'1m': {'capacity': 60}}
            data['traffic']['windows'] = {'1m': {'capacity': 12}}
        return data

    host.runtime['statistics'] = SimpleNamespace(Proc_type='statistics', snapshot=snapshot)

    default = client.get('/api/status').json['statistics']
    with_windows = client.get('/api/status?windows=1').json['statistics']

    assert 'windows' not in default['performance']
    assert 'windows' not in default['traffic']
    assert with_windows['performance']['windows']['1m']['capacity'] == 60
    assert with_windows['traffic']['windows']['1m']['capacity'] == 12


def test_status_windows_query_accepts_legacy_monitor_without_snapshot_argument(client, host):
    # 兼容只实现无参 snapshot() 的旧统计组件：windows=1 时应退回普通快照而不是 500。
    from types import SimpleNamespace

    snapshot = {
        'available': True,
        'sampled_at': 123.0,
        'performance': {'cpu': {'percent': 12.5}, 'history': {'capacity': 120}},
        'traffic': {'inbound_total': 3, 'history': []},
    }
    host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', snapshot=lambda: snapshot)

    response = client.get('/api/status?windows=1')

    assert response.status_code == 200
    assert response.json['statistics'] == snapshot


def test_status_statistics_degrades_when_monitor_raises(client, host):
    # 统计组件自身异常时 /api/status 仍须返回 200 和降级结构，避免仪表盘整体失败。
    from types import SimpleNamespace

    def fail():
        raise RuntimeError('fixture statistics failure')

    host.runtime['statistics'] = SimpleNamespace(Proc_type='statistics', snapshot=fail)
    response = client.get('/api/status')
    assert response.status_code == 200
    assert response.json['statistics']['available'] is False
    assert response.json['statistics']['reason'] == 'statistics_unavailable'


def test_performance_processes_returns_monitor_snapshot(client, host):
    # 进程树按需从统计组件读取，不应混入周期性的 /api/status 响应。
    from types import SimpleNamespace

    snapshot = {
        'available': True,
        'sampled_at': 123.0,
        'root_pid': 100,
        'process_count': 2,
        'thread_count': 3,
        'roots': [{
            'pid': 100,
            'ppid': 1,
            'name': 'python.exe',
            'threads': [{'id': 1001, 'user': 0.5, 'system': 0.25}],
            'children': [],
        }],
    }
    host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', process_tree_snapshot=lambda: snapshot)
    response = client.get('/api/performance/processes')
    assert response.status_code == 200
    assert response.json == snapshot
    assert 'roots' not in client.get('/api/status').json['statistics']


def test_performance_processes_degrades_when_monitor_raises(client, host):
    # 进程树读取失败不能影响性能页其它指标，接口返回统一降级结构。
    from types import SimpleNamespace

    def fail():
        raise RuntimeError('fixture process tree failure')

    host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', process_tree_snapshot=fail)
    response = client.get('/api/performance/processes')
    assert response.status_code == 200
    assert response.json['available'] is False
    assert response.json['reason'] == 'statistics_unavailable'
    assert response.json['roots'] == []


def test_performance_process_detail_returns_monitor_snapshot(client, host):
    # 进程详情按需读取，create_time 透传给统计组件用于防止 PID 复用。
    from types import SimpleNamespace

    snapshot = {
        'available': True,
        'pid': 100,
        'create_time': 123.0,
        'sampled_at': 456.0,
        'open_files': {'count': 1, 'items': [], 'truncated': False},
        'connections': {'count': 0, 'items': [], 'truncated': False},
        'memory_full': {'rss': 1024},
        'memory_maps': None,
        'errors': [],
    }
    calls = []

    def detail(pid, create_time=None):
        calls.append((pid, create_time))
        return snapshot

    host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', process_detail_snapshot=detail)
    response = client.get('/api/performance/processes/100?create_time=123.0')
    assert response.status_code == 200
    assert response.json == snapshot
    assert calls == [(100, 123.0)]


def test_performance_process_detail_degrades_when_monitor_raises(client, host):
    # 单个进程详情失败不能影响进程树或性能页其它指标。
    from types import SimpleNamespace

    def fail(pid, create_time=None):
        raise RuntimeError('fixture process detail failure')

    host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', process_detail_snapshot=fail)
    response = client.get('/api/performance/processes/100')
    assert response.status_code == 200
    assert response.json['available'] is False
    assert response.json['reason'] == 'statistics_unavailable'
    assert response.json['pid'] == 100
    assert response.json['open_files'] is None


def test_status_keeps_existing_contract_with_statistics(client, host):
    # 新增 statistics 只能是附加字段，原有状态字段和 uptime 秒数语义保持不变。
    status = client.get('/api/status').json
    for key in ('version', 'version_slogan', 'accounts', 'enabled', 'online', 'unknown',
                'unknown_accounts', 'account_connections', 'uptime', 'update_available',
                'plugin_page_cache', 'statistics'):
        assert key in status
    assert isinstance(status['uptime'], int)


def test_plugin_schedule_rejects_invalid_zone_and_stale_revision(client, host):
    route = '/api/plugins/schedule'
    initial = client.get(route).json['settings']
    rejected = client.put(route, json={'revision': initial['revision'], 'timezone': 'CST'})
    assert rejected.status_code == 400
    assert client.get(route).json['settings']['timezone'] == 'system'
    assert client.put(route, json={'revision': initial['revision'], 'timezone': 'Europe/Berlin'}).status_code == 200
    assert client.put(route, json={'revision': initial['revision'], 'timezone': 'UTC'}).status_code == 409
    anonymous = host.app.test_client()
    assert anonymous.put(route, json={'timezone': 'UTC'}).status_code == 401
    assert client.get(route).json['settings']['timezone'] == 'Europe/Berlin'


def test_plugin_schedule_only_changes_active_timezone_after_loader_report(client, host):
    route = '/api/plugins/schedule'
    initial = client.get(route).json['settings']
    old_status = dict(initial, effective_timezone='Asia/Shanghai')
    send(host, {'action': 'plugin_schedule_status', 'data': old_status})
    saved = client.put(route, json={'revision': initial['revision'], 'timezone': 'Europe/Berlin'}).json
    assert saved['settings']['timezone'] == 'Europe/Berlin'
    assert saved['active'] == old_status
    assert host.Proc_info.control_queue.empty()  # 保存不能发起重载。
    new_status = dict(saved['settings'], effective_timezone='Europe/Berlin')
    send(host, {'action': 'update_data', 'data': {'ready': True}})
    assert client.get(route).json['active'] == old_status
    send(host, {'action': 'plugin_schedule_status', 'data': new_status})
    assert client.get(route).json['active'] == new_status


@pytest.mark.parametrize('tag', [None, '1.0.8-ci', '1.0.8-beta.7', '1.0.8-rc.2', '1.0.8'])
def test_status_exposes_version_and_slogan(client, monkeypatch, tag):
    identity = {'tag': tag} if tag else None
    monkeypatch.setattr(OlivOS.updateAPI, 'update_identity', lambda: identity)
    for endpoint in ('/api/health', '/api/status'):
        status = client.get(endpoint).json
        assert status['release_tag'] == tag
        assert status['current_tag'] == (tag or OlivOS.infoAPI.OlivOS_Version + '-src')
        assert status['svn'] == OlivOS.infoAPI.OlivOS_SVN
        assert status['version'] == OlivOS.infoAPI.OlivOS_Version_Short
        assert status['version_slogan'] == OlivOS.infoAPI.OlivOS_Version_Slogan


@pytest.mark.parametrize('packager', [None, 'pyinstaller', 'nuitka'])
def test_unmarked_build_version_does_not_enable_updates(client, monkeypatch, packager):
    monkeypatch.setattr(pageAPI.olivos_booter, '_packager', lambda: packager)
    monkeypatch.setattr(OlivOS.updateAPI, 'update_identity', lambda: None)
    expected = OlivOS.infoAPI.OlivOS_Version + ('-src' if packager is None else '')
    settings = client.get('/api/update/settings').json
    assert settings['current_tag'] == expected and not settings['supported']
    for endpoint in ('/api/health', '/api/status'):
        status = client.get(endpoint).json
        assert status['current_tag'] == expected and status['release_tag'] is None
        assert status['version'] == OlivOS.infoAPI.OlivOS_Version_Short


def test_log_display_setting_changes_webui_history_not_original_logs(client, host):
    message = 'User: [OP:at,id=42,name=Alice][OP:face,id=311][OP:poke,id=123456]'
    send(host, {'action': 'logger', 'event': 'log', 'data': {
        'data': {'log_level': 2, 'log_time': 1750000000}, 'str': message
    }})
    assert client.get('/api/logs/display').json == {'format': 'op'}
    assert client.put('/api/logs/display', json={'format': 'wrong'}).status_code == 400
    assert client.put('/api/logs/display', json={'format': 'cq'}).json == {
        'format': 'cq'
    }
    assert OlivOS.diagnoseAPI.load_log_display_mode(host.root) == 'cq'
    log = client.get('/api/logs').json['items'][-1]
    assert log['text'] == message
    assert log['op_text'] == message
    assert log['cq_text'] == 'User: [CQ:at,qq=42,name=Alice][CQ:face,id=311][CQ:poke,qq=123456]'
    assert host.snapshot('logs')[-1]['text'] == message
    assert client.put('/api/logs/display', json={'format': 'op'}).status_code == 200

    send(host, {'action': 'logger', 'event': 'log', 'data': {
        'data': {'log_level': 2, 'log_time': 1750000001},
        'str': 'User: [CQ:at,qq=7,name=Bob][CQ:face,id=311][CQ:poke,qq=987]'
    }})
    last = client.get('/api/logs').json['items'][-1]
    assert last['op_text'] == 'User: [OP:at,id=7,name=Bob][OP:face,id=311][OP:poke,id=987]'
    assert last['cq_text'] == last['text']


def test_log_display_formats_logfile_fallback_without_rewriting_file(client, host):
    logfile = host.root / 'logfile/OlivOS_logfile_unity.log'
    logfile.parent.mkdir(parents=True)
    source = '[2026-09-23 17:00:00] - [INFO] - [unity] - [OP:at,id=42]'
    logfile.write_text(source + '\n', encoding='utf-8')

    item = client.get('/api/logs').json['items'][0]
    assert item['op_text'] == '[unity] - [OP:at,id=42]'
    assert item['cq_text'] == '[unity] - [CQ:at,qq=42]'
    assert logfile.read_text(encoding='utf-8') == source + '\n'


def test_unknown_account_details_exclude_disabled_and_known_states(client, host):
    from types import SimpleNamespace

    other_platform = OlivOS.API.bot_info_T(
        id=10001, platform_sdk='onebot', platform_platform='qq', platform_model='napcat',
    )
    disabled, online, offline = account(10003), account(10004), account(10005)
    disabled.enable = False
    for bot in [other_platform, disabled, online, offline]:
        host.accounts[bot.hash] = bot
    host.runtime.update({
        'online': SimpleNamespace(bot_info=online, ws_conn=SimpleNamespace(open=True)),
        'offline': SimpleNamespace(bot_info=offline, ws_conn=None),
    })
    status = client.get('/api/status').json
    assert status['accounts'] == 5
    assert status['enabled'] == 4 and status['online'] == 1 and status['unknown'] == 2
    assert [(item['id'], item['platform_type']) for item in status['unknown_accounts']] == [
        ('10001', 'terminal'), ('10001', 'qq'),
    ]
    assert all(set(item) == {'id', 'platform_type', 'sdk_type', 'model_type'}
               for item in status['unknown_accounts'])
    assert status['account_connections'] == {
        next(iter(host.accounts)): 'unknown', other_platform.hash: 'unknown',
        disabled.hash: 'disabled', online.hash: 'online', offline.hash: 'offline',
    }
    for index, bot in enumerate(host.accounts.values()):
        host.runtime[f'known-{index}'] = SimpleNamespace(bot_info=bot, ws_conn=None)
    status = client.get('/api/status').json
    assert status['unknown'] == 0 and status['unknown_accounts'] == []
    assert 'unknown' not in status['account_connections'].values()


def test_onebot_reverse_websocket_reports_connection_state(client, host):
    from unittest.mock import Mock

    bot = OlivOS.API.bot_info_T(
        id=10020, platform_sdk='onebot', platform_platform='qq', platform_model='default',
        server_type='websocket_host', host='127.0.0.1', port=5700,
    )
    host.accounts = {bot.hash: bot}
    service = OlivOS.onebotV11HostServerAPI.server(
        'test-onebot-host', rx_queue=queue.Queue(), tx_queue=queue.Queue(), bot_info_dict=bot,
    )
    host.runtime['test-onebot-host'] = service
    assert client.get('/api/status').json['account_connections'][bot.hash] == 'offline'

    async def connected_session():
        connection = Mock()

        async def recv():
            await asyncio.Event().wait()

        connection.recv = recv
        task = asyncio.create_task(service.session(connection))
        try:
            await asyncio.sleep(0)
            assert service.active_links == 1
            status = client.get('/api/status').json
            assert status['online'] == 1 and status['unknown'] == 0
            assert status['account_connections'][bot.hash] == 'online'
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    asyncio.run(connected_session())
    assert service.active_links == 0
    status = client.get('/api/status').json
    assert status['account_connections'][bot.hash] == 'offline'
    assert status['unknown'] == 0 and 'unknown' not in status['account_connections'].values()


def test_aiohttp_websocket_adapters_report_connection_state(client, host):
    from types import SimpleNamespace

    bots = [
        OlivOS.API.bot_info_T(
            id=10030 + index, platform_sdk='discord_link', platform_platform='discord', platform_model='default')
        for index in range(4)
    ]
    host.accounts = {bot.hash: bot for bot in bots}

    def process(bot, ws_obj):
        return SimpleNamespace(
            bot_info=bot, Proc_type='discord_link',
            Proc_data={'extend_data': {'ws_obj': ws_obj}},
        )

    host.runtime.update({
        # aiohttp 连接：没有 sock 属性，只能看 closed。
        'aiohttp-open': process(bots[0], SimpleNamespace(closed=False)),
        'aiohttp-closed': process(bots[1], SimpleNamespace(closed=True)),
        # 兼容保留旧适配器的 sock.connected 判定。
        'legacy-open': process(bots[2], SimpleNamespace(closed=True, sock=SimpleNamespace(connected=True))),
        'missing': process(bots[3], None),
    })
    status = client.get('/api/status').json
    assert status['unknown'] == 0
    assert status['account_connections'][bots[0].hash] == 'online'
    assert status['account_connections'][bots[1].hash] == 'offline'
    assert status['account_connections'][bots[2].hash] == 'online'
    assert status['account_connections'][bots[3].hash] == 'offline'


def test_account_activity_tracker_marks_and_snapshots():
    bot = account()
    tracker = OlivOS.API.accountActivity(bot)
    assert tracker.snapshot() == {bot.hash: 0.0}
    assert tracker.mark('missing-hash') is False
    assert tracker.mark(bot.hash) is True
    assert tracker.snapshot()[bot.hash] > 0
    assert OlivOS.API.accountActivity({bot.hash: bot}).snapshot() == {bot.hash: 0.0}
    assert OlivOS.API.accountActivity().snapshot() == {}


def test_shared_connection_proc_only_reports_its_own_accounts(client, host):
    from types import SimpleNamespace

    owned = OlivOS.API.bot_info_T(id=10050, platform_sdk='dodobot_ea', platform_platform='dodo',
                                  platform_model='default')
    foreign = OlivOS.API.bot_info_T(id=10051, platform_sdk='dodo_link', platform_platform='dodo',
                                    platform_model='default')
    host.accounts = {owned.hash: owned, foreign.hash: foreign}
    counter = SimpleNamespace(value=0)
    host.runtime['shared'] = SimpleNamespace(
        Proc_type='dodobot_ea', Proc_data={}, active_links=0,
        status_bot_info={owned.hash: owned},
    )
    status = client.get('/api/status').json
    assert status['account_connections'][owned.hash] == 'offline'
    assert status['account_connections'][foreign.hash] == 'unknown'
    host.runtime['shared'].active_links = 1
    status = client.get('/api/status').json
    assert status['account_connections'][owned.hash] == 'online'
    assert status['account_connections'][foreign.hash] == 'unknown'
    counter.value = 1


def test_onebot_http_post_reports_heartbeat_status(client, host):
    bot = OlivOS.API.bot_info_T(
        id=10040, platform_sdk='onebot', platform_platform='qq', platform_model='default',
        server_type='post', host='127.0.0.1', port=5700,
    )
    other = OlivOS.API.bot_info_T(
        id=10041, platform_sdk='onebot', platform_platform='qq', platform_model='default',
        server_type='post', host='127.0.0.1', port=5700,
    )
    host.accounts = {bot.hash: bot, other.hash: other}
    service = OlivOS.flaskServerAPI.server(
        'test-onebot-post', 'test-onebot-post', ['GET', 'POST'], '127.0.0.1', 0,
        tx_queue=queue.Queue(), bot_info_dict=host.accounts,
    )
    service.app()
    service.set_config()
    host.runtime['test-onebot-post'] = service
    status = client.get('/api/status').json
    assert status['unknown'] == 0 and status['online'] == 0
    assert status['account_connections'][bot.hash] == 'offline'
    assert status['account_connections'][other.hash] == 'offline'
    flask_client = service.Proc_config['Flask_app'].test_client()
    heartbeat = {
        'time': int(time.time()), 'self_id': bot.id, 'post_type': 'meta_event',
        'meta_event_type': 'heartbeat', 'status': {'online': True, 'good': True}, 'interval': 5000,
    }
    assert flask_client.post('/OlivOSMsgApi/qq/onebot/default', json=heartbeat).status_code == 200
    status = client.get('/api/status').json
    assert status['online'] == 1 and status['unknown'] == 0
    assert status['account_connections'][bot.hash] == 'online'
    # 同一监听端口上的其他账号不会跟着变成在线。
    assert status['account_connections'][other.hash] == 'offline'
    # 未知 self_id 与非法请求不会影响已有状态。
    assert flask_client.post(
        '/OlivOSMsgApi/qq/onebot/default', json=dict(heartbeat, self_id=10099),
    ).status_code == 200
    assert flask_client.post(
        '/OlivOSMsgApi/qq/onebot/default', data='not json',
    ).status_code == 200
    assert client.get('/api/status').json['account_connections'][bot.hash] == 'online'
    # 超过心跳窗口后回落为离线，但仍是已知状态。
    service.activity._seen[service.activity._index[bot.hash]] = (
        time.monotonic() - pageAPI.ACTIVITY_ONLINE_WINDOW - 1
    )
    status = client.get('/api/status').json
    assert status['account_connections'][bot.hash] == 'offline'
    assert status['unknown'] == 0 and status['unknown_accounts'] == []


def test_account_activity_distinguishes_explicit_offline_from_no_report(monkeypatch):
    # 0 表示「本次运行没收到过上报」；明确离线要用可区分的事件，不能和它撞车。
    from unittest.mock import Mock
    bot = account()
    tracker = OlivOS.API.accountActivity(bot)
    monkeypatch.setattr(OlivOS.API.time, 'monotonic', Mock(return_value=100.0))
    assert tracker.snapshot() == {bot.hash: 0.0}
    assert tracker.mark_offline(bot.hash) is True
    assert tracker.mark_offline('missing-hash') is False
    seen = tracker.snapshot()[bot.hash]
    assert seen < 0
    # 之后收到在线活动，重新算在线。
    monkeypatch.setattr(OlivOS.API.time, 'monotonic', Mock(return_value=200.0))
    assert tracker.mark(bot.hash) is True
    assert tracker.snapshot()[bot.hash] == 200.0


def test_http_post_activity_merge_prefers_more_recent_explicit_offline(host):
    # 同一账号被多个 HTTP 服务跟踪时，按事件先后合并，明确离线不能被旧的在线时间盖掉。
    bot = OlivOS.API.bot_info_T(
        id=10070, platform_sdk='onebot', platform_platform='qq',
        platform_model='default', server_type='post', host='127.0.0.1', port=5700,
    )
    host.accounts = {bot.hash: bot}
    OlivOS.flaskServerAPI._http_post_servers.clear()
    services = [
        OlivOS.flaskServerAPI.server(
            'merge-first', 'merge-first', ['GET', 'POST'], '127.0.0.1', 0,
            tx_queue=queue.Queue(), bot_info_dict=host.accounts,
        ),
        OlivOS.flaskServerAPI.server(
            'merge-second', 'merge-second', ['GET', 'POST'], '127.0.0.1', 0,
            tx_queue=queue.Queue(), bot_info_dict=host.accounts,
        ),
    ]
    try:
        services[0].activity.mark(bot.hash, 100.0)
        merged = OlivOS.flaskServerAPI.http_post_activity()
        assert merged[bot.hash] == 100.0
        services[1].activity.mark_offline(bot.hash, 200.0)
        merged = OlivOS.flaskServerAPI.http_post_activity()
        assert merged[bot.hash] < 0
    finally:
        OlivOS.flaskServerAPI._http_post_servers.clear()


def test_onebot_http_post_service_deregisters_on_parent_terminate(client, host):
    # processing 模式下子进程被 terminate 不会回调父进程侧对象，停止后不能再报在线的旧活动。
    bot = OlivOS.API.bot_info_T(
        id=10071, platform_sdk='onebot', platform_platform='qq',
        platform_model='default', server_type='post', host='127.0.0.1', port=5700,
    )
    service = _onebot_post_service(host, bot)
    flask_client = service.Proc_config['Flask_app'].test_client()
    heartbeat = {
        'time': int(time.time()), 'self_id': bot.id, 'post_type': 'meta_event',
        'meta_event_type': 'heartbeat', 'status': {'online': True, 'good': True}, 'interval': 5000,
    }
    assert flask_client.post('/OlivOSMsgApi/qq/onebot/default', json=heartbeat).status_code == 200
    assert OlivOS.flaskServerAPI.http_post_activity()[bot.hash] > 0
    # WebUI 仍在 host.runtime 里持有这个对象时，也必须回到离线。
    host.runtime['test-onebot-post'] = service
    assert client.get('/api/status').json['account_connections'][bot.hash] == 'online'
    service.on_parent_terminate()
    # 停服后保留一条「明确离线」记录：账号在 WebUI 里显示离线，而不是变回未知。
    assert OlivOS.flaskServerAPI.http_post_activity()[bot.hash] < 0
    status = client.get('/api/status').json
    assert status['account_connections'][bot.hash] == 'offline'
    assert status['unknown'] == 0
    # 同一个账号重新起了服务，离线记录要让位给新的活动表。
    _onebot_post_service(host, bot)
    assert bot.hash not in OlivOS.flaskServerAPI._retired_activity


def test_account_activity_ignores_stale_event():
    """迟到的旧事件不能覆盖更新的在线/离线记录。"""
    bot = OlivOS.API.bot_info_T(
        id=10074, platform_sdk='onebot', platform_platform='qq',
        platform_model='default', server_type='post', host='127.0.0.1', port=5701,
    )
    activity = OlivOS.API.accountActivity({bot.hash: bot})

    activity.mark(bot.hash, 100.0)
    activity.mark(bot.hash, 90.0)
    assert activity.snapshot()[bot.hash] == 100.0

    activity.mark_offline(bot.hash, 95.0)
    assert activity.snapshot()[bot.hash] == 100.0

    activity.mark_offline(bot.hash, 110.0)
    assert activity.snapshot()[bot.hash] == -110.0


def test_runtime_status_prefers_newer_offline_record(client, host):
    """多份活动表里，后到的明确离线要压过更早的在线记录。"""
    bot = OlivOS.API.bot_info_T(
        id=10075, platform_sdk='onebot', platform_platform='qq',
        platform_model='default', server_type='post', host='127.0.0.1', port=5702,
    )
    bot.enable = True
    host.accounts = {bot.hash: bot}
    now = time.monotonic()

    class OlderOnline:
        Proc_type = 'flaskServerAPI'

        @staticmethod
        def account_activity():
            return {bot.hash: now - 5}

    class NewerOffline:
        Proc_type = 'flaskServerAPI'

        @staticmethod
        def account_activity():
            return {bot.hash: -(now - 1)}

    host.runtime.clear()
    host.runtime['older-online'] = OlderOnline()
    host.runtime['newer-offline'] = NewerOffline()

    status = client.get('/api/status').json
    assert status['account_connections'][bot.hash] == 'offline'
    assert status['unknown'] == 0


def test_detach_proc_registration_calls_hook_and_tolerates_plain_proc():
    from OlivOS.core.boot import bootAPI as boot_module

    calls = []

    class WithHook:
        def on_parent_terminate(self):
            calls.append('hook')

    class WithoutHook:
        pass

    boot_module.detach_proc_registration(WithHook())
    boot_module.detach_proc_registration(WithoutHook())
    assert calls == ['hook']


def _onebot_post_service(host, bot, other=None):
    OlivOS.flaskServerAPI._http_post_servers.clear()
    accounts = {bot.hash: bot}
    if other is not None:
        accounts[other.hash] = other
    host.accounts = accounts
    service = OlivOS.flaskServerAPI.server(
        'test-onebot-post', 'test-onebot-post', ['GET', 'POST'], '127.0.0.1', 0,
        tx_queue=queue.Queue(), bot_info_dict=accounts,
    )
    service.app()
    service.set_config()
    return service


def test_onebot_http_post_napcat_model_uses_default_report_path(client, host):
    # 实现端普遍 POST 到 /qq/onebot/default，账号模型却是 napcat_default。
    bot = OlivOS.API.bot_info_T(
        id=3520767439, platform_sdk='onebot', platform_platform='qq',
        platform_model='napcat_default', server_type='post', host='127.0.0.1', port=9873,
    )
    service = _onebot_post_service(host, bot)
    host.runtime['test-onebot-post'] = service
    flask_client = service.Proc_config['Flask_app'].test_client()
    heartbeat = {
        'time': int(time.time()), 'self_id': bot.id, 'post_type': 'meta_event',
        'meta_event_type': 'heartbeat', 'status': {'online': True, 'good': True}, 'interval': 5000,
    }
    assert flask_client.post('/OlivOSMsgApi/qq/onebot/default', json=heartbeat).status_code == 200
    status = client.get('/api/status').json
    assert status['account_connections'][bot.hash] == 'online'


def test_onebot_http_post_activity_visible_without_runtime_entry(client, host):
    # WebUI 在 init 列表里早于 flask 启动；不能只靠 host.runtime 里有没有 flask 对象。
    bot = OlivOS.API.bot_info_T(
        id=3520767439, platform_sdk='onebot', platform_platform='qq',
        platform_model='napcat_default', server_type='post', host='127.0.0.1', port=9873,
    )
    service = _onebot_post_service(host, bot)
    flask_client = service.Proc_config['Flask_app'].test_client()
    heartbeat = {
        'time': int(time.time()), 'self_id': bot.id, 'post_type': 'meta_event',
        'meta_event_type': 'heartbeat', 'status': {'online': True, 'good': True}, 'interval': 5000,
    }
    assert flask_client.post('/OlivOSMsgApi/qq/onebot/default', json=heartbeat).status_code == 200
    status = client.get('/api/status').json
    assert status['account_connections'][bot.hash] == 'online'


def test_onebot_http_post_heartbeat_can_report_offline(client, host):
    bot = OlivOS.API.bot_info_T(
        id=3520767439, platform_sdk='onebot', platform_platform='qq',
        platform_model='napcat_default', server_type='post', host='127.0.0.1', port=9873,
    )
    service = _onebot_post_service(host, bot)
    host.runtime['test-onebot-post'] = service
    flask_client = service.Proc_config['Flask_app'].test_client()
    online_hb = {
        'time': int(time.time()), 'self_id': bot.id, 'post_type': 'meta_event',
        'meta_event_type': 'heartbeat', 'status': {'online': True, 'good': True}, 'interval': 5000,
    }
    offline_hb = dict(online_hb, status={'online': False, 'good': False})
    assert flask_client.post('/OlivOSMsgApi/qq/onebot/default', json=online_hb).status_code == 200
    assert client.get('/api/status').json['account_connections'][bot.hash] == 'online'
    assert flask_client.post('/OlivOSMsgApi/qq/onebot/default', json=offline_hb).status_code == 200
    status = client.get('/api/status').json
    assert status['account_connections'][bot.hash] == 'offline'
    assert status['unknown'] == 0


def test_webhook_accounts_use_shared_listener_status(client, host, tmp_path, monkeypatch):
    from unittest.mock import Mock

    monkeypatch.chdir(tmp_path)
    bots = [OlivOS.API.bot_info_T(
        id=10010 + index, platform_sdk='qqGuildv2_link', platform_platform='qqGuild',
        platform_model='public', server_type='post',
    ) for index in range(3)]
    bots[2].enable = False
    mapping = {bot.hash: bot for bot in bots}
    host.accounts = mapping
    webhook = OlivOS.qqGuildv2WebhookServerAPI.server(
        'test-webhook', 'test-webhook', ['POST'], '127.0.0.1', 0,
        bot_info_dict=mapping, Flask_ssl_dir=str(tmp_path / 'ssl'),
    )
    host.runtime['webhook'] = webhook
    status = client.get('/api/status').json
    assert status['unknown'] == 0 and status['online'] == 0
    assert status['account_connections'][bots[0].hash] == 'offline'

    listener = Mock()

    def serving():
        status = client.get('/api/status').json
        assert status['online'] == 2 and status['unknown'] == 0
        assert status['account_connections'][bots[0].hash] == 'online'
        assert status['account_connections'][bots[1].hash] == 'online'
        assert status['account_connections'][bots[2].hash] == 'disabled'
    listener.serve_forever.side_effect = serving
    monkeypatch.setattr(OlivOS.wsgiBridgeAPI, 'WSGIServer', Mock(return_value=listener))
    monkeypatch.setattr(webhook, '_run_watchdog', lambda: None)
    webhook.run()
    assert not webhook.webhook_online
    assert client.get('/api/status').json['online'] == 0
    webhook._webhook_stopped.clear()
    webhook._webhook_last_ready.value = time.monotonic() - 3600
    assert not webhook.webhook_online
    webhook.on_terminate()
    listener.start.side_effect = OSError('test bind failure')
    with pytest.raises(OSError, match='test bind failure'):
        webhook.run()
    assert not webhook.webhook_online


def test_webhook_watchdog_updates_and_clears_status(tmp_path, monkeypatch):
    from unittest.mock import Mock

    webhook = OlivOS.qqGuildv2WebhookServerAPI.server(
        'test-webhook', 'test-webhook', ['POST'], '127.0.0.1', 0,
        Flask_ssl_dir=str(tmp_path / 'ssl'),
    )
    monkeypatch.setattr(_policy, 'qqGuildv2WebhookHeartbeatInterval', .01)
    webhook._self_probe = Mock(return_value=True)
    watcher = threading.Thread(target=webhook._run_watchdog)
    watcher.start()
    try:
        deadline = time.monotonic() + 2
        while not webhook.webhook_online and time.monotonic() < deadline:
            time.sleep(.01)
        assert webhook.webhook_online
        webhook._self_probe.return_value = False
        deadline = time.monotonic() + 2
        while webhook.webhook_online and time.monotonic() < deadline:
            time.sleep(.01)
        assert not webhook.webhook_online
    finally:
        webhook.on_terminate()
        watcher.join(timeout=2)
        assert not watcher.is_alive()


def test_webhook_listener_does_not_resolve_hostname_on_start(tmp_path, monkeypatch):
    from unittest.mock import Mock

    webhook = OlivOS.qqGuildv2WebhookServerAPI.server(
        'test-webhook', 'test-webhook', ['POST'], '127.0.0.1', 0,
        Flask_ssl_dir=str(tmp_path / 'ssl'),
    )
    listener = Mock()
    listener.serve_forever.side_effect = KeyboardInterrupt
    factory = Mock(return_value=listener)
    monkeypatch.setattr(OlivOS.wsgiBridgeAPI, 'WSGIServer', factory)
    monkeypatch.setattr(webhook, '_run_watchdog', lambda: None)
    monkeypatch.setattr(OlivOS.qqGuildv2WebhookServerAPI.socket, 'getfqdn',
                        lambda name: pytest.fail(f'unexpected reverse DNS for {name}'))
    with pytest.raises(KeyboardInterrupt):
        webhook.run()
    assert factory.call_args.kwargs['environ']['SERVER_NAME'] == '127.0.0.1'


def test_webhook_listener_status_visible_from_child_process(client, host, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
    bot = OlivOS.API.bot_info_T(
        id=10010, platform_sdk='qqGuildv2_link', platform_platform='qqGuild',
        platform_model='public', server_type='post',
    )
    host.accounts = {bot.hash: bot}
    webhook = OlivOS.qqGuildv2WebhookServerAPI.server(
        'test-webhook', 'test-webhook', ['POST'], '127.0.0.1', port,
        bot_info_dict=host.accounts, Flask_ssl_dir=str(tmp_path / 'ssl'),
    )
    host.runtime['webhook'] = webhook
    process = webhook.start_unity('processing')
    try:
        deadline = time.monotonic() + 15
        while not webhook.webhook_online and process.is_alive() and time.monotonic() < deadline:
            time.sleep(.05)
        assert webhook.webhook_online, (
            f'webhook child: alive={process.is_alive()}, exitcode={process.exitcode}, '
            f'last_ready={webhook._webhook_last_ready.value}, stopped={webhook._webhook_stopped.is_set()}'
        )
        assert client.get('/api/status').json['account_connections'][bot.hash] == 'online'
        webhook.on_terminate()
        assert client.get('/api/status').json['account_connections'][bot.hash] == 'offline'
    finally:
        process.terminate()
        process.join(timeout=5)
        assert not process.is_alive()


def test_schema_presets_match_native_metadata(client):
    schema = client.get('/api/accounts/schema').json
    native = OlivOS.accountMetadataAPI.getAccountEditorMetadata()
    assert len(schema['presets']) == len(native['type_list']) - 1
    for preset in schema['presets']:
        mapping = OlivOS.accountMetadataAPI.accountTypeMappingList[preset['title']]
        assert [preset['platform_type'], preset['sdk_type'], preset['model_type'],
                str(preset['server']['auto']), preset['server']['type']] == mapping
        assert preset['model_type'] in schema['hierarchy'][preset['sdk_type']][preset['platform_type']]
        assert len(preset['fields']) == len(native['type_mapping_list_Entry_slot'][preset['title']])
    assert schema['qsign_limit'] == 10


def commit_request(host):
    packet = host.Proc_info.control_queue.get(timeout=2)
    assert packet.action == 'webui_accounts'
    host.commit_accounts(packet.key['request_id'], {})


def test_account_roundtrip_preserves_secrets_and_emits_hot_reload(client, host):
    old = next(iter(host.accounts.values()))
    body = client.get('/api/accounts').json
    text = json.dumps(body)
    assert old.password in text and old.post_info.access_token in text
    assert old.extends['app_secret'] in text
    row = body['account'][0]
    assert row['password'] == old.password
    del row['password']
    del row['server']['access_token']
    row['enable'] = False
    row['debug'] = True
    row['id'] = '10002'
    worker = threading.Thread(target=commit_request, args=(host,))
    worker.start()
    response = client.post('/api/accounts', json=body)
    worker.join(timeout=2)
    assert response.status_code == 200, response.json
    loaded = OlivOS.accountAPI.Account.load(str(host.account_path), host)
    saved = next(iter(loaded.values()))
    assert saved.id == 10002 and not saved.enable and saved.debug_mode
    assert saved.password == old.password
    assert saved.post_info.access_token == old.post_info.access_token
    assert saved.extends == old.extends
    assert host.account_path.with_name('account.json.webui-backup').is_file()
    assert [host.Proc_info.control_queue.get_nowait().action for _ in range(3)] == [
        'call_account_update', 'call_system_stop_type_event', 'call_system_event']


def test_account_conflict_rejects_stale_gui_snapshot(client, host):
    body = client.get('/api/accounts').json
    next(iter(host.accounts.values())).debug_mode = True
    OlivOS.accountAPI.Account.save(str(host.account_path), host, host.accounts)
    worker = threading.Thread(target=commit_request, args=(host,))
    worker.start()
    response = client.post('/api/accounts', json=body)
    worker.join(timeout=2)
    assert response.status_code == 409
    assert next(iter(OlivOS.accountAPI.Account.load(str(host.account_path), host).values())).debug_mode


def test_account_reads_are_quiet_and_still_detect_external_changes(client, host, monkeypatch):
    messages = []
    monkeypatch.setattr(host, 'log', lambda *args: messages.append(args))
    before = host.account_path.read_bytes()
    initial = client.get('/api/accounts').json
    assert client.get('/api/accounts').json == initial
    changed = copy.deepcopy(host.accounts)
    next(iter(changed.values())).debug_mode = True
    OlivOS.accountAPI.Account.save(str(host.account_path), host, changed)
    latest = client.get('/api/accounts').json
    assert latest['revision'] != initial['revision'] and latest['account'][0]['debug']
    assert not next(iter(host.accounts.values())).debug_mode
    # HTTP 访问日志正常记录；读账号不能产生存储层日志或触发配置写入。
    assert all(message[1].startswith('WebUI HTTP ') for message in messages)
    assert host.Proc_info.control_queue.empty()
    messages.clear()
    pageAPI._AccountReadLogger(host).log(3, 'warning')
    assert messages == [(3, 'warning')]
    host.account_path.write_text('broken', encoding='utf-8')
    assert client.get('/api/accounts').status_code == 400
    assert host.account_path.read_text(encoding='utf-8') == 'broken'
    host.account_path.write_bytes(before)


@pytest.mark.parametrize('tag, expected', [
    ('1.0.9', 'available'), ('1.0.8', 'latest'), ('1.0.7', 'ahead'), (None, 'error'),
])
def test_update_checks_report_the_actual_result(host, monkeypatch, tag, expected):
    updater = OlivOS.updateAPI
    monkeypatch.setattr(updater, '_offer', None)
    identity = {'tag': '1.0.8', 'svn': 308, 'platform': 'linux-x64-cli'}
    monkeypatch.setattr(updater.olivos_booter, 'release_identity', lambda: identity)
    monkeypatch.setattr(updater.olivos_booter, 'runtime_info', lambda: {'update_supported': True})
    monkeypatch.setattr(OlivOS.infoAPI, 'OlivOS_Version', '1.0.8')

    def fetch(channel, platform):
        if tag is None:
            raise ValueError('fixture unavailable')
        assert (channel, platform) == ('latest', 'linux-x64-cli')
        return dict(identity, tag=tag, version=tag)

    monkeypatch.setattr(updater, 'fetch_artifact', fetch)
    before = time.time()
    updater.check_update({'request_id': 'check', 'started_at': before}, host.Proc_info.control_queue)
    result = host.Proc_info.control_queue.get_nowait()
    assert result.key['target']['type'] == 'webUI'
    assert result.key['data']['action'] == 'update_check_result'
    assert result.key['data']['status'] == expected
    assert result.key['data']['started_at'] >= before
    host.consume(result)
    event = host.snapshot('events')[-1]
    assert event['type'] == 'update_check_result' and event['status'] == expected
    assert host.update_available == (expected == 'available')


def test_validation_rejects_malformed_accounts_without_writes(client, host):
    before = host.account_path.read_bytes()
    body = client.get('/api/accounts').json
    for invalid in [[], {}, {'account': []}, dict(body, account=[{'server': []}])]:
        assert client.post('/api/accounts', json=invalid).status_code == 400
    body['account'][0]['server']['port'] = 'invalid'
    assert client.post('/api/accounts', json=body).status_code == 400
    assert host.account_path.read_bytes() == before
    assert host.Proc_info.control_queue.empty()


def test_qsign_removal_keeps_the_right_masked_key(client, host):
    old = next(iter(host.accounts.values()))
    body = client.get('/api/accounts').json
    row = body['account'][0]
    row['extends']['qsign-server'] = [dict(row['extends']['qsign-server'][1], _source_index=1)]
    restored = next(iter(pageAPI.parse_accounts(body, host.accounts).values()))
    assert restored.extends['qsign-server'] == [old.extends['qsign-server'][1]]


def test_native_default_id_generation_is_preserved():
    token = secrets.token_urlsafe(16)
    fields = OlivOS.accountAPI.normalizeAccountFields({
        'id': '', 'password': '', 'server_auto': 'True', 'server_type': 'websocket', 'host': '',
        'port': '', 'access_token': token, 'platform_sdk': 'discord_link', 'platform_platform': 'discord',
        'platform_model': 'default',
    })
    import hashlib
    assert fields['id'] == int(hashlib.md5(token.encode()).hexdigest(), 16)


def test_native_telegram_id_uses_token_prefix():
    fields = OlivOS.accountAPI.normalizeAccountFields({
        'id': '', 'password': '', 'server_auto': 'True', 'server_type': 'post', 'host': '',
        'port': '', 'access_token': '123456789:fixture-secret', 'platform_sdk': 'telegram_poll',
        'platform_platform': 'telegram', 'platform_model': 'default',
    })
    assert (fields['id'], fields['password'], fields['host'], fields['port']) == (
        '123456789', 'NONEED', 'https://api.telegram.org', '443')


def test_native_telegram_id_falls_back_to_md5_without_numeric_prefix():
    token = 'fixture-telegram-token'
    fields = OlivOS.accountAPI.normalizeAccountFields({
        'id': '', 'password': '', 'server_auto': 'True', 'server_type': 'post', 'host': '',
        'port': '', 'access_token': token, 'platform_sdk': 'telegram_poll',
        'platform_platform': 'telegram', 'platform_model': 'default',
    })
    import hashlib
    assert fields['id'] == int(hashlib.md5(token.encode()).hexdigest(), 16)


def test_logs_filter_tail_and_bounded_replay(client, host):
    path = host.root / 'logfile/OlivOS_logfile_unity.log'
    path.parent.mkdir()
    path.write_text('[2026-09-18 10:00:00] - [INFO] - hello\n'
                    '[2026-09-18 10:00:01] - [ERROR] - failure\ntraceback\n', encoding='utf-8')
    response = client.get('/api/logs?level=4&tail=2')
    assert [item['text'] for item in response.json['items']] == ['failure', 'traceback']
    assert client.get('/api/logs?level=99').status_code == 400
    for i in range(host.limit + 30):
        send(host, {'action': 'logger', 'event': 'log', 'data': {'data': {'log_level': 2}, 'str': str(i)}})
    assert len(host.snapshot('logs')) == host.limit
    for i in range(host.limit + 30):
        host.publish('logs', {'level': 0, 'text': f'debug-{i}'})
    assert len(host.snapshot('logs', level=2)) == host.limit
    assert all(item['level'] == 0 for item in host.snapshot('logs'))
    response = client.get('/api/logs?level=2&tail=5').json
    assert len(response['items']) == 5 and all(item['level'] == 2 for item in response['items'])
    host.publish('logs', {'level': 3, 'text': 'warning'})
    host.publish('logs', {'level': 5, 'text': 'fatal'})
    response = client.get('/api/logs?level=2,3').json
    assert len(response['items']) == host.limit
    assert {item['level'] for item in response['items']} == {2, 3}
    assert response['items'][-1]['text'] == 'warning'
    assert client.get('/api/logs?level=2,99').status_code == 400
    assert [item['text'] for item in pageAPI.log_tail(path, 5, (2,))] == ['hello']
    assert [item['text'] for item in pageAPI.log_tail(path, 5, (2, 4))] == ['hello', 'failure', 'traceback']


@pytest.mark.parametrize('model', list(serverAPI.TERMINAL_TYPES))
def test_all_six_terminal_inputs(client, host, model):
    bot_hash = next(iter(host.accounts))
    host.accounts[bot_hash].platform.update(sdk='onebot', model={
        'napcat': 'napcat_show', 'gocqhttp': 'gocqhttp_show', 'walleq': 'walleq_show',
        'cwcb': 'ComWeChatBotClient', 'opqbot': 'opqbot_auto', 'virtual_terminal': 'default',
    }[model])
    if model == 'virtual_terminal':
        host.accounts[bot_hash].platform['sdk'] = 'terminal_link'
    send(host, {'action': model, 'event': 'init', 'hash': bot_hash})
    host.terminal_input(model, bot_hash, {'data': 'test'})
    packet = host.Proc_info.control_queue.get_nowait()
    assert packet.key['target'] == {'type': serverAPI.TERMINAL_TYPES[model], 'hash': bot_hash, 'fliter': 'rx_only'}
    assert packet.key['data']['action'] == 'input'
    if model == 'virtual_terminal':
        assert packet.key['data']['user_conf'] == {}
    assert client.get('/api/terminals').json['items'][0]['hash'] == bot_hash
    host.accounts[bot_hash].enable = False
    with pytest.raises(ValueError):
        host.terminal_input(model, bot_hash, {'data': 'test'})


def test_qrcode_private_and_path_guard(client, host):
    bot_hash = next(iter(host.accounts))
    host.accounts[bot_hash].platform.update(sdk='onebot', model='napcat_show')
    image = host.root / 'conf/qr.png'
    image.write_bytes(base64.b64decode(
        'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aWQAAAABJRU5ErkJggg=='))
    send(host, {'action': 'napcat', 'event': 'init', 'hash': bot_hash})
    send(host, {'action': 'napcat', 'event': 'qrcode', 'hash': bot_hash, 'path': str(image)})
    endpoint = f'/api/terminal/napcat/{bot_hash}/qrcode'
    assert client.get(endpoint).status_code == 200
    assert host.app.test_client().get(endpoint).status_code == 401
    send(host, {'action': 'napcat', 'event': 'qrcode', 'hash': bot_hash, 'path': '../outside.png'})
    assert host.terminals[('napcat', bot_hash)]['qrcode'] == str(image)


def install_plugin(host):
    root = host.root / 'plugin/app/folder/demo'
    (root / 'webui').mkdir(parents=True)
    (root / 'webui/index.html').write_text('<h1>demo</h1>', encoding='utf-8')
    (root / 'app.json').write_text('{}', encoding='utf-8')
    host.plugin_roots = {'demo': str(root)}
    host.plugins = {'demo': ['Demo', '1', 'Author', [['Menu', 'demo', 'open']], 'info', 'folder', 1]}
    host.plugin_pages = [{'title': 'Demo', 'type': 'iframe', 'path': 'webui/index.html', 'namespace': 'demo'}]
    host.plugin_webui_paths['demo'] = ['webui/']
    return root


def test_plugin_mount_login_traversal_and_menu_roundtrip(client, host):
    install_plugin(host)
    assert client.get('/plugin/demo/webui/index.html').status_code == 401
    session = client.post('/api/login').json['session']
    page = client.get('/plugin/demo/webui/index.html')
    assert page.status_code == 200
    csp = page.headers['Content-Security-Policy']
    assert 'sandbox allow-scripts' in csp
    # 常规浏览器能力都要放行，避免「缺一个补一个」
    for token in ('allow-forms', 'allow-modals', 'allow-downloads', 'allow-popups',
                  'allow-popups-to-escape-sandbox'):
        assert token in csp, token
    # 沙箱底线：插件页与宿主 WebUI 同源，绝不能给 allow-same-origin
    assert 'allow-same-origin' not in csp
    assert client.get('/plugin/demo/../app.json').status_code == 404
    assert client.get('/plugin/demo/%2e%2e/app.json').status_code == 404
    response = client.post('/api/plugin_event', json={
        'namespace': 'demo', 'event': 'read', 'session': session, 'request_id': 'r1', 'payload': {'value': 4}})
    assert response.status_code == 202
    packet = host.Proc_info.control_queue.get_nowait()
    event = OlivOS.API.Event(packet, Proc=OlivOS.pluginAPI.shallow(control_queue=host.Proc_info.control_queue))
    event.plugin_info.update(namespace='demo', control_queue=host.Proc_info.control_queue)
    assert event.data.payload == {'value': 4}
    assert event.send('webui', 'r1', {'value': 5}) is True
    host.consume(host.Proc_info.control_queue.get_nowait())
    assert host.snapshot('events', session=session)[0]['payload'] == {'value': 5}
    assert host.snapshot('events', session='another-browser') == []
    assert client.post('/api/logout', json={'session': session}).status_code == 200
    assert client.get('/plugin/demo/webui/index.html').status_code == 401


def test_plugin_folder_open_uses_system_file_manager(client, host, monkeypatch):
    opened = []
    monkeypatch.setattr(pageAPI, 'open_directory', opened.append)
    assert host.app.test_client().post('/api/plugins/open').status_code == 401
    directory = host.root / 'plugin/app'
    assert client.post('/api/plugins/open').status_code == 400
    assert opened == []
    directory.mkdir(parents=True)
    response = client.post('/api/plugins/open')
    assert response.status_code == 200
    assert Path(response.json['path']) == directory
    assert opened == [directory]


def test_plugin_folder_open_reports_opener_failure(client, host, monkeypatch):
    """打开失败时必须回传真实原因，而不是落到「无法读取文件」这个通用处理器。"""
    def boom(_path):
        raise OSError('运行 OlivOS 的环境没有可用的桌面会话，无法打开文件管理器')

    monkeypatch.setattr(pageAPI, 'open_directory', boom)
    (host.root / 'plugin/app').mkdir(parents=True, exist_ok=True)
    response = client.post('/api/plugins/open')
    assert response.status_code == 500
    assert '桌面会话' in response.json['error']


def test_plugin_list_preserves_gui_and_adds_webui(host):
    shallow = OlivOS.pluginAPI.shallow(control_queue=host.Proc_info.control_queue)
    shallow.plugin_models_call_list = ['demo']
    shallow.plugin_models_dict = {'demo': {
        'name': 'Demo', 'namespace': 'demo', 'author': 'Author', 'version': '1',
        'svn': 1, 'priority': 1, 'info': '', 'menu_config': [],
        'webui_config': [{'title': 'Demo', 'type': 'iframe', 'path': 'webui/index.html'}],
        'webui_root': str(host.root / 'plugin/app/demo')}}
    shallow.sendPluginList()
    packet = host.Proc_info.control_queue.get_nowait()
    payload = packet.key['data']['data']
    assert len(payload['shallow_plugin_data_dict']['demo']) == 7
    assert payload['shallow_plugin_order_list'] == ['demo']
    assert payload['shallow_plugin_priority_dict']['demo']['effective'] == 1
    assert payload['priority_only'] is False
    serverAPI.forward_packet(packet, {host.Proc_name: host})
    host.consume(host.Proc_info.rx_queue.get_nowait())
    assert host.plugin_pages[0]['namespace'] == 'demo'
    assert not host.snapshot('events')[-1]['ready']
    shallow.Proc_data['webui_load_started'] = time.time()
    shallow.sendPluginList(ready=True)
    while not host.Proc_info.control_queue.empty():
        host.consume(host.Proc_info.control_queue.get_nowait())
    event = host.snapshot('events')[-1]
    assert event['ready'] and event['started_at'] == shallow.Proc_data['webui_load_started']


@pytest.mark.parametrize('action', ['update_check_result', 'update_install_result'])
def test_update_results_reach_webui_only_from_its_control_target(host, action):
    ctx = SimpleNamespace(procs={host.Proc_name: host}, models={host.Proc_name: {
        'type': 'webUI', 'name': host.Proc_name}})
    for target in ('webUI', 'nativeWinUI'):
        bootControlAPI.handle_send(ctx, OlivOS.API.Control.packet('send', {
            'target': {'type': target, 'fliter': 'rx_only'},
            'data': {'action': action, 'status': 'error', 'request_id': 'attempt'},
        }))
    host.consume(host.Proc_info.rx_queue.get_nowait())
    assert host.Proc_info.rx_queue.empty()
    event, = host.snapshot('events')
    assert event['type'] == action and event['request_id'] == 'attempt'


def test_update_progress_reaches_event_stream_once_without_private_fields(host):
    ctx = SimpleNamespace(procs={host.Proc_name: host}, models={host.Proc_name: {
        'type': 'webUI', 'name': host.Proc_name}})
    host.update_available = True
    request = {'request_id': 'attempt', 'started_at': 42.5, 'candidate_id': 'private'}
    control = host.Proc_info.control_queue
    OlivOS.updateAPI.publish_result(control, 'update_progress', request, 'downloading',
                                    downloaded=8192, total=None, attempt=2)
    packet = control.get_nowait()
    packet.key['data'].update(url='https://private.invalid/?token=secret', candidate_id='private',
                              error='private', instance_id='untrusted')
    bootControlAPI.handle_send(ctx, packet)
    bootControlAPI.handle_send(ctx, control.get_nowait())
    host.consume(host.Proc_info.rx_queue.get_nowait())
    assert control.empty() and host.Proc_info.rx_queue.empty()
    event, = host.snapshot('events')
    assert event.pop('sequence') > 0
    assert event == {'type': 'update_progress', 'status': 'downloading', 'request_id': 'attempt',
                     'started_at': 42.5, 'downloaded': 8192, 'total': None, 'attempt': 2,
                     'instance_id': host.instance_id}
    assert host.update_available is True


def write_plugin_priority(host, content):
    path = host.root / pageAPI.PLUGIN_PRIORITY_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content if isinstance(content, str) else json.dumps(content), encoding='utf-8')
    return path


def test_plugin_list_reports_priority_order_and_revision(client, host):
    write_plugin_priority(host, {'version': 1, 'plugins': {'demo': {'priority': 100}}})
    send(host, {'action': 'update_data', 'data': {
        'shallow_plugin_data_dict': {'demo': ['Demo', '1(1)', 'A', None, '', '', 100]},
        'shallow_plugin_order_list': ['demo'],
        'shallow_plugin_priority_dict': {'demo': {
            'default': 30000, 'user': 100, 'effective': 100, 'source': 'user'}},
    }})
    result = client.get('/api/plugins').json
    assert result['shallow_plugin_order_list'] == ['demo']
    assert result['shallow_plugin_priority_dict']['demo']['effective'] == 100
    assert result['priority_error'] is None
    assert result['revision'] == pageAPI.plugin_priority_revision(
        json.loads((host.root / pageAPI.PLUGIN_PRIORITY_PATH).read_text(encoding='utf-8')))


def test_plugin_priority_update_writes_file_and_reloads_loader(client, host):
    path = write_plugin_priority(host, {'version': 1, 'plugins': {
        'demo': {'priority': 100, 'before': ['other']},
        'other': {'priority': 200},
    }})
    revision = client.get('/api/plugins').json['revision']
    response = client.put('/api/plugins/priority', json={
        'revision': revision, 'plugins': {'demo': 50, 'other': None}})
    assert response.status_code == 200
    document = json.loads(path.read_text(encoding='utf-8'))
    assert document['plugins']['demo'] == {'priority': 50, 'before': ['other']}
    assert 'other' not in document['plugins']
    assert response.json['revision'] == pageAPI.plugin_priority_revision(document)
    assert path.with_name(path.name + '.webui-backup').exists()
    packet = host.Proc_info.control_queue.get_nowait()
    assert packet.action == 'send'
    assert packet.key['target'] == {'type': 'plugin', 'fliter': 'control_only'}
    assert packet.key['data'] == {'action': 'plugin_priority_reload'}


def test_plugin_priority_update_rejects_stale_revision(client, host):
    write_plugin_priority(host, {'version': 1, 'plugins': {}})
    revision = client.get('/api/plugins').json['revision']
    write_plugin_priority(host, {'version': 1, 'plugins': {'demo': {'priority': 1}}})
    response = client.put('/api/plugins/priority', json={
        'revision': revision, 'plugins': {'demo': 2}})
    assert response.status_code == 409
    document = json.loads((host.root / pageAPI.PLUGIN_PRIORITY_PATH).read_text(encoding='utf-8'))
    assert document['plugins']['demo']['priority'] == 1


def test_plugin_priority_update_creates_missing_file(client, host):
    path = host.root / pageAPI.PLUGIN_PRIORITY_PATH
    assert not path.exists()
    revision = client.get('/api/plugins').json['revision']
    response = client.put('/api/plugins/priority', json={
        'revision': revision, 'plugins': {'demo': 100}})
    assert response.status_code == 200
    assert json.loads(path.read_text(encoding='utf-8')) == {
        'version': 1, 'plugins': {'demo': {'priority': 100}}}


@pytest.mark.parametrize('body', [
    {'plugins': {'demo': 1}},
    {'revision': 'stale'},
    {'revision': 'stale', 'plugins': {}},
    {'revision': 'stale', 'plugins': {'': 1}},
    {'revision': 'stale', 'plugins': {'demo': True}},
    {'revision': 'stale', 'plugins': {'demo': 1.5}},
    {'revision': 'stale', 'plugins': {'demo': 'high'}},
    {'revision': 'stale', 'plugins': {'demo': -1}},
])
def test_plugin_priority_update_rejects_invalid_body(client, body):
    assert client.put('/api/plugins/priority', json=body).status_code == 400


def test_plugin_priority_corrupted_file_blocks_edits(client, host):
    path = write_plugin_priority(host, '{not json')
    result = client.get('/api/plugins').json
    assert result['revision'] is None and result['priority_error']
    response = client.put('/api/plugins/priority', json={
        'revision': 'anything', 'plugins': {'demo': 1}})
    assert response.status_code == 409
    assert path.read_text(encoding='utf-8') == '{not json'


def test_packaging_and_shallow_config():
    static_root = Path(__file__).resolve().parents[1] / 'OlivOS/webUI/static'
    assets = assetAPI.load(static_root)
    for name in assets['files']:
        assert (static_root / name).is_file()
    user_config = {'system': {}, 'models': {}}
    assert 'OlivOS_webUI' not in user_config.get('models', {})
    patched = OlivOS.bootAPI.get_patch_config(copy.deepcopy(OlivOS.bootDataAPI.default_Conf), user_config)
    model = patched['models']['OlivOS_webUI']
    assert model['type'] == 'webUI'
    assert model['enable'] is True
    assert model['server'] == serverAPI.DEFAULT_SERVER
    assert model['name'] in patched['system']['init'] and model['rx_queue'] in patched['queue']


@pytest.mark.skipif(os.name != 'nt', reason='Windows tray menu')
def test_tray_default_opens_webui(monkeypatch):
    from types import SimpleNamespace

    calls = []
    root = SimpleNamespace(
        webui_root=str(Path.cwd()),
        UIData={'shallow_menu_list': [['打开终端', lambda: calls.append('terminal')]]},
        openWebUI=lambda: calls.append('webui'),
        changeWebUIPassword=lambda: calls.append('reset'),
    )
    monkeypatch.setattr(serverAPI, 'browser_url', lambda root: 'http://127.0.0.1:20480')
    tray = OlivOS.nativeWinUIAPI.shallow('test', '', root)
    tray.refreshData()
    menu = tray.UIObject['shallow_menu']
    # WebUI 入口注入两项：默认项打开 WebUI，第二项修改密码，其后才是主菜单。
    items = list(menu)
    assert [item.default for item in items] == [True, False, False]
    menu(None)
    assert calls == ['webui']
    items[2](None)
    assert calls == ['webui', 'terminal']
    items[1](None)
    assert calls == ['webui', 'terminal', 'reset']
    monkeypatch.setattr(serverAPI, 'browser_url', lambda root: None)
    tray.refreshData()
    assert len(list(tray.UIObject['shallow_menu'])) == 1


@pytest.fixture
def live_host(host):
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        host.config['port'] = listener.getsockname()[1]
    thread = threading.Thread(target=host.run, daemon=True)
    thread.start()
    assert host.ready.wait(5) and host.error is None
    yield host
    host.on_terminate()
    thread.join(timeout=5)
    assert not thread.is_alive()


def test_tk_bridge_uses_live_socket_not_forwarded_headers(live_host, monkeypatch):
    bridge = live_host.tk_bridge
    monkeypatch.setattr(serverAPI.tkBridgeAPI.platform, 'system', lambda: 'Windows')
    bridge.update({'generation': 'g1', 'tk_ready': True, 'panels': [
        {'namespace': 'fixture', 'event': 'settings', 'title': '只读设置'},
    ]})
    with live_host.lock:
        token = live_host.new_browser_token()
    headers = {'X-Auth-Token': token, 'X-Forwarded-For': '192.0.2.1'}
    assert not live_host.app.test_client().get('/api/tk_bridge', headers=headers).json['panels'][0]['available']

    async def scenario():
        url = f"http://127.0.0.1:{live_host.config['port']}/api/tk_bridge"
        async with aiohttp.ClientSession() as client:
            async with client.get(url, headers=headers) as response:
                assert response.status == 200 and (await response.json())['panels'][0]['available']
            async with client.get(url) as response:
                assert response.status == 401

    asyncio.run(scenario())


def test_tk_bridge_reports_invalid_profiles_without_overwriting_preferences(client, host):
    from OlivOS.webUI.tkBridgeAPI import CONFIG

    path = host.root / CONFIG
    path.parent.mkdir(exist_ok=True)
    config = '{"version":1,"plugins":{"fixture":{"settings":true}}}'
    path.write_text(config, encoding='utf-8')
    error = 'Tk 兼容描述无法读取，请先修复 conf/plugin_tk_profiles.json'
    host.tk_bridge.update({'generation': 'g1', 'tk_ready': False, 'panels': [], 'profile_error': error})
    state = client.get('/api/tk_bridge').json
    assert state['error'] == error and state['revision']
    assert not state['panels'][0]['available'] and state['panels'][0]['enabled']
    assert path.read_text(encoding='utf-8') == config


@pytest.mark.parametrize('end', ['logout', 'reload', 'shutdown', 'expiry'])
def test_tk_bridge_inflight_open_cannot_survive_revocation(host, monkeypatch, end):
    from concurrent.futures import ThreadPoolExecutor

    route = '/api/tk_bridge'
    fields = {'namespace': 'fixture', 'event': 'settings'}
    address = ('127.0.0.1', 9090)
    environ = {'olivos.tk_bridge.peer': address, 'olivos.tk_bridge.local': address}
    bridge = host.tk_bridge
    monkeypatch.setattr(serverAPI.tkBridgeAPI.platform, 'system', lambda: 'Windows')
    bridge.listen([address])
    metadata = {'generation': 'g1', 'tk_ready': True, 'panels': [dict(fields, title='只读设置')]}
    bridge.update(metadata)
    send(host, {'action': 'update_data', 'data': {'shallow_plugin_priority_dict': {}}})
    with host.lock:
        owner_headers = {'X-Auth-Token': host.new_browser_token()}
        other_headers = {'X-Auth-Token': host.new_browser_token()}
    client = host.app.test_client()
    settings = client.get(route, headers=owner_headers, environ_overrides=environ).json
    assert settings['generation'] == 'g1' and settings['panels'][0]['available']
    put = client.put(route + '/config', headers=owner_headers, environ_overrides=environ,
                     json=dict(fields, enabled=True, revision=settings['revision']))
    assert put.status_code == 200 and not put.json['panels'][0]['applied']

    def intent():
        return host.Proc_info.control_queue.get(timeout=1).key['data']

    def reply(data, **extra):
        send(host, dict(data, action='tk_bridge_reply', code=None, **extra))

    configure = intent()
    assert configure['op'] == 'configure'
    reply(configure)
    with ThreadPoolExecutor() as pool:
        pending = pool.submit(host.app.test_client().post, route, headers=owner_headers,
                              environ_overrides=environ, json=dict(fields, op='open'))
        opened = intent()
        assert opened['op'] == 'open'
        other = client.post(route, headers=other_headers, environ_overrides=environ,
                            json=dict(fields, op='close', bridge_id=opened['bridge_id']))
        assert other.status_code == 200 and host.Proc_info.control_queue.empty()
        if end == 'logout':
            assert client.post('/api/logout', headers=owner_headers, json={}).status_code == 200
        elif end == 'reload':
            send(host, {'action': 'update_data', 'data': {'ready': False}})
        elif end == 'shutdown':
            host.on_terminate()
            bridge.update(metadata)
        else:
            monkeypatch.setattr(bridge, 'clock', lambda: opened['expires'] + 1)
            bridge.maintain()
        revoke = intent()
        assert revoke['op'] == 'revoke' and revoke['bridge_id'] == opened['bridge_id']
        reply(opened, snapshot={'revision': 'old', 'sections': []})
        response = pending.result(timeout=1)
        assert response.json['code'] == {
            'logout': 'auth', 'reload': 'stale_generation', 'shutdown': 'stale_generation', 'expiry': 'panel_closed',
        }[end]
        assert 'snapshot' not in response.json
        reply(revoke)


def test_busy_port_advances_and_tray_uses_actual_port(host, monkeypatch):
    import urllib.request
    import subprocess
    import sys

    working_dir = host.root / 'other-working-directory'
    working_dir.mkdir()
    monkeypatch.chdir(working_dir)

    with socket.socket() as occupied:
        occupied.bind(('127.0.0.1', 0))
        occupied.listen()
        requested = occupied.getsockname()[1]
        host.config['port'] = requested
        worker = threading.Thread(target=host.run, daemon=True)
        worker.start()
        try:
            assert host.ready.wait(5) and host.error is None
            assert host.config['port'] > requested
            assert Path.cwd() != host.root
            assert serverAPI.browser_url(host.root) == f"http://127.0.0.1:{host.config['port']}"
            with urllib.request.urlopen(serverAPI.browser_url(host.root) + '/api/health', timeout=3) as response:
                health = json.load(response)
                assert health['status'] == 'OK'
                assert health['version'] == OlivOS.infoAPI.OlivOS_Version_Short
                assert health['version_slogan'] == OlivOS.infoAPI.OlivOS_Version_Slogan
            result = subprocess.run([
                sys.executable, '-c',
                'import sys; from OlivOS.webUI.serverAPI import browser_url; print(browser_url(sys.argv[1]))',
                str(host.root),
            ], capture_output=True, text=True, timeout=15, check=True)
            assert result.stdout.strip() == serverAPI.browser_url(host.root)
        finally:
            host.on_terminate()
            worker.join(timeout=5)
        assert not worker.is_alive()
        assert not host.listen_path.exists()


@pytest.mark.skipif(os.name != 'nt', reason='WSAEACCES 是 Windows 的端口保留错误码')
def test_windows_reserved_port_error_advances(host, monkeypatch):
    # Windows 对系统保留端口返回 WSAEACCES 而不是 WSAEADDRINUSE，WebUI 也应顺延端口。
    import errno

    real_start = serverAPI.web.TCPSite.start
    attempts = []

    async def start(site):
        attempts.append(site._port)
        if len(attempts) == 1:
            raise OSError(errno.EACCES, 'test reserved port')
        await real_start(site)

    monkeypatch.setattr(serverAPI.web.TCPSite, 'start', start)
    with socket.socket() as occupied:
        occupied.bind(('127.0.0.1', 0))
        occupied.listen()
        requested = occupied.getsockname()[1]
        host.config['port'] = requested
        worker = threading.Thread(target=host.run, daemon=True)
        worker.start()
        try:
            assert host.ready.wait(5) and host.error is None
            assert attempts[0] == requested
            assert host.config['port'] > requested
        finally:
            host.on_terminate()
            worker.join(timeout=5)


def test_listener_discovery_rejects_stale_records(host, monkeypatch):
    from types import SimpleNamespace

    host.listen_path.parent.mkdir(parents=True, exist_ok=True)
    (host.root / 'conf/config.json').write_text(json.dumps({
        'models': {'OlivOS_webUI': {'server': {'port': 23456}}},
    }), encoding='utf-8')
    record = {'host': '127.0.0.1', 'port': 23457, 'pid': 12345, 'created': 100.0}
    host.listen_path.write_text(json.dumps(record), encoding='utf-8')
    process = SimpleNamespace(create_time=lambda: 101.0, connections=lambda **kwargs: [])
    monkeypatch.setattr(serverAPI.psutil, 'Process', lambda pid: process)
    assert serverAPI.browser_url(host.root) == 'http://127.0.0.1:23456'
    process.create_time = lambda: 100.0
    assert serverAPI.browser_url(host.root) == 'http://127.0.0.1:23456'
    process.connections = lambda **kwargs: [SimpleNamespace(
        status=serverAPI.psutil.CONN_LISTEN, laddr=SimpleNamespace(port=23457))]
    assert serverAPI.browser_url(host.root) == 'http://127.0.0.1:23457'

    def dead(pid):
        raise serverAPI.psutil.NoSuchProcess(pid)
    monkeypatch.setattr(serverAPI.psutil, 'Process', dead)
    assert serverAPI.browser_url(host.root) == 'http://127.0.0.1:23456'
    host.listen_path.write_text('{', encoding='utf-8')
    assert serverAPI.browser_url(host.root) == 'http://127.0.0.1:23456'


def test_bind_errors_other_than_busy_do_not_advance(host, monkeypatch):
    from unittest.mock import AsyncMock
    import errno

    # 地址不可用属于配置错误，不能像端口被占用那样静默顺延。
    start = AsyncMock(side_effect=OSError(errno.EADDRNOTAVAIL, 'test address failure'))
    monkeypatch.setattr(serverAPI.web.TCPSite, 'start', start)
    host.run()
    assert host.error and start.call_count == 1
    assert not host.listen_path.exists()


@pytest.mark.skipif(os.name != 'nt', reason='Windows socket reset regression')
def test_webui_disconnects_do_not_break_the_listener(live_host):
    import struct
    import urllib.request

    host = live_host
    assert isinstance(host.loop, asyncio.SelectorEventLoop)
    errors = []
    host.loop.call_soon_threadsafe(host.loop.set_exception_handler, lambda loop, context: errors.append(context))
    for index in range(20):
        with socket.create_connection(('127.0.0.1', host.config['port']), timeout=3) as connection:
            key = base64.b64encode(os.urandom(16)).decode()
            request = (f"GET /ws/logs HTTP/1.1\r\nHost: 127.0.0.1:{host.config['port']}\r\n"
                       'Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\n'
                       f'Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Protocol: olivos, token.{host.test_token}\r\n\r\n')
            connection.sendall(request.encode())
            assert connection.recv(4096).startswith(b'HTTP/1.1 101')
            host.publish('logs', {'text': f'reset-{index}', 'level': 2})
            connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('HH', 1, 0))
        with urllib.request.urlopen(f"http://127.0.0.1:{host.config['port']}/api/health", timeout=3) as response:
            assert response.status == 200
    assert not errors, f'{len(errors)} event loop errors after connection resets'


@pytest.mark.parametrize('browser_login', [False, True])
def test_live_http_ws_auth_history_and_stdin(live_host, browser_login):
    host = live_host
    bot_hash = next(iter(host.accounts))
    send(host, {'action': 'virtual_terminal', 'event': 'init', 'hash': bot_hash})
    host.publish('logs', {'text': 'history', 'level': 2})

    async def scenario():
        url = f"http://127.0.0.1:{host.config['port']}"
        async with aiohttp.ClientSession() as client:
            async with client.get(url + '/api/health') as response:
                assert response.status == 200 and (await response.json())['status'] == 'OK'
            async with client.post(url + '/api/login', headers={'X-Auth-Token': host.test_token}) as response:
                assert response.status == 200
            host.publish('events', {'type': 'open_page', 'url': 'https://example.invalid/old'})
            async with client.post(url + '/api/login', headers={'X-Auth-Token': host.test_token}) as response:
                login_state = await response.json()
            token = login_state['browser_token'] if browser_login else host.test_token
            events = url + f"/ws/events?session={login_state['session']}&since={login_state['cursor']}"
            async with client.ws_connect(events, protocols=['olivos', 'token.' + token]) as ws:
                assert (await ws.receive_json(timeout=2))['items'] == []
                host.publish('events', {'type': 'plugins'})
                assert [item['type'] for item in (await ws.receive_json(timeout=2))['items']] == ['plugins']
            with pytest.raises(aiohttp.WSServerHandshakeError):
                await client.ws_connect(url + '/ws/logs')
            async with client.ws_connect(url + '/ws/logs', protocols=['olivos', 'token.' + token],
                                         origin='https://foreign.invalid') as ws:
                assert (await ws.receive_json(timeout=2))['type'] == 'history'
            async with client.ws_connect(url + '/ws/logs', protocols=['olivos', 'token.' + token]) as ws:
                first = await ws.receive_json(timeout=2)
                assert first['type'] == 'history' and first['items'][0]['text'] == 'history'
                host.publish('logs', {'text': 'live', 'level': 3})
                assert (await ws.receive_json(timeout=2))['items'][0]['text'] == 'live'
            endpoint = url + '/ws/terminal/virtual_terminal/' + bot_hash
            async with client.get(url + '/api/logs?level=2,3', headers={'X-Auth-Token': token}) as response:
                history = await response.json()
            host.publish('logs', {'text': 'ignored-debug', 'level': 0})
            host.publish('logs', {'text': 'new-info', 'level': 2})
            filtered = url + '/ws/logs?level=2,3&since=' + str(history['cursor'])
            async with client.ws_connect(filtered, protocols=['olivos', 'token.' + token]) as ws:
                assert [item['text'] for item in (await ws.receive_json(timeout=2))['items']] == ['new-info']
                for index in range(host.limit + 30):
                    host.publish('logs', {'text': f'ignored-{index}', 'level': 0})
                host.publish('logs', {'text': 'new-warning', 'level': 3})
                assert [item['text'] for item in (await ws.receive_json(timeout=2))['items']] == ['new-warning']
            async with client.ws_connect(endpoint, protocols=['olivos', 'token.' + token]) as ws:
                assert (await ws.receive_json(timeout=2))['type'] == 'history'
                send(host, {'action': 'virtual_terminal', 'event': 'log', 'hash': bot_hash,
                            'data': 'self input', 'name': '甲',
                            'user_conf': {'user_id': '88888888'}})
                item = (await ws.receive_json(timeout=2))['items'][0]
                assert item['text'] == 'self input' and item['user_id'] == '88888888'
                await ws.send_json({'data': 'hello'})
                for _ in range(50):
                    if not host.Proc_info.control_queue.empty():
                        break
                    await asyncio.sleep(.02)
                packet = host.Proc_info.control_queue.get_nowait()
                assert packet.key['data']['data'] == 'hello'
                await ws.send_str('not json')
                assert (await ws.receive_json(timeout=2))['type'] == 'error'
    asyncio.run(scenario())


@pytest.mark.parametrize('origin,status,message', [
    (None, 401, '未提供登录凭据'),
    ('https://public.example', 401, '未提供登录凭据'),
])
def test_live_websocket_authentication_diagnostics(live_host, monkeypatch, origin, status, message):
    records = []
    monkeypatch.setattr(live_host, 'log', lambda *args: records.append(args))

    async def scenario():
        url = f"http://127.0.0.1:{live_host.config['port']}/ws/logs"
        async with aiohttp.ClientSession() as client:
            headers = {'Origin': origin} if origin else {}
            async with client.get(url + '?session=ws-fixture-secret', headers=headers) as response:
                assert response.status == status and message in (await response.json())['error']
            entry = json.loads(records[-1][1].removeprefix('WebUI HTTP '))
            assert entry['status'] == status and message in entry['error'] and records[-1][0] == 3
            rejected_count = len(records)
            protocols = ['olivos', 'token.' + live_host.test_token]
            async with client.ws_connect(url, protocols=protocols, origin=origin) as ws:
                await ws.receive_json(timeout=2)
                assert len(records) == rejected_count

    asyncio.run(scenario())
    assert live_host.test_token not in repr(records) and 'ws-fixture-secret' not in repr(records)


def test_account_update_reconciles_terminal_models(host):
    import copy

    bot_hash = next(iter(host.accounts))
    bot = copy.deepcopy(host.accounts[bot_hash])
    bot.platform.update(sdk='onebot', model='napcat_show')
    send(host, {'action': 'account_update', 'data': {bot_hash: bot}})
    assert not host.terminals
    old_platform = bot.platform.copy()
    send(host, {'action': 'napcat', 'event': 'init', 'hash': bot_hash, 'account_platform': old_platform})
    assert ('napcat', bot_hash) in host.terminals
    bot.platform['model'] = 'napcat_default'
    send(host, {'action': 'account_update', 'data': {bot_hash: bot}})
    assert not host.terminals
    send(host, {'action': 'napcat', 'event': 'init', 'hash': bot_hash, 'account_platform': old_platform})
    assert not host.terminals
    send(host, {'action': 'napcat', 'event': 'log', 'hash': bot_hash, 'data': 'late log'})
    assert not host.terminals
    bot.platform.update(sdk='terminal_link', model='default')
    send(host, {'action': 'account_update', 'data': {bot_hash: bot}})
    assert not host.terminals
    send(host, {'action': 'virtual_terminal', 'event': 'init', 'hash': bot_hash,
                'account_platform': bot.platform.copy()})
    assert ('virtual_terminal', bot_hash) in host.terminals
    bot.enable = False
    send(host, {'action': 'account_update', 'data': {bot_hash: bot}})
    assert not host.terminals


def test_close_sockets_runs_concurrently_with_timeout(host):
    import asyncio

    closed = []

    class HangingSocket:
        async def close(self, *, code=1000, message=b''):
            await asyncio.sleep(5)

    class FastSocket:
        async def close(self, *, code=1000, message=b''):
            closed.append((code, message))

    started = time.monotonic()
    asyncio.run(host._close_sockets([HangingSocket(), FastSocket()], code=1008, message=b'bye', timeout=0.05))
    assert time.monotonic() - started < 1.0
    assert closed == [(1008, b'bye')]


def test_submit_accounts_unblocks_immediately_on_terminate(host):
    outcome = {}

    def submit():
        outcome['result'] = host.submit_accounts({'account': [], 'revision': 'fixture'})

    worker = threading.Thread(target=submit, daemon=True)
    worker.start()
    deadline = time.monotonic() + 2
    while not host.pending and time.monotonic() < deadline:
        time.sleep(0.01)
    assert host.pending
    started = time.monotonic()
    host.on_terminate()
    worker.join(timeout=2)
    assert not worker.is_alive()
    assert time.monotonic() - started < 1.0
    assert outcome['result'][1] == 503
    # 停机后再调用也必须立即拒绝，不再等待 15 秒。
    started = time.monotonic()
    assert host.submit_accounts({'account': [], 'revision': 'fixture'})[1] == 503
    assert time.monotonic() - started < 1.0
