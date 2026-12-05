# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/core/core/accountMetadataL10N.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   账号编辑元数据的显示标签；账号类型值保持稳定不翻译
'''

import OlivOS

ACCOUNT_METADATA_EN = {
    'Bot名称': 'Bot name',
    'Bot私钥': 'Bot private key',
    'B站直播间/游客': 'Bilibili Live/Guest',
    'B站直播间/登录': 'Bilibili Live/Login',
    'Discord/指定intents': 'Discord/Specific intents',
    'FF14终端': 'FF14 Terminal',
    'HTTP可以不填，反正也没实现': 'HTTP can be left blank; it is not implemented anyway',
    'HTTP地址': 'HTTP address',
    'Hack.Chat/私有': 'Hack.Chat/Private',
    'KOOK/消息兼容': 'KOOK/Message compatible',
    'Milky/自动': 'Milky/Auto',
    'Milky/自动/LLOneBot': 'Milky/Auto/LLOneBot',
    'Milky/自动/Lagrange': 'Milky/Auto/Lagrange',
    'Milky/自动/Yogurt': 'Milky/Auto/Yogurt',
    'OPQBot/正向WS': 'OPQBot/Forward WS',
    'QQ/GoCq/安卓平板': 'QQ/GoCq/Android Tablet',
    'QQ/GoCq/安卓手机': 'QQ/GoCq/Android Phone',
    'QQ/GoCq/安卓手表': 'QQ/GoCq/Android Watch',
    'QQ/GoCq/旧': 'QQ/GoCq/Legacy',
    'QQ/GoCq/默认': 'QQ/GoCq/Default',
    'QQ/NapCat/旧': 'QQ/NapCat/Legacy',
    'QQ/NapCat/默认': 'QQ/NapCat/Default',
    'QQ/OPQ/指定端口': 'QQ/OPQ/Specific port',
    'QQ/OPQ/指定端口/旧': 'QQ/OPQ/Specific port/Legacy',
    'QQ/OPQ/默认': 'QQ/OPQ/Default',
    'QQ/Wq/安卓平板': 'QQ/Wq/Android Tablet',
    'QQ/Wq/安卓手机': 'QQ/Wq/Android Phone',
    'QQ/Wq/安卓手表': 'QQ/Wq/Android Watch',
    'QQ/Wq/旧': 'QQ/Wq/Legacy',
    'QQ/Wq/默认': 'QQ/Wq/Default',
    'QQ号': 'QQ number',
    'QQ官方/公域/V1': 'QQ Official/Public/V1',
    'QQ官方/公域/V2': 'QQ Official/Public/V2',
    'QQ官方/公域/V2/Webhook': 'QQ Official/Public/V2/Webhook',
    'QQ官方/公域/V2/指定intents': 'QQ Official/Public/V2/Specific intents',
    'QQ官方/公域/V2/纯频道': 'QQ Official/Public/V2/Channels only',
    'QQ官方/公域/V2/纯频道/Webhook': 'QQ Official/Public/V2/Channels only/Webhook',
    'QQ官方/沙盒/V2': 'QQ Official/Sandbox/V2',
    'QQ官方/沙盒/V2/Webhook': 'QQ Official/Sandbox/V2/Webhook',
    'QQ官方/沙盒/V2/指定intents': 'QQ Official/Sandbox/V2/Specific intents',
    'QQ官方/私域/V1': 'QQ Official/Private/V1',
    'QQ官方/私域/V2': 'QQ Official/Private/V2',
    'QQ官方/私域/V2/Webhook': 'QQ Official/Private/V2/Webhook',
    'QQ官方/私域/V2/指定intents': 'QQ Official/Private/V2/Specific intents',
    'RED协议': 'RED protocol',
    'WS地址': 'WS address',
    'WS端口': 'WS port',
    'onebotV11/反向WS': 'onebotV11/Reverse WS',
    'onebotV11/反向WS/LLOneBot': 'onebotV11/Reverse WS/LLOneBot',
    'onebotV11/反向WS/Lagrange': 'onebotV11/Reverse WS/Lagrange',
    'onebotV11/反向WS/NapCat': 'onebotV11/Reverse WS/NapCat',
    'onebotV11/反向WS/Shamrock': 'onebotV11/Reverse WS/Shamrock',
    'onebotV11/正向WS': 'onebotV11/Forward WS',
    'onebotV11/正向WS/LLOneBot': 'onebotV11/Forward WS/LLOneBot',
    'onebotV11/正向WS/Lagrange': 'onebotV11/Forward WS/Lagrange',
    'onebotV11/正向WS/NapCat': 'onebotV11/Forward WS/NapCat',
    'onebotV11/正向WS/Shamrock': 'onebotV11/Forward WS/Shamrock',
    'onebotV12/正向WS': 'onebotV12/Forward WS',
    '主机': 'Host',
    '使用本方法需要已经安装较新版本QQ': 'Requires a recent version of QQ',
    '别野号': 'Villa ID',
    '启动后需要再运行特定版本微信': 'Requires a specific WeChat version after startup',
    '回调端口': 'Callback port',
    '地址': 'Address',
    '密码': 'Password',
    '密码可以留空': 'Password can be left blank',
    '密码留空即尝试使用扫码登录': 'Leave the password blank to try QR-code login',
    '已弃用': 'Deprecated',
    '微信/ComWeChat': 'WeChat/ComWeChat',
    '微信号': 'WeChat ID',
    '房间名称': 'Room name',
    '手动': 'Manual',
    '接口终端': 'API terminal',
    '服务地址': 'Service address',
    '服务端口': 'Service port',
    '机器人ID': 'Bot ID',
    '机器人令牌': 'Bot token',
    '渡渡语音/Dodo/V1': 'Dodo/V1',
    '渡渡语音/Dodo/V2': 'Dodo/V2',
    '直播间ID': 'Live room ID',
    '端口': 'Port',
    '米游社/大别野/公域': 'Miyoushe/Villa/Public',
    '米游社/大别野/沙盒': 'Miyoushe/Villa/Sandbox',
    '米游社/大别野/私域': 'Miyoushe/Villa/Private',
    '自定义': 'Custom',
    '虚拟终端': 'Virtual terminal',
    '请确保此BOT接入方式为Webhook': 'Make sure this bot uses Webhook access',
    '账号': 'Account',
    '钉钉': 'DingTalk',
    '需要已经安装不低于9.9.19版本QQ': 'Requires QQ 9.9.19 or later',
    '需要已经安装不低于9.9.22版本QQ': 'Requires QQ 9.9.22 or later',
    '需要已经安装不高于9.9.11版本QQ': 'Requires QQ 9.9.11 or earlier',
    '黑盒语音': 'HeyBox Voice',
    'QQ/NapCat/9.9.19': 'QQ/NapCat/9.9.19',
    'QQ/NapCat/9.9.11': 'QQ/NapCat/9.9.11',
    'KOOK': 'KOOK',
    'Discord': 'Discord',
    'Telegram': 'Telegram',
    'Fanbook': 'Fanbook',
    'Hack.Chat': 'Hack.Chat',
    'onebotV11/Http': 'onebotV11/HTTP',
    'onebotV11/Http/NapCat': 'onebotV11/HTTP/NapCat',
    'onebotV11/Http/LLOneBot': 'onebotV11/HTTP/LLOneBot',
    'onebotV11/Http/Lagrange': 'onebotV11/HTTP/Lagrange',
    'onebotV11/Http/Shamrock': 'onebotV11/HTTP/Shamrock',
    'QQ/GoCq/iPad': 'QQ/GoCq/iPad',
    'QQ/GoCq/iMac': 'QQ/GoCq/iMac',
}


def get_label(source, language=None):
    language = language or OlivOS.L10NAPI.get_language()
    if language == 'en-US':
        return ACCOUNT_METADATA_EN.get(source, source)
    return source


def value_label_map(source_map, language=None):
    return {key: get_label(value, language) for key, value in source_map.items()}


def label_translation_map(source_map, language=None):
    return {key: get_label(key, language) for key in source_map}
