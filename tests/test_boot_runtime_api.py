"""阶段 B2a：BootContext 与队列创建基线。"""

import json
from types import SimpleNamespace

import pytest

import OlivOS
from OlivOS.core.boot import bootRuntimeAPI
from boot_runtime_support import install_boot_harness


def test_create_queues_preserves_config_order(monkeypatch):
    created = []

    class FakeQueue(object):
        pass

    def queue_factory():
        queue_obj = FakeQueue()
        created.append(queue_obj)
        return queue_obj

    monkeypatch.setattr(bootRuntimeAPI.multiprocessing, 'Queue', queue_factory)
    messages = []
    config = {'queue': ['control', 'rx', 'tx']}

    queues = bootRuntimeAPI.create_queues(config, preload_print=messages.append)

    assert list(queues) == ['control', 'rx', 'tx']
    assert [queues[name] for name in queues] == created
    assert messages == [
        'generate queue from config ... ',
        'generate [control] queue ...',
        'generate [control] queue ... done',
        'generate [rx] queue ...',
        'generate [rx] queue ... done',
        'generate [tx] queue ...',
        'generate [tx] queue ... done',
        'generate queue from config ... all done',
    ]


def test_boot_context_exposes_identity_and_lookups():
    config = {'models': {'logger': {'type': 'logger'}}}
    control = SimpleNamespace()
    queues = {'control': object()}
    ctx = bootRuntimeAPI.BootContext(config=config, control=control, queues=queues)
    logger = object()
    ctx.procs['logger'] = logger

    assert ctx.models is config['models']
    assert ctx.control is control
    assert ctx.queues is queues
    assert ctx.model('logger') is config['models']['logger']
    assert ctx.logger_for({'logger_proc': 'logger'}) is logger
    assert ctx.queue('control') is queues['control']
    assert ctx.proc('logger') is logger
    assert ctx.proc('missing') is None


def test_boot_context_sync_runtime_updates_fields():
    ctx = bootRuntimeAPI.BootContext(
        config={'models': {}}, control=SimpleNamespace(), queues={})
    accounts = {'a': object()}
    plugins = {'p': object()}
    logger = object()
    packet = object()

    ctx.sync_runtime(
        account_bot_info_dict=accounts,
        plugin_bot_info_dict=plugins,
        logger_proc=logger,
        schedule_status_packet=packet,
    )

    assert ctx.account_bot_info_dict is accounts
    assert ctx.plugin_bot_info_dict is plugins
    assert ctx.logger_proc is logger
    assert ctx.schedule_status_packet is packet


def test_boot_context_monitor_uses_proc_dict_identity(monkeypatch):
    ctx = bootRuntimeAPI.BootContext(
        config={'models': {}}, control=SimpleNamespace(), queues={})
    calls = []
    monkeypatch.setattr(OlivOS.bootAPI, 'bootMonitor', lambda varDict: calls.append(varDict))

    ctx.monitor()

    assert calls == [{'Proc_dict': ctx.procs}]


def test_entity_start_monitors_through_context(monkeypatch, tmp_path):
    harness = install_boot_harness(monkeypatch)
    calls = []
    monkeypatch.setattr(
        OlivOS.bootAPI,
        'bootMonitor',
        lambda varDict: calls.append(varDict),
    )
    basic = tmp_path / 'basic.json'
    patch = tmp_path / 'patch.json'
    basic.write_text(json.dumps(harness.config), encoding='utf-8')
    patch.write_text('{}', encoding='utf-8')

    with pytest.raises(KeyboardInterrupt):
        OlivOS.bootAPI.Entity(basic_conf=str(basic), patch_conf=str(patch)).start()

    assert calls
    assert 'Proc_dict' in calls[0]
    assert 'logger' in calls[0]['Proc_dict']


