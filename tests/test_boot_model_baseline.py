"""阶段 0：45 个模型 type 的启动装配基线。

每个用例只启动目标模型（外加 logger 与账号读取），用假服务器/假进程记录：
- 目标组件是否启动、Proc 名、启动模式；
- 线程/进程外的辅助任务是否按预期触发；
- 一次性步骤是否执行、且没有误创建组件。

不依赖真实账号、网络、端口或外部程序。
"""

import json
import os
import platform
import sys
import time
from types import SimpleNamespace

import pytest

import OlivOS
from boot_runtime_support import (
    FakeControl,
    FakeRuntimeRecords,
    MemoryQueue,
    Packet,
    ScriptedControlQueue,
    make_proc_factory,
)
from test_boot_contract_matrix import MODEL_CONTRACT_CASES


BOT_SPECS = {
    'terminal_link': ('terminal_link', 'default', 'websocket'),
    'post': ('onebot', 'default', 'post'),
    'onebotV11_host': ('onebot', 'default', 'websocket_host'),
    'onebotV11_link': ('onebot', 'default', 'websocket'),
    'onebotV12_link': ('onebot', 'onebotV12', 'websocket'),
    'milky_auto': ('onebot', 'milky_default', 'auto'),
    'qqRed_link': ('onebot', 'red', 'websocket'),
    'dingtalk_link': ('dingtalk_link', 'default', 'websocket'),
    'qqGuild_link': ('qqGuild_link', 'default', 'websocket'),
    'qqGuildv2_link': ('qqGuildv2_link', 'default', 'websocket'),
    'qqGuildv2_webhook': ('qqGuildv2_link', 'default', 'webhook'),
    'discord_link': ('discord_link', 'default', 'websocket'),
    'kaiheila_link': ('kaiheila_link', 'default', 'websocket'),
    'xiaoheihe_link': ('xiaoheihe_link', 'default', 'websocket'),
    'mhyVila_link': ('mhyVila_link', 'default', 'websocket'),
    'biliLive_link': ('biliLive_link', 'default', 'websocket'),
    'hackChat_link': ('hackChat_link', 'default', 'websocket'),
    'OPQBot_link': ('onebot', 'opqbot_default', 'websocket'),
    'telegram_poll': ('telegram_poll', 'default', 'poll'),
    'fanbook_poll': ('fanbook_poll', 'default', 'poll'),
    'dodo_link': ('dodo_link', 'default', 'websocket'),
    'dodo_poll': ('dodo_poll', 'default', 'poll'),
}

SERVER_PATCHES = (
    ('onebotV11LinkServerAPI', 'server', 'onebotV11_link'),
    ('onebotV11HostServerAPI', 'server', 'onebotV11_host'),
    ('onebotV12LinkServerAPI', 'server', 'onebotV12_link'),
    ('milkyAutoServerAPI', 'server', 'milky_auto'),
    ('qqRedLinkServerAPI', 'server', 'qqRed_link'),
    ('dingtalkLinkServerAPI', 'server', 'dingtalk_link'),
    ('flaskServerAPI', 'server', 'post'),
    ('qqGuildLinkServerAPI', 'server', 'qqGuild_link'),
    ('qqGuildv2LinkServerAPI', 'server', 'qqGuildv2_link'),
    ('qqGuildv2WebhookServerAPI', 'server', 'qqGuildv2_webhook'),
    ('discordLinkServerAPI', 'server', 'discord_link'),
    ('kaiheilaLinkServerAPI', 'server', 'kaiheila_link'),
    ('xiaoheiheLinkServerAPI', 'server', 'xiaoheihe_link'),
    ('mhyVilaLinkServerAPI', 'server', 'mhyVila_link'),
    ('biliLiveLinkServerAPI', 'server', 'biliLive_link'),
    ('hackChatLinkServerAPI', 'server', 'hackChat_link'),
    ('OPQBotLinkServerAPI', 'server', 'OPQBot_link'),
    ('telegramPollServerAPI', 'server', 'telegram_poll'),
    ('fanbookPollServerAPI', 'server', 'fanbook_poll'),
    ('dodoLinkServerAPI', 'server', 'dodo_link'),
    ('dodoPollServerAPI', 'server', 'dodo_poll'),
    ('dodobotEAServerAPI', 'server', 'dodobot_ea'),
    ('dodobotEATXAPI', 'server', 'dodobot_ea_tx'),
    ('virtualTerminalLinkServerAPI', 'server', 'terminal_link'),
)

