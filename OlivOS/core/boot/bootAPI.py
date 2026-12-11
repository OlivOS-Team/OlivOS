# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/bootAPI.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   None
'''

# here put the import lib

import sys
import os
import time
import threading
import multiprocessing
import psutil
import atexit
import importlib
import traceback
import copy

import OlivOS

from . import bootConfigAPI
from . import bootControlAPI
from . import bootModelAPI
from . import bootRuntimeAPI
from . import bootLifecycleAPI

modelName = 'bootAPI'

gMonitorReg = {}
gLoggerProc = None


def releaseDir(dir_path):
    if not os.path.exists(dir_path):
        os.makedirs(dir_path)


def ensure_statistics_model(basic_conf):
    return bootConfigAPI.ensure_statistics_model(basic_conf)


def resolve_noblock(noblock=None, argv=None):
    '''显式参数优先；None 时回退旧行为（扫描 argv 中的 --noblock）。'''
    if noblock is not None:
        return bool(noblock)
    if argv is None:
        argv = sys.argv[1:]
    return '--noblock' in argv


_start_guard = threading.Lock()


def single_start(method):
    def wrapper(self, *args, **kwargs):
        if not _start_guard.acquire(blocking=False):
            raise RuntimeError(
                'Concurrent Entity.start() is not supported: language state is process-wide')
        try:
            return method(self, *args, **kwargs)
        finally:
            _start_guard.release()
    return wrapper


class Entity(object):
    def __init__(self, basic_conf=None, patch_conf=None, *, noblock=None, no_gui=None, language=None):
        self.Config = {
            'basic_conf_path': './conf/basic.json',
            'patch_conf_path': './conf/config.json'
        }
        if basic_conf is not None:
            self.Config['basic_conf_path'] = basic_conf
        if patch_conf is not None:
            self.Config['patch_conf_path'] = patch_conf
        self.noblock = noblock
        self.no_gui = no_gui
        self.language = language

    @single_start
    def start(self):
        # 兼容Win平台多进程，避免形成fork-bomb
        multiprocessing.freeze_support()
        atexit.register(killMain)
        sys.setrecursionlimit(100000)
        basic_conf_path = self.Config['basic_conf_path']
        patch_conf_path = self.Config['patch_conf_path']
        basic_conf = None
        basic_conf_models = None

        preLoadPrint('OlivOS - Witness Union')
        # 仅在整个实例启动时清理；插件重载由 WebUI 切换挂载后回收旧快照。
        try:
            OlivOS.webUI.resourceAPI.reset_cache(os.getcwd())
        except (OSError, ValueError) as error:
            preLoadPrint(f'WebUI cache cleanup failed: {error}')
        start_up_show_str = (r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/
''')
        print(start_up_show_str)
        print('･ﾟ( ﾉヮ´ )(`ヮ´ )σ`∀´) ﾟ∀ﾟ)σ' + ' [OlivOS - Witness Union]\n')

        basic_conf = bootConfigAPI.load_boot_config(
            basic_conf_path, patch_conf_path, preload_print=preLoadPrint,
            language=self.language)

        preLoadPrint('init models from config ... ')
        if basic_conf is not None:
            basic_conf_models = basic_conf['models']
            preLoadPrint('init models from config ... done')
        else:
            preLoadPrint('init models from config ... failed')
            raise ValueError(OlivOS.L10NAPI.t(
                                 'Base config is empty; cannot initialize components. Check conf/basic.json'))

        language_candidates = [
            self.language,
            os.environ.get(OlivOS.L10NAPI.LANGUAGE_ENV),
            basic_conf['system'].get('language'),
        ]
        for language_candidate in language_candidates:
            if not language_candidate:
                continue
            if OlivOS.L10NAPI.set_language(language_candidate):
                break
            preLoadPrint(OlivOS.L10NAPI.t(
                             'Unknown language [{0}], fallback to {1}',
                             language_candidate,
                             OlivOS.L10NAPI.get_language()))

        multiprocessing_dict = bootRuntimeAPI.create_queues(basic_conf, preLoadPrint)

        main_control = OlivOS.API.Control(
            name=basic_conf['system']['name'],
            init_list=basic_conf['system']['init'],
            control_queue=multiprocessing_dict[
                basic_conf['system']['control_queue']
            ],
            scan_interval=basic_conf['system']['interval']
        )

        for basic_conf_models_this_name in main_control.init_list:
            main_control.control_queue.put(
                main_control.packet('init', basic_conf_models_this_name),
                block=False
            )

        preLoadPrint('get init args ...')
        flag_noblock = resolve_noblock(self.noblock)
        flag_no_gui = bool(self.no_gui)
        preLoadPrint('get init args ... done')

        preLoadPrint('basic init done!')
        setSplashClose()
        webui_only = basic_conf['system'].get('proc_mode') == 'webUI'
        ctx = bootRuntimeAPI.BootContext(
            config=basic_conf,
            control=main_control,
            queues=multiprocessing_dict,
            flag_noblock=flag_noblock,
            flag_no_gui=flag_no_gui,
            webui_only=webui_only,
        )

        ctx.initial_pending.update(main_control.init_list)
        if bootLifecycleAPI.booter.runtime_info().get('managed'):
            bootLifecycleAPI.install_signals(ctx)
        while True:
            now = time.monotonic()
            if ctx.external_stop or (not ctx.external_stop_handled and now >= ctx.external_stop_check_at):
                ctx.external_stop_check_at = now + 0.25
                if ctx.external_stop or bootLifecycleAPI.booter.stop_requested():
                    ctx.external_stop = False
                    ctx.external_stop_handled = True
                    bootLifecycleAPI.request(ctx, 'stop')
            bootLifecycleAPI.tick(ctx)
            if main_control.control_queue.empty():
                time.sleep(main_control.scan_interval)
                continue
            else:
                try:
                    rx_packet_data = main_control.control_queue.get(
                        block=False
                    )
                except Exception:
                    continue
            try:
                if rx_packet_data.action == 'init':
                    # 兼容Win平台多进程，避免形成fork-bomb
                    multiprocessing.freeze_support()
                    basic_conf_models_this = basic_conf_models[rx_packet_data.key]
                    tmp_proc_mode = ctx.resolve_proc_mode(basic_conf_models_this)
                    if basic_conf_models_this['enable']:
                        logG(1, OlivOS.L10NAPI.t(
                                    'OlivOS model [{0}] will init',
                                    basic_conf_models_this['name'],
                                    prefix=modelName))
                        result = bootModelAPI.dispatch(
                            ctx, basic_conf_models_this, tmp_proc_mode)
                        if result is bootModelAPI.ModelResult.SKIP:
                            continue
                else:
                    result = bootControlAPI.dispatch(ctx, rx_packet_data)
                    if result is bootControlAPI.ControlResult.SKIP:
                        continue
                ctx.monitor()
            except Exception:
                if (rx_packet_data.action == 'init' and rx_packet_data.key in ctx.initial_pending
                        and basic_conf_models.get(rx_packet_data.key, {}).get('type') in ('logger', 'plugin', 'webUI')):
                    ctx.startup_failed = True
                # 单个异常包不能终结主控制循环：记录一次后继续处理后续包，
                # 否则之后所有重载、优先级更新、插件事件都会投进没人消费的死队列。
                logG(4, OlivOS.L10NAPI.t(
                            'OlivOS main control loop failed to handle packet [{0}], skipped: {1}',
                            getattr(rx_packet_data, 'action', 'N/A'),
                            traceback.format_exc(),
                            prefix=modelName))
            finally:
                if rx_packet_data.action == 'init':
                    ctx.initial_pending.discard(rx_packet_data.key)


