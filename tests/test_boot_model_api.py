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
    }


def test_dispatch_unknown_type_returns_unhandled():
    assert bootModelAPI.dispatch(_ctx(), {'type': 'missing'}, 'threading') is \
        bootModelAPI.ModelResult.UNHANDLED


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
