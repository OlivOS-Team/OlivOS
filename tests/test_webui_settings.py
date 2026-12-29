# -*- encoding: utf-8 -*-
'''WebUI /api/settings* REST 接口与路径透传测试。'''

import copy
import json
import queue
from pathlib import Path

import pytest

from OlivOS.core.boot import bootDataAPI, bootModelAPI, bootRuntimeAPI
from OlivOS.webUI import serverAPI
from webui_test_support import make_host


def _make_settings_host(tmp_path, *, boot_config=None, server_conf=None,
                        basic_conf_path='./conf/basic.json', patch_conf_path='./conf/config.json'):
    config = boot_config if boot_config is not None else copy.deepcopy(bootDataAPI._DEFAULT_CONF_SNAPSHOT)
    return make_host(
        root_path=tmp_path,
        rx_queue=queue.Queue(),
        control_queue=queue.Queue(),
        boot_config=config,
        server_conf={} if server_conf is None else server_conf,
        basic_conf_path=basic_conf_path,
        patch_conf_path=patch_conf_path,
    )


@pytest.fixture
def settings_host(tmp_path):
    host = _make_settings_host(tmp_path)
    yield host
    host.on_terminate()


@pytest.fixture
def client(settings_host):
    test_client = settings_host.app.test_client()
    test_client.environ_base['HTTP_X_AUTH_TOKEN'] = settings_host.test_token
    return test_client


@pytest.mark.parametrize('method,path', [
    ('GET', '/api/settings'),
    ('PUT', '/api/settings'),
    ('GET', '/api/settings/raw'),
    ('POST', '/api/settings/raw/validate'),
    ('PUT', '/api/settings/raw'),
])
def test_settings_endpoints_require_authentication(settings_host, method, path):
    anon = settings_host.app.test_client()
    response = anon.open(path, method=method)
    assert response.status_code == 401


def test_settings_put_rejects_revoked_auth_revision(settings_host, client, monkeypatch):
    from flask import request

    rev = client.get('/api/settings').get_json()['revision']
    hooks = list(settings_host.app.before_request_funcs.get(None, ()))

    def _rotate_after_auth():
        if request.method == 'PUT' and settings_host.credentials['revision'] != 'rotated-revision':
            settings_host.credentials = dict(settings_host.credentials, revision='rotated-revision')

    monkeypatch.setitem(settings_host.app.before_request_funcs, None, hooks + [_rotate_after_auth])
    response = client.put('/api/settings', json={'revision': rev, 'changes': {'system.name': 'X'}})
    assert response.status_code == 401


def test_settings_get_returns_full_structure_and_proxied_flag(client):
    response = client.get('/api/settings', headers={'X-Forwarded-For': '203.0.113.9'})
    assert response.status_code == 200
    payload = response.get_json()
    assert payload['revision'] == 'missing'
    assert payload['error'] is None
    assert payload['basic_exists'] is False
    assert payload['viewer'] == {
        'loopback': False,
        'proxied': True,
        'peer_loopback': True,
        'peer_host': '127.0.0.1',
    }
    assert set(payload['restart']) == {'supported', 'ready'}
    assert len(payload['schema']) == 23
    assert payload['items']['webui.port']['default'] == 20480
    assert payload['items']['webui.port']['pending_restart'] is False
    assert payload['server_previews']['onebot_post_url'] == 'http://127.0.0.1:55001/OlivOSMsgApi'
    assert payload['server_previews']['qqguild_webhook_url'] == 'http://0.0.0.0:8080/OlivOSQQGuildv2Webhook/{AppID}'
    assert payload['restart_redirect']['mode'] == 'same'


def test_env_override_allows_saving_without_pending_restart(tmp_path, monkeypatch):
    monkeypatch.setenv('OLIVOS_WEBUI_PORT', '25555')
    host = _make_settings_host(tmp_path)
    try:
        client = host.app.test_client()
        client.environ_base['HTTP_X_AUTH_TOKEN'] = host.test_token
        initial = client.get('/api/settings').get_json()
        assert initial['items']['webui.port']['overridden_by'] == 'OLIVOS_WEBUI_PORT'
        assert initial['items']['webui.port']['effective'] == 25555

        saved = client.put('/api/settings', json={
            'revision': initial['revision'],
            'changes': {'webui.port': 26666},
        })
        assert saved.status_code == 200
        body = saved.get_json()
        assert body['items']['webui.port']['persisted'] == 26666
        assert body['items']['webui.port']['overridden_by'] == 'OLIVOS_WEBUI_PORT'
        assert body['items']['webui.port']['pending_restart'] is False
        assert body['restart_redirect']['mode'] == 'same'
    finally:
        host.on_terminate()