AUX_TARGETS = (
    ('libEXEModelAPI', 'startGoCqhttpLibExeModel'),
    ('libWQEXEModelAPI', 'startWalleQLibExeModel'),
    ('libCWCBEXEModelAPI', 'startCWCBQLibExeModel'),
    ('libOPQBotEXEModelAPI', 'startOPQBotLibExeModel'),
    ('libNapCatEXEModelAPI', 'startNapCatLibExeModel'),
    ('libAstralQsignEXEModelAPI', 'startAstralQsignLibExeModel'),
    ('updateAPI', 'OlivOSUpdateGet'),
)


def _bot_for(model_type):
    spec = BOT_SPECS.get(model_type)
    if spec is None:
        return None
    sdk, model, post_type = spec
    return SimpleNamespace(
        hash='%s:%s:%s' % (sdk, model, post_type),
        id=10001,
        platform={'sdk': sdk, 'platform': 'fixture', 'model': model},
        post_info=SimpleNamespace(type=post_type),
        debug_logger=None,
    )


def _model_conf(model_type, name='target'):
    conf = {
        'enable': True,
        'name': name,
        'type': model_type,
        'interval': 0.001,
        'dead_interval': 0.01,
        'proc_mode': 'processing',
        'logger_proc': 'logger',
        'rx_queue': 'target_rx',
        'tx_queue': 'target_tx',
        'control_queue': 'control',
        'debug': False,
    }
    if model_type in ('plugin',):
        conf['treading_mode'] = True
        conf['restart_gate'] = None
        conf['enable_auto_restart'] = True
        conf['tx_queue'] = ['target_tx']
    if model_type == 'logger':
        conf['mode'] = 1
        conf['fliter'] = 0
        conf['rx_queue'] = 'target_rx'
    if model_type in ('webUI', 'post', 'qqGuildv2_webhook'):
        conf['server'] = {'host': '127.0.0.1', 'port': 0, 'xpath': '/'}
    if model_type in ('account_config', 'account_config_safe', 'account_config_save', 'account_fix'):
        conf['data'] = {'path': './conf/account.json'}
    return conf


def _config(model_type, language=None):
    target = _model_conf(model_type)
    system = {
        'name': 'OlivOS-fixture',
        'interval': 0.001,
        'proc_mode': 'auto',
        'control_queue': 'control',
        'init': ['logger', 'accounts', 'target'],
        'event': {},
        'type_event': {},
    }
    if language is not None:
        system['language'] = language
    return {
        'system': system,
        'queue': ['control', 'logger_rx', 'target_rx', 'target_tx'],
        'models': {
            'logger': {
                'enable': True,
                'name': 'logger',
                'type': 'logger',
                'interval': 0.001,
                'dead_interval': 0.01,
                'proc_mode': 'processing',
                'rx_queue': 'logger_rx',
                'control_queue': 'control',
                'mode': 1,
                'fliter': 0,
            },
            'accounts': {
                'enable': True,
                'name': 'accounts',
                'type': 'account_config_safe',
                'logger_proc': 'logger',
                'data': {'path': './conf/account.json'},
            },
            'target': target,
            'OlivOS_account_config': {'data': {'path': './conf/account.json'}},
        },
    }


def _patch_module_attr(monkeypatch, module_name, attr_name, value):
    '''Windows 专属模块在其它平台不会导入，只替换当前平台存在的模块。'''
    module = getattr(OlivOS, module_name, None)
    if module is not None:
        monkeypatch.setattr(module, attr_name, value)


