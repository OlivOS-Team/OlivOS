"""Boot 重构阶段 0：模型、控制 action 与配置补丁的契约矩阵。

本文件只盘点“必须保留的可观察契约”，不启动真实账号、网络或外部进程。
后续的行为基线测试会引用这里的矩阵；任何新增/删除模型 type 或控制 action
都必须同步更新本文件，否则元测试直接失败。
"""

import copy
import re
from pathlib import Path
from typing import NamedTuple, Optional

import pytest

import OlivOS


ROOT = Path(__file__).resolve().parents[1]
BOOT_API_PATH = ROOT / 'OlivOS/core/boot/bootAPI.py'
CONTROL_API_PATH = ROOT / 'OlivOS/core/boot/bootControlAPI.py'
MAIN_PATH = ROOT / 'main.py'
README_PATH = ROOT / 'README.md'


class ModelContract(NamedTuple):
    """一个模型 type 的装配契约摘要。"""

    kind: str
    mode: Optional[str]
    accounts: bool
    platform: Optional[str]
    note: str


# 45 个 init 分支。kind:
#   component      -> 单个 Proc_templet 组件
#   per_account    -> 按账号扇出多个 Proc_templet 组件
#   auxiliary      -> 裸线程任务，不在 Proc_dict
#   one_shot       -> 启动阶段一次性步骤，不是长生命周期组件
#   blocking_ui    -> 阻塞式本机 UI
#   control        -> 只投递控制包/触发退出，不是组件
# mode:
#   'model'        -> 沿用 start() 现有的模型/system proc_mode 决策
#   'threading'    -> 现状硬编码线程
#   'processing'   -> 现状强制进程
#   None           -> 不启动组件
MODEL_CONTRACT_CASES = {
    'sleep': ModelContract('one_shot', None, False, None, '空转'),
    'update_check': ModelContract('auxiliary', 'threading', False, None, '后台更新检查'),
    'logger': ModelContract('component', 'model', False, None, '日志组件'),
    'plugin': ModelContract('component', 'processing', False, None, '插件宿主，现状恒 processing'),
    'terminal_link': ModelContract('per_account', 'model', True, None, '仅 terminal_link 账号'),
    'post': ModelContract('component', 'model', True, None, 'flask_post，重建前停旧组件'),
    'onebotV11_host': ModelContract('per_account', 'model', True, None, 'websocket_host 账号'),
    'onebotV11_link': ModelContract('per_account', 'model', True, None, 'websocket 账号'),
    'onebotV12_link': ModelContract('per_account', 'model', True, None, 'OneBot V12 账号'),
    'milky_auto': ModelContract('per_account', 'model', True, None, 'post_info auto 账号'),
    'qqRed_link': ModelContract('per_account', 'model', True, None, 'Red 账号'),
    'dingtalk_link': ModelContract('per_account', 'model', True, None, '钉钉账号'),
    'account_config': ModelContract('one_shot', None, False, None, '读取账号'),
    'account_config_safe': ModelContract('one_shot', None, False, None, '安全读取账号'),
    'account_fix': ModelContract('one_shot', None, False, None, '账号修复，传 active_procs'),
    'qqGuild_link': ModelContract('per_account', 'model', True, None, 'rx_queue=None'),
    'qqGuildv2_link': ModelContract('per_account', 'model', True, None, '非 webhook 账号'),
    'qqGuildv2_webhook': ModelContract('component', 'model', True, None, 'webhook 账号集合'),
    'discord_link': ModelContract('per_account', 'model', True, None, 'rx_queue=None'),
    'kaiheila_link': ModelContract('per_account', 'model', True, None, 'rx_queue=None'),
    'xiaoheihe_link': ModelContract('per_account', 'model', True, None, 'rx_queue=None'),
    'mhyVila_link': ModelContract('per_account', 'model', True, None, 'rx_queue=None'),
    'biliLive_link': ModelContract('per_account', 'model', True, None, 'B 站直播账号'),
    'hackChat_link': ModelContract('per_account', 'model', True, None, 'hackChat 账号'),
    'OPQBot_link': ModelContract('per_account', 'model', True, None, 'OPQBot 账号'),
    'telegram_poll': ModelContract('component', 'model', True, None, '需要 telegram 账号'),
    'fanbook_poll': ModelContract('component', 'model', True, None, '需要 fanbook 账号'),
    'dodo_link': ModelContract('per_account', 'model', True, None, 'dodo 账号'),
    'dodo_poll': ModelContract('component', 'model', True, None, '需要 dodo_poll 账号'),
    'dodobot_ea': ModelContract('component', 'model', False, None, 'dodobot 事件'),
    'dodobot_ea_tx': ModelContract('component', 'model', False, None, 'dodobot 发送'),
    'multiLoginUI': ModelContract('blocking_ui', None, False, 'windows', 'noblock/webUI 模式跳过'),
    'multiLoginUI_asayc': ModelContract('control', None, False, 'windows', '投递 account_edit 控制包'),
    'statistics': ModelContract('component', 'threading', False, None, '硬编码 threading'),
    'webUI': ModelContract('component', 'threading', False, None, '硬编码 threading'),
    'nativeWinUI': ModelContract('component', 'model', False, 'windows', 'webUI 模式跳过'),
    'account_config_save': ModelContract('one_shot', None, False, None, '保存账号'),
    'gocqhttp_lib_exe_model': ModelContract('auxiliary', 'threading', False, 'windows', '外部程序线程'),
    'walleq_lib_exe_model': ModelContract('auxiliary', 'threading', False, 'windows', '外部程序线程'),
    'cwcb_lib_exe_model': ModelContract('auxiliary', 'threading', False, 'windows', '外部程序线程'),
    'opqbot_lib_exe_model': ModelContract('auxiliary', 'threading', False, 'windows', '外部程序线程'),
    'napcat_lib_exe_model': ModelContract('auxiliary', 'threading', False, 'windows', '外部程序线程'),
    'astralqsign_lib_exe_model': ModelContract('auxiliary', 'threading', True, 'windows', '需启用账号'),
    'update_get': ModelContract('auxiliary', 'threading', False, None, '更新检查线程'),
    'update_replace': ModelContract('control', None, False, None, '已准备更新的整实例停机交接'),
}

