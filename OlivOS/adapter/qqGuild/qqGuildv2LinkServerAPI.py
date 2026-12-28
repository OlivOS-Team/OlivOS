# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/qqGuildv2LinkServerAPI.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   None
'''

import threading
import time
import json
import websocket
import uuid

import OlivOS

from . import qqGuildv2Policy as _policy


class server(OlivOS.API.Proc_templet):
    def __init__(
        self, Proc_name, scan_interval=_policy.LINK_SCAN_INTERVAL, dead_interval=_policy.LINK_DEAD_INTERVAL,
        rx_queue=None, tx_queue=None, logger_proc=None, debug_mode=False, bot_info_dict=None
    ):
        OlivOS.API.Proc_templet.__init__(
            self,
            Proc_name=Proc_name,
            Proc_type='qqGuildv2_link',
            scan_interval=scan_interval,
            dead_interval=dead_interval,
            rx_queue=rx_queue,
            tx_queue=tx_queue,
            logger_proc=logger_proc
        )
        self.Proc_config['debug_mode'] = debug_mode
        self.Proc_data['bot_info_dict'] = bot_info_dict
        self.Proc_data['extend_data'] = {
            'websocket_url': None,
            'pulse_interval': None,
            'last_s': None,
            'session_id': None,
            'last_rx_time': None,
            'ws_obj': None,
            'ws_item': None
        }
        self.Proc_data['platform_bot_info_dict'] = None

    def run(self):
        self.log(2, OlivOS.L10NAPI.t('OlivOS {0} link server [{1}] is running', 'qqGuild', self.Proc_name))
        tmp_fail_count = 0
        while True:
            api_obj = OlivOS.qqGuildv2SDK.API.getGateway(
                OlivOS.qqGuildv2SDK.get_SDK_bot_info_from_Plugin_bot_info(
                    self.Proc_data['bot_info_dict']
                )
            )
            try:
                api_obj.do_api('GET')
                api_obj_json = json.loads(api_obj.res)
                self.Proc_data['extend_data']['websocket_url'] = api_obj_json['url']
            except Exception:
                self.Proc_data['extend_data']['websocket_url'] = None
            if self.Proc_data['extend_data']['websocket_url'] is not None:
                tmp_connect_start_time = time.time()
                self.run_websocket_rx_connect_start()
                if time.time() - tmp_connect_start_time < _policy.LINK_SHORT_CONNECTION_SECONDS:
                    # 连接存活过短,视作失败(鉴权被拒/立即断开),累计退避
                    tmp_fail_count += 1
                else:
                    tmp_fail_count = 0
            else:
                tmp_fail_count += 1
            if tmp_fail_count > 0:
                # 指数退避:2s 起步,封顶 60s,避免高频打接口触发限频
                exponent = min(tmp_fail_count, _policy.LINK_RECONNECT_BACKOFF_MAX_EXPONENT)
                tmp_backoff_interval = min(
                    _policy.LINK_RECONNECT_BACKOFF_MAX, _policy.LINK_RECONNECT_BACKOFF_BASE ** exponent
                )
                self.log(
                    1,
                    OlivOS.L10NAPI.t(
                        'OlivOS {0} link server [{1}] websocket retry in {2}s',
                        'qqGuild', self.Proc_name, tmp_backoff_interval)
                )
                time.sleep(tmp_backoff_interval)
            time.sleep(self.Proc_info.scan_interval)

    def on_message(self, ws, message):
        try:
            # print(message)
            self.Proc_data['extend_data']['last_rx_time'] = time.time()
            tmp_data_rx_obj = OlivOS.qqGuildv2SDK.PAYLOAD.rxPacket(
                data=json.loads(message)
            )
            if not tmp_data_rx_obj.active:
                raise ValueError(OlivOS.L10NAPI.t('invalid gateway payload'))
            if tmp_data_rx_obj.data.s is not None:
                self.Proc_data['extend_data']['last_s'] = tmp_data_rx_obj.data.s
            if tmp_data_rx_obj.data.op == 0:
                if tmp_data_rx_obj.data.t in OlivOS.qqGuildv2SDK.qqDispatchEventTypes:
                    sdk_event = OlivOS.qqGuildv2SDK.event(tmp_data_rx_obj, self.Proc_data['bot_info_dict'])
                    tx_packet_data = OlivOS.pluginAPI.shallow.rx_packet(sdk_event)
                    self.Proc_info.tx_queue.put(tx_packet_data, block=False)
                if tmp_data_rx_obj.data.t == 'READY':
                    # 保存 session_id,供断线后 Resume(op 6) 恢复登录态使用
                    if (
                        type(tmp_data_rx_obj.data.d) is dict
                        and type(tmp_data_rx_obj.data.d.get('session_id', None)) is str
                    ):
                        self.Proc_data['extend_data']['session_id'] = tmp_data_rx_obj.data.d['session_id']
                    self.log(0, OlivOS.L10NAPI.t(
                        'OlivOS {0} link server [{1}] websocket identify ACK', 'qqGuild', self.Proc_name))
                elif tmp_data_rx_obj.data.t == 'RESUMED':
                    self.log(2, OlivOS.L10NAPI.t(
                        'OlivOS {0} link server [{1}] websocket resume ACK', 'qqGuild', self.Proc_name))
            elif tmp_data_rx_obj.data.op == 1:
                tmp_data = OlivOS.qqGuildv2SDK.PAYLOAD.sendHeartbeat(
                    self.Proc_data['extend_data']['last_s']
                ).dump()
                ws.send(tmp_data)
                self.log(0, OlivOS.L10NAPI.t(
                        'OlivOS {0} link server [{1}] websocket pulse send', 'qqGuild', self.Proc_name))
            elif tmp_data_rx_obj.data.op == 7:
                self.log(1, OlivOS.L10NAPI.t(
                        'OlivOS {0} link server [{1}] websocket reconnect requested', 'qqGuild', self.Proc_name))
                ws.close()
            elif tmp_data_rx_obj.data.op == 9:
                # Invalid Session:鉴权/Resume 参数错误,会话已不可恢复,清理后重连走全新 Identify
                self.log(3, OlivOS.L10NAPI.t(
                        'OlivOS {0} link server [{1}] websocket invalid session', 'qqGuild', self.Proc_name))
                self.Proc_data['extend_data']['session_id'] = None
                self.Proc_data['extend_data']['last_s'] = None
                ws.close()
            elif tmp_data_rx_obj.data.op == 10:
                self.Proc_data['extend_data']['pulse_interval'] = tmp_data_rx_obj.data.d['heartbeat_interval'] / 1000
                # 存在有效会话时优先 Resume(op 6) 续传断线期间事件,否则全新 Identify(op 2)
                flag_resume = (
                    self.Proc_data['extend_data']['session_id'] is not None
                    and self.Proc_data['extend_data']['last_s'] is not None
                )
                if flag_resume:
                    tmp_data = OlivOS.qqGuildv2SDK.PAYLOAD.sendResume(
                        OlivOS.qqGuildv2SDK.get_SDK_bot_info_from_Plugin_bot_info(
                            self.Proc_data['bot_info_dict']
                        ),
                        self.Proc_data['extend_data']['session_id'],
                        self.Proc_data['extend_data']['last_s']
                    ).dump()
                else:
                    # 全新会话:seq 从头计,心跳的 d 首次应为 null
                    self.Proc_data['extend_data']['last_s'] = None
                    tmp_data = OlivOS.qqGuildv2SDK.PAYLOAD.sendIdentify(
                        OlivOS.qqGuildv2SDK.get_SDK_bot_info_from_Plugin_bot_info(
                            self.Proc_data['bot_info_dict']
                        )
                    ).dump()
                threading.Thread(
                    target=self.run_pulse,
                    args=()
                ).start()
                ws.send(tmp_data)
                if flag_resume:
                    self.log(0, OlivOS.L10NAPI.t(
                        'OlivOS {0} link server [{1}] websocket resume send', 'qqGuild', self.Proc_name))
                else:
                    self.log(0, OlivOS.L10NAPI.t(
                        'OlivOS {0} link server [{1}] websocket identify send', 'qqGuild', self.Proc_name))
            elif tmp_data_rx_obj.data.op == 11:
                self.log(0, OlivOS.L10NAPI.t(
                        'OlivOS {0} link server [{1}] websocket pulse ACK', 'qqGuild', self.Proc_name))
        except Exception as error:
            self.log(
                3,
                OlivOS.L10NAPI.t(
                    'OlivOS {0} link server [{1}] websocket payload error [{2}: {3}]',
                    'qqGuild', self.Proc_name, type(error).__name__, str(error))
            )

    def on_error(self, ws, error):
        self.log(
            3,
            OlivOS.L10NAPI.t(
                'OlivOS {0} link server [{1}] websocket link error [{2}: {3}]',
                'qqGuild', self.Proc_name, type(error).__name__, str(error))
        )

    def on_close(self, ws, close_status_code, close_msg):
        # 4006 无效的 session id / 4007 seq 错误:会话不可恢复,清理后走全新 Identify
        if close_status_code in [4006, 4007]:
            self.Proc_data['extend_data']['session_id'] = None
            self.Proc_data['extend_data']['last_s'] = None
        self.log(
            0,
            OlivOS.L10NAPI.t(
                'OlivOS {0} link server [{1}] websocket link close [{2}]',
                'qqGuild', self.Proc_name, close_status_code)
        )

    def on_open(self, ws):
        self.log(2, OlivOS.L10NAPI.t(
            'OlivOS {0} link server [{1}] websocket link start', 'qqGuild', self.Proc_name))

    def run_pulse(self):
        tmp_ws_item = self.Proc_data['extend_data']['ws_item']
        while self.Proc_data['extend_data']['pulse_interval'] is not None:
            tmp_pulse_interval = self.Proc_data['extend_data']['pulse_interval']
            if tmp_pulse_interval > _policy.LINK_HEARTBEAT_SEND_AHEAD:
                tmp_pulse_interval -= _policy.LINK_HEARTBEAT_SEND_AHEAD
            time.sleep(tmp_pulse_interval)
            tmp_data = OlivOS.qqGuildv2SDK.PAYLOAD.sendHeartbeat(
                self.Proc_data['extend_data']['last_s']
            ).dump()
            if (
                tmp_ws_item != self.Proc_data['extend_data']['ws_item']
                or self.Proc_data['extend_data']['ws_item'] is None
            ):
                self.log(0, OlivOS.L10NAPI.t(
                    'OlivOS {0} link server [{1}] websocket pulse giveup', 'qqGuild', self.Proc_name))
                return
            tmp_last_rx_time = self.Proc_data['extend_data']['last_rx_time']
            if (
                tmp_last_rx_time is not None
                and time.time() - tmp_last_rx_time > (
                    tmp_pulse_interval * _policy.LINK_HEARTBEAT_MISSED_INTERVALS + _policy.LINK_HEARTBEAT_GRACE
                )
            ):
                # 链路静默过久(心跳 ACK/事件均无),判定为半开连接,强制断开触发重连(可 Resume)
                self.log(1, OlivOS.L10NAPI.t(
                    'OlivOS {0} link server [{1}] websocket pulse timeout', 'qqGuild', self.Proc_name))
                try:
                    if self.Proc_data['extend_data']['ws_obj'] is not None:
                        self.Proc_data['extend_data']['ws_obj'].close()
                except Exception:
                    pass
                break
            if self.Proc_data['extend_data']['ws_obj'] is not None:
                try:
                    self.Proc_data['extend_data']['ws_obj'].send(tmp_data)
                    self.log(0, OlivOS.L10NAPI.t(
                        'OlivOS {0} link server [{1}] websocket pulse send', 'qqGuild', self.Proc_name))
                except Exception:
                    break
            else:
                break
        self.log(0, OlivOS.L10NAPI.t(
            'OlivOS {0} link server [{1}] websocket pulse lost', 'qqGuild', self.Proc_name))
        return

    def run_websocket_rx_connect_start(self):
        websocket.enableTrace(False)
        ws = websocket.WebSocketApp(
            self.Proc_data['extend_data']['websocket_url'],
            on_open=self.on_open,
            on_message=self.on_message,
            on_error=self.on_error,
            on_close=self.on_close
        )
        self.Proc_data['extend_data']['ws_obj'] = ws
        self.Proc_data['extend_data']['ws_item'] = uuid.uuid4()
        self.Proc_data['extend_data']['last_rx_time'] = time.time()
        ws.run_forever()
        self.Proc_data['extend_data']['pulse_interval'] = None
        self.Proc_data['extend_data']['ws_obj'] = None
        self.Proc_data['extend_data']['ws_item'] = None
        self.log(2, OlivOS.L10NAPI.t(
            'OlivOS {0} link server [{1}] websocket link lost', 'qqGuild', self.Proc_name))
