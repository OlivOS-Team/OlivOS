# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/core/boot/bootControlAPI.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   主控制循环 action 路由
'''

# here put the import lib

import enum
import platform
import threading
import time
import traceback

import OlivOS

modelName = 'bootControlAPI'


class ControlResult(enum.Enum):
    HANDLED = 1
    SKIP = 2
    UNHANDLED = 3


def _boot():
    from . import bootAPI
    return bootAPI


def handle_restart_do(ctx, packet):
    boot = _boot()
    if boot.bootLifecycleAPI.complete(ctx, packet):
        return ControlResult.HANDLED
    request = packet.key
    if isinstance(request, dict):
        operation = boot.complete_plugin_lifecycle(
            packet, ctx.procs, ctx.proc_handles, ctx=ctx)
        if operation == 'restart':
            ctx.control.control_queue.put(
                ctx.control.packet('init', request['name']), block=False)
        if (operation is not None and ctx.schedule_status_packet is not None
                and ctx.schedule_status_packet.key['schedule_source']['name'] == request['name']):
            ctx.schedule_status_packet = None
            boot._send_schedule_status(ctx.procs)
    elif packet.action == 'restart_do':
        proc_this = boot.get_proc_for_restart(ctx.procs, request)
        if proc_this is None or request not in ctx.proc_handles:
            boot.logG(4, OlivOS.L10NAPI.t(
                             'Component [{0}] is not running; ignored restart request',
                             request))
        elif proc_this.Proc_type == 'plugin':
            boot.request_plugin_lifecycle(proc_this, 'restart_do')
        else:
            time.sleep(proc_this.Proc_info.dead_interval)
            ctx.stop_component(request)
            ctx.control.control_queue.put(
                ctx.control.packet('init_type', proc_this.Proc_type), block=False)
    return ControlResult.HANDLED


def handle_plugin_lifecycle_rejected(ctx, packet):
    boot = _boot()
    request = packet.key
    if boot.bootLifecycleAPI.reject(ctx, request):
        return ControlResult.HANDLED
    proc_this = ctx.procs.get(request['name'])
    if request['generation'] == getattr(proc_this, 'schedule_generation', None):
        boot.logG(3, OlivOS.L10NAPI.t(
                         'Component [{0}] cancelled {1}: {2}',
                         request['name'],
                         request['operation'],
                         request['reason']))
    return ControlResult.HANDLED


def handle_restart_send(ctx, packet):
    boot = _boot()
    if getattr(ctx, 'instance_lifecycle', None) is not None or getattr(ctx, 'update_preparing', False):
        return ControlResult.SKIP
    request = packet.key
    proc_type = request.get('type') if isinstance(request, dict) else request
    started_at = request.get('started_at') if isinstance(request, dict) else None
    for model_name in ctx.models:
        model_conf = ctx.models[model_name]
        if model_conf['type'] == proc_type:
            proc_this = boot.get_proc_for_restart(ctx.procs, model_conf['name'])
            if proc_this is None:
                # WebUI 按钮与原生托盘菜单发同一个包，连点两下就会打在
                # dead_interval 真空期里：此时忽略请求，不能让核心崩掉。
                boot.logG(4, OlivOS.L10NAPI.t(
                                 'Component [{0}] is restarting; duplicate restart request ignored',
                                 model_conf['name'],
                                 prefix=modelName))
                continue
            if proc_this.Proc_type == 'plugin':
                boot.request_plugin_lifecycle(proc_this, 'restart_do', started_at)
            else:
                proc_this.Proc_info.rx_queue.put(
                    ctx.control.packet('restart_do', proc_this.Proc_name), block=False)
    return ControlResult.HANDLED


def handle_send(ctx, packet):
    boot = _boot()
    if (isinstance(packet.key, dict)
            and packet.key.get('target', {}).get('type') == 'webUI'
            and packet.key.get('data', {}).get('action') == 'plugin_schedule_status'):
        if boot._current_schedule_source(packet, ctx.procs):
            ctx.schedule_status_packet = packet
            boot._send_schedule_status(ctx.procs, packet)
        return ControlResult.SKIP
    OlivOS.webUI.serverAPI.forward_packet(packet, ctx.procs)
    if type(packet.key) is dict:
        if 'target' in packet.key:
            if 'type' in packet.key['target']:
                flag_target_all = (packet.key['target']['type'] == 'all')
                flag_fliter = 'all'
                if 'fliter' in packet.key['target']:
                    flag_fliter = packet.key['target']['fliter']
                for model_name in ctx.models:
                    model_conf = ctx.models[model_name]
                    if flag_target_all or model_conf['type'] == packet.key['target']['type']:
                        proc_name = model_conf['name']
                        if 'hash' in packet.key['target']:
                            proc_name = '%s=%s' % (model_conf['name'], packet.key['target']['hash'])
                        if proc_name in ctx.procs:
                            if flag_fliter in ['all', 'control_only']:
                                try:
                                    if ctx.procs[proc_name].Proc_info.control_rx_queue is not None:
                                        ctx.procs[proc_name].Proc_info.control_rx_queue.put(
                                            packet, block=False)
                                except Exception:
                                    traceback.print_exc()
                            if flag_fliter in ['all', 'rx_only']:
                                try:
                                    if ctx.procs[proc_name].Proc_info.rx_queue is not None:
                                        ctx.procs[proc_name].Proc_info.rx_queue.put(
                                            packet, block=False)
                                except Exception:
                                    traceback.print_exc()
    return ControlResult.HANDLED


def _start_page(ctx, page_conf, proc_name, page_proc):
    ctx.register_component(proc_name, page_proc, proc_type=page_conf['type'])
    ctx.start_registered_component(
        proc_name, model_conf=page_conf, mode=ctx.resolve_proc_mode(page_conf))


def handle_open_webview_page(ctx, packet):
    if isinstance(packet.key, dict):
        page_data = packet.key.get('data', {})
        should_forward_webui = (
            isinstance(page_data, dict)
            and page_data.get('forward_webui', True) is not False
        )
        if should_forward_webui:
            for web_proc in list(ctx.procs.values()):
                if web_proc.Proc_type == 'webUI':
                    web_proc.consume(ctx.control.packet('send', {
                        'data': dict(page_data, action='webui_open_page')
                    }))
    if not getattr(ctx, 'flag_no_gui', False) and platform.system() == 'Windows':
        if (
            type(packet.key) is dict
            and 'target' in packet.key
            and type(packet.key['target']) is dict
            and 'data' in packet.key
            and type(packet.key['data']) is dict
            and 'action' in packet.key['target']
            and 'name' in packet.key['target']
            and 'title' in packet.key['data']
            and 'url' in packet.key['data']
        ):
            if 'init' == packet.key['target']['action']:
                for model_name in ctx.models:
                    page_conf = ctx.models[model_name]
                    if 'webview_page' == page_conf['type']:
                        proc_name = '%s+%s' % (page_conf['name'], packet.key['target']['name'])
                        if page_conf['name'] not in ctx.procs:
                            page_proc = OlivOS.webviewUIAPI.page(
                                Proc_name=proc_name,
                                scan_interval=page_conf['interval'],
                                dead_interval=page_conf['dead_interval'],
                                rx_queue=None,
                                tx_queue=None,
                                control_queue=ctx.queue(page_conf['control_queue']),
                                logger_proc=ctx.procs[page_conf['logger_proc']],
                                title=packet.key['data']['title'],
                                url=packet.key['data']['url'],
                            )
                            ctx.register_component(proc_name, page_proc, proc_type=page_conf['type'])
                        if proc_name not in ctx.proc_handles:
                            ctx.start_registered_component(
                                proc_name, model_conf=page_conf,
                                mode=ctx.resolve_proc_mode(page_conf))
    return ControlResult.HANDLED


def handle_open_tx_turing_page(ctx, packet):
    if not getattr(ctx, 'flag_no_gui', False) and platform.system() == 'Windows':
        if (
            type(packet.key) is dict
            and 'target' in packet.key
            and type(packet.key['target']) is dict
            and 'data' in packet.key
            and type(packet.key['data']) is dict
            and 'action' in packet.key['target']
            and 'name' in packet.key['target']
            and 'title' in packet.key['data']
            and 'url' in packet.key['data']
        ):
            if 'init' == packet.key['target']['action']:
                for model_name in ctx.models:
                    page_conf = ctx.models[model_name]
                    if 'tx_turingTest_webview_page' == page_conf['type']:
                        proc_name = '%s+%s' % (page_conf['name'], packet.key['target']['name'])
                        if page_conf['name'] not in ctx.procs:
                            page_proc = OlivOS.libEXEModelAPI.txTuringTestPage(
                                Proc_name=proc_name,
                                scan_interval=page_conf['interval'],
                                dead_interval=page_conf['dead_interval'],
                                rx_queue=None,
                                tx_queue=None,
                                control_queue=ctx.queue(page_conf['control_queue']),
                                logger_proc=ctx.procs[page_conf['logger_proc']],
                                title=packet.key['data']['title'],
                                url=packet.key['data']['url'],
                            )
                            ctx.register_component(proc_name, page_proc, proc_type=page_conf['type'])
                        if proc_name not in ctx.proc_handles:
                            ctx.start_registered_component(
                                proc_name, model_conf=page_conf,
                                mode=ctx.resolve_proc_mode(page_conf))
    return ControlResult.HANDLED


def handle_webui_accounts(ctx, packet):
    if isinstance(packet.key, dict):
        web_proc = ctx.procs.get(packet.key.get('name'))
        if web_proc is not None and web_proc.Proc_type == 'webUI':
            web_proc.commit_accounts(packet.key.get('request_id'), ctx.models)
    return ControlResult.HANDLED


def handle_init_type(ctx, packet):
    boot = _boot()
    for model_name in ctx.models:
        model_conf = ctx.models[model_name]
        if model_conf['type'] == packet.key:
            ctx.control.control_queue.put(
                ctx.control.packet('init', model_conf['name']), block=False)
            boot.logG(1, OlivOS.L10NAPI.t('OlivOS model [{0}] type init', model_name, prefix=modelName))
    return ControlResult.HANDLED


def handle_stop(ctx, packet):
    boot = _boot()
    action = packet.action
    if action.startswith('stop_type'):
        names = [name for name, proc in ctx.procs.items() if proc.Proc_type == packet.key]
    else:
        names = [packet.key]
    for name in names:
        proc = ctx.procs.get(name)
        if getattr(proc, 'Proc_type', None) == 'plugin' and not action.endswith('_force'):
            boot.request_plugin_lifecycle(proc, 'plugin_stop')
        else:
            ctx.stop_component(name)
            boot.logG(1, OlivOS.L10NAPI.t('OlivOS model [{0}] will stop', name))
            if (getattr(proc, 'Proc_type', None) == 'plugin'
                    and ctx.schedule_status_packet is not None
                    and ctx.schedule_status_packet.key['schedule_source']['name'] == name):
                ctx.schedule_status_packet = None
                boot._send_schedule_status(ctx.procs)
    return ControlResult.HANDLED


def handle_exit_total(ctx, packet):
    boot = _boot()
    if boot.bootLifecycleAPI.booter.runtime_info().get('managed'):
        boot.bootLifecycleAPI.request(ctx, 'stop')
    else:
        boot.killMain()
    return ControlResult.HANDLED


def start_update_check(ctx, request):
    queue = ctx.control.control_queue
    if (ctx.update_preparing or ctx.instance_lifecycle is not None
            or ctx.component_state('OlivOS_update_check') == 'running'):
        OlivOS.updateAPI.publish_result(queue, 'update_check_result', request, 'busy')
        return False
    try:
        ctx.start_auxiliary_task('OlivOS_update_check', OlivOS.updateAPI.check_update, args=(request, queue))
    except RuntimeError:
        OlivOS.updateAPI.publish_result(queue, 'update_check_result', request, 'error')
        return False
    return True


def start_update_install(ctx, request):
    queue = ctx.control.control_queue
    if (ctx.update_preparing or ctx.instance_lifecycle is not None
            or ctx.component_state('OlivOS_update_check') == 'running'):
        OlivOS.updateAPI.publish_result(queue, 'update_install_result', request, 'busy')
        return
    lifecycle = _boot().bootLifecycleAPI
    started_at = request.get('started_at')
    cancelled = threading.Event()
    ctx.update_preparing = request, cancelled
    lifecycle.publish(ctx, 'update', 'preparing', started_at, request_id=request.get('request_id'))
    try:
        ctx.start_auxiliary_task('OlivOS_update_install', OlivOS.updateAPI.prepare_install,
                                 args=(request, queue, cancelled))
    except RuntimeError:
        ctx.update_preparing = None
        lifecycle.publish(ctx, 'update', 'cancelled', started_at, 'update_worker_unavailable',
                          request_id=request.get('request_id'), install_status='error')
        OlivOS.updateAPI.publish_result(queue, 'update_install_result', request, 'error')


def _cancel_update(ctx, key):
    if (not isinstance(key, dict) or not isinstance(key.get('request_id'), str) or not key['request_id']
            or type(key.get('started_at')) not in (int, float)):
        return
    preparing = getattr(ctx, 'update_preparing', None)
    active = preparing[0] if preparing else ctx.instance_lifecycle
    if (not active or key['request_id'] != active.get('request_id')
            or key['started_at'] != active.get('started_at')):
        return
    lifecycle = _boot().bootLifecycleAPI
    if preparing:
        cancelled = preparing[1]
        if cancelled is not None and not cancelled.is_set():
            cancelled.set()
            lifecycle.publish(ctx, 'update', 'cancelling', key['started_at'], request_id=key['request_id'])
    elif active['operation'] == 'update' and active['phase'] == 'saving':
        lifecycle.cancel(ctx, 'user_cancelled')


def finish_update_preparation(ctx, result):
    request, status = result['request'], result['status']
    pending = ctx.update_preparing
    if pending is None or pending[0] != request:
        return
    ctx.update_preparing = None
    lifecycle = _boot().bootLifecycleAPI
    started_at = request.get('started_at')
    cancelled = pending[1]
    if cancelled is None or cancelled.is_set():
        if status == 'prepared':
            OlivOS.updateAPI.cancel_prepared_update()
        if cancelled is not None:
            lifecycle.publish(ctx, 'update', 'cancelled', started_at, 'user_cancelled',
                              request_id=request.get('request_id'))
        return
    details = {}
    if status == 'prepared':
        if lifecycle.request(ctx, 'update', started_at, request_id=request.get('request_id')):
            status = 'installing'
            details = {'install_tag': result['install_tag'],
                       'save_timeout': lifecycle.save_budget(ctx.config, ctx.procs.values()),
                       'recovery_timeout': lifecycle.booter.update_recovery_timeout()}
        else:
            OlivOS.updateAPI.cancel_prepared_update()
            status = 'busy'
    elif ctx.instance_lifecycle is None:
        lifecycle.publish(ctx, 'update', 'cancelled', started_at, 'update_not_prepared',
                          request_id=request.get('request_id'), install_status=status)
    OlivOS.updateAPI.publish_result(ctx.control.control_queue, 'update_install_result', request, status, **details)


def dispatch(ctx, packet):
    action = packet.action
    if action in ('restart_do', 'plugin_lifecycle_complete'):
        return handle_restart_do(ctx, packet)
    if action == 'plugin_lifecycle_failed':
        _boot().bootLifecycleAPI.failed(ctx, packet.key)
        return ControlResult.HANDLED
    if action == 'plugin_lifecycle_rejected':
        return handle_plugin_lifecycle_rejected(ctx, packet)
    if action == 'restart_total':
        started_at = packet.key.get('started_at') if isinstance(packet.key, dict) else None
        lifecycle = _boot().bootLifecycleAPI
        if getattr(ctx, 'update_preparing', False) or ctx.instance_lifecycle is not None:
            lifecycle.publish(ctx, 'restart', 'cancelled', started_at, 'instance_busy')
        else:
            lifecycle.request(ctx, 'restart', started_at)
        return ControlResult.HANDLED
    if action == 'plugin_ready':
        request = packet.key
        proc = ctx.procs.get(request.get('name'))
        if (getattr(proc, 'Proc_type', None) == 'plugin'
                and proc.schedule_generation == request.get('generation')):
            ctx.initial_plugins_ready[request['name']] = request['generation']
        return ControlResult.HANDLED
    if action == 'update_cancel':
        _cancel_update(ctx, packet.key)
        return ControlResult.HANDLED
    if action in ('update_check', 'update_channel', 'update_install', 'update_prepare_done'):
        if action == 'update_prepare_done':
            finish_update_preparation(ctx, packet.key)
        elif action == 'update_install':
            start_update_install(ctx, packet.key)
        else:
            start_update_check(ctx, packet.key)
        return ControlResult.HANDLED
    if action == 'restart_send':
        return handle_restart_send(ctx, packet)
    if action == 'send':
        return handle_send(ctx, packet)
    if action == 'init_type_open_webview_page':
        return handle_open_webview_page(ctx, packet)
    if action == 'init_type_open_tx_turingTest_webview_page':
        return handle_open_tx_turing_page(ctx, packet)
    if action == 'call_system_event':
        if (type(packet.key) is dict and 'action' in packet.key
                and type(packet.key['action']) is list):
            from . import bootEventAPI
            bootEventAPI.emit_init_event(ctx, packet.key['action'])
        return ControlResult.HANDLED
    if action == 'call_system_stop_type_event':
        if (type(packet.key) is dict and 'action' in packet.key
                and type(packet.key['action']) is list):
            from . import bootEventAPI
            bootEventAPI.emit_stop_type_event(ctx, packet.key['action'])
        return ControlResult.HANDLED
    if action == 'webui_accounts':
        return handle_webui_accounts(ctx, packet)
    if action == 'call_account_update':
        if (type(packet.key) is dict and 'data' in packet.key
                and type(packet.key['data']) is dict):
            from . import bootEventAPI
            bootEventAPI.apply_account_update(ctx, packet.key['data'])
        return ControlResult.HANDLED
    if action == 'init_type':
        return handle_init_type(ctx, packet)
    if action in ('stop_type', 'stop', 'stop_type_force', 'stop_force'):
        return handle_stop(ctx, packet)
    if action == 'exit_total':
        return handle_exit_total(ctx, packet)
    return ControlResult.UNHANDLED
