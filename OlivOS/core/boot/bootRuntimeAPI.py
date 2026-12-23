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

import codecs
import copy
import errno
import io
import multiprocessing
import os
import select
import sys
import threading

modelName = 'bootRuntimeAPI'

_STDIO_LOCK = threading.Lock()
_STDIO_RECOVERY_STATE = threading.local()
_TRANSIENT_STDIO_ERRNOS = frozenset(
    code for code in (
        getattr(errno, 'EINTR', None),
        getattr(errno, 'EAGAIN', None),
        getattr(errno, 'EWOULDBLOCK', None),
    )
    if code is not None
)
# 仅这些错误码视为标准流失效（死 pty / 已关闭 fd / 断开的管道），与 stdio 无关的 OSError 不重试。
_STDIO_RECOVERY_ERRNOS = frozenset(
    code for code in (
        getattr(errno, 'EIO', None),
        getattr(errno, 'EBADF', None),
        getattr(errno, 'EPIPE', None),
    )
    if code is not None
)


def _set_fd_inheritable(fd):
    '''把被 devnull 占用的标准 fd 恢复为可继承，避免 exec/spawn 的子进程丢标准流。'''
    if hasattr(os, 'set_inheritable'):
        try:
            os.set_inheritable(fd, True)
        except OSError:
            pass


class _NullTextStream(io.TextIOBase):
    '''在 os.devnull 也无法打开时的最后兜底空输出流。'''

    @property
    def encoding(self):
        return 'utf-8'

    def writable(self):
        return True

    def write(self, text):
        return len(text)

    def flush(self):
        return None


def _stream_fileno(stream):
    if stream is None:
        return None
    fileno = getattr(stream, 'fileno', None)
    if not callable(fileno):
        return None
    try:
        fd = fileno()
    except (OSError, ValueError, io.UnsupportedOperation):
        return None
    return fd if isinstance(fd, int) and fd >= 0 else None


def _stream_closes_fd(stream):
    buffer_obj = getattr(stream, 'buffer', None)
    raw = getattr(buffer_obj, 'raw', buffer_obj) if buffer_obj is not None else stream
    return bool(getattr(raw, 'closefd', True))


def _resolve_stream_encoding(stream):
    encoding = getattr(stream, 'encoding', None)
    if isinstance(encoding, str) and encoding:
        try:
            codecs.lookup(encoding)
            return encoding
        except LookupError:
            pass
    return 'utf-8'


def _is_fd_broken(fd):
    if fd is None:
        return False
    if os.name != 'nt' and hasattr(select, 'poll'):
        try:
            poller = select.poll()
            poller.register(fd, select.POLLOUT)
            events = poller.poll(0)
        except OSError as error:
            return error.errno not in _TRANSIENT_STDIO_ERRNOS
        except (OverflowError, ValueError):
            return False
        hangup_mask = getattr(select, 'POLLERR', 0) | getattr(select, 'POLLHUP', 0)
        for _event_fd, revents in events:
            if revents & hangup_mask:
                return True
    # POLLNVAL（含 macOS 特殊设备）与常规路径统一走 os.fstat 校验，并保持瞬态错误口径一致。
    try:
        os.fstat(fd)
    except OSError as error:
        return error.errno not in _TRANSIENT_STDIO_ERRNOS
    return False


def _is_stdio_broken(stream, fd):
    if stream is None or getattr(stream, 'closed', False):
        return False
    flush = getattr(stream, 'flush', None)
    if callable(flush):
        try:
            flush()
        except OSError as error:
            if error.errno not in _TRANSIENT_STDIO_ERRNOS:
                return True
        except (AttributeError, ValueError):
            return False
    return _is_fd_broken(fd)


def _close_broken_stream(stream):
    close = getattr(stream, 'close', None)
    if not callable(close):
        return
    try:
        close()
    except (OSError, ValueError):
        pass


