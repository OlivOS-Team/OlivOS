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
import platform
import time

import OlivOS

modelName = 'bootModelAPI'


class ModelResult(enum.Enum):
    HANDLED = 1
    SKIP = 2
    UNHANDLED = 3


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
    ctx.start_component(model_conf['name'], plugin_proc, mode='processing')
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
    ctx.start_component(name, statistics_proc, mode='threading')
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
    ctx.start_component(name, webui_proc, mode='threading')
    schedule_status_packet = ctx.schedule_status_packet
    if schedule_status_packet is not None:
        ctx.procs[name].Proc_info.rx_queue.put(schedule_status_packet, block=False)
    return ModelResult.HANDLED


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
}


def dispatch(ctx, model_conf, mode):
    handler = MODEL_HANDLERS.get(model_conf.get('type'))
    if handler is None:
        return ModelResult.UNHANDLED
    return handler(ctx, model_conf, mode)
