import queue
from types import SimpleNamespace

import pytest

from OlivOS.nativeGUI import nativeWinUIAPI
from OlivOS.webUI import pageAPI
from webui_test_support import make_host


@pytest.fixture
def host(tmp_path):
    instance = make_host(root_path=tmp_path, control_queue=queue.Queue())
    yield instance
    instance.on_terminate()


def test_restart_route_requires_authentication(host):
    assert host.app.test_client().post('/api/restart').status_code == 401
    assert host.Proc_info.control_queue.empty()


def test_restart_route_rejects_unmanaged_instance(host, monkeypatch):
    monkeypatch.setattr(pageAPI.olivos_booter, 'runtime_info', lambda: {'restart_supported': False})
    result = host.app.test_client().post('/api/restart', headers={'X-Auth-Token': host.test_token})
    assert result.status_code == 409
    assert result.json['code'] == 'restart_unsupported'
    assert host.Proc_info.control_queue.empty()


def test_restart_route_queues_once_and_rejects_duplicate(host, monkeypatch):
    monkeypatch.setattr(pageAPI.olivos_booter, 'runtime_info', lambda: {
        'restart_supported': True, 'ready': True, 'recovery_timeout': pageAPI.olivos_booter._READY_TIMEOUT,
    })
    client = host.app.test_client()
    headers = {'X-Auth-Token': host.test_token}
    result = client.post('/api/restart', headers=headers)
    assert result.status_code == 202
    packet = host.Proc_info.control_queue.get_nowait()
    assert packet.action == 'restart_total'
    assert packet.key['started_at'] == result.json['started_at']
    assert client.post('/api/restart', headers=headers).json['code'] == 'instance_busy'
    assert host.Proc_info.control_queue.empty()


@pytest.mark.parametrize('configured,interval,budget', [(300, 2, 300), (45, 180, 180), (0, 1, 120)])
def test_status_and_restart_return_effective_backend_budgets(host, monkeypatch, configured, interval, budget):
    from OlivOS.core.boot import bootLifecycleAPI

    host.boot_config = {'system': {'save_timeout': configured}}
    host.runtime['protocol'] = SimpleNamespace(account_activity=lambda: {})
    host.runtime['plugin'] = SimpleNamespace(
        Proc_type='plugin', Proc_info=SimpleNamespace(dead_interval=interval),
    )
    monkeypatch.setattr(pageAPI.olivos_booter, '_READY_TIMEOUT', 7.5)
    monkeypatch.setattr(pageAPI.olivos_booter, '_RELEASE_TIMEOUT', 30)
    monkeypatch.setattr(pageAPI.olivos_booter, '_core_context', lambda: {
        'ready': True, 'manifest': {'update_supported': False, 'id': 'fixture'},
    })
    client = host.app.test_client()
    headers = {'X-Auth-Token': host.test_token}
    status = client.get('/api/status', headers=headers).json['instance']
    result = client.post('/api/restart', headers=headers)

    assert result.status_code == 202
    assert status['save_timeout'] == result.json['save_timeout'] == budget
    assert status['recovery_timeout'] == result.json['recovery_timeout'] == 7.5
    assert status['update_recovery_timeout'] == 75
    assert status['save_timeout'] == bootLifecycleAPI.save_budget(host.boot_config, host.runtime.values())
    assert host.Proc_info.control_queue.get_nowait().action == 'restart_total'


def test_health_instance_id_changes_without_reusing_browser_credentials(host, tmp_path):
    restarted = make_host(root_path=tmp_path, control_queue=queue.Queue())
    try:
        before = host.app.test_client().get('/api/health').json
        after = restarted.app.test_client().get('/api/health').json
        assert before['instance_id'] != after['instance_id']
        assert restarted.app.test_client().get('/api/status', headers={
            'X-Auth-Token': host.test_token,
        }).status_code == 401
    finally:
        restarted.on_terminate()


def test_native_restart_confirmation_stays_on_ui_queue(monkeypatch):
    dock = nativeWinUIAPI.dock.__new__(nativeWinUIAPI.dock)
    dock.Proc_info = SimpleNamespace(rx_queue=queue.Queue(), control_queue=queue.Queue())
    dock.UIObject = {'main_tk': object()}
    dock.sendOlivOSRestart()
    packet = dock.Proc_info.rx_queue.get_nowait()
    assert packet.key['data']['action'] == 'restart_confirm'
    assert dock.Proc_info.control_queue.empty()
    monkeypatch.setattr(
        nativeWinUIAPI.olivos_booter, 'runtime_info', lambda: {'restart_supported': True, 'ready': True},
    )
    monkeypatch.setattr(nativeWinUIAPI.tkinter.messagebox, 'askyesno', lambda *args, **kwargs: True)
    dock.confirmOlivOSRestart()
    assert dock.Proc_info.control_queue.get_nowait().action == 'restart_total'
