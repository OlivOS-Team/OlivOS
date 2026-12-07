"""阶段 0：控制循环 action 的行为基线。

覆盖现有 test_boot_runtime 未直接断言的 action：restart_do、
plugin_lifecycle_complete、stop_force、stop_type_force 以及按需创建 webview page。
"""

import json
from types import SimpleNamespace

import pytest

import OlivOS
from boot_runtime_support import install_boot_harness, make_proc_factory


def _patch_optional_module(monkeypatch, module_name, attr_name, value):
    '''按需创建 Windows 专属模块替身，使控制分支可在非 Windows 上验证。'''
    module = getattr(OlivOS, module_name, None)
    if module is None:
        module = SimpleNamespace()
        monkeypatch.setattr(OlivOS, module_name, module, raising=False)
    monkeypatch.setattr(module, attr_name, value, raising=False)


def _write_config(harness, tmp_path):
    basic = tmp_path / 'basic.json'
    patch = tmp_path / 'patch.json'
    basic.write_text(json.dumps(harness.config), encoding='utf-8')
    patch.write_text('{}', encoding='utf-8')
    return str(basic), str(patch)


def _run_with_extras(harness, tmp_path, extras, no_gui=False):
    # 控制循环按 type 遍历模型；共享夹具里的 OlivOS_account_config 是精简 stub。
    # 只在需要遍历全部模型的控制分支测试中补齐 type，避免改变共享夹具行为。
    harness.config['models']['OlivOS_account_config'].setdefault('type', 'account_config')
    basic, patch = _write_config(harness, tmp_path)
    harness.control_queue.after_gets[len(harness.config['system']['init'])] = extras
    with pytest.raises(KeyboardInterrupt):
        OlivOS.bootAPI.Entity(basic_conf=basic, patch_conf=patch, no_gui=no_gui).start()


def test_restart_do_plugin_requests_lifecycle_and_reinitializes(monkeypatch, tmp_path):
    harness = install_boot_harness(monkeypatch)
    _run_with_extras(harness, tmp_path, [
        harness.packet('restart_do', {
            'name': 'plugin',
            'operation': 'restart',
            'generation': 'generation-1',
            'started_at': 1,
        }),
    ])

    assert 'plugin' in harness.records['terminated']
    assert [name for name, _mode in harness.records['started']].count('plugin') == 2


def test_plugin_lifecycle_complete_stop_removes_plugin(monkeypatch, tmp_path):
    harness = install_boot_harness(monkeypatch)
    _run_with_extras(harness, tmp_path, [
        harness.packet('plugin_lifecycle_complete', {
            'name': 'plugin',
            'operation': 'stop',
            'generation': 'generation-1',
        }),
    ])

    assert 'plugin' in harness.records['terminated']
    assert [name for name, _mode in harness.records['started']].count('plugin') == 1


def test_stop_force_stops_plugin(monkeypatch, tmp_path):
    harness = install_boot_harness(monkeypatch)
    _run_with_extras(harness, tmp_path, [harness.packet('stop_force', 'plugin')])

    assert 'plugin' in harness.records['terminated']


def test_stop_type_force_stops_all_matching_components(monkeypatch, tmp_path):
    harness = install_boot_harness(monkeypatch)
    link_name = 'link=' + harness.bot.hash
    _run_with_extras(harness, tmp_path, [harness.packet('stop_type_force', 'onebotV11_link')])

    assert link_name in harness.records['terminated']


def test_init_type_open_webview_page_creates_page(monkeypatch, tmp_path):
    harness = install_boot_harness(monkeypatch)
    harness.config['models']['page'] = {
        'enable': True,
        'name': 'page',
        'type': 'webview_page',
        'interval': 0.001,
        'dead_interval': 0.01,
        'logger_proc': 'logger',
        'control_queue': 'control',
    }
    _patch_optional_module(
        monkeypatch, 'webviewUIAPI', 'page', make_proc_factory('webview_page', harness.records))
    monkeypatch.setattr(OlivOS.bootControlAPI.platform, 'system', lambda: 'Windows')
    _run_with_extras(harness, tmp_path, [
        harness.packet('init_type_open_webview_page', {
            'target': {'action': 'init', 'name': 'page1'},
            'data': {'title': 'Fixture', 'url': 'http://127.0.0.1/'},
        }),
    ])

    assert ('webview_page', 'page+page1') in harness.records['constructed']
    assert ('page+page1', 'processing') in harness.records['started']


def test_init_type_open_tx_turing_test_page_creates_page(monkeypatch, tmp_path):
    harness = install_boot_harness(monkeypatch)
    harness.config['models']['txpage'] = {
        'enable': True,
        'name': 'txpage',
        'type': 'tx_turingTest_webview_page',
        'interval': 0.001,
        'dead_interval': 0.01,
        'logger_proc': 'logger',
        'control_queue': 'control',
    }
    _patch_optional_module(
        monkeypatch, 'libEXEModelAPI', 'txTuringTestPage',
        make_proc_factory('tx_turingTest_webview_page', harness.records))
    monkeypatch.setattr(OlivOS.bootControlAPI.platform, 'system', lambda: 'Windows')
    _run_with_extras(harness, tmp_path, [
        harness.packet('init_type_open_tx_turingTest_webview_page', {
            'target': {'action': 'init', 'name': 'page2'},
            'data': {'title': 'Fixture', 'url': 'http://127.0.0.1/'},
        }),
    ])

    assert ('tx_turingTest_webview_page', 'txpage+page2') in harness.records['constructed']
    assert ('txpage+page2', 'processing') in harness.records['started']