def get_patch_config(basic_conf: dict, patch_conf: dict):
    return bootConfigAPI.get_patch_config(basic_conf, patch_conf)


def patch_config_by_path(basic_conf: dict, patch_conf: dict, path: list):
    return bootConfigAPI.patch_config_by_path(basic_conf, patch_conf, path)


def update_get_func(Proc_dict, basic_conf_models_this, control_queue):
    prepared = False
    try:
        prepared = OlivOS.updateAPI.OlivOSUpdateGet(
            logger_proc=Proc_dict[basic_conf_models_this['logger_proc']], control_queue=control_queue)
    finally:
        control_queue.put(OlivOS.API.Control.packet('update_prepare_done', {'prepared': prepared}), block=False)


# 进程监控
def bootMonitor(varDict: dict):
    try:
        gMonitorReg.setdefault('Proc_dict', {'keys': []})
        if (
            'Proc_dict' in varDict
            and type(varDict['Proc_dict']) is dict
        ):
            flagNeedRefresh = False
            for Proc_name in gMonitorReg['Proc_dict']['keys']:
                if Proc_name not in varDict['Proc_dict']:
                    flagNeedRefresh = True
                    logG(2, OlivOS.L10NAPI.t('OlivOS model [{0}] stopped', Proc_name, prefix=modelName))
            for Proc_name in varDict['Proc_dict']:
                if Proc_name not in gMonitorReg['Proc_dict']['keys']:
                    flagNeedRefresh = True
                    logG(2, OlivOS.L10NAPI.t('OlivOS model [{0}] init', Proc_name, prefix=modelName))
            if flagNeedRefresh:
                gMonitorReg['Proc_dict']['keys'] = copy.deepcopy(list(varDict['Proc_dict'].keys()))
    except Exception:
        traceback.print_exc()


# 进程管理
def killByPid(pid):
    parent = psutil.Process(pid)
    kill_process_and_its_children(parent)


def killMain():
    parent = psutil.Process(os.getpid())
    kill_process_and_its_children(parent)


def kill_process(p):
    try:
        p.terminate()
        _, alive = psutil.wait_procs([p, ], timeout=0.1)
        if len(alive):
            _, alive = psutil.wait_procs(alive, timeout=3.0)
            if len(alive):
                for p in alive:
                    p.kill()
    except Exception as e:
        print(e)


def kill_process_and_its_children(p):
    p = psutil.Process(p.pid)
    kill_process_children(p)
    kill_process(p)


