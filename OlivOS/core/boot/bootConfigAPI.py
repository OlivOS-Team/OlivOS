# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/core/boot/bootConfigAPI.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   启动配置读取、补丁合并与旧配置兼容补全
'''

# here put the import lib

import copy
import json
import os

from . import bootDataAPI
from ..L10N import L10NAPI

modelName = 'bootConfigAPI'


def ensure_dir(dir_path):
    if dir_path and not os.path.exists(dir_path):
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
        model = copy.deepcopy(bootDataAPI.default_Conf['models'][model_name])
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


def model_option(model_conf, key, default=None):
    '''读取可选模型字段；配置不是字典时返回默认值。'''
    if not isinstance(model_conf, dict):
        return default
    return model_conf.get(key, default)


def model_required(model_conf, key, model_name=None):
    '''读取必需模型字段；缺失时抛出包含模型名的配置错误。'''
    if isinstance(model_conf, dict) and key in model_conf:
        return model_conf[key]
    if model_name is None:
        model_name = model_conf.get('name') if isinstance(model_conf, dict) else '<unknown>'
    raise ValueError(L10NAPI.t(
                         'Configuration error: model [{0}] is missing field {1}',
                         model_name,
                         key))


def apply_config_language(config, language=None, warn=None):
    system = config.get('system') if isinstance(config, dict) else None
    candidates = [
        (language, False),
        (L10NAPI.get_external_env_language(), False),
    ]
    if isinstance(system, dict):
        candidates.append((system.get('language'), True))
    for candidate, from_config in candidates:
        if not candidate:
            continue
        if L10NAPI.set_language(candidate, from_config=from_config):
            return candidate
        if warn is not None:
            warn(candidate, L10NAPI.get_language())
    return L10NAPI.get_language()


def validate_boot_config(config):
    '''启动前校验配置骨架；只校验结构，不改变字段语义。'''
    if not isinstance(config, dict):
        raise ValueError(L10NAPI.t('Configuration error: base config must be a JSON object'))
    system = config.get('system')
    models = config.get('models')
    queues = config.get('queue')
    if not isinstance(system, dict):
        raise ValueError(L10NAPI.t('Configuration error: system must be an object'))
    if 'language' in system and not isinstance(system['language'], str):
        raise ValueError(L10NAPI.t('Configuration error: system.language must be a string'))
    if not isinstance(models, dict):
        raise ValueError(L10NAPI.t('Configuration error: models must be an object'))
    if not isinstance(queues, list) or not all(isinstance(item, str) for item in queues):
        raise ValueError(L10NAPI.t('Configuration error: queue must be a list of strings'))
    control_queue = system.get('control_queue')
    if control_queue is not None and control_queue not in queues:
        raise ValueError(L10NAPI.t(
                             'Configuration error: system.control_queue [{0}] is not in queue',
                             control_queue))
    init_list = system.get('init', [])
    if not isinstance(init_list, list):
        raise ValueError(L10NAPI.t('Configuration error: system.init must be a list'))
    for name in init_list:
        model_conf = models.get(name)
        if not isinstance(model_conf, dict):
            raise ValueError(L10NAPI.t(
                                 'Configuration error: system.init references missing model [{0}]',
                                 name))
        model_name = model_option(model_conf, 'name', name)
        model_required(model_conf, 'name', model_name)
        model_required(model_conf, 'type', model_name)
        model_required(model_conf, 'enable', model_name)
        if not isinstance(model_conf['enable'], bool):
            raise ValueError(L10NAPI.t(
                                 'Configuration error: model [{0}] field enable must be a boolean',
                                 model_name))
        if not isinstance(model_conf['type'], str):
            raise ValueError(L10NAPI.t(
                                 'Configuration error: model [{0}] field type must be a string',
                                 model_name))
        logger_name = model_conf.get('logger_proc')
        if logger_name is not None and logger_name not in models:
            raise ValueError(L10NAPI.t(
                                 'Configuration error: model [{0}] logger_proc [{1}] does not exist',
                                 model_name,
                                 logger_name))
    for table_name in ('event', 'type_event'):
        table = system.get(table_name)
        if table is None:
            continue
        if not isinstance(table, dict):
            raise ValueError(L10NAPI.t(
                                 'Configuration error: system.{0} must be an object',
                                 table_name))
        for event_name, model_list in table.items():
            if not isinstance(model_list, list) or not all(
                    isinstance(item, str) for item in model_list):
                raise ValueError(L10NAPI.t(
                                     'Configuration error: system.{0}[{1}] must be a list of strings',
                                     table_name,
                                     event_name))
    return config


def load_boot_config(basic_conf_path, patch_conf_path, preload_print=None, language=None):
    '''按现有顺序读取基础/补丁配置；日志文案与默认配置引用语义保持不变。'''
    print_fn = preload_print or print
    basic_conf = None
    patch_conf = None

    print_fn('init config from [%s] ... ' % basic_conf_path)
    try:
        with open(basic_conf_path, 'r', encoding='utf-8') as basic_conf_f:
            basic_conf = json.loads(basic_conf_f.read())
    except Exception:
        print_fn('init config from [%s] ... not hit' % basic_conf_path)
        ensure_dir('./conf')
        basic_conf = bootDataAPI.default_Conf
        print_fn('init config from default ... done')
    else:
        print_fn('init config from [%s] ... done' % basic_conf_path)

    print_fn('patch config from [%s] ... ' % patch_conf_path)
    try:
        with open(patch_conf_path, 'r', encoding='utf-8') as patch_conf_f:
            patch_conf = json.loads(patch_conf_f.read())
    except Exception:
        print_fn('patch config from [%s] ... not hit' % patch_conf_path)
        patch_conf_dir = os.path.dirname(patch_conf_path)
        if patch_conf_dir:
            ensure_dir(patch_conf_dir)
        if not os.path.exists(patch_conf_path):
            try:
                default_patch_conf = {
                    "system": {
                        "name": "OlivOS"
                    }
                }
                with open(patch_conf_path, 'w', encoding='utf-8') as patch_conf_f:
                    json.dump(default_patch_conf, patch_conf_f, indent=4, ensure_ascii=False)
                print_fn('release default [%s] ... done' % patch_conf_path)
            except Exception:
                print_fn('release default [%s] ... failed' % patch_conf_path)
        print_fn('patch config from default ... done')
    else:
        basic_conf = get_patch_config(basic_conf, patch_conf)
        print_fn('patch config from [%s] ... done' % patch_conf_path)

    ensure_statistics_model(basic_conf)
    apply_config_language(basic_conf, language)
    validate_boot_config(basic_conf)
    return basic_conf


def get_patch_config(basic_conf, patch_conf):
    res = basic_conf
    list_patch = [
        ['system', 'name'],
        ['system', 'init'],
        ['system', 'event'],
        ['system', 'type_event'],
        ['system', 'control_queue'],
        ['system', 'interval'],
        ['system', 'proc_mode'],
        ['system', 'language'],
        ['queue']
    ]
    for i in list_patch:
        patch_config_by_path(basic_conf, patch_conf, i)
    system_patch = patch_conf.get('system', {})
    if isinstance(system_patch, dict) and 'save_timeout' in system_patch:
        res['system']['save_timeout'] = system_patch['save_timeout']
    if 'models' in basic_conf:
        for i in basic_conf['models']:
            patch_config_by_path(basic_conf, patch_conf, ['models', i])
    return res


def patch_config_by_path(basic_conf, patch_conf, path):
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
        elif path == ['system', 'language'] and conf_key in patch_conf_this:
            basic_conf_this[conf_key] = patch_conf_this[conf_key]
