"""阶段 C1：模型处理器注册表与基础处理器基线。"""

from types import SimpleNamespace

import OlivOS
from OlivOS.core.boot import bootModelAPI, bootRuntimeAPI


def _ctx():
    return bootRuntimeAPI.BootContext(
        config={'system': {'proc_mode': 'auto'}, 'models': {}},
        control=SimpleNamespace(control_queue=SimpleNamespace(put=lambda *a, **k: None)),
        queues={},
    )


def test_registry_contains_all_c1_handlers():
    assert set(bootModelAPI.MODEL_HANDLERS) == {
        'sleep',
        'logger',
        'plugin',
        'account_config',
        'account_config_safe',
        'account_fix',
        'account_config_save',
        'statistics',
        'webUI',
        'post',
        'onebotV11_host',
        'onebotV11_link',
        'onebotV12_link',
        'milky_auto',
        'qqRed_link',
        'terminal_link',
        'dingtalk_link',
        'qqGuild_link',
        'qqGuildv2_link',
        'qqGuildv2_webhook',
        'discord_link',
        'kaiheila_link',
        'xiaoheihe_link',
        'mhyVila_link',
        'biliLive_link',
        'hackChat_link',
        'OPQBot_link',
        'telegram_poll',
        'fanbook_poll',
        'dodo_link',
        'dodo_poll',
        'dodobot_ea',
        'dodobot_ea_tx',
        'update_check',
        'update_get',
        'update_replace',
        'multiLoginUI',
        'multiLoginUI_asayc',
        'nativeWinUI',
        'gocqhttp_lib_exe_model',
        'walleq_lib_exe_model',
        'cwcb_lib_exe_model',
        'opqbot_lib_exe_model',
        'napcat_lib_exe_model',
        'astralqsign_lib_exe_model',
    }


def test_dispatch_unknown_type_returns_unhandled():
    assert bootModelAPI.dispatch(_ctx(), {'type': 'missing'}, 'threading') is \
        bootModelAPI.ModelResult.UNHANDLED


def test_update_worker_start_failure_releases_preparation_state(monkeypatch):
    from OlivOS.core.boot import bootLifecycleAPI

    ctx = _ctx()
    phases = []
    monkeypatch.setattr(bootLifecycleAPI, 'publish', lambda ctx, operation, phase, **kwargs: phases.append(phase))

    def fail_start(*args, **kwargs):
        raise RuntimeError('fixture cannot start new thread')

    monkeypatch.setattr(ctx, 'start_auxiliary_task', fail_start)
    result = bootModelAPI.handle_update_get(ctx, {'name': 'update'}, 'threading')
    assert result is bootModelAPI.ModelResult.SKIP
    assert ctx.update_preparing is False
    assert phases == ['preparing', 'cancelled']


def test_plugin_handler_skips_when_already_present():
    ctx = _ctx()
    ctx.procs['plugin'] = object()

    result = bootModelAPI.handle_plugin(ctx, {
        'name': 'plugin',
        'type': 'plugin',
    }, 'processing')

    assert result is bootModelAPI.ModelResult.SKIP
    assert ctx.procs['plugin'] is not None


def test_statistics_handler_is_idempotent_when_present():
    ctx = _ctx()
    ctx.procs['stats'] = object()

    result = bootModelAPI.handle_statistics(ctx, {
        'name': 'stats',
        'type': 'statistics',
    }, 'threading')

    assert result is bootModelAPI.ModelResult.HANDLED
    assert ctx.procs['stats'] is not None


def test_account_config_handler_updates_context(monkeypatch):
    ctx = _ctx()
    accounts = {'a': object()}
    enabled = {'a': accounts['a']}
    ctx.procs['logger'] = object()
    monkeypatch.setattr(OlivOS.accountAPI.Account, 'load', lambda **kwargs: accounts)
    monkeypatch.setattr(
        OlivOS.accountAPI.Account, 'getEnabledAccountData', lambda data: enabled)

    result = bootModelAPI.handle_account_config(ctx, {
        'name': 'accounts',
        'type': 'account_config',
        'logger_proc': 'logger',
        'data': {'path': './conf/account.json'},
    }, 'threading')

    assert result is bootModelAPI.ModelResult.HANDLED
    assert ctx.account_bot_info_dict is accounts
    assert ctx.plugin_bot_info_dict is enabled