def test_resolve_proc_mode_matches_existing_rules():
    ctx = bootRuntimeAPI.BootContext(
        config={'system': {'proc_mode': 'auto'}, 'models': {}},
        control=SimpleNamespace(), queues={})

    assert ctx.resolve_proc_mode({'type': 'custom'}) == 'threading'
    assert ctx.resolve_proc_mode({'type': 'custom', 'proc_mode': 'processing'}) == 'processing'
    assert ctx.resolve_proc_mode({'type': 'custom', 'proc_mode': 'webUI'}) == 'threading'
    assert ctx.resolve_proc_mode({'type': 'plugin', 'proc_mode': 'threading'}) == 'processing'
    assert ctx.resolve_proc_mode({'type': 'statistics', 'proc_mode': 'processing'}) == 'threading'
    assert ctx.resolve_proc_mode({'type': 'webUI', 'proc_mode': 'processing'}) == 'threading'
    assert ctx.resolve_proc_mode({'type': 'webview_page', 'proc_mode': 'auto'}) == 'processing'
    assert ctx.resolve_proc_mode({'type': 'tx_turingTest_webview_page'}) == 'processing'
    assert ctx.resolve_proc_mode(None, default='custom-default') == 'custom-default'


def test_start_component_registers_proc_handle_and_record():
    from boot_runtime_support import FakeProc

    records = {
        'instances': [], 'constructed': [], 'started': [], 'terminated': [],
        'parent_terminated': [], 'logs': [], 'lifecycle': [],
    }
    ctx = bootRuntimeAPI.BootContext(
        config={'system': {'proc_mode': 'auto'}, 'models': {}},
        control=SimpleNamespace(), queues={})
    proc = FakeProc(Proc_name='target', Proc_type='custom', _records=records)

    handle = ctx.start_component(
        'target', proc, model_conf={'type': 'custom', 'proc_mode': 'processing'})

    assert ctx.procs['target'] is proc
    assert ctx.proc_handles['target'] is handle
    assert ctx.components['target']['proc'] is proc
    assert ctx.components['target']['handle'] is handle
    assert ctx.components['target']['mode'] == 'processing'
    assert ctx.components['target']['controllable'] is True
    assert records['started'] == [('target', 'processing')]
    assert ctx.component_state('target') == 'running'


def test_stop_component_wraps_boot_helper_and_removes_record():
    from boot_runtime_support import FakeProc

    records = {
        'instances': [], 'constructed': [], 'started': [], 'terminated': [],
        'parent_terminated': [], 'logs': [], 'lifecycle': [],
    }
    ctx = bootRuntimeAPI.BootContext(
        config={'system': {'proc_mode': 'auto'}, 'models': {}},
        control=SimpleNamespace(), queues={})
    proc = FakeProc(Proc_name='target', Proc_type='custom', _records=records)
    ctx.start_component('target', proc, mode='threading')

    assert ctx.stop_component('target') is True
    assert ctx.procs == {}
    assert ctx.proc_handles == {}
    assert ctx.components == {}
    assert records['terminated'] == ['target']
    assert ctx.component_state('target') == 'absent'


def test_start_auxiliary_task_records_non_controllable_component():
    ctx = bootRuntimeAPI.BootContext(
        config={'models': {}}, control=SimpleNamespace(), queues={})
    called = []

    thread = ctx.start_auxiliary_task('task', lambda value: called.append(value), args=(42,))
    thread.join(timeout=1)

    assert called == [42]
    assert 'task' not in ctx.procs
    assert ctx.components['task']['proc'] is None
    assert ctx.components['task']['controllable'] is False
    assert ctx.components['task']['mode'] == 'threading'
    assert ctx.component_state('task') == 'absent'


def test_monitor_does_not_include_auxiliary_tasks(monkeypatch):
    ctx = bootRuntimeAPI.BootContext(
        config={'models': {}}, control=SimpleNamespace(), queues={})
    ctx.start_auxiliary_task('task', lambda: None).join(timeout=1)
    calls = []
    monkeypatch.setattr(OlivOS.bootAPI, 'bootMonitor', lambda varDict: calls.append(varDict))

    ctx.monitor()

    assert calls == [{'Proc_dict': ctx.procs}]
    assert 'task' not in calls[0]['Proc_dict']
