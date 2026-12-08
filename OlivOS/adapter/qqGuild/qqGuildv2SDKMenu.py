# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/qqGuildv2SDKMenu.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   分享链接、全局菜单与命令面板
'''


from . import qqGuildv2SDKCommon as _common


class event_action_common(object):
    @_common._restore_qqguildv2_metadata
    def _make_menu_panel_local_error(operation, error):
        res_data = _common.OlivOS.contentAPI.api_result_data_template.universal_result()
        res_data['data'].update({
            'operation': str(operation),
            'http_status': None,
            'error_code': None,
            'error': str(error),
            'response': None
        })
        return res_data

    @_common._restore_qqguildv2_metadata
    def generate_url_link(target_event, callback_data=None):
        """生成添加机器人好友的分享链接，官方响应保留在 data.response（链接为 data.url）。"""
        # https://bot.q.qq.com/wiki/develop/api-v2/autogen/api/v2_generate_url_link.post.html
        max_chars = _common._policy.SHARE_LINK_CALLBACK_MAX_CHARS
        if callback_data is not None and (not isinstance(callback_data, str) or len(callback_data) > max_chars):
            return _common.event_action._make_menu_panel_local_error(
                'generate_url_link',
                'callback_data must be a string of at most %d characters' % max_chars
            )
        this_msg = _common.API.generateUrlLink(_common.get_SDK_bot_info_from_Event(target_event))
        this_msg.data.callback_data = callback_data
        return _common.event_action._run_raw_api(this_msg, 'generate_url_link', 'POST')

    # ============ 自定义菜单 / 指令面板 ============
    # 官方文档: https://bot.q.qq.com/wiki/develop/api-v2/server-inter/menu-panel/
    @_common._restore_qqguildv2_metadata
    def get_qq_global_menu(target_event):
        this_msg = _common.API.getGlobalMenu(_common.get_SDK_bot_info_from_Event(target_event))
        return _common.event_action._run_raw_api(this_msg, 'get_qq_global_menu', 'GET')

    @_common._restore_qqguildv2_metadata
    def set_qq_global_menu(target_event, menu=None):
        this_msg = _common.API.setGlobalMenu(_common.get_SDK_bot_info_from_Event(target_event))
        this_msg.data.menu = menu
        return _common.event_action._run_raw_api(this_msg, 'set_qq_global_menu', 'PUT')

    @_common._restore_qqguildv2_metadata
    def get_qq_command_panel_list(target_event, scope, cursor=None, limit=None):
        if scope not in ['c2c', 'group', 'channel', 'dm']:
            return _common.event_action._make_menu_panel_local_error(
                'get_qq_command_panel_list',
                'scope must be c2c/group/channel/dm'
            )
        this_msg = _common.API.getCommandPanels(_common.get_SDK_bot_info_from_Event(target_event))
        this_msg.query = {
            'scope': str(scope),
            'cursor': cursor,
            'limit': limit
        }
        return _common.event_action._run_raw_api(
            this_msg,
            'get_qq_command_panel_list',
            'GET'
        )

    @_common._restore_qqguildv2_metadata
    def create_qq_command_panel(
        target_event,
        scope,
        panel,
        target_type=None,
        user_openids=None,
        group_openids=None
    ):
        if scope not in ['c2c', 'group', 'channel', 'dm']:
            return _common.event_action._make_menu_panel_local_error(
                'create_qq_command_panel',
                'scope must be c2c/group/channel/dm'
            )
        if type(panel) is not dict:
            return _common.event_action._make_menu_panel_local_error(
                'create_qq_command_panel',
                'panel must be a dict'
            )
        this_msg = _common.API.createCommandPanel(_common.get_SDK_bot_info_from_Event(target_event))
        this_msg.data.scope = str(scope)
        this_msg.data.target_type = target_type
        this_msg.data.user_openids = user_openids
        this_msg.data.group_openids = group_openids
        this_msg.data.panel = panel
        return _common.event_action._run_raw_api(
            this_msg,
            'create_qq_command_panel',
            'POST'
        )

    @_common._restore_qqguildv2_metadata
    def get_qq_command_panel(target_event, panel_id):
        if panel_id is None or str(panel_id) == '':
            return _common.event_action._make_menu_panel_local_error(
                'get_qq_command_panel',
                'panel_id is required'
            )
        this_msg = _common.API.getCommandPanel(_common.get_SDK_bot_info_from_Event(target_event))
        this_msg.metadata.panel_id = str(panel_id)
        return _common.event_action._run_raw_api(this_msg, 'get_qq_command_panel', 'GET')

    @_common._restore_qqguildv2_metadata
    def set_qq_command_panel(target_event, panel_id, panel):
        if panel_id is None or str(panel_id) == '':
            return _common.event_action._make_menu_panel_local_error(
                'set_qq_command_panel',
                'panel_id is required'
            )
        if type(panel) is not dict:
            return _common.event_action._make_menu_panel_local_error(
                'set_qq_command_panel',
                'panel must be a dict'
            )
        this_msg = _common.API.setCommandPanel(_common.get_SDK_bot_info_from_Event(target_event))
        this_msg.metadata.panel_id = str(panel_id)
        this_msg.data.panel = panel
        return _common.event_action._run_raw_api(this_msg, 'set_qq_command_panel', 'PUT')

    @_common._restore_qqguildv2_metadata
    def delete_qq_command_panel(target_event, panel_id):
        if panel_id is None or str(panel_id) == '':
            return _common.event_action._make_menu_panel_local_error(
                'delete_qq_command_panel',
                'panel_id is required'
            )
        this_msg = _common.API.deleteCommandPanel(_common.get_SDK_bot_info_from_Event(target_event))
        this_msg.metadata.panel_id = str(panel_id)
        return _common.event_action._run_raw_api(
            this_msg,
            'delete_qq_command_panel',
            'DELETE'
        )

    @_common._restore_qqguildv2_metadata
    def set_qq_command_panel_target(
        target_event,
        panel_id,
        op,
        user_openids=None,
        group_openids=None
    ):
        if panel_id is None or str(panel_id) == '':
            return _common.event_action._make_menu_panel_local_error(
                'set_qq_command_panel_target',
                'panel_id is required'
            )
        if op not in ['add', 'del']:
            return _common.event_action._make_menu_panel_local_error(
                'set_qq_command_panel_target',
                'op must be add/del'
            )
        this_msg = _common.API.setCommandPanelTarget(
            _common.get_SDK_bot_info_from_Event(target_event)
        )
        this_msg.metadata.panel_id = str(panel_id)
        this_msg.data.op = str(op)
        this_msg.data.user_openids = user_openids
        this_msg.data.group_openids = group_openids
        return _common.event_action._run_raw_api(
            this_msg,
            'set_qq_command_panel_target',
            'PUT'
        )
