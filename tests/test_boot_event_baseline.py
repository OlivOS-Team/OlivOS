"""阶段 0：system.event / system.type_event 的事件扇出基线。"""

import json

import pytest

import OlivOS
from boot_runtime_support import install_boot_harness


def _run_with_extras(harness, tmp_path, extras):
    basic = tmp_path / 'basic.json'
    patch = tmp_path / 'patch.json'
    basic.write_text(json.dumps(harness.config), encoding='utf-8')
    patch.write_text('{}', encoding='utf-8')
    harness.control_queue.after_gets[len(harness.config['system']['init'])] = extras
    with pytest.raises(KeyboardInterrupt):
        OlivOS.bootAPI.Entity(basic_conf=str(basic), patch_conf=str(patch)).start()


def _add_account_model(harness, name, path):
    harness.config['models'][name] = {
        'enable': True,
        'name': name,
        'type': 'account_config_safe',
        'logger_proc': 'logger',
        'data': {'path': path},
    }


def test_system_event_emits_init_in_config_order(monkeypatch, tmp_path):
    harness = install_boot_harness(monkeypatch)
    _add_account_model(harness, 'event_a', './conf/a.json')
    _add_account_model(harness, 'event_b', './conf/b.json')
    harness.config['system']['event'] = {'ready': ['event_a', 'event_b']}

    _run_with_extras(harness, tmp_path, [
        harness.packet('call_system_event', {'action': ['ready']}),
    ])

    paths = [path for path, _logger, _safe in harness.account_calls]
    assert paths[-2:] == ['./conf/a.json', './conf/b.json']


def test_unknown_system_event_is_a_no_op(monkeypatch, tmp_path):
    harness = install_boot_harness(monkeypatch)
    harness.config['system']['event'] = {'ready': ['accounts']}

    _run_with_extras(harness, tmp_path, [
        harness.packet('call_system_event', {'action': ['missing']}),
    ])

    assert len(harness.account_calls) == 1


def test_type_event_emits_stop_type_for_configured_type(monkeypatch, tmp_path):
    harness = install_boot_harness(monkeypatch)
    link_name = 'link=' + harness.bot.hash
    harness.config['system']['type_event'] = {'shutdown': ['onebotV11_link']}

    _run_with_extras(harness, tmp_path, [
        harness.packet('call_system_stop_type_event', {'action': ['shutdown']}),
    ])

    assert link_name in harness.records['terminated']
