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
import threading
import time
import json
import multiprocessing
import platform
import psutil
import atexit
import importlib
import traceback
import copy

import OlivOS

modelName = 'bootAPI'

gMonitorReg = {}
gLoggerProc = None


def releaseDir(dir_path):
    if not os.path.exists(dir_path):
        os.makedirs(dir_path)


def ensure_statistics_model(basic_conf):
    # 旧版 basic.json 没有统计组件；运行时补全，并确保它在任意 WebUI 模型之前启动。
    if not isinstance(basic_conf, dict):
        return basic_conf
    models = basic_conf.get('models')
    if not isinstance(models, dict):
        return basic_conf
    model_name = 'OlivOS_statistics'
    if model_name not in models:
        model = copy.deepcopy(OlivOS.bootDataAPI.default_Conf['models'][model_name])
        if model.get('logger_proc') not in models:
            logger_names = [
                name for name, item in models.items()
                if isinstance(item, dict) and item.get('type') == 'logger'
            ]
            model['logger_proc'] = logger_names[0] if logger_names else None
        models[model_name] = model
    system = basic_conf.get('system')
    if not isinstance(system, dict):
        return basic_conf
    init_list = system.get('init')
    if not isinstance(init_list, list) or model_name in init_list:
        return basic_conf
    webui_indexes = [
        index for index, name in enumerate(init_list)
        if isinstance(models.get(name), dict) and models[name].get('type') == 'webUI'
    ]
    if webui_indexes:
        init_list.insert(webui_indexes[0], model_name)
    else:
        init_list.append(model_name)
    return basic_conf


def resolve_noblock(noblock=None, argv=None):
    '''显式参数优先；None 时回退旧行为（扫描 argv 中的 --noblock）。'''
    if noblock is not None:
        return bool(noblock)
    if argv is None:
        argv = sys.argv[1:]
    return '--noblock' in argv


