# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/core/boot/bootModelAPI.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   模型处理器注册表与基础模型装配
'''

# here put the import lib

import enum
import multiprocessing
import os
import platform
import time

import OlivOS

modelName = 'bootModelAPI'


class ModelResult(enum.Enum):
    HANDLED = 1
    SKIP = 2
    UNHANDLED = 3


def iter_bot_infos(ctx, sdk, models=None, post_type=None):
    for bot_info_key, bot_info in ctx.plugin_bot_info_dict.items():
        platform_info = getattr(bot_info, 'platform', None) or {}
        if platform_info.get('sdk') != sdk:
            continue
        if models is not None and platform_info.get('model') not in models:
            continue
        if post_type is not None and getattr(bot_info.post_info, 'type', None) != post_type:
            continue
        yield bot_info_key, bot_info


def per_account_name(model_conf, bot_info_key):
    return model_conf['name'] + '=' + bot_info_key


def ensure_per_account_queue(ctx, model_conf, bot_info_key):
    queue_name = model_conf['rx_queue'] + '=' + bot_info_key
    ctx.queues[queue_name] = multiprocessing.Queue()
    return ctx.queues[queue_name]


def _boot_namespace():
    from . import bootAPI
    return bootAPI.__name__


def handle_sleep(ctx, model_conf, mode):
    time.sleep(10)
    return ModelResult.HANDLED


def handle_logger(ctx, model_conf, mode):
    logger_proc = OlivOS.diagnoseAPI.logger(
        Proc_name=model_conf['name'],
        scan_interval=model_conf['interval'],
        dead_interval=model_conf['dead_interval'],
        logger_queue=ctx.queue(model_conf['rx_queue']),
        logger_mode=model_conf['mode'],
        logger_vis_level=model_conf['fliter'],
        control_queue=ctx.queue(model_conf['control_queue']),
    )
    ctx.start_component(model_conf['name'], logger_proc, mode=mode)
    ctx.logger_proc = logger_proc
    for bot_info_key in ctx.plugin_bot_info_dict:
        ctx.plugin_bot_info_dict[bot_info_key].debug_logger = logger_proc
    from . import bootAPI
    bootAPI.gLoggerProc = logger_proc
    return ModelResult.HANDLED


def handle_plugin(ctx, model_conf, mode):
    if model_conf['name'] in ctx.procs:
        return ModelResult.SKIP
    tx_queue_list = [ctx.queue(name) for name in model_conf['tx_queue']]
    plugin_proc = OlivOS.pluginAPI.shallow(
        Proc_name=model_conf['name'],
        scan_interval=model_conf['interval'],
        dead_interval=model_conf['dead_interval'],
        rx_queue=ctx.queue(model_conf['rx_queue']),
        tx_queue=tx_queue_list,
        control_queue=ctx.queue(model_conf['control_queue']),
        logger_proc=ctx.procs[model_conf['logger_proc']],
        debug_mode=model_conf['debug'],
        plugin_func_dict={},
        bot_info_dict=ctx.plugin_bot_info_dict,
        treading_mode=model_conf['treading_mode'],
        restart_gate=model_conf['restart_gate'],
        enable_auto_restart=model_conf['enable_auto_restart'],
        restart_at=model_conf.get('restart_at', []),
        restart_interval_minutes=model_conf.get('restart_interval_minutes', 0),
        enable_gui=not ctx.webui_only,
    )
    ctx.start_component(model_conf['name'], plugin_proc, model_conf=model_conf)
    return ModelResult.HANDLED


def _load_accounts(ctx, model_conf, safe_mode):
    accounts = OlivOS.accountAPI.Account.load(
        path=model_conf['data']['path'],
        logger_proc=ctx.procs[model_conf['logger_proc']],
        safe_mode=safe_mode,
    ) if safe_mode else OlivOS.accountAPI.Account.load(
        path=model_conf['data']['path'],
        logger_proc=ctx.procs[model_conf['logger_proc']],
    )
    ctx.account_bot_info_dict = accounts
    ctx.plugin_bot_info_dict = OlivOS.accountAPI.Account.getEnabledAccountData(accounts)
    return ModelResult.HANDLED


def handle_account_config(ctx, model_conf, mode):
    return _load_accounts(ctx, model_conf, safe_mode=False)


def handle_account_config_safe(ctx, model_conf, mode):
    return _load_accounts(ctx, model_conf, safe_mode=True)


def handle_account_fix(ctx, model_conf, mode):
    logger_proc = ctx.procs[model_conf['logger_proc']]
    accounts = OlivOS.fanbookPollServerAPI.accountFix(
        bot_info_dict=ctx.account_bot_info_dict,
        logger_proc=logger_proc,
    )
    accounts = OlivOS.kaiheilaLinkServerAPI.accountFix(
        bot_info_dict=accounts,
        logger_proc=logger_proc,
    )
    accounts = OlivOS.discordLinkServerAPI.accountFix(
        bot_info_dict=accounts,
        logger_proc=logger_proc,
    )
    if platform.system() == 'Windows':
        OlivOS.libEXEModelAPI.accountFix(
            bot_info_dict=accounts,
            logger_proc=logger_proc,
        )
    accounts = OlivOS.accountAPI.accountFix(
        basic_conf_models=ctx.models,
        bot_info_dict=accounts,
        logger_proc=logger_proc,
        active_procs=ctx.procs,
    )
    ctx.account_bot_info_dict = accounts
    ctx.plugin_bot_info_dict = OlivOS.accountAPI.Account.getEnabledAccountData(accounts)
    return ModelResult.HANDLED


def handle_account_config_save(ctx, model_conf, mode):
    OlivOS.accountAPI.Account.save(
        path=model_conf['data']['path'],
        Account_data=ctx.account_bot_info_dict,
        logger_proc=ctx.procs[model_conf['logger_proc']],
        protect_existing=True,
    )
    return ModelResult.HANDLED


def handle_statistics(ctx, model_conf, mode):
    name = model_conf['name']
    if name in ctx.procs:
        return ModelResult.HANDLED
    logger_name = model_conf.get('logger_proc')
    statistics_proc = OlivOS.statisticsAPI.server(
        Proc_name=name,
        scan_interval=model_conf.get('interval', 1),
        dead_interval=model_conf.get('dead_interval', 1),
        rx_queue=None,
        tx_queue=None,
        control_queue=ctx.control.control_queue,
        logger_proc=ctx.procs.get(logger_name),
    )
    ctx.start_component(name, statistics_proc, model_conf=model_conf)
    return ModelResult.HANDLED


def handle_webUI(ctx, model_conf, mode):
    name = model_conf['name']
    if name in ctx.procs:
        return ModelResult.HANDLED
    webui_proc = OlivOS.webUI.serverAPI.server(
        Proc_name=name,
        scan_interval=model_conf['interval'],
        dead_interval=model_conf['dead_interval'],
        rx_queue=ctx.queue(model_conf['rx_queue']),
        control_queue=ctx.control.control_queue,
        logger_proc=ctx.procs[model_conf['logger_proc']],
        bot_info_dict=ctx.account_bot_info_dict,
        server_conf=model_conf['server'],
        account_path=ctx.models['OlivOS_account_config']['data']['path'],
        runtime=ctx.procs,
    )
    ctx.start_component(name, webui_proc, model_conf=model_conf)
    schedule_status_packet = ctx.schedule_status_packet
    if schedule_status_packet is not None:
        ctx.procs[name].Proc_info.rx_queue.put(schedule_status_packet, block=False)
    return ModelResult.HANDLED


def handle_post(ctx, model_conf, mode):
    has_post_bot = any(iter_bot_infos(
        ctx, 'onebot', OlivOS.flaskServerAPI.gCheckList, 'post'))
    if model_conf['name'] in ctx.procs:
        ctx.stop_component(model_conf['name'])
    if not has_post_bot:
        return ModelResult.SKIP
    flask_proc = OlivOS.flaskServerAPI.server(
        Proc_name=model_conf['name'],
        scan_interval=model_conf['interval'],
        dead_interval=model_conf['dead_interval'],
        Flask_namespace=_boot_namespace(),
        Flask_server_methods=['GET', 'POST'],
        Flask_host=model_conf['server']['host'],
        Flask_port=model_conf['server']['port'],
        tx_queue=ctx.queue(model_conf['tx_queue']),
        debug_mode=model_conf['debug'],
        logger_proc=ctx.procs[model_conf['logger_proc']],
        bot_info_dict=ctx.plugin_bot_info_dict,
    )
    ctx.start_component(model_conf['name'], flask_proc, model_conf=model_conf)
    return ModelResult.HANDLED


def handle_onebot_v11_host(ctx, model_conf, mode):
    bot_keys = [
        key for key, _bot in iter_bot_infos(
            ctx, 'onebot', OlivOS.onebotV11HostServerAPI.gCheckList, 'websocket_host')
    ]
    if not bot_keys:
        return ModelResult.SKIP
    for bot_info_key in bot_keys:
        proc_name = per_account_name(model_conf, bot_info_key)
        server_proc = OlivOS.onebotV11HostServerAPI.server(
            Proc_name=proc_name,
            scan_interval=model_conf['interval'],
            dead_interval=model_conf['dead_interval'],
            rx_queue=ensure_per_account_queue(ctx, model_conf, bot_info_key),
            tx_queue=ctx.queue(model_conf['tx_queue']),
            logger_proc=ctx.procs[model_conf['logger_proc']],
            bot_info_dict=ctx.plugin_bot_info_dict[bot_info_key],
            debug_mode=False,
        )
        ctx.start_component(proc_name, server_proc, model_conf=model_conf)
    return ModelResult.HANDLED


def handle_onebot_v11_link(ctx, model_conf, mode):
    bot_keys = [
        key for key, _bot in iter_bot_infos(
            ctx, 'onebot', OlivOS.onebotV11LinkServerAPI.gCheckList, 'websocket')
    ]
    if not bot_keys:
        return ModelResult.SKIP
    for bot_info_key in bot_keys:
        proc_name = per_account_name(model_conf, bot_info_key)
        server_proc = OlivOS.onebotV11LinkServerAPI.server(
            Proc_name=proc_name,
            scan_interval=model_conf['interval'],
            dead_interval=model_conf['dead_interval'],
            rx_queue=ensure_per_account_queue(ctx, model_conf, bot_info_key),
            tx_queue=ctx.queue(model_conf['tx_queue']),
            logger_proc=ctx.procs[model_conf['logger_proc']],
            bot_info=ctx.plugin_bot_info_dict[bot_info_key],
            debug_mode=False,
        )
        ctx.start_component(proc_name, server_proc, model_conf=model_conf)
    return ModelResult.HANDLED


def handle_onebot_v12_link(ctx, model_conf, mode):
    bot_keys = [
        key for key, _bot in iter_bot_infos(
            ctx, 'onebot', OlivOS.onebotV12LinkServerAPI.gCheckList)
    ]
    if not bot_keys:
        return ModelResult.SKIP
    for bot_info_key in bot_keys:
        proc_name = per_account_name(model_conf, bot_info_key)
        server_proc = OlivOS.onebotV12LinkServerAPI.server(
            Proc_name=proc_name,
            scan_interval=model_conf['interval'],
            dead_interval=model_conf['dead_interval'],
            rx_queue=ensure_per_account_queue(ctx, model_conf, bot_info_key),
            tx_queue=ctx.queue(model_conf['tx_queue']),
            logger_proc=ctx.procs[model_conf['logger_proc']],
            bot_info_dict=ctx.plugin_bot_info_dict[bot_info_key],
            debug_mode=False,
        )
        ctx.start_component(proc_name, server_proc, model_conf=model_conf)
    return ModelResult.HANDLED


def handle_milky_auto(ctx, model_conf, mode):
    bot_keys = [
        key for key, _bot in iter_bot_infos(
            ctx, 'onebot', OlivOS.milkyAutoServerAPI.gCheckList, 'auto')
    ]
    if not bot_keys:
        return ModelResult.SKIP
    for bot_info_key in bot_keys:
        proc_name = per_account_name(model_conf, bot_info_key)
        server_proc = OlivOS.milkyAutoServerAPI.server(
            Proc_name=proc_name,
            scan_interval=model_conf['interval'],
            dead_interval=model_conf['dead_interval'],
            rx_queue=ensure_per_account_queue(ctx, model_conf, bot_info_key),
            tx_queue=ctx.queue(model_conf['tx_queue']),
            logger_proc=ctx.procs[model_conf['logger_proc']],
            bot_info=ctx.plugin_bot_info_dict[bot_info_key],
            debug_mode=False,
        )
        ctx.start_component(proc_name, server_proc, model_conf=model_conf)
    return ModelResult.HANDLED


def handle_qq_red_link(ctx, model_conf, mode):
    bot_keys = [
        key for key, _bot in iter_bot_infos(
            ctx, 'onebot', OlivOS.qqRedLinkServerAPI.gCheckList)
    ]
    if not bot_keys:
        return ModelResult.SKIP
    for bot_info_key in bot_keys:
        proc_name = per_account_name(model_conf, bot_info_key)
        server_proc = OlivOS.qqRedLinkServerAPI.server(
            Proc_name=proc_name,
            scan_interval=model_conf['interval'],
            dead_interval=model_conf['dead_interval'],
            rx_queue=ensure_per_account_queue(ctx, model_conf, bot_info_key),
            tx_queue=ctx.queue(model_conf['tx_queue']),
            logger_proc=ctx.procs[model_conf['logger_proc']],
            bot_info_dict=ctx.plugin_bot_info_dict[bot_info_key],
            debug_mode=False,
        )
        ctx.start_component(proc_name, server_proc, model_conf=model_conf)
    return ModelResult.HANDLED


def _start_link_bots(ctx, model_conf, bot_keys, server_func, rx_mode='dynamic',
                     bot_info_style='dict', pass_control=False):
    for bot_info_key in bot_keys:
        proc_name = per_account_name(model_conf, bot_info_key)
        if rx_mode == 'dynamic':
            rx_queue = ensure_per_account_queue(ctx, model_conf, bot_info_key)
        elif rx_mode == 'config':
            rx_queue = ctx.queue(model_conf['rx_queue'])
        else:
            rx_queue = None
        kwargs = {
            'Proc_name': proc_name,
            'scan_interval': model_conf['interval'],
            'dead_interval': model_conf['dead_interval'],
            'rx_queue': rx_queue,
            'tx_queue': ctx.queue(model_conf['tx_queue']),
            'logger_proc': ctx.procs[model_conf['logger_proc']],
            'debug_mode': False,
        }
        if pass_control:
            kwargs['control_queue'] = ctx.queue(model_conf['control_queue'])
        if bot_info_style == 'single':
            kwargs['bot_info'] = ctx.plugin_bot_info_dict[bot_info_key]
        else:
            kwargs['bot_info_dict'] = ctx.plugin_bot_info_dict[bot_info_key]
        server_proc = server_func(**kwargs)
        ctx.start_component(proc_name, server_proc, model_conf=model_conf)


def _start_singleton(ctx, model_conf, server_func, rx_mode='none', bot_info_dict=None,
                     extra_kwargs=None):
    if rx_mode == 'config':
        rx_queue = ctx.queue(model_conf['rx_queue'])
    else:
        rx_queue = None
    kwargs = {
        'Proc_name': model_conf['name'],
        'scan_interval': model_conf['interval'],
        'dead_interval': model_conf['dead_interval'],
        'rx_queue': rx_queue,
        'tx_queue': ctx.queue(model_conf['tx_queue']),
        'logger_proc': ctx.procs[model_conf['logger_proc']],
        'debug_mode': False,
        'bot_info_dict': bot_info_dict if bot_info_dict is not None else ctx.plugin_bot_info_dict,
    }
    if extra_kwargs:
        kwargs.update(extra_kwargs)
    server_proc = server_func(**kwargs)
    ctx.start_component(model_conf['name'], server_proc, model_conf=model_conf)


def handle_terminal_link(ctx, model_conf, mode):
    bot_keys = [key for key, _bot in iter_bot_infos(ctx, 'terminal_link')]
    if not bot_keys:
        return ModelResult.SKIP
    _start_link_bots(
        ctx, model_conf, bot_keys, OlivOS.virtualTerminalLinkServerAPI.server,
        pass_control=True)
    return ModelResult.HANDLED


def handle_dingtalk_link(ctx, model_conf, mode):
    bot_keys = [
        key for key, _bot in iter_bot_infos(
            ctx, 'dingtalk_link', OlivOS.dingtalkLinkServerAPI.gCheckList)
    ]
    if not bot_keys:
        return ModelResult.SKIP
    _start_link_bots(ctx, model_conf, bot_keys, OlivOS.dingtalkLinkServerAPI.server)
    return ModelResult.HANDLED


def handle_qq_guild_link(ctx, model_conf, mode):
    bot_keys = [key for key, _bot in iter_bot_infos(ctx, 'qqGuild_link')]
    if not bot_keys:
        return ModelResult.SKIP
    _start_link_bots(ctx, model_conf, bot_keys, OlivOS.qqGuildLinkServerAPI.server, rx_mode=None)
    return ModelResult.HANDLED


def handle_qq_guildv2_link(ctx, model_conf, mode):
    bot_keys = [
        key for key, bot in iter_bot_infos(ctx, 'qqGuildv2_link')
        if not OlivOS.qqGuildv2SDK.is_qqGuildv2_webhook_account(bot)
    ]
    if not bot_keys:
        return ModelResult.SKIP
    _start_link_bots(ctx, model_conf, bot_keys, OlivOS.qqGuildv2LinkServerAPI.server, rx_mode=None)
    return ModelResult.HANDLED


def handle_qq_guildv2_webhook(ctx, model_conf, mode):
    webhook_bots = {
        key: bot for key, bot in ctx.plugin_bot_info_dict.items()
        if OlivOS.qqGuildv2SDK.is_qqGuildv2_webhook_account(bot)
    }
    if not webhook_bots:
        return ModelResult.SKIP
    server_conf = model_conf['server']
    webhook_proc = OlivOS.qqGuildv2WebhookServerAPI.server(
        Proc_name=model_conf['name'],
        scan_interval=model_conf['interval'],
        dead_interval=model_conf['dead_interval'],
        Flask_namespace='OlivOS_qqGuildv2_webhook',
        Flask_server_methods=['POST'],
        Flask_host=server_conf['host'],
        Flask_port=server_conf['port'],
        Flask_server_xpath=server_conf['xpath'],
        Flask_ssl_cert=server_conf.get('cert'),
        Flask_ssl_key=server_conf.get('key'),
        Flask_ssl_dir=server_conf.get('certdir'),
        tx_queue=ctx.queue(model_conf['tx_queue']),
        debug_mode=model_conf['debug'],
        logger_proc=ctx.procs[model_conf['logger_proc']],
        bot_info_dict=webhook_bots,
    )
    ctx.start_component(model_conf['name'], webhook_proc, model_conf=model_conf)
    return ModelResult.HANDLED


def handle_discord_link(ctx, model_conf, mode):
    bot_keys = [key for key, _bot in iter_bot_infos(ctx, 'discord_link')]
    if not bot_keys:
        return ModelResult.SKIP
    _start_link_bots(ctx, model_conf, bot_keys, OlivOS.discordLinkServerAPI.server, rx_mode=None)
    return ModelResult.HANDLED


def handle_kaiheila_link(ctx, model_conf, mode):
    bot_keys = [key for key, _bot in iter_bot_infos(ctx, 'kaiheila_link')]
    if not bot_keys:
        return ModelResult.SKIP
    _start_link_bots(ctx, model_conf, bot_keys, OlivOS.kaiheilaLinkServerAPI.server, rx_mode=None)
    return ModelResult.HANDLED


def handle_xiaoheihe_link(ctx, model_conf, mode):
    bot_keys = [key for key, _bot in iter_bot_infos(ctx, 'xiaoheihe_link')]
    if not bot_keys:
        return ModelResult.SKIP
    _start_link_bots(ctx, model_conf, bot_keys, OlivOS.xiaoheiheLinkServerAPI.server, rx_mode=None)
    return ModelResult.HANDLED


def handle_mhy_vila_link(ctx, model_conf, mode):
    bot_keys = [key for key, _bot in iter_bot_infos(ctx, 'mhyVila_link')]
    if not bot_keys:
        return ModelResult.SKIP
    _start_link_bots(ctx, model_conf, bot_keys, OlivOS.mhyVilaLinkServerAPI.server, rx_mode=None)
    return ModelResult.HANDLED


def handle_bili_live_link(ctx, model_conf, mode):
    bot_keys = [key for key, _bot in iter_bot_infos(ctx, 'biliLive_link')]
    if not bot_keys:
        return ModelResult.SKIP
    _start_link_bots(ctx, model_conf, bot_keys, OlivOS.biliLiveLinkServerAPI.server)
    return ModelResult.HANDLED


def handle_hackchat_link(ctx, model_conf, mode):
    bot_keys = [key for key, _bot in iter_bot_infos(ctx, 'hackChat_link')]
    if not bot_keys:
        return ModelResult.SKIP
    _start_link_bots(ctx, model_conf, bot_keys, OlivOS.hackChatLinkServerAPI.server)
    return ModelResult.HANDLED


def handle_opqbot_link(ctx, model_conf, mode):
    bot_keys = [
        key for key, _bot in iter_bot_infos(
            ctx, 'onebot', OlivOS.OPQBotLinkServerAPI.gCheckList)
    ]
    if not bot_keys:
        return ModelResult.SKIP
    _start_link_bots(ctx, model_conf, bot_keys, OlivOS.OPQBotLinkServerAPI.server)
    return ModelResult.HANDLED


def handle_telegram_poll(ctx, model_conf, mode):
    bot_keys = [key for key, _bot in iter_bot_infos(ctx, 'telegram_poll')]
    if not bot_keys:
        return ModelResult.SKIP
    _start_singleton(ctx, model_conf, OlivOS.telegramPollServerAPI.server)
    return ModelResult.HANDLED


def handle_fanbook_poll(ctx, model_conf, mode):
    bot_keys = [key for key, _bot in iter_bot_infos(ctx, 'fanbook_poll')]
    if not bot_keys:
        return ModelResult.SKIP
    _start_singleton(ctx, model_conf, OlivOS.fanbookPollServerAPI.server)
    return ModelResult.HANDLED


def handle_dodo_link(ctx, model_conf, mode):
    bot_keys = [key for key, _bot in iter_bot_infos(ctx, 'dodo_link')]
    if not bot_keys:
        return ModelResult.SKIP
    _start_link_bots(ctx, model_conf, bot_keys, OlivOS.dodoLinkServerAPI.server, rx_mode=None)
    return ModelResult.HANDLED


def handle_dodo_poll(ctx, model_conf, mode):
    bot_keys = [key for key, _bot in iter_bot_infos(ctx, 'dodo_poll')]
    if not bot_keys:
        return ModelResult.SKIP
    _start_singleton(ctx, model_conf, OlivOS.dodoPollServerAPI.server)
    return ModelResult.HANDLED


def handle_dodobot_ea(ctx, model_conf, mode):
    _start_singleton(ctx, model_conf, OlivOS.dodobotEAServerAPI.server)
    return ModelResult.HANDLED


def handle_dodobot_ea_tx(ctx, model_conf, mode):
    _start_singleton(ctx, model_conf, OlivOS.dodobotEATXAPI.server, rx_mode='config')
    return ModelResult.HANDLED


def handle_update_check(ctx, model_conf, mode):
    ctx.start_auxiliary_task(
        model_conf['name'],
        OlivOS.updateAPI.OlivOSUpdateGet,
        kwargs={
            'logger_proc': ctx.procs[model_conf['logger_proc']],
            'flagChackOnly': True,
            'control_queue': ctx.control.control_queue,
        },
    )
    return ModelResult.HANDLED


def handle_update_get(ctx, model_conf, mode):
    from . import bootAPI
    ctx.start_auxiliary_task(
        model_conf['name'],
        bootAPI.update_get_func,
        args=(ctx.procs, model_conf, ctx.control.control_queue),
    )
    return ModelResult.HANDLED


def handle_update_replace(ctx, model_conf, mode):
    exe_name = OlivOS.updateAPI.get_exe_name() if platform.system() == 'Windows' else None
    if exe_name is None or not os.path.isfile(os.path.join('resource', exe_name)):
        return ModelResult.SKIP
    plugin_proc = next(
        (proc for proc in ctx.procs.values() if proc.Proc_type == 'plugin'), None)
    if plugin_proc is not None:
        from . import bootAPI
        bootAPI.request_plugin_lifecycle(plugin_proc, 'update_hit')
        return ModelResult.SKIP
    OlivOS.updateAPI.OlivOSUpdateReplace(
        logger_proc=ctx.procs[model_conf['logger_proc']],
    )
    return ModelResult.HANDLED


def handle_multi_login_ui(ctx, model_conf, mode):
    if ctx.flag_noblock or ctx.webui_only:
        return ModelResult.HANDLED
    if platform.system() != 'Windows':
        return ModelResult.HANDLED
    callback_data = {'res': False}
    host_ui = OlivOS.multiLoginUIAPI.HostUI(
        Model_name=model_conf['name'],
        Account_data=ctx.account_bot_info_dict,
        logger_proc=ctx.procs[model_conf['logger_proc']],
        callbackData=callback_data,
    )
    result = host_ui.start()
    if result is not True:
        from . import bootAPI
        bootAPI.killMain()
    if host_ui.UIData['flag_commit']:
        ctx.account_bot_info_dict = host_ui.UIData['Account_data']
        ctx.plugin_bot_info_dict = OlivOS.accountAPI.Account.getEnabledAccountData(
            ctx.account_bot_info_dict)
    return ModelResult.HANDLED


def handle_multi_login_ui_asayc(ctx, model_conf, mode):
    if ctx.webui_only:
        return ModelResult.HANDLED
    if platform.system() == 'Windows':
        ctx.control.control_queue.put(
            ctx.control.packet(
                'send', {
                    'target': {
                        'type': 'nativeWinUI',
                    },
                    'data': {
                        'action': 'account_edit',
                        'event': 'account_edit_on',
                        'bot_info': ctx.account_bot_info_dict,
                    },
                }
            ),
            block=False,
        )
    return ModelResult.HANDLED


def handle_native_win_ui(ctx, model_conf, mode):
    if ctx.webui_only or platform.system() != 'Windows':
        return ModelResult.HANDLED
    name = model_conf['name']
    if name not in ctx.procs:
        native_proc = OlivOS.nativeWinUIAPI.dock(
            Proc_name=name,
            scan_interval=model_conf['interval'],
            dead_interval=model_conf['dead_interval'],
            rx_queue=ctx.queue(model_conf['rx_queue']),
            tx_queue=None,
            control_queue=ctx.queue(model_conf['control_queue']),
            logger_proc=ctx.procs[model_conf['logger_proc']],
            bot_info_dict=ctx.account_bot_info_dict,
        )
        ctx.register_component(name, native_proc)
    ctx.start_registered_component(name, model_conf=model_conf, mode=mode)
    return ModelResult.HANDLED


def _handle_lib_exe(ctx, model_conf, mode, target, require_active=False):
    if platform.system() != 'Windows':
        return ModelResult.HANDLED
    if require_active and not OlivOS.libAstralQsignEXEModelAPI.isBotActive(ctx.plugin_bot_info_dict):
        return ModelResult.SKIP
    ctx.start_auxiliary_task(
        model_conf['name'],
        target,
        kwargs={
            'plugin_bot_info_dict': ctx.plugin_bot_info_dict,
            'basic_conf_models_this': model_conf,
            'multiprocessing_dict': ctx.queues,
            'Proc_dict': ctx.procs,
            'Proc_Proc_dict': ctx.proc_handles,
            'basic_conf_models': ctx.models,
            'tmp_proc_mode': mode,
        },
    )
    return ModelResult.HANDLED


def handle_gocqhttp_lib_exe(ctx, model_conf, mode):
    return _handle_lib_exe(ctx, model_conf, mode, OlivOS.libEXEModelAPI.startGoCqhttpLibExeModel)


def handle_walleq_lib_exe(ctx, model_conf, mode):
    return _handle_lib_exe(ctx, model_conf, mode, OlivOS.libWQEXEModelAPI.startWalleQLibExeModel)


def handle_cwcb_lib_exe(ctx, model_conf, mode):
    return _handle_lib_exe(ctx, model_conf, mode, OlivOS.libCWCBEXEModelAPI.startCWCBQLibExeModel)


def handle_opqbot_lib_exe(ctx, model_conf, mode):
    return _handle_lib_exe(ctx, model_conf, mode, OlivOS.libOPQBotEXEModelAPI.startOPQBotLibExeModel)


def handle_napcat_lib_exe(ctx, model_conf, mode):
    return _handle_lib_exe(ctx, model_conf, mode, OlivOS.libNapCatEXEModelAPI.startNapCatLibExeModel)


def handle_astralqsign_lib_exe(ctx, model_conf, mode):
    return _handle_lib_exe(
        ctx, model_conf, mode,
        OlivOS.libAstralQsignEXEModelAPI.startAstralQsignLibExeModel,
        require_active=True,
    )


MODEL_HANDLERS = {
    'sleep': handle_sleep,
    'logger': handle_logger,
    'plugin': handle_plugin,
    'account_config': handle_account_config,
    'account_config_safe': handle_account_config_safe,
    'account_fix': handle_account_fix,
    'account_config_save': handle_account_config_save,
    'statistics': handle_statistics,
    'webUI': handle_webUI,
    'post': handle_post,
    'onebotV11_host': handle_onebot_v11_host,
    'onebotV11_link': handle_onebot_v11_link,
    'onebotV12_link': handle_onebot_v12_link,
    'milky_auto': handle_milky_auto,
    'qqRed_link': handle_qq_red_link,
    'terminal_link': handle_terminal_link,
    'dingtalk_link': handle_dingtalk_link,
    'qqGuild_link': handle_qq_guild_link,
    'qqGuildv2_link': handle_qq_guildv2_link,
    'qqGuildv2_webhook': handle_qq_guildv2_webhook,
    'discord_link': handle_discord_link,
    'kaiheila_link': handle_kaiheila_link,
    'xiaoheihe_link': handle_xiaoheihe_link,
    'mhyVila_link': handle_mhy_vila_link,
    'biliLive_link': handle_bili_live_link,
    'hackChat_link': handle_hackchat_link,
    'OPQBot_link': handle_opqbot_link,
    'telegram_poll': handle_telegram_poll,
    'fanbook_poll': handle_fanbook_poll,
    'dodo_link': handle_dodo_link,
    'dodo_poll': handle_dodo_poll,
    'dodobot_ea': handle_dodobot_ea,
    'dodobot_ea_tx': handle_dodobot_ea_tx,
    'update_check': handle_update_check,
    'update_get': handle_update_get,
    'update_replace': handle_update_replace,
    'multiLoginUI': handle_multi_login_ui,
    'multiLoginUI_asayc': handle_multi_login_ui_asayc,
    'nativeWinUI': handle_native_win_ui,
    'gocqhttp_lib_exe_model': handle_gocqhttp_lib_exe,
    'walleq_lib_exe_model': handle_walleq_lib_exe,
    'cwcb_lib_exe_model': handle_cwcb_lib_exe,
    'opqbot_lib_exe_model': handle_opqbot_lib_exe,
    'napcat_lib_exe_model': handle_napcat_lib_exe,
    'astralqsign_lib_exe_model': handle_astralqsign_lib_exe,
}


def dispatch(ctx, model_conf, mode):
    handler = MODEL_HANDLERS.get(model_conf.get('type'))
    if handler is None:
        return ModelResult.UNHANDLED
    return handler(ctx, model_conf, mode)