def kill_process_children(p):
    p = psutil.Process(p.pid)
    if len(p.children()) > 0:
        for child in p.children():
            if hasattr(child, 'children') and len(child.children()) > 0:
                kill_process_and_its_children(child)
            else:
                kill_process(child)


# 重载链路的组件查找
def detach_proc_registration(proc):
    """组件被终止前，让它在父进程侧摘掉自己的对外登记。

    processing 模式下 terminate() 只杀子进程，不会回调父进程里的对象方法，
    于是 WebUI 还能读到停在最后一刻的活动记录。有专门钩子的组件在这里调用。
    """
    hook = getattr(proc, 'on_parent_terminate', None)
    if callable(hook):
        try:
            hook()
        except Exception:
            traceback.print_exc()


def get_proc_for_restart(Proc_dict, proc_name):
    '''取出可接收重载指令的组件，重载真空期内返回 None

    重载会先把组件从 Proc_dict 里弹出、再异步重建；这段窗口里重复到达的
    restart 请求必须当成空操作，直接取字典会抛 KeyError 打穿主控制循环。
    '''
    proc_this = Proc_dict.get(proc_name)
    if proc_this is None:
        return None
    if proc_this.Proc_info.rx_queue is None:
        return None
    return proc_this


def _current_schedule_source(packet, proc_dict):
    source = packet.key.get('schedule_source')
    if not isinstance(source, dict):
        return False
    name, generation = source.get('name'), source.get('generation')
    if not isinstance(name, str) or not isinstance(generation, str):
        return False
    proc = proc_dict.get(name)
    return getattr(proc, 'Proc_type', None) == 'plugin' and generation == proc.schedule_generation


def _send_schedule_status(proc_dict, packet=None):
    if packet is None:
        packet = OlivOS.API.Control.packet('send', {
            'target': {'type': 'webUI'},
            'data': {'action': 'plugin_schedule_status', 'data': None},
        })
    # 清除包与状态包走同一队列，避免终止后再应用排队的旧状态。
    for proc in proc_dict.values():
        if proc.Proc_type == 'webUI' and proc.Proc_info.rx_queue is not None:
            proc.Proc_info.rx_queue.put(packet, block=False)


def request_plugin_lifecycle(proc, action, started_at=None, *, instance_request=None, instance_deadline=None):
    if proc.Proc_info.rx_queue is not None:
        key = {'generation': proc.schedule_generation, 'started_at': started_at}
        if instance_request is not None:
            key['instance_request'] = instance_request
            key['instance_deadline'] = instance_deadline
        proc.Proc_info.rx_queue.put(OlivOS.API.Control.packet(action, key), block=False)


def complete_plugin_lifecycle(packet, proc_dict, process_dict, ctx=None):
    request = packet.key
    name = request.get('name')
    proc = proc_dict.get(name)
    operation = request.get('operation')
    permitted = ('restart',) if packet.action == 'restart_do' else ('stop', 'update')
    if (operation not in permitted or name not in process_dict or getattr(proc, 'Proc_type', None) != 'plugin'
            or request.get('generation') != proc.schedule_generation):
        return None
    if ctx is not None:
        ctx.stop_component(name)
    else:
        stop_component(name, proc_dict, process_dict)
    return operation


def stop_component(name, proc_dict, process_dict, timeout=None):
    proc = proc_dict.get(name)
    process = process_dict.get(name)
    if proc is not None:
        detach_proc_registration(proc)
    if process is not None:
        if timeout is None:
            process.terminate()
            process.join()
        else:
            if process.is_alive():
                process.terminate()
            if isinstance(process, threading.Thread):
                threading.Thread.join(process, timeout=timeout)
            else:
                process.join(timeout=timeout)
            if process.is_alive():
                raise TimeoutError('Component did not stop: ' + name)
    proc_dict.pop(name, None)
    process_dict.pop(name, None)


# 日志工具
def log(logger_proc, log_level, log_message, log_segment=None):
    if log_segment is None:
        log_segment = []
    try:
        if logger_proc is not None:
            logger_proc.log(log_level, log_message, log_segment)
    except Exception:
        traceback.print_exc()


def logG(log_level, log_message, log_segment=None):
    log(
        logger_proc=gLoggerProc,
        log_level=log_level,
        log_message=log_message,
        log_segment=log_segment
    )


# 启动画面的操作
def setSplashClose():
    if (
        '_PYIBoot_SPLASH' in os.environ
        or '_PYI_SPLASH_IPC' in os.environ
    ) and importlib.util.find_spec("pyi_splash"):
        import pyi_splash  # type: ignore[import]
        pyi_splash.close()


def setSplashText(msg: str):
    if (
        '_PYIBoot_SPLASH' in os.environ
        or '_PYI_SPLASH_IPC' in os.environ
    ) and importlib.util.find_spec("pyi_splash"):
        import pyi_splash  # type: ignore[import]
        pyi_splash.update_text(msg)


def preLoadPrint(msg: str):
    print(msg)
    # setSplashText(text)
