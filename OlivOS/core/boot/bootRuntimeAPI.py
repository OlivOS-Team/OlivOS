# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/core/boot/bootRuntimeAPI.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   启动运行时上下文：队列、组件注册表与监控
'''

# here put the import lib

import multiprocessing
import threading

modelName = 'bootRuntimeAPI'


def create_queues(config, preload_print=None):
    '''按配置创建队列；日志文案与顺序保持不变。'''
    print_fn = preload_print or print
    queues = {}
    print_fn('generate queue from config ... ')
    for queue_name in config['queue']:
        print_fn('generate [%s] queue ...' % queue_name)
        queues[queue_name] = multiprocessing.Queue()
        print_fn('generate [%s] queue ... done' % queue_name)
    print_fn('generate queue from config ... all done')
    return queues


class BootContext(object):
    '''启动装配的显式运行时状态。

    本次只接管队列、进程注册表与监控；账号字典/logger/调度快照通过
    sync_runtime 保持同步，后续阶段再迁移到处理器直接读写。
    '''

    def __init__(self, config, control, queues, flag_noblock=False, webui_only=False, flag_no_gui=False):
        self.config = config
        self.models = config['models']
        self.control = control
        self.queues = queues
        self.procs = {}
        self.proc_handles = {}
        self.components = {}
        self.account_bot_info_dict = {}
        self.plugin_bot_info_dict = {}
        self.logger_proc = None
        self.schedule_status_packet = None
        self.flag_noblock = flag_noblock
        self.flag_no_gui = flag_no_gui
        self.webui_only = webui_only
        self.instance_lifecycle = None
        self.cancelled_instance_requests = {}
        self.retiring_plugins = {}
        self.instance_ready = False
        self.initial_pending = set()
        self.initial_plugins_ready = {}
        self.startup_failed = False
        self.external_stop = False
        self.external_stop_handled = False
        self.external_stop_check_at = 0.0
        self.update_preparing = False

    def model(self, name):
        return self.models[name]

    def logger_for(self, model_conf):
        return self.procs[model_conf['logger_proc']]

    def queue(self, name):
        return self.queues[name]

    def proc(self, name):
        return self.procs.get(name)

    def system_event(self, name):
        system = self.config.get('system') if isinstance(self.config, dict) else None
        table = system.get('event', {}) if isinstance(system, dict) else {}
        return table.get(name, []) if isinstance(table, dict) else []

    def system_type_event(self, name):
        system = self.config.get('system') if isinstance(self.config, dict) else None
        table = system.get('type_event', {}) if isinstance(system, dict) else {}
        return table.get(name, []) if isinstance(table, dict) else []

    def resolve_proc_mode(self, model_conf=None, default='threading'):
        '''复刻 Entity.start 现有的模式决策；类型特例集中在这里。'''
        if not model_conf:
            return default
        raw = 'auto'
        system = self.config.get('system') if isinstance(self.config, dict) else None
        if isinstance(system, dict) and 'proc_mode' in system:
            raw = system['proc_mode']
        if 'proc_mode' in model_conf:
            raw = model_conf['proc_mode']
        mode = raw
        if raw in ('webUI', 'auto'):
            mode = 'threading'
        model_type = model_conf.get('type')
        if model_type == 'plugin':
            mode = 'processing'
        elif model_type in ('statistics', 'webUI'):
            mode = 'threading'
        elif model_type in ('webview_page', 'tx_turingTest_webview_page'):
            mode = 'processing'
        return mode

    def register_component(self, name, proc, proc_type=None):
        self.procs[name] = proc
        record = {
            'name': name,
            'proc': proc,
            'handle': None,
            'mode': None,
            'proc_type': proc_type or getattr(proc, 'Proc_type', None),
            'controllable': True,
        }
        self.components[name] = record
        return record

    def start_component(self, name, proc, model_conf=None, mode=None):
        if mode is None:
            mode = self.resolve_proc_mode(model_conf)
        record = self.register_component(name, proc)
        record['mode'] = mode
        handle = proc.start_unity(mode)
        record['handle'] = handle
        self.proc_handles[name] = handle
        return handle

    def start_registered_component(self, name, model_conf=None, mode=None):
        '''仅当组件已登记但尚未启动时启动；保持现有条件式 start 语义。'''
        if name not in self.procs:
            raise KeyError(name)
        if name in self.proc_handles:
            return self.proc_handles[name]
        if mode is None:
            mode = self.resolve_proc_mode(model_conf)
        proc = self.procs[name]
        handle = proc.start_unity(mode)
        self.proc_handles[name] = handle
        record = self.components.get(name)
        if record is None:
            record = self.register_component(name, proc)
        record['handle'] = handle
        record['mode'] = mode
        return handle

    def start_auxiliary_task(self, name, target, args=(), kwargs=None):
        thread = threading.Thread(target=target, args=args, kwargs=kwargs or {})
        thread.start()
        self.components[name] = {
            'name': name,
            'proc': None,
            'handle': thread,
            'mode': 'threading',
            'proc_type': 'auxiliary',
            'controllable': False,
        }
        return thread

    def stop_component(self, name, timeout=None):
        record = self.components.get(name)
        if record is not None and record.get('proc') is None:
            self.components.pop(name, None)
            return False
        from . import bootAPI
        if timeout is None:
            bootAPI.stop_component(name, self.procs, self.proc_handles)
        else:
            bootAPI.stop_component(name, self.procs, self.proc_handles, timeout=timeout)
        self.components.pop(name, None)
        return True

    def component_state(self, name):
        record = self.components.get(name)
        if record is not None and record.get('proc') is None:
            handle = record.get('handle')
            alive = getattr(handle, 'is_alive', lambda: False)
            return 'running' if alive() else 'absent'
        if name in self.procs:
            handle = self.proc_handles.get(name)
            if handle is None:
                return 'running'
            alive = getattr(handle, 'is_alive', lambda: True)
            return 'running' if alive() else 'absent'
        return 'absent'

    def sync_runtime(self, account_bot_info_dict=None, plugin_bot_info_dict=None,
                     logger_proc=None, schedule_status_packet=None):
        self.account_bot_info_dict = account_bot_info_dict
        self.plugin_bot_info_dict = plugin_bot_info_dict
        self.logger_proc = logger_proc
        self.schedule_status_packet = schedule_status_packet

    def monitor(self):
        from . import bootAPI
        bootAPI.bootMonitor({'Proc_dict': self.procs})