def _install_harness(monkeypatch, records, accounts, model_type):
    boot = OlivOS.bootAPI
    control_queue = ScriptedControlQueue()
    FakeRuntimeRecords.current = records

    def fake_print(*args, **kwargs):
        return None

    monkeypatch.setattr('builtins.print', fake_print)
    monkeypatch.setattr(boot.multiprocessing, 'Queue', MemoryQueue)
    monkeypatch.setattr(boot.atexit, 'register', lambda *args, **kwargs: None)
    monkeypatch.setattr(boot, 'preLoadPrint', fake_print)
    monkeypatch.setattr(boot, 'setSplashClose', lambda: None)
    monkeypatch.setattr(boot, 'killMain', lambda: records['logs'].append((5, 'killMain')))
    monkeypatch.setattr(boot, 'ensure_statistics_model', lambda conf: conf)
    monkeypatch.setattr(OlivOS.webUI.resourceAPI, 'reset_cache', lambda *args, **kwargs: None)
    monkeypatch.setattr(OlivOS.webUI.serverAPI, 'forward_packet', lambda *args, **kwargs: None)

    def control_factory(**kwargs):
        return FakeControl(queue_obj=control_queue, **kwargs)

    control_factory.packet = Packet
    monkeypatch.setattr(OlivOS.API, 'Control', control_factory)
    monkeypatch.setattr(OlivOS.diagnoseAPI, 'logger', make_proc_factory('logger', records))
    monkeypatch.setattr(OlivOS.pluginAPI, 'shallow', make_proc_factory('plugin', records))
    monkeypatch.setattr(OlivOS.statisticsAPI, 'server', make_proc_factory('statistics', records))
    monkeypatch.setattr(OlivOS.webUI.serverAPI, 'server', make_proc_factory('webUI', records))
    _patch_module_attr(monkeypatch, 'nativeWinUIAPI', 'dock', make_proc_factory('nativeWinUI', records))
    for module_name, attr_name, proc_type in SERVER_PATCHES:
        monkeypatch.setattr(
            getattr(OlivOS, module_name), attr_name, make_proc_factory(proc_type, records))

    def load_accounts(path, logger_proc=None, safe_mode=False):
        records['account_loads'].append((path, safe_mode))
        return accounts

    def enabled_accounts(data):
        return data

    monkeypatch.setattr(OlivOS.accountAPI.Account, 'load', load_accounts)
    monkeypatch.setattr(OlivOS.accountAPI.Account, 'getEnabledAccountData', enabled_accounts)
    monkeypatch.setattr(OlivOS.accountAPI.Account, 'save', lambda **kwargs: records['saves'].append(kwargs))

    def account_fix(**kwargs):
        records['account_fixes'].append(kwargs)
        return kwargs.get('bot_info_dict', accounts)

    for module_name in ('accountAPI', 'fanbookPollServerAPI', 'kaiheilaLinkServerAPI', 'discordLinkServerAPI'):
        monkeypatch.setattr(getattr(OlivOS, module_name), 'accountFix', account_fix)
    _patch_module_attr(monkeypatch, 'libEXEModelAPI', 'accountFix', lambda **kwargs: None)
    _patch_module_attr(monkeypatch, 'libAstralQsignEXEModelAPI', 'isBotActive', lambda *args, **kwargs: True)
    monkeypatch.setattr(OlivOS.qqGuildv2SDK, 'is_qqGuildv2_webhook_account',
                        lambda bot: model_type == 'qqGuildv2_webhook')

    def aux_target(*args, **kwargs):
        records['aux_targets'].append((args, kwargs))

    for module_name, func_name in AUX_TARGETS:
        _patch_module_attr(monkeypatch, module_name, func_name, aux_target)
    monkeypatch.setattr(boot, 'update_get_func', aux_target)

    class FakeHostUI:
        def __init__(self, *args, **kwargs):
            records['host_ui'].append(kwargs)
            self.UIData = {'flag_commit': False}

        def start(self):
            return True

    _patch_module_attr(monkeypatch, 'multiLoginUIAPI', 'HostUI', FakeHostUI)
    monkeypatch.setattr(OlivOS.updateAPI, 'get_exe_name', lambda: None)
    monkeypatch.setattr(boot.time, 'sleep', lambda seconds: records['sleeps'].append(seconds))
    return control_queue