def _open_safe_devnull_stream(stream, fd, expected_fd):
    encoding = _resolve_stream_encoding(stream)
    try:
        devnull_fd = os.open(os.devnull, os.O_WRONLY)
    except OSError:
        return _NullTextStream()
    rebound_expected_fd = False
    closes_fd = False
    try:
        # fd 为 None 表示包装流没有可用的 fileno()（如插件自定义的 stdout 包装），
        # 但 flush 已证明底层标准输出失效，同样需要把 OS 层的 expected_fd 重新绑定到 devnull。
        if fd == expected_fd or fd is None:
            closes_fd = fd is not None and _stream_closes_fd(stream)
            if closes_fd:
                # 旧流拥有 expected_fd 时，先确保手里持有非 expected_fd 的 devnull 副本再关闭旧流，
                # 防止关闭旧流或后续 GC 把刚重绑好的 fd 1/2 关掉。
                if devnull_fd == expected_fd:
                    devnull_fd = os.dup(devnull_fd)
                _close_broken_stream(stream)
            if devnull_fd == expected_fd:
                # 原 fd 已关闭并被 os.open 复用；dup2(fd, fd) 不会清除 O_CLOEXEC，需显式恢复可继承。
                _set_fd_inheritable(expected_fd)
                rebound_expected_fd = True
            else:
                try:
                    os.dup2(devnull_fd, expected_fd)
                    rebound_expected_fd = True
                except OSError:
                    rebound_expected_fd = False
        if rebound_expected_fd and (not closes_fd or getattr(stream, 'closed', False)):
            new_stream = open(
                expected_fd,
                'w',
                encoding=encoding,
                errors='replace',
                closefd=False,
            )
            if devnull_fd != expected_fd:
                try:
                    os.close(devnull_fd)
                except OSError:
                    pass
            devnull_fd = None
            return new_stream
        if devnull_fd in (0, 1, 2):
            _set_fd_inheritable(devnull_fd)
        new_stream = os.fdopen(
            devnull_fd,
            'w',
            encoding=encoding,
            errors='replace',
        )
        devnull_fd = None
        return new_stream
    except OSError:
        return _NullTextStream()
    finally:
        if devnull_fd is not None and (not rebound_expected_fd or devnull_fd != expected_fd):
            try:
                os.close(devnull_fd)
            except OSError:
                pass


def sanitize_stdio():
    '''探测并净化已失效的标准输出/错误流，防止死 pty 导致 multiprocessing 启动失败。

    仅在流 flush 抛非瞬态 OSError 或底层 fd 已挂断/失效时替换为安全流，
    保持正常终端、文件重定向、Windows 无控制台（None）和闭合流的既有行为不变。
    返回本次被净化的流名称列表（如 ['stdout', 'stderr']）。
    '''
    repaired = []
    with _STDIO_LOCK:
        replaced = {}
        for stream_name, expected_fd in (('stdout', 1), ('stderr', 2)):
            stream = getattr(sys, stream_name, None)
            if stream is not None and id(stream) in replaced:
                # stdout 与 stderr 指向同一个失效对象：上一步已关闭并替换，这里直接复用同一安全流。
                setattr(sys, stream_name, replaced[id(stream)])
                repaired.append(stream_name)
                continue
            fd = _stream_fileno(stream)
            if not _is_stdio_broken(stream, fd):
                continue
            safe_stream = _open_safe_devnull_stream(stream, fd, expected_fd)
            if stream is not None:
                replaced[id(stream)] = safe_stream
            setattr(sys, stream_name, safe_stream)
            repaired.append(stream_name)
    return repaired


def run_with_stdio_recovery(action):
    '''在执行启动动作前净化失效标准流；遇竞态 OSError 仅在最外层净化后重试一次。'''
    if getattr(_STDIO_RECOVERY_STATE, 'active', False):
        return action()
    _STDIO_RECOVERY_STATE.active = True
    try:
        sanitize_stdio()
        try:
            return action()
        except OSError as error:
            # 只有明确属于标准流失效的 errno 且净化真的修好了流才重试，避免把无关 OSError 再执行一遍。
            if error.errno in _STDIO_RECOVERY_ERRNOS and sanitize_stdio():
                return action()
            raise
    finally:
        _STDIO_RECOVERY_STATE.active = False


def start_process(name, target, daemon=False, args=(), process_cls=None):
    '''创建并启动 multiprocessing 子进程，统一复用标准流净化与单次竞态重试。'''
    factory = multiprocessing.Process if process_cls is None else process_cls

    def _spawn():
        proc_this = factory(name=name, target=target, args=args)
        proc_this.daemon = daemon
        proc_this.start()
        return proc_this

    return run_with_stdio_recovery(_spawn)


def _start_proc_unity(proc, mode):
    '''启动组件；processing 模式下先净化损坏的标准流，遇竞态失效则净化后重试一次。'''
    if mode != 'processing':
        return proc.start_unity(mode)
    return run_with_stdio_recovery(lambda: proc.start_unity(mode))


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

    def __init__(self, config, control, queues, flag_noblock=False, webui_only=False, flag_no_gui=False,
                 basic_conf_path='./conf/basic.json', patch_conf_path='./conf/config.json'):
        self.config = config
        self.startup_config = copy.deepcopy(config)
        self.models = config['models']
        self.control = control
        self.queues = queues
        self.basic_conf_path = basic_conf_path
        self.patch_conf_path = patch_conf_path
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
        self.update_preparing = None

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
        handle = _start_proc_unity(proc, mode)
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
        handle = _start_proc_unity(proc, mode)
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
