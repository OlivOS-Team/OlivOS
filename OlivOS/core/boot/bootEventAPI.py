# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/core/boot/bootEventAPI.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   配置驱动事件扇出与账号更新广播
'''

# here put the import lib

modelName = 'bootEventAPI'


def emit_init_event(ctx, event_names):
    '''对应 call_system_event：按 system.event 与配置顺序投递 init 包。'''
    for event_name in event_names:
        for model_name in ctx.system_event(event_name):
            ctx.control.control_queue.put(
                ctx.control.packet('init', model_name),
                block=False,
            )


def emit_stop_type_event(ctx, event_names):
    '''对应 call_system_stop_type_event：按 system.type_event 投递 stop_type 包。'''
    for event_name in event_names:
        for model_type in ctx.system_type_event(event_name):
            ctx.control.control_queue.put(
                ctx.control.packet('stop_type', model_type),
                block=False,
            )


def apply_account_update(ctx, accounts):
    '''对应 call_account_update：替换账号字典并广播 account_update。'''
    import OlivOS

    ctx.account_bot_info_dict = accounts
    ctx.plugin_bot_info_dict = OlivOS.accountAPI.Account.getEnabledAccountData(accounts)
    ctx.control.control_queue.put(
        ctx.control.packet(
            'send', {
                'target': {
                    'type': 'all',
                    'fliter': 'control_only',
                },
                'data': {
                    'action': 'account_update',
                    'data': accounts,
                },
            }
        ),
        block=False,
    )