def test_system_language_from_config_is_not_reported_as_env_override(tmp_path):
    from OlivOS.core.boot import bootConfigAPI

    (tmp_path / 'conf').mkdir(parents=True, exist_ok=True)
    (tmp_path / 'conf' / 'config.json').write_text(
        json.dumps({'system': {'name': 'OlivOS', 'language': 'zh-CN'}}),
        encoding='utf-8',
    )
    boot_config = copy.deepcopy(bootDataAPI._DEFAULT_CONF_SNAPSHOT)
    boot_config['system']['language'] = 'zh-CN'
    bootConfigAPI.apply_config_language(boot_config)
    host = _make_settings_host(tmp_path, boot_config=boot_config)
    try:
        client = host.app.test_client()
        client.environ_base['HTTP_X_AUTH_TOKEN'] = host.test_token
        payload = client.get('/api/settings').get_json()
        item = payload['items']['system.language']
        assert item['configured'] == 'zh-CN'
        assert item['effective'] == 'zh-CN'
        assert item['overridden_by'] is None
        assert item['pending_restart'] is False
    finally:
        host.on_terminate()


def test_system_language_external_env_override_reports_effective_value(tmp_path, monkeypatch):
    (tmp_path / 'conf').mkdir(parents=True, exist_ok=True)
    (tmp_path / 'conf' / 'config.json').write_text(
        json.dumps({'system': {'name': 'OlivOS', 'language': 'zh-CN'}}),
        encoding='utf-8',
    )
    monkeypatch.setenv('OLIVOS_LANGUAGE', 'en-US')
    boot_config = copy.deepcopy(bootDataAPI._DEFAULT_CONF_SNAPSHOT)
    boot_config['system']['language'] = 'zh-CN'
    host = _make_settings_host(tmp_path, boot_config=boot_config)
    try:
        client = host.app.test_client()
        client.environ_base['HTTP_X_AUTH_TOKEN'] = host.test_token
        payload = client.get('/api/settings').get_json()
        item = payload['items']['system.language']
        assert item['overridden_by'] == 'OLIVOS_LANGUAGE'
        assert item['effective'] == 'en-US'
        assert item['configured'] == 'zh-CN'
        assert item['pending_restart'] is False
    finally:
        host.on_terminate()


def test_settings_put_gates_confirm_flags_and_handles_conflict(client, tmp_path):
    rev = client.get('/api/settings').get_json()['revision']

    # 非回环地址缺 confirm_non_loopback / confirm_warnings 返回 400
    blocked = client.put('/api/settings', json={
        'revision': rev,
        'changes': {'webui.host': '0.0.0.0'},
    })
    assert blocked.status_code == 400
    data = blocked.get_json()
    assert 'confirm_non_loopback' in data['requires_confirm']
    assert 'confirm_warnings' in data['requires_confirm']

    # 带齐确认后保存成功
    ok = client.put('/api/settings', json={
        'revision': rev,
        'changes': {'webui.host': '0.0.0.0', 'webui.port': 20488},
        'confirm_non_loopback': True,
        'confirm_warnings': True,
    })
    assert ok.status_code == 200
    saved = ok.get_json()
    assert saved['restart_required'] is True
    assert saved['restart_redirect']['mode'] == 'redirect'
    assert saved['restart_redirect']['port'] == 20488

    # 旧 revision 冲突返回 409
    conflict = client.put('/api/settings', json={
        'revision': rev,
        'changes': {'system.name': 'Stale'},
    })
    assert conflict.status_code == 409
    assert conflict.get_json()['code'] == 'conflict'