# 默认配置里存在、但不走 init 分支的模型 type。属于现状契约，必须显式记录。
NON_INIT_MODEL_TYPES = {
    'account_config_update': '只被 system.event 引用，没有 init 分支（现状静默跳过）',
    'webview_page': '控制循环按需创建',
    'tx_turingTest_webview_page': '控制循环按需创建',
}

# 控制循环 action。元组形式（restart_do/plugin_lifecycle_complete、stop 系列）也在此列。
CONTROL_ACTION_CASES = {
    'init': '按模型名初始化',
    'init_type': '按 type 重新投递 init',
    'init_type_open_webview_page': '按需创建 webview page',
    'init_type_open_tx_turingTest_webview_page': '按需创建 turingTest webview page',
    'restart_do': '插件/组件重载完成',
    'plugin_lifecycle_complete': '插件生命周期完成',
    'restart_send': '发起组件重载',
    'send': '控制面转发与 target 路由',
    'call_system_event': '按 system.event 投递 init',
    'call_system_stop_type_event': '按 system.type_event 投递 stop_type',
    'call_account_update': '替换账号并广播 account_update',
    'webui_accounts': 'WebUI 账号快照请求',
    'plugin_lifecycle_rejected': '插件生命周期被拒绝',
    'plugin_lifecycle_failed': '插件不可逆关闭失败后取消并重建',
    'plugin_ready': '当前代次插件就绪',
    'restart_total': '发起整实例重启',
    'update_prepare_done': '更新准备结果原子推进停机或取消',
    'stop_type': '按 type 停止',
    'stop': '按名称停止',
    'stop_type_force': '按 type 强制停止',
    'stop_force': '按名称强制停止',
    'exit_total': '退出整个进程',
}

# get_patch_config 允许补丁的路径；models 由模型循环单独覆盖。
CONFIG_PATCH_PATHS = (
    ('system', 'name'),
    ('system', 'init'),
    ('system', 'event'),
    ('system', 'type_event'),
    ('system', 'control_queue'),
    ('system', 'interval'),
    ('system', 'proc_mode'),
    ('queue',),
)

ENTRY_CONTRACT_CASES = {
    'main_no_args': 'python main.py 使用默认配置路径',
    'main_noblock': '启动参数 --noblock 跳过 multiLoginUI',
    'main_reset_password': '--reset-webui-password 精确单参数',
    'main_unknown_args': '未知参数静默忽略',
    'library_entity_start': 'OlivOS.bootAPI.Entity().start() 最简嵌入',
    'frozen_import_failure': 'import OlivOS 失败仍写启动日志/弹窗',
    'frozen_noblock': '更新器重启冻结包时传 --noblock',
}


def _model_types_from_code():
    return set(OlivOS.bootModelAPI.MODEL_HANDLERS)


def _control_actions_from_code():
    boot_source = BOOT_API_PATH.read_text(encoding='utf-8')
    control_source = CONTROL_API_PATH.read_text(encoding='utf-8')
    actions = set(re.findall(r"rx_packet_data\.action == '([^']+)'", boot_source))
    actions.update(re.findall(r"(?<![\w.])action == '([^']+)'", control_source))
    for block in re.findall(r"(?<![\w.])action in \(([^)]*)\)", control_source):
        actions.update(re.findall(r"'([^']+)'", block))
    return actions