def _run_model(monkeypatch, tmp_path, model_type, argv=None, no_gui=False, language=None):
    if argv is not None:
        monkeypatch.setattr(sys, 'argv', argv)
    records = {
        'instances': [],
        'constructed': [],
        'started': [],
        'terminated': [],
        'parent_terminated': [],
        'logs': [],
        'lifecycle': [],
        'aux_targets': [],
        'account_loads': [],
        'account_fixes': [],
        'saves': [],
        'host_ui': [],
        'sleeps': [],
    }
    bot = _bot_for(model_type)
    accounts = {bot.hash: bot} if bot is not None else {}
    control_queue = _install_harness(monkeypatch, records, accounts, model_type)
    config = _config(model_type, language=language)
    basic_path = tmp_path / 'basic.json'
    patch_path = tmp_path / 'patch.json'
    basic_path.write_text(json.dumps(config), encoding='utf-8')
    patch_path.write_text('{}', encoding='utf-8')

    with pytest.raises(KeyboardInterrupt):
        OlivOS.bootAPI.Entity(
            basic_conf=str(basic_path), patch_conf=str(patch_path), no_gui=no_gui).start()

    return records, bot, control_queue


def _wait_for(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def _target_starts(records, name):
    return [mode for proc_name, mode in records['started'] if proc_name == name]


def _expected_mode(contract):
    if contract.mode == 'model':
        return 'processing'
    return contract.mode


@pytest.mark.parametrize('model_type', sorted(MODEL_CONTRACT_CASES))
def test_model_type_startup_baseline(monkeypatch, tmp_path, model_type):
    contract = MODEL_CONTRACT_CASES[model_type]
    records, bot, control_queue = _run_model(monkeypatch, tmp_path, model_type)

    if contract.platform == 'windows' and platform.system() != 'Windows':
        assert _target_starts(records, 'target') == []
        assert records['host_ui'] == []
        assert records['aux_targets'] == []
        return

    if contract.kind == 'component':
        assert _target_starts(records, 'target') == [_expected_mode(contract)]
    elif contract.kind == 'per_account':
        assert _target_starts(records, 'target=%s' % bot.hash) == ['processing']
    elif contract.kind == 'auxiliary':
        assert _target_starts(records, 'target') == []
        assert _wait_for(lambda: bool(records['aux_targets']))
    elif contract.kind == 'one_shot':
        assert _target_starts(records, 'target') == []
        if model_type in ('account_config', 'account_config_safe'):
            assert records['account_loads']
        if model_type == 'account_config_save':
            assert records['saves']
        if model_type == 'account_fix':
            assert records['account_fixes']
        if model_type == 'sleep':
            assert records['sleeps']
    elif contract.kind == 'blocking_ui':
        assert _target_starts(records, 'target') == []
        assert records['host_ui']
    elif contract.kind == 'control':
        assert _target_starts(records, 'target') == []
        assert records['host_ui'] == []


def test_proc_templet_start_unity_mode_dispatch(monkeypatch):
    """锁定 start_unity 的现状：processing->start、threading->start_lite、未知返回 None。"""
    proc = OlivOS.API.Proc_templet(Proc_name='probe', rx_queue=None)
    monkeypatch.setattr(proc, 'start', lambda: 'process')
    monkeypatch.setattr(proc, 'start_lite', lambda: 'thread')

    assert proc.start_unity('processing') == 'process'
    assert proc.start_unity('threading') == 'thread'
    assert proc.start_unity('unknown') is None


def test_multi_login_ui_is_skipped_with_noblock(monkeypatch, tmp_path):
    records, _bot, _queue = _run_model(
        monkeypatch, tmp_path, 'multiLoginUI', argv=['main.py', '--noblock'])
    assert records['host_ui'] == []


def test_multi_login_ui_is_skipped_with_no_gui(monkeypatch, tmp_path):
    monkeypatch.setattr(platform, 'system', lambda: 'Windows')
    records, _bot, _queue = _run_model(
        monkeypatch, tmp_path, 'multiLoginUI', no_gui=True)
    assert records['host_ui'] == []


def test_native_win_ui_is_skipped_with_no_gui(monkeypatch, tmp_path):
    monkeypatch.setattr(platform, 'system', lambda: 'Windows')
    records, _bot, _queue = _run_model(
        monkeypatch, tmp_path, 'nativeWinUI', no_gui=True)
    assert _target_starts(records, 'target') == []


def test_entity_applies_configured_language(monkeypatch, tmp_path):
    _run_model(monkeypatch, tmp_path, 'logger', language='en-US')
    assert OlivOS.L10NAPI.get_language() == 'en-US'
    assert os.environ[OlivOS.L10NAPI.LANGUAGE_ENV] == 'en-US'