def test_settings_raw_validate_does_not_persist_and_returns_fill_and_diff(client, tmp_path):
    patch_path = tmp_path / 'conf/config.json'
    candidate = json.dumps({
        'system': {'name': 'OlivOS'},
        'models': {'OlivOS_flask_post_rx': {'server': {'host': '0.0.0.0'}}},
    })
    res = client.post('/api/settings/raw/validate', json={'text': candidate})
    assert res.status_code == 200
    body = res.get_json()
    assert body['ok'] is False
    assert body['can_fill_partial'] is True
    assert json.loads(body['filled_text'])['models']['OlivOS_flask_post_rx']['server']['port'] == 55001
    assert body['changes_summary']
    assert not patch_path.exists()


def test_settings_raw_put_requires_confirm_dangerous_and_repairs_corrupt_file(client, tmp_path):
    patch_path = tmp_path / 'conf/config.json'
    patch_path.parent.mkdir(parents=True, exist_ok=True)
    patch_path.write_text('{"system": {"name": "broken",}', encoding='utf-8')

    raw = client.get('/api/settings/raw').get_json()
    assert raw['exists'] is True
    assert raw['parse_error'] is not None
    assert raw['validation']['ok'] is False

    # 损坏时表单保存返回 409 corrupt
    form_blocked = client.put('/api/settings', json={
        'revision': raw['revision'],
        'changes': {'system.name': 'OlivOS'},
    })
    assert form_blocked.status_code == 409
    assert form_blocked.get_json()['code'] == 'corrupt'

    # 禁用 WebUI 缺少 confirm_dangerous / confirm_remote_lockout 返回 400
    dangerous_text = json.dumps({
        'system': {'name': 'OlivOS'},
        'models': {'OlivOS_webUI': {'enable': False}},
    })
    gated = client.put('/api/settings/raw', json={
        'revision': raw['revision'],
        'text': dangerous_text,
    })
    assert gated.status_code == 400
    assert 'confirm_dangerous' in gated.get_json()['requires_confirm']
    assert 'confirm_remote_lockout' in gated.get_json()['requires_confirm']

    # 携带确认修复并保留原损坏备份
    repaired = client.put('/api/settings/raw', json={
        'revision': raw['revision'],
        'text': dangerous_text,
        'confirm_dangerous': True,
        'confirm_remote_lockout': True,
    })
    assert repaired.status_code == 200
    assert repaired.get_json()['restart_redirect']['mode'] == 'disabled'
    assert (tmp_path / 'conf/config.json.webui-backup').read_text(encoding='utf-8') == '{"system": {"name": "broken",}'


