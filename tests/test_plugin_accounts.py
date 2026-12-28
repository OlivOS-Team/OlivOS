# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   tests/test_plugin_accounts.py
@Author    :   Desom-fu
@Contact   :   desom233@outlook.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   插件分账号启用核心过滤、热重载与 WebUI 接口回归测试
'''

import hashlib
import json
import os
import queue
import secrets
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import OlivOS
from OlivOS.webUI import pageAPI
from webui_test_support import make_host

REPO_ROOT = Path(__file__).resolve().parents[1]
WEBUI_STATIC = REPO_ROOT / 'OlivOS/webUI/static'


def make_bot(account_id, enable=True, sdk='terminal_link', platform='terminal', model='default'):
    bot = OlivOS.API.bot_info_T(
        id=account_id,
        password=secrets.token_urlsafe(12),
        server_auto=True,
        server_type='websocket',
        host='NONEED',
        port=0,
        access_token=secrets.token_urlsafe(12),
        platform_sdk=sdk,
        platform_platform=platform,
        platform_model=model,
    )
    bot.enable = enable
    return bot


def make_loader(bots):
    loader = OlivOS.pluginAPI.shallow(
        control_queue=queue.Queue(),
        rx_queue=queue.Queue(),
        bot_info_dict={bot.hash: bot for bot in bots},
    )
    loader.log = Mock()
    return loader


def register_plugin(loader, name, *, group_message=None, menu=None, support=None, priority=30000):
    events = {}
    if group_message is not None:
        events['group_message'] = group_message
    if menu is not None:
        events['menu'] = menu
    loader.plugin_models_call_list.append(name)
    loader.plugin_models_dict[name] = {
        'name': name,
        'namespace': name,
        'support': support or [{'sdk': 'all', 'platform': 'all', 'model': 'all'}],
        'message_mode': 'olivos_string',
        'priority': priority,
        'version': '1',
        'svn': 1,
        'author': 'N/A',
        'info': 'N/A',
        'folder_path': '',
        'menu_config': None,
        'model': SimpleNamespace(main=SimpleNamespace(Event=SimpleNamespace(**events))),
    }


def message_event_for(bot):
    packet = OlivOS.API.Control.packet('send', {'data': {'data': 'hello', 'user_conf': {
        'user_id': '42', 'target_id': '7', 'user_name': 'tester', 'flag_group': True}}})
    return OlivOS.virtualTerminalSDK.event(packet, bot)


def menu_packet_for(namespace, event_name='open_settings'):
    return OlivOS.API.Control.packet('send', {'data': {
        'action': 'plugin_menu',
        'namespace': namespace,
        'event': event_name,
    }})


@pytest.fixture
def webui_host(tmp_path):
    bot_enabled = make_bot(10001, enable=True)
    bot_disabled = make_bot(10002, enable=False)
    service = make_host(
        root_path=tmp_path,
        rx_queue=queue.Queue(),
        control_queue=queue.Queue(),
        bot_info_dict={bot_enabled.hash: bot_enabled, bot_disabled.hash: bot_disabled},
    )
    service.account_path.parent.mkdir(parents=True, exist_ok=True)
    OlivOS.accountAPI.Account.save(str(service.account_path), service, service.accounts)
    yield service, bot_enabled, bot_disabled
    service.on_terminate()


@pytest.fixture
def webui_client(webui_host):
    service, _, _ = webui_host
    client = service.app.test_client()
    client.environ_base['HTTP_X_AUTH_TOKEN'] = service.test_token
    return client


def write_plugin_accounts(host, content):
    path = host.root / pageAPI.PLUGIN_ACCOUNTS_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content if isinstance(content, str) else json.dumps(content), encoding='utf-8')
    return path


def test_default_all_accounts_enabled():
    bot_a, bot_b = make_bot(10001), make_bot(10002)
    loader = make_loader([bot_a, bot_b])
    received = []
    register_plugin(
        loader, 'alpha',
        group_message=lambda plugin_event, Proc: received.append(plugin_event.bot_info.hash),
    )
    loader.run_plugin(message_event_for(bot_a))
    loader.run_plugin(message_event_for(bot_b))
    assert received == [bot_a.hash, bot_b.hash]


def test_disabled_accounts_filters_only_configured_plugin_and_account():
    bot_a, bot_b = make_bot(10001), make_bot(10002)
    loader = make_loader([bot_a, bot_b])
    seen = []
    register_plugin(
        loader, 'alpha',
        group_message=lambda plugin_event, Proc: seen.append(('alpha', plugin_event.bot_info.hash)),
    )
    register_plugin(
        loader, 'beta',
        group_message=lambda plugin_event, Proc: seen.append(('beta', plugin_event.bot_info.hash)),
    )
    loader.apply_plugin_accounts({'alpha': [bot_a.hash]})

    loader.run_plugin(message_event_for(bot_a))
    loader.run_plugin(message_event_for(bot_b))

    assert seen == [
        ('beta', bot_a.hash),
        ('alpha', bot_b.hash),
        ('beta', bot_b.hash),
    ]


def test_new_account_enabled_by_default_under_blacklist_model():
    bot_a, bot_b = make_bot(10001), make_bot(10002)
    loader = make_loader([bot_a, bot_b])
    seen = []
    register_plugin(
        loader, 'alpha',
        group_message=lambda plugin_event, Proc: seen.append(plugin_event.bot_info.hash),
    )
    loader.apply_plugin_accounts({'alpha': [bot_a.hash]})

    bot_new = make_bot(10003)
    loader.Proc_data['bot_info_dict'][bot_new.hash] = bot_new
    loader.run_plugin(message_event_for(bot_new))
    assert seen == [bot_new.hash]


def test_all_accounts_disabled_keeps_plugin_loaded_and_runs_init(tmp_path, monkeypatch):
    bot_a, bot_b = make_bot(10001), make_bot(10002)
    loader = make_loader([bot_a, bot_b])
    loader.database = SimpleNamespace(_init_namespace=lambda namespace: None)
    app_dir, tmp_dir = tmp_path / 'plugin/app', tmp_path / 'plugin/tmp'
    plugin_dir = app_dir / 'ScopedAllOff'
    plugin_dir.mkdir(parents=True)
    (plugin_dir / 'app.json').write_text(json.dumps({
        'name': 'ScopedAllOff',
        'namespace': 'ScopedAllOff',
        'priority': 20000,
        'compatible_svn': OlivOS.infoAPI.OlivOS_SVN_Compatible,
        'support': [{'sdk': 'all', 'platform': 'all', 'model': 'all'}],
    }), encoding='utf-8')
    (plugin_dir / '__init__.py').write_text('from . import main\n', encoding='utf-8')
    (plugin_dir / 'main.py').write_text(
        'calls = []\n'
        'class Event:\n'
        '    def init(plugin_event, Proc):\n'
        '        calls.append("init")\n'
        '    def init_after(plugin_event, Proc):\n'
        '        calls.append("init_after")\n'
        '    def group_message(plugin_event, Proc):\n'
        '        calls.append(("msg", plugin_event.bot_info.hash))\n',
        encoding='utf-8',
    )
    conf_dir = tmp_path / 'conf'
    conf_dir.mkdir(exist_ok=True)
    accounts_file = conf_dir / 'plugin_accounts.json'
    accounts_file.write_text(json.dumps({
        'version': 1,
        'plugins': {'ScopedAllOff': {'disabled_accounts': [bot_a.hash, bot_b.hash]}},
    }), encoding='utf-8')
    monkeypatch.setattr(OlivOS.pluginAPI, 'plugin_path', str(app_dir) + '/')
    monkeypatch.setattr(OlivOS.pluginAPI, 'plugin_path_tmp', str(tmp_dir) + '/')
    monkeypatch.setattr(OlivOS.pluginAPI, 'plugin_accounts_path', str(accounts_file))
    monkeypatch.syspath_prepend(str(app_dir))
    try:
        loader.load_plugin_list()
        loader.run_plugin_func(None, 'init_after')
        assert 'ScopedAllOff' in loader.plugin_models_dict
        loader.run_plugin(message_event_for(bot_a))
        loader.run_plugin(message_event_for(bot_b))
        assert sys.modules['ScopedAllOff'].main.calls == ['init', 'init_after']
    finally:
        for module_name in list(sys.modules):
            if module_name == 'ScopedAllOff' or module_name.startswith('ScopedAllOff.'):
                sys.modules.pop(module_name, None)


def test_filtered_plugin_does_not_participate_in_blocking():
    bot_a, bot_b = make_bot(10001), make_bot(10002)
    loader = make_loader([bot_a, bot_b])
    first_calls = []
    second_calls = []

    def first_cb(plugin_event, Proc):
        first_calls.append(plugin_event.bot_info.hash)
        plugin_event.set_block()

    register_plugin(loader, 'first', group_message=first_cb, priority=100)
    register_plugin(
        loader, 'second',
        group_message=lambda plugin_event, Proc: second_calls.append(plugin_event.bot_info.hash),
        priority=200,
    )
    loader.apply_plugin_accounts({'first': [bot_a.hash]})

    loader.run_plugin(message_event_for(bot_a))
    loader.run_plugin(message_event_for(bot_b))

    assert first_calls == [bot_b.hash]
    assert second_calls == [bot_a.hash]


def test_menu_events_are_unaffected_by_disabled_accounts():
    bot_a = make_bot(10001)
    menu_bot_hash = OlivOS.API.getBotHash(
        bot_id=None,
        platform_sdk='all',
        platform_platform='all',
        platform_model='all',
    )
    loader = make_loader([bot_a])
    menu_calls = []
    msg_calls = []
    register_plugin(
        loader, 'alpha',
        group_message=lambda plugin_event, Proc: msg_calls.append(plugin_event.bot_info.hash),
        menu=lambda plugin_event, Proc: menu_calls.append(plugin_event.data.event),
    )
    # 必须连同 menu 事件计算出的全通配 bot_hash 一起放入黑名单，
    # 以确保确实命中 is_menu_event 放行守卫而不是靠 hash 不匹配巧合通过。
    loader.apply_plugin_accounts({'alpha': [bot_a.hash, menu_bot_hash]})

    loader.run_plugin(message_event_for(bot_a))
    loader.run_plugin(menu_packet_for('alpha', 'open_panel'))

    assert msg_calls == []
    assert menu_calls == ['open_panel']


def test_plugin_accounts_reload_packet_takes_effect_on_next_event(tmp_path, monkeypatch):
    bot_a, bot_b = make_bot(10001), make_bot(10002)
    loader = make_loader([bot_a, bot_b])
    seen = []
    register_plugin(
        loader, 'alpha',
        group_message=lambda plugin_event, Proc: seen.append(plugin_event.bot_info.hash),
    )
    path = tmp_path / 'plugin_accounts.json'
    monkeypatch.setattr(OlivOS.pluginAPI, 'plugin_accounts_path', str(path))

    # 初始无配置，两账号均收到事件。
    loader.run_plugin(message_event_for(bot_a))
    assert seen == [bot_a.hash]
    seen.clear()

    # 写入禁用 bot_a 并发送热重载控制包，下一事件立即被过滤。
    path.write_text(json.dumps({
        'version': 1,
        'plugins': {'alpha': {'disabled_accounts': [bot_a.hash]}},
    }), encoding='utf-8')
    loader.on_control_rx(OlivOS.API.Control.packet('send', {
        'data': {'action': 'plugin_accounts_reload'},
    }))
    loader.run_plugin(message_event_for(bot_a))
    loader.run_plugin(message_event_for(bot_b))
    assert seen == [bot_b.hash]
    seen.clear()

    # 清空配置并再次热重载，bot_a 立即恢复接收。
    path.write_text(json.dumps({'version': 1, 'plugins': {}}), encoding='utf-8')
    loader.on_control_rx(OlivOS.API.Control.packet('send', {
        'data': {'action': 'plugin_accounts_reload'},
    }))
    loader.run_plugin(message_event_for(bot_a))
    assert seen == [bot_a.hash]


def test_plugin_accounts_reload_corrupted_file_clears_blacklist_with_warn(tmp_path, monkeypatch):
    bot_a = make_bot(10001)
    loader = make_loader([bot_a])
    seen = []
    register_plugin(
        loader, 'alpha',
        group_message=lambda plugin_event, Proc: seen.append(plugin_event.bot_info.hash),
    )
    path = tmp_path / 'plugin_accounts.json'
    monkeypatch.setattr(OlivOS.pluginAPI, 'plugin_accounts_path', str(path))

    path.write_text(json.dumps({
        'version': 1,
        'plugins': {'alpha': {'disabled_accounts': [bot_a.hash]}},
    }), encoding='utf-8')
    loader.on_control_rx(OlivOS.API.Control.packet('send', {
        'data': {'action': 'plugin_accounts_reload'},
    }))
    loader.run_plugin(message_event_for(bot_a))
    assert seen == []

    # 文件变损坏后触发热重载：内存黑名单应回退为空并记录 WARN，下一事件恢复派发。
    loader.log.reset_mock()
    path.write_text('{corrupted json', encoding='utf-8')
    loader.on_control_rx(OlivOS.API.Control.packet('send', {
        'data': {'action': 'plugin_accounts_reload'},
    }))
    assert loader.plugin_disabled_accounts == {}
    assert any(call.args[0] == 3 for call in loader.log.call_args_list)
    loader.run_plugin(message_event_for(bot_a))
    assert seen == [bot_a.hash]


@pytest.mark.parametrize('raw_text', [
    '{not json',
    '[]',
    json.dumps({'version': 1, 'plugins': []}),
    json.dumps({'version': 1, 'plugins': None}),
])
def test_corrupted_plugin_accounts_file_fails_open_with_warn(tmp_path, raw_text):
    path = tmp_path / 'plugin_accounts.json'
    path.write_text(raw_text, encoding='utf-8')
    warn_log = Mock()
    result = OlivOS.pluginAPI.load_plugin_accounts(str(path), log_func=warn_log)
    assert result == {}
    assert any(call.args[0] == 3 for call in warn_log.call_args_list)


@pytest.mark.parametrize('bad_entry', [
    'not-a-dict',
    {'disabled_accounts': 'not-a-list'},
    {'disabled_accounts': [123]},
    {'disabled_accounts': ['']},
    {'disabled_accounts': [True]},
])
def test_invalid_plugin_accounts_entry_is_ignored_with_warn(tmp_path, bad_entry):
    bot = make_bot(10001)
    path = tmp_path / 'plugin_accounts.json'
    path.write_text(json.dumps({
        'version': 1,
        'plugins': {
            'broken': bad_entry,
            'valid': {'disabled_accounts': [bot.hash]},
            'empty': {'disabled_accounts': []},
        },
    }), encoding='utf-8')
    warn_log = Mock()
    result = OlivOS.pluginAPI.load_plugin_accounts(str(path), log_func=warn_log)
    assert result == {'valid': {bot.hash}}
    assert any(call.args[0] == 3 for call in warn_log.call_args_list)


def test_missing_plugin_accounts_file_is_silent(tmp_path):
    warn_log = Mock()
    result = OlivOS.pluginAPI.load_plugin_accounts(str(tmp_path / 'missing.json'), log_func=warn_log)
    assert result == {}
    warn_log.assert_not_called()


def test_plugin_accounts_revision_uses_canonical_sort_keys_sha256(tmp_path):
    doc_a = {'plugins': {'demo': {'disabled_accounts': ['a' * 32]}}, 'version': 1}
    doc_b = {'version': 1, 'plugins': {'demo': {'disabled_accounts': ['a' * 32]}}}
    expected = hashlib.sha256(json.dumps(doc_a, sort_keys=True).encode('utf-8')).hexdigest()
    assert OlivOS.pluginAPI.plugin_accounts_revision(doc_a) == expected
    assert OlivOS.pluginAPI.plugin_accounts_revision(doc_b) == expected
    assert OlivOS.pluginAPI.plugin_accounts_revision({'version': 1, 'plugins': {}}) != expected

    path = tmp_path / 'plugin_accounts.json'
    path.write_text(json.dumps(doc_a), encoding='utf-8')
    assert OlivOS.pluginAPI.plugin_accounts_revision(path=str(path)) == expected


def test_plugin_accounts_revision_normalizes_missing_default_fields(webui_client, webui_host):
    host, _, _ = webui_host
    path = write_plugin_accounts(host, {})
    raw_doc = {}
    empty_expected = OlivOS.pluginAPI.plugin_accounts_revision({'version': 1, 'plugins': {}})
    assert OlivOS.pluginAPI.plugin_accounts_revision(raw_doc) == empty_expected
    assert raw_doc == {}
    assert OlivOS.pluginAPI.plugin_accounts_revision(path=str(path)) == empty_expected
    assert webui_client.get('/api/plugins/accounts').json['revision'] == empty_expected


def test_webui_get_plugin_accounts_returns_plugins_all_accounts_and_nicknames(webui_client, webui_host):
    host, bot_enabled, bot_disabled = webui_host
    host._account_nicknames[bot_enabled.hash] = ('小芙', 1.0)
    write_plugin_accounts(host, {
        'version': 1,
        'plugins': {'demo': {'disabled_accounts': [bot_enabled.hash]}},
    })

    response = webui_client.get('/api/plugins/accounts')
    assert response.status_code == 200
    payload = response.json
    expected_doc = json.loads((host.root / pageAPI.PLUGIN_ACCOUNTS_PATH).read_text(encoding='utf-8'))
    assert payload['revision'] == pageAPI.plugin_accounts_revision(expected_doc)
    assert payload['accounts_error'] is None
    assert payload['plugins'] == {'demo': {'disabled_accounts': [bot_enabled.hash]}}
    by_hash = {item['hash']: item for item in payload['accounts']}
    assert set(by_hash) == {bot_enabled.hash, bot_disabled.hash}
    assert by_hash[bot_enabled.hash] == {
        'hash': bot_enabled.hash,
        'id': '10001',
        'platform': 'terminal',
        'sdk': 'terminal_link',
        'model': 'default',
        'enable': True,
        'nickname': '小芙',
    }
    assert by_hash[bot_disabled.hash]['enable'] is False
    assert by_hash[bot_disabled.hash]['nickname'] is None


def test_webui_put_plugin_accounts_writes_file_dedups_prunes_and_reloads(webui_client, webui_host):
    host, bot_enabled, bot_disabled = webui_host
    unknown_64 = 'f' * 64
    path = write_plugin_accounts(host, {
        'version': 1,
        'plugins': {
            'keep_me': {'disabled_accounts': [bot_disabled.hash]},
            'clear_me': {'disabled_accounts': [bot_enabled.hash]},
        },
    })
    revision = webui_client.get('/api/plugins/accounts').json['revision']
    response = webui_client.put('/api/plugins/accounts', json={
        'revision': revision,
        'plugins': {
            'demo': {'disabled_accounts': [bot_enabled.hash, bot_enabled.hash, unknown_64]},
            'clear_me': {'disabled_accounts': []},
        },
    })
    assert response.status_code == 200
    assert response.json['ok'] is True
    document = json.loads(path.read_text(encoding='utf-8'))
    assert document == {
        'version': 1,
        'plugins': {
            'keep_me': {'disabled_accounts': [bot_disabled.hash]},
            'demo': {'disabled_accounts': [bot_enabled.hash, unknown_64]},
        },
    }
    assert response.json['revision'] == pageAPI.plugin_accounts_revision(document)
    assert path.with_name(path.name + '.webui-backup').exists()

    packet = host.Proc_info.control_queue.get_nowait()
    assert packet.action == 'send'
    assert packet.key['target'] == {'type': 'plugin', 'fliter': 'control_only'}
    assert packet.key['data'] == {'action': 'plugin_accounts_reload'}
    assert host.Proc_info.control_queue.empty()


def test_webui_put_plugin_accounts_with_reload_sends_restart_send(webui_client, webui_host):
    host, bot_enabled, _ = webui_host
    revision = webui_client.get('/api/plugins/accounts').json['revision']
    response = webui_client.put('/api/plugins/accounts', json={
        'revision': revision,
        'plugins': {'demo': {'disabled_accounts': [bot_enabled.hash]}},
        'reload': True,
    })
    assert response.status_code == 200
    assert response.json['ok'] is True
    assert response.json['reload'] is True
    assert isinstance(response.json['started_at'], float)

    first = host.Proc_info.control_queue.get_nowait()
    second = host.Proc_info.control_queue.get_nowait()
    assert first.action == 'send'
    assert first.key['data'] == {'action': 'plugin_accounts_reload'}
    assert second.action == 'restart_send'
    assert second.key['type'] == 'plugin'
    assert second.key['started_at'] == response.json['started_at']


def test_webui_put_plugin_accounts_rejects_stale_revision(webui_client, webui_host):
    host, bot_enabled, bot_disabled = webui_host
    write_plugin_accounts(host, {'version': 1, 'plugins': {}})
    stale_revision = webui_client.get('/api/plugins/accounts').json['revision']
    write_plugin_accounts(host, {
        'version': 1,
        'plugins': {'demo': {'disabled_accounts': [bot_enabled.hash]}},
    })
    response = webui_client.put('/api/plugins/accounts', json={
        'revision': stale_revision,
        'plugins': {'demo': {'disabled_accounts': [bot_disabled.hash]}},
    })
    assert response.status_code == 409
    document = json.loads((host.root / pageAPI.PLUGIN_ACCOUNTS_PATH).read_text(encoding='utf-8'))
    assert document['plugins']['demo']['disabled_accounts'] == [bot_enabled.hash]
    assert host.Proc_info.control_queue.empty()


def test_webui_plugin_accounts_corrupted_file_blocks_edits(webui_client, webui_host):
    host, bot_enabled, _ = webui_host
    path = write_plugin_accounts(host, '{not json')
    result = webui_client.get('/api/plugins/accounts').json
    assert result['revision'] is None
    assert result['plugins'] == {}
    assert result['accounts_error']

    response = webui_client.put('/api/plugins/accounts', json={
        'revision': 'anything',
        'plugins': {'demo': {'disabled_accounts': [bot_enabled.hash]}},
    })
    assert response.status_code == 409
    assert path.read_text(encoding='utf-8') == '{not json'
    assert host.Proc_info.control_queue.empty()


@pytest.mark.parametrize('body', [
    {'plugins': {'demo': {'disabled_accounts': []}}},
    {'revision': 'stale'},
    {'revision': 'stale', 'plugins': {}},
    {'revision': 'stale', 'plugins': {'': {'disabled_accounts': []}}},
    {'revision': 'stale', 'plugins': {'demo': []}},
    {'revision': 'stale', 'plugins': {'demo': {'disabled_accounts': 'abc'}}},
    {'revision': 'stale', 'plugins': {'demo': {'disabled_accounts': [123]}}},
    {'revision': 'stale', 'plugins': {'demo': {'disabled_accounts': ['not-hex']}}},
    {'revision': 'stale', 'plugins': {'demo': {'disabled_accounts': ['a' * 31]}}},
    {'revision': 'stale', 'plugins': {'demo': {'disabled_accounts': ['a' * 33]}}},
    {'revision': 'stale', 'plugins': {'demo': {'disabled_accounts': ['a' * 65]}}},
    {'revision': 'stale', 'plugins': {'demo': {'disabled_accounts': ['A' * 32]}}},
    {'revision': 'stale', 'plugins': {'demo': {'disabled_accounts': []}}, 'reload': 'yes'},
])
def test_webui_put_plugin_accounts_rejects_invalid_body(webui_client, body):
    assert webui_client.put('/api/plugins/accounts', json=body).status_code == 400


def test_webui_put_plugin_accounts_disk_failure_returns_500_without_control_packet(
    webui_client, webui_host, monkeypatch
):
    host, bot_enabled, _ = webui_host
    revision = webui_client.get('/api/plugins/accounts').json['revision']

    def fail_save(_host, _document):
        raise OSError('disk full')

    monkeypatch.setattr(pageAPI, 'save_plugin_accounts_document', fail_save)
    response = webui_client.put('/api/plugins/accounts', json={
        'revision': revision,
        'plugins': {'demo': {'disabled_accounts': [bot_enabled.hash]}},
    })
    assert response.status_code == 500
    assert not (host.root / pageAPI.PLUGIN_ACCOUNTS_PATH).exists()
    assert host.Proc_info.control_queue.empty()


def test_webui_plugin_accounts_errors_follow_request_language(webui_client):
    en = webui_client.put(
        '/api/plugins/accounts',
        json={'revision': 'rev', 'plugins': {'demo': {'disabled_accounts': ['bad']}}},
        headers={'X-OlivOS-Language': 'en-US'},
    )
    assert en.status_code == 400
    assert 'Invalid account hash' in en.json['error']

    zh = webui_client.put(
        '/api/plugins/accounts',
        json={'revision': 'rev', 'plugins': {'demo': {'disabled_accounts': ['bad']}}},
        headers={'X-OlivOS-Language': 'zh-CN'},
    )
    assert zh.status_code == 400
    assert '账号 hash 无效' in zh.json['error']


def test_webui_plugin_accounts_requires_authentication(webui_host):
    service, bot_enabled, _ = webui_host
    anonymous = service.app.test_client()
    assert anonymous.get('/api/plugins/accounts').status_code == 401
    assert anonymous.put('/api/plugins/accounts', json={
        'revision': 'anything',
        'plugins': {'demo': {'disabled_accounts': [bot_enabled.hash]}},
    }).status_code == 401


@pytest.mark.parametrize('document', [
    {'version': 1, 'plugins': None},
    {'version': 1, 'plugins': {'demo': {'disabled_accounts': ['INVALID_OR_UPPERCASE_HASH']}}},
    {'version': 1, 'plugins': {'demo': {'disabled_accounts': ['A' * 32]}}},
    {'version': 1, 'plugins': {'demo': {'disabled_accounts': [123, 'a' * 32]}}},
    {'version': 1, 'plugins': {'demo': 'not-a-dict'}},
    {'version': 1, 'plugins': {'': {'disabled_accounts': ['a' * 32]}}},
    {'version': 1, 'plugins': {'demo': {'disabled_accounts': 'not-a-list'}}},
])
def test_webui_plugin_accounts_rejects_invalid_entries_on_disk(webui_client, webui_host, document):
    host, bot_enabled, _ = webui_host
    raw = json.dumps(document)
    path = write_plugin_accounts(host, raw)

    get_resp = webui_client.get('/api/plugins/accounts')
    assert get_resp.status_code == 200
    assert get_resp.json['revision'] is None
    assert get_resp.json['plugins'] == {}
    assert get_resp.json['accounts_error']

    put_resp = webui_client.put('/api/plugins/accounts', json={
        'revision': 'anything',
        'plugins': {'demo': {'disabled_accounts': [bot_enabled.hash]}},
    })
    assert put_resp.status_code == 409
    assert path.read_text(encoding='utf-8') == raw
    assert host.Proc_info.control_queue.empty()


@pytest.mark.parametrize('bus_mode', ['none', 'full'])
def test_webui_put_plugin_accounts_control_bus_failure_returns_503_json(webui_client, webui_host, bus_mode):
    host, bot_enabled, _ = webui_host
    host.log = Mock()
    revision = webui_client.get('/api/plugins/accounts').json['revision']
    if bus_mode == 'none':
        host.Proc_info.control_queue = None
    else:
        full_queue = queue.Queue(maxsize=1)
        full_queue.put_nowait('occupied')
        host.Proc_info.control_queue = full_queue

    response = webui_client.put('/api/plugins/accounts', json={
        'revision': revision,
        'plugins': {'demo': {'disabled_accounts': [bot_enabled.hash]}},
    })
    assert response.status_code == 503
    assert response.is_json
    saved_doc = json.loads((host.root / pageAPI.PLUGIN_ACCOUNTS_PATH).read_text(encoding='utf-8'))
    assert saved_doc['plugins']['demo']['disabled_accounts'] == [bot_enabled.hash]
    assert response.json['saved'] is True
    assert response.json['reload_sent'] is False
    assert response.json['revision'] == pageAPI.plugin_accounts_revision(saved_doc)
    assert response.json['error']
    assert any(call.args[0] == 3 for call in host.log.call_args_list)


def test_webui_put_plugin_accounts_reload_queue_full_returns_503_with_new_revision(webui_client, webui_host):
    host, bot_enabled, _ = webui_host
    host.log = Mock()
    revision = webui_client.get('/api/plugins/accounts').json['revision']
    # 容量为 1：首条 plugin_accounts_reload 成功入队，第二条 restart_send 触发 queue.Full。
    host.Proc_info.control_queue = queue.Queue(maxsize=1)

    response = webui_client.put('/api/plugins/accounts', json={
        'revision': revision,
        'plugins': {'demo': {'disabled_accounts': [bot_enabled.hash]}},
        'reload': True,
    })
    assert response.status_code == 503
    assert response.is_json
    saved_doc = json.loads((host.root / pageAPI.PLUGIN_ACCOUNTS_PATH).read_text(encoding='utf-8'))
    assert response.json['saved'] is True
    assert response.json['reload_sent'] is False
    assert response.json['revision'] == pageAPI.plugin_accounts_revision(saved_doc)
    assert response.json['error']
    packet = host.Proc_info.control_queue.get_nowait()
    assert packet.action == 'send'
    assert packet.key['data'] == {'action': 'plugin_accounts_reload'}
    assert any(call.args[0] == 3 for call in host.log.call_args_list)


_FRONTEND_HARNESS = r"""
const fs = require('fs');
const vm = require('vm');
const i18nCode = fs.readFileSync(process.env.WEBUI_I18N_JS, 'utf8');
const appCode = fs.readFileSync(process.env.WEBUI_APP_JS, 'utf8');

function createHarness() {
  const elements = new Map();
  function makeNode(tag = 'div', id = '') {
    const attrs = new Map();
    const listeners = new Map();
    const node = {
      tagName: tag.toUpperCase(),
      id,
      hidden: false,
      disabled: false,
      open: false,
      checked: false,
      value: '',
      textContent: '',
      className: '',
      scrollTop: 0,
      scrollLeft: 0,
      children: [],
      dataset: {},
      style: { setProperty() {}, removeProperty() {} },
      classList: {
        _s: new Set(),
        add(...items) { items.forEach((x) => this._s.add(x)); },
        remove(...items) { items.forEach((x) => this._s.delete(x)); },
        toggle(x, force) {
          if (force === undefined) {
            if (this._s.has(x)) { this._s.delete(x); return false; }
            this._s.add(x); return true;
          }
          if (force) this._s.add(x); else this._s.delete(x);
          return force;
        },
        contains(x) { return this._s.has(x); },
      },
      get childElementCount() { return this.children.length; },
      get firstElementChild() { return this.children[0] || null; },
      get lastElementChild() { return this.children[this.children.length - 1] || null; },
      append(...items) {
        for (const item of items) {
          if (item && typeof item === 'object') {
            item.parentNode = item.parentElement = this;
            this.children.push(item);
          }
        }
      },
      prepend(...items) {
        for (const item of items.reverse()) {
          if (item && typeof item === 'object') {
            item.parentNode = item.parentElement = this;
            this.children.unshift(item);
          }
        }
      },
      replaceChildren(...items) { this.children = []; this.append(...items); },
      replaceWith() {},
      insertBefore(item) { this.append(item); return item; },
      remove() {
        if (this.parentNode) {
          this.parentNode.children = this.parentNode.children.filter((c) => c !== this);
        }
      },
      setAttribute(key, value) {
        attrs.set(key, String(value));
        if (key === 'class') this.className = String(value);
      },
      getAttribute(key) { return attrs.get(key) ?? null; },
      removeAttribute(key) { attrs.delete(key); },
      addEventListener(type, fn) {
        if (!listeners.has(type)) listeners.set(type, []);
        listeners.get(type).push(fn);
      },
      removeEventListener() {},
      dispatchEvent(ev) {
        for (const fn of (listeners.get(ev.type) || [])) fn(ev);
      },
      click() {
        this.dispatchEvent({ type: 'click', target: this, preventDefault() {}, stopPropagation() {} });
      },
      showModal() { this.open = true; },
      close() { this.open = false; },
      reset() {},
      focus() { doc.activeElement = this; },
      contains(other) {
        let cur = other;
        while (cur) { if (cur === this) return true; cur = cur.parentNode; }
        return false;
      },
      closest(sel) {
        let cur = this;
        while (cur) {
          if (sel === '[data-account-hash]' && cur.dataset && cur.dataset.accountHash) return cur;
          if (sel === '[data-plugin-namespace]' && cur.dataset && cur.dataset.pluginNamespace) return cur;
          cur = cur.parentNode;
        }
        return null;
      },
      querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
      querySelectorAll(sel) {
        const out = [];
        const walk = (n) => {
          for (const c of n.children || []) {
            if (sel.startsWith('.') && (c.className || '').split(/\s+/).includes(sel.slice(1))) out.push(c);
            else if (sel === 'input' && c.tagName === 'INPUT') out.push(c);
            else if (sel === 'button[type=submit]' && c.tagName === 'BUTTON') out.push(c);
            walk(c);
          }
        };
        walk(this);
        return out;
      },
      getBoundingClientRect() { return { left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0 }; },
    };
    return node;
  }
  function getEl(id) {
    if (!elements.has(id)) elements.set(id, makeNode('div', id));
    return elements.get(id);
  }
  const doc = {
    documentElement: makeNode('html'),
    body: makeNode('body'),
    activeElement: null,
    visibilityState: 'visible',
    getElementById: getEl,
    createElement: (tag) => makeNode(tag),
    createElementNS: (_, tag) => makeNode(tag),
    querySelector: () => makeNode('div'),
    querySelectorAll: (sel) => (
      sel === 'dialog' ? [...elements.values()].filter((e) => e.id.endsWith('-dialog')) : []
    ),
    addEventListener() {},
    removeEventListener() {},
  };
  let fetchHandler = async () => ({ ok: true, status: 200, json: async () => ({}) });
  const ctx = vm.createContext({
    window: null,
    document: doc,
    navigator: { language: 'zh-CN', languages: ['zh-CN'] },
    location: {
      hash: '', pathname: '/', search: '', host: '127.0.0.1', protocol: 'http:', origin: 'http://127.0.0.1',
    },
    history: { replaceState() {}, state: null },
    localStorage: {
      _m: new Map(),
      getItem(k) { return this._m.get(k) ?? null; },
      setItem(k, v) { this._m.set(k, String(v)); },
      removeItem(k) { this._m.delete(k); },
    },
    matchMedia: () => ({ matches: false, addEventListener() {} }),
    CSS: { supports: () => true },
    fetch: (url, opts) => fetchHandler(url, opts),
    AbortSignal: { timeout: () => ({}) },
    Event: class { constructor(type) { this.type = type; } },
    FormData: class {},
    URLSearchParams,
    URL,
    setTimeout: () => 1,
    clearTimeout: () => {},
    setInterval: () => 1,
    clearInterval: () => {},
    requestAnimationFrame: () => 0,
    cancelAnimationFrame: () => {},
    performance: { now: () => Date.now() },
    Element: class {},
    WebSocket: { OPEN: 1 },
    console,
  });
  ctx.window = ctx;
  ctx.addEventListener = () => {};
  ctx.removeEventListener = () => {};
  getEl('login-form').append(makeNode('button'));
  vm.runInContext(i18nCode, ctx);
  vm.runInContext(appCode, ctx);
  ctx.state = vm.runInContext('state', ctx);
  return { ctx, doc, getEl, setFetch(fn) { fetchHandler = fn; } };
}
"""


def run_frontend_scenario(script_body):
    if os.environ.get('OLIVOS_CI_REDUCED') == '1':
        pytest.skip('仅 Ubuntu/Windows 完整平台运行 Node 前端 harness 测试')
    node = shutil.which('node')
    if not node:
        pytest.skip('node is required for offline frontend harness tests')
    full_script = (
        _FRONTEND_HARNESS
        + '\n(async () => {\n'
        + script_body
        + '\n})().catch((err) => { console.error(err && err.stack || err); process.exit(1); });\n'
    )
    merged_env = dict(
        os.environ,
        WEBUI_I18N_JS=str(WEBUI_STATIC / 'i18n.js'),
        WEBUI_APP_JS=str(WEBUI_STATIC / 'app.js'),
    )
    proc = subprocess.run(
        [node, '-e', full_script],
        capture_output=True,
        text=True,
        encoding='utf-8',
        env=merged_env,
        timeout=20,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return json.loads(proc.stdout.strip())


def test_frontend_early_ws_reload_events_do_not_suspend_or_hang():
    """必须修 1：早到 WS 拒绝/完成事件不清空插件页且不锁死 90 秒；并发重载与 503 正确回滚。"""
    result = run_frontend_scenario(r"""
const h = createHarness();
const { ctx, getEl, setFetch } = h;
const accA = 'a'.repeat(32);
const accB = 'b'.repeat(32);
ctx.state.token = 'tok';
ctx.state.page = 'plugins';
ctx.state.plugins = { alpha: ['Alpha', '1.0', 'Author', [], 'desc', '', 20000] };
ctx.state.pluginAccounts = {};
ctx.state.pluginAccountsList = [
  {
    hash: accA, id: '10001', platform: 'terminal', sdk: 'terminal_link',
    model: 'default', enable: true, nickname: 'A',
  },
  {
    hash: accB, id: '10002', platform: 'terminal', sdk: 'terminal_link',
    model: 'default', enable: true, nickname: 'B',
  },
];
ctx.state.pluginAccountsRevision = 'rev-1';

// 场景 1：PUT 返回前早到 plugin_schedule_lifecycle_rejected
let releasePut1;
const startedAt1 = 1700000001.5;
setFetch(async (url, opts) => {
  if (url === '/api/plugins/accounts' && opts?.method === 'PUT') {
    await new Promise((resolve) => { releasePut1 = resolve; });
    return {
      ok: true,
      status: 200,
      json: async () => ({ ok: true, revision: 'rev-2', reload: true, started_at: startedAt1 }),
    };
  }
  return { ok: true, status: 200, json: async () => ({}) };
});
ctx.state.pluginAccountsDialog.namespace = 'alpha';
ctx.state.pluginAccountsDialog.initialDisabled = new Set();
ctx.state.pluginAccountsDialog.draftDisabled = new Set([accA]);
getEl('plugin-accounts-dialog').showModal();
getEl('plugin-accounts-reload').checked = true;
const save1 = ctx.savePluginAccountsDialog();
await new Promise((r) => setImmediate(r));
const trackedBeforeResp = Boolean(ctx.state.actions.reload && ctx.state.actions.reload.startedAt === null);
await ctx.handleEvent({
  type: 'plugin_schedule_lifecycle_rejected',
  operation: 'restart',
  reason: 'busy',
  started_at: startedAt1,
  tasks: [],
});
releasePut1();
await save1;
const afterEarlyReject = {
  trackedBeforeResp,
  actionCleared: ctx.state.actions.reload === null,
  pluginsKept: Boolean(ctx.state.plugins.alpha),
  reloadBtnEnabled: !getEl('reload-plugins').disabled,
};

// 场景 2：PUT 返回前早到 plugins ready: true
let releasePut2;
const startedAt2 = 1700000002.5;
setFetch(async (url, opts) => {
  if (url === '/api/plugins/accounts' && opts?.method === 'PUT') {
    await new Promise((resolve) => { releasePut2 = resolve; });
    return {
      ok: true,
      status: 200,
      json: async () => ({ ok: true, revision: 'rev-3', reload: true, started_at: startedAt2 }),
    };
  }
  if (url === '/api/plugins') {
    return {
      ok: true,
      status: 200,
      json: async () => ({
        shallow_plugin_data_dict: { alpha: ['Alpha', '1.0', 'Author', [], 'desc', '', 20000] },
        shallow_plugin_webui_list: [],
      }),
    };
  }
  if (url === '/api/plugins/accounts') {
    return {
      ok: true,
      status: 200,
      json: async () => ({
        revision: 'rev-3',
        plugins: { alpha: { disabled_accounts: [accB] } },
        accounts: ctx.state.pluginAccountsList,
        accounts_error: null,
      }),
    };
  }
  return { ok: true, status: 200, json: async () => ({}) };
});
ctx.state.pluginAccountsDialog.namespace = 'alpha';
ctx.state.pluginAccountsDialog.initialDisabled = new Set([accA]);
ctx.state.pluginAccountsDialog.draftDisabled = new Set([accB]);
getEl('plugin-accounts-dialog').showModal();
getEl('plugin-accounts-reload').checked = true;
const save2 = ctx.savePluginAccountsDialog();
await new Promise((r) => setImmediate(r));
await ctx.handleEvent({ type: 'plugins', ready: true, started_at: startedAt2 });
releasePut2();
await save2;
const afterEarlyReady = {
  actionCleared: ctx.state.actions.reload === null,
  pluginsKept: Boolean(ctx.state.plugins.alpha),
  reloadBtnEnabled: !getEl('reload-plugins').disabled,
};

// 场景 3：PUT 返回 503（已写盘但通知控制总线失败），必须回滚 reload 跟踪器并同步新 revision
setFetch(async (url, opts) => {
  if (url === '/api/plugins/accounts' && opts?.method === 'PUT') {
    return {
      ok: false,
      status: 503,
      json: async () => ({ error: '已写入磁盘但通知失败', revision: 'rev-4', saved: true, reload_sent: false }),
    };
  }
  return { ok: true, status: 200, json: async () => ({}) };
});
ctx.state.pluginAccountsDialog.namespace = 'alpha';
ctx.state.pluginAccountsDialog.initialDisabled = new Set([accB]);
ctx.state.pluginAccountsDialog.draftDisabled = new Set([accA, accB]);
getEl('plugin-accounts-dialog').showModal();
getEl('plugin-accounts-reload').checked = true;
await ctx.savePluginAccountsDialog();
const after503 = {
  actionCleared: ctx.state.actions.reload === null,
  revisionSynced: ctx.state.pluginAccountsRevision === 'rev-4',
  notMarkedConflict: ctx.state.pluginAccountsDialog.conflict === false,
  dialogStaysOpen: getEl('plugin-accounts-dialog').open === true,
};

// 场景 4：reload 进行中时阻止重复触发重载
let putCountWhileReloading = 0;
setFetch(async (url, opts) => {
  if (url === '/api/plugins/accounts' && opts?.method === 'PUT') putCountWhileReloading++;
  return { ok: true, status: 200, json: async () => ({}) };
});
ctx.state.actions.reload = { startedAt: 1, timer: null };
ctx.state.pluginAccountsDialog.draftDisabled = new Set([accA]);
getEl('plugin-accounts-reload').checked = true;
await ctx.savePluginAccountsDialog();
const blockedWhileReloading = {
  putCount: putCountWhileReloading,
  hasError: Boolean(ctx.state.pluginAccountsDialog.error),
};

console.log(JSON.stringify({ afterEarlyReject, afterEarlyReady, after503, blockedWhileReloading }));
""")
    assert result == {
        'afterEarlyReject': {
            'trackedBeforeResp': True,
            'actionCleared': True,
            'pluginsKept': True,
            'reloadBtnEnabled': True,
        },
        'afterEarlyReady': {
            'actionCleared': True,
            'pluginsKept': True,
            'reloadBtnEnabled': True,
        },
        'after503': {
            'actionCleared': True,
            'revisionSynced': True,
            'notMarkedConflict': True,
            'dialogStaysOpen': True,
        },
        'blockedWhileReloading': {
            'putCount': 0,
            'hasError': True,
        },
    }


def test_frontend_dialog_open_guards_stale_requests_and_reset_login():
    """必须修 2：连续切换插件打开弹窗不串写草稿；登出清空分账号状态且不弹出模态框。"""
    result = run_frontend_scenario(r"""
const h = createHarness();
const { ctx, getEl, setFetch } = h;
const accA = 'a'.repeat(32);
const accB = 'b'.repeat(32);
const accounts = [
  {
    hash: accA, id: '10001', platform: 'terminal', sdk: 'terminal_link',
    model: 'default', enable: true, nickname: 'A',
  },
  {
    hash: accB, id: '10002', platform: 'terminal', sdk: 'terminal_link',
    model: 'default', enable: true, nickname: 'B',
  },
];
ctx.state.token = 'tok';
ctx.state.plugins = {
  alpha: ['Alpha', '1.0', 'Author', [], '', '', 10000],
  beta: ['Beta', '1.0', 'Author', [], '', '', 20000],
};

// 场景 1：先点 alpha 再点 beta，alpha 的请求更晚返回，不得覆盖 beta 的草稿。
const resolvers = [];
setFetch(async (url) => {
  if (url === '/api/plugins/accounts') {
    const idx = resolvers.length;
    await new Promise((resolve) => { resolvers.push(resolve); });
    return {
      ok: true,
      status: 200,
      json: async () => ({
        revision: `rev-${idx}`,
        plugins: {
          alpha: { disabled_accounts: [accA] },
          beta: { disabled_accounts: [accB] },
        },
        accounts,
        accounts_error: null,
      }),
    };
  }
  return { ok: true, status: 200, json: async () => ({}) };
});
const openA = ctx.openPluginAccountsDialog('alpha');
const openB = ctx.openPluginAccountsDialog('beta');
await new Promise((r) => setImmediate(r));
// 先放行 beta，再放行过期的 alpha。
resolvers[1]();
await openB;
resolvers[0]();
await openA;
const rapidSwitch = {
  namespace: ctx.state.pluginAccountsDialog.namespace,
  draft: [...ctx.state.pluginAccountsDialog.draftDisabled],
  dialogOpen: getEl('plugin-accounts-dialog').open,
};

// 场景 2：在途打开期间触发 resetLogin()，分账号状态被彻底清空且不会在登录页强弹模态框。
getEl('plugin-accounts-dialog').close();
const logoutResolvers = [];
setFetch(async (url) => {
  if (url === '/api/plugins/accounts') {
    await new Promise((resolve) => { logoutResolvers.push(resolve); });
    return {
      ok: true,
      status: 200,
      json: async () => ({
        revision: 'rev-after-logout',
        plugins: { alpha: { disabled_accounts: [accA] } },
        accounts,
        accounts_error: null,
      }),
    };
  }
  return { ok: true, status: 200, json: async () => ({}) };
});
const pendingOpen = ctx.openPluginAccountsDialog('alpha').catch(() => {});
const pendingAccountOpen = ctx.openAccountPluginsDialog().catch(() => {});
await new Promise((r) => setImmediate(r));
ctx.resetLogin();
const afterReset = {
  pluginsEmpty: Object.keys(ctx.state.pluginAccounts).length === 0,
  accountsEmpty: ctx.state.pluginAccountsList.length === 0,
  revisionEmpty: ctx.state.pluginAccountsRevision === '',
  errorEmpty: ctx.state.pluginAccountsError === '',
  namespaceEmpty: ctx.state.pluginAccountsDialog.namespace === '',
};
for (const resolve of logoutResolvers) resolve();
await pendingOpen;
await pendingAccountOpen;
const afterStaleReturn = {
  pluginDialogOpen: getEl('plugin-accounts-dialog').open,
  accountDialogOpen: getEl('account-plugins-dialog').open,
  pluginsStillEmpty: Object.keys(ctx.state.pluginAccounts).length === 0,
};

// 场景 3：在途打开期间触发 suspendPluginPages()（插件重载清空插件表），返回后不强弹模态框。
ctx.state.token = 'tok';
ctx.state.plugins = { alpha: ['Alpha', '1.0', 'Author', [], '', '', 10000] };
let releaseSuspendOpen;
setFetch(async (url) => {
  if (url === '/api/plugins/accounts') {
    await new Promise((resolve) => { releaseSuspendOpen = resolve; });
    return {
      ok: true,
      status: 200,
      json: async () => ({
        revision: 'rev-suspend',
        plugins: { alpha: { disabled_accounts: [accA] } },
        accounts,
        accounts_error: null,
      }),
    };
  }
  return { ok: true, status: 200, json: async () => ({}) };
});
const pendingSuspendOpen = ctx.openPluginAccountsDialog('alpha');
await new Promise((r) => setImmediate(r));
ctx.suspendPluginPages();
releaseSuspendOpen();
await pendingSuspendOpen;
const afterSuspendReturn = {
  pluginDialogOpen: getEl('plugin-accounts-dialog').open,
};

console.log(JSON.stringify({ rapidSwitch, afterReset, afterStaleReturn, afterSuspendReturn }));
""")
    assert result == {
        'rapidSwitch': {
            'namespace': 'beta',
            'draft': ['b' * 32],
            'dialogOpen': True,
        },
        'afterReset': {
            'pluginsEmpty': True,
            'accountsEmpty': True,
            'revisionEmpty': True,
            'errorEmpty': True,
            'namespaceEmpty': True,
        },
        'afterStaleReturn': {
            'pluginDialogOpen': False,
            'accountDialogOpen': False,
            'pluginsStillEmpty': True,
        },
        'afterSuspendReturn': {
            'pluginDialogOpen': False,
        },
    }


def test_frontend_optional_ux_focus_refresh_noop_save_and_orphan_badge():
    """可选 2/3/4/5：勾选与切换账号不丢焦点、刷新失败不覆写草稿、无改动不发 PUT、残留 hash 不计入角标。"""
    result = run_frontend_scenario(r"""
const h = createHarness();
const { ctx, doc, getEl, setFetch } = h;
const accA = 'a'.repeat(32);
const accB = 'b'.repeat(32);
const orphan = 'c'.repeat(32);
const accounts = [
  {
    hash: accA, id: '10001', platform: 'terminal', sdk: 'terminal_link',
    model: 'default', enable: true, nickname: 'A',
  },
  {
    hash: accB, id: '10002', platform: 'terminal', sdk: 'terminal_link',
    model: 'default', enable: true, nickname: 'B',
  },
];
ctx.state.token = 'tok';
ctx.state.page = 'plugins';
ctx.state.plugins = { alpha: ['Alpha', '1.0', 'Author', [], '', '', 10000] };
ctx.state.pluginAccounts = { alpha: { disabled_accounts: [orphan] } };
ctx.state.pluginAccountsList = accounts;
ctx.state.pluginAccountsRevision = 'rev-1';
ctx.state.pluginAccountsError = '';

// 可选 5：仅含已删除账号残留 hash 时，卡片角标计数为 0，菜单摘要显示全部启用。
ctx.renderPlugins();
ctx.renderMenuAccountsSummary('alpha');
const orphanBadgeCheck = {
  activeDisabledCount: ctx.pluginActiveDisabledAccountCount('alpha'),
  badgeCount: getEl('plugin-rows').querySelectorAll('.plugin-accounts-badge').length,
  menuSummary: getEl('menu-accounts-summary').textContent,
};

// 可选 2（入口 A）：勾选复选框后不销毁节点，焦点仍留在同一 <input>。
let putCount = 0;
setFetch(async (url, opts) => {
  if (url === '/api/plugins/accounts' && opts?.method === 'PUT') {
    putCount++;
    return { ok: true, status: 200, json: async () => ({ ok: true, revision: 'rev-2' }) };
  }
  return {
    ok: true,
    status: 200,
    json: async () => ({ revision: 'rev-1', plugins: ctx.state.pluginAccounts, accounts, accounts_error: null }),
  };
});
await ctx.openPluginAccountsDialog('alpha');
const summaryWithOrphan = getEl('plugin-accounts-summary').textContent;

// 可选 4（入口 A）：无改动保存直接关闭，不发 PUT。
await ctx.savePluginAccountsDialog();
const noopSaveA = { putCount, closed: !getEl('plugin-accounts-dialog').open };

// 重新打开验证入口 A 焦点保留
await ctx.openPluginAccountsDialog('alpha');
const firstCheckboxA = getEl('plugin-accounts-list').querySelector('input');
firstCheckboxA.focus();
firstCheckboxA.checked = false;
firstCheckboxA.dispatchEvent({ type: 'change' });
const focusPreservedA = doc.activeElement === firstCheckboxA &&
  getEl('plugin-accounts-list').querySelector('input') === firstCheckboxA;

// 可选 3：刷新失败时保留草稿（仍包含 accA），不弹绿色成功提示。
setFetch(async () => ({ ok: false, status: 500, json: async () => ({ error: 'server error' }) }));
getEl('toast-stack').replaceChildren();
getEl('plugin-accounts-refresh').click();
await new Promise((r) => setImmediate(r));
await new Promise((r) => setImmediate(r));
const refreshFailedA = {
  draftKeptAccA: ctx.state.pluginAccountsDialog.draftDisabled.has(accA),
  errorDisplayed: Boolean(ctx.state.pluginAccountsError),
  toastCount: getEl('toast-stack').children.length,
};

// 可选 2（入口 B）：切换左侧账号项和勾选右侧复选框均保留焦点节点。
setFetch(async () => ({
  ok: true,
  status: 200,
  json: async () => ({ revision: 'rev-1', plugins: {}, accounts, accounts_error: null }),
}));
await ctx.openAccountPluginsDialog();
const accountBtns = getEl('account-plugins-account-list').querySelectorAll('.account-plugins-account-item');
const secondBtn = accountBtns[1];
secondBtn.focus();
secondBtn.click();
const accountSwitchKeepsFocus = doc.activeElement === secondBtn &&
  getEl('account-plugins-account-list').querySelectorAll('.account-plugins-account-item')[1] === secondBtn;
const firstCheckboxB = getEl('account-plugins-list').querySelector('input');
firstCheckboxB.focus();
firstCheckboxB.checked = false;
firstCheckboxB.dispatchEvent({ type: 'change' });
const pluginToggleKeepsFocus = doc.activeElement === firstCheckboxB &&
  getEl('account-plugins-list').querySelector('input') === firstCheckboxB;

console.log(JSON.stringify({
  orphanBadgeCheck,
  summaryHasOrphanNote: summaryWithOrphan.includes('1 条已删除账号记录'),
  noopSaveA,
  focusPreservedA,
  refreshFailedA,
  accountSwitchKeepsFocus,
  pluginToggleKeepsFocus,
}));
""")
    assert result == {
        'orphanBadgeCheck': {
            'activeDisabledCount': 0,
            'badgeCount': 0,
            'menuSummary': '所有账号均已启用',
        },
        'summaryHasOrphanNote': True,
        'noopSaveA': {'putCount': 0, 'closed': True},
        'focusPreservedA': True,
        'refreshFailedA': {
            'draftKeptAccA': True,
            'errorDisplayed': True,
            'toastCount': 0,
        },
        'accountSwitchKeepsFocus': True,
        'pluginToggleKeepsFocus': True,
    }


def test_frontend_restart_logs_out_stops_polling_and_recovers():
    """重启停机或不可达时退回登录页并停止仪表盘轮询、不产生 502 通知，新实例就绪后恢复登录表单。"""
    result = run_frontend_scenario(r"""
function installFakeClock(ctx) {
  let now = 1000;
  let nextId = 1;
  const timeouts = new Map();
  const intervals = new Map();
  ctx.performance = { now: () => now };
  ctx.setTimeout = (fn, delay = 0) => {
    const id = nextId++;
    timeouts.set(id, { fn, at: now + Math.max(0, delay) });
    return id;
  };
  ctx.clearTimeout = (id) => { timeouts.delete(id); };
  ctx.setInterval = (fn, delay = 0) => {
    const id = nextId++;
    const step = Math.max(1, delay);
    intervals.set(id, { fn, step, at: now + step });
    return id;
  };
  ctx.clearInterval = (id) => { intervals.delete(id); };
  async function flushMicrotasks() {
    for (let i = 0; i < 8; i++) await new Promise((r) => setImmediate(r));
  }
  async function advance(ms) {
    const target = now + ms;
    while (true) {
      let earliest = null;
      let kind = null;
      let id = null;
      for (const [k, item] of timeouts.entries()) {
        if (item.at <= target && (!earliest || item.at < earliest.at)) {
          earliest = item; kind = 'timeout'; id = k;
        }
      }
      for (const [k, item] of intervals.entries()) {
        if (item.at <= target && (!earliest || item.at < earliest.at)) {
          earliest = item; kind = 'interval'; id = k;
        }
      }
      if (!earliest) break;
      now = earliest.at;
      if (kind === 'timeout') {
        timeouts.delete(id);
      } else {
        earliest.at = now + earliest.step;
      }
      earliest.fn();
      await flushMicrotasks();
    }
    now = target;
    await flushMicrotasks();
  }
  return { advance, timeouts, intervals, flushMicrotasks };
}

function setupLoggedInDashboard(ctx, getEl, clock, onStatusTick) {
  let wsClosed = false;
  ctx.state.token = 'webui.token-1';
  ctx.state.session = 'sess-1';
  ctx.state.page = 'dashboard';
  ctx.state.instance = { instance_id: 'old-inst', restart_supported: true, ready: true };
  ctx.state.notifications = [];
  getEl('shell').hidden = false;
  getEl('login').hidden = true;
  getEl('token').disabled = false;
  getEl('login-form').querySelector('button[type=submit]').disabled = false;
  getEl('toast-stack').replaceChildren();
  ctx.state.streams.set('events', {
    closed: false,
    timer: null,
    socket: { readyState: 1, close() { wsClosed = true; } },
  });
  ctx.state.dashboardTimer = ctx.setInterval(() => {
    onStatusTick();
    ctx.refreshStatus().then(() => ctx.ensureSession()).catch(ctx.notifyError);
  }, 3000);
  ctx.state.timer = ctx.setInterval(() => {
    ctx.checkAuthentication();
  }, 10000);
  return () => wsClosed;
}

function has502Notice(ctx) {
  return ctx.state.notifications.some(
    (item) => item.message.includes('502') || item.message.includes('请求失败'),
  );
}

// 场景 1：POST /api/restart 成功后先返回旧实例，再返回 502 不可达 -> 退回登录页并停止轮询，
// 新实例 ready=false 继续等待，ready=true 恢复提示与登录表单。
const h1 = createHarness();
const clock1 = installFakeClock(h1.ctx);
const submit1 = h1.getEl('login-form').querySelector('button[type=submit]');
let statusCalls1 = 0;
let loginCalls1 = 0;
let healthStep1 = 0;
const wsClosed1 = setupLoggedInDashboard(h1.ctx, h1.getEl, clock1, () => {});
h1.setFetch(async (url, opts) => {
  if (url === '/api/restart' && opts?.method === 'POST') {
    return {
      ok: true, status: 202,
      json: async () => ({ ok: true, started_at: 100, save_timeout: 30, recovery_timeout: 30 }),
    };
  }
  if (url === '/api/health') {
    healthStep1++;
    if (healthStep1 === 1) {
      return { ok: true, status: 200, json: async () => ({ instance_id: 'old-inst', ready: true }) };
    }
    if (healthStep1 <= 4) {
      return { ok: false, status: 502, json: async () => ({ error: 'Bad Gateway' }) };
    }
    if (healthStep1 === 5) {
      return { ok: true, status: 200, json: async () => ({ instance_id: 'new-inst', ready: false }) };
    }
    return { ok: true, status: 200, json: async () => ({ instance_id: 'new-inst', ready: true }) };
  }
  if (url.startsWith('/api/status')) {
    statusCalls1++;
    return { ok: false, status: 502, json: async () => ({ error: 'Bad Gateway' }) };
  }
  if (url === '/api/login') {
    loginCalls1++;
    return { ok: true, status: 200, json: async () => ({ browser_token: 'webui.x', session: 's', cursor: 0 }) };
  }
  return { ok: true, status: 200, json: async () => ({}) };
});

await h1.ctx.runAction('restart', '/api/restart', '正在重启 OlivOS…');
await clock1.advance(1000); // 第 1 次 health：old-inst
await clock1.advance(1000); // 第 2 次 health：502 -> 退回登录页并清定时器/流
const statusCountAtLogout = statusCalls1;
await clock1.advance(2000); // 推进 2 秒，跨越原 3 秒 dashboardTimer 周期，验证不再轮询 /api/status
// 等待期间尝试提交登录必须被拦截
await h1.ctx.login({ preventDefault() {} });
const duringDowntime = {
  loginVisible: !h1.getEl('login').hidden,
  shellHidden: h1.getEl('shell').hidden,
  tokenEmpty: h1.ctx.state.token === '',
  restartKept: Boolean(h1.ctx.state.actions.restart && h1.ctx.state.actions.restart.authExpired),
  wsClosed: wsClosed1(),
  intervalsCleared: clock1.intervals.size === 0,
  statusPolledAfterLogout: statusCalls1 - statusCountAtLogout,
  no502Notice: !has502Notice(h1.ctx),
  tokenDisabled: h1.getEl('token').disabled,
  submitDisabled: submit1.disabled,
  loginBlocked: loginCalls1 === 0,
  waitKind: h1.getEl('login-error').dataset.kind,
  waitText: h1.getEl('login-error').textContent,
};

await clock1.advance(1000); // 第 5 次 health：new-inst 但 ready=false
const whileNotReady = {
  stillWaiting: Boolean(h1.ctx.state.actions.restart),
  tokenDisabled: h1.getEl('token').disabled,
  submitDisabled: submit1.disabled,
  kind: h1.getEl('login-error').dataset.kind,
};

await clock1.advance(1000); // 第 6 次 health：new-inst 且 ready=true
const afterRecovery = {
  actionCleared: h1.ctx.state.actions.restart === null,
  loginVisible: !h1.getEl('login').hidden,
  tokenEnabled: !h1.getEl('token').disabled,
  submitEnabled: !submit1.disabled,
  kind: h1.getEl('login-error').dataset.kind,
  role: h1.getEl('login-error').getAttribute('role'),
  text: h1.getEl('login-error').textContent,
  no502Notice: !has502Notice(h1.ctx),
};

// 场景 2：收到 WS instance_lifecycle stopping 事件立即退回登录页，即便 health 仍先返回旧实例也不再发 /api/status。
const h2 = createHarness();
const clock2 = installFakeClock(h2.ctx);
const submit2 = h2.getEl('login-form').querySelector('button[type=submit]');
let statusCalls2 = 0;
let healthStep2 = 0;
setupLoggedInDashboard(h2.ctx, h2.getEl, clock2, () => {});
h2.setFetch(async (url, opts) => {
  if (url === '/api/restart' && opts?.method === 'POST') {
    return {
      ok: true, status: 202,
      json: async () => ({ ok: true, started_at: 200, save_timeout: 30, recovery_timeout: 30 }),
    };
  }
  if (url === '/api/health') {
    healthStep2++;
    if (healthStep2 === 1) {
      return { ok: true, status: 200, json: async () => ({ instance_id: 'old-inst', ready: true }) };
    }
    return { ok: true, status: 200, json: async () => ({ instance_id: 'new-inst-2', ready: true }) };
  }
  if (url.startsWith('/api/status')) {
    statusCalls2++;
    return { ok: false, status: 502, json: async () => ({ error: 'Bad Gateway' }) };
  }
  return { ok: true, status: 200, json: async () => ({}) };
});

await h2.ctx.runAction('restart', '/api/restart', '正在重启 OlivOS…');
await h2.ctx.handleEvent({
  type: 'instance_lifecycle', operation: 'restart', phase: 'stopping', started_at: 200,
});
await clock2.advance(1000); // health 返回旧实例一次
const afterStoppingEvent = {
  loginVisible: !h2.getEl('login').hidden,
  tokenEmpty: h2.ctx.state.token === '',
  restartKept: Boolean(h2.ctx.state.actions.restart),
  tokenDisabled: h2.getEl('token').disabled,
  submitDisabled: submit2.disabled,
  statusCalls: statusCalls2,
  no502Notice: !has502Notice(h2.ctx),
};
await clock2.advance(1000); // health 返回新实例
const afterStoppingRecovery = {
  actionCleared: h2.ctx.state.actions.restart === null,
  kind: h2.getEl('login-error').dataset.kind,
  tokenEnabled: !h2.getEl('token').disabled,
  submitEnabled: !submit2.disabled,
  statusCalls: statusCalls2,
};

// 场景 3：停机瞬间 dashboardTimer 抢先于 health 撞上 /api/status 502 -> 立即退登且静音本次 502 通知。
const h3 = createHarness();
const clock3 = installFakeClock(h3.ctx);
const submit3 = h3.getEl('login-form').querySelector('button[type=submit]');
let statusCalls3 = 0;
setupLoggedInDashboard(h3.ctx, h3.getEl, clock3, () => {});
h3.setFetch(async (url, opts) => {
  if (url === '/api/restart' && opts?.method === 'POST') {
    return {
      ok: true, status: 202,
      json: async () => ({ ok: true, started_at: 300, save_timeout: 30, recovery_timeout: 30 }),
    };
  }
  if (url.startsWith('/api/status')) {
    statusCalls3++;
    return { ok: false, status: 502, json: async () => ({ error: 'Bad Gateway' }) };
  }
  if (url === '/api/health') {
    return { ok: true, status: 200, json: async () => ({ instance_id: 'new-inst-3', ready: true }) };
  }
  return { ok: true, status: 200, json: async () => ({}) };
});

await h3.ctx.runAction('restart', '/api/restart', '正在重启 OlivOS…');
// 在首次 1 秒 health 之前，手动触发仪表盘轮询撞上 502
await h3.ctx.refreshStatus().then(() => h3.ctx.ensureSession()).catch(h3.ctx.notifyError);
const afterEarly502 = {
  loginVisible: !h3.getEl('login').hidden,
  tokenEmpty: h3.ctx.state.token === '',
  restartKept: Boolean(h3.ctx.state.actions.restart && h3.ctx.state.actions.restart.authExpired),
  intervalsCleared: clock3.intervals.size === 0,
  no502Notice: !has502Notice(h3.ctx),
  tokenDisabled: h3.getEl('token').disabled,
  submitDisabled: submit3.disabled,
};
await clock3.advance(4000); // 1 秒后 health 确认新实例恢复，且无多余 /api/status
const afterEarly502Recovery = {
  actionCleared: h3.ctx.state.actions.restart === null,
  statusCalls: statusCalls3,
  kind: h3.getEl('login-error').dataset.kind,
  tokenEnabled: !h3.getEl('token').disabled,
  submitEnabled: !submit3.disabled,
  no502Notice: !has502Notice(h3.ctx),
};

console.log(JSON.stringify({
  duringDowntime,
  whileNotReady,
  afterRecovery,
  afterStoppingEvent,
  afterStoppingRecovery,
  afterEarly502,
  afterEarly502Recovery,
}));
""")
    assert result == {
        'duringDowntime': {
            'loginVisible': True,
            'shellHidden': True,
            'tokenEmpty': True,
            'restartKept': True,
            'wsClosed': True,
            'intervalsCleared': True,
            'statusPolledAfterLogout': 0,
            'no502Notice': True,
            'tokenDisabled': True,
            'submitDisabled': True,
            'loginBlocked': True,
            'waitKind': 'info',
            'waitText': 'OlivOS 正在重启，等待重新连接…',
        },
        'whileNotReady': {
            'stillWaiting': True,
            'tokenDisabled': True,
            'submitDisabled': True,
            'kind': 'info',
        },
        'afterRecovery': {
            'actionCleared': True,
            'loginVisible': True,
            'tokenEnabled': True,
            'submitEnabled': True,
            'kind': 'success',
            'role': 'status',
            'text': 'OlivOS 已恢复，请重新登录。',
            'no502Notice': True,
        },
        'afterStoppingEvent': {
            'loginVisible': True,
            'tokenEmpty': True,
            'restartKept': True,
            'tokenDisabled': True,
            'submitDisabled': True,
            'statusCalls': 0,
            'no502Notice': True,
        },
        'afterStoppingRecovery': {
            'actionCleared': True,
            'kind': 'success',
            'tokenEnabled': True,
            'submitEnabled': True,
            'statusCalls': 0,
        },
        'afterEarly502': {
            'loginVisible': True,
            'tokenEmpty': True,
            'restartKept': True,
            'intervalsCleared': True,
            'no502Notice': True,
            'tokenDisabled': True,
            'submitDisabled': True,
        },
        'afterEarly502Recovery': {
            'actionCleared': True,
            'statusCalls': 1,
            'kind': 'success',
            'tokenEnabled': True,
            'submitEnabled': True,
            'no502Notice': True,
        },
    }


def test_frontend_restart_timeout_rejection_and_auth_recovery():
    """重启超时与取消均能恢复登录表单；未退登时的被拒、401 恢复路径与 keepUpdate 语义保持不变。"""
    result = run_frontend_scenario(r"""
function installFakeClock(ctx) {
  let now = 1000;
  let nextId = 1;
  const timeouts = new Map();
  ctx.performance = { now: () => now };
  ctx.setTimeout = (fn, delay = 0) => {
    const id = nextId++;
    timeouts.set(id, { fn, at: now + Math.max(0, delay) });
    return id;
  };
  ctx.clearTimeout = (id) => { timeouts.delete(id); };
  async function flushMicrotasks() {
    for (let i = 0; i < 8; i++) await new Promise((r) => setImmediate(r));
  }
  async function advance(ms) {
    const target = now + ms;
    while (true) {
      let earliest = null;
      let id = null;
      for (const [k, item] of timeouts.entries()) {
        if (item.at <= target && (!earliest || item.at < earliest.at)) {
          earliest = item; id = k;
        }
      }
      if (!earliest) break;
      now = earliest.at;
      timeouts.delete(id);
      earliest.fn();
      await flushMicrotasks();
    }
    now = target;
    await flushMicrotasks();
  }
  return { advance };
}

// 场景 1：重启停机后持续不可达直到超时 -> 清除 action、在登录页显示超时错误并解锁表单。
const h1 = createHarness();
const clock1 = installFakeClock(h1.ctx);
const submit1 = h1.getEl('login-form').querySelector('button[type=submit]');
h1.ctx.state.token = 'webui.tok';
h1.ctx.state.instance = { instance_id: 'old-inst', restart_supported: true, ready: true };
h1.getEl('shell').hidden = false;
h1.getEl('login').hidden = true;
h1.setFetch(async (url, opts) => {
  if (url === '/api/restart' && opts?.method === 'POST') {
    return {
      ok: true, status: 202,
      json: async () => ({ ok: true, started_at: 10, save_timeout: 2, recovery_timeout: 2 }),
    };
  }
  if (url === '/api/health') {
    return { ok: false, status: 502, json: async () => ({ error: 'Bad Gateway' }) };
  }
  return { ok: true, status: 200, json: async () => ({}) };
});
await h1.ctx.runAction('restart', '/api/restart', '正在重启 OlivOS…');
await clock1.advance(1000);
const disabledBeforeTimeout = h1.getEl('token').disabled && submit1.disabled;
await clock1.advance(4000);
const afterTimeout = {
  disabledBeforeTimeout,
  actionCleared: h1.ctx.state.actions.restart === null,
  loginVisible: !h1.getEl('login').hidden,
  tokenEnabled: !h1.getEl('token').disabled,
  submitEnabled: !submit1.disabled,
  kind: h1.getEl('login-error').dataset.kind,
  role: h1.getEl('login-error').getAttribute('role'),
  hasTimeoutText: h1.getEl('login-error').textContent.includes('超时'),
};

// 场景 2：202 后尚未停机时收到 WS instance_busy 拒绝 -> 留在仪表盘，不误退登。
const h2 = createHarness();
installFakeClock(h2.ctx);
h2.ctx.state.token = 'webui.tok';
h2.ctx.state.instance = { instance_id: 'old-inst', restart_supported: true, ready: true };
h2.ctx.state.notifications = [];
h2.getEl('shell').hidden = false;
h2.getEl('login').hidden = true;
h2.setFetch(async (url, opts) => {
  if (url === '/api/restart' && opts?.method === 'POST') {
    return {
      ok: true, status: 202,
      json: async () => ({ ok: true, started_at: 20, save_timeout: 10, recovery_timeout: 10 }),
    };
  }
  return { ok: true, status: 200, json: async () => ({}) };
});
await h2.ctx.runAction('restart', '/api/restart', '正在重启 OlivOS…');
await h2.ctx.handleEvent({
  type: 'instance_lifecycle', operation: 'restart', phase: 'cancelled',
  reason: 'instance_busy', started_at: 20,
});
const afterBusyReject = {
  shellVisible: !h2.getEl('shell').hidden,
  loginHidden: h2.getEl('login').hidden,
  tokenKept: h2.ctx.state.token === 'webui.tok',
  actionCleared: h2.ctx.state.actions.restart === null,
  hasBusyNotice: h2.ctx.state.notifications.some(
    (n) => n.kind === 'error' && n.message.includes('OlivOS 正在重启或更新'),
  ),
};

// 场景 3：api() 401 恢复路径（新实例 -> success；同实例 -> error）以及 keepUpdate 向后兼容。
const h3 = createHarness();
const submit3 = h3.getEl('login-form').querySelector('button[type=submit]');
h3.ctx.state.token = 'webui.tok';
h3.ctx.state.actions.restart = {
  cancelled: false, instanceId: 'old-inst', authGeneration: h3.ctx.state.authGeneration,
  timer: null, page: 'dashboard',
};
h3.setFetch(async (url) => (url === '/api/health'
  ? { ok: true, status: 200, json: async () => ({ instance_id: 'new-inst' }) }
  : { ok: false, status: 401, json: async () => ({ error: 'expired' }) }));
let auth401NewHandled = false;
try { await h3.ctx.api('/api/status'); } catch (e) { auth401NewHandled = Boolean(e.authHandled); }
const auth401New = {
  handled: auth401NewHandled,
  kind: h3.getEl('login-error').dataset.kind,
  text: h3.getEl('login-error').textContent,
  tokenEnabled: !h3.getEl('token').disabled,
  submitEnabled: !submit3.disabled,
};

h3.ctx.state.token = 'webui.tok2';
h3.ctx.state.actions.restart = {
  cancelled: false, instanceId: 'old-inst', authGeneration: h3.ctx.state.authGeneration,
  timer: null, page: 'dashboard',
};
h3.setFetch(async (url) => (url === '/api/health'
  ? { ok: true, status: 200, json: async () => ({ instance_id: 'old-inst' }) }
  : { ok: false, status: 401, json: async () => ({ error: 'expired' }) }));
try { await h3.ctx.api('/api/status'); } catch {}
const auth401Old = {
  kind: h3.getEl('login-error').dataset.kind,
  text: h3.getEl('login-error').textContent,
  tokenEnabled: !h3.getEl('token').disabled,
};

h3.ctx.state.actions.update = { offer: {}, requestId: 'req-1', authExpired: true, progress: { key: 'x' } };
h3.ctx.state.actions.restart = { cancelled: false, timer: null };
h3.ctx.resetLogin('更新中', 'info', { keepUpdate: true });
const keepUpdateCompat = {
  updateKept: Boolean(h3.ctx.state.actions.update),
  restartCleared: h3.ctx.state.actions.restart === null,
  tokenDisabled: h3.getEl('token').disabled,
  submitDisabled: submit3.disabled,
};

console.log(JSON.stringify({
  afterTimeout,
  afterBusyReject,
  auth401New,
  auth401Old,
  keepUpdateCompat,
}));
""")
    assert result == {
        'afterTimeout': {
            'disabledBeforeTimeout': True,
            'actionCleared': True,
            'loginVisible': True,
            'tokenEnabled': True,
            'submitEnabled': True,
            'kind': 'error',
            'role': 'alert',
            'hasTimeoutText': True,
        },
        'afterBusyReject': {
            'shellVisible': True,
            'loginHidden': True,
            'tokenKept': True,
            'actionCleared': True,
            'hasBusyNotice': True,
        },
        'auth401New': {
            'handled': True,
            'kind': 'success',
            'text': 'OlivOS 已恢复，请重新登录。',
            'tokenEnabled': True,
            'submitEnabled': True,
        },
        'auth401Old': {
            'kind': 'error',
            'text': '',
            'tokenEnabled': True,
        },
        'keepUpdateCompat': {
            'updateKept': True,
            'restartCleared': True,
            'tokenDisabled': True,
            'submitDisabled': True,
        },
    }


def test_frontend_network_errors_are_localized():
    """网络异常（Failed to fetch 等浏览器原生报错）展示前统一翻译为当前语言文案。"""
    result = run_frontend_scenario(r"""
const h = createHarness();
const { ctx, setFetch } = h;
ctx.state.token = '';
ctx.CustomEvent = class CustomEvent {
  constructor(type, init) { this.type = type; this.detail = init && init.detail; }
};
ctx.dispatchEvent = () => {};
const failFetch = () => { throw new TypeError('Failed to fetch'); };
const login = () => ctx.api('/api/login', { method: 'POST', body: { password: 'x' } });
setFetch(async () => failFetch());
const zh = await login().catch((e) => e.message);
ctx.OlivOSI18N.setLanguage('en-US');
setFetch(async () => failFetch());
const en = await login().catch((e) => e.message);
ctx.OlivOSI18N.setLanguage('zh-CN');
setFetch(async () => { throw new TypeError('Something else'); });
const other = await login().catch((e) => e.message);
console.log(JSON.stringify({ zh, en, other }));
""")
    assert result == {
        'zh': '网络请求失败：无法连接 OlivOS WebUI，请检查网络或服务是否正在运行后重试。',
        'en': ('Network request failed: unable to reach OlivOS WebUI. '
               'Check your network or whether the service is running, then try again.'),
        'other': 'Something else',
    }