class Entity(object):
    def __init__(self, basic_conf=None, patch_conf=None, *, noblock=None):
        self.Config = {
            'basic_conf_path': './conf/basic.json',
            'patch_conf_path': './conf/config.json'
        }
        if basic_conf is not None:
            self.Config['basic_conf_path'] = basic_conf
        if patch_conf is not None:
            self.Config['patch_conf_path'] = patch_conf
        self.noblock = noblock

    def start(self):
        global gLoggerProc
        # 兼容Win平台多进程，避免形成fork-bomb
        multiprocessing.freeze_support()
        atexit.register(killMain)
        sys.setrecursionlimit(100000)
        basic_conf_path = self.Config['basic_conf_path']
        patch_conf_path = self.Config['patch_conf_path']
        basic_conf = None
        patch_conf = None
        basic_conf_models = None
        Proc_dict = {}
        Proc_Proc_dict = {}
        Proc_logger_name = []
        account_bot_info_dict = {}
        plugin_bot_info_dict = {}
        logger_proc = None
        schedule_status_packet = None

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

        preLoadPrint(f"init config from [{basic_conf_path}] ... ")
        try:
            with open(basic_conf_path, 'r', encoding='utf-8') as basic_conf_f:
                basic_conf = json.loads(basic_conf_f.read())
        except Exception:
            preLoadPrint(f"init config from [{basic_conf_path}] ... not hit")
            releaseDir('./conf')
            basic_conf = OlivOS.bootDataAPI.default_Conf
            preLoadPrint('init config from default ... done')
        else:
            preLoadPrint(f"init config from [{basic_conf_path}] ... done")

        preLoadPrint(f"patch config from [{patch_conf_path}] ... ")
        try:
            with open(patch_conf_path, 'r', encoding='utf-8') as patch_conf_f:
                patch_conf = json.loads(patch_conf_f.read())
        except Exception:
            preLoadPrint(f"patch config from [{patch_conf_path}] ... not hit")
            # 确保 patch_conf_path 的父目录存在，支持自定义嵌套路径
            patch_conf_dir = os.path.dirname(patch_conf_path)
            if patch_conf_dir:
                releaseDir(patch_conf_dir)
            # 若 config.json 不存在，自动释放最小模板供用户参照编辑
            if not os.path.exists(patch_conf_path):
                try:
                    default_patch_conf = {
                        "system": {
                            "name": "OlivOS"
                        }
                    }
                    with open(patch_conf_path, 'w', encoding='utf-8') as patch_conf_f:
                        json.dump(default_patch_conf, patch_conf_f, indent=4, ensure_ascii=False)
                    preLoadPrint(f'release default [{patch_conf_path}] ... done')
                except Exception:
                    preLoadPrint(f'release default [{patch_conf_path}] ... failed')
            preLoadPrint('patch config from default ... done')
        else:
            basic_conf = get_patch_config(basic_conf, patch_conf)
            preLoadPrint(f"patch config from [{patch_conf_path}] ... done")

        preLoadPrint('init models from config ... ')
        if basic_conf is not None:
            ensure_statistics_model(basic_conf)
            basic_conf_models = basic_conf['models']
            preLoadPrint('init models from config ... done')
        else:
            preLoadPrint('init models from config ... failed')
            raise ValueError('基础配置为空，无法初始化组件，请检查 conf/basic.json')

        preLoadPrint('generate queue from config ... ')
        multiprocessing_dict = {}
        for queue_name_this in basic_conf['queue']:
            preLoadPrint('generate [%s] queue ...' % queue_name_this)
            multiprocessing_dict[queue_name_this] = multiprocessing.Queue()
            preLoadPrint('generate [%s] queue ... done' % queue_name_this)
        preLoadPrint('generate queue from config ... all done')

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
        preLoadPrint('get init args ... done')

        preLoadPrint('basic init done!')
        setSplashClose()
        webui_only = basic_conf['system'].get('proc_mode') == 'webUI'

        while True:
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
                    tmp_proc_mode_raw = 'auto'
                    tmp_proc_mode = 'threading'
                    if 'proc_mode' in basic_conf['system']:
                        tmp_proc_mode_raw = basic_conf['system']['proc_mode']
                    if 'proc_mode' in basic_conf_models_this:
                        # 取组件自己声明的 proc_mode；此处曾误取 basic_conf['system']，
                        # 导致模型级配置被静默忽略，所有组件都退回系统默认值。
                        tmp_proc_mode_raw = basic_conf_models_this['proc_mode']
                    tmp_proc_mode = tmp_proc_mode_raw
                    if tmp_proc_mode_raw == 'webUI':
                        tmp_proc_mode = 'threading'
                    if 'auto' == tmp_proc_mode_raw:
                        tmp_proc_mode = 'threading'
                    if basic_conf_models_this['enable']:
                        logG(1, OlivOS.L10NAPI.getTrans(
                            'OlivOS model [{0}] will init',
                            [basic_conf_models_this['name']],
                            modelName
                        ))
                        if basic_conf_models_this['type'] == 'sleep':
                            time.sleep(10)
                        elif basic_conf_models_this['type'] == 'update_check':
                            threading.Thread(
                                target=OlivOS.updateAPI.OlivOSUpdateGet,
                                kwargs={
                                    'logger_proc': Proc_dict[basic_conf_models_this['logger_proc']],
                                    'flagChackOnly': True,
                                    'control_queue': main_control.control_queue
                                }
                            ).start()
                        elif basic_conf_models_this['type'] == 'logger':
                            Proc_dict[
                                basic_conf_models_this['name']
                            ] = OlivOS.diagnoseAPI.logger(
                                Proc_name=basic_conf_models_this['name'],
                                scan_interval=basic_conf_models_this['interval'],
                                dead_interval=basic_conf_models_this['dead_interval'],
                                logger_queue=multiprocessing_dict[basic_conf_models_this['rx_queue']],
                                logger_mode=basic_conf_models_this['mode'],
                                logger_vis_level=basic_conf_models_this['fliter'],
                                control_queue=multiprocessing_dict[basic_conf_models_this['control_queue']]
                            )
                            Proc_Proc_dict[
                                basic_conf_models_this['name']
                            ] = Proc_dict[
                                basic_conf_models_this['name']
                            ].start_unity(
                                tmp_proc_mode
                            )
                            for this_bot_info in plugin_bot_info_dict:
                                plugin_bot_info_dict[
                                    this_bot_info
                                ].debug_logger = Proc_dict[
                                    basic_conf_models_this['name']
                                ]
                            gLoggerProc = Proc_dict[basic_conf_models_this['name']]
                        elif basic_conf_models_this['type'] == 'plugin':
                            if basic_conf_models_this['name'] in Proc_dict:
                                continue
                            proc_plugin_func_dict = {}
                            tmp_tx_queue_list = []
                            for tmp_tx_queue_list_this in basic_conf_models_this['tx_queue']:
                                tmp_tx_queue_list.append(multiprocessing_dict[tmp_tx_queue_list_this])
                            Proc_dict[basic_conf_models_this['name']] = OlivOS.pluginAPI.shallow(
                                Proc_name=basic_conf_models_this['name'],
                                scan_interval=basic_conf_models_this['interval'],
                                dead_interval=basic_conf_models_this['dead_interval'],
                                rx_queue=multiprocessing_dict[basic_conf_models_this['rx_queue']],
                                tx_queue=tmp_tx_queue_list,
                                control_queue=multiprocessing_dict[basic_conf_models_this['control_queue']],
                                logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                debug_mode=basic_conf_models_this['debug'],
                                plugin_func_dict=proc_plugin_func_dict,
                                bot_info_dict=plugin_bot_info_dict,
                                treading_mode=basic_conf_models_this['treading_mode'],
                                restart_gate=basic_conf_models_this['restart_gate'],
                                enable_auto_restart=basic_conf_models_this['enable_auto_restart'],
                                restart_at=basic_conf_models_this.get('restart_at', []),
                                restart_interval_minutes=basic_conf_models_this.get('restart_interval_minutes', 0),
                                enable_gui=not webui_only
                            )
                            if True or 'auto' == tmp_proc_mode_raw:
                                tmp_proc_mode = 'processing'
                            Proc_Proc_dict[basic_conf_models_this['name']] = Proc_dict[
                                basic_conf_models_this['name']].start_unity(tmp_proc_mode)
                        elif basic_conf_models_this['type'] == 'terminal_link':
                            flag_need_enable = False
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'terminal_link':
                                    flag_need_enable = True
                            if not flag_need_enable:
                                continue
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'terminal_link':
                                    tmp_Proc_name = basic_conf_models_this['name'] + '=' + bot_info_key
                                    tmp_queue_name = basic_conf_models_this['rx_queue'] + '=' + bot_info_key
                                    multiprocessing_dict[tmp_queue_name] = multiprocessing.Queue()
                                    tmp_Proc_name = basic_conf_models_this['name'] + '=' + bot_info_key
                                    Proc_dict[tmp_Proc_name] = OlivOS.virtualTerminalLinkServerAPI.server(
                                        Proc_name=tmp_Proc_name,
                                        scan_interval=basic_conf_models_this['interval'],
                                        dead_interval=basic_conf_models_this['dead_interval'],
                                        rx_queue=multiprocessing_dict[tmp_queue_name],
                                        tx_queue=multiprocessing_dict[basic_conf_models_this['tx_queue']],
                                        control_queue=multiprocessing_dict[basic_conf_models_this['control_queue']],
                                        logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                        bot_info_dict=plugin_bot_info_dict[bot_info_key],
                                        debug_mode=False
                                    )
                                    Proc_Proc_dict[tmp_Proc_name] = Proc_dict[tmp_Proc_name].start_unity(
                                        tmp_proc_mode)
                        elif basic_conf_models_this['type'] == 'post':
                            flag_need_enable = False
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'onebot':
                                    if plugin_bot_info_dict[
                                        bot_info_key
                                    ].platform['model'] in OlivOS.flaskServerAPI.gCheckList:
                                        if plugin_bot_info_dict[bot_info_key].post_info.type == 'post':
                                            flag_need_enable = True
                            if basic_conf_models_this['name'] in Proc_dict:
                                stop_component(basic_conf_models_this['name'], Proc_dict, Proc_Proc_dict)
                            if not flag_need_enable:
                                continue
                            Proc_dict[basic_conf_models_this['name']] = OlivOS.flaskServerAPI.server(
                                Proc_name=basic_conf_models_this['name'],
                                scan_interval=basic_conf_models_this['interval'],
                                dead_interval=basic_conf_models_this['dead_interval'],
                                Flask_namespace=__name__,
                                Flask_server_methods=['GET', 'POST'],
                                Flask_host=basic_conf_models_this['server']['host'],
                                Flask_port=basic_conf_models_this['server']['port'],
                                tx_queue=multiprocessing_dict[basic_conf_models_this['tx_queue']],
                                debug_mode=basic_conf_models_this['debug'],
                                logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                bot_info_dict=plugin_bot_info_dict,
                            )
                            Proc_Proc_dict[basic_conf_models_this['name']] = Proc_dict[
                                basic_conf_models_this['name']].start_unity(tmp_proc_mode)
                        elif basic_conf_models_this['type'] == 'onebotV11_host':
                            enbale_bot_info_keys = []
                            for bot_info_key in plugin_bot_info_dict:
                                if (
                                    plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'onebot'
                                    and plugin_bot_info_dict[
                                        bot_info_key
                                    ].platform['model'] in OlivOS.onebotV11HostServerAPI.gCheckList
                                    and plugin_bot_info_dict[bot_info_key].post_info.type == 'websocket_host'
                                ):
                                    enbale_bot_info_keys.append(bot_info_key)

                            if not enbale_bot_info_keys:
                                continue
                            for bot_info_key in enbale_bot_info_keys:
                                tmp_Proc_name = basic_conf_models_this['name'] + '=' + bot_info_key
                                tmp_queue_name = basic_conf_models_this['rx_queue'] + '=' + bot_info_key
                                multiprocessing_dict[tmp_queue_name] = multiprocessing.Queue()
                                Proc_dict[tmp_Proc_name] = OlivOS.onebotV11HostServerAPI.server(
                                    Proc_name=tmp_Proc_name,
                                    scan_interval=basic_conf_models_this['interval'],
                                    dead_interval=basic_conf_models_this['dead_interval'],
                                    rx_queue=multiprocessing_dict[tmp_queue_name],
                                    tx_queue=multiprocessing_dict[basic_conf_models_this['tx_queue']],
                                    logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                    bot_info_dict=plugin_bot_info_dict[bot_info_key],
                                    debug_mode=False
                                )
                                Proc_Proc_dict[tmp_Proc_name] = Proc_dict[tmp_Proc_name].start_unity(
                                    tmp_proc_mode
                                )
                        elif basic_conf_models_this['type'] == 'onebotV11_link':
                            enbale_bot_info_keys = []
                            for bot_info_key in plugin_bot_info_dict:
                                if (
                                    plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'onebot'
                                    and plugin_bot_info_dict[
                                        bot_info_key
                                    ].platform['model'] in OlivOS.onebotV11LinkServerAPI.gCheckList
                                    and plugin_bot_info_dict[bot_info_key].post_info.type == 'websocket'
                                ):
                                    enbale_bot_info_keys.append(bot_info_key)

                            if not enbale_bot_info_keys:
                                continue
                            for bot_info_key in enbale_bot_info_keys:
                                tmp_Proc_name = basic_conf_models_this['name'] + '=' + bot_info_key
                                tmp_queue_name = basic_conf_models_this['rx_queue'] + '=' + bot_info_key
                                multiprocessing_dict[tmp_queue_name] = multiprocessing.Queue()
                                Proc_dict[tmp_Proc_name] = OlivOS.onebotV11LinkServerAPI.server(
                                    Proc_name=tmp_Proc_name,
                                    scan_interval=basic_conf_models_this['interval'],
                                    dead_interval=basic_conf_models_this['dead_interval'],
                                    rx_queue=multiprocessing_dict[tmp_queue_name],
                                    tx_queue=multiprocessing_dict[basic_conf_models_this['tx_queue']],
                                    logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                    bot_info=plugin_bot_info_dict[bot_info_key],
                                    debug_mode=False
                                )
                                Proc_Proc_dict[tmp_Proc_name] = Proc_dict[tmp_Proc_name].start_unity(
                                    tmp_proc_mode
                                )
                        elif basic_conf_models_this['type'] == 'onebotV12_link':
                            flag_need_enable = False
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'onebot':
                                    if plugin_bot_info_dict[
                                        bot_info_key
                                    ].platform['model'] in OlivOS.onebotV12LinkServerAPI.gCheckList:
                                        flag_need_enable = True
                            if not flag_need_enable:
                                continue
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'onebot':
                                    if plugin_bot_info_dict[
                                        bot_info_key
                                    ].platform['model'] in OlivOS.onebotV12LinkServerAPI.gCheckList:
                                        tmp_Proc_name = basic_conf_models_this['name'] + '=' + bot_info_key
                                        tmp_queue_name = basic_conf_models_this['rx_queue'] + '=' + bot_info_key
                                        multiprocessing_dict[tmp_queue_name] = multiprocessing.Queue()
                                        Proc_dict[tmp_Proc_name] = OlivOS.onebotV12LinkServerAPI.server(
                                            Proc_name=tmp_Proc_name,
                                            scan_interval=basic_conf_models_this['interval'],
                                            dead_interval=basic_conf_models_this['dead_interval'],
                                            rx_queue=multiprocessing_dict[tmp_queue_name],
                                            tx_queue=multiprocessing_dict[basic_conf_models_this['tx_queue']],
                                            logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                            bot_info_dict=plugin_bot_info_dict[bot_info_key],
                                            debug_mode=False
                                        )
                                        Proc_Proc_dict[tmp_Proc_name] = Proc_dict[tmp_Proc_name].start_unity(
                                            tmp_proc_mode
                                        )
                        elif basic_conf_models_this['type'] == 'milky_auto':
                            enbale_bot_info_keys = []
                            for bot_info_key in plugin_bot_info_dict:
                                if (
                                    plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'onebot'
                                    and plugin_bot_info_dict[
                                        bot_info_key
                                    ].platform['model'] in OlivOS.milkyAutoServerAPI.gCheckList
                                    and plugin_bot_info_dict[bot_info_key].post_info.type == 'auto'
                                ):
                                    enbale_bot_info_keys.append(bot_info_key)

                            if not enbale_bot_info_keys:
                                continue
                            for bot_info_key in enbale_bot_info_keys:
                                tmp_Proc_name = basic_conf_models_this['name'] + '=' + bot_info_key
                                tmp_queue_name = basic_conf_models_this['rx_queue'] + '=' + bot_info_key
                                multiprocessing_dict[tmp_queue_name] = multiprocessing.Queue()
                                Proc_dict[tmp_Proc_name] = OlivOS.milkyAutoServerAPI.server(
                                    Proc_name=tmp_Proc_name,
                                    scan_interval=basic_conf_models_this['interval'],
                                    dead_interval=basic_conf_models_this['dead_interval'],
                                    rx_queue=multiprocessing_dict[tmp_queue_name],
                                    tx_queue=multiprocessing_dict[basic_conf_models_this['tx_queue']],
                                    logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                    bot_info=plugin_bot_info_dict[bot_info_key],
                                    debug_mode=False
                                )
                                Proc_Proc_dict[tmp_Proc_name] = Proc_dict[tmp_Proc_name].start_unity(
                                    tmp_proc_mode
                                )
                        elif basic_conf_models_this['type'] == 'qqRed_link':
                            flag_need_enable = False
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'onebot':
                                    if plugin_bot_info_dict[
                                        bot_info_key
                                    ].platform['model'] in OlivOS.qqRedLinkServerAPI.gCheckList:
                                        flag_need_enable = True
                            if not flag_need_enable:
                                continue
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'onebot':
                                    if plugin_bot_info_dict[
                                        bot_info_key
                                    ].platform['model'] in OlivOS.qqRedLinkServerAPI.gCheckList:
                                        tmp_Proc_name = basic_conf_models_this['name'] + '=' + bot_info_key
                                        tmp_queue_name = basic_conf_models_this['rx_queue'] + '=' + bot_info_key
                                        multiprocessing_dict[tmp_queue_name] = multiprocessing.Queue()
                                        Proc_dict[tmp_Proc_name] = OlivOS.qqRedLinkServerAPI.server(
                                            Proc_name=tmp_Proc_name,
                                            scan_interval=basic_conf_models_this['interval'],
                                            dead_interval=basic_conf_models_this['dead_interval'],
                                            rx_queue=multiprocessing_dict[tmp_queue_name],
                                            tx_queue=multiprocessing_dict[basic_conf_models_this['tx_queue']],
                                            logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                            bot_info_dict=plugin_bot_info_dict[bot_info_key],
                                            debug_mode=False
                                        )
                                        Proc_Proc_dict[tmp_Proc_name] = Proc_dict[tmp_Proc_name].start_unity(
                                            tmp_proc_mode
                                        )
                        elif basic_conf_models_this['type'] == 'dingtalk_link':
                            flag_need_enable = False
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'dingtalk_link':
                                    if plugin_bot_info_dict[
                                        bot_info_key
                                    ].platform['model'] in OlivOS.dingtalkLinkServerAPI.gCheckList:
                                        flag_need_enable = True
                            if not flag_need_enable:
                                continue
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'dingtalk_link':
                                    if plugin_bot_info_dict[
                                        bot_info_key
                                    ].platform['model'] in OlivOS.dingtalkLinkServerAPI.gCheckList:
                                        tmp_Proc_name = basic_conf_models_this['name'] + '=' + bot_info_key
                                        tmp_queue_name = basic_conf_models_this['rx_queue'] + '=' + bot_info_key
                                        multiprocessing_dict[tmp_queue_name] = multiprocessing.Queue()
                                        Proc_dict[tmp_Proc_name] = OlivOS.dingtalkLinkServerAPI.server(
                                            Proc_name=tmp_Proc_name,
                                            scan_interval=basic_conf_models_this['interval'],
                                            dead_interval=basic_conf_models_this['dead_interval'],
                                            rx_queue=multiprocessing_dict[tmp_queue_name],
                                            tx_queue=multiprocessing_dict[basic_conf_models_this['tx_queue']],
                                            logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                            bot_info_dict=plugin_bot_info_dict[bot_info_key],
                                            debug_mode=False
                                        )
                                        Proc_Proc_dict[tmp_Proc_name] = Proc_dict[tmp_Proc_name].start_unity(
                                            tmp_proc_mode
                                        )
                        elif basic_conf_models_this['type'] == 'account_config':
                            account_bot_info_dict = OlivOS.accountAPI.Account.load(
                                path=basic_conf_models_this['data']['path'],
                                logger_proc=Proc_dict[basic_conf_models_this['logger_proc']]
                            )
                            plugin_bot_info_dict = OlivOS.accountAPI.Account.getEnabledAccountData(
                                account_bot_info_dict
                            )
                        elif basic_conf_models_this['type'] == 'account_config_safe':
                            account_bot_info_dict = OlivOS.accountAPI.Account.load(
                                path=basic_conf_models_this['data']['path'],
                                logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                safe_mode=True
                            )
                            plugin_bot_info_dict = OlivOS.accountAPI.Account.getEnabledAccountData(
                                account_bot_info_dict
                            )
                        elif basic_conf_models_this['type'] == 'account_fix':
                            account_bot_info_dict = OlivOS.fanbookPollServerAPI.accountFix(
                                bot_info_dict=account_bot_info_dict,
                                logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                            )
                            account_bot_info_dict = OlivOS.kaiheilaLinkServerAPI.accountFix(
                                bot_info_dict=account_bot_info_dict,
                                logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                            )
                            account_bot_info_dict = OlivOS.discordLinkServerAPI.accountFix(
                                bot_info_dict=account_bot_info_dict,
                                logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                            )
                            if platform.system() == 'Windows':
                                OlivOS.libEXEModelAPI.accountFix(
                                    bot_info_dict=account_bot_info_dict,
                                    logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                )
                            account_bot_info_dict = OlivOS.accountAPI.accountFix(
                                basic_conf_models=basic_conf_models,
                                bot_info_dict=account_bot_info_dict,
                                logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                active_procs=Proc_dict,
                            )
                            plugin_bot_info_dict = OlivOS.accountAPI.Account.getEnabledAccountData(
                                account_bot_info_dict
                            )
                        elif basic_conf_models_this['type'] == 'qqGuild_link':
                            flag_need_enable = False
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'qqGuild_link':
                                    flag_need_enable = True
                            if not flag_need_enable:
                                continue
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'qqGuild_link':
                                    tmp_Proc_name = basic_conf_models_this['name'] + '=' + bot_info_key
                                    Proc_dict[tmp_Proc_name] = OlivOS.qqGuildLinkServerAPI.server(
                                        Proc_name=tmp_Proc_name,
                                        scan_interval=basic_conf_models_this['interval'],
                                        dead_interval=basic_conf_models_this['dead_interval'],
                                        rx_queue=None,
                                        tx_queue=multiprocessing_dict[basic_conf_models_this['tx_queue']],
                                        logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                        bot_info_dict=plugin_bot_info_dict[bot_info_key],
                                        debug_mode=False
                                    )
                                    Proc_Proc_dict[tmp_Proc_name] = Proc_dict[tmp_Proc_name].start_unity(
                                        tmp_proc_mode)
                        elif basic_conf_models_this['type'] == 'qqGuildv2_link':
                            flag_need_enable = False
                            for bot_info_key in plugin_bot_info_dict:
                                if (
                                    plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'qqGuildv2_link'
                                    and not OlivOS.qqGuildv2SDK.is_qqGuildv2_webhook_account(
                                        plugin_bot_info_dict[bot_info_key]
                                    )
                                ):
                                    flag_need_enable = True
                            if not flag_need_enable:
                                continue
                            for bot_info_key in plugin_bot_info_dict:
                                if (
                                    plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'qqGuildv2_link'
                                    and not OlivOS.qqGuildv2SDK.is_qqGuildv2_webhook_account(
                                        plugin_bot_info_dict[bot_info_key]
                                    )
                                ):
                                    tmp_Proc_name = basic_conf_models_this['name'] + '=' + bot_info_key
                                    Proc_dict[tmp_Proc_name] = OlivOS.qqGuildv2LinkServerAPI.server(
                                        Proc_name=tmp_Proc_name,
                                        scan_interval=basic_conf_models_this['interval'],
                                        dead_interval=basic_conf_models_this['dead_interval'],
                                        rx_queue=None,
                                        tx_queue=multiprocessing_dict[basic_conf_models_this['tx_queue']],
                                        logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                        bot_info_dict=plugin_bot_info_dict[bot_info_key],
                                        debug_mode=False
                                    )
                                    Proc_Proc_dict[tmp_Proc_name] = Proc_dict[tmp_Proc_name].start_unity(
                                        tmp_proc_mode)
                        elif basic_conf_models_this['type'] == 'qqGuildv2_webhook':
                            webhook_bot_info_dict = {}
                            for bot_info_key in plugin_bot_info_dict:
                                if OlivOS.qqGuildv2SDK.is_qqGuildv2_webhook_account(
                                    plugin_bot_info_dict[bot_info_key]
                                ):
                                    webhook_bot_info_dict[bot_info_key] = plugin_bot_info_dict[bot_info_key]
                            if len(webhook_bot_info_dict) == 0:
                                continue
                            tmp_server = basic_conf_models_this['server']
                            tmp_ssl_cert = None
                            tmp_ssl_key = None
                            tmp_ssl_dir = None
                            if 'cert' in tmp_server:
                                tmp_ssl_cert = tmp_server['cert']
                            if 'key' in tmp_server:
                                tmp_ssl_key = tmp_server['key']
                            if 'certdir' in tmp_server:
                                tmp_ssl_dir = tmp_server['certdir']
                            Proc_dict[basic_conf_models_this['name']] = OlivOS.qqGuildv2WebhookServerAPI.server(
                                Proc_name=basic_conf_models_this['name'],
                                scan_interval=basic_conf_models_this['interval'],
                                dead_interval=basic_conf_models_this['dead_interval'],
                                Flask_namespace='OlivOS_qqGuildv2_webhook',
                                Flask_server_methods=['POST'],
                                Flask_host=tmp_server['host'],
                                Flask_port=tmp_server['port'],
                                Flask_server_xpath=tmp_server['xpath'],
                                Flask_ssl_cert=tmp_ssl_cert,
                                Flask_ssl_key=tmp_ssl_key,
                                Flask_ssl_dir=tmp_ssl_dir,
                                tx_queue=multiprocessing_dict[basic_conf_models_this['tx_queue']],
                                debug_mode=basic_conf_models_this['debug'],
                                logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                bot_info_dict=webhook_bot_info_dict
                            )
                            Proc_Proc_dict[basic_conf_models_this['name']] = Proc_dict[
                                basic_conf_models_this['name']].start_unity(tmp_proc_mode)
                        elif basic_conf_models_this['type'] == 'discord_link':
                            flag_need_enable = False
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'discord_link':
                                    flag_need_enable = True
                            if not flag_need_enable:
                                continue
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'discord_link':
                                    tmp_Proc_name = basic_conf_models_this['name'] + '=' + bot_info_key
                                    Proc_dict[tmp_Proc_name] = OlivOS.discordLinkServerAPI.server(
                                        Proc_name=tmp_Proc_name,
                                        scan_interval=basic_conf_models_this['interval'],
                                        dead_interval=basic_conf_models_this['dead_interval'],
                                        rx_queue=None,
                                        tx_queue=multiprocessing_dict[basic_conf_models_this['tx_queue']],
                                        logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                        bot_info_dict=plugin_bot_info_dict[bot_info_key],
                                        debug_mode=False
                                    )
                                    Proc_Proc_dict[tmp_Proc_name] = Proc_dict[tmp_Proc_name].start_unity(
                                        tmp_proc_mode)
                        elif basic_conf_models_this['type'] == 'kaiheila_link':
                            flag_need_enable = False
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'kaiheila_link':
                                    flag_need_enable = True
                            if not flag_need_enable:
                                continue
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'kaiheila_link':
                                    tmp_Proc_name = basic_conf_models_this['name'] + '=' + bot_info_key
                                    Proc_dict[tmp_Proc_name] = OlivOS.kaiheilaLinkServerAPI.server(
                                        Proc_name=tmp_Proc_name,
                                        scan_interval=basic_conf_models_this['interval'],
                                        dead_interval=basic_conf_models_this['dead_interval'],
                                        rx_queue=None,
                                        tx_queue=multiprocessing_dict[basic_conf_models_this['tx_queue']],
                                        logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                        bot_info_dict=plugin_bot_info_dict[bot_info_key],
                                        debug_mode=False
                                    )
                                    Proc_Proc_dict[tmp_Proc_name] = Proc_dict[tmp_Proc_name].start_unity(
                                        tmp_proc_mode)
                        elif basic_conf_models_this['type'] == 'xiaoheihe_link':
                            flag_need_enable = False
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'xiaoheihe_link':
                                    flag_need_enable = True
                            if not flag_need_enable:
                                continue
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'xiaoheihe_link':
                                    tmp_Proc_name = basic_conf_models_this['name'] + '=' + bot_info_key
                                    Proc_dict[tmp_Proc_name] = OlivOS.xiaoheiheLinkServerAPI.server(
                                        Proc_name=tmp_Proc_name,
                                        scan_interval=basic_conf_models_this['interval'],
                                        dead_interval=basic_conf_models_this['dead_interval'],
                                        rx_queue=None,
                                        tx_queue=multiprocessing_dict[basic_conf_models_this['tx_queue']],
                                        logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                        bot_info_dict=plugin_bot_info_dict[bot_info_key],
                                        debug_mode=False
                                    )
                                    Proc_Proc_dict[tmp_Proc_name] = Proc_dict[tmp_Proc_name].start_unity(
                                        tmp_proc_mode)
                        elif basic_conf_models_this['type'] == 'mhyVila_link':
                            flag_need_enable = False
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'mhyVila_link':
                                    flag_need_enable = True
                            if not flag_need_enable:
                                continue
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'mhyVila_link':
                                    tmp_Proc_name = basic_conf_models_this['name'] + '=' + bot_info_key
                                    Proc_dict[tmp_Proc_name] = OlivOS.mhyVilaLinkServerAPI.server(
                                        Proc_name=tmp_Proc_name,
                                        scan_interval=basic_conf_models_this['interval'],
                                        dead_interval=basic_conf_models_this['dead_interval'],
                                        rx_queue=None,
                                        tx_queue=multiprocessing_dict[basic_conf_models_this['tx_queue']],
                                        logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                        bot_info_dict=plugin_bot_info_dict[bot_info_key],
                                        debug_mode=False
                                    )
                                    Proc_Proc_dict[tmp_Proc_name] = Proc_dict[tmp_Proc_name].start_unity(
                                        tmp_proc_mode)
                        elif basic_conf_models_this['type'] == 'biliLive_link':
                            flag_need_enable = False
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'biliLive_link':
                                    flag_need_enable = True
                            if not flag_need_enable:
                                continue
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'biliLive_link':
                                    tmp_Proc_name = basic_conf_models_this['name'] + '=' + bot_info_key
                                    tmp_queue_name = basic_conf_models_this['rx_queue'] + '=' + bot_info_key
                                    multiprocessing_dict[tmp_queue_name] = multiprocessing.Queue()
                                    Proc_dict[tmp_Proc_name] = OlivOS.biliLiveLinkServerAPI.server(
                                        Proc_name=tmp_Proc_name,
                                        scan_interval=basic_conf_models_this['interval'],
                                        dead_interval=basic_conf_models_this['dead_interval'],
                                        rx_queue=multiprocessing_dict[tmp_queue_name],
                                        tx_queue=multiprocessing_dict[basic_conf_models_this['tx_queue']],
                                        control_queue=multiprocessing_dict[basic_conf_models_this['control_queue']],
                                        logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                        bot_info_dict=plugin_bot_info_dict[bot_info_key],
                                        debug_mode=False
                                    )
                                    Proc_Proc_dict[tmp_Proc_name] = Proc_dict[tmp_Proc_name].start_unity(
                                        tmp_proc_mode)
                        elif basic_conf_models_this['type'] == 'hackChat_link':
                            flag_need_enable = False
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'hackChat_link':
                                    flag_need_enable = True
                            if not flag_need_enable:
                                continue
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'hackChat_link':
                                    tmp_Proc_name = basic_conf_models_this['name'] + '=' + bot_info_key
                                    tmp_queue_name = basic_conf_models_this['rx_queue'] + '=' + bot_info_key
                                    multiprocessing_dict[tmp_queue_name] = multiprocessing.Queue()
                                    Proc_dict[tmp_Proc_name] = OlivOS.hackChatLinkServerAPI.server(
                                        Proc_name=tmp_Proc_name,
                                        scan_interval=basic_conf_models_this['interval'],
                                        dead_interval=basic_conf_models_this['dead_interval'],
                                        rx_queue=multiprocessing_dict[tmp_queue_name],
                                        tx_queue=multiprocessing_dict[basic_conf_models_this['tx_queue']],
                                        logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                        bot_info_dict=plugin_bot_info_dict[bot_info_key],
                                        debug_mode=False
                                    )
                                    Proc_Proc_dict[tmp_Proc_name] = Proc_dict[tmp_Proc_name].start_unity(tmp_proc_mode)
                        elif basic_conf_models_this['type'] == 'OPQBot_link':
                            flag_need_enable = False
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'onebot':
                                    if plugin_bot_info_dict[
                                        bot_info_key
                                    ].platform['model'] in OlivOS.OPQBotLinkServerAPI.gCheckList:
                                        flag_need_enable = True
                            if not flag_need_enable:
                                continue
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'onebot':
                                    if plugin_bot_info_dict[
                                        bot_info_key
                                    ].platform['model'] in OlivOS.OPQBotLinkServerAPI.gCheckList:
                                        tmp_Proc_name = basic_conf_models_this['name'] + '=' + bot_info_key
                                        tmp_queue_name = basic_conf_models_this['rx_queue'] + '=' + bot_info_key
                                        multiprocessing_dict[tmp_queue_name] = multiprocessing.Queue()
                                        Proc_dict[tmp_Proc_name] = OlivOS.OPQBotLinkServerAPI.server(
                                            Proc_name=tmp_Proc_name,
                                            scan_interval=basic_conf_models_this['interval'],
                                            dead_interval=basic_conf_models_this['dead_interval'],
                                            rx_queue=multiprocessing_dict[tmp_queue_name],
                                            tx_queue=multiprocessing_dict[basic_conf_models_this['tx_queue']],
                                            logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                            bot_info_dict=plugin_bot_info_dict[bot_info_key],
                                            debug_mode=False
                                        )
                                        Proc_Proc_dict[tmp_Proc_name] = Proc_dict[tmp_Proc_name].start_unity(
                                            tmp_proc_mode
                                        )
                        elif basic_conf_models_this['type'] == 'telegram_poll':
                            flag_need_enable = False
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'telegram_poll':
                                    flag_need_enable = True
                            if not flag_need_enable:
                                continue
                            Proc_dict[basic_conf_models_this['name']] = OlivOS.telegramPollServerAPI.server(
                                Proc_name=basic_conf_models_this['name'],
                                scan_interval=basic_conf_models_this['interval'],
                                dead_interval=basic_conf_models_this['dead_interval'],
                                rx_queue=None,
                                tx_queue=multiprocessing_dict[basic_conf_models_this['tx_queue']],
                                logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                bot_info_dict=plugin_bot_info_dict,
                                debug_mode=False
                            )
                            Proc_Proc_dict[basic_conf_models_this['name']] = Proc_dict[
                                basic_conf_models_this['name']].start_unity(tmp_proc_mode)
                        elif basic_conf_models_this['type'] == 'fanbook_poll':
                            flag_need_enable = False
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'fanbook_poll':
                                    flag_need_enable = True
                            if not flag_need_enable:
                                continue
                            Proc_dict[basic_conf_models_this['name']] = OlivOS.fanbookPollServerAPI.server(
                                Proc_name=basic_conf_models_this['name'],
                                scan_interval=basic_conf_models_this['interval'],
                                dead_interval=basic_conf_models_this['dead_interval'],
                                rx_queue=None,
                                tx_queue=multiprocessing_dict[basic_conf_models_this['tx_queue']],
                                logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                bot_info_dict=plugin_bot_info_dict,
                                debug_mode=False
                            )
                            Proc_Proc_dict[basic_conf_models_this['name']] = Proc_dict[
                                basic_conf_models_this['name']].start_unity(tmp_proc_mode)
                        elif basic_conf_models_this['type'] == 'dodo_link':
                            flag_need_enable = False
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'dodo_link':
                                    flag_need_enable = True
                            if not flag_need_enable:
                                continue
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'dodo_link':
                                    tmp_Proc_name = basic_conf_models_this['name'] + '=' + bot_info_key
                                    Proc_dict[tmp_Proc_name] = OlivOS.dodoLinkServerAPI.server(
                                        Proc_name=tmp_Proc_name,
                                        scan_interval=basic_conf_models_this['interval'],
                                        dead_interval=basic_conf_models_this['dead_interval'],
                                        rx_queue=None,
                                        tx_queue=multiprocessing_dict[basic_conf_models_this['tx_queue']],
                                        logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                        bot_info_dict=plugin_bot_info_dict[bot_info_key],
                                        debug_mode=False
                                    )
                                    Proc_Proc_dict[tmp_Proc_name] = Proc_dict[tmp_Proc_name].start_unity(
                                        tmp_proc_mode)
                        elif basic_conf_models_this['type'] == 'dodo_poll':
                            flag_need_enable = False
                            for bot_info_key in plugin_bot_info_dict:
                                if plugin_bot_info_dict[bot_info_key].platform['sdk'] == 'dodo_poll':
                                    flag_need_enable = True
                            if not flag_need_enable:
                                continue
                            Proc_dict[basic_conf_models_this['name']] = OlivOS.dodoPollServerAPI.server(
                                Proc_name=basic_conf_models_this['name'],
                                scan_interval=basic_conf_models_this['interval'],
                                dead_interval=basic_conf_models_this['dead_interval'],
                                rx_queue=None,
                                tx_queue=multiprocessing_dict[basic_conf_models_this['tx_queue']],
                                logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                bot_info_dict=plugin_bot_info_dict,
                                debug_mode=False
                            )
                            Proc_Proc_dict[basic_conf_models_this['name']] = Proc_dict[
                                basic_conf_models_this['name']].start_unity(tmp_proc_mode)
                        elif basic_conf_models_this['type'] == 'dodobot_ea':
                            Proc_dict[basic_conf_models_this['name']] = OlivOS.dodobotEAServerAPI.server(
                                Proc_name=basic_conf_models_this['name'],
                                scan_interval=basic_conf_models_this['interval'],
                                dead_interval=basic_conf_models_this['dead_interval'],
                                rx_queue=None,
                                tx_queue=multiprocessing_dict[basic_conf_models_this['tx_queue']],
                                logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                bot_info_dict=plugin_bot_info_dict,
                                debug_mode=False
                            )
                            Proc_Proc_dict[basic_conf_models_this['name']] = Proc_dict[
                                basic_conf_models_this['name']].start_unity(tmp_proc_mode)
                        elif basic_conf_models_this['type'] == 'dodobot_ea_tx':
                            Proc_dict[basic_conf_models_this['name']] = OlivOS.dodobotEATXAPI.server(
                                Proc_name=basic_conf_models_this['name'],
                                scan_interval=basic_conf_models_this['interval'],
                                dead_interval=basic_conf_models_this['dead_interval'],
                                rx_queue=multiprocessing_dict[basic_conf_models_this['rx_queue']],
                                tx_queue=multiprocessing_dict[basic_conf_models_this['tx_queue']],
                                logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                bot_info_dict=plugin_bot_info_dict,
                                debug_mode=False
                            )
                            Proc_Proc_dict[basic_conf_models_this['name']] = Proc_dict[
                                basic_conf_models_this['name']].start_unity(tmp_proc_mode)
                        elif basic_conf_models_this['type'] == 'multiLoginUI' and not flag_noblock and not webui_only:
                            if platform.system() == 'Windows':
                                tmp_callbackData = {'res': False}
                                HostUI_obj = OlivOS.multiLoginUIAPI.HostUI(
                                    Model_name=basic_conf_models_this['name'],
                                    Account_data=account_bot_info_dict,
                                    logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                    callbackData=tmp_callbackData
                                )
                                tmp_res = HostUI_obj.start()
                                if tmp_res is not True:
                                    killMain()
                                if HostUI_obj.UIData['flag_commit']:
                                    account_bot_info_dict = HostUI_obj.UIData['Account_data']
                                    plugin_bot_info_dict = OlivOS.accountAPI.Account.getEnabledAccountData(
                                        account_bot_info_dict
                                    )
                        elif basic_conf_models_this['type'] == 'multiLoginUI_asayc' and not webui_only:
                            if platform.system() == 'Windows':
                                main_control.control_queue.put(
                                    main_control.packet(
                                        'send',
                                        {
                                            'target': {
                                                'type': 'nativeWinUI'
                                            },
                                            'data': {
                                                'action': 'account_edit',
                                                'event': 'account_edit_on',
                                                'bot_info': account_bot_info_dict
                                            }
                                        }
                                    ),
                                    block=False
                                )
                        elif basic_conf_models_this['type'] == 'statistics':
                            model_name = basic_conf_models_this['name']
                            if model_name not in Proc_dict:
                                logger_name = basic_conf_models_this.get('logger_proc')
                                Proc_dict[model_name] = OlivOS.statisticsAPI.server(
                                    Proc_name=model_name,
                                    scan_interval=basic_conf_models_this.get('interval', 1),
                                    dead_interval=basic_conf_models_this.get('dead_interval', 1),
                                    rx_queue=None,
                                    tx_queue=None,
                                    control_queue=main_control.control_queue,
                                    logger_proc=Proc_dict.get(logger_name)
                                )
                                Proc_Proc_dict[model_name] = Proc_dict[model_name].start_unity('threading')
                        elif basic_conf_models_this['type'] == 'webUI':
                            model_name = basic_conf_models_this['name']
                            if model_name not in Proc_dict:
                                Proc_dict[model_name] = OlivOS.webUI.serverAPI.server(
                                    Proc_name=model_name,
                                    scan_interval=basic_conf_models_this['interval'],
                                    dead_interval=basic_conf_models_this['dead_interval'],
                                    rx_queue=multiprocessing_dict[basic_conf_models_this['rx_queue']],
                                    control_queue=main_control.control_queue,
                                    logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                    bot_info_dict=account_bot_info_dict,
                                    server_conf=basic_conf_models_this['server'],
                                    account_path=basic_conf_models['OlivOS_account_config']['data']['path'],
                                    runtime=Proc_dict
                                )
                                Proc_Proc_dict[model_name] = Proc_dict[model_name].start_unity('threading')
                                if schedule_status_packet is not None:
                                    Proc_dict[model_name].Proc_info.rx_queue.put(schedule_status_packet, block=False)
                        elif basic_conf_models_this['type'] == 'nativeWinUI' and not webui_only:
                            if platform.system() == 'Windows':
                                if basic_conf_models_this['name'] not in Proc_dict:
                                    Proc_dict[basic_conf_models_this['name']] = OlivOS.nativeWinUIAPI.dock(
                                        Proc_name=basic_conf_models_this['name'],
                                        scan_interval=basic_conf_models_this['interval'],
                                        dead_interval=basic_conf_models_this['dead_interval'],
                                        rx_queue=multiprocessing_dict[basic_conf_models_this['rx_queue']],
                                        tx_queue=None,
                                        control_queue=multiprocessing_dict[basic_conf_models_this['control_queue']],
                                        logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                        bot_info_dict=account_bot_info_dict
                                    )
                                # if True or 'auto' == tmp_proc_mode_raw:
                                #    tmp_proc_mode = 'processing'
                                if basic_conf_models_this['name'] not in Proc_Proc_dict:
                                    Proc_Proc_dict[basic_conf_models_this['name']] = Proc_dict[
                                        basic_conf_models_this['name']].start_unity(tmp_proc_mode)
                        elif basic_conf_models_this['type'] == 'account_config_save':
                            OlivOS.accountAPI.Account.save(
                                path=basic_conf_models_this['data']['path'],
                                Account_data=account_bot_info_dict,
                                logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                protect_existing=True
                            )
                        elif basic_conf_models_this['type'] == 'gocqhttp_lib_exe_model':
                            if platform.system() == 'Windows':
                                threading.Thread(
                                    target=OlivOS.libEXEModelAPI.startGoCqhttpLibExeModel,
                                    kwargs={
                                        'plugin_bot_info_dict': plugin_bot_info_dict,
                                        'basic_conf_models_this': basic_conf_models_this,
                                        'multiprocessing_dict': multiprocessing_dict,
                                        'Proc_dict': Proc_dict,
                                        'Proc_Proc_dict': Proc_Proc_dict,
                                        'basic_conf_models': basic_conf_models,
                                        'tmp_proc_mode': tmp_proc_mode
                                    }
                                ).start()
                        elif basic_conf_models_this['type'] == 'walleq_lib_exe_model':
                            if platform.system() == 'Windows':
                                threading.Thread(
                                    target=OlivOS.libWQEXEModelAPI.startWalleQLibExeModel,
                                    kwargs={
                                        'plugin_bot_info_dict': plugin_bot_info_dict,
                                        'basic_conf_models_this': basic_conf_models_this,
                                        'multiprocessing_dict': multiprocessing_dict,
                                        'Proc_dict': Proc_dict,
                                        'Proc_Proc_dict': Proc_Proc_dict,
                                        'basic_conf_models': basic_conf_models,
                                        'tmp_proc_mode': tmp_proc_mode
                                    }
                                ).start()
                        elif basic_conf_models_this['type'] == 'cwcb_lib_exe_model':
                            if platform.system() == 'Windows':
                                threading.Thread(
                                    target=OlivOS.libCWCBEXEModelAPI.startCWCBQLibExeModel,
                                    kwargs={
                                        'plugin_bot_info_dict': plugin_bot_info_dict,
                                        'basic_conf_models_this': basic_conf_models_this,
                                        'multiprocessing_dict': multiprocessing_dict,
                                        'Proc_dict': Proc_dict,
                                        'Proc_Proc_dict': Proc_Proc_dict,
                                        'basic_conf_models': basic_conf_models,
                                        'tmp_proc_mode': tmp_proc_mode
                                    }
                                ).start()
                        elif basic_conf_models_this['type'] == 'opqbot_lib_exe_model':
                            if platform.system() == 'Windows':
                                threading.Thread(
                                    target=OlivOS.libOPQBotEXEModelAPI.startOPQBotLibExeModel,
                                    kwargs={
                                        'plugin_bot_info_dict': plugin_bot_info_dict,
                                        'basic_conf_models_this': basic_conf_models_this,
                                        'multiprocessing_dict': multiprocessing_dict,
                                        'Proc_dict': Proc_dict,
                                        'Proc_Proc_dict': Proc_Proc_dict,
                                        'basic_conf_models': basic_conf_models,
                                        'tmp_proc_mode': tmp_proc_mode
                                    }
                                ).start()
                        elif basic_conf_models_this['type'] == 'napcat_lib_exe_model':
                            if platform.system() == 'Windows':
                                threading.Thread(
                                    target=OlivOS.libNapCatEXEModelAPI.startNapCatLibExeModel,
                                    kwargs={
                                        'plugin_bot_info_dict': plugin_bot_info_dict,
                                        'basic_conf_models_this': basic_conf_models_this,
                                        'multiprocessing_dict': multiprocessing_dict,
                                        'Proc_dict': Proc_dict,
                                        'Proc_Proc_dict': Proc_Proc_dict,
                                        'basic_conf_models': basic_conf_models,
                                        'tmp_proc_mode': tmp_proc_mode
                                    }
                                ).start()
                        elif basic_conf_models_this['type'] == 'astralqsign_lib_exe_model':
                            if platform.system() == 'Windows':
                                if not OlivOS.libAstralQsignEXEModelAPI.isBotActive(plugin_bot_info_dict):
                                    continue
                                threading.Thread(
                                    target=OlivOS.libAstralQsignEXEModelAPI.startAstralQsignLibExeModel,
                                    kwargs={
                                        'plugin_bot_info_dict': plugin_bot_info_dict,
                                        'basic_conf_models_this': basic_conf_models_this,
                                        'multiprocessing_dict': multiprocessing_dict,
                                        'Proc_dict': Proc_dict,
                                        'Proc_Proc_dict': Proc_Proc_dict,
                                        'basic_conf_models': basic_conf_models,
                                        'tmp_proc_mode': tmp_proc_mode
                                    }
                                ).start()
                        elif basic_conf_models_this['type'] == 'update_get':
                            threading.Thread(
                                target=update_get_func,
                                args=(Proc_dict, basic_conf_models_this, main_control.control_queue)
                            ).start()
                        elif basic_conf_models_this['type'] == 'update_replace':
                            exe_name = OlivOS.updateAPI.get_exe_name() if platform.system() == 'Windows' else None
                            if exe_name is None or not os.path.isfile(os.path.join('resource', exe_name)):
                                continue
                            plugin_proc = next(
                                (proc for proc in Proc_dict.values() if proc.Proc_type == 'plugin'), None)
                            if plugin_proc is not None:
                                request_plugin_lifecycle(plugin_proc, 'update_hit')
                                continue
                            OlivOS.updateAPI.OlivOSUpdateReplace(
                                logger_proc=Proc_dict[basic_conf_models_this['logger_proc']]
                            )
                elif rx_packet_data.action in ('restart_do', 'plugin_lifecycle_complete'):
                    request = rx_packet_data.key
                    if isinstance(request, dict):
                        operation = complete_plugin_lifecycle(rx_packet_data, Proc_dict, Proc_Proc_dict)
                        if operation == 'restart':
                            main_control.control_queue.put(main_control.packet('init', request['name']), block=False)
                        elif operation == 'update':
                            main_control.control_queue.put(
                                main_control.packet('init_type', 'update_replace'), block=False)
                        if (operation is not None and schedule_status_packet is not None
                                and schedule_status_packet.key['schedule_source']['name'] == request['name']):
                            schedule_status_packet = None
                            _send_schedule_status(Proc_dict)
                    elif rx_packet_data.action == 'restart_do':
                        proc_this = get_proc_for_restart(Proc_dict, request)
                        if proc_this is None or request not in Proc_Proc_dict:
                            logG(4, f'组件 [{request}] 不在运行中，已忽略重载请求')
                        elif proc_this.Proc_type == 'plugin':
                            request_plugin_lifecycle(proc_this, 'restart_do')
                        else:
                            time.sleep(proc_this.Proc_info.dead_interval)
                            stop_component(request, Proc_dict, Proc_Proc_dict)
                            main_control.control_queue.put(main_control.packet('init_type', proc_this.Proc_type),
                                                           block=False)
                elif rx_packet_data.action == 'plugin_lifecycle_rejected':
                    request = rx_packet_data.key
                    proc_this = Proc_dict.get(request['name'])
                    if request['generation'] == getattr(proc_this, 'schedule_generation', None):
                        logG(3, f'组件 [{request["name"]}] 取消 {request["operation"]}: {request["reason"]}')
                elif rx_packet_data.action == 'restart_send':
                    request = rx_packet_data.key
                    proc_type = request.get('type') if isinstance(request, dict) else request
                    started_at = request.get('started_at') if isinstance(request, dict) else None
                    for tmp_Proc_name in basic_conf_models:
                        basic_conf_models_this = basic_conf_models[tmp_Proc_name]
                        if basic_conf_models_this['type'] == proc_type:
                            proc_this = get_proc_for_restart(Proc_dict, basic_conf_models_this['name'])
                            if proc_this is None:
                                # WebUI 按钮与原生托盘菜单发同一个包，连点两下就会打在
                                # dead_interval 真空期里：此时忽略请求，不能让核心崩掉。
                                logG(4, OlivOS.L10NAPI.getTrans(
                                    '组件 [{0}] 正在重载，已忽略重复的重载请求',
                                    [basic_conf_models_this['name']],
                                    modelName
                                ))
                                continue
                            if proc_this.Proc_type == 'plugin':
                                request_plugin_lifecycle(proc_this, 'restart_do', started_at)
                            else:
                                proc_this.Proc_info.rx_queue.put(
                                    main_control.packet('restart_do', proc_this.Proc_name), block=False)
                elif rx_packet_data.action == 'send':
                    if (isinstance(rx_packet_data.key, dict)
                            and rx_packet_data.key.get('target', {}).get('type') == 'webUI'
                            and rx_packet_data.key.get('data', {}).get('action') == 'plugin_schedule_status'):
                        if _current_schedule_source(rx_packet_data, Proc_dict):
                            schedule_status_packet = rx_packet_data
                            _send_schedule_status(Proc_dict, rx_packet_data)
                        continue
                    OlivOS.webUI.serverAPI.forward_packet(rx_packet_data, Proc_dict)
                    if type(rx_packet_data.key) is dict:
                        if 'target' in rx_packet_data.key:
                            if 'type' in rx_packet_data.key['target']:
                                flag_target_all = (rx_packet_data.key['target']['type'] == 'all')
                                flag_fliter = 'all'
                                if 'fliter' in rx_packet_data.key['target']:
                                    flag_fliter = rx_packet_data.key['target']['fliter']
                                for tmp_Proc_name in basic_conf_models:
                                    basic_conf_models_this = basic_conf_models[tmp_Proc_name]
                                    if (
                                        flag_target_all
                                        or basic_conf_models_this['type'] == rx_packet_data.key['target']['type']
                                    ):
                                        model_name = basic_conf_models_this['name']
                                        if 'hash' in rx_packet_data.key['target']:
                                            model_name = '%s=%s' % (
                                                basic_conf_models_this['name'],
                                                rx_packet_data.key['target']['hash']
                                            )
                                        if model_name in Proc_dict:
                                            if flag_fliter in ['all', 'control_only']:
                                                try:
                                                    if Proc_dict[model_name].Proc_info.control_rx_queue is not None:
                                                        Proc_dict[model_name].Proc_info.control_rx_queue.put(
                                                            rx_packet_data,
                                                            block=False
                                                        )
                                                except Exception:
                                                    traceback.print_exc()
                                            if flag_fliter in ['all', 'rx_only']:
                                                try:
                                                    if Proc_dict[model_name].Proc_info.rx_queue is not None:
                                                        Proc_dict[model_name].Proc_info.rx_queue.put(
                                                            rx_packet_data,
                                                            block=False
                                                        )
                                                except Exception:
                                                    traceback.print_exc()
                elif rx_packet_data.action == 'init_type_open_webview_page':
                    if isinstance(rx_packet_data.key, dict):
                        page_data = rx_packet_data.key.get('data', {})
                        for web_proc in list(Proc_dict.values()):
                            if web_proc.Proc_type == 'webUI':
                                web_proc.consume(OlivOS.API.Control.packet('send', {
                                    'data': dict(page_data, action='webui_open_page')
                                }))
                    if platform.system() == 'Windows':
                        if (
                            type(rx_packet_data.key) is dict
                            and 'target' in rx_packet_data.key
                            and type(rx_packet_data.key['target']) is dict
                            and 'data' in rx_packet_data.key
                            and type(rx_packet_data.key['data']) is dict
                            and 'action' in rx_packet_data.key['target']
                            and 'name' in rx_packet_data.key['target']
                            and 'title' in rx_packet_data.key['data']
                            and 'url' in rx_packet_data.key['data']
                        ):
                            if 'init' == rx_packet_data.key['target']['action']:
                                for basic_conf_models_this_key in basic_conf_models:
                                    basic_conf_models_this = basic_conf_models[basic_conf_models_this_key]
                                    if 'webview_page' == basic_conf_models_this['type']:
                                        if basic_conf_models_this['name'] not in Proc_dict:
                                            model_name = '%s+%s' % (
                                                basic_conf_models_this['name'],
                                                rx_packet_data.key['target']['name']
                                            )
                                            Proc_dict[model_name] = OlivOS.webviewUIAPI.page(
                                                Proc_name=model_name,
                                                scan_interval=basic_conf_models_this['interval'],
                                                dead_interval=basic_conf_models_this['dead_interval'],
                                                rx_queue=None,
                                                tx_queue=None,
                                                control_queue=multiprocessing_dict[
                                                    basic_conf_models_this['control_queue']
                                                ],
                                                logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                                title=rx_packet_data.key['data']['title'],
                                                url=rx_packet_data.key['data']['url']
                                            )
                                        if model_name not in Proc_Proc_dict:
                                            Proc_Proc_dict[model_name] = Proc_dict[model_name].start_unity('processing')
                elif rx_packet_data.action == 'init_type_open_tx_turingTest_webview_page':
                    if platform.system() == 'Windows':
                        if (
                            type(rx_packet_data.key) is dict
                            and 'target' in rx_packet_data.key
                            and type(rx_packet_data.key['target']) is dict
                            and 'data' in rx_packet_data.key
                            and type(rx_packet_data.key['data']) is dict
                            and 'action' in rx_packet_data.key['target']
                            and 'name' in rx_packet_data.key['target']
                            and 'title' in rx_packet_data.key['data']
                            and 'url' in rx_packet_data.key['data']
                        ):
                            if 'init' == rx_packet_data.key['target']['action']:
                                for basic_conf_models_this_key in basic_conf_models:
                                    basic_conf_models_this = basic_conf_models[basic_conf_models_this_key]
                                    if 'tx_turingTest_webview_page' == basic_conf_models_this['type']:
                                        if basic_conf_models_this['name'] not in Proc_dict:
                                            model_name = '%s+%s' % (
                                                basic_conf_models_this['name'],
                                                rx_packet_data.key['target']['name']
                                            )
                                            Proc_dict[model_name] = OlivOS.libEXEModelAPI.txTuringTestPage(
                                                Proc_name=model_name,
                                                scan_interval=basic_conf_models_this['interval'],
                                                dead_interval=basic_conf_models_this['dead_interval'],
                                                rx_queue=None,
                                                tx_queue=None,
                                                control_queue=multiprocessing_dict[
                                                    basic_conf_models_this['control_queue']
                                                ],
                                                logger_proc=Proc_dict[basic_conf_models_this['logger_proc']],
                                                title=rx_packet_data.key['data']['title'],
                                                url=rx_packet_data.key['data']['url']
                                            )
                                        if model_name not in Proc_Proc_dict:
                                            Proc_Proc_dict[model_name] = Proc_dict[model_name].start_unity('processing')
                elif rx_packet_data.action == 'call_system_event':
                    if (
                        type(rx_packet_data.key) is dict
                        and 'action' in rx_packet_data.key
                        and type(rx_packet_data.key['action']) is list
                    ):
                        for event_this in rx_packet_data.key['action']:
                            if (
                                'event' in basic_conf['system']
                                and event_this in basic_conf['system']['event']
                            ):
                                for model_this in basic_conf['system']['event'][event_this]:
                                    main_control.control_queue.put(
                                        main_control.packet('init', model_this),
                                        block=False
                                    )
                elif rx_packet_data.action == 'call_system_stop_type_event':
                    if (
                        type(rx_packet_data.key) is dict
                        and 'action' in rx_packet_data.key
                        and type(rx_packet_data.key['action']) is list
                    ):
                        for event_this in rx_packet_data.key['action']:
                            if (
                                'type_event' in basic_conf['system']
                                and event_this in basic_conf['system']['type_event']
                            ):
                                for model_this in basic_conf['system']['type_event'][event_this]:
                                    main_control.control_queue.put(
                                        main_control.packet('stop_type', model_this),
                                        block=False
                                    )
                elif rx_packet_data.action == 'webui_accounts':
                    if isinstance(rx_packet_data.key, dict):
                        web_proc = Proc_dict.get(rx_packet_data.key.get('name'))
                        if web_proc is not None and web_proc.Proc_type == 'webUI':
                            web_proc.commit_accounts(rx_packet_data.key.get('request_id'), basic_conf_models)
                elif rx_packet_data.action == 'call_account_update':
                    if (
                        type(rx_packet_data.key) is dict
                        and 'data' in rx_packet_data.key
                        and type(rx_packet_data.key['data']) is dict
                    ):
                        account_bot_info_dict = rx_packet_data.key['data']
                        plugin_bot_info_dict = OlivOS.accountAPI.Account.getEnabledAccountData(
                            account_bot_info_dict
                        )
                        main_control.control_queue.put(
                            main_control.packet(
                                'send', {
                                    'target': {
                                        'type': 'all',
                                        'fliter': 'control_only'
                                    },
                                    'data': {
                                        'action': 'account_update',
                                        'data': account_bot_info_dict
                                    }
                                }
                            ),
                            block=False
                        )
                elif rx_packet_data.action == 'init_type':
                    for tmp_Proc_name in basic_conf_models:
                        basic_conf_models_this = basic_conf_models[tmp_Proc_name]
                        if basic_conf_models_this['type'] == rx_packet_data.key:
                            main_control.control_queue.put(
                                main_control.packet('init', basic_conf_models_this['name']),
                                block=False
                            )
                            logG(1, OlivOS.L10NAPI.getTrans('OlivOS model [{0}] type init', [
                                tmp_Proc_name
                            ],
                                modelName
                            ))
                elif rx_packet_data.action in ('stop_type', 'stop', 'stop_type_force', 'stop_force'):
                    action = rx_packet_data.action
                    if action.startswith('stop_type'):
                        names = [name for name, proc in Proc_dict.items() if proc.Proc_type == rx_packet_data.key]
                    else:
                        names = [rx_packet_data.key]
                    for name in names:
                        proc = Proc_dict.get(name)
                        if getattr(proc, 'Proc_type', None) == 'plugin' and not action.endswith('_force'):
                            request_plugin_lifecycle(proc, 'plugin_stop')
                        else:
                            stop_component(name, Proc_dict, Proc_Proc_dict)
                            logG(1, f'OlivOS model [{name}] will stop')
                            if (getattr(proc, 'Proc_type', None) == 'plugin' and schedule_status_packet is not None
                                    and schedule_status_packet.key['schedule_source']['name'] == name):
                                schedule_status_packet = None
                                _send_schedule_status(Proc_dict)
                elif rx_packet_data.action == 'exit_total':
                    killMain()
                bootMonitor(varDict=locals())
            except Exception:
                # 单个异常包不能终结主控制循环：记录一次后继续处理后续包，
                # 否则之后所有重载、优先级更新、插件事件都会投进没人消费的死队列。
                logG(4, OlivOS.L10NAPI.getTrans(
                    'OlivOS 主控制循环处理 [{0}] 包时出错，已跳过：{1}',
                    [getattr(rx_packet_data, 'action', 'N/A'), traceback.format_exc()],
                    modelName
                ))


