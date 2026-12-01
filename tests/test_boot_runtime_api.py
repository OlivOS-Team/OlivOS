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
