import queue
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import OlivOS
from OlivOS.core.boot import bootLifecycleAPI as lifecycle


def context():
    control = SimpleNamespace(control_queue=queue.Queue(), packet=OlivOS.API.Control.packet)
    proc = SimpleNamespace(
        Proc_name='plugin', Proc_type='plugin', schedule_generation='generation',
        Proc_info=SimpleNamespace(rx_queue=queue.Queue(), dead_interval=2),
    )
    return SimpleNamespace(
        config={}, procs={'plugin': proc}, proc_handles={'plugin': Mock()}, control=control,
        instance_lifecycle=None, cancelled_instance_requests={}, retiring_plugins={}, instance_ready=False,
        initial_pending=set(), initial_plugins_ready={}, startup_failed=False,
        stop_component=Mock(),
    )


def test_unmanaged_restart_does_not_stop_plugins(monkeypatch):
    ctx = context()
    monkeypatch.setattr(lifecycle.booter, 'runtime_info', lambda: {'restart_supported': False})
    assert lifecycle.request(ctx, 'restart') is False
    assert ctx.procs['plugin'].Proc_info.rx_queue.empty()
    assert ctx.instance_lifecycle is None


def test_restart_does_not_wait_for_an_already_stopped_plugin(monkeypatch):
    ctx = context()
    ctx.proc_handles['plugin'].is_alive.return_value = False
    monkeypatch.setattr(lifecycle.booter, 'runtime_info', lambda: {'restart_supported': True})
    assert lifecycle.request(ctx, 'restart')
    assert ctx.instance_lifecycle['waiting'] == {}
    assert ctx.procs['plugin'].Proc_info.rx_queue.empty()
    ctx.stop_component.assert_called_once_with('plugin', timeout=0)


def test_restart_uses_existing_plugin_stop_contract(monkeypatch):
    ctx = context()
    monkeypatch.setattr(lifecycle.booter, 'runtime_info', lambda: {'restart_supported': True})
    assert lifecycle.request(ctx, 'restart', started_at=7)
    packet = ctx.procs['plugin'].Proc_info.rx_queue.get_nowait()
    assert packet.action == 'plugin_stop'
    assert packet.key['generation'] == 'generation'
    assert packet.key['started_at'] == 7
    assert packet.key['instance_request'] == ctx.instance_lifecycle['id']
    assert lifecycle.request(ctx, 'restart') is False


@pytest.mark.parametrize('operation', ['restart', 'update', 'stop'])
@pytest.mark.parametrize('component_interval,budget', [(1, 120), (60, 120), (300, 300)])
def test_instance_save_budget_does_not_use_short_component_dead_interval(
    monkeypatch, operation, component_interval, budget
):
    ctx = context()
    ctx.procs['plugin'].Proc_info.dead_interval = component_interval
    monkeypatch.setattr(lifecycle.booter, 'runtime_info', lambda: {
        'restart_supported': True, 'update_supported': True,
    })
    monkeypatch.setattr(lifecycle.booter, 'update_ready', lambda: True)
    monkeypatch.setattr(lifecycle.time, 'monotonic', lambda: 100)
    assert lifecycle.request(ctx, operation)
    pending = ctx.instance_lifecycle
    packet = ctx.procs['plugin'].Proc_info.rx_queue.get_nowait()
    assert pending['deadline'] == packet.key['instance_deadline'] == 100 + budget
    monkeypatch.setattr(lifecycle.time, 'monotonic', lambda: 102)
    lifecycle.tick(ctx)
    assert ctx.instance_lifecycle is pending
    assert ctx.cancelled_instance_requests == {}
    ctx.stop_component.assert_not_called()


