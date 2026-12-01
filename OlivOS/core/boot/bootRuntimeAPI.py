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

    def __init__(self, config, control, queues, flag_noblock=False, webui_only=False):
        self.config = config
        self.models = config['models']
        self.control = control
        self.queues = queues
        self.procs = {}
        self.proc_handles = {}
        self.account_bot_info_dict = {}
        self.plugin_bot_info_dict = {}
        self.logger_proc = None
        self.schedule_status_packet = None
        self.flag_noblock = flag_noblock
        self.webui_only = webui_only

    def model(self, name):
        return self.models[name]

    def logger_for(self, model_conf):
        return self.procs[model_conf['logger_proc']]

    def queue(self, name):
        return self.queues[name]

    def proc(self, name):
        return self.procs.get(name)

    def sync_runtime(self, account_bot_info_dict=None, plugin_bot_info_dict=None,
                     logger_proc=None, schedule_status_packet=None):
        self.account_bot_info_dict = account_bot_info_dict
        self.plugin_bot_info_dict = plugin_bot_info_dict
        self.logger_proc = logger_proc
        self.schedule_status_packet = schedule_status_packet

    def monitor(self):
        from . import bootAPI
        bootAPI.bootMonitor({'Proc_dict': self.procs})