def test_complete_plugin_lifecycle_uses_context_stop_seam():
    from types import SimpleNamespace
    from OlivOS.core.boot import bootRuntimeAPI
    from boot_runtime_support import FakeProc

    records = {
        'instances': [], 'constructed': [], 'started': [], 'terminated': [],
        'parent_terminated': [], 'logs': [], 'lifecycle': [],
    }
    ctx = bootRuntimeAPI.BootContext(
        config={'models': {}}, control=SimpleNamespace(), queues={})
    proc = FakeProc(Proc_name='plugin', Proc_type='plugin', _records=records)
    ctx.start_component('plugin', proc, mode='processing')
    packet = SimpleNamespace(action='plugin_lifecycle_complete', key={
        'name': 'plugin',
        'operation': 'stop',
        'generation': 'generation-1',
    })

    assert OlivOS.bootAPI.complete_plugin_lifecycle(
        packet, ctx.procs, ctx.proc_handles, ctx=ctx) == 'stop'
    assert 'plugin' not in ctx.procs
    assert 'plugin' not in ctx.components
    assert records['terminated'] == ['plugin']


def test_init_type_open_webview_page_is_skipped_with_no_gui(monkeypatch, tmp_path):
    harness = install_boot_harness(monkeypatch)
    harness.config['models']['page'] = {
        'enable': True,
        'name': 'page',
        'type': 'webview_page',
        'interval': 0.001,
        'dead_interval': 0.01,
        'logger_proc': 'logger',
        'control_queue': 'control',
    }
    _patch_optional_module(
        monkeypatch, 'webviewUIAPI', 'page', make_proc_factory('webview_page', harness.records))
    monkeypatch.setattr(OlivOS.bootControlAPI.platform, 'system', lambda: 'Windows')
    _run_with_extras(harness, tmp_path, [
        harness.packet('init_type_open_webview_page', {
            'target': {'action': 'init', 'name': 'page1'},
            'data': {'title': 'Fixture', 'url': 'http://127.0.0.1/'},
        }),
    ], no_gui=True)

    assert not any(name.startswith('page+') for _kind, name in harness.records['constructed'])


def test_init_type_open_tx_turing_page_is_skipped_with_no_gui(monkeypatch, tmp_path):
    harness = install_boot_harness(monkeypatch)
    harness.config['models']['txpage'] = {
        'enable': True,
        'name': 'txpage',
        'type': 'tx_turingTest_webview_page',
        'interval': 0.001,
        'dead_interval': 0.01,
        'logger_proc': 'logger',
        'control_queue': 'control',
    }
    _patch_optional_module(
        monkeypatch, 'libEXEModelAPI', 'txTuringTestPage',
        make_proc_factory('tx_turingTest_webview_page', harness.records))
    monkeypatch.setattr(OlivOS.bootControlAPI.platform, 'system', lambda: 'Windows')
    _run_with_extras(harness, tmp_path, [
        harness.packet('init_type_open_tx_turingTest_webview_page', {
            'target': {'action': 'init', 'name': 'page2'},
            'data': {'title': 'Fixture', 'url': 'http://127.0.0.1/'},
        }),
    ], no_gui=True)

    assert not any(name.startswith('txpage+') for _kind, name in harness.records['constructed'])


def test_open_webview_page_forum_or_disabled_forward_does_not_open_in_webui(monkeypatch):
    from types import SimpleNamespace
    from OlivOS.core.boot import bootControlAPI, bootRuntimeAPI

    consumed = []

    class FakeWebUI:
        Proc_type = 'webUI'

        def consume(self, packet):
            consumed.append(packet)

    ctx = bootRuntimeAPI.BootContext(
        config={'models': {}},
        control=SimpleNamespace(packet=lambda action, key: SimpleNamespace(action=action, key=key)),
        queues={},
    )
    ctx.procs['webui'] = FakeWebUI()
    monkeypatch.setattr(bootControlAPI.platform, 'system', lambda: 'Linux')

    # 托盘打开论坛或显式关闭 forward_webui 时，绝不转发到 WebUI 沙箱。
    bootControlAPI.handle_open_webview_page(ctx, SimpleNamespace(key={
        'target': {'action': 'init', 'name': 'forum_page'},
        'data': {'title': 'OlivOS Forum', 'url': 'https://forum.olivos.run/'},
    }))
    bootControlAPI.handle_open_webview_page(ctx, SimpleNamespace(key={
        'target': {'action': 'init', 'name': 'custom_page'},
        'data': {'title': 'Local', 'url': 'https://example.invalid/', 'forward_webui': False},
    }))
    assert consumed == []

    # 普通插件页面请求保持原有转发行为。
    bootControlAPI.handle_open_webview_page(ctx, SimpleNamespace(key={
        'target': {'action': 'init', 'name': 'plugin_page'},
        'data': {'title': 'Plugin', 'url': 'https://example.invalid/plugin'},
    }))
    assert len(consumed) == 1
    assert consumed[0].action == 'send'
    assert consumed[0].key['data'] == {
        'title': 'Plugin',
        'url': 'https://example.invalid/plugin',
        'action': 'webui_open_page',
    }