@pytest.mark.parametrize('configured,budget', [
    ({'system': {'save_timeout': 45}}, 45),
    ({'system': {'save_timeout': 300}}, 300),
    ({'system': {'save_timeout': 0}}, 120),
    ({'system': {'save_timeout': -5}}, 120),
    ({'system': {'save_timeout': True}}, 120),
    ({'system': {'save_timeout': '60'}}, 120),
    ({'system': {'save_timeout': float('inf')}}, 120),
    ({'system': {'save_timeout': float('nan')}}, 120),
    ({'system': {'save_timeout': 10 ** 400}}, 120),
    ({'system': {}}, 120),
    ({}, 120),
    (None, 120),
])
def test_save_budget_uses_configured_timeout_with_default_fallback(monkeypatch, configured, budget):
    ctx = context()
    ctx.config = configured
    monkeypatch.setattr(lifecycle.booter, 'runtime_info', lambda: {'restart_supported': True})
    monkeypatch.setattr(lifecycle.time, 'monotonic', lambda: 100)
    assert lifecycle.request(ctx, 'restart')
    assert ctx.instance_lifecycle['deadline'] == 100 + max(budget, 2)


def test_instance_save_can_finish_after_thirty_seconds_with_default_budget(monkeypatch):
    ctx = context()
    loader = OlivOS.pluginAPI.shallow(
        Proc_name='plugin', enable_gui=False, rx_queue=queue.Queue(), control_queue=ctx.control.control_queue,
    )
    loader._schedule = Mock()
    loader._schedule.drain_state.return_value = ([], [])
    loader.database = Mock()
    ctx.procs['plugin'] = loader
    clock = [100]
    monkeypatch.setattr(lifecycle.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(lifecycle.booter, 'runtime_info', lambda: {'restart_supported': True})

    def save(*args, **kwargs):
        clock[0] += 45
        return []

    loader.run_plugin_func = Mock(side_effect=save)
    assert lifecycle.request(ctx, 'restart')
    loader._request_schedule_lifecycle('stop', loader.Proc_info.rx_queue.get_nowait().key)
    loader._advance_schedule_lifecycle()
    completion = ctx.control.control_queue.get_nowait()
    assert completion.action == 'plugin_lifecycle_complete'
    assert lifecycle.complete(ctx, completion)
    finish = Mock()
    monkeypatch.setattr(lifecycle, 'finish', finish)
    lifecycle.tick(ctx)
    finish.assert_called_once_with(ctx, ctx.instance_lifecycle)
    assert ctx.cancelled_instance_requests == {}
    loader.database.stop.assert_called_once()


def test_save_timeout_cancels_without_killing_waiting_plugin(monkeypatch):
    ctx = context()
    monkeypatch.setattr(lifecycle.booter, 'runtime_info', lambda: {'restart_supported': True})
    monkeypatch.setattr(lifecycle.time, 'monotonic', lambda: 1)
    cancel = Mock()
    monkeypatch.setattr(lifecycle.booter, 'cancel_update', cancel)
    assert lifecycle.request(ctx, 'restart')
    deadline = ctx.instance_lifecycle['deadline']
    monkeypatch.setattr(lifecycle.time, 'monotonic', lambda: deadline + 1)
    lifecycle.tick(ctx)
    assert ctx.instance_lifecycle is None
    ctx.stop_component.assert_not_called()
    assert ctx.cancelled_instance_requests


def test_stale_completion_never_terminates_new_generation():
    ctx = context()
    ctx.cancelled_instance_requests['old-request'] = {'plugin': 'generation'}
    packet = OlivOS.API.Control.packet('plugin_lifecycle_complete', {
        'name': 'plugin', 'generation': 'old-generation', 'operation': 'stop',
        'instance_request': 'old-request',
    })
    assert lifecycle.complete(ctx, packet)
    ctx.stop_component.assert_not_called()


def test_late_saved_plugin_is_recreated_after_cancel():
    ctx = context()
    ctx.cancelled_instance_requests['old-request'] = {'plugin': 'generation'}
    packet = OlivOS.API.Control.packet('plugin_lifecycle_complete', {
        'name': 'plugin', 'generation': 'generation', 'operation': 'stop',
        'instance_request': 'old-request',
    })
    assert lifecycle.complete(ctx, packet)
    ctx.stop_component.assert_called_once_with('plugin', timeout=3)
    assert ctx.control.control_queue.get_nowait().key == 'plugin'
    assert ctx.cancelled_instance_requests == {}


def test_core_ready_waits_for_plugin_and_webui(monkeypatch):
    ctx = context()
    ready = Mock()
    monkeypatch.setattr(lifecycle.booter, 'mark_ready', ready)
    lifecycle.tick(ctx)
    ready.assert_not_called()
    ctx.initial_plugins_ready['plugin'] = 'generation'
    lifecycle.tick(ctx)
    ready.assert_called_once()


def test_stop_request_promotes_existing_save_without_changing_id(monkeypatch):
    ctx = context()
    monkeypatch.setattr(lifecycle.booter, 'runtime_info', lambda: {'restart_supported': True})
    assert lifecycle.request(ctx, 'restart')
    pending = ctx.instance_lifecycle
    assert lifecycle.request(ctx, 'stop')
    assert ctx.instance_lifecycle is pending
    assert pending['operation'] == 'stop'
    assert ctx.procs['plugin'].Proc_info.rx_queue.qsize() == 1


def test_reloaded_plugin_generation_is_not_already_ready(monkeypatch):
    ctx = context()
    ctx.initial_plugins_ready['plugin'] = 'old-generation'
    ready = Mock()
    monkeypatch.setattr(lifecycle.booter, 'mark_ready', ready)
    lifecycle.tick(ctx)
    ready.assert_not_called()


def test_cleanup_error_still_exits_with_requested_reason(monkeypatch):
    ctx = context()
    ctx.stop_component.side_effect = OSError('cleanup failed')
    monkeypatch.setattr(lifecycle.OlivOS.bootAPI, 'kill_process_children', lambda parent: None)
    exits = []
    monkeypatch.setattr(lifecycle.booter, 'exit_reason', lambda reason: exits.append(reason))
    lifecycle.finish(ctx, {'operation': 'restart', 'started_at': 1})
    assert exits == ['restart']


def test_saved_plugin_is_not_recreated_before_its_old_process_exits(monkeypatch):
    ctx = context()
    monkeypatch.setattr(lifecycle.booter, 'runtime_info', lambda: {'restart_supported': True})
    assert lifecycle.request(ctx, 'restart')
    pending = ctx.instance_lifecycle
    ctx.stop_component.side_effect = TimeoutError('still alive')
    ctx.proc_handles['plugin'].is_alive.return_value = True
    packet = ctx.control.packet('plugin_lifecycle_complete', {
        'name': 'plugin', 'generation': 'generation', 'operation': 'stop', 'instance_request': pending['id'],
    })
    lifecycle.complete(ctx, packet)
    assert ctx.instance_lifecycle is None
    assert ctx.retiring_plugins == {'plugin': 'generation'}
    assert ctx.control.control_queue.empty()
    lifecycle.tick(ctx)
    assert ctx.control.control_queue.empty()
    ctx.proc_handles['plugin'].is_alive.return_value = False
    ctx.stop_component.side_effect = None
    lifecycle.tick(ctx)
    assert ctx.retiring_plugins == {}
    assert ctx.control.control_queue.get_nowait().key == 'plugin'


def test_irreversible_plugin_close_failure_cancels_and_recreates(monkeypatch):
    ctx = context()
    monkeypatch.setattr(lifecycle.booter, 'runtime_info', lambda: {'restart_supported': True})
    lifecycle.request(ctx, 'restart')
    request_id = ctx.instance_lifecycle['id']
    lifecycle.failed(ctx, {'name': 'plugin', 'generation': 'generation', 'operation': 'stop',
                           'instance_request': request_id, 'reason': 'close_failed'})
    assert ctx.instance_lifecycle is None
    assert ctx.control.control_queue.get_nowait().key == 'plugin'
    ctx.stop_component.assert_called_once_with('plugin', timeout=3)


def test_prepared_update_atomically_enters_saving_without_cancel_event(monkeypatch):
    from OlivOS.core.boot import bootControlAPI

    ctx = context()
    request = {'request_id': 'install', 'started_at': 123}
    ctx.update_preparing = request, threading.Event()
    monkeypatch.setattr(lifecycle.booter, '_RELEASE_TIMEOUT', 30)
    monkeypatch.setattr(lifecycle.booter, '_READY_TIMEOUT', 150)
    monkeypatch.setattr(lifecycle.booter, 'runtime_info', lambda: {'update_supported': True, 'recovery_timeout': 150})
    result = {'request': request, 'status': 'prepared', 'install_tag': '1.0.8'}
    bootControlAPI.dispatch(ctx, ctx.control.packet('update_prepare_done', result))
    assert ctx.instance_lifecycle['operation'] == 'update'
    assert ctx.update_preparing is None
    assert ctx.procs['plugin'].Proc_info.rx_queue.get_nowait().action == 'plugin_stop'
    event = ctx.control.control_queue.get_nowait().key['data']
    assert event['status'] == 'installing' and event['request_id'] == 'install'
    assert event['install_tag'] == '1.0.8' and event['recovery_timeout'] == 360


def test_restart_queued_while_update_prepares_does_not_replace_update_state():
    from OlivOS.core.boot import bootControlAPI

    ctx = context()
    ctx.update_preparing = {'request_id': 'install', 'started_at': 10, 'source': 'tray'}, threading.Event()
    web = SimpleNamespace(Proc_type='webUI', Proc_info=SimpleNamespace(rx_queue=queue.Queue()))
    ctx.procs['web'] = web
    lifecycle.publish(ctx, 'update', 'preparing', 10)
    assert web.Proc_info.rx_queue.get_nowait().key['data']['data']['source'] == 'tray'
    bootControlAPI.dispatch(ctx, ctx.control.packet('restart_total', {'started_at': 11}))
    event = web.Proc_info.rx_queue.get_nowait().key['data']['data']
    assert event == {'operation': 'restart', 'phase': 'cancelled', 'started_at': 11, 'reason': 'instance_busy'}
    assert web.instance_operation['operation'] == 'update' and web.instance_operation['phase'] == 'preparing'
    assert ctx.procs['plugin'].Proc_info.rx_queue.empty()


@pytest.mark.parametrize('status', ['cancelled', 'prepared', 'download_failed'])
def test_user_stop_waits_for_matching_update_worker_and_discards_late_result(monkeypatch, status):
    from OlivOS.core.boot import bootControlAPI

    ctx = context()
    request = {'request_id': 'tray-install', 'source': 'tray', 'started_at': 123.5}
    cancelled = threading.Event()
    ctx.update_preparing = request, cancelled
    web = SimpleNamespace(Proc_type='webUI', Proc_info=SimpleNamespace(rx_queue=queue.Queue()))
    ctx.procs['web'] = web
    discard = Mock()
    monkeypatch.setattr(OlivOS.updateAPI, 'cancel_prepared_update', discard)
    key = {'request_id': request['request_id'], 'started_at': request['started_at']}
    for stale in (None, {}, dict(key, request_id='old'), dict(key, started_at=122)):
        bootControlAPI.dispatch(ctx, ctx.control.packet('update_cancel', stale))
    assert not cancelled.is_set() and web.Proc_info.rx_queue.empty()

    for _ in range(2):
        bootControlAPI.dispatch(ctx, ctx.control.packet('update_cancel', key))
    assert cancelled.is_set() and ctx.update_preparing
    assert web.Proc_info.rx_queue.get_nowait().key['data']['data'] == dict(
        key, operation='update', phase='cancelling', reason=None)
    done = ctx.control.packet('update_prepare_done', {'request': request, 'status': status})
    bootControlAPI.dispatch(ctx, done)
    bootControlAPI.dispatch(ctx, done)
    assert discard.call_count == (1 if status == 'prepared' else 0)
    assert ctx.update_preparing is ctx.instance_lifecycle is None
    assert web.Proc_info.rx_queue.get_nowait().key['data']['data'] == dict(
        key, operation='update', phase='cancelled', reason='user_cancelled')
    assert web.Proc_info.rx_queue.empty() and ctx.control.control_queue.empty()
    assert ctx.procs['plugin'].Proc_info.rx_queue.empty()


@pytest.mark.parametrize('saved', [False, True])
def test_user_stop_during_update_save_restores_plugins_exactly_once(monkeypatch, saved):
    from OlivOS.core.boot import bootControlAPI

    ctx = context()
    ctx.procs['web'] = SimpleNamespace(Proc_type='webUI', Proc_info=SimpleNamespace(rx_queue=queue.Queue()))
    monkeypatch.setattr(lifecycle.booter, 'runtime_info', lambda: {'update_supported': True})
    discard = Mock()
    monkeypatch.setattr(lifecycle.booter, 'cancel_update', discard)
    key = {'request_id': 'install', 'started_at': 10}
    assert lifecycle.request(ctx, 'update', **key)
    pending = ctx.instance_lifecycle
    complete = ctx.control.packet('plugin_lifecycle_complete', {
        'name': 'plugin', 'generation': 'generation', 'operation': 'stop', 'instance_request': pending['id'],
    })
    if saved:
        lifecycle.complete(ctx, complete)
    bootControlAPI.dispatch(ctx, ctx.control.packet('update_cancel', dict(key, started_at=9)))
    assert ctx.instance_lifecycle is pending
    for _ in range(2):
        bootControlAPI.dispatch(ctx, ctx.control.packet('update_cancel', key))
    assert ctx.instance_lifecycle is None
    expected = dict(key, operation='update', phase='cancelled', reason='user_cancelled')
    assert ctx.procs['web'].instance_operation == expected
    if not saved:
        assert ctx.control.control_queue.empty()
        lifecycle.complete(ctx, complete)
    discard.assert_called_once_with()
    init = ctx.control.control_queue.get_nowait()
    assert (init.action, init.key) == ('init', 'plugin')
    assert not ctx.cancelled_instance_requests and ctx.control.control_queue.empty()


@pytest.mark.parametrize('operation,phase', [('stop', 'saving'), ('restart', 'saving'), ('update', 'stopping')])
def test_update_cancel_cannot_interrupt_other_operations_or_final_handoff(monkeypatch, operation, phase):
    from OlivOS.core.boot import bootControlAPI

    ctx = context()
    key = {'request_id': 'install', 'started_at': 10}
    ctx.instance_lifecycle = dict(key, operation=operation, phase=phase)
    cancel = Mock()
    monkeypatch.setattr(lifecycle, 'cancel', cancel)
    bootControlAPI.dispatch(ctx, ctx.control.packet('update_cancel', key))
    cancel.assert_not_called()


@pytest.mark.parametrize('user_stop', [False, True])
def test_stop_cancels_preparing_update_and_ignores_a_late_success(monkeypatch, user_stop):
    from OlivOS.core.boot import bootControlAPI

    ctx = context()
    request = {'request_id': 'install', 'started_at': 123}
    cancelled = threading.Event()
    ctx.update_preparing = request, cancelled
    web = SimpleNamespace(Proc_type='webUI', Proc_info=SimpleNamespace(rx_queue=queue.Queue()))
    ctx.procs['web'] = web
    cancel_prepared_update = Mock()
    monkeypatch.setattr(OlivOS.updateAPI, 'cancel_prepared_update', cancel_prepared_update)

    if user_stop:
        bootControlAPI.dispatch(ctx, ctx.control.packet('update_cancel', request))
        assert web.Proc_info.rx_queue.get_nowait().key['data']['data']['phase'] == 'cancelling'
    assert lifecycle.request(ctx, 'stop') and cancelled.is_set()
    event = web.Proc_info.rx_queue.get_nowait().key['data']['data']
    assert (event['operation'], event['phase'], event['started_at']) == ('update', 'cancelled', 123)
    assert event['request_id'] == 'install' and event['reason'] == 'stop_requested'
    assert web.instance_operation['operation'] == 'stop' and web.instance_operation['request_id'] == 'install'
    result = {'request': request, 'status': 'prepared', 'install_tag': '1.0.8'}
    bootControlAPI.dispatch(ctx, ctx.control.packet('update_prepare_done', result))
    cancel_prepared_update.assert_called_once_with()
    assert ctx.update_preparing is None and ctx.instance_lifecycle['operation'] == 'stop'
    assert web.instance_operation['operation'] == 'stop'
    assert ctx.control.control_queue.empty()


def test_fork_children_restore_original_signal_handlers(monkeypatch):
    ctx = context()
    handlers = []
    monkeypatch.setattr(lifecycle.signal, 'signal', lambda sig, handler: handlers.append((sig, handler)) or 0)
    registered = []
    monkeypatch.setattr(lifecycle.multiprocessing.util, 'register_after_fork',
                        lambda instance, callback: registered.append((instance, callback)))
    lifecycle.install_signals(ctx)
    assert registered == [(ctx, lifecycle.restore_worker_signals)]
    lifecycle.restore_worker_signals(ctx)
    assert handlers[-2:] == [(lifecycle.signal.SIGINT, 0), (lifecycle.signal.SIGTERM, 0)]


def test_instance_save_waits_for_existing_message_callbacks():
    from threading import Event, Thread

    loader = OlivOS.pluginAPI.shallow(
        enable_gui=False, rx_queue=queue.Queue(), control_queue=queue.Queue(), dead_interval=5,
    )
    loader._schedule = Mock()
    loader._schedule.drain_state.return_value = ([], [])
    loader._schedule.running_tasks.return_value = []
    loader.run_plugin_func = Mock(return_value=[])
    loader.database = Mock()
    release = Event()
    thread = Thread(target=lambda: release.wait(5))
    loader._message_threads.add(thread)
    thread.start()
    try:
        loader._request_schedule_lifecycle('stop', {
            'generation': loader.schedule_generation, 'instance_request': 'instance-test',
            'instance_deadline': lifecycle.time.monotonic() + 5,
        })
        assert loader._advance_schedule_lifecycle() is None
        loader.run_plugin_func.assert_not_called()
        release.set()
        thread.join(2)
        loader._advance_schedule_lifecycle()
        loader.run_plugin_func.assert_called_once_with(None, 'save', return_errors=True)
        loader.database.stop.assert_called_once()
    finally:
        release.set()
        thread.join(2)


def test_expired_instance_request_never_starts_save():
    loader = OlivOS.pluginAPI.shallow(enable_gui=False, rx_queue=queue.Queue(), control_queue=queue.Queue())
    loader._schedule = Mock()
    loader._schedule.running_tasks.return_value = []
    loader.run_plugin_func = Mock()
    loader._request_schedule_lifecycle('stop', {
        'generation': loader.schedule_generation, 'instance_request': 'expired',
        'instance_deadline': lifecycle.time.monotonic() - 1,
    })
    assert loader._schedule_lifecycle is None
    loader._schedule.close_gate.assert_not_called()
    loader.run_plugin_func.assert_not_called()
    result = loader.Proc_info.control_queue.get_nowait()
    assert result.action == 'plugin_lifecycle_rejected'
    assert result.key['instance_request'] == 'expired'


def test_lost_update_helper_cancels_before_stopping_plugins(monkeypatch):
    ctx = context()
    monkeypatch.setattr(lifecycle.booter, 'runtime_info', lambda: {'update_supported': True})
    monkeypatch.setattr(lifecycle.booter, 'update_ready', lambda: False)
    monkeypatch.setattr(lifecycle.booter, 'cancel_update', Mock())
    assert lifecycle.request(ctx, 'update')
    lifecycle.tick(ctx)
    assert ctx.instance_lifecycle is None
    ctx.stop_component.assert_not_called()
    assert ctx.cancelled_instance_requests


@pytest.mark.parametrize('action', ['restart', 'update'])
def test_rejected_save_cancels_instance_operation(monkeypatch, action):
    ctx = context()
    monkeypatch.setattr(lifecycle.booter, 'runtime_info', lambda: {
        'restart_supported': True, 'update_supported': True,
    })
    monkeypatch.setattr(lifecycle.booter, 'cancel_update', Mock())
    assert lifecycle.request(ctx, action)
    pending = ctx.instance_lifecycle
    assert lifecycle.reject(ctx, {'name': 'plugin', 'generation': 'generation',
                                  'instance_request': pending['id'], 'reason': 'save_failed'})
    assert ctx.instance_lifecycle is None
    ctx.stop_component.assert_not_called()
