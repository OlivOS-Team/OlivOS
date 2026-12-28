# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/nativeWinUIAPI.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   None
'''

import OlivOS
from OlivOS.core.L10N import L10NAPI

import base64
import os
import json
import pystray
import tkinter
import tkinter.messagebox
import olivos_booter
import threading
import uuid
import re
import datetime
import webbrowser
import platform
import logging.handlers
import sys
import time
import traceback
from pathlib import Path

from PIL import Image
from PIL import ImageTk

from tkinter import ttk

t = L10NAPI.t


dictColorContext = {
    'color_001': '#00A0EA',
    'color_002': '#BBE9FF',
    'color_003': '#40C3FF',
    'color_004': '#FFFFFF',
    'color_005': '#000000',
    'color_006': '#80D7FF'
}

gTerminalDataMax = 128
gTerminalDataStep = 8
gPluginPriorityLimit = 2 ** 31
# 密码窗口属于 Tk 主循环；保留窗口对象，避免控件环被其它线程回收。
gPasswordDialogWindows = []
# 托盘菜单内部键保持中文，避免改变与更新流程的比较逻辑；仅渲染时翻译。
MENU_LABELS = {
    '打开终端': 'Open terminal',
    '刷新': 'Refresh',
    '账号管理': 'Account management',
    'NapCat管理': 'NapCat management',
    'OPQBot管理': 'OPQBot management',
    'gocqhttp管理': 'gocqhttp management',
    'walleq管理': 'walleq management',
    'ComWeChat管理': 'ComWeChat management',
    '虚拟终端': 'Virtual terminal',
    '插件管理': 'Plugin management',
    '插件菜单': 'Plugin menu',
    '重载插件': 'Reload plugins',
    '社区论坛': 'Community forum',
    '重启OlivOS': 'Restart OlivOS',
    '退出OlivOS': 'Exit OlivOS',
}


def menu_label(label):
    if label in MENU_LABELS:
        return t(MENU_LABELS[label])
    if label.startswith('更新OlivOS'):
        suffix = t('[update available]') if label.endswith('[有更新!]') else ''
        return t('Update OlivOS') + suffix
    return label


class dock(OlivOS.API.Proc_templet):
    def __init__(
            self,
            Proc_name='native_nativeWinUI',
            scan_interval=0.001,
            dead_interval=1,
            rx_queue=None,
            tx_queue=None,
            logger_proc=None,
            control_queue=None,
            bot_info_dict=None,
            root_path=None
    ):
        OlivOS.API.Proc_templet.__init__(
            self,
            Proc_name=Proc_name,
            Proc_type='nativeWinUI',
            scan_interval=scan_interval,
            dead_interval=dead_interval,
            rx_queue=rx_queue,
            tx_queue=tx_queue,
            control_queue=control_queue,
            logger_proc=logger_proc
        )
        self.Proc_config['ready_for_restart'] = False
        self.webui_root = os.path.abspath(root_path or os.getcwd())
        self.bot_info = bot_info_dict
        self.busy = False
        self.UIObject = {}
        self.UIData = {}
        self.UIObject['root_window_on'] = False
        self.UIObject['root_shallow'] = None
        self.UIObject['root_OlivOS_terminal'] = None
        self.UIObject['root_OlivOS_terminal_data'] = []
        self.UIObject['root_OlivOS_terminal_data_max'] = gTerminalDataMax
        self.UIObject['root_gocqhttp_terminal'] = {}
        self.UIObject['root_gocqhttp_terminal_data'] = {}
        self.UIObject['root_gocqhttp_terminal_data_max'] = gTerminalDataMax
        self.UIObject['root_walleq_terminal'] = {}
        self.UIObject['root_walleq_terminal_data'] = {}
        self.UIObject['root_walleq_terminal_data_max'] = gTerminalDataMax
        self.UIObject['root_cwcb_terminal'] = {}
        self.UIObject['root_cwcb_terminal_data'] = {}
        self.UIObject['root_cwcb_terminal_data_max'] = gTerminalDataMax
        self.UIObject['root_opqbot_terminal'] = {}
        self.UIObject['root_opqbot_terminal_data'] = {}
        self.UIObject['root_opqbot_terminal_data_max'] = gTerminalDataMax
        self.UIObject['root_napcat_terminal'] = {}
        self.UIObject['root_napcat_terminal_data'] = {}
        self.UIObject['root_napcat_terminal_data_max'] = gTerminalDataMax
        self.UIObject['root_virtual_terminal_terminal'] = {}
        self.UIObject['root_virtual_terminal_terminal_data'] = {}
        self.UIObject['root_virtual_terminal_terminal_data_max'] = gTerminalDataMax
        self.UIObject['root_qrcode_window'] = {}
        self.UIObject['root_qrcode_window_thread'] = {}
        self.UIObject['root_qrcode_window_enable'] = False
        self.UIObject['root_plugin_edit'] = {}
        self.UIObject['root_plugin_edit_enable'] = False
        self.UIObject['root_plugin_edit_count'] = 0
        self.UIObject['flag_have_update'] = False
        self.UIObject['flag_first_account_list_update'] = True
        self.UIData['shallow_plugin_menu_list'] = None
        self.UIData['shallow_gocqhttp_menu_list'] = None
        self.UIData['shallow_walleq_menu_list'] = None
        self.UIData['shallow_cwcb_menu_list'] = None
        self.UIData['shallow_opqbot_menu_list'] = None
        self.UIData['shallow_napcat_menu_list'] = None
        self.UIData['shallow_virtual_terminal_menu_list'] = None
        self.UIData['shallow_account_menu_list'] = None
        self.UIData['shallow_plugin_data_dict'] = None
        self.UIData['shallow_account_list'] = []
        self.UIData['shallow_account_list_new'] = []
        self.UIData['shallow_account_list_initialized'] = False
        self.updateShallowMenuList()

    def run(self):
        self.UIObject['main_tk'] = tkinter.Tk()
        self.UIObject['main_tk'].withdraw()
        self.UIObject['main_tk'].iconbitmap('./resource/tmp_favoricon.ico')
        self.startShallowSend()
        self.process_msg()
        self.UIObject['main_tk'].mainloop()

    def on_control_rx(self, packet):
        if type(packet) is OlivOS.API.Control.packet:
            if 'send' == packet.action:
                if (
                    type(packet.key) is dict
                    and 'data' in packet.key
                    and type(packet.key['data'])
                    and 'action' in packet.key['data']
                ):
                    if 'account_update' == packet.key['data']['action']:
                        self.sendRxEvent('send', packet.key)

    def request_webui_password(self, password, migrated=False):
        """把 WebUI 一次性密码投递到本组件的 Tk 主循环展示。"""
        if not windows_desktop_available():
            raise OSError(t('Unable to show the WebUI password; reset it locally'))
        rx_queue = getattr(self.Proc_info, 'rx_queue', None)
        if rx_queue is None:
            raise OSError(t('Unable to show the WebUI password; reset it locally'))
        packet = OlivOS.API.Control.packet('send', {
            'target': {'type': 'nativeWinUI'},
            'data': {
                'action': 'webui_password',
                'password': password,
                'migrated': bool(migrated),
            },
        })
        try:
            rx_queue.put(packet, block=False)
        except Exception:
            raise OSError(t('Unable to show the WebUI password; reset it locally')) from None
        return True

    def process_msg(self):
        delay = 1 if self.busy else 20
        self.UIObject['main_tk'].after(delay, self.process_msg)
        self.mainrun()

    def update_account_msg(self):
        if self.UIObject['flag_first_account_list_update']:
            self.UIObject['main_tk'].after(60000, self.update_account_msg)
            self.UIObject['flag_first_account_list_update'] = False
        else:
            self.UIObject['main_tk'].after(300000, self.update_account_msg)
            self.updateShallowMenuAccountList()

    def mainrun(self):
        if True:
            if self.Proc_info.rx_queue.empty() or self.Proc_config['ready_for_restart']:
                self.busy = False
            else:
                self.busy = True
                try:
                    rx_packet_data = self.Proc_info.rx_queue.get(block=False)
                except Exception:
                    rx_packet_data = None
                if rx_packet_data is None:
                    pass
                elif not type(rx_packet_data) is OlivOS.API.Control.packet:
                    pass
                elif (
                    rx_packet_data.action == 'send'
                    and type(rx_packet_data.key) is dict
                    and 'data' in rx_packet_data.key
                    and 'action' in rx_packet_data.key['data']
                ):
                    terminal_kind = rx_packet_data.key['data']['action']
                    if terminal_kind in ('napcat', 'gocqhttp', 'walleq', 'ComWeChatBotClient',
                                         'opqbot', 'virtual_terminal'):
                        event = rx_packet_data.key['data']
                        bot = self.bot_info.get(event.get('hash'))
                        if (bot is None or not bot.enable or
                                event.get('account_platform', bot.platform) != bot.platform):
                            return
                    if 'account_update' == rx_packet_data.key['data']['action']:
                        self.bot_info = rx_packet_data.key['data']['data']
                        for key in ('root_gocqhttp_terminal', 'root_walleq_terminal', 'root_cwcb_terminal',
                                    'root_opqbot_terminal', 'root_napcat_terminal', 'root_virtual_terminal_terminal'):
                            for bot_hash, window in list(self.UIObject[key].items()):
                                bot = self.bot_info.get(bot_hash)
                                if bot is None or not bot.enable or window.bot.platform != bot.platform:
                                    window.stop()
                        self.UIData['shallow_napcat_menu_list'] = None
                        self.UIData['shallow_opqbot_menu_list'] = None
                        self.UIData['shallow_gocqhttp_menu_list'] = None
                        self.UIData['shallow_walleq_menu_list'] = None
                        self.UIData['shallow_cwcb_menu_list'] = None
                        self.UIData['shallow_virtual_terminal_menu_list'] = None
                        self.UIData['shallow_account_menu_list'] = None
                        self.updateAccountList(flagInit=True)
                        self.mergeAccountList()
                        self.updateShallowMenuList()
                    elif 'webui_password' == rx_packet_data.key['data']['action']:
                        password_data = rx_packet_data.key['data']
                        try:
                            show_password_dialog(
                                self.UIObject['main_tk'],
                                password_data['password'],
                                migrated=bool(password_data.get('migrated')),
                            )
                        except Exception:
                            # 窗口失败不能阻断托盘主循环；密码可通过本机重置入口恢复。
                            self.log(4, t('Failed to show the WebUI password window: ') + traceback.format_exc())
                    elif 'webui_password_reset' == rx_packet_data.key['data']['action']:
                        self.showWebUIPasswordReset()
                    elif 'webui_local_result' == rx_packet_data.key['data']['action']:
                        result = rx_packet_data.key['data']
                        if result.get('reset'):
                            self.UIData['webui_password_reset_active'] = False
                        if result.get('url'):
                            webbrowser.open(result['url'])
                        elif result.get('error'):
                            tkinter.messagebox.showerror('WebUI', result['error'], parent=self.UIObject['main_tk'])
                        else:
                            tkinter.messagebox.showinfo('WebUI', result['message'], parent=self.UIObject['main_tk'])
                    elif 'launcher_ready' == rx_packet_data.key['data']['action']:
                        self.updateShallowMenuList()
                        if self.UIObject['root_shallow'] is not None:
                            self.updateShallow()
                    elif 'restart_confirm' == rx_packet_data.key['data']['action']:
                        self.confirmOlivOSRestart()
                    elif 'instance_lifecycle' == rx_packet_data.key['data']['action']:
                        lifecycle = rx_packet_data.key['data']['data']
                        if lifecycle['operation'] == 'update' and lifecycle.get('reason') != 'instance_busy':
                            if lifecycle['phase'] == 'preparing':
                                self.UIData['update_attempt'] = lifecycle.get('request_id'), lifecycle.get('started_at')
                            else:
                                self.UIData.pop('update_attempt', None)
                                if self.UIObject['root_shallow'] is not None:
                                    icon = self.UIObject['root_shallow'].UIObject['shallow_root']
                                    icon.title = (t('Stopping the OlivOS update…')
                                                  if lifecycle['phase'] == 'cancelling' else 'OlivOS')
                        if self.UIObject['root_shallow'] is not None and lifecycle['phase'] != 'cancelling':
                            if lifecycle['phase'] == 'cancelled':
                                message = (t('OlivOS update stopped.') if lifecycle.get('reason') == 'user_cancelled'
                                           else t('OlivOS operation cancelled; check the log for the reason'))
                            elif lifecycle['phase'] == 'preparing':
                                message = t('Downloading and verifying the OlivOS update…')
                            else:
                                message = t('Restarting…')
                            self.UIObject['root_shallow'].UIObject['shallow_root'].notify(message)
                    elif 'update_data' == rx_packet_data.key['data']['action']:
                        self.UIData.update(rx_packet_data.key['data']['data'])
                        self.updateShallowMenuList()
                    elif 'update_account_list' == rx_packet_data.key['data']['action']:
                        self.updateShallowMenuAccountList()
                        if self.UIObject['root_shallow'] is not None:
                            self.updateShallow()
                    elif 'start_shallow' == rx_packet_data.key['data']['action']:
                        if self.UIObject['root_shallow'] is None:
                            self.startShallow()
                            self.startOlivOSTerminalUISend()
                        else:
                            self.updateShallow()
                            self.updatePluginEdit()
                    elif 'update_check_result' == rx_packet_data.key['data']['action']:
                        self.handleUpdateCheckResult(rx_packet_data.key['data'])
                    elif 'update_progress' == rx_packet_data.key['data']['action']:
                        self.showUpdateProgress(rx_packet_data.key['data'])
                    elif 'update_install_result' == rx_packet_data.key['data']['action']:
                        result = rx_packet_data.key['data']
                        if result.get('interactive_tray') and result['status'] != 'installing':
                            if result['status'] == 'initializing':
                                message = t('OlivOS is initializing; try again shortly')
                            elif result['status'] == 'download_failed':
                                message = t('Unable to download the update from any source.')
                            elif result['status'] == 'uac_cancelled':
                                message = t('Windows authorization cancelled. OlivOS is still running.')
                            elif result['status'] == 'permission_denied':
                                message = t('Cannot replace OlivOS or its backup. Check the installation permissions.')
                            else:
                                message = t('Unable to prepare the update. Check for updates again.')
                            self.notifyUpdate(message)
                    elif 'account_edit' == rx_packet_data.key['data']['action']:
                        if (
                            'event' in rx_packet_data.key['data']
                            and 'account_edit_on' == rx_packet_data.key['data']['event']
                            and 'bot_info' in rx_packet_data.key['data']
                            and type(rx_packet_data.key['data']['bot_info']) is dict
                        ):
                            OlivOS.multiLoginUIAPI.run_HostUI_asayc(
                                plugin_bot_info_dict=rx_packet_data.key['data']['bot_info'],
                                control_queue=self.Proc_info.control_queue
                            )
                    elif 'plugin_edit_menu_on' == rx_packet_data.key['data']['action']:
                        self.startPluginEdit()
                    elif 'logger' == rx_packet_data.key['data']['action']:
                        self.UIObject['root_OlivOS_terminal_data'].append(
                            rx_packet_data.key['data']['data']
                        )
                        if len(
                            self.UIObject['root_OlivOS_terminal_data']
                        ) > self.UIObject['root_OlivOS_terminal_data_max']:
                            self.UIObject['root_OlivOS_terminal_data'].pop(0)
                        if self.UIObject['root_OlivOS_terminal'] is not None:
                            self.UIObject['root_OlivOS_terminal'].tree_add_line(
                                rx_packet_data.key['data']['data']
                            )
                    elif 'napcat' == rx_packet_data.key['data']['action']:
                        if 'event' in rx_packet_data.key['data']:
                            if 'init' == rx_packet_data.key['data']['event']:
                                if self.UIData['shallow_napcat_menu_list'] is None:
                                    self.UIData['shallow_napcat_menu_list'] = []
                                if 'hash' in rx_packet_data.key['data']:
                                    if self.isAccountEnabled(rx_packet_data.key['data']['hash']):
                                        tmp_title = '%s' % (
                                            str(
                                                self.bot_info[rx_packet_data.key['data']['hash']].id
                                            )
                                        )
                                        self.UIData['shallow_napcat_menu_list'].append(
                                            [
                                                tmp_title,
                                                rx_packet_data.key['data']['hash'],
                                                '',
                                                'napcat'
                                            ]
                                        )
                                        self.updateShallowMenuList()
                                if self.UIObject['root_shallow'] is not None:
                                    self.updateShallow()
                                self.startNapCatTerminalUISend(rx_packet_data.key['data']['hash'])
                            elif 'log' == rx_packet_data.key['data']['event']:
                                if (
                                    'hash' in rx_packet_data.key['data']
                                    and 'data' in rx_packet_data.key['data']
                                ):
                                    hash = rx_packet_data.key['data']['hash']
                                    if hash not in self.UIObject['root_napcat_terminal_data']:
                                        self.UIObject['root_napcat_terminal_data'][hash] = []
                                    self.UIObject['root_napcat_terminal_data'][hash].append(
                                        rx_packet_data.key['data']['data']
                                    )
                                    if len(
                                        self.UIObject['root_napcat_terminal_data'][hash]
                                    ) > self.UIObject['root_napcat_terminal_data_max']:
                                        self.UIObject['root_napcat_terminal_data'][hash].pop(0)
                                    if hash in self.UIObject['root_napcat_terminal']:
                                        self.UIObject['root_napcat_terminal'][hash].tree_add_line(
                                            rx_packet_data.key['data']['data']
                                        )
                            elif 'qrcode' == rx_packet_data.key['data']['event']:
                                if (
                                    'hash' in rx_packet_data.key['data']
                                    and 'path' in rx_packet_data.key['data']
                                ):
                                    hash = rx_packet_data.key['data']['hash']
                                    if self.isAccountEnabled(hash):
                                        if hash in self.UIObject['root_qrcode_window']:
                                            try:
                                                self.UIObject['root_qrcode_window'][hash].stop()
                                            except Exception:
                                                pass
                                        self.UIObject['root_qrcode_window'][hash] = QRcodeUI(
                                            Model_name='qrcode_window',
                                            logger_proc=self.Proc_info.logger_proc.log,
                                            root=self,
                                            root_tk=None,
                                            bot=self.bot_info[hash],
                                            path=rx_packet_data.key['data']['path']
                                        )
                                        self.UIObject['root_qrcode_window'][hash].start()
                            elif 'napcat_terminal_on' == rx_packet_data.key['data']['event']:
                                if 'hash' in rx_packet_data.key['data']:
                                    self.startNapCatTerminalUI(rx_packet_data.key['data']['hash'])
                    elif 'gocqhttp' == rx_packet_data.key['data']['action']:
                        if 'event' in rx_packet_data.key['data']:
                            if 'init' == rx_packet_data.key['data']['event']:
                                if self.UIData['shallow_gocqhttp_menu_list'] is None:
                                    self.UIData['shallow_gocqhttp_menu_list'] = []
                                if 'hash' in rx_packet_data.key['data']:
                                    if self.isAccountEnabled(rx_packet_data.key['data']['hash']):
                                        tmp_title = '%s' % (
                                            str(
                                                self.bot_info[rx_packet_data.key['data']['hash']].id
                                            )
                                        )
                                        self.UIData['shallow_gocqhttp_menu_list'].append(
                                            [
                                                tmp_title,
                                                rx_packet_data.key['data']['hash'],
                                                '',
                                                'gocqhttp'
                                            ]
                                        )
                                        self.updateShallowMenuList()
                                if self.UIObject['root_shallow'] is not None:
                                    self.updateShallow()
                                self.startGoCqhttpTerminalUISend(rx_packet_data.key['data']['hash'])
                            elif 'log' == rx_packet_data.key['data']['event']:
                                if (
                                    'hash' in rx_packet_data.key['data']
                                    and 'data' in rx_packet_data.key['data']
                                ):
                                    hash = rx_packet_data.key['data']['hash']
                                    if hash not in self.UIObject['root_gocqhttp_terminal_data']:
                                        self.UIObject['root_gocqhttp_terminal_data'][hash] = []
                                    self.UIObject['root_gocqhttp_terminal_data'][hash].append(
                                        rx_packet_data.key['data']['data']
                                    )
                                    if len(
                                        self.UIObject['root_gocqhttp_terminal_data'][hash]
                                    ) > self.UIObject['root_gocqhttp_terminal_data_max']:
                                        self.UIObject['root_gocqhttp_terminal_data'][hash].pop(0)
                                    if hash in self.UIObject['root_gocqhttp_terminal']:
                                        self.UIObject['root_gocqhttp_terminal'][hash].tree_add_line(
                                            rx_packet_data.key['data']['data']
                                        )
                            elif 'qrcode' == rx_packet_data.key['data']['event']:
                                if (
                                    'hash' in rx_packet_data.key['data']
                                    and 'path' in rx_packet_data.key['data']
                                ):
                                    hash = rx_packet_data.key['data']['hash']
                                    if self.isAccountEnabled(hash):
                                        if hash in self.UIObject['root_qrcode_window']:
                                            try:
                                                self.UIObject['root_qrcode_window'][hash].stop()
                                            except Exception:
                                                pass
                                        self.UIObject['root_qrcode_window'][hash] = QRcodeUI(
                                            Model_name='qrcode_window',
                                            logger_proc=self.Proc_info.logger_proc.log,
                                            root=self,
                                            root_tk=None,
                                            bot=self.bot_info[hash],
                                            path=rx_packet_data.key['data']['path']
                                        )
                                        self.UIObject['root_qrcode_window'][hash].start()
                            elif 'token_get' == rx_packet_data.key['data']['event']:
                                if (
                                    'hash' in rx_packet_data.key['data']
                                    and 'token' in rx_packet_data.key['data']
                                ):
                                    hash = rx_packet_data.key['data']['hash']
                                    self.setGoCqhttpModelSend(
                                        hash=rx_packet_data.key['data']['hash'],
                                        data=rx_packet_data.key['data']['token']
                                    )
                            elif 'gocqhttp_terminal_on' == rx_packet_data.key['data']['event']:
                                if 'hash' in rx_packet_data.key['data']:
                                    self.startGoCqhttpTerminalUI(rx_packet_data.key['data']['hash'])
                    elif 'walleq' == rx_packet_data.key['data']['action']:
                        if 'event' in rx_packet_data.key['data']:
                            if 'init' == rx_packet_data.key['data']['event']:
                                if self.UIData['shallow_walleq_menu_list'] is None:
                                    self.UIData['shallow_walleq_menu_list'] = []
                                if 'hash' in rx_packet_data.key['data']:
                                    if self.isAccountEnabled(rx_packet_data.key['data']['hash']):
                                        tmp_title = '%s' % (
                                            str(
                                                self.bot_info[rx_packet_data.key['data']['hash']].id
                                            )
                                        )
                                        self.UIData['shallow_walleq_menu_list'].append(
                                            [
                                                tmp_title,
                                                rx_packet_data.key['data']['hash'],
                                                '',
                                                'walleq'
                                            ]
                                        )
                                        self.updateShallowMenuList()
                                if self.UIObject['root_shallow'] is not None:
                                    self.updateShallow()
                                self.startWalleQTerminalUISend(rx_packet_data.key['data']['hash'])
                            elif 'log' == rx_packet_data.key['data']['event']:
                                if (
                                    'hash' in rx_packet_data.key['data']
                                    and 'data' in rx_packet_data.key['data']
                                ):
                                    hash = rx_packet_data.key['data']['hash']
                                    if hash not in self.UIObject['root_walleq_terminal_data']:
                                        self.UIObject['root_walleq_terminal_data'][hash] = []
                                    self.UIObject['root_walleq_terminal_data'][hash].append(
                                        rx_packet_data.key['data']['data']
                                    )
                                    if len(
                                        self.UIObject['root_walleq_terminal_data'][hash]
                                    ) > self.UIObject['root_walleq_terminal_data_max']:
                                        self.UIObject['root_walleq_terminal_data'][hash].pop(0)
                                    if hash in self.UIObject['root_walleq_terminal']:
                                        self.UIObject['root_walleq_terminal'][hash].tree_add_line(
                                            rx_packet_data.key['data']['data']
                                        )
                            elif 'qrcode' == rx_packet_data.key['data']['event']:
                                if (
                                    'hash' in rx_packet_data.key['data']
                                    and 'path' in rx_packet_data.key['data']
                                ):
                                    hash = rx_packet_data.key['data']['hash']
                                    if self.isAccountEnabled(hash):
                                        if hash in self.UIObject['root_qrcode_window']:
                                            try:
                                                self.UIObject['root_qrcode_window'][hash].stop()
                                            except Exception:
                                                pass
                                        self.UIObject['root_qrcode_window'][hash] = QRcodeUI(
                                            Model_name='qrcode_window',
                                            logger_proc=self.Proc_info.logger_proc.log,
                                            root=self,
                                            root_tk=None,
                                            bot=self.bot_info[hash],
                                            path=rx_packet_data.key['data']['path']
                                        )
                                        self.UIObject['root_qrcode_window'][hash].start()
                            elif 'walleq_terminal_on' == rx_packet_data.key['data']['event']:
                                if 'hash' in rx_packet_data.key['data']:
                                    self.startWalleQTerminalUI(rx_packet_data.key['data']['hash'])
                    elif 'ComWeChatBotClient' == rx_packet_data.key['data']['action']:
                        if 'event' in rx_packet_data.key['data']:
                            if 'init' == rx_packet_data.key['data']['event']:
                                if self.UIData['shallow_cwcb_menu_list'] is None:
                                    self.UIData['shallow_cwcb_menu_list'] = []
                                if 'hash' in rx_packet_data.key['data']:
                                    if self.isAccountEnabled(rx_packet_data.key['data']['hash']):
                                        tmp_title = '%s' % (
                                            str(
                                                self.bot_info[rx_packet_data.key['data']['hash']].id
                                            )
                                        )
                                        self.UIData['shallow_cwcb_menu_list'].append(
                                            [
                                                tmp_title,
                                                rx_packet_data.key['data']['hash'],
                                                '',
                                                'ComWeChatBotClient'
                                            ]
                                        )
                                        self.updateShallowMenuList()
                                if self.UIObject['root_shallow'] is not None:
                                    self.updateShallow()
                                self.startCWCBTerminalUISend(rx_packet_data.key['data']['hash'])
                            elif 'log' == rx_packet_data.key['data']['event']:
                                if (
                                    'hash' in rx_packet_data.key['data']
                                    and 'data' in rx_packet_data.key['data']
                                ):
                                    hash = rx_packet_data.key['data']['hash']
                                    if hash not in self.UIObject['root_cwcb_terminal_data']:
                                        self.UIObject['root_cwcb_terminal_data'][hash] = []
                                    self.UIObject['root_cwcb_terminal_data'][hash].append(
                                        rx_packet_data.key['data']['data']
                                    )
                                    if len(
                                        self.UIObject['root_cwcb_terminal_data'][hash]
                                    ) > self.UIObject['root_cwcb_terminal_data_max']:
                                        self.UIObject['root_cwcb_terminal_data'][hash].pop(0)
                                    if hash in self.UIObject['root_cwcb_terminal']:
                                        self.UIObject['root_cwcb_terminal'][hash].tree_add_line(
                                            rx_packet_data.key['data']['data']
                                        )
                            elif 'cwcb_terminal_on' == rx_packet_data.key['data']['event']:
                                if 'hash' in rx_packet_data.key['data']:
                                    self.startCWCBTerminalUI(rx_packet_data.key['data']['hash'])
                    elif 'opqbot' == rx_packet_data.key['data']['action']:
                        if 'event' in rx_packet_data.key['data']:
                            if 'init' == rx_packet_data.key['data']['event']:
                                if self.UIData['shallow_opqbot_menu_list'] is None:
                                    self.UIData['shallow_opqbot_menu_list'] = []
                                if 'hash' in rx_packet_data.key['data']:
                                    if self.isAccountEnabled(rx_packet_data.key['data']['hash']):
                                        tmp_title = '%s' % (
                                            str(
                                                self.bot_info[rx_packet_data.key['data']['hash']].id
                                            )
                                        )
                                        self.UIData['shallow_opqbot_menu_list'].append(
                                            [
                                                tmp_title,
                                                rx_packet_data.key['data']['hash'],
                                                '',
                                                'opqbot'
                                            ]
                                        )
                                        self.updateShallowMenuList()
                                if self.UIObject['root_shallow'] is not None:
                                    self.updateShallow()
                                self.startOPQBotTerminalUISend(rx_packet_data.key['data']['hash'])
                            elif 'log' == rx_packet_data.key['data']['event']:
                                if (
                                    'hash' in rx_packet_data.key['data']
                                    and 'data' in rx_packet_data.key['data']
                                ):
                                    hash = rx_packet_data.key['data']['hash']
                                    if hash not in self.UIObject['root_opqbot_terminal_data']:
                                        self.UIObject['root_opqbot_terminal_data'][hash] = []
                                    self.UIObject['root_opqbot_terminal_data'][hash].append(
                                        rx_packet_data.key['data']['data']
                                    )
                                    if len(
                                        self.UIObject['root_opqbot_terminal_data'][hash]
                                    ) > self.UIObject['root_opqbot_terminal_data_max']:
                                        self.UIObject['root_opqbot_terminal_data'][hash].pop(0)
                                    if hash in self.UIObject['root_opqbot_terminal']:
                                        self.UIObject['root_opqbot_terminal'][hash].tree_add_line(
                                            rx_packet_data.key['data']['data']
                                        )
                            elif 'qrcode' == rx_packet_data.key['data']['event']:
                                if (
                                    'hash' in rx_packet_data.key['data']
                                    and 'path' in rx_packet_data.key['data']
                                ):
                                    hash = rx_packet_data.key['data']['hash']
                                    path = rx_packet_data.key['data']['path']
                                    self.sendOpenQRcodeUrl(hash, path)
                            elif 'opqbot_terminal_on' == rx_packet_data.key['data']['event']:
                                if 'hash' in rx_packet_data.key['data']:
                                    self.startOPQBotTerminalUI(rx_packet_data.key['data']['hash'])
                    elif 'virtual_terminal' == rx_packet_data.key['data']['action']:
                        if 'event' in rx_packet_data.key['data']:
                            if 'init' == rx_packet_data.key['data']['event']:
                                if self.UIData['shallow_virtual_terminal_menu_list'] is None:
                                    self.UIData['shallow_virtual_terminal_menu_list'] = []
                                if 'hash' in rx_packet_data.key['data']:
                                    if self.isAccountEnabled(rx_packet_data.key['data']['hash']):
                                        tmp_title = '%s' % (
                                            str(
                                                self.bot_info[rx_packet_data.key['data']['hash']].id
                                            )
                                        )
                                        self.UIData['shallow_virtual_terminal_menu_list'].append(
                                            [
                                                tmp_title,
                                                rx_packet_data.key['data']['hash'],
                                                '',
                                                'virtual_terminal'
                                            ]
                                        )
                                        self.updateShallowMenuList()
                                if self.UIObject['root_shallow'] is not None:
                                    self.updateShallow()
                                self.startVirtualTerminalUISend(rx_packet_data.key['data']['hash'])
                            elif 'virtual_terminal_on' == rx_packet_data.key['data']['event']:
                                if 'hash' in rx_packet_data.key['data']:
                                    self.startVirtualTerminalUI(rx_packet_data.key['data']['hash'])
                            elif 'log' == rx_packet_data.key['data']['event']:
                                if (
                                    'hash' in rx_packet_data.key['data']
                                    and 'data' in rx_packet_data.key['data']
                                    and 'name' in rx_packet_data.key['data']
                                ):
                                    user_conf = {
                                        "user_name": t('Unknown'),
                                        "user_id": "-1",
                                        "flag_group": True,
                                        "target_id": "-1",
                                        "group_role": "member",
                                    }
                                    if (
                                        "user_conf" in rx_packet_data.key['data']
                                        and rx_packet_data.key['data']["user_conf"] is not None
                                    ):
                                        user_conf.update(rx_packet_data.key['data']["user_conf"])
                                    hash = rx_packet_data.key['data']['hash']
                                    if hash not in (
                                        self.UIObject['root_virtual_terminal_terminal_data']
                                    ):
                                        (
                                            self.UIObject
                                            ['root_virtual_terminal_terminal_data']
                                            [hash]
                                        ) = []
                                    (
                                        self.UIObject['root_virtual_terminal_terminal_data'][hash]
                                        .append(rx_packet_data.key['data'])
                                    )
                                    if len(
                                        self.UIObject['root_virtual_terminal_terminal_data'][hash]
                                    ) > self.UIObject['root_virtual_terminal_terminal_data_max']:
                                        (
                                            self.UIObject
                                            ['root_virtual_terminal_terminal_data']
                                            [hash]
                                            .pop(0)
                                        )
                                    if hash in self.UIObject['root_virtual_terminal_terminal']:
                                        (
                                            self.UIObject['root_virtual_terminal_terminal'][hash]
                                            .tree_add_line(rx_packet_data.key['data'], user_conf)
                                        )
                    elif 'OlivOS_terminal_on' == rx_packet_data.key['data']['action']:
                        self.startOlivOSTerminalUI()

    def getPlatformDisplayName(self, bot_info):
        """
        获取协议端显示名称
        """
        try:
            if bot_info and hasattr(bot_info, 'platform') and bot_info.platform:
                platform_platform = str(bot_info.platform.get('platform', ''))
                platform_sdk = str(bot_info.platform.get('sdk', ''))
                platform_model = str(bot_info.platform.get('model', ''))
                server_auto = (
                    str(bot_info.post_info.auto)
                    if (
                        hasattr(bot_info, 'post_info')
                        and hasattr(bot_info.post_info, 'auto')
                    )
                    else 'False'
                )
                server_type = (
                    str(bot_info.post_info.type)
                    if (
                        hasattr(bot_info, 'post_info')
                        and hasattr(bot_info.post_info, 'type')
                    )
                    else 'post'
                )

                list_data_check = [
                    platform_platform,
                    platform_sdk,
                    platform_model,
                    server_auto,
                    server_type
                ]
                # 使用 accountTypeMappingList 进行匹配
                for type_this in OlivOS.accountMetadataAPI.accountTypeList:
                    flag_hit = True
                    if type_this in OlivOS.accountMetadataAPI.accountTypeMappingList:
                        for list_data_check_i in range(len(list_data_check)):
                            if list_data_check[list_data_check_i] != str(
                                OlivOS.accountMetadataAPI.accountTypeMappingList[type_this][list_data_check_i]
                            ):
                                flag_hit = False
                                break
                        if flag_hit:
                            return OlivOS.accountMetadataAPI.getAccountLabel(type_this)
                # 如果找不到完全匹配，尝试只匹配前三个参数（platform, sdk, model）
                for type_this in OlivOS.accountMetadataAPI.accountTypeList:
                    if type_this in OlivOS.accountMetadataAPI.accountTypeMappingList:
                        mapping = OlivOS.accountMetadataAPI.accountTypeMappingList[type_this]
                        if (
                            len(mapping) >= 3
                            and str(mapping[0]) == platform_platform
                            and str(mapping[1]) == platform_sdk
                            and str(mapping[2]) == platform_model
                        ):
                            return OlivOS.accountMetadataAPI.getAccountLabel(type_this)
        except Exception:
            pass
        return OlivOS.accountMetadataAPI.getAccountLabel('自定义')

    def getAccountDisplayInfo(self, botHash, bot_info, flagInit=False):
        """
        获取账号显示信息（名称和协议端）
        """
        account_name = t('Unknown account')
        try:
            account_name = str(bot_info.id)
        except Exception:
            pass
        if not flagInit:
            try:
                fake_event = OlivOS.API.Event(
                    OlivOS.contentAPI.fake_sdk_event(
                        bot_info=bot_info,
                        fakename='nativeWinUI'
                    ),
                    None
                )
                res_data = fake_event.get_login_info(bot_info)
                if res_data and res_data.get('active') and 'data' in res_data:
                    account_name = res_data['data'].get('name', str(bot_info.id))
                    account_name = f'{account_name}({str(bot_info.id)})'
                else:
                    account_name = str(bot_info.id) if hasattr(bot_info, 'id') else t('Unknown account')
            except Exception:
                try:
                    account_name = str(bot_info.id) if hasattr(bot_info, 'id') else t('Unknown account')
                except Exception:
                    pass
        platform_name = self.getPlatformDisplayName(bot_info)
        return account_name, platform_name

    def isAccountEnabled(self, bot_hash):
        return (
            type(self.bot_info) is dict
            and bot_hash in self.bot_info
            and getattr(self.bot_info[bot_hash], 'enable', True) is True
        )

    def updateAccountList(self, flagInit=False):
        self.UIData['shallow_account_list_new'] = []
        if self.bot_info and type(self.bot_info) is dict:
            for botHash, bot_info in self.bot_info.items():
                if getattr(bot_info, 'enable', True) is not True:
                    continue
                account_name, platform_name = self.getAccountDisplayInfo(botHash, bot_info, flagInit=flagInit)
                self.UIData['shallow_account_list_new'].append((botHash, account_name, platform_name))
            self.UIData['shallow_account_list_new'].sort(key=lambda x: x[1])

    def mergeAccountList(self):
        self.UIData['shallow_account_list'] = self.UIData['shallow_account_list_new']
        self.UIData['shallow_account_list_initialized'] = True
        return True

    def updateShallowMenuAccountList(self):
        self.updateAccountList()
        if self.mergeAccountList():
            self.updateShallowMenuList()

    def updateShallowMenuAccountListSendFunc(self):
        def resFunc():
            self.updateShallowMenuAccountListSend()
        return resFunc

    def updateShallowMenuAccountListSend(self):
        self.sendRxEvent('send', {
            'target': {
                'type': 'nativeWinUI'
            },
            'data': {
                'action': 'update_account_list'
            }
        }
        )

    def updateShallowMenuList(self):
        launcher = olivos_booter.runtime_info()
        tmp_new = []
        account_items = []
        account_list = self.UIData['shallow_account_list']
        account_count = len(account_list)
        if not self.UIData['shallow_account_list_initialized']:
            self.updateAccountList(flagInit=True)
            self.mergeAccountList()
            account_list = self.UIData['shallow_account_list']
            account_count = len(account_list)
        for botHash, account_name, platform_name in account_list:
            account_items.append(['account_info', f"{account_name} - {platform_name}", botHash])

        self.UIData['shallow_menu_list'] = []
        self.UIData['shallow_menu_list'].extend([
            ['打开终端', self.startOlivOSTerminalUISend]
        ])
        # 账号菜单项
        account_menu_title = t('[{0}] accounts', account_count)
        account_list_final = []
        if account_items:
            account_list_final = account_items
        account_refresh = [
            ['SEPARATOR'],
            ['刷新', self.updateShallowMenuAccountListSendFunc()]
        ]
        self.UIData['shallow_menu_list'].extend([
            ['account_menu', account_menu_title, account_list_final + account_refresh, account_count]
        ])
        self.UIData['shallow_menu_list'].extend([
            ['SEPARATOR']
        ])
        self.UIData['shallow_menu_list'].extend([
            ['账号管理', self.startAccountEditSendFunc()],
            ['NapCat管理', self.UIData['shallow_napcat_menu_list']],
            ['OPQBot管理', self.UIData['shallow_opqbot_menu_list']],
            ['gocqhttp管理', self.UIData['shallow_gocqhttp_menu_list']],
            ['walleq管理', self.UIData['shallow_walleq_menu_list']],
            ['ComWeChat管理', self.UIData['shallow_cwcb_menu_list']],
            ['虚拟终端', self.UIData['shallow_virtual_terminal_menu_list']],
            ['插件管理', self.startPluginEditSend],
            ['插件菜单', self.UIData['shallow_plugin_menu_list']],
            ['重载插件', self.sendPluginRestart],
            ['社区论坛', self.sendOpenForum],
            ['更新OlivOS',
             self.sendOlivOSUpdateGet if (launcher.get('update_supported') and launcher.get('ready')
                                          and OlivOS.updateAPI.update_identity()) else None],
            ['重启OlivOS',
             self.sendOlivOSRestart if launcher.get('restart_supported') and launcher.get('ready') else None],
            ['退出OlivOS', self.setOlivOSExit]
        ])

        for data_this in self.UIData['shallow_menu_list']:
            if data_this[0] in ['NapCat管理', 'OPQBot管理', 'gocqhttp管理', 'walleq管理', 'ComWeChat管理', '虚拟终端']:
                if data_this[1] is not None:
                    tmp_new.append(data_this)
            elif data_this[0] in ['更新OlivOS']:
                if self.UIObject['flag_have_update']:
                    data_this[0] += '[有更新!]'
                tmp_new.append(data_this)
            else:
                tmp_new.append(data_this)
        self.UIData['shallow_menu_list'] = tmp_new

    def startAccountEditSendFunc(self):
        def resFunc():
            self.startAccountEditSend()
        return resFunc

    def startAccountEditSend(self):
        self.sendControlEventSend(
            'call_system_event', {
                'action': [
                    'account_edit_asayc_start',
                    'account_edit_asayc_do'
                ]
            }
        )

    def startGoCqhttpTerminalUISendFunc(self, hash):
        def resFunc():
            self.startGoCqhttpTerminalUISend(hash)
        return resFunc

    def startWalleQTerminalUISendFunc(self, hash):
        def resFunc():
            self.startWalleQTerminalUISend(hash)
        return resFunc

    def startCWCBTerminalUISendFunc(self, hash):
        def resFunc():
            self.startCWCBTerminalUISend(hash)
        return resFunc

    def startOPQBotTerminalUISendFunc(self, hash):
        def resFunc():
            self.startOPQBotTerminalUISend(hash)
        return resFunc

    def startNapCatTerminalUISendFunc(self, hash):
        def resFunc():
            self.startNapCatTerminalUISend(hash)
        return resFunc

    def startGoCqhttpTerminalUISend(self, hash):
        self.sendRxEvent(
            'send', {
                'target': {
                    'type': 'nativeWinUI'
                },
                'data': {
                    'action': 'gocqhttp',
                    'event': 'gocqhttp_terminal_on',
                    'hash': hash,
                }
            }
        )

    def startWalleQTerminalUISend(self, hash):
        self.sendRxEvent(
            'send', {
                'target': {
                    'type': 'nativeWinUI'
                },
                'data': {
                    'action': 'walleq',
                    'event': 'walleq_terminal_on',
                    'hash': hash,
                }
            }
        )

    def startCWCBTerminalUISend(self, hash):
        self.sendRxEvent(
            'send', {
                'target': {
                    'type': 'nativeWinUI'
                },
                'data': {
                    'action': 'ComWeChatBotClient',
                    'event': 'cwcb_terminal_on',
                    'hash': hash,
                }
            }
        )

    def startOPQBotTerminalUISend(self, hash):
        self.sendRxEvent(
            'send', {
                'target': {
                    'type': 'nativeWinUI'
                },
                'data': {
                    'action': 'opqbot',
                    'event': 'opqbot_terminal_on',
                    'hash': hash,
                }
            }
        )

    def startNapCatTerminalUISend(self, hash):
        self.sendRxEvent(
            'send', {
                'target': {
                    'type': 'nativeWinUI'
                },
                'data': {
                    'action': 'napcat',
                    'event': 'napcat_terminal_on',
                    'hash': hash,
                }
            }
        )

    def startGoCqhttpTerminalUI(self, hash):
        if self.isAccountEnabled(hash):
            if hash in self.UIObject['root_gocqhttp_terminal']:
                try:
                    self.UIObject['root_gocqhttp_terminal'][hash].lift()
                except Exception:
                    pass
            else:
                self.UIObject['root_gocqhttp_terminal'][hash] = gocqhttpTerminalUI(
                    Model_name='gocqhttp_terminal',
                    logger_proc=self.Proc_info.logger_proc.log,
                    root=self,
                    root_tk=None,
                    bot=self.bot_info[hash]
                )
                self.UIObject['root_gocqhttp_terminal'][hash].start()

    def startWalleQTerminalUI(self, hash):
        if self.isAccountEnabled(hash):
            if hash in self.UIObject['root_walleq_terminal']:
                try:
                    self.UIObject['root_walleq_terminal'][hash].lift()
                except Exception:
                    pass
            else:
                self.UIObject['root_walleq_terminal'][hash] = walleqTerminalUI(
                    Model_name='walleq_terminal',
                    logger_proc=self.Proc_info.logger_proc.log,
                    root=self,
                    root_tk=None,
                    bot=self.bot_info[hash]
                )
                self.UIObject['root_walleq_terminal'][hash].start()

    def startCWCBTerminalUI(self, hash):
        if self.isAccountEnabled(hash):
            if hash in self.UIObject['root_cwcb_terminal']:
                try:
                    self.UIObject['root_cwcb_terminal'][hash].lift()
                except Exception:
                    pass
            else:
                self.UIObject['root_cwcb_terminal'][hash] = CWCBTerminalUI(
                    Model_name='cwcb_terminal',
                    logger_proc=self.Proc_info.logger_proc.log,
                    root=self,
                    root_tk=None,
                    bot=self.bot_info[hash]
                )
                self.UIObject['root_cwcb_terminal'][hash].start()

    def startOPQBotTerminalUI(self, hash):
        if self.isAccountEnabled(hash):
            if hash in self.UIObject['root_opqbot_terminal']:
                try:
                    self.UIObject['root_opqbot_terminal'][hash].lift()
                except Exception:
                    pass
            else:
                self.UIObject['root_opqbot_terminal'][hash] = opqbotTerminalUI(
                    Model_name='opqbot_terminal',
                    logger_proc=self.Proc_info.logger_proc.log,
                    root=self,
                    root_tk=None,
                    bot=self.bot_info[hash]
                )
                self.UIObject['root_opqbot_terminal'][hash].start()

    def startNapCatTerminalUI(self, hash):
        if self.isAccountEnabled(hash):
            if hash in self.UIObject['root_napcat_terminal']:
                try:
                    self.UIObject['root_napcat_terminal'][hash].lift()
                except Exception:
                    pass
            else:
                self.UIObject['root_napcat_terminal'][hash] = napcatTerminalUI(
                    Model_name='napcat_terminal',
                    logger_proc=self.Proc_info.logger_proc.log,
                    root=self,
                    root_tk=None,
                    bot=self.bot_info[hash]
                )
                self.UIObject['root_napcat_terminal'][hash].start()

    def startVirtualTerminalUISendFunc(self, hash):
        def resFunc():
            self.startVirtualTerminalUISend(hash)

        return resFunc

    def startVirtualTerminalUISend(self, hash):
        self.sendRxEvent(
            'send', {
                'target': {
                    'type': 'nativeWinUI'
                },
                'data': {
                    'action': 'virtual_terminal',
                    'event': 'virtual_terminal_on',
                    'hash': hash,
                }
            }
        )

    def startVirtualTerminalUI(self, hash):
        if self.isAccountEnabled(hash):
            if hash in self.UIObject['root_virtual_terminal_terminal']:
                try:
                    self.UIObject['root_virtual_terminal_terminal'][hash].lift()
                except Exception:
                    pass
            else:
                self.UIObject['root_virtual_terminal_terminal'][hash] = VirtualTerminalUI(
                    Model_name='virtual_terminal',
                    logger_proc=self.Proc_info.logger_proc.log,
                    root=self,
                    root_tk=None,
                    bot=self.bot_info[hash]
                )
                self.UIObject['root_virtual_terminal_terminal'][hash].start()

    def startOlivOSTerminalUISend(self):
        self.sendRxEvent(
            'send', {
                'target': {
                    'type': 'nativeWinUI'
                },
                'data': {
                    'action': 'OlivOS_terminal_on'
                }
            }
        )

    def startOlivOSTerminalUI(self):
        existing: 'OlivOSTerminalUI' = self.UIObject.get('root_OlivOS_terminal')
        if existing is not None:
            try:
                existing.lift()
            except Exception:
                pass
        else:
            self.UIObject['root_OlivOS_terminal'] = OlivOSTerminalUI(
                Model_name='OlivOS_terminal',
                logger_proc=self.Proc_info.logger_proc.log,
                root=self,
                root_tk=None
            )
            self.UIObject['root_OlivOS_terminal'].start()

    def setGoCqhttpModelSend(self, hash, data):
        self.sendControlEventSend(
            'send', {
                'target': {
                    'type': 'gocqhttp_lib_exe_model',
                    'hash': hash
                },
                'data': {
                    'action': 'input',
                    'data': data
                }
            }
        )

    def setWalleQModelSend(self, hash, data):
        self.sendControlEventSend(
            'send', {
                'target': {
                    'type': 'walleq_lib_exe_model',
                    'hash': hash
                },
                'data': {
                    'action': 'input',
                    'data': data
                }
            }
        )

    def setCWCBModelSend(self, hash, data):
        self.sendControlEventSend(
            'send', {
                'target': {
                    'type': 'cwcb_lib_exe_model',
                    'hash': hash
                },
                'data': {
                    'action': 'input',
                    'data': data
                }
            }
        )

    def setOPQBotModelSend(self, hash, data):
        self.sendControlEventSend(
            'send', {
                'target': {
                    'type': 'opqbot_lib_exe_model',
                    'hash': hash
                },
                'data': {
                    'action': 'input',
                    'data': data
                }
            }
        )

    def setNapCatModelSend(self, hash, data):
        self.sendControlEventSend(
            'send', {
                'target': {
                    'type': 'napcat_lib_exe_model',
                    'hash': hash
                },
                'data': {
                    'action': 'input',
                    'data': data
                }
            }
        )

    def setVirtualModelSend(self, hash, data, user_conf=None):
        self.sendControlEventSend(
            'send', {
                'target': {
                    'type': 'terminal_link',
                    'hash': hash
                },
                'data': {
                    'action': 'input',
                    'data': data,
                    'user_conf': user_conf
                }
            }
        )

    def startPluginEditSend(self):
        self.sendRxEvent(
            'send', {
                'target': {
                    'type': 'nativeWinUI'
                },
                'data': {
                    'action': 'plugin_edit_menu_on'
                }
            }
        )

    def sendRxEvent(self, action, data):
        if self.Proc_info.rx_queue is not None:
            self.Proc_info.rx_queue.put(
                OlivOS.API.Control.packet(
                    action,
                    data
                ),
                block=False
            )

    def startPluginEdit(self):
        count_str = str(self.UIObject['root_plugin_edit_count'])
        # self.UIObject['root_plugin_edit_count'] += 1
        if count_str not in self.UIObject['root_plugin_edit']:
            self.UIObject['root_plugin_edit'][count_str] = {}
            self.UIObject['root_plugin_edit'][count_str]['obj'] = pluginManageUI(
                Model_name='shallow_menu_plugin_manage',
                logger_proc=self.Proc_info.logger_proc.log,
                root=self,
                key=count_str
            )
            self.UIObject['root_plugin_edit'][count_str]['obj'].start()

    def updatePluginEdit(self):
        try:
            for obj_this in self.UIObject['root_plugin_edit']:
                try:
                    self.UIObject['root_plugin_edit'][obj_this]['obj'].tree_load()
                except Exception:
                    pass
        except Exception:
            pass

    def setOlivOSExit(self):
        self.sendControlEvent('exit_total')

    def openWebUI(self):
        def open_local():
            try:
                result = {'url': OlivOS.webUI.serverAPI.local_login_url(self.webui_root)}
            except (OSError, ValueError):
                result = {'error': t(
                    'Unable to connect to the WebUI local management endpoint; make sure WebUI is running'
                )}
            self.sendRxEvent('send', {'data': dict(result, action='webui_local_result')})
        threading.Thread(target=open_local, daemon=True).start()

    def changeWebUIPassword(self):
        self.sendRxEvent('send', {'data': {'action': 'webui_password_reset'}})

    def askWebUIPassword(self):
        """返回 (新密码, 确认密码)，取消或关闭返回 None。"""
        color = dictColorContext
        minimum = OlivOS.webUI.authAPI.PASSWORD_MIN_LENGTH
        parent = self.UIObject['main_tk']
        dialog = tkinter.Toplevel(parent)
        dialog.title(t('Change WebUI password'))
        dialog.resizable(width=False, height=False)
        width, height = 460, 286
        dialog.geometry('%dx%d+%d+%d' % (
            width, height,
            max(0, (dialog.winfo_screenwidth() - width) // 2),
            max(0, (dialog.winfo_screenheight() - height) // 3),
        ))
        dialog.configure(bg=color['color_001'])
        dialog.transient(parent)
        dialog.grab_set()
        result = {}
        status = tkinter.StringVar(dialog, value=t('The password must be at least {0} characters.', minimum))

        def close(value=None):
            result['value'] = value
            try:
                dialog.grab_release()
            except tkinter.TclError:
                pass
            dialog.destroy()

        def dialog_button(text, command, x, width=130):
            node = tkinter.Button(
                dialog, text=text, command=command, bd=0,
                activebackground=color['color_002'], activeforeground=color['color_001'],
                bg=color['color_003'], fg=color['color_004'], relief='groove'
            )
            node.bind('<Enter>', lambda event: node.configure(bg=color['color_006']))
            node.bind('<Leave>', lambda event: node.configure(bg=color['color_003']))
            node.place(x=x, y=232, width=width, height=34)
            return node

        def password_input(row):
            """密码框与可见性切换按钮；切换只影响显示，不读出也不改动输入值。"""
            value = tkinter.StringVar(dialog)
            entry = tkinter.Entry(
                dialog, textvariable=value, show='*', bd=0,
                bg=color['color_004'], fg=color['color_005'], insertbackground=color['color_005'],
                font=('TkDefaultFont 11')
            )
            entry.place(x=100, y=row, width=286, height=30)
            canvas = tkinter.Canvas(dialog, width=30, height=30, bg=color['color_001'],
                                    highlightthickness=0, cursor='hand2')
            canvas.place(x=392, y=row, width=30, height=30)
            state = {'visible': False}

            def draw_eye():
                visible = state['visible']
                stroke = color['color_004']
                canvas.delete('all')
                canvas.create_rectangle(0, 0, 30, 30, outline='', fill=color['color_001'])
                canvas.create_oval(3, 9, 27, 21, outline=stroke, width=2)
                canvas.create_oval(11, 12, 19, 18, fill=stroke, outline=stroke)
                if visible:
                    # 斜杠眼表示点击隐藏；睁眼表示点击显示。
                    canvas.create_line(3, 5, 27, 25, fill=stroke, width=2)

            def toggle(event=None):
                state['visible'] = not state['visible']
                entry.configure(show='' if state['visible'] else '*')
                draw_eye()
                status.set(
                    t('Password is visible; be aware of your surroundings.')
                    if state['visible'] else t('Password hidden.')
                )
                entry.focus_set()

            canvas.bind('<Button-1>', toggle)
            draw_eye()
            return entry, value

        def refresh(event=None):
            password = password_value.get()
            if confirmation_value.get() and password != confirmation_value.get():
                status.set(t('The passwords do not match.'))
            elif password and len(password) < minimum:
                status.set(t('{0} more characters needed (at least {1}).', minimum - len(password), minimum))
            else:
                status.set(t('The password must be at least {0} characters.', minimum))

        def submit(event=None):
            password = password_value.get()
            confirmation = confirmation_value.get()
            error = OlivOS.webUI.authAPI.password_validation_error(password, confirmation)
            if error is not None:
                status.set(error)
                target = password_entry if len(password) < minimum else confirmation_entry
                target.focus_set()
                if target is confirmation_entry:
                    target.select_range(0, tkinter.END)
                return
            close((password, confirmation))

        tkinter.Label(
            dialog, text=t('Change WebUI password'), bg=color['color_001'], fg=color['color_004'],
            anchor='w', font=('TkDefaultFont 13 bold')
        ).place(x=20, y=14, width=420, height=26)
        tkinter.Label(
            dialog, text=t(
                'After changing, current sessions expire immediately; '
                'if forgotten, reset from tray or terminal.'
            ),
            bg=color['color_001'], fg=color['color_002'], justify='left', anchor='w'
        ).place(x=20, y=44, width=420, height=22)
        tkinter.Label(
            dialog, text=t('New password'), bg=color['color_001'], fg=color['color_004'], anchor='w'
        ).place(x=20, y=80, width=76, height=30)
        password_entry, password_value = password_input(80)
        tkinter.Label(
            dialog, text=t('Confirm password'), bg=color['color_001'], fg=color['color_004'], anchor='w'
        ).place(x=20, y=126, width=76, height=30)
        confirmation_entry, confirmation_value = password_input(126)
        tkinter.Label(
            dialog, textvariable=status, bg=color['color_001'], fg=color['color_002'],
            justify='left', anchor='nw', wraplength=420
        ).place(x=20, y=170, width=420, height=44)
        dialog_button(t('Confirm change'), submit, 95, 130)
        dialog_button(t('Cancel'), close, 245, 120)
        for widget in (password_entry, confirmation_entry):
            widget.bind('<KeyRelease>', refresh)
            widget.bind('<Return>', submit)
        dialog.bind('<Escape>', lambda event: close())
        dialog.protocol('WM_DELETE_WINDOW', close)
        try:
            dialog.iconbitmap('./resource/tmp_favoricon.ico')
        except tkinter.TclError:
            # 图标缺失只影响窗口外观，不能因此阻止修改密码。
            pass
        password_entry.focus_set()
        dialog.wait_window()
        return result.get('value')

    def showWebUIPasswordReset(self):
        if self.UIData.get('webui_password_reset_active'):
            return
        self.UIData['webui_password_reset_active'] = True
        try:
            answer = self.askWebUIPassword()
        except tkinter.TclError:
            answer = None
        if not answer:
            self.UIData['webui_password_reset_active'] = False
            return
        password = answer[0]

        def reset_local():
            try:
                record = OlivOS.webUI.authAPI.password_record(password)
                online = OlivOS.webUI.authAPI.set_local_password(self.webui_root, record)
                result = {'message': (
                    t('Password updated; existing sessions have expired.') if online
                    else t('Password updated; takes effect on next WebUI start.')
                )}
            except (OSError, ValueError) as error:
                result = {'error': t(
                    'Password reset failed: {0}',
                    str(error) or t('Check the local management endpoint and auth file permissions'),
                )}
            self.sendRxEvent('send', {'data': dict(result, action='webui_local_result', reset=True)})
        threading.Thread(target=reset_local, daemon=True).start()

    def sendPluginControlEventFunc(self, pluginNameSpace, eventName):
        def resFunc():
            self.sendPluginControlEvent(pluginNameSpace, eventName)

        return resFunc

    def sendPluginControlEvent(self, pluginNameSpace, eventName):
        self.sendControlEventSend(
            'send', {
                'target': {
                    'type': 'plugin'
                },
                'data': {
                    'action': 'plugin_menu',
                    'namespace': pluginNameSpace,
                    'event': eventName
                }
            }
        )

    def pluginPriorityInfo(self, pluginNameSpace):
        priority_dict = self.UIData.get('shallow_plugin_priority_dict', {})
        return priority_dict.get(pluginNameSpace, {})

    def sendPluginPriority(self, pluginNameSpace, priority):
        """写入 conf/plugin_priority.json 并让插件加载器热生效；priority=None 表示恢复默认。"""
        priority_path = os.path.join(self.webui_root, OlivOS.pluginAPI.plugin_priority_path)
        try:
            with open(priority_path, 'r', encoding='utf-8') as priority_file:
                document = json.loads(priority_file.read())
            if not isinstance(document, dict) or not isinstance(document.get('plugins', {}), dict):
                raise ValueError
        except FileNotFoundError:
            document = {'version': 1, 'plugins': {}}
        except (OSError, ValueError):
            tkinter.messagebox.showerror(
                t('Plugin priority'),
                t('The plugin priority file is invalid; repair conf/plugin_priority.json first'),
            )
            return False
        document.setdefault('version', 1)
        document.setdefault('plugins', {})
        if priority is None:
            document['plugins'].pop(pluginNameSpace, None)
        elif isinstance(document['plugins'].get(pluginNameSpace), dict):
            document['plugins'][pluginNameSpace]['priority'] = priority
        else:
            document['plugins'][pluginNameSpace] = {'priority': priority}
        try:
            os.makedirs(os.path.dirname(priority_path), exist_ok=True)
            with open(priority_path, 'w', encoding='utf-8') as priority_file:
                json.dump(document, priority_file, ensure_ascii=False, indent=4)
                priority_file.write('\n')
        except OSError as e:
            tkinter.messagebox.showerror(t('Plugin priority'), t('Plugin priority save failed: {0}', str(e)))
            return False
        self.sendControlEventSend(
            'send', {
                'target': {
                    'type': 'plugin',
                    'fliter': 'control_only'
                },
                'data': {
                    'action': 'plugin_priority_reload'
                }
            }
        )
        return True

    def setPluginPriorityTop(self, pluginNameSpace):
        priority_dict = self.UIData.get('shallow_plugin_priority_dict', {})
        priority_list = [
            item_this.get('effective') for item_this in priority_dict.values()
            if type(item_this.get('effective')) is int
        ]
        if len(priority_list) > 0:
            priority_top = min(priority_list) - 1
            if priority_top < 0:
                tkinter.messagebox.showerror(
                    t('Plugin priority'), t('A plugin already uses priority 0; cannot move further up.')
                )
                return
            self.sendPluginPriority(pluginNameSpace, priority_top)

    def setPluginPriorityBottom(self, pluginNameSpace):
        priority_dict = self.UIData.get('shallow_plugin_priority_dict', {})
        priority_list = [
            item_this.get('effective') for item_this in priority_dict.values()
            if type(item_this.get('effective')) is int
        ]
        if len(priority_list) > 0:
            self.sendPluginPriority(pluginNameSpace, max(priority_list) + 1)

    def resetPluginPriority(self, pluginNameSpace):
        self.sendPluginPriority(pluginNameSpace, None)

    def sendControlEventSend(self, action, data):
        if self.Proc_info.control_queue is not None:
            self.Proc_info.control_queue.put(
                OlivOS.API.Control.packet(
                    action,
                    data
                ),
                block=False
            )

    def sendControlEvent(self, eventName: str):
        if self.UIObject['root_shallow'] is not None:
            self.UIObject['root_shallow'].UIObject['shallow_root'].notify(
                t('Exiting…')
            )
        if self.Proc_info.control_queue is not None:
            self.Proc_info.control_queue.put(
                OlivOS.API.Control.packet(eventName, self.Proc_name),
                block=False
            )

    def sendPluginRestart(self):
        if self.UIObject['root_shallow'] is not None:
            self.UIObject['root_shallow'].UIObject['shallow_root'].notify(
                t('Reloading…')
            )
        if self.Proc_info.control_queue is not None:
            self.Proc_info.control_queue.put(
                OlivOS.API.Control.packet('restart_send', 'plugin'),
                block=False
            )

    def sendOlivOSRestart(self):
        if self.Proc_info.rx_queue is not None:
            self.Proc_info.rx_queue.put(OlivOS.API.Control.packet('send', {
                'data': {'action': 'restart_confirm'},
            }), block=False)

    def confirmOlivOSRestart(self):
        launcher = olivos_booter.runtime_info()
        if not launcher.get('restart_supported'):
            tkinter.messagebox.showerror(
                t('Restart OlivOS'), t('Restart requires the OlivOS launcher'), parent=self.UIObject['main_tk'])
            return
        if not launcher.get('ready'):
            tkinter.messagebox.showerror(
                t('Restart OlivOS'), t('OlivOS is initializing; try again shortly'), parent=self.UIObject['main_tk'])
            return
        if tkinter.messagebox.askyesno(
                t('Restart OlivOS'), t('Restart OlivOS? All accounts and plugins will briefly stop.'),
                parent=self.UIObject['main_tk']):
            if self.Proc_info.control_queue is not None:
                self.Proc_info.control_queue.put(OlivOS.API.Control.packet('restart_total', {
                    'started_at': time.time(),
                }), block=False)

    def showUpdateProgress(self, data):
        if (data.get('request_id'), data.get('started_at')) != self.UIData.get('update_attempt'):
            return
        tray = self.UIObject['root_shallow']
        if tray is None:
            return
        icon = tray.UIObject['shallow_root']
        status = data.get('status')
        if status == 'downloading':
            size, total = data['downloaded'], data.get('total')
            text = ('%d%%' % (size * 100 // total) if total and size <= total else '%.1f MiB' % (size / 1048576))
            title = t('Downloading OlivOS: {0}', text)
        elif status == 'authorizing':
            title = t('Confirm the Windows prompt to update OlivOS.')
        elif status == 'extracting':
            title = t('Extracting the OlivOS update…')
        else:
            title = t('Preparing the OlivOS update…')
        if icon.title != title:
            icon.title = title
            if status == 'authorizing':
                icon.notify(title)

    def notifyUpdate(self, message):
        if self.UIObject['root_shallow'] is not None:
            self.UIObject['root_shallow'].UIObject['shallow_root'].notify(message)

    def sendOlivOSUpdateGet(self):
        if self.Proc_info.control_queue is not None:
            self.notifyUpdate(t('Checking for updates…'))
            self.Proc_info.control_queue.put(OlivOS.API.Control.packet('update_check', {
                'source': 'tray', 'started_at': time.time(),
            }), block=False)

    def handleUpdateCheckResult(self, result):
        status = result['status']
        if status != 'busy':
            self.UIObject['flag_have_update'] = status == 'available'
            self.updateShallowMenuList()
            if self.UIObject['root_shallow'] is not None:
                self.updateShallow()
        if not result.get('interactive_tray'):
            return
        if status == 'available':
            channel = t('Beta channel') if result['channel'] == 'beta' else t('Stable channel')
            message = t('Install OlivOS {0} ({1})? The running version is {2}. OlivOS will restart.',
                        result['install_tag'], channel, result['current_tag'])
            if tkinter.messagebox.askyesno(t('Install OlivOS update'), message, parent=self.UIObject['main_tk']):
                self.Proc_info.control_queue.put(OlivOS.API.Control.packet('update_install', {
                    'source': 'tray', 'started_at': time.time(), 'request_id': uuid.uuid4().hex,
                    'candidate_id': result['candidate_id'],
                }), block=False)
        elif status == 'latest':
            self.notifyUpdate(t('OlivOS is up to date'))
        elif status == 'ahead':
            self.notifyUpdate(t('The running version is newer than this channel'))
        elif status == 'busy':
            self.notifyUpdate(t('OlivOS is already restarting or updating'))
        elif status == 'unsupported':
            self.notifyUpdate(t('This installation does not support automatic updates.'))
        else:
            self.notifyUpdate(result.get('error') or t('Unable to check for OlivOS updates'))

    def sendOpenForum(self):
        if self.UIObject['root_shallow'] is not None:
            self.UIObject['root_shallow'].UIObject['shallow_root'].notify(
                t('Opening community forum…')
            )
        forum_url = 'https://forum.olivos.run/'
        if platform.system() == 'Windows':
            self.sendOpenWebviewEvent('forum_page', t('OlivOS Forum'), forum_url, forward_webui=False)
        else:
            try:
                if not webbrowser.open(forum_url):
                    raise webbrowser.Error(forum_url)
            except webbrowser.Error as error_info:
                tkinter.messagebox.showerror("webbrowser.Error", error_info)

    def sendOpenQRcodeUrl(self, hash, url):
        if (
            type(self.bot_info) is dict
            and self.isAccountEnabled(hash)
        ):
            try:
                res = tkinter.messagebox.askquestion(
                    t('Please use account {0} to scan', self.bot_info[hash].id),
                    t('Use the built-in browser?'),
                )
                if res == 'yes':
                    self.sendOpenWebviewEvent(
                        f'qrcode_page={hash}', t('Please use account {0} to scan', self.bot_info[hash].id), url
                    )
                else:
                    webbrowser.open(url)
            except webbrowser.Error as error_info:
                tkinter.messagebox.showerror("webbrowser.Error", error_info)

    def sendOpenWebviewEvent(
        self,
        name: str,
        title: str,
        url: str,
        forward_webui: bool = True
    ):
        OlivOS.webviewUIAPI.sendOpenWebviewPage(
            self.Proc_info.control_queue,
            name,
            title,
            url,
            forward_webui=forward_webui
        )

    def startShallowSend(self):
        self.sendRxEvent('send', {
            'target': {
                'type': 'nativeWinUI'
            },
            'data': {
                'action': 'start_shallow'
            }
        })

    def startShallow(self):
        releaseBase64Data('./resource', 'tmp_favoricon.ico', OlivOS.data.favoricon)
        if self.UIObject['root_shallow'] is None:
            self.UIObject['root_shallow'] = shallow(
                name='OlivOS',
                image='./resource/tmp_favoricon.ico',
                root=self
            )
            self.UIObject['root_shallow'].start()

    def updateShallow(self):
        if self.UIObject['root_shallow'] is not None:
            self.UIObject['root_shallow'].refresh()


class QRcodeUI(object):
    def __init__(self, Model_name, logger_proc=None, root=None, root_tk=None, bot=None, path=None):
        self.Model_name = Model_name
        self.root = root
        self.root_tk = root_tk
        self.bot = bot
        self.path = path
        self.UIObject = {}
        self.UIData = {}
        self.UIConfig = {}
        self.logger_proc = logger_proc
        self.UIConfig.update(dictColorContext)

    def start(self):
        self.UIObject['root'] = tkinter.Toplevel()
        self.UIObject['root'].title(t('Scan the QR code with account [{0}]', str(self.bot.id)))
        self.UIObject['root'].geometry('500x500')
        self.UIObject['root'].resizable(
            width=False,
            height=False
        )
        self.UIObject['root'].configure(bg=self.UIConfig['color_001'])

        self.UIObject['root_qrcode_img_data'] = Image.open(self.path)
        try:
            self.UIObject['root_qrcode_img_data'] = self.UIObject['root_qrcode_img_data'].resize(
                (500, 500),
                (
                    Image.Resampling.LANCZOS
                    if hasattr(Image, 'Resampling')
                    else Image.LANCZOS
                )
            )
        except AttributeError:
            self.UIObject['root_qrcode_img_data'] = self.UIObject['root_qrcode_img_data'].resize(
                (500, 500),
                Image.ANTIALIAS
            )
        self.UIObject['root_qrcode_img'] = ImageTk.PhotoImage(self.UIObject['root_qrcode_img_data'])
        self.UIObject['root_qrcode_label'] = tkinter.Label(self.UIObject['root'])
        self.UIObject['root_qrcode_label'].config(image=self.UIObject['root_qrcode_img'])
        self.UIObject['root_qrcode_label'].image = self.UIObject['root_qrcode_img']
        self.UIObject['root_qrcode_label'].pack()

        self.UIObject['root'].iconbitmap('./resource/tmp_favoricon.ico')

        self.UIObject['root'].after(180 * 1000, self.sleepExit)
        self.UIObject['root'].mainloop()

        self.exit()

    def exit(self):
        pass

    def sleepExit(self):
        self.stop()

    def stop(self):
        self.UIObject['root'].quit()
        self.UIObject['root'].destroy()


# ---------------------------- 基类 ----------------------------
class BaseTerminalUI:
    """所有终端UI的基类，提供通用的布局、事件处理和生命周期管理"""

    # 子类可覆盖的配置
    WINDOW_TITLE = "Terminal"
    WINDOW_SIZE = "800x600"
    MIN_SIZE = (800, 600)
    # 网格列权重配置，默认4列 (col0权重0, col1权重2, col2权重2, col3权重0)
    COLUMN_WEIGHTS = [(0, 0), (1, 2), (2, 2), (3, 0)]
    # 是否包含发送按钮 (有些子类可能不需要)
    HAS_SEND_BUTTON = True
    # 是否包含输入框标签
    HAS_INPUT_LABEL = True

    def __init__(self, Model_name, logger_proc=None, root=None, root_tk=None, bot=None):
        self.Model_name = Model_name
        self.root = root
        self.root_tk = root_tk
        self.bot = bot
        self.UIObject = {}
        self.UIData = {}
        self.UIConfig = {}
        self.logger_proc = logger_proc
        self.UIConfig.update(dictColorContext)  # 全局颜色配置

    # ========== 模板方法 ==========
    def start(self):
        """启动UI的主流程，子类可覆盖部分步骤"""
        self._build_main_window()
        self._build_tree()
        self._build_scrollbar()
        if self.HAS_INPUT_LABEL:
            self._build_input_area()
        if self.HAS_SEND_BUTTON:
            self._build_send_button()
        self._build_extra_controls()   # 子类可添加额外控件
        self._post_build()             # 收尾工作（图标、协议、历史日志等）
        self.UIObject['root'].mainloop()
        self.exit()

    def _build_main_window(self):
        """创建主窗口，配置几何和网格权重"""
        self.UIObject['root'] = tkinter.Toplevel()
        self.UIObject['root'].title(self.get_window_title())
        self.UIObject['root'].geometry(self.WINDOW_SIZE)
        self.UIObject['root'].minsize(*self.MIN_SIZE)
        self._config_grid_weights()
        self.UIObject['root'].resizable(width=True, height=True)
        self.UIObject['root'].configure(bg=self.UIConfig['color_001'])

    def _config_grid_weights(self):
        """配置网格行/列权重"""
        self.UIObject['root'].grid_rowconfigure(0, weight=15)
        self.UIObject['root'].grid_rowconfigure(1, weight=0)
        for col, weight in self.COLUMN_WEIGHTS:
            self.UIObject['root'].grid_columnconfigure(col, weight=weight)

    def _build_tree(self):
        """创建日志树形视图"""
        self.UIObject['style'] = ttk.Style()
        fix_Treeview_color(self.UIObject['style'])

        self.UIObject['tree'] = ttk.Treeview(self.UIObject['root'])
        self.UIObject['tree']['show'] = 'headings'
        self.UIObject['tree']['columns'] = ('DATA',)
        # 计算列宽（基于窗口宽度）
        width = int(self.WINDOW_SIZE.split('x')[0]) - 15 * 2 - 18 - 5
        self.UIObject['tree'].column('DATA', width=width)
        self.UIObject['tree'].heading('DATA', text=t('Log'))
        self.UIObject['tree']['selectmode'] = 'browse'

        self.UIObject['tree_rightkey_menu'] = tkinter.Menu(self.UIObject['root'], tearoff=False)
        self.UIObject['tree'].bind('<Button-3>', lambda x: self.tree_rightKey(x))

        # grid布局，默认跨越前3列（如果列数不同，子类可覆盖）
        self.UIObject['tree'].grid(
            row=0, column=0, sticky="nsew", rowspan=1, columnspan=3,
            padx=(15, 0), pady=(15, 0), ipadx=0, ipady=0
        )

    def _build_scrollbar(self):
        """创建垂直滚动条"""
        self.UIObject['tree_yscroll'] = ttk.Scrollbar(
            self.UIObject['root'], orient="vertical", command=self.UIObject['tree'].yview
        )
        self.UIObject['tree_yscroll'].grid(
            row=0, column=3, sticky="nsw", rowspan=1, columnspan=1,
            padx=(0, 15), pady=(15, 0), ipadx=0, ipady=0
        )
        self.UIData['flag_tree_is_bottom'] = True
        self.UIObject['tree'].configure(
            yscrollcommand=self._scroll_onChange(self.UIObject['tree_yscroll'].set)
        )

    def _build_input_area(self):
        """创建输入框"""
        self._root_Entry_init(
            obj_root='root', obj_name='root_input', str_name='root_input_StringVar',
            x=15, y=self._get_input_y(), width_t=0, width=self._get_input_width(),
            height=24, action=None, title=self._get_input_label_text()
        )
        self.UIObject['root_input'].bind("<Return>", self._root_Entry_enter_Func('root_input'))
        self.UIObject['root_input'].grid(
            row=1, column=0, sticky="s", rowspan=1, columnspan=2,
            padx=(15, 0), pady=(8, 15), ipadx=0, ipady=4
        )

    def _build_send_button(self):
        """创建发送按钮"""
        self._root_Button_init(
            name='root_button_save', text='>', command=self._root_Entry_enter_Func('root_input'),
            x=self._get_button_x(), y=self._get_input_y(), width=16, height=1
        )
        self.UIObject['root_button_save'].grid(
            row=1, column=2, sticky="swe", rowspan=1, columnspan=2,
            padx=(0, 15), pady=(8, 15), ipadx=8, ipady=0
        )

    def _build_extra_controls(self):
        """子类可覆盖以添加额外控件（如OlivOS的等级选择下拉框）"""
        pass

    def _post_build(self):
        """收尾工作：图标、关闭协议、加载历史日志"""
        try:
            self.UIObject['root'].iconbitmap('./resource/tmp_favoricon.ico')
        except Exception:
            pass
        self.UIObject['root'].protocol("WM_DELETE_WINDOW", self.stop)
        self._tree_init_line()

    # ========== 辅助计算方法 ==========
    def get_window_title(self):
        """子类可覆盖提供动态标题"""
        if self.bot:
            return f"{t(self.WINDOW_TITLE)} - {str(self.bot.id)}"
        return t(self.WINDOW_TITLE)

    def _get_input_y(self):
        """输入框的Y坐标（基于窗口高度）"""
        height = int(self.WINDOW_SIZE.split('x')[1])
        return height - 15 * 1 - 24

    def _get_input_width(self):
        """输入框宽度"""
        width = int(self.WINDOW_SIZE.split('x')[0])
        return width - 15 * 2

    def _get_button_x(self):
        width = int(self.WINDOW_SIZE.split('x')[0])
        return width - 15 * 2 - 5

    def _get_input_label_text(self):
        """输入框前的标签文字（一般不需要）"""
        return ''

    # ========== 通用事件和方法 ==========
    def _scroll_onChange(self, command):
        def res(*arg, **kwarg):
            if arg[1] == '1.0':
                self.UIData['flag_tree_is_bottom'] = True
            else:
                self.UIData['flag_tree_is_bottom'] = False
            return command(*arg, **kwarg)
        return res

    def tree_rightKey(self, event):
        self.UIObject['tree_rightkey_menu'].delete(0, tkinter.END)
        self.UIObject['tree_rightkey_menu'].add_command(label=t('View'), command=lambda: self._rightKey_action('show'))
        self.UIObject['tree_rightkey_menu'].add_command(label=t('Copy'), command=lambda: self._rightKey_action('copy'))
        self._add_extra_menu_items()   # 子类可添加额外菜单项
        self.UIObject['tree_rightkey_menu'].post(event.x_root, event.y_root)

    def _add_extra_menu_items(self):
        """子类可覆盖添加额外的右键菜单项"""
        pass

    def _rightKey_action(self, action: str):
        if action == 'show':
            msg = get_tree_force(self.UIObject['tree'])['text']
            if len(msg) > 0:
                tkinter.messagebox.showinfo(t('Log content'), msg)
        elif action == 'copy':
            msg = get_tree_force(self.UIObject['tree'])['text']
            if len(msg) > 0:
                self.UIObject['root'].clipboard_clear()
                self.UIObject['root'].clipboard_append(msg)
                self.UIObject['root'].update()

    def _root_Entry_enter_Func(self, name):
        def resFunc(*arg, **kwarg):
            self._root_Entry_enter(name, None)
        return resFunc

    def _root_Entry_enter(self, name, event):
        """子类必须实现具体的发送逻辑"""
        raise NotImplementedError(t('Subclasses must implement _root_Entry_enter'))

    def _root_Entry_init(
        self, obj_root, obj_name, str_name, x, y, width_t, width, height, action,
        title='',
        mode='NONE'
    ):
        """通用输入框初始化（带标签，但标签通常不用）"""
        if title:
            self.UIObject[obj_name + '=Label'] = tkinter.Label(self.UIObject[obj_root], text=title)
            self.UIObject[obj_name + '=Label'].configure(bg=self.UIConfig['color_001'], fg=self.UIConfig['color_004'])
        self.UIData[str_name] = tkinter.StringVar()
        self.UIObject[obj_name] = tkinter.Entry(
            self.UIObject[obj_root], textvariable=self.UIData[str_name], font=('TkDefaultFont 12')
        )
        self.UIObject[obj_name].configure(bg=self.UIConfig['color_004'], fg=self.UIConfig['color_005'], bd=0)
        if mode == 'SAFE':
            self.UIObject[obj_name].configure(show='●')
        if width > 0:
            self.UIObject[obj_name].configure(width=width)

    def _root_Button_init(self, name, text, command, x, y, width, height):
        self.UIObject[name] = tkinter.Button(
            self.UIObject['root'], text=text, command=command, bd=0,
            activebackground=self.UIConfig['color_002'], activeforeground=self.UIConfig['color_001'],
            bg=self.UIConfig['color_003'], fg=self.UIConfig['color_004'], relief='groove', height=height
        )
        self.UIObject[name].bind('<Enter>', lambda e: self._button_action(name, '<Enter>'))
        self.UIObject[name].bind('<Leave>', lambda e: self._button_action(name, '<Leave>'))

    def _button_action(self, name, action):
        if name in self.UIObject:
            if action == '<Enter>':
                self.UIObject[name].configure(bg=self.UIConfig['color_006'])
            elif action == '<Leave>':
                self.UIObject[name].configure(bg=self.UIConfig['color_003'])

    def lift(self):
        self.UIObject['root'].lift()
        self.UIObject['root'].focus_force()

    def stop(self):
        self.exit()
        self.UIObject['root'].destroy()

    def exit(self):
        """子类可覆盖，用于从父窗口的数据结构中移除自己"""
        pass

    # ========== 日志相关方法（子类可覆盖） ==========
    def _tree_init_line(self):
        """加载历史日志，子类需实现具体从何处读取"""
        pass

    def tree_add_line(self, data, flagInit=False):
        """添加一行日志，子类可按需覆盖"""
        res_data = re.sub(r'\033\[[\d;]*m?', '', data)
        res_data = res_data.encode(encoding='gb2312', errors='replace').decode(encoding='gb2312', errors='replace')
        # Treeview 的 DATA 列直接渲染 values，无需对空格与反斜杠做转义，
        # 否则日志中的空格会显示为 '\ '（例如 'Active code page: 65001'）
        if len(res_data.replace(' ', '')) > 0:
            try:
                iid = self.UIObject['tree'].insert('', tkinter.END, text=res_data, values=(res_data,))
                keep_tree_thin(self.UIObject['tree'])
                if self.UIData.get('flag_tree_is_bottom', True):
                    self.UIObject['tree'].see(iid)
            except Exception:
                pass

    # ========== 浏览器辅助（子类可用） ==========
    def _show_url_webbrowser(self, url):
        res = tkinter.messagebox.askquestion(
            t('Please complete verification'),
            t('Do you want to access "{0}" through the browser?', url),
        )
        try:
            if res == 'yes':
                webbrowser.open(url)
        except webbrowser.Error as error_info:
            tkinter.messagebox.showerror("webbrowser.Error", error_info)


# ---------------------------- 各子类实现 ----------------------------
class gocqhttpTerminalUI(BaseTerminalUI):
    WINDOW_TITLE = "GoCqhttp Terminal"
    WINDOW_SIZE = "800x600"
    MIN_SIZE = (800, 600)

    def _root_Entry_enter(self, name, event):
        if name == 'root_input':
            input_data = self.UIData['root_input_StringVar'].get()
            if 0 <= len(input_data) < 1000:
                self.root.setGoCqhttpModelSend(self.bot.hash, input_data)
            self.UIData['root_input_StringVar'].set('')

    def _tree_init_line(self):
        if self.bot.hash in self.root.UIObject.get('root_gocqhttp_terminal_data', {}):
            for line in self.root.UIObject['root_gocqhttp_terminal_data'][self.bot.hash]:
                self.tree_add_line(line, flagInit=True)

    def tree_add_line(self, data, flagInit=False):
        super().tree_add_line(data, flagInit)
        if not flagInit and platform.system() == 'Windows':
            try:
                # 处理腾讯滑块验证
                matchRes = re.match(
                    (
                        r'^\[\d{4}-\d{2}-\d{2}\s\d{2}:\d{2}:\d{2}\]\s\[WARNING\]:'
                        r'\s请前往该地址验证\s+->\s+(http[s]{0,1}://ti\.qq\.com/safe/tools/captcha/sms-verify-login\?[^\s]+).*$'
                    ),
                    data
                )
                if matchRes:
                    self._show_tx_url_webbrowser(matchRes.group(1))
                # 设备锁处理
                matchRes = re.match(
                    (
                        r'^\[\d{4}-\d{2}-\d{2}\s\d{2}:\d{2}:\d{2}\]\s\[WARNING\]:'
                        r'\s账号已开启设备锁，请前往\s+->\s+(http[s]{0,1}://accounts\.qq\.com/safe/verify[^\s]+).*$'
                    ),
                    data
                )
                if matchRes:
                    url = matchRes.group(1).replace('accounts.qq.com/safe/verify', 'accounts.qq.com/safe/qrcode')
                    self._show_url_webbrowser(url)
            except Exception:
                pass

    def _show_tx_url_webbrowser(self, url):
        res = tkinter.messagebox.askquestion(
            t('Please complete verification'),
            t('Do you want to use the built-in captcha assistant to access "{0}"?', url),
        )
        try:
            if res == 'yes':
                # 调用外部模块，假设存在
                OlivOS.libEXEModelAPI.sendOpentxTuringTestPage(
                    control_queue=self.root.Proc_info.control_queue,
                    name=f'slider_verification_code={self.bot.hash}',
                    title=t('Please complete verification'),
                    url=url
                )
            else:
                webbrowser.open(url)
        except webbrowser.Error as error_info:
            tkinter.messagebox.showerror("webbrowser.Error", error_info)

    def exit(self):
        self.root.UIObject['root_gocqhttp_terminal'].pop(self.bot.hash, None)


class walleqTerminalUI(BaseTerminalUI):
    WINDOW_TITLE = "WalleQ Terminal"
    WINDOW_SIZE = "800x600"

    def _root_Entry_enter(self, name, event):
        if name == 'root_input':
            input_data = self.UIData['root_input_StringVar'].get()
            if 0 <= len(input_data) < 1000:
                self.root.setWalleQModelSend(self.bot.hash, input_data)
            self.UIData['root_input_StringVar'].set('')

    def _tree_init_line(self):
        if self.bot.hash in self.root.UIObject.get('root_walleq_terminal_data', {}):
            for line in self.root.UIObject['root_walleq_terminal_data'][self.bot.hash]:
                self.tree_add_line(line, flagInit=True)

    def tree_add_line(self, data, flagInit=False):
        super().tree_add_line(data, flagInit)
        if not flagInit and platform.system() == 'Windows':
            try:
                matchRes = re.match(
                    (
                        r'^\[\d{4}-\d{2}-\d{2}\s\d{2}:\d{2}:\d{2}\]\s\[WARNING\]:'
                        r'\s请前往该地址验证\s+->\s+(http[s]{0,1}://captcha\.go-cqhttp\.org/captcha\?[^\s]+).*$'
                    ),
                    data
                )
                if matchRes:
                    self._show_url_webbrowser(matchRes.group(1))
            except Exception:
                pass

    def exit(self):
        self.root.UIObject['root_walleq_terminal'].pop(self.bot.hash, None)


class CWCBTerminalUI(BaseTerminalUI):
    WINDOW_TITLE = "ComWeChatBotClient Terminal"
    WINDOW_SIZE = "800x600"

    def _root_Entry_enter(self, name, event):
        if name == 'root_input':
            input_data = self.UIData['root_input_StringVar'].get()
            if 0 <= len(input_data) < 1000:
                self.root.setCWCBModelSend(self.bot.hash, input_data)
            self.UIData['root_input_StringVar'].set('')

    def _tree_init_line(self):
        if self.bot.hash in self.root.UIObject.get('root_cwcb_terminal_data', {}):
            for line in self.root.UIObject['root_cwcb_terminal_data'][self.bot.hash]:
                self.tree_add_line(line, flagInit=True)

    def exit(self):
        self.root.UIObject['root_cwcb_terminal'].pop(self.bot.hash, None)


class opqbotTerminalUI(BaseTerminalUI):
    WINDOW_TITLE = "OPQBot Terminal"
    WINDOW_SIZE = "800x600"

    def _root_Entry_enter(self, name, event):
        if name == 'root_input':
            input_data = self.UIData['root_input_StringVar'].get()
            if 0 <= len(input_data) < 1000:
                self.root.setOPQBotModelSend(self.bot.hash, input_data)
            self.UIData['root_input_StringVar'].set('')

    def _tree_init_line(self):
        if self.bot.hash in self.root.UIObject.get('root_opqbot_terminal_data', {}):
            for line in self.root.UIObject['root_opqbot_terminal_data'][self.bot.hash]:
                self.tree_add_line(line, flagInit=True)

    def exit(self):
        self.root.UIObject['root_opqbot_terminal'].pop(self.bot.hash, None)


class napcatTerminalUI(BaseTerminalUI):
    WINDOW_TITLE = "NapCat Terminal"
    WINDOW_SIZE = "800x600"

    def _root_Entry_enter(self, name, event):
        if name == 'root_input':
            input_data = self.UIData['root_input_StringVar'].get()
            if 0 <= len(input_data) < 1000:
                self.root.setNapCatModelSend(self.bot.hash, input_data)
            self.UIData['root_input_StringVar'].set('')

    def _tree_init_line(self):
        if self.bot.hash in self.root.UIObject.get('root_napcat_terminal_data', {}):
            for line in self.root.UIObject['root_napcat_terminal_data'][self.bot.hash]:
                self.tree_add_line(line, flagInit=True)

    def exit(self):
        self.root.UIObject['root_napcat_terminal'].pop(self.bot.hash, None)


class OlivOSTerminalUI(BaseTerminalUI):
    WINDOW_TITLE = "OlivOS Terminal"
    WINDOW_SIZE = "900x600"
    MIN_SIZE = (900, 600)
    COLUMN_WEIGHTS = [(0, 0), (1, 0), (2, 2), (3, 0)]
    HAS_SEND_BUTTON = False

    def __init__(self, Model_name, logger_proc=None, root=None, root_tk=None, bot=None):
        # OlivOS终端没有bot参数，但基类要求，我们忽略它
        super().__init__(Model_name, logger_proc, root, root_tk, bot)
        self.UIData['log_message_mode'] = OlivOS.diagnoseAPI.load_log_display_mode(
            getattr(root, 'webui_root', '.')
        )

    def get_window_title(self):
        # 假设 OlivOS.infoAPI.OlivOS_Version_Title 存在
        return f"{t(self.WINDOW_TITLE)} - {OlivOS.infoAPI.OlivOS_Version_Title}"

    def _build_main_window(self):
        super()._build_main_window()
        self.UIObject['root'].bind('<Configure>', self._root_resize)

    def _build_tree(self):
        super()._build_tree()
        # 为树形视图添加日志等级标签颜色
        for level_this in OlivOS.diagnoseAPI.level_dict:
            self.UIObject['tree'].tag_configure(
                OlivOS.diagnoseAPI.level_dict[level_this],
                foreground=OlivOS.diagnoseAPI.level_color_dict[OlivOS.diagnoseAPI.level_dict[level_this]]
            )

    def _build_extra_controls(self):
        # 添加等级选择下拉框
        self._tree_edit_UI_Combobox_init(
            obj_root='root', obj_name='root_level', str_name='root_level_StringVar',
            x=15, y=self._get_input_y(), width_t=0, width=50, height=24,
            action=None, title=t('Level')
        )
        self.UIObject['root_level'].grid(
            row=1, column=0, sticky="ns", rowspan=1, columnspan=1,
            padx=(15, 8), pady=(9, 15), ipadx=0, ipady=0
        )
        self.UIData['level_list'] = []
        self.UIData['level_find'] = {}
        self.UIData['level_default'] = 'INFO'
        for level_this in OlivOS.diagnoseAPI.level_dict:
            level_name = OlivOS.diagnoseAPI.level_dict[level_this]
            self.UIData['level_list'].append(level_name)
            self.UIData['level_find'][level_name] = level_this
        self.UIObject['root_level']['value'] = tuple(self.UIData['level_list'])
        self.UIObject['root_level'].configure(width=6)
        self.UIObject['root_level'].current(self.UIData['level_list'].index(self.UIData['level_default']))
        self.UIObject['root_log_format_frame'] = tkinter.Frame(
            self.UIObject['root'], bg=self.UIConfig['color_001']
        )
        self._tree_edit_UI_Combobox_init(
            obj_root='root_log_format_frame', obj_name='root_log_format', str_name='root_log_format_StringVar',
            x=0, y=0, width_t=0, width=0, height=24, action=None, title=t('Message format')
        )
        self.UIObject['root_log_format=Label'].pack(side=tkinter.LEFT, padx=(0, 6))
        self.UIObject['root_log_format']['values'] = ('OP', 'CQ')
        self.UIObject['root_log_format'].configure(width=5)
        self.UIData['root_log_format_StringVar'].set(
            self.UIData['log_message_mode'].upper()
        )
        self.UIObject['root_log_format'].pack(side=tkinter.LEFT)
        self.UIObject['root_log_format_frame'].grid(
            row=1, column=1, sticky='w', padx=(0, 8), pady=(9, 15)
        )
        self.UIObject['root_log_format'].bind('<<ComboboxSelected>>', self._on_log_format_change)

    def _build_input_area(self):
        # 输入框占据第1列（共3列，tree占2列，这里需要调整）
        self._root_Entry_init(
            obj_root='root', obj_name='root_input', str_name='root_input_StringVar',
            x=15 + 70 + 8, y=self._get_input_y(), width_t=0, width=0,
            height=24, action=None, title=t('Input')
        )
        self.UIObject['root_input'].bind("<Return>", self._root_Entry_enter_Func('root_input'))
        self.UIObject['root_input'].grid(
            row=1, column=2, sticky="we", rowspan=1, columnspan=2,
            padx=(0, 15), pady=(8, 15), ipadx=0, ipady=2
        )

    def _post_build(self):
        super()._post_build()
        self.UIObject['root'].after(3000, self._sync_log_format)

    def _refresh_log_history(self):
        tree = self.UIObject['tree']
        tree.delete(*tree.get_children())
        self._tree_init_line()

    def _on_log_format_change(self, event=None):
        mode = self.UIData['root_log_format_StringVar'].get().lower()
        try:
            OlivOS.diagnoseAPI.save_log_display_mode(mode, getattr(self.root, 'webui_root', '.'))
        except OSError:
            self.UIData['root_log_format_StringVar'].set(
                self.UIData['log_message_mode'].upper()
            )
            tkinter.messagebox.showerror(t('Message format'), t('Failed to save log display settings'))
            return
        self.UIData['log_message_mode'] = mode
        self._refresh_log_history()

    def _sync_log_format(self):
        if not self.UIObject['root'].winfo_exists():
            return
        mode = OlivOS.diagnoseAPI.load_log_display_mode(getattr(self.root, 'webui_root', '.'))
        if mode != self.UIData['log_message_mode']:
            self.UIData['log_message_mode'] = mode
            self.UIData['root_log_format_StringVar'].set(mode.upper())
            self._refresh_log_history()
        self.UIObject['root'].after(3000, self._sync_log_format)

    def _root_Entry_enter(self, name, event):
        if name == 'root_input':
            input_data = self.UIData['root_input_StringVar'].get()
            if len(input_data) > 0:
                # 原代码中此处无实际操作，保留空实现
                pass
            self.UIData['root_input_StringVar'].set('')

    def _root_resize(self, event=None):
        pass

    def _tree_edit_UI_Combobox_init(self, obj_root, obj_name, str_name, x, y, width_t, width, height, action, title=''):
        self.UIObject[obj_name + '=Label'] = tkinter.Label(self.UIObject[obj_root], text=title)
        self.UIObject[obj_name + '=Label'].configure(bg=self.UIConfig['color_001'], fg=self.UIConfig['color_004'])
        self.UIData[str_name] = tkinter.StringVar()
        self.UIObject[obj_name] = ttk.Combobox(self.UIObject[obj_root], textvariable=self.UIData[str_name])
        self.UIObject[obj_name].configure(state='readonly')

    def _tree_init_line(self):
        # 从 root 中读取历史日志
        tmp_count_old = 0
        tmp_count_new = len(self.root.UIObject.get('root_OlivOS_terminal_data', []))
        try:
            while tmp_count_old < tmp_count_new:
                for line in self.root.UIObject['root_OlivOS_terminal_data'][tmp_count_old:tmp_count_new]:
                    self.tree_add_line(line)
                tmp_count_old = tmp_count_new
                tmp_count_new = len(self.root.UIObject['root_OlivOS_terminal_data'])
        except Exception as error:
            self._report_log_display_error(error, 'history')

    def _report_log_display_error(self, error, stage):
        """限频记录显示异常，使用独立输出避免重新进入终端日志队列。"""
        now = time.monotonic()
        last_report = self.UIData.get('log_error_last_report')
        suppressed = self.UIData.get('log_error_suppressed', 0)
        if last_report is not None and now - last_report < 30:
            self.UIData['log_error_suppressed'] = suppressed + 1
            return
        self.UIData['log_error_last_report'] = now
        self.UIData['log_error_suppressed'] = 0
        # 不记录日志正文、异常消息或局部变量，避免异常携带的用户数据被再次写出。
        stack = ''.join(
            f'  File "{frame.filename}", line {frame.lineno}, in {frame.name}\n'
            for frame in traceback.extract_tb(error.__traceback__)
        )
        message = (
            f'{t("[nativeWinUI] main terminal log display error: stage=")}{stage}, '
            f'error={type(error).__name__}, suppressed={suppressed}\n{stack}'
        )
        try:
            print(message, file=sys.stderr)
        except Exception:
            pass
        try:
            logger = logging.getLogger('OlivOS.nativeWinUI.terminal_display')
            logger.propagate = False
            if not any(isinstance(handler, logging.handlers.RotatingFileHandler) for handler in logger.handlers):
                os.makedirs('./logfile', exist_ok=True)
                handler = logging.handlers.RotatingFileHandler(
                    './logfile/OlivOS_native_terminal_error.log',
                    maxBytes=1024 * 1024,
                    backupCount=1,
                    encoding='utf-8'
                )
                handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
                logger.addHandler(handler)
                logger.setLevel(logging.ERROR)
            logger.error(message)
        except Exception:
            # 诊断输出失败也不能中断后续日志的显示。
            pass

    def tree_add_line(self, data):
        """重写日志添加，支持等级过滤和带时间戳的格式"""
        stage = 'format'
        try:
            data_raw = data['data']
            select_level = self.UIData['level_find'][self.UIData['root_level_StringVar'].get()]
            this_level = data_raw['log_level']
            if select_level > this_level:
                return
            data_str = OlivOS.diagnoseAPI.format_log_message(
                OlivOS.diagnoseAPI.safe_text(data['str']), self.UIData['log_message_mode']
            )
            data_str = data_str.encode(encoding='gbk', errors='replace').decode(encoding='gbk', errors='replace')
            # 处理转义
            data_str = data_str.replace('\x00', '\\x00').replace('\r', '\\r').replace('\n', '\\n')
            log_level = OlivOS.diagnoseAPI.level_dict[data_raw['log_level']]
            time_str = datetime.datetime.fromtimestamp(int(data_raw['log_time'])).strftime("%Y-%m-%d %H:%M:%S")
            display_str = f"{time_str} - {log_level} - {data_str}"
            if len(display_str) > 0:
                stage = 'insert'
                iid = self.UIObject['tree'].insert(
                    '', tkinter.END,
                    text=data_str,
                    values=(display_str,),
                    tag=log_level
                )
                stage = 'trim'
                keep_tree_thin(self.UIObject['tree'])
                if self.UIData.get('flag_tree_is_bottom', True):
                    stage = 'scroll'
                    self.UIObject['tree'].see(iid)
        except Exception as error:
            self._report_log_display_error(error, stage)

    def stop(self):
        """手动关闭时给通知"""
        try:
            self.root.UIObject['root_shallow'].UIObject['shallow_root'].notify(t('Minimized to tray'))
        except Exception:
            pass
        super().stop()

    def exit(self):
        self.root.UIObject['root_OlivOS_terminal'] = None


class VirtualTerminalUI(BaseTerminalUI):
    WINDOW_TITLE = "Virtual Terminal"
    WINDOW_SIZE = "800x600"

    def __init__(self, Model_name, logger_proc, root, root_tk=None, bot=None):
        super().__init__(Model_name, logger_proc, root, root_tk, bot)
        self.user_conf_data = {
            "user_name": "仑质", "user_id": "88888888", "flag_group": True,
            "group_id": "88888888", "group_role": "owner", "target_id": "88888888"
        }

    def _add_extra_menu_items(self):
        self.UIObject['tree_rightkey_menu'].add_command(
            label=t('Edit account'), command=lambda: self._rightKey_action('account')
        )

    def _rightKey_action(self, action: str):
        if action == 'account':
            self._root_AccountEdit_init()
        else:
            super()._rightKey_action(action)

    def _root_AccountEdit_init(self):
        existing = self.UIObject.get('root_terminal_account_edit')
        if existing is None:
            self.UIObject['root_terminal_account_edit'] = self._VirtualTerminalUI_AccountEdit(
                Model_name=self.Model_name, root=self, root_tk=self.root_tk, bot=self.bot
            )
            self.UIObject['root_terminal_account_edit'].start()
        else:
            existing.lift()

    def _root_Entry_enter(self, name, event):
        if name == 'root_input':
            input_data = self.UIData['root_input_StringVar'].get()
            if 0 < len(input_data) < 1000:
                self.root.setVirtualModelSend(self.bot.hash, input_data, self.user_conf_data)
            self.UIData['root_input_StringVar'].set('')

    def _tree_init_line(self):
        if self.bot.hash in self.root.UIObject.get('root_virtual_terminal_terminal_data', {}):
            for line in self.root.UIObject['root_virtual_terminal_terminal_data'][self.bot.hash]:
                self.tree_add_line(line)

    def tree_add_line(self, data, user_conf=None):
        """重写以显示用户信息头"""
        res_data = data['data']
        if user_conf is None:
            user_conf = data.get("user_conf", self.user_conf_data)
        res_data = res_data.encode(encoding='gb2312', errors='replace').decode(encoding='gb2312', errors='replace')
        res_data = res_data.replace('\r\n', '\n')
        if not user_conf['flag_group']:
            header = f"<{user_conf['user_name']}> ({user_conf['user_id']}) -> ({t('User')}: {user_conf['target_id']})"
        else:
            header = f"<{user_conf['user_name']}> ({user_conf['user_id']}) -> ({t('Group')}: {user_conf['target_id']})"
        header = header.replace('\r\n', '\n')
        full = f"{header}\n{res_data}\n{'-'*25}"
        for line in full.split('\n'):
            try:
                iid = self.UIObject['tree'].insert('', tkinter.END, text=line, values=(line,))
                keep_tree_thin(self.UIObject['tree'])
                if self.UIData.get('flag_tree_is_bottom', True):
                    self.UIObject['tree'].see(iid)
            except Exception:
                pass

    def exit(self):
        self.root.UIObject['root_virtual_terminal_terminal'].pop(self.bot.hash, None)

    # ---------- 内部类：账号编辑窗口 ----------
    class _VirtualTerminalUI_AccountEdit(BaseTerminalUI):
        """内部类，用于编辑虚拟账号信息，也继承基类以复用部分UI逻辑"""
        WINDOW_SIZE = "300x210"
        MIN_SIZE = (300, 210)
        HAS_SEND_BUTTON = False

        def __init__(self, Model_name, root: "VirtualTerminalUI", root_tk=None, bot=None):
            # 注意：这里的 root 是 VirtualTerminalUI 实例，不是外层的 dock
            super().__init__(Model_name, root.logger_proc, root, root_tk, bot)
            self.parent_virtual = root

        def start(self):
            self._build_main_window()
            self._init_style()
            self._build_edit_fields()
            self._build_save_button()
            self.UIObject['root'].mainloop()
            self.stop()

        def _build_main_window(self):
            self.UIObject['root'] = tkinter.Toplevel(
                master=self.parent_virtual.UIObject['root'],
                bg=self.UIConfig['color_001']
            )
            self.UIObject['root'].title(t('Edit account') + ' - ' + str(self.bot.id))
            self.UIObject['root'].geometry(self.WINDOW_SIZE)
            self.UIObject['root'].minsize(*self.MIN_SIZE)
            self.UIObject['root'].resizable(width=False, height=False)
            self.UIObject['root'].configure(bg=self.UIConfig['color_001'])
            self.UIObject['root'].protocol("WM_DELETE_WINDOW", self.stop)

        def _build_edit_fields(self):
            # 账号名称
            self._root_Entry_init(
                obj_root='root', obj_name='root_entry_user_name', str_name='StringVar_user_name',
                x=15 + 80, y=15 + 30 * 0, width_t=80, width=300 - 15 * 2 - 80, height=24,
                action=None, title=t('Account name:\t')
            )
            # 账号ID
            self._root_Entry_init(
                obj_root='root', obj_name='root_entry_user_id', str_name='StringVar_user_id',
                x=15 + 80, y=15 + 30 * 1, width_t=80, width=300 - 15 * 2 - 80, height=24,
                action=None, title=t('Account ID:\t')
            )
            # 是否为群复选框
            self.UIData['BoolVar_flag_group'] = tkinter.BooleanVar()
            self._root_Checkbutton_init(
                obj_root='root', obj_name='root_checkbutton_flag_group', str_name='BoolVar_flag_group',
                x=15 + 80, y=15 + 30 * 2, width_t=80, width=300 - 15 * 2 - 80, height=24,
                action=lambda: self.UIData['BoolVar_flag_group'].set(not self.UIData['BoolVar_flag_group'].get()),
                title=t('Is group:\t')
            )
            # 群组ID
            self._root_Entry_init(
                obj_root='root', obj_name='root_entry_group_id', str_name='StringVar_group_id',
                x=15 + 80, y=15 + 30 * 3, width_t=80, width=300 - 15 * 2 - 80, height=24,
                action=None, title=t('Group ID:\t')
            )
            # 群组角色下拉框
            self._root_ComboBox_init(
                obj_root='root', obj_name='root_combobox_group_role', str_name='StringVar_group_role',
                x=15 + 80, y=15 + 30 * 4, width_t=80, width=300 - 15 * 2 - 80, height=24,
                action=["owner", "admin", "member", "unknown"], title=t('Group role:\t')
            )
            # 加载现有数据
            self._userConfDataInit(self.parent_virtual.user_conf_data)

        def _build_save_button(self):
            self._root_Button_init(
                name='root_button_save', text=t('Save and return'), command=self._save_and_close,
                x=15 + 80, y=15 + 30 * 5, width=300 - 15 * 2 - 80, height=24
            )
            self.UIObject['root_button_save'].place(x=15 + 80, y=15 + 30 * 5, width=300 - 15 * 2 - 80, height=24)

        def _init_style(self):
            self.UIData['style'] = ttk.Style(self.UIObject['root'])
            self.UIData['style'].configure(
                "TCheckbutton",
                indicatorbackground=self.UIConfig['color_001'],
                indicatorforeground=self.UIConfig['color_004'],
                background=self.UIConfig['color_001'],
                foreground=self.UIConfig['color_004']
            )

        def _root_Checkbutton_init(self, obj_root, obj_name, str_name, x, y, width_t, width, height, action, title=''):
            # 简化版复选框初始化
            self.UIObject[obj_name + '=Label'] = tkinter.Label(self.UIObject[obj_root], text=title)
            self.UIObject[obj_name + '=Label'].configure(bg=self.UIConfig['color_001'], fg=self.UIConfig['color_004'])
            self.UIObject[obj_name + '=Label'].place(x=x - width_t, y=y, width=width_t, height=height)
            self.UIObject[obj_name] = ttk.Checkbutton(
                self.UIObject[obj_root],
                variable=self.UIData[str_name],
                onvalue=True,
                offvalue=False,
                style='TCheckbutton'
            )
            self.UIObject[obj_name].place(x=x, y=y)

        def _root_ComboBox_init(self, obj_root, obj_name, str_name, x, y, width_t, width, height, action, title=''):
            self.UIObject[obj_name + '=Label'] = tkinter.Label(self.UIObject[obj_root], text=title)
            self.UIObject[obj_name + '=Label'].configure(bg=self.UIConfig['color_001'], fg=self.UIConfig['color_004'])
            self.UIObject[obj_name + '=Label'].place(x=x - width_t, y=y, width=width_t, height=height)
            self.UIData[str_name] = tkinter.StringVar()
            self.UIObject[obj_name] = ttk.Combobox(
                self.UIObject[obj_root], textvariable=self.UIData[str_name], values=action, state='readonly'
            )
            self.UIObject[obj_name].place(x=x, y=y, width=width, height=height)

        def _root_Entry_init(
            self, obj_root, obj_name, str_name, x, y, width_t, width, height, action,
            title='',
            mode='NONE'
        ):
            # 带标签的Entry
            self.UIObject[obj_name + '=Label'] = tkinter.Label(self.UIObject[obj_root], text=title)
            self.UIObject[obj_name + '=Label'].configure(bg=self.UIConfig['color_001'], fg=self.UIConfig['color_004'])
            self.UIObject[obj_name + '=Label'].place(x=x - width_t, y=y, width=width_t, height=height)
            self.UIData[str_name] = tkinter.StringVar()
            self.UIObject[obj_name] = tkinter.Entry(self.UIObject[obj_root], textvariable=self.UIData[str_name])
            self.UIObject[obj_name].configure(bg=self.UIConfig['color_004'], fg=self.UIConfig['color_005'], bd=0)
            if mode == 'SAFE':
                self.UIObject[obj_name].configure(show='●')
            self.UIObject[obj_name].place(x=x, y=y, width=width, height=height)

        def _userConfDataInit(self, datadict):
            """加载用户数据到界面"""
            self.UIData['StringVar_user_name'].set(datadict['user_name'])
            self.UIData['StringVar_user_id'].set(datadict['user_id'])
            self.UIData['BoolVar_flag_group'].set(datadict['flag_group'])
            self.UIData['StringVar_group_id'].set(datadict['group_id'])
            self.UIData['StringVar_group_role'].set(datadict['group_role'])

        def _save_and_close(self):
            """保存修改并关闭"""
            tmp = {
                'user_name': self.UIData['StringVar_user_name'].get(),
                'user_id': self.UIData['StringVar_user_id'].get(),
                'flag_group': self.UIData['BoolVar_flag_group'].get(),
                'group_id': self.UIData['StringVar_group_id'].get(),
                'group_role': self.UIData['StringVar_group_role'].get(),
            }
            tmp['target_id'] = tmp['group_id'] if tmp['flag_group'] else self.bot.id
            self.parent_virtual.user_conf_data = tmp
            self.stop()

        def _root_Button_init(self, name, text, command, x, y, width, height):
            # 使用place布局的按钮
            self.UIObject[name] = tkinter.Button(
                self.UIObject['root'], text=text, command=command, bd=0,
                activebackground=self.UIConfig['color_002'], activeforeground=self.UIConfig['color_001'],
                bg=self.UIConfig['color_003'], fg=self.UIConfig['color_004'], relief='groove'
            )
            self.UIObject[name].bind('<Enter>', lambda e: self._button_action(name, '<Enter>'))
            self.UIObject[name].bind('<Leave>', lambda e: self._button_action(name, '<Leave>'))
            self.UIObject[name].place(x=x, y=y, width=width, height=height)

        def _button_action(self, name, action):
            if name in self.UIObject:
                if action == '<Enter>':
                    self.UIObject[name].configure(bg=self.UIConfig['color_006'])
                elif action == '<Leave>':
                    self.UIObject[name].configure(bg=self.UIConfig['color_003'])

        def stop(self):
            self.exit()
            if self.UIObject.get('root'):
                self.UIObject['root'].destroy()

        def exit(self):
            self.parent_virtual.UIObject["root_terminal_account_edit"] = None


class shallow(object):
    def __init__(self, name: str, image: str, root: 'dock'):
        self.name = name
        self.image = image
        self.root = root
        self.UIObject = {}
        self.UIData = {'shallow_menu_list': None}
        self.UIObject['shallow_menu'] = None

    def refresh(self):
        self.refreshData()
        if 'shallow_root' in self.UIObject:
            self.UIObject['shallow_root'].menu = self.UIObject['shallow_menu']

    def refreshData(self):
        if 'shallow_menu_list' in self.root.UIData:
            self.UIData['shallow_menu_list'] = self.root.UIData['shallow_menu_list']
        self.UIObject['shallow_menu'] = self.getMenu(self.UIData['shallow_menu_list'])

    def getMenu(self, data):
        if data is None:
            return None
        elif not type(data) is list:
            return data
        else:
            list_new = []
            if data is self.UIData.get('shallow_menu_list') and OlivOS.webUI.serverAPI.browser_url(
                self.root.webui_root
            ):
                list_new.append(pystray.MenuItem(t('Open WebUI'), lambda: self.root.openWebUI(), default=True))
                list_new.append(pystray.MenuItem(t('Change password'), lambda: self.root.changeWebUIPassword()))
            for item_this in data:
                if not type(item_this) is list:
                    pass
                # 处理账号信息项（禁用）
                elif len(item_this) == 3 and item_this[0] == 'account_info':
                    list_new.append(
                        pystray.MenuItem(
                            item_this[1],
                            None,
                            enabled=True
                        )
                    )
                # 处理账号菜单项（根据账号数量决定是否禁用）
                elif len(item_this) == 4 and item_this[0] == 'account_menu':
                    account_count = item_this[3]
                    tmp_sub_menu = self.getMenu(item_this[2])
                    menu_enabled = (tmp_sub_menu not in [None, False]) and account_count > 0
                    list_new.append(
                        pystray.MenuItem(
                            t(item_this[1]),
                            tmp_sub_menu,
                            enabled=menu_enabled
                        )
                    )
                elif len(item_this) == 1 and item_this[0] == 'SEPARATOR':
                    list_new.append(pystray.Menu.SEPARATOR)
                elif len(item_this) == 2:
                    tmp_sub_menu = self.getMenu(item_this[1])
                    list_new.append(
                        pystray.MenuItem(
                            menu_label(item_this[0]),
                            tmp_sub_menu,
                            enabled=(tmp_sub_menu not in [None, False])
                        )
                    )
                elif (
                    len(item_this) == 3
                    and type(item_this[1]) is str
                    and type(item_this[2]) is str
                ):
                    list_new.append(
                        pystray.MenuItem(
                            item_this[0],
                            self.root.sendPluginControlEventFunc(
                                item_this[1],
                                item_this[2]
                            )
                        )
                    )
                elif (
                    len(item_this) == 4
                    and type(item_this[1]) is str
                    and type(item_this[2]) is str
                    and type(item_this[3]) is str
                ):
                    if item_this[3] == 'gocqhttp':
                        list_new.append(
                            pystray.MenuItem(
                                item_this[0],
                                self.root.startGoCqhttpTerminalUISendFunc(
                                    item_this[1]
                                )
                            )
                        )
                    elif item_this[3] == 'walleq':
                        list_new.append(
                            pystray.MenuItem(
                                item_this[0],
                                self.root.startWalleQTerminalUISendFunc(
                                    item_this[1]
                                )
                            )
                        )
                    elif item_this[3] == 'ComWeChatBotClient':
                        list_new.append(
                            pystray.MenuItem(
                                item_this[0],
                                self.root.startCWCBTerminalUISendFunc(
                                    item_this[1]
                                )
                            )
                        )
                    elif item_this[3] == 'opqbot':
                        list_new.append(
                            pystray.MenuItem(
                                item_this[0],
                                self.root.startOPQBotTerminalUISendFunc(
                                    item_this[1]
                                )
                            )
                        )
                    elif item_this[3] == 'virtual_terminal':
                        list_new.append(
                            pystray.MenuItem(
                                item_this[0],
                                self.root.startVirtualTerminalUISendFunc(
                                    item_this[1]
                                )
                            )
                        )
                    elif item_this[3] == 'napcat':
                        list_new.append(
                            pystray.MenuItem(
                                item_this[0],
                                self.root.startNapCatTerminalUISendFunc(
                                    item_this[1]
                                )
                            )
                        )
            if len(list_new) > 0:
                return pystray.Menu(*list_new)
            else:
                return None

    def start(self):
        image = Image.open(self.image)
        self.refreshData()
        self.UIObject['shallow_root'] = pystray.Icon(
            name=self.name,
            icon=image,
            title=self.name,
            menu=self.UIObject['shallow_menu']
        )
        self.UIObject['shallow_root'].run_detached()


class pluginManageUI(object):
    def __init__(self, Model_name, logger_proc=None, root=None, key=None):
        self.Model_name = Model_name
        self.root = root
        self.key = key
        self.UIObject = {}
        self.UIData = {}
        self.UIConfig = {}
        self.logger_proc = logger_proc
        self.UIData['flag_commit'] = False
        self.UIData['click_record'] = {}
        self.UIData['show_path'] = False  # 默认不显示路径
        self.UIData['item_namespace_map'] = {}
        self.UIConfig.update(dictColorContext)

    def start(self):
        self.UIObject['root'] = tkinter.Toplevel()
        self.UIObject['root'].title(t('Plugin manager'))
        self.UIObject['root'].geometry('680x500')
        self.UIObject['root'].resizable(
            width=False,
            height=False
        )
        self.UIObject['root'].configure(bg=self.UIConfig['color_001'])

        self.tree_init()

        self.UIObject['tree_yscroll'] = ttk.Scrollbar(
            self.UIObject['root'],
            orient="vertical",
            command=self.UIObject['tree'].yview
        )
        self.UIObject['tree_yscroll'].place(
            x=15 + 500 - 18,
            y=15,
            width=18,
            height=470 - 1
        )
        self.UIObject['tree'].configure(
            yscrollcommand=self.UIObject['tree_yscroll'].set
        )

        # 侧边栏信息区：命名空间 -> 优先级 -> 介绍，标题高 20、段间距统一 8。
        self.tree_UI_Label_init(
            name='root_Label_NAMESPACE_title',
            title='root_Label_NAMESPACE_title_StringVar',
            x=525,
            y=15,
            width=140,
            height=20
        )
        self.UIData['root_Label_NAMESPACE_title_StringVar'].set(t('Namespace'))

        self.tree_UI_Label_init(
            name='root_Label_NAMESPACE',
            title='root_Label_NAMESPACE_StringVar',
            x=530,
            y=35,
            width=140,
            height=40
        )
        self.UIData['root_Label_NAMESPACE_StringVar'].set(t('No plugin selected'))

        self.tree_UI_Label_init(
            name='root_Label_PRIORITY_title',
            title='root_Label_PRIORITY_title_StringVar',
            x=525,
            y=83,
            width=140,
            height=20
        )
        self.UIData['root_Label_PRIORITY_title_StringVar'].set(t('Priority'))

        self.tree_UI_Label_init(
            name='root_Label_PRIORITY',
            title='root_Label_PRIORITY_StringVar',
            x=530,
            y=103,
            width=140,
            height=40
        )
        self.UIData['root_Label_PRIORITY_StringVar'].set('N/A')

        self.tree_UI_Label_init(
            name='root_Label_INFO_title',
            title='root_Label_INFO_title_StringVar',
            x=525,
            y=151,
            width=140,
            height=20
        )
        self.UIData['root_Label_INFO_title_StringVar'].set(t('Description'))

        self.tree_UI_Label_init(
            name='root_Label_INFO',
            title='root_Label_INFO_StringVar',
            x=530,
            y=171,
            width=140,
            height=155
        )
        self.UIData['root_Label_INFO_StringVar'].set(t('No plugin selected'))

        self.layoutSidebarInfo()

        self.tree_UI_Button_init(
            name='root_Button_RESTART',
            text=t('Reload plugins'),
            command=lambda: self.sendPluginRestart(),
            x=530,
            y=(500 - 34 - 15 - 40 * 3),
            width=140,
            height=34
        )

        self.tree_UI_Button_init(
            name='root_Button_PRIORITY',
            text=t('Change plugin priority'),
            command=lambda: self.startPluginPriorityEdit(),
            x=530,
            y=(500 - 34 - 15 - 40 * 2),
            width=140,
            height=34
        )

        self.tree_UI_Button_init(
            name='root_Button_TOGGLE_MODE',
            text=t('Toggle display'),
            command=lambda: self.toggleDisplayMode(),
            x=530,
            y=(500 - 34 - 15 - 40 * 1),
            width=140,
            height=34
        )

        self.tree_UI_Button_init(
            name='root_Button_MENU',
            text=t('Plugin menu'),
            command=lambda: self.pluginMenu('root_Button_MENU'),
            x=530,
            y=(500 - 34 - 15 - 40 * 0),
            width=140,
            height=34
        )

        # self.UIObject['root'].protocol("WM_DELETE_WINDOW", self.exit)

        self.UIObject['root'].iconbitmap('./resource/tmp_favoricon.ico')
        self.UIObject['root'].protocol("WM_DELETE_WINDOW", self.stop)

        self.UIObject['root'].mainloop()

    def stop(self):
        self.exit()
        self.UIObject['root'].destroy()

    def exit(self):
        self.root.UIObject['root_plugin_edit'].pop(self.key)

    def lift(self):
        self.UIObject['root'].lift()

    def tree_init(self):
        self.UIObject['tree'] = ttk.Treeview(self.UIObject['root'])
        self.UIObject['tree']['show'] = 'headings'
        # 默认不显示路径列
        self.UIObject['tree']['columns'] = ('NAME', 'VERSION', 'AUTHOR')
        self.UIObject['tree'].column('NAME', width=220)
        self.UIObject['tree'].column('VERSION', width=130)
        self.UIObject['tree'].column('AUTHOR', width=130)
        self.UIObject['tree'].heading('NAME', text=t('Plugin'))
        self.UIObject['tree'].heading('VERSION', text=t('Version'))
        self.UIObject['tree'].heading('AUTHOR', text=t('Author'))
        self.UIObject['tree']['selectmode'] = 'browse'
        self.UIObject['tree_rightkey_menu'] = tkinter.Menu(self.UIObject['root'], tearoff=False)
        self.UIObject['tree'].bind('<<TreeviewSelect>>', lambda x: self.treeSelect('tree', x))
        self.tree_load()
        self.UIObject['tree'].place(x=15, y=15, width=500 - 18, height=470)

    def tree_load(self):
        tmp_tree_item_children = self.UIObject['tree'].get_children()
        for tmp_tree_item_this in tmp_tree_item_children:
            self.UIObject['tree'].delete(tmp_tree_item_this)

        # 清空映射表
        self.UIData['item_namespace_map'] = {}

        if self.root is not None:
            if self.root.UIData['shallow_plugin_data_dict'] is not None:
                tmp_plugin_menu_dict = self.root.UIData['shallow_plugin_data_dict']

                # 收集所有插件并按生效顺序排列
                priority_order = self.root.UIData.get('shallow_plugin_order_list', [])
                priority_rank = {}
                for order_index, order_namespace in enumerate(priority_order):
                    priority_rank[order_namespace] = order_index
                plugin_list = []
                for plugin_namespace in tmp_plugin_menu_dict:
                    plugin_this = tmp_plugin_menu_dict[plugin_namespace]
                    priority = plugin_this[6] if len(plugin_this) > 6 else 10000
                    folder_path = plugin_this[5] if len(plugin_this) > 5 else ''
                    # 规范化路径
                    folder_path = folder_path.replace('\\', '/')

                    # 构建完整路径
                    if folder_path:
                        full_path = '/' + folder_path + '/' + os.path.basename(plugin_namespace)
                    else:
                        full_path = '/' + os.path.basename(plugin_namespace)

                    plugin_list.append({
                        'namespace': plugin_namespace,
                        'name': plugin_this[0],
                        'version': plugin_this[1],
                        'author': plugin_this[2],
                        'priority': priority,
                        'full_path': full_path
                    })

                # 缺少生效顺序时回退到优先级排序
                sorted_plugins = sorted(plugin_list, key=lambda x: (
                    priority_rank.get(x['namespace'], len(priority_rank) + x['priority']),
                    x['namespace']
                ))

                # 插入到树中
                for plugin_data in sorted_plugins:
                    if self.UIData['show_path']:
                        # 显示路径模式:PATH, NAME, VERSION, AUTHOR
                        item_id = self.UIObject['tree'].insert(
                            '',
                            tkinter.END,
                            text=plugin_data['namespace'],
                            values=(
                                plugin_data['full_path'],
                                plugin_data['name'],
                                plugin_data['version'],
                                plugin_data['author']
                            )
                        )
                    else:
                        # 不显示路径模式:NAME, VERSION, AUTHOR
                        item_id = self.UIObject['tree'].insert(
                            '',
                            tkinter.END,
                            text=plugin_data['namespace'],
                            values=(
                                plugin_data['name'],
                                plugin_data['version'],
                                plugin_data['author']
                            )
                        )
                    self.UIData['item_namespace_map'][item_id] = plugin_data['namespace']

    def toggleDisplayMode(self):
        """切换显示/隐藏路径列"""
        if self.UIData['show_path']:
            # 当前显示路径,切换为隐藏 - 移除PATH列
            self.UIData['show_path'] = False
            self.UIObject['tree']['columns'] = ('NAME', 'VERSION', 'AUTHOR')
            self.UIObject['tree'].heading('NAME', text=t('Plugin'))
            self.UIObject['tree'].heading('VERSION', text=t('Version'))
            self.UIObject['tree'].heading('AUTHOR', text=t('Author'))
            self.UIObject['tree'].column('NAME', width=220)
            self.UIObject['tree'].column('VERSION', width=130)
            self.UIObject['tree'].column('AUTHOR', width=130)
        else:
            # 当前隐藏路径,切换为显示 - 添加PATH列
            self.UIData['show_path'] = True
            self.UIObject['tree']['columns'] = ('PATH', 'NAME', 'VERSION', 'AUTHOR')
            self.UIObject['tree'].heading('PATH', text=t('Path'))
            self.UIObject['tree'].heading('NAME', text=t('Plugin'))
            self.UIObject['tree'].heading('VERSION', text=t('Version'))
            self.UIObject['tree'].heading('AUTHOR', text=t('Author'))
            self.UIObject['tree'].column('PATH', width=150)
            self.UIObject['tree'].column('NAME', width=120)
            self.UIObject['tree'].column('VERSION', width=120)
            self.UIObject['tree'].column('AUTHOR', width=90)

        # 重新加载插件列表以应用新的列配置
        self.tree_load()

    def tree_UI_Button_init(self, name, text, command, x, y, width, height):
        self.UIObject[name] = tkinter.Button(
            self.UIObject['root'],
            text=text,
            command=command,
            bd=0,
            activebackground=self.UIConfig['color_002'],
            activeforeground=self.UIConfig['color_001'],
            bg=self.UIConfig['color_003'],
            fg=self.UIConfig['color_004'],
            relief='groove'
        )
        self.UIObject[name].bind('<Enter>', lambda x: self.buttom_action(name, '<Enter>'))
        self.UIObject[name].bind('<Leave>', lambda x: self.buttom_action(name, '<Leave>'))
        self.UIObject[name].bind('<Button-1>', lambda x: self.clickRecord(name, x))
        self.UIObject[name].place(
            x=x,
            y=y,
            width=width,
            height=height
        )

    def tree_UI_Label_init(self, name, title, x, y, width, height):
        self.UIData[title] = tkinter.StringVar()
        self.UIObject[name] = tkinter.Label(
            self.UIObject['root'],
            text='N/A',
            textvariable=self.UIData[title],
            wraplength=width - 4
        )
        self.UIObject[name].configure(
            bg=self.UIConfig['color_001'],
            fg=self.UIConfig['color_004'],
            justify='left',
            anchor='nw'
        )
        self.UIObject[name].place(
            x=x,
            y=y,
            width=width,
            height=height
        )

    def sendPluginRestart(self):
        self.root.sendPluginRestart()

    def buttom_action(self, name, action):
        if name in self.UIObject:
            if action == '<Enter>':
                self.UIObject[name].configure(bg=self.UIConfig['color_006'])
            if action == '<Leave>':
                self.UIObject[name].configure(bg=self.UIConfig['color_003'])

    def startPluginPriorityEdit(self, pluginNameSpace=None):
        """打开优先级编辑窗口。"""
        if pluginNameSpace is None:
            selected_item = self.UIObject['tree'].focus()
            pluginNameSpace = self.UIData['item_namespace_map'].get(selected_item, None)
        if not pluginNameSpace or pluginNameSpace not in self.root.UIData['shallow_plugin_data_dict']:
            tkinter.messagebox.showinfo(t('Plugin priority'), t('Select a plugin first.'))
            return
        priority_info = self.root.pluginPriorityInfo(pluginNameSpace)
        priority_effective = priority_info.get('effective')
        if type(priority_effective) is not int:
            priority_effective = OlivOS.pluginAPI.plugin_priority_default

        dialog = tkinter.Toplevel(self.UIObject['root'])
        dialog.title(t('Change plugin priority'))
        dialog.geometry('420x210')
        dialog.resizable(width=False, height=False)
        dialog.configure(bg=self.UIConfig['color_001'])
        dialog.transient(self.UIObject['root'])
        dialog.grab_set()

        def dialog_button(text, command, x):
            node = tkinter.Button(
                dialog, text=text, command=command, bd=0,
                activebackground=self.UIConfig['color_002'],
                activeforeground=self.UIConfig['color_001'],
                bg=self.UIConfig['color_003'],
                fg=self.UIConfig['color_004'],
                relief='groove'
            )
            node.bind('<Enter>', lambda event: node.configure(bg=self.UIConfig['color_006']))
            node.bind('<Leave>', lambda event: node.configure(bg=self.UIConfig['color_003']))
            node.place(x=x, y=160, width=120, height=34)
            return node

        def close_dialog():
            try:
                dialog.grab_release()
            except tkinter.TclError:
                pass
            dialog.destroy()

        def commit_priority(priority):
            if self.root.sendPluginPriority(pluginNameSpace, priority):
                close_dialog()

        def commit_priority_input():
            try:
                priority_value = int(self.UIData['plugin_priority_edit_value'].get().strip())
            except ValueError:
                tkinter.messagebox.showerror(t('Plugin priority'), t('Enter an integer priority.'))
                return
            if not 0 <= priority_value <= gPluginPriorityLimit:
                tkinter.messagebox.showerror(t('Plugin priority'), t('Priority must be a non-negative integer.'))
                return
            commit_priority(priority_value)

        tkinter.Label(
            dialog, text=self.root.UIData['shallow_plugin_data_dict'][pluginNameSpace][0],
            bg=self.UIConfig['color_001'], fg=self.UIConfig['color_004'], anchor='w'
        ).place(x=20, y=15, width=380, height=24)
        tkinter.Label(
            dialog, text=t(
                'The lower the priority number, the earlier it runs; '
                'priority only affects event dispatch order, not plugin load order.'
            ),
            bg=self.UIConfig['color_001'], fg=self.UIConfig['color_002'],
            justify='left', anchor='nw', wraplength=380
        ).place(x=20, y=45, width=380, height=36)
        tkinter.Label(
            dialog, text=t('Priority'), bg=self.UIConfig['color_001'],
            fg=self.UIConfig['color_004'], anchor='w'
        ).place(x=20, y=90, width=60, height=30)
        self.UIData['plugin_priority_edit_value'] = tkinter.StringVar(dialog, value=str(priority_effective))
        priority_entry = tkinter.Entry(
            dialog, textvariable=self.UIData['plugin_priority_edit_value'],
            bg=self.UIConfig['color_004'], fg=self.UIConfig['color_005'], bd=0, font=('TkDefaultFont 12')
        )
        priority_entry.place(x=90, y=90, width=310, height=30)
        priority_entry.focus_set()
        priority_entry.select_range(0, tkinter.END)
        tkinter.Label(
            dialog,
            text=t(
                'Plugin default priority: {0}; click "Restore default" to remove this override.',
                priority_info.get('default', priority_effective),
            ),
            bg=self.UIConfig['color_001'], fg=self.UIConfig['color_002'], anchor='w'
        ).place(x=20, y=125, width=380, height=20)
        dialog_button(t('Confirm'), commit_priority_input, 20)
        dialog_button(t('Restore default'), lambda: commit_priority(None), 150)
        dialog_button(t('Cancel'), close_dialog, 280)
        priority_entry.bind('<Return>', lambda event: commit_priority_input())
        dialog.bind('<Escape>', lambda event: close_dialog())
        dialog.protocol('WM_DELETE_WINDOW', close_dialog)
        dialog.iconbitmap('./resource/tmp_favoricon.ico')

    def treeSelect(self, name, event):
        if name == 'tree':
            selected_item = self.UIObject['tree'].focus()
            if not selected_item:
                return

            # 从映射表获取插件的 namespace
            plugin_namespace_now = self.UIData['item_namespace_map'].get(selected_item, None)
            if not plugin_namespace_now:
                self.UIData['root_Label_NAMESPACE_StringVar'].set('N/A')
                self.UIData['root_Label_PRIORITY_StringVar'].set('N/A')
                self.UIData['root_Label_INFO_StringVar'].set(t('Plugin information not found'))
                self.layoutSidebarInfo()
                return

            self.UIData['root_Label_NAMESPACE_StringVar'].set(plugin_namespace_now)

            tmp_info_str = t('This plugin author did not provide a description.')
            tmp_priority_str = 'N/A'
            if plugin_namespace_now in self.root.UIData['shallow_plugin_data_dict']:
                plugin_menu_now = self.root.UIData['shallow_plugin_data_dict'][plugin_namespace_now]
                # 获取生效优先级与用户覆盖值
                priority_info = self.root.pluginPriorityInfo(plugin_namespace_now)
                priority_effective = priority_info.get('effective')
                if type(priority_effective) is not int and len(plugin_menu_now) > 6:
                    priority_effective = plugin_menu_now[6]
                if type(priority_info.get('user')) is int:
                    tmp_priority_str = t(
                        '{0} (user {1} / default {2})',
                        priority_effective,
                        priority_info['user'],
                        priority_info.get('default', 'N/A'),
                    )
                elif type(priority_effective) is int:
                    tmp_priority_str = t('{0} (default)', priority_effective)
                # 获取介绍
                if type(plugin_menu_now[4]) is str:
                    if plugin_menu_now[4] != 'N/A':
                        tmp_info_str = plugin_menu_now[4]

            self.UIData['root_Label_PRIORITY_StringVar'].set(tmp_priority_str)
            self.UIData['root_Label_INFO_StringVar'].set(tmp_info_str)
            self.layoutSidebarInfo()

    def layoutSidebarInfo(self):
        """按内容实际高度重排侧栏三段信息，保证每段之间的间距一致。"""
        sections = (
            ('root_Label_NAMESPACE_title', 'root_Label_NAMESPACE'),
            ('root_Label_PRIORITY_title', 'root_Label_PRIORITY'),
            ('root_Label_INFO_title', 'root_Label_INFO'),
        )
        if not all(name in self.UIObject for name, _ in sections):
            return
        if not all(value_name in self.UIObject for _, value_name in sections):
            return
        gap = 8
        available_bottom = 326  # 右侧按钮从 y=331 开始，留 5px 余量
        y = 15
        for index, (title_name, value_name) in enumerate(sections):
            title = self.UIObject[title_name]
            title_height = max(title.winfo_reqheight(), 20)
            title.place_configure(x=525, y=y, width=140, height=title_height)
            y += title_height
            value = self.UIObject[value_name]
            height = value.winfo_reqheight()
            if index == len(sections) - 1:
                height = max(height, available_bottom - y)
            else:
                height = max(height, title_height)
            value.place_configure(x=530, y=y, width=140, height=height)
            y += height + gap

    def clickRecord(self, name, event):
        self.UIData['click_record'][name] = event

    def pluginMenu(self, name):
        self.UIObject['tree_rightkey_menu'].delete(0, tkinter.END)

        selected_item = self.UIObject['tree'].focus()
        if not selected_item:
            self.UIObject['tree_rightkey_menu'].add_command(label=t('No plugin selected'), command=None)
            self.UIObject['tree_rightkey_menu'].post(
                self.UIData['click_record'][name].x_root,
                self.UIData['click_record'][name].y_root
            )
            return

        # 从映射表获取插件的 namespace
        plugin_namespace_now = self.UIData['item_namespace_map'].get(selected_item, None)

        if plugin_namespace_now and plugin_namespace_now in self.root.UIData['shallow_plugin_data_dict']:
            plugin_menu_now = self.root.UIData['shallow_plugin_data_dict'][plugin_namespace_now]
            priority_info = self.root.pluginPriorityInfo(plugin_namespace_now)
            self.UIObject['tree_rightkey_menu'].add_command(
                label=t('Change priority...'),
                command=lambda: self.startPluginPriorityEdit(plugin_namespace_now)
            )
            self.UIObject['tree_rightkey_menu'].add_command(
                label=t('Move to top'),
                command=lambda: self.root.setPluginPriorityTop(plugin_namespace_now)
            )
            self.UIObject['tree_rightkey_menu'].add_command(
                label=t('Move to bottom'),
                command=lambda: self.root.setPluginPriorityBottom(plugin_namespace_now)
            )
            if type(priority_info.get('user')) is int:
                self.UIObject['tree_rightkey_menu'].add_command(
                    label=t('Restore default priority'),
                    command=lambda: self.root.resetPluginPriority(plugin_namespace_now)
                )
            self.UIObject['tree_rightkey_menu'].add_separator()
            if type(plugin_menu_now[3]) is list and len(plugin_menu_now[3]) > 0:
                for plugin_menu_this in plugin_menu_now[3]:
                    self.UIObject['tree_rightkey_menu'].add_command(
                        label=plugin_menu_this[0],
                        command=self.root.sendPluginControlEventFunc(
                            plugin_menu_this[1],
                            plugin_menu_this[2]
                        )
                    )
            else:
                self.UIObject['tree_rightkey_menu'].add_command(label=t('No plugin menu'), command=None)
        else:
            self.UIObject['tree_rightkey_menu'].add_command(label=t('No plugin found'), command=None)

        self.UIObject['tree_rightkey_menu'].post(
            self.UIData['click_record'][name].x_root,
            self.UIData['click_record'][name].y_root
        )


def get_tree_force(tree_obj: ttk.Treeview):
    return tree_obj.item(tree_obj.focus())


# 此函数用于确保传入的tree组件的条目数不超过指定数目
def keep_tree_thin(tree_obj: ttk.Treeview, max_num: int = gTerminalDataMax, step_num: int = gTerminalDataStep):
    items = tree_obj.get_children()
    if len(items) > max_num:
        for i in range(min(max_num, step_num)):
            tree_obj.delete(items[i])


def releaseBase64Data(dir_path, file_name, base64_data):
    if not os.path.exists(dir_path):
        os.makedirs(dir_path)
    with open(dir_path + '/' + file_name, 'wb+') as tmp:
        tmp.write(base64.b64decode(base64_data))


# 修复 tkinter 8.6.9 的Treeview颜色bug，后续升级Python版本与配套Tkinter版本后可以移除
# 目前已知Python 3.10.4 中 tkinter 8.6.12 已修复
# https://core.tcl-lang.org/tk/info/509cafafae
def fix_Treeview_color(style):
    def fixed_map(option, style_in):
        # Returns the style map for 'option' with any styles starting with
        # ("!disabled", "!selected", ...) filtered out
        # style.map() returns an empty list for missing options, so this should
        # be future-safe
        return [elm for elm in style_in.map("Treeview", query_opt=option)
                if elm[:2] != ("!disabled", "!selected")]

    style.map(
        'Treeview',
        foreground=fixed_map('foreground', style),
        background=fixed_map('background', style)
    )


# WebUI 一次性密码窗口：由 nativeGUI 的 Tk 主循环以 Toplevel 展示，不单独创建解释器。
def password_dialog_icon():
    """弹窗图标：优先当前工作目录，其次源码目录下的资源目录。"""
    candidates = [
        os.path.join('.', 'resource', 'tmp_favoricon.ico'),
        str(Path(__file__).resolve().parents[2] / 'resource' / 'tmp_favoricon.ico'),
    ]
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate
    return None


def windows_desktop_available():
    """只在可见的 Windows 窗口站显示本机密码，不向后台服务弹窗。"""
    if os.name != 'nt':
        return False
    import ctypes
    from ctypes import wintypes

    class UserObjectFlags(ctypes.Structure):
        _fields_ = [('inherit', wintypes.BOOL), ('reserved', wintypes.BOOL), ('flags', wintypes.DWORD)]

    user32 = ctypes.windll.user32
    user32.GetProcessWindowStation.restype = wintypes.HANDLE
    user32.GetUserObjectInformationW.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ]
    flags = UserObjectFlags()
    required = wintypes.DWORD()
    station = user32.GetProcessWindowStation()
    return bool(station and user32.GetUserObjectInformationW(
        station, 1, ctypes.byref(flags), ctypes.sizeof(flags), ctypes.byref(required),
    ) and flags.flags & 1)


def show_password_dialog(master, password, migrated=False, on_ready=None):
    """本机一次性窗口；密码可选中或点击复制，不经过日志和网页。"""
    import tkinter

    # 与原生终端共用一套色板，避免系统默认灰色控件与主界面割裂。
    palette = {
        'bg': '#00A0EA', 'text': '#FFFFFF', 'hint': '#BBE9FF', 'field': '#FFFFFF', 'ink': '#000000',
        'primary': '#FFFFFF', 'primary_hover': '#BBE9FF',
        'secondary': '#40C3FF', 'secondary_hover': '#80D7FF',
    }
    dialog_width, dialog_height = 480, 258
    window = None
    try:
        window = tkinter.Toplevel(master)
        # 密码只展示一次，不能被先打开的 WebUI 浏览器盖住。
        window.attributes('-topmost', True)
        window.title(t('WebUI password (shown only once)'))
        window.resizable(False, False)
        window.configure(bg=palette['bg'])
        window.geometry('%dx%d+%d+%d' % (
            dialog_width, dialog_height,
            max(0, (window.winfo_screenwidth() - dialog_width) // 2),
            max(0, (window.winfo_screenheight() - dialog_height) // 3),
        ))
        icon = password_dialog_icon()
        if icon is not None:
            try:
                window.iconbitmap(icon)
            except tkinter.TclError:
                pass

        def place_label(text, x, y, size=432, height=18, font=('TkDefaultFont 10'), fg=None, variable=None):
            node = tkinter.Label(
                window, text=text, textvariable=variable, bg=palette['bg'],
                fg=fg or palette['text'], anchor='w', justify='left', font=font,
            )
            node.place(x=x, y=y, width=size, height=height)
            return node

        def place_button(text, command, x, y, size, primary):
            base = palette['primary'] if primary else palette['secondary']
            hover = palette['primary_hover'] if primary else palette['secondary_hover']
            node = tkinter.Button(
                window, text=text, command=command, bd=0, relief='flat', cursor='hand2',
                bg=base, fg=palette['bg'] if primary else palette['text'],
                activebackground=hover, activeforeground=palette['ink'],
                font=('TkDefaultFont 10'),
            )
            node.bind('<Enter>', lambda event: node.configure(bg=hover))
            node.bind('<Leave>', lambda event: node.configure(bg=base))
            node.place(x=x, y=y, width=size, height=38)
            return node

        heading = t('WebUI old token migrated') if migrated else t('WebUI initial password generated')
        subtitle = (
            t('The old token remains the login password; you can delete the old file after recording it.')
            if migrated else t('This is shown only once and cannot be viewed again after closing.')
        )
        place_label(heading, 24, 22, height=26, font=('TkDefaultFont 14 bold'))
        place_label(subtitle, 24, 52, fg=palette['hint'])
        place_label(t('Current WebUI password'), 24, 88, fg=palette['hint'])

        value = tkinter.StringVar(window, value=password)
        # 白色底框提供左右留白，输入框本身只读但仍可选中，方便手动复制或核对。
        field = tkinter.Frame(window, bg=palette['field'], bd=0, highlightthickness=0)
        field.place(x=24, y=108, width=432, height=44)
        entry = tkinter.Entry(
            field, textvariable=value, state='readonly', bd=0, highlightthickness=0,
            readonlybackground=palette['field'], fg=palette['ink'], font=('TkFixedFont 12'),
        )
        entry.place(x=12, y=5, width=408, height=34)

        status = tkinter.StringVar(window, value=t(
            'Please save it carefully; if you forget it after closing, reset from tray or terminal.'
        ))
        place_label('', 24, 162, variable=status, fg=palette['hint'])

        def copy_password():
            try:
                window.clipboard_clear()
                window.clipboard_append(password)
                window.update_idletasks()
                status.set(t('Password copied; do not paste it into group chats, logs, or other public places.'))
            except tkinter.TclError:
                status.set(t('Copy failed; select the password in the field above and copy it manually.'))
            entry.selection_range(0, tkinter.END)
            entry.focus_set()

        place_button(t('Copy password'), copy_password, 24, 194, 132, True)
        place_button(t('Close'), window.destroy, 346, 194, 110, False)
        window.bind('<Escape>', lambda event: window.destroy())
        window.protocol('WM_DELETE_WINDOW', window.destroy)
        window.update_idletasks()
        window.lift()
        gPasswordDialogWindows.append(window)
        if on_ready:
            on_ready()
        return True
    except tkinter.TclError:
        if window is not None:
            try:
                window.destroy()
            except tkinter.TclError:
                pass
        raise OSError(t('Unable to show the WebUI password; reset it locally')) from None
