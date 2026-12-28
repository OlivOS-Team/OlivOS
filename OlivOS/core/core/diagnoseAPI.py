# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/diagnoseAPI.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   None
'''

import ctypes
import datetime
import json
import os
import platform
import queue
import re
import sys
import tempfile
import time
import traceback
from pathlib import Path

import OlivOS
from OlivOS.core.core import API

modelName = 'diagnoseAPI'

logfile_dir = './logfile'
logfile_file = 'OlivOS_logfile_%s.log'
logfile_file_unity = 'OlivOS_logfile_unity.log'
log_display_file = 'conf/log_display.json'
log_display_modes = ('op', 'cq')
log_code_pattern = re.compile(r'\[(?:OP|CQ):([^\]\r\n]*)\]')


def load_log_display_mode(root='.'):
    try:
        data = json.loads((Path(root) / log_display_file).read_text(encoding='utf-8'))
        if isinstance(data, dict) and data.get('format') in log_display_modes:
            return data['format']
    except (OSError, ValueError, TypeError):
        pass
    return 'op'


def save_log_display_mode(mode, root='.'):
    if mode not in log_display_modes:
        raise ValueError(OlivOS.L10NAPI.t('Unsupported log display mode'))
    path = Path(root) / log_display_file
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent,
                                         prefix='.log-display-', delete=False) as output:
            temporary = Path(output.name)
            json.dump({'format': mode}, output)
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def format_log_message(message, mode):
    if mode not in log_display_modes or not isinstance(message, str):
        return message

    def convert(match):
        body = match.group(1)
        if body.startswith(('at,', 'poke,')):
            if mode == 'cq':
                body = re.sub(r'(?<!\\),id=', ',qq=', body)
            else:
                body = re.sub(r'(?<!\\),qq=', ',id=', body)
        return '[' + mode.upper() + ':' + body + ']'

    return log_code_pattern.sub(convert, message)


level_dict = {
    -1: 'TRACE',
    0: 'DEBUG',
    1: 'NOTE',
    2: 'INFO',
    3: 'WARN',
    4: 'ERROR',
    5: 'FATAL'
}

level_color_dict = {
    'TRACE': '#666666',
    'DEBUG': 'green',
    'NOTE': 'black',
    'INFO': 'black',
    'WARN': '#E6992C',  # 原版'yellow'亮瞎狗眼，换一个
    'ERROR': 'red',
    'FATAL': 'red'
}

dict_ctype = {
    'STD_HANDLE': {
        'STD_INPUT_HANDLE': -10,
        'STD_OUTPUT_HANDLE': -11,
        'STD_ERROR_HANDLE': -12
    }
}


def releaseDir(dir_path):
    if not os.path.exists(dir_path):
        os.makedirs(dir_path)


def safe_text(value):
    """将孤立 Unicode 代理字符转义，避免日志输出破坏日志线程。"""
    try:
        return str(value).encode('utf-8', errors='backslashreplace').decode('utf-8')
    except Exception:
        try:
            return repr(value)
        except Exception:
            return '<unprintable>'


class logger(API.Proc_templet):
    def __init__(
            self,
            Proc_name='native_logger',
            scan_interval=0.001,
            dead_interval=1,
            logger_queue=None,
            logger_mode='console',
            logger_vis_level=None,
            control_queue=None
    ):
        API.Proc_templet.__init__(
            self,
            Proc_name=Proc_name,
            Proc_type='logger',
            scan_interval=scan_interval,
            dead_interval=dead_interval,
            rx_queue=logger_queue,
            tx_queue=None,
            control_queue=control_queue,
            logger_proc=self
        )
        if logger_vis_level is None:
            logger_vis_level = [2, 3, 4, 5]
        self.Proc_config['logger_queue'] = logger_queue
        self.Proc_config['logger_mode'] = logger_mode
        self.Proc_config['level_dict'] = level_dict
        self.Proc_config['color_dict'] = {
            'color': {
                'BLACK': 0,
                'RED': 1,
                'GREEN': 2,
                'YELLOW': 3,
                'BLUE': 4,
                'MAGENTA': 5,
                'CYAN': 6,
                'WHITE': 7
            },
            'type': {
                'front': 3,
                'background': 4
            },
            'shader': {
                'default': 0,
                'highlight': 1,
                '-highlight': 22,
                'underline': 4,
                '-underline': 24,
                'blink': 5,
                '-blink': 25,
                'reverse': 7,
                '-reverse': 27,
                'invisiable': 8,
                '-invisiable': 28
            },
            'color_win': {
                'BLACK': 0,                         # None
                'BLUE': 1 << 0,                     # B
                'GREEN': 1 << 1,                    # G
                'RED': 1 << 2,                      # R
                'YELLOW': 1 << 1 | 1 << 2,          # G + R
                'MAGENTA': 1 << 0 | 1 << 2,         # B + R
                'CYAN': 1 << 0 | 1 << 1,            # B + G
                'WHITE': 1 << 0 | 1 << 1 | 1 << 2   # G + B + R
            },
            'type_win': {
                'front': 0,
                'background': 4
            },
            'shader_win': {
                'default': 0,
                'highlight': 1 << 3,
                '-highlight': 0,
                'underline': 0,
                '-underline': 0,
                'blink': 0,
                '-blink': 0,
                'reverse': 1 << 3,
                '-reverse': 0,
                'invisiable': 0,
                '-invisiable': 0
            },
            'mapping': {
                'need': [-1, 0, 3, 4, 5],
                'front': {
                    -1: 'BLUE',
                    0: 'GREEN',
                    3: 'YELLOW',
                    4: 'RED',
                    5: 'RED',
                },
                'background': {},
                'shader': {
                    5: 'reverse'
                }
            }
        }
        self.Proc_data['extend_data'] = {
            'std_out_handle': None
        }
        self.Proc_config['logger_vis_level'] = logger_vis_level
        self.Proc_config['segment_type'] = {
            'default': ['[', ']'],
            'callback': ['<', '>']
        }
        self.Proc_config['logfile_count'] = 10
        self.Proc_data['logfile_count'] = self.Proc_config['logfile_count']
        self.Proc_config['logfile_count_out'] = 5000
        self.Proc_data['logfile_count_out'] = self.Proc_config['logfile_count_out']
        self.Proc_data['data_tmp'] = {
            'logfile': ''
        }

    class log_packet(dict):
        def __init__(self, log_level, log_message, log_time, log_segment=None):
            if log_segment is None:
                log_segment = []
            self['log_level'] = log_level
            self['log_message'] = log_message
            self['log_time'] = log_time
            self['log_segment'] = log_segment

    def run(self):
        releaseDir(logfile_dir)
        self.log_output_shader_init()
        self.log(2, OlivOS.L10NAPI.t('Welcome to OlivOS {0}', OlivOS.infoAPI.OlivOS_Version_Short, prefix=modelName))
        with open('%s/%s' % (logfile_dir, logfile_file_unity), 'w', encoding='utf-8'):
            pass
        self.log(2, OlivOS.L10NAPI.t('OlivOS diagnose logger [{0}] is running', self.Proc_name, prefix=modelName))
        flag_need_refresh = False
        while True:
            if self.Proc_data['logfile_count_out'] >= 0:
                self.Proc_data['logfile_count_out'] -= 1
            if self.Proc_data['logfile_count_out'] == 0:
                flag_need_refresh = True
            if self.Proc_info.rx_queue.empty():
                time.sleep(self.Proc_info.scan_interval)
                continue
            else:
                try:
                    packet_this = self.Proc_info.rx_queue.get(block=False)
                except Exception:
                    continue
                try:
                    self.log_output(packet_this, flag_need_refresh)
                except Exception:
                    # 单条日志出错不能终结日志线程：否则此后所有日志静默消失，只剩「控制台停在某一行」。
                    self.report_sink_error()
            if flag_need_refresh:
                self.save_logfile()
                flag_need_refresh = False
                self.Proc_data['logfile_count_out'] = self.Proc_config['logfile_count_out']

    def report_sink_error(self):
        '''日志通道自身出错时的兜底

        此类异常没法再走日志队列，只能写一次 stderr 留痕，
        并用标记避免同一条故障反复刷屏。
        '''
        if self.Proc_data.get('sink_error_reported'):
            return
        self.Proc_data['sink_error_reported'] = True
        try:
            sys.stderr.write(traceback.format_exc())
        except Exception:
            pass

    def log(self, log_level, log_message, log_segment=None):
        if log_segment is None:
            log_segment = []
        try:
            log_segment_safe = []
            for segment_this in log_segment:
                try:
                    segment_mark, segment_type = segment_this
                    log_segment_safe.append((safe_text(segment_mark), segment_type))
                except Exception:
                    log_segment_safe.append(segment_this)
            self.Proc_config['logger_queue'].put(
                self.log_packet(log_level, safe_text(log_message), time.time(), log_segment_safe),
                block=False
            )
        except queue.Full:
            # 队列写满时丢日志是预期行为，不能阻塞生产者
            pass
        except Exception:
            # 其余异常说明队列本身有问题，留一次痕迹，别让日志静默消失
            self.report_sink_error()

    def save_logfile(self):
        if self.Proc_data['data_tmp']['logfile'] == '':
            return
        file_name = logfile_file % str(time.strftime('%Y-%m-%d', time.localtime()))
        for file_name_this in (file_name, logfile_file_unity):
            try:
                with open('%s/%s' % (logfile_dir, file_name_this), 'a+', encoding='utf-8') as logfile_f:
                    logfile_f.write(self.Proc_data['data_tmp']['logfile'])
            except (OSError, ValueError):
                # 磁盘满、文件被占用时不能让日志线程跟着退出
                self.report_sink_error()
        self.Proc_data['data_tmp']['logfile'] = ''

    def log_output_shader_key(self, key=None):
        keylist = key
        keylist_str = None
        keylist_new = []
        keylist_new_this = None
        if keylist is None:
            keylist = [self.Proc_config['color_dict']['shader']['default']]
        for keylist_this in keylist:
            keylist_new_this = None
            if type(keylist_this) is list:
                keylist_new_this = ''
                for keylist_this_this in keylist_this:
                    keylist_new_this += str(keylist_this_this)
            elif type(keylist_this) is int:
                keylist_new_this = str(keylist_this)
            elif type(keylist_this) is str:
                keylist_new_this = keylist_this
            if keylist_new_this == '':
                keylist_new_this = None
            if keylist_new_this is not None:
                if type(keylist_new_this) is str:
                    keylist_new.append(keylist_new_this)
        keylist_str = '\033[%sm' % (';'.join(keylist_new),)
        return keylist_str

    def log_output_shader_init(self):
        tmp_logger_mode_list = []
        if type(self.Proc_config['logger_mode']) is str:
            tmp_logger_mode_list = [self.Proc_config['logger_mode']]
        elif type(self.Proc_config['logger_mode']) is list:
            tmp_logger_mode_list = self.Proc_config['logger_mode']
        if 'console_color' in tmp_logger_mode_list and platform.system() == 'Windows':
            self.Proc_data['extend_data']['std_out_handle'] = ctypes.windll.kernel32.GetStdHandle(
                dict_ctype['STD_HANDLE']['STD_OUTPUT_HANDLE'])
            if self.Proc_data['extend_data']['std_out_handle'] is not None:
                ctypes.windll.kernel32.SetConsoleTextAttribute(
                    self.Proc_data['extend_data']['std_out_handle'],
                    self.Proc_config['color_dict']['shader_win'][
                        'default'
                    ] | self.Proc_config['color_dict']['color_win'][
                        'WHITE'
                    ] << self.Proc_config['color_dict']['type_win'][
                        'front'
                    ]
                )

    def log_output_shader(self, log_output_str, log_packet_this):
        tmp_color = 'WHITE'
        tmp_color_bak = 'BLACK'
        tmp_shader = 'default'
        flag_have_color = False
        if log_packet_this['log_level'] in self.Proc_config['color_dict']['mapping']['need']:
            flag_have_color = True
            if log_packet_this['log_level'] in self.Proc_config['color_dict']['mapping']['front']:
                tmp_color = self.Proc_config['color_dict']['mapping']['front'][log_packet_this['log_level']]
            if log_packet_this['log_level'] in self.Proc_config['color_dict']['mapping']['background']:
                tmp_color_bak = (  # noqa: F841
                    self.Proc_config['color_dict']['mapping']['background'][log_packet_this['log_level']]
                )
            if log_packet_this['log_level'] in self.Proc_config['color_dict']['mapping']['shader']:
                tmp_shader = self.Proc_config['color_dict']['mapping']['shader'][log_packet_this['log_level']]
        if platform.system() == 'Windows':
            if flag_have_color and self.Proc_data['extend_data']['std_out_handle'] is not None:
                ctypes.windll.kernel32.SetConsoleTextAttribute(
                    self.Proc_data['extend_data']['std_out_handle'],
                    (
                        self.Proc_config['color_dict']['shader_win'][tmp_shader]
                        | self.Proc_config['color_dict']['color_win'][tmp_color]
                        << self.Proc_config['color_dict']['type_win']['front']
                    )
                )
            self.log_output_print(log_output_str)
            ctypes.windll.kernel32.SetConsoleTextAttribute(
                self.Proc_data['extend_data']['std_out_handle'],
                self.Proc_config['color_dict']['shader_win'][
                    tmp_shader
                ] | self.Proc_config['color_dict']['color_win'][
                    'WHITE'
                ] << self.Proc_config['color_dict']['type_win'][
                    'front'
                ]
            )
        elif flag_have_color:
            log_output_str = '%s%s%s' % (
                self.log_output_shader_key([
                    self.Proc_config['color_dict']['shader'][tmp_shader],
                    [
                        self.Proc_config['color_dict']['type']['front'],
                        self.Proc_config['color_dict']['color'][tmp_color]
                    ]
                ]),
                log_output_str,
                self.log_output_shader_key([
                    self.Proc_config['color_dict']['shader']['default']
                ])
            )
            self.log_output_print(log_output_str)
        else:
            self.log_output_print(log_output_str)

    def log_output_print(self, log_output_str):
        try:
            print(log_output_str)
        except UnicodeEncodeError:
            try:
                stdout_encoding = getattr(sys.stdout, 'encoding', None) or 'utf-8'
                fallback_str = str(log_output_str).encode(
                    stdout_encoding,
                    errors='backslashreplace'
                ).decode(stdout_encoding)
                print(fallback_str)
            except Exception:
                pass

    def log_output(self, log_packet_this, flag_need_refresh_out=False):
        tmp_logger_mode_list = []
        flag_need_refresh = False
        try:
            log_packet_this['log_message'] = safe_text(log_packet_this['log_message'])
            log_packet_this['log_segment'] = [
                (safe_text(segment_mark), segment_type)
                for segment_mark, segment_type in log_packet_this['log_segment']
            ]
        except Exception:
            pass
        if log_packet_this['log_level'] in self.Proc_config['logger_vis_level']:
            self.Proc_data['logfile_count'] -= 1
            if self.Proc_data['logfile_count'] <= 0 or flag_need_refresh_out:
                self.Proc_data['logfile_count'] = self.Proc_config['logfile_count']
                flag_need_refresh = True
            if type(self.Proc_config['logger_mode']) is str:
                tmp_logger_mode_list = [self.Proc_config['logger_mode']]
            elif type(self.Proc_config['logger_mode']) is list:
                tmp_logger_mode_list = self.Proc_config['logger_mode']
            log_output_str = self.__format_log_output(log_packet_this)
            # 文件通道优先落盘：控制台被 QuickEdit 选区阻塞（conhost 会挂住写入）时，
            # 日志文件不能跟着一起停写——这正是「日志莫名断流」的成因之一。
            if 'logfile' in tmp_logger_mode_list:
                self.Proc_data['data_tmp']['logfile'] += '%s\n' % log_output_str
                if flag_need_refresh:
                    self.save_logfile()
            for tmp_logger_mode_list_this in tmp_logger_mode_list:
                if tmp_logger_mode_list_this not in ['console', 'console_color']:
                    continue
                try:
                    if tmp_logger_mode_list_this == 'console_color':
                        self.log_output_shader(log_output_str, log_packet_this)
                    else:
                        self.log_output_print(log_output_str)
                except Exception:
                    # 控制台通道异常（句柄失效、编码问题）不能影响 logfile 与 GUI 通道
                    self.report_sink_error()
        for mode, target in [('native', 'nativeWinUI'), ('web', 'webUI')]:
            if mode not in self.Proc_config['logger_mode']:
                continue
            self.__sendControlEventSend(
                'send', {
                    'target': {
                        'type': target
                    },
                    'data': {
                        'action': 'logger',
                        'event': 'log',
                        'data': {
                            'data': log_packet_this,
                            'str': self.__get_log_message(log_packet_this)
                        }
                    }
                }
            )

    def __format_log_output(self, log_packet_this):
        log_output_str = '[' + str(
            datetime.datetime.fromtimestamp(int(log_packet_this['log_time']))) + '] - '
        log_output_str += '[' + self.Proc_config['level_dict'][log_packet_this['log_level']] + ']' + ' - '
        log_output_str += self.__get_log_message(log_packet_this)
        return log_output_str

    def __get_log_message(self, log_packet_this):
        log_output_str_1 = ''
        segment_type_config = self.Proc_config['segment_type']
        for segment_this in log_packet_this['log_segment']:
            (segment_this_mark, segment_this_type) = segment_this
            # 未注册的段类型（如插件自造的 'fallback'）不能打断日志线程：
            # 回退到 default 的括号样式，同时保留原始标记便于排查。
            segment_prefix, segment_suffix = segment_type_config.get(
                segment_this_type,
                segment_type_config['default']
            )
            log_output_str_1 += segment_prefix
            log_output_str_1 += safe_text(segment_this_mark)
            log_output_str_1 += segment_suffix + ' - '
        log_output_str_1 += safe_text(log_packet_this['log_message'])
        return log_output_str_1

    def __sendControlEventSend(self, action, data):
        if self.Proc_info.control_queue is not None:
            self.Proc_info.control_queue.put(
                API.Control.packet(
                    action,
                    data
                ),
                block=False
            )