def _default_model_types():
    models = OlivOS.bootDataAPI.default_Conf['models']
    return {model.get('type') for model in models.values()}


def test_model_contract_matrix_matches_code_branches():
    assert set(MODEL_CONTRACT_CASES) == _model_types_from_code()


def test_default_model_types_are_all_accounted_for():
    expected = set(MODEL_CONTRACT_CASES) | set(NON_INIT_MODEL_TYPES)
    assert _default_model_types() == expected


def test_non_init_model_types_have_no_init_branch():
    branches = _model_types_from_code()
    assert set(NON_INIT_MODEL_TYPES).isdisjoint(branches)
    assert set(NON_INIT_MODEL_TYPES) <= _default_model_types()


def test_control_action_matrix_matches_code():
    assert set(CONTROL_ACTION_CASES) == _control_actions_from_code()


def test_model_contract_metadata_is_consistent():
    valid_kinds = {'component', 'per_account', 'auxiliary', 'one_shot', 'blocking_ui', 'control'}
    for model_type, contract in MODEL_CONTRACT_CASES.items():
        assert contract.kind in valid_kinds, model_type
        if contract.kind in ('component', 'per_account'):
            assert contract.mode in ('model', 'threading', 'processing'), model_type
        elif contract.kind == 'auxiliary':
            assert contract.mode == 'threading', model_type
        else:
            assert contract.mode is None, model_type
        if contract.kind == 'per_account':
            assert contract.accounts is True, model_type
        if contract.platform is not None:
            assert contract.platform in ('windows',), model_type


@pytest.mark.parametrize(
    ('path', 'sample', 'patch'),
    [
        (('system', 'name'), 'OlivOS', 'Patched'),
        (('system', 'init'), ['a'], ['b']),
        (('system', 'event'), {'old': ['a']}, {'new': ['b']}),
        (('system', 'type_event'), {'old': ['a']}, {'new': ['b']}),
        (('system', 'control_queue'), 'old', 'new'),
        (('system', 'interval'), 0.2, 0.5),
        (('system', 'proc_mode'), 'auto', 'webUI'),
        (('queue',), ['old'], ['new']),
    ],
)
def test_config_patch_paths_are_effective(path, sample, patch):
    basic = {'system': {}, 'queue': [], 'models': {}}
    patch_conf = {'system': {}}
    if path == ('queue',):
        basic['queue'] = list(sample)
        patch_conf['queue'] = list(patch)
    else:
        basic[path[0]][path[1]] = sample
        patch_conf[path[0]][path[1]] = patch

    result = OlivOS.bootAPI.get_patch_config(basic, patch_conf)

    if path == ('queue',):
        assert result['queue'] == patch
    elif isinstance(sample, dict):
        assert all(item in result[path[0]][path[1]].items() for item in patch.items())
    else:
        assert result[path[0]][path[1]] == patch


def test_config_patch_models_are_effective():
    basic = {'system': {}, 'queue': [], 'models': {'m': {'enable': True, 'value': 1}}}
    patch = {'models': {'m': {'enable': False}}}
    result = OlivOS.bootAPI.get_patch_config(basic, patch)
    assert result['models']['m']['enable'] is False
    assert result['models']['m']['value'] == 1


def test_get_patch_config_mutates_basic_in_place_current_behavior():
    """锁定现状：get_patch_config 原地修改入参；本次重构不修这个行为。"""
    basic = copy.deepcopy(OlivOS.bootDataAPI.default_Conf)
    result = OlivOS.bootAPI.get_patch_config(basic, {'system': {'name': 'Patched'}})

    assert result is basic
    assert basic['system']['name'] == 'Patched'


def test_entry_contract_cases_are_anchored_in_current_entrypoints():
    main_source = MAIN_PATH.read_text(encoding='utf-8')
    boot_source = BOOT_API_PATH.read_text(encoding='utf-8')
    update_source = (ROOT / 'OlivOS/core/web/updateAPI.py').read_text(encoding='utf-8')
    booter_source = (ROOT / 'olivos_booter.py').read_text(encoding='utf-8')
    readme_source = README_PATH.read_text(encoding='utf-8')

    assert '--reset-webui-password' in main_source
    assert 'report_startup_error' in main_source
    assert '--noblock' in boot_source
    assert 'prepare_update' in update_source
    assert '--noblock' in booter_source
    assert 'OlivOS.bootAPI.Entity()' in readme_source
    assert ENTRY_CONTRACT_CASES['frozen_import_failure']