def test_handle_webui_forwards_custom_conf_paths(tmp_path, monkeypatch):
    custom_basic = tmp_path / 'custom/basic.json'
    custom_patch = tmp_path / 'custom/patch.json'
    ctx = bootRuntimeAPI.BootContext(
        config=copy.deepcopy(bootDataAPI._DEFAULT_CONF_SNAPSHOT),
        control=type('C', (), {'control_queue': queue.Queue()})(),
        queues={'web_rx': queue.Queue()},
        basic_conf_path=str(custom_basic),
        patch_conf_path=str(custom_patch),
    )
    ctx.procs['logger'] = object()
    captured = {}

    def fake_server(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(serverAPI, 'server', fake_server)
    monkeypatch.setattr(ctx, 'start_component', lambda *a, **kw: None)
    bootModelAPI.handle_webUI(ctx, {
        'name': 'web', 'interval': 0.02, 'dead_interval': 1,
        'rx_queue': 'web_rx', 'logger_proc': 'logger', 'server': {},
    }, 'threading')
    assert captured['basic_conf_path'] == str(custom_basic)
    assert captured['patch_conf_path'] == str(custom_patch)


def test_settings_get_uses_custom_patch_conf_for_webhook_preview(tmp_path):
    custom_basic = tmp_path / 'custom/basic.json'
    custom_patch = tmp_path / 'custom/patch.json'
    custom_patch.parent.mkdir(parents=True, exist_ok=True)
    custom_patch.write_text(json.dumps({
        'system': {'name': 'OlivOS'},
        'models': {
            'OlivOS_qqGuildv2_webhook': {
                'server': {'host': '127.0.0.1', 'port': 9091, 'xpath': '/customHook'},
            },
        },
    }), encoding='utf-8')
    host = _make_settings_host(
        tmp_path,
        basic_conf_path=str(custom_basic),
        patch_conf_path=str(custom_patch),
    )
    try:
        client = host.app.test_client()
        client.environ_base['HTTP_X_AUTH_TOKEN'] = host.test_token
        payload = client.get('/api/settings').get_json()
        assert Path(payload['patch_path']) == custom_patch
        assert payload['server_previews']['qqguild_webhook_url'] == 'http://127.0.0.1:9091/customHook/{AppID}'
    finally:
        host.on_terminate()


def test_settings_get_handles_malformed_host_header(settings_host):
    from OlivOS.webUI import settingsAPI

    with settings_host.app.test_request_context('/api/settings', headers={'Host': '[::1'}):
        assert settingsAPI._viewer_endpoint() == ('', None, 'http')
    anon_jar_client = settings_host.app.test_client(use_cookies=False)
    response = anon_jar_client.get(
        '/api/settings',
        headers={'Host': '[::1', 'X-Auth-Token': settings_host.test_token},
    )
    assert response.status_code == 200
    assert response.get_json()['restart_redirect']['mode'] == 'same'


def test_settings_get_uses_startup_configured_port_for_shifted_listener(tmp_path):
    basic_path = tmp_path / 'conf/basic.json'
    basic_path.parent.mkdir(parents=True, exist_ok=True)
    basic = copy.deepcopy(bootDataAPI._DEFAULT_CONF_SNAPSHOT)
    basic['models']['OlivOS_webUI']['server']['port'] = 20480
    basic_path.write_text(json.dumps(basic), encoding='utf-8')
    host = _make_settings_host(tmp_path, server_conf={'host': '127.0.0.1', 'port': 20480})
    try:
        assert host.configured_port == 20480
        host.config['port'] = 20481
        test_client = host.app.test_client()
        test_client.environ_base['HTTP_X_AUTH_TOKEN'] = host.test_token
        payload = test_client.get('/api/settings', headers={'Host': '127.0.0.1:20481'}).get_json()
        assert payload['items']['webui.port']['effective'] == 20481
        assert payload['items']['webui.port']['pending_restart'] is False
        assert payload['restart_redirect'] == {'mode': 'same', 'host': '127.0.0.1', 'port': 20481}
    finally:
        host.on_terminate()


def test_settings_put_and_raw_put_hold_host_lock_during_save(settings_host, client, monkeypatch):
    import threading

    from OlivOS.core.boot import bootSettingsAPI

    observed = {}

    def check_lock(name, real_fn):
        def wrapper(**kwargs):
            acquired = []
            worker = threading.Thread(target=lambda: acquired.append(settings_host.lock.acquire(blocking=False)))
            worker.start()
            worker.join(timeout=2)
            if acquired and acquired[0]:
                settings_host.lock.release()
            observed[name] = (acquired == [False])
            return real_fn(**kwargs)
        return wrapper

    monkeypatch.setattr(bootSettingsAPI, 'save_form_changes',
                        check_lock('form', bootSettingsAPI.save_form_changes))
    monkeypatch.setattr(bootSettingsAPI, 'save_raw_text',
                        check_lock('raw', bootSettingsAPI.save_raw_text))

    rev = client.get('/api/settings').get_json()['revision']
    res1 = client.put('/api/settings', json={'revision': rev, 'changes': {'system.name': 'LockedForm'}})
    assert res1.status_code == 200
    assert observed['form'] is True

    rev2 = res1.get_json()['revision']
    res2 = client.put('/api/settings/raw', json={
        'revision': rev2,
        'text': json.dumps({'system': {'name': 'LockedRaw'}}),
    })
    assert res2.status_code == 200
    assert observed['raw'] is True


@pytest.mark.parametrize('server_conf,headers,remote_addr,expected_viewer', [
    (
        {'host': '127.0.0.1', 'port': 20480},
        {'Host': '127.0.0.1:20480', 'X-Forwarded-Proto': 'https'},
        '127.0.0.1',
        {'loopback': False, 'proxied': True, 'peer_loopback': True, 'peer_host': '127.0.0.1'},
    ),
    (
        {'host': '127.0.0.1', 'port': 20480},
        {'Host': '127.0.0.1:20480', 'CF-Connecting-IP': '203.0.113.5'},
        '127.0.0.1',
        {'loopback': False, 'proxied': True, 'peer_loopback': True, 'peer_host': '127.0.0.1'},
    ),
    (
        {'host': '127.0.0.1', 'port': 20480},
        {'Host': '127.0.0.1:20480', 'Via': '1.1 proxy'},
        '127.0.0.1',
        {'loopback': False, 'proxied': True, 'peer_loopback': True, 'peer_host': '127.0.0.1'},
    ),
    (
        {'host': '127.0.0.1', 'port': 20480},
        {'Host': 'olivos-xiaofu.zgcwyg.cn'},
        '127.0.0.1',
        {'loopback': False, 'proxied': True, 'peer_loopback': True, 'peer_host': '127.0.0.1'},
    ),
    (
        {'host': '0.0.0.0', 'port': 20480},
        {'Host': 'olivos-xiaofu.zgcwyg.cn'},
        '127.0.0.1',
        {'loopback': False, 'proxied': True, 'peer_loopback': True, 'peer_host': '127.0.0.1'},
    ),
    (
        {'host': '127.0.0.1', 'port': 20480},
        {'Host': '127.0.0.1:18080'},
        '127.0.0.1',
        {'loopback': False, 'proxied': True, 'peer_loopback': True, 'peer_host': '127.0.0.1'},
    ),
    (
        {'host': '127.0.0.1', 'port': 20480},
        {'Host': '127.0.0.1:20480'},
        '127.0.0.1',
        {'loopback': True, 'proxied': False, 'peer_loopback': True, 'peer_host': '127.0.0.1'},
    ),
    (
        {'host': '127.0.0.1', 'port': 20480},
        {},
        '127.0.0.1',
        {'loopback': True, 'proxied': False, 'peer_loopback': True, 'peer_host': '127.0.0.1'},
    ),
    (
        {'host': '0.0.0.0', 'port': 20480},
        {'Host': '192.168.1.50:20480'},
        '192.168.1.20',
        {'loopback': False, 'proxied': False, 'peer_loopback': False, 'peer_host': '192.168.1.20'},
    ),
])
def test_settings_viewer_proxy_boundary_detection(tmp_path, server_conf, headers, remote_addr, expected_viewer):
    host = _make_settings_host(tmp_path, server_conf=server_conf)
    try:
        test_client = host.app.test_client()
        test_client.environ_base['HTTP_X_AUTH_TOKEN'] = host.test_token
        response = test_client.get(
            '/api/settings',
            headers=headers,
            environ_overrides={'REMOTE_ADDR': remote_addr},
        )
        assert response.status_code == 200
        assert response.get_json()['viewer'] == expected_viewer
    finally:
        host.on_terminate()


def _make_bound_host(tmp_path, bind_host):
    basic = copy.deepcopy(bootDataAPI._DEFAULT_CONF_SNAPSHOT)
    basic['models']['OlivOS_webUI']['server']['host'] = bind_host
    basic['models']['OlivOS_webUI']['server']['port'] = 20480
    basic_path = tmp_path / 'conf/basic.json'
    basic_path.parent.mkdir(parents=True, exist_ok=True)
    basic_path.write_text(json.dumps(basic), encoding='utf-8')
    return _make_settings_host(tmp_path, boot_config=basic, server_conf={'host': bind_host, 'port': 20480})


def test_local_proxy_switching_all_interfaces_to_loopback_needs_no_lockout_confirm(tmp_path):
    host = _make_bound_host(tmp_path, '0.0.0.0')
    try:
        test_client = host.app.test_client()
        test_client.environ_base['HTTP_X_AUTH_TOKEN'] = host.test_token
        rev = test_client.get(
            '/api/settings',
            headers={'Host': 'olivos-xiaofu.zgcwyg.cn'},
            environ_overrides={'REMOTE_ADDR': '127.0.0.1'},
        ).get_json()['revision']

        response = test_client.put(
            '/api/settings',
            headers={'Host': 'olivos-xiaofu.zgcwyg.cn'},
            environ_overrides={'REMOTE_ADDR': '127.0.0.1'},
            json={'revision': rev, 'changes': {'webui.host': '127.0.0.1'}},
        )
        assert response.status_code == 200
    finally:
        host.on_terminate()


def test_local_proxy_switching_loopback_to_lan_requires_lockout_confirm(tmp_path):
    host = _make_bound_host(tmp_path, '127.0.0.1')
    try:
        test_client = host.app.test_client()
        test_client.environ_base['HTTP_X_AUTH_TOKEN'] = host.test_token
        rev = test_client.get(
            '/api/settings',
            headers={'Host': 'olivos-xiaofu.zgcwyg.cn'},
            environ_overrides={'REMOTE_ADDR': '127.0.0.1'},
        ).get_json()['revision']

        response = test_client.put(
            '/api/settings',
            headers={'Host': 'olivos-xiaofu.zgcwyg.cn'},
            environ_overrides={'REMOTE_ADDR': '127.0.0.1'},
            json={
                'revision': rev,
                'changes': {'webui.host': '192.168.1.50'},
                'confirm_non_loopback': True,
                'confirm_warnings': True,
            },
        )
        assert response.status_code == 400
        assert 'confirm_remote_lockout' in response.get_json()['requires_confirm']
    finally:
        host.on_terminate()


def test_remote_proxy_switching_all_interfaces_to_loopback_requires_lockout_confirm(tmp_path):
    host = _make_bound_host(tmp_path, '0.0.0.0')
    try:
        test_client = host.app.test_client()
        test_client.environ_base['HTTP_X_AUTH_TOKEN'] = host.test_token
        headers = {'X-Forwarded-For': '203.0.113.9'}
        rev = test_client.get(
            '/api/settings',
            headers=headers,
            environ_overrides={'REMOTE_ADDR': '10.0.0.2'},
        ).get_json()['revision']

        response = test_client.put(
            '/api/settings',
            headers=headers,
            environ_overrides={'REMOTE_ADDR': '10.0.0.2'},
            json={'revision': rev, 'changes': {'webui.host': '127.0.0.1'}},
        )
        assert response.status_code == 400
        assert 'confirm_remote_lockout' in response.get_json()['requires_confirm']
    finally:
        host.on_terminate()


def test_handle_webui_forwards_startup_boot_config_before_account_fix(tmp_path, monkeypatch):
    config = copy.deepcopy(bootDataAPI._DEFAULT_CONF_SNAPSHOT)
    ctx = bootRuntimeAPI.BootContext(
        config=config,
        control=type('C', (), {'control_queue': queue.Queue()})(),
        queues={'web_rx': queue.Queue()},
    )
    # 模拟 accountFix 原地修改 ctx.config 后再初始化 WebUI
    ctx.config['models']['OlivOS_flask_post_rx']['server']['host'] = '0.0.0.0'
    ctx.procs['logger'] = object()
    captured = {}

    def fake_server(**kwargs):
        captured.update(kwargs)
        return object()

    with monkeypatch.context() as mp:
        mp.setattr(serverAPI, 'server', fake_server)
        mp.setattr(ctx, 'start_component', lambda *a, **kw: None)
        bootModelAPI.handle_webUI(ctx, {
            'name': 'web', 'interval': 0.02, 'dead_interval': 1,
            'rx_queue': 'web_rx', 'logger_proc': 'logger', 'server': {},
        }, 'threading')
    assert captured['boot_config']['models']['OlivOS_flask_post_rx']['server']['host'] == '0.0.0.0'
    assert captured['startup_boot_config']['models']['OlivOS_flask_post_rx']['server']['host'] == '127.0.0.1'

    host = make_host(
        root_path=tmp_path,
        rx_queue=queue.Queue(),
        control_queue=queue.Queue(),
        boot_config=ctx.config,
        startup_boot_config=ctx.startup_config,
        server_conf={},
    )
    try:
        test_client = host.app.test_client()
        test_client.environ_base['HTTP_X_AUTH_TOKEN'] = host.test_token
        payload = test_client.get('/api/settings').get_json()
        assert payload['items']['onebot_post.host']['effective'] == '0.0.0.0'
        assert payload['items']['onebot_post.host']['configured'] == '127.0.0.1'
        assert payload['items']['onebot_post.host']['auto_managed'] is True
        assert payload['items']['onebot_post.host']['pending_restart'] is False
    finally:
        host.on_terminate()
