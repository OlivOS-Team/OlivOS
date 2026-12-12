# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/core/boot/bootLifecycleAPI.py
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   整实例保存、停机及启动器交接
'''

import atexit
import multiprocessing.util
import os
import signal
import sys
import threading
import time
import uuid

import olivos_booter as booter

import OlivOS


_DEFAULT_SAVE_TIMEOUT = 120


def save_timeout(config):
    '''整实例保存预算（秒），读取合并配置中的 system.save_timeout。'''
    system = config.get('system') if isinstance(config, dict) else None
    value = system.get('save_timeout') if isinstance(system, dict) else None
    if type(value) in (int, float) and 0 < value <= sys.float_info.max:
        return float(value)
    return float(_DEFAULT_SAVE_TIMEOUT)


def save_budget(config, procs):
    interval = max((proc.Proc_info.dead_interval for proc in procs
                    if getattr(proc, 'Proc_type', None) == 'plugin'), default=0)
    return max(save_timeout(config), interval)


def publish(ctx, operation, phase, started_at=None, reason=None, *, request_id=None, install_status=None):
    data = {'operation': operation, 'phase': phase, 'started_at': started_at, 'reason': reason}
    if request_id is not None:
        data['request_id'] = request_id
    if install_status is not None:
        data['install_status'] = install_status
    if operation == 'update' and phase == 'preparing' and ctx.update_preparing:
        data['source'] = ctx.update_preparing[0].get('source', 'webui')
    for proc in list(ctx.procs.values()):
        if proc.Proc_type == 'webUI' and reason != 'instance_busy':
            proc.instance_operation = data
        if proc.Proc_type in ('webUI', 'nativeWinUI') and proc.Proc_info.rx_queue is not None:
            proc.Proc_info.rx_queue.put(ctx.control.packet('send', {
                'target': {'type': proc.Proc_type},
                'data': {'action': 'instance_lifecycle', 'data': data},
            }), block=False)
    if phase == 'cancelled' and reason == 'user_cancelled':
        OlivOS.bootAPI.logG(2, OlivOS.L10NAPI.t('OlivOS update stopped.'))
    elif phase == 'cancelled':
        OlivOS.bootAPI.logG(3, OlivOS.L10NAPI.t('OlivOS operation cancelled: {0}', reason))


def request(ctx, operation, started_at=None, *, request_id=None):
    info = booter.runtime_info()
    if operation not in ('restart', 'update', 'stop'):
        return False
    if operation != 'stop' and not info.get(operation + '_supported', False):
        publish(ctx, operation, 'cancelled', started_at, 'unsupported', request_id=request_id)
        return False
    if operation == 'stop' and getattr(ctx, 'update_preparing', None):
        install, cancelled = ctx.update_preparing
        request_id = install.get('request_id')
        if cancelled is not None:
            # 整实例停止会立即发布终态，只保留请求以便回收迟到的预检结果。
            ctx.update_preparing = install, None
            cancelled.set()
            publish(ctx, 'update', 'cancelled', install.get('started_at'), 'stop_requested',
                    request_id=request_id)
    if getattr(ctx, 'instance_lifecycle', None) is not None:
        if operation != 'stop':
            return False
        pending = ctx.instance_lifecycle
        if pending['operation'] == 'update':
            OlivOS.updateAPI.cancel_prepared_update()
            publish(ctx, 'update', 'cancelled', pending['started_at'], 'stop_requested',
                    request_id=pending.get('request_id'))
        pending['operation'] = 'stop'
        publish(ctx, 'stop', 'saving', pending['started_at'], request_id=pending.get('request_id'))
        return True
    if (ctx.retiring_plugins or ctx.cancelled_instance_requests) and operation != 'stop':
        publish(ctx, operation, 'cancelled', started_at, 'component_still_stopping', request_id=request_id)
        return False
    plugins = {}
    for name, proc in list(ctx.procs.items()):
        if proc.Proc_type != 'plugin':
            continue
        handle = ctx.proc_handles.get(name)
        if handle is None or not handle.is_alive():
            ctx.stop_component(name, timeout=0)
            OlivOS.bootAPI.logG(3, OlivOS.L10NAPI.t('Plugin loader is already stopped; save is unavailable: {0}', name))
        else:
            plugins[name] = proc.schedule_generation
    budget = save_budget(ctx.config, (ctx.procs[name] for name in plugins))
    pending = {'id': uuid.uuid4().hex, 'operation': operation, 'phase': 'saving', 'started_at': started_at,
               'request_id': request_id,
               'waiting': plugins, 'stopped': set(),
               'deadline': time.monotonic() + budget,
               'helper_check_at': 0.0}
    ctx.instance_lifecycle = pending
    publish(ctx, operation, 'saving', started_at, request_id=request_id)
    try:
        for name in plugins:
            if name in ctx.retiring_plugins:
                continue
            OlivOS.bootAPI.request_plugin_lifecycle(
                ctx.procs[name], 'plugin_stop', started_at, instance_request=pending['id'],
                instance_deadline=pending['deadline'])
    except Exception as error:
        cancel(ctx, str(error))
        return False
    return True


def cancel(ctx, reason):
    pending = ctx.instance_lifecycle
    if pending is None:
        return
    ctx.instance_lifecycle = None
    if pending['operation'] == 'update':
        OlivOS.updateAPI.cancel_prepared_update()
    if pending['waiting']:
        ctx.cancelled_instance_requests[pending['id']] = dict(pending['waiting'])
    for name in pending['stopped']:
        ctx.control.control_queue.put(ctx.control.packet('init', name), block=False)
    publish(ctx, pending['operation'], 'cancelled', pending['started_at'], reason, request_id=pending.get('request_id'))


def stop_saved_plugin(ctx, name, generation):
    try:
        ctx.stop_component(name, timeout=3)
        return True
    except TimeoutError:
        ctx.retiring_plugins[name] = generation
        return False


def reap_saved_plugins(ctx):
    for request_id, waiting in list(ctx.cancelled_instance_requests.items()):
        for name, generation in list(waiting.items()):
            if getattr(ctx.procs.get(name), 'schedule_generation', None) != generation:
                waiting.pop(name)
        if not waiting:
            ctx.cancelled_instance_requests.pop(request_id)
    for name, generation in list(ctx.retiring_plugins.items()):
        proc = ctx.procs.get(name)
        if getattr(proc, 'schedule_generation', None) != generation:
            ctx.retiring_plugins.pop(name)
            continue
        handle = ctx.proc_handles[name]
        if handle.is_alive():
            continue
        ctx.stop_component(name, timeout=0)
        ctx.retiring_plugins.pop(name)
        pending = ctx.instance_lifecycle
        if pending is not None and pending['waiting'].get(name) == generation:
            pending['waiting'].pop(name)
            pending['stopped'].add(name)
        else:
            ctx.control.control_queue.put(ctx.control.packet('init', name), block=False)


def complete(ctx, packet):
    key = packet.key
    request_id = key.get('instance_request') if isinstance(key, dict) else None
    if request_id is None:
        return False
    name = key.get('name')
    proc = ctx.procs.get(name)
    pending = ctx.instance_lifecycle
    cancelled = ctx.cancelled_instance_requests.get(request_id, {})
    matches = (getattr(proc, 'Proc_type', None) == 'plugin'
               and key.get('generation') == proc.schedule_generation and key.get('operation') == 'stop')
    if (pending is not None and request_id == pending['id'] and matches
            and pending['waiting'].get(name) == key.get('generation')):
        stopped = stop_saved_plugin(ctx, name, key['generation'])
        pending['waiting'].pop(name)
        if stopped:
            pending['stopped'].add(name)
        else:
            cancel(ctx, 'component_stop_timeout')
    elif name in cancelled:
        if cancelled[name] != key.get('generation'):
            return True
        if matches and stop_saved_plugin(ctx, name, key['generation']):
            ctx.control.control_queue.put(ctx.control.packet('init', name), block=False)
        cancelled.pop(name)
        if not cancelled:
            ctx.cancelled_instance_requests.pop(request_id, None)
    return True


def failed(ctx, key):
    request_id = key.get('instance_request')
    pending = ctx.instance_lifecycle
    if pending is None or pending['id'] != request_id:
        return complete(ctx, ctx.control.packet('plugin_lifecycle_complete', key))
    name = key.get('name')
    proc = ctx.procs.get(name)
    if (name in pending['waiting'] and getattr(proc, 'Proc_type', None) == 'plugin'
            and proc.schedule_generation == key.get('generation') == pending['waiting'][name]):
        stopped = stop_saved_plugin(ctx, name, key['generation'])
        pending['waiting'].pop(name)
        if stopped:
            pending['stopped'].add(name)
        cancel(ctx, key.get('reason', 'close_failed'))
    return True


def reject(ctx, key):
    request_id = key.get('instance_request')
    if request_id is None:
        return False
    pending = ctx.instance_lifecycle
    name = key.get('name')
    if (pending is not None and request_id == pending['id']
            and pending['waiting'].get(name) == key.get('generation') and name in pending['waiting']):
        pending['waiting'].pop(name)
        cancel(ctx, key.get('reason', 'rejected'))
    cancelled = ctx.cancelled_instance_requests.get(request_id)
    if cancelled is not None and cancelled.get(name) == key.get('generation'):
        cancelled.pop(name, None)
        if not cancelled:
            ctx.cancelled_instance_requests.pop(request_id, None)
    return True


def tick(ctx):
    reap_saved_plugins(ctx)
    if not ctx.instance_ready and not ctx.initial_pending and not ctx.startup_failed:
        plugins = {name: proc.schedule_generation for name, proc in ctx.procs.items() if proc.Proc_type == 'plugin'}
        webs = [proc for proc in ctx.procs.values() if proc.Proc_type == 'webUI']
        if (all(ctx.initial_plugins_ready.get(name) == generation for name, generation in plugins.items())
                and all(proc.ready.is_set() and not proc.error for proc in webs)):
            if booter.mark_ready():
                for proc in ctx.procs.values():
                    if proc.Proc_type == 'nativeWinUI' and proc.Proc_info.rx_queue is not None:
                        proc.Proc_info.rx_queue.put(ctx.control.packet('send', {
                            'data': {'action': 'launcher_ready'},
                        }), block=False)
            ctx.instance_ready = True
    pending = ctx.instance_lifecycle
    if pending is None:
        return
    now = time.monotonic()
    if pending['operation'] == 'update' and (not pending['waiting'] or now >= pending['helper_check_at']):
        pending['helper_check_at'] = now + 0.25
        if not booter.update_ready():
            cancel(ctx, 'update_helper_unavailable')
            return
    if not pending['waiting']:
        finish(ctx, pending)
    elif now >= pending['deadline']:
        cancel(ctx, 'timeout')


def finish(ctx, pending):
    try:
        pending['phase'] = 'stopping'
        publish(ctx, pending['operation'], 'stopping', pending['started_at'], request_id=pending.get('request_id'))
        names = sorted(ctx.procs, key=lambda name: ctx.procs[name].Proc_type == 'logger')
        for name in names:
            try:
                ctx.stop_component(name, timeout=3)
            except Exception as error:
                OlivOS.bootAPI.logG(4, str(error))
        OlivOS.bootAPI.kill_process_children(OlivOS.bootAPI.psutil.Process(os.getpid()))
        deadline = time.monotonic() + 3
        for thread in threading.enumerate():
            if thread is not threading.current_thread() and not thread.daemon:
                threading.Thread.join(thread, timeout=max(0, deadline - time.monotonic()))
        for stream in (sys.stdout, sys.stderr):
            if stream is not None and hasattr(stream, 'flush'):
                try:
                    stream.flush()
                except (OSError, ValueError):
                    pass
    finally:
        atexit.unregister(OlivOS.bootAPI.killMain)
        try:
            booter.exit_reason(pending['operation'])
        except SystemExit as error:
            # Saved plugins must not be held alive by an unresponsive auxiliary thread.
            os._exit(error.code if isinstance(error.code, int) else 1)


def restore_worker_signals(ctx):
    for signum, handler in ctx.worker_signal_handlers.items():
        signal.signal(signum, handler)


def install_signals(ctx):
    previous = {}

    def stop(signum, _frame):
        ctx.external_stop = True

    for signum in (signal.SIGINT, signal.SIGTERM):
        previous[signum] = signal.signal(signum, stop)
    ctx.worker_signal_handlers = previous
    multiprocessing.util.register_after_fork(ctx, restore_worker_signals)
    return previous