def get_patch_config(basic_conf: dict, patch_conf: dict):
    res = basic_conf
    list_patch = [
        ['system', 'name'],
        ['system', 'init'],
        ['system', 'event'],
        ['system', 'type_event'],
        ['system', 'control_queue'],
        ['system', 'interval'],
        ['system', 'proc_mode'],
        ['queue']
    ]
    for i in list_patch:
        patch_config_by_path(basic_conf, patch_conf, i)
    if 'models' in basic_conf:
        for i in basic_conf['models']:
            patch_config_by_path(basic_conf, patch_conf, ['models', i])
    return res


def patch_config_by_path(basic_conf: dict, patch_conf: dict, path: list):
    basic_conf_this = basic_conf
    patch_conf_this = patch_conf
    if len(path) > 0:
        for idx in range(len(path)):
            if idx == len(path) - 1:
                break
            # patch_conf 缺失该路径节点时安全跳过，避免 KeyError
            if path[idx] not in patch_conf_this:
                return
            basic_conf_this = basic_conf_this[path[idx]]
            patch_conf_this = patch_conf_this[path[idx]]
        conf_key = path[-1]
        if (
            conf_key in basic_conf_this
            and conf_key in patch_conf_this
        ):
            flag_same_type = False
            if type(basic_conf_this[conf_key]) is type(patch_conf_this[conf_key]):
                flag_same_type = True
            elif (
                type(basic_conf_this[conf_key]) in (int, float)
                and type(patch_conf_this[conf_key]) in (int, float)
            ):
                flag_same_type = True
            if flag_same_type:
                if type(basic_conf_this[conf_key]) is dict:
                    basic_conf_this[conf_key].update(patch_conf_this[conf_key])
                else:
                    basic_conf_this[conf_key] = patch_conf_this[conf_key]