def test_iter_bot_infos_filters_sdk_model_and_post_type():
    ctx = _ctx()
    matching = SimpleNamespace(
        platform={'sdk': 'onebot', 'model': 'default'},
        post_info=SimpleNamespace(type='websocket'),
    )
    other_sdk = SimpleNamespace(
        platform={'sdk': 'telegram_poll', 'model': 'default'},
        post_info=SimpleNamespace(type='websocket'),
    )
    other_post = SimpleNamespace(
        platform={'sdk': 'onebot', 'model': 'default'},
        post_info=SimpleNamespace(type='post'),
    )
    ctx.plugin_bot_info_dict = {
        'a': matching,
        'b': other_sdk,
        'c': other_post,
    }

    result = list(bootModelAPI.iter_bot_infos(
        ctx, 'onebot', {'default'}, post_type='websocket'))

    assert result == [('a', matching)]


def test_per_account_name_and_queue_helpers():
    ctx = _ctx()
    model_conf = {'name': 'link', 'rx_queue': 'link_rx'}

    assert bootModelAPI.per_account_name(model_conf, 'hash') == 'link=hash'
    queue_obj = bootModelAPI.ensure_per_account_queue(ctx, model_conf, 'hash')
    assert ctx.queues['link_rx=hash'] is queue_obj


def test_no_gui_skips_windows_gui_handlers(monkeypatch):
    monkeypatch.setattr(bootModelAPI.platform, 'system', lambda: 'Windows')
    ctx = _ctx()
    ctx.flag_no_gui = True
    for handler, model_type in (
            (bootModelAPI.handle_multi_login_ui, 'multiLoginUI'),
            (bootModelAPI.handle_multi_login_ui_asayc, 'multiLoginUI_asayc'),
            (bootModelAPI.handle_native_win_ui, 'nativeWinUI')):
        assert handler(
            ctx, {'name': model_type, 'type': model_type}, 'threading'
        ) is bootModelAPI.ModelResult.HANDLED
    assert ctx.procs == {}


def test_webui_handler_receives_merged_boot_configuration(monkeypatch):
    ctx = _ctx()
    ctx.config['system']['save_timeout'] = 300
    ctx.models['OlivOS_account_config'] = {'data': {'path': './conf/account.json'}}
    ctx.queues['web_rx'] = object()
    ctx.procs['logger'] = object()
    captured = {}

    def server(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(OlivOS.webUI.serverAPI, 'server', server)
    monkeypatch.setattr(ctx, 'start_component', lambda *args, **kwargs: None)
    assert bootModelAPI.handle_webUI(ctx, {
        'name': 'web', 'interval': 0.02, 'dead_interval': 1, 'rx_queue': 'web_rx',
        'logger_proc': 'logger', 'server': {},
    }, 'threading') is bootModelAPI.ModelResult.HANDLED
    assert captured['boot_config'] is ctx.config


def test_plugin_handler_disables_gui_when_no_gui(monkeypatch):
    ctx = _ctx()
    ctx.flag_no_gui = True
    ctx.queues.update({'plugin_rx': object(), 'plugin_tx': object(), 'control': object()})
    ctx.procs['logger'] = object()
    captured = {}

    def shallow(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(OlivOS.pluginAPI, 'shallow', shallow)
    monkeypatch.setattr(ctx, 'start_component', lambda *args, **kwargs: None)
    result = bootModelAPI.handle_plugin(ctx, {
        'name': 'plugin',
        'type': 'plugin',
        'interval': 0.01,
        'dead_interval': 1,
        'rx_queue': 'plugin_rx',
        'tx_queue': ['plugin_tx'],
        'control_queue': 'control',
        'logger_proc': 'logger',
        'debug': False,
        'treading_mode': 'full',
        'restart_gate': 1000,
        'enable_auto_restart': False,
    }, 'processing')
    assert result is bootModelAPI.ModelResult.HANDLED
    assert captured['enable_gui'] is False