def update_get_func(Proc_dict, basic_conf_models_this, control_queue):
    tmp_model_this_res = OlivOS.updateAPI.OlivOSUpdateGet(
        logger_proc=Proc_dict[basic_conf_models_this['logger_proc']]
    )
    if tmp_model_this_res:
        control_queue.put(OlivOS.API.Control.packet('init_type', 'update_replace'), block=False)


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
                    logG(2, OlivOS.L10NAPI.getTrans('OlivOS model [{0}] stopped', [
                        Proc_name
                    ],
                        modelName
                    ))
            for Proc_name in varDict['Proc_dict']:
                if Proc_name not in gMonitorReg['Proc_dict']['keys']:
                    flagNeedRefresh = True
                    logG(2, OlivOS.L10NAPI.getTrans('OlivOS model [{0}] init', [
                        Proc_name
                    ],
                        modelName
                    ))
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


def request_plugin_lifecycle(proc, action, started_at=None):
    if proc.Proc_info.rx_queue is not None:
        proc.Proc_info.rx_queue.put(OlivOS.API.Control.packet(action, {
            'generation': proc.schedule_generation, 'started_at': started_at,
        }), block=False)


def complete_plugin_lifecycle(packet, proc_dict, process_dict):
    request = packet.key
    name = request.get('name')
    proc = proc_dict.get(name)
    operation = request.get('operation')
    permitted = ('restart',) if packet.action == 'restart_do' else ('stop', 'update')
    if (operation not in permitted or name not in process_dict or getattr(proc, 'Proc_type', None) != 'plugin'
            or request.get('generation') != proc.schedule_generation):
        return None
    stop_component(name, proc_dict, process_dict)
    return operation


def stop_component(name, proc_dict, process_dict):
    proc = proc_dict.get(name)
    process = process_dict.get(name)
    if proc is not None:
        detach_proc_registration(proc)
    if process is not None:
        process.terminate()
        process.join()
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
