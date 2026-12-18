# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/qqGuildv2SDKGroup.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   qqGuildv2 QQ 群聊实现
'''

from .qqGuildv2SDKCommon import *
from OlivOS.core.L10N import L10NAPI

from . import qqGuildv2Policy as _policy
# 星号导入不会带出下划线开头的名字，这些私有工具函数必须显式导入，
# 否则群入群申请、成员列表等路径会在运行期抛 NameError。
from .qqGuildv2SDKCommon import (
    _build_qq_group_member_list_result,
    _check_qq_group_api_denied,
    _do_qq_group_api_request,
    _enqueue_qq_group_warm,
    _extract_qq_api_codes,
    _get_qq_group_member_cache_members,
    _get_qq_join_request_comment,
    _make_qq_join_request_flag,
    _normalize_qq_admin_permissions,
    _parse_qq_api_code_value,
    _parse_qq_join_request_flag,
    _parse_qq_message_timestamp,
    _qq_group_fetch_member_pages,
    _qq_group_member_cache_remove_member,
    _register_qq_group_for_calibration,
    _register_qq_user_info,
    _sync_qq_group_bot_state,
    _validate_qq_group_openid,
)

event_action = None
API = None


class event_action_group(object):
    def _get_qq_message_send_chunks(message, flag_direct=False):
        media_types = (
            OlivOS.messageAPI.PARA.image,
            OlivOS.messageAPI.PARA.video,
            OlivOS.messageAPI.PARA.record,
            OlivOS.messageAPI.PARA.music,
            OlivOS.messageAPI.PARA.file
        )
        bindable_types = (
            OlivOS.messageAPI.PARA.text,
            OlivOS.messageAPI.PARA.at,
            OlivOS.messageAPI.PARA.image
        )
        message_chunks = []
        image_message_buffer = []

        def flush_image_message_buffer():
            if len(image_message_buffer) == 0:
                return
            image_message = OlivOS.messageAPI.Message_templet(
                'olivos_para',
                image_message_buffer.copy()
            )
            # 2026-10-26 起群聊文本/markdown 消息也支持 <qqbot-at-everyone />：
            # 群聊放行、私聊保持关闭；平台侧要求机器人为该群管理员且获群主授权 at_all_members（每群每天 1 次）。
            message_chunks.extend(event_action._get_message_send_chunks(
                image_message,
                [OlivOS.messageAPI.PARA.image],
                allow_at_all=not flag_direct
            ))
            image_message_buffer.clear()

        for message_this in message.data:
            if isinstance(message_this, bindable_types):
                image_message_buffer.append(message_this)
            elif isinstance(message_this, media_types):
                flush_image_message_buffer()
                message_chunks.append(('', message_this))
        flush_image_message_buffer()
        return message_chunks

    def send_qq_msg(
        target_event,
        chat_id,
        message,
        reply_msg_id=None,
        flag_direct=False,
        quote_msg_id=None,
        event_id=None,
        force_active=False,
        allow_markdown=True,
        *,
        ignore_event_passive=False,
        passive_route=None
    ):
        chat_type = 'qq_private' if flag_direct else 'qq_group'
        if chat_id is None or str(chat_id) == '':
            return event_action._make_local_result(
                chat_type,
                chat_id,
                'send',
                'chat_id is required'
            )
        if reply_msg_id is not None and event_id is not None:
            return event_action._make_local_result(
                chat_type,
                chat_id,
                'send',
                'msg_id and event_id are mutually exclusive'
            )
        msg_id = reply_msg_id
        if force_active:
            msg_id = event_id = passive_route = None
        elif passive_route is None:
            if not ignore_event_passive and msg_id is None and event_id is None:
                msg_id, event_id = event_action._resolve_qq_passive_ids(target_event, chat_type, chat_id)
            passive_route = event_action._make_qq_passive_route(
                target_event, chat_type, chat_id, msg_id, event_id, enabled=True, ignore_event=ignore_event_passive
            )
        allow_active_fallback = msg_id is not None or event_id is not None
        if allow_markdown and chat_type in ['qq_group', 'qq_private']:
            has_text = any(
                isinstance(item, (OlivOS.messageAPI.PARA.text, OlivOS.messageAPI.PARA.at))
                for item in message.data
            )
            has_image = any(
                isinstance(item, OlivOS.messageAPI.PARA.image)
                for item in message.data
            )
            if has_text and has_image:
                markdown_result, markdown_error = event_action._send_markdown_mixed_message(
                    target_event,
                    chat_type,
                    chat_id,
                    message,
                    reply_msg_id=msg_id,
                    quote_msg_id=quote_msg_id,
                    event_id=event_id,
                    force_active=force_active,
                    ignore_event_passive=True,
                    passive_route=passive_route
                )
                if markdown_result is not None:
                    return markdown_result
                if markdown_error is not None:
                    event_action._log_markdown_image(
                        target_event,
                        L10NAPI.t('{0}; falling back to the original text/image send flow', markdown_error)
                    )
        send_results = []
        sent_texts = []
        if quote_msg_id is None:
            quote_msg_id = event_action._get_message_reference_id(message)

        def send_payload(text_content, file_info=None, bind_content=True):
            nonlocal allow_active_fallback, event_id, msg_id, quote_msg_id
            result = event_action._send_qq_payload(
                target_event,
                chat_id,
                text_content,
                msg_id,
                flag_direct=flag_direct,
                file_info=file_info,
                bind_content=bind_content,
                quote_msg_id=quote_msg_id,
                event_id=event_id,
                allow_active_fallback=allow_active_fallback,
                passive_route=passive_route
            )
            send_results.append(result)
            # 日志要显示实际发出去的正文；分片发送时按顺序拼回去。
            if text_content:
                sent_texts.append(text_content)
            if passive_route is None and result.get('data', {}).get('passive_fallback') is not None:
                msg_id = None
                event_id = None
                allow_active_fallback = False
            if result.get('active', False):
                quote_msg_id = None
            return result

        def merge_results():
            # 单条结果的 data 不带 content，合并后要重新挂上，日志里才有正文。
            return event_action._attach_qq_log_content(
                event_action._merge_send_results(chat_type, chat_id, send_results),
                event_action._get_qq_log_text_preview('\n'.join(sent_texts))
            )

        for text_content, message_this in event_action._get_qq_message_send_chunks(
            message,
            flag_direct=flag_direct
        ):
            if message_this is None:
                result = send_payload(text_content)
                if not result.get('active', False):
                    return merge_results()
                continue
            if isinstance(message_this, OlivOS.messageAPI.PARA.image):
                type_path = 'images'
            elif isinstance(message_this, OlivOS.messageAPI.PARA.video):
                type_path = 'videos'
            elif isinstance(message_this, OlivOS.messageAPI.PARA.record):
                type_path = 'audios'
            elif isinstance(message_this, OlivOS.messageAPI.PARA.music):
                type_path = 'audios'
            elif isinstance(message_this, OlivOS.messageAPI.PARA.file):
                type_path = 'files'
            else:
                continue
            bind_content = isinstance(message_this, OlivOS.messageAPI.PARA.image)
            if not bind_content and text_content != '':
                result = send_payload(text_content)
                if not result.get('active', False):
                    return merge_results()
                text_content = ''
            resource_url = event_action._get_message_resource(message_this)
            if resource_url is None:
                send_results.append(event_action._make_local_result(
                    chat_type,
                    chat_id,
                    'send',
                    'message resource is empty'
                ))
                return merge_results()
            file_name = None
            if (
                isinstance(message_this, OlivOS.messageAPI.PARA.file)
                and message_this.data is not None
            ):
                file_name = message_this.data.get('name', None)
            file_info = event_action.setResourceUploadFast(
                target_event,
                resource_url,
                chat_id,
                type_path=type_path,
                type_chat='qq_users' if flag_direct else 'qq_groups',
                file_name=file_name
            )
            if file_info is None:
                send_results.append(event_action._make_local_result(
                    chat_type,
                    chat_id,
                    'send',
                    'message resource upload failed'
                ))
                return merge_results()
            result = send_payload(
                text_content,
                file_info=file_info,
                bind_content=bind_content
            )
            if not result.get('active', False):
                return merge_results()
        return merge_results()

    def _send_qq_payload(
        target_event,
        chat_id,
        content,
        msg_id,
        flag_direct=False,
        file_info=None,
        bind_content=True,
        quote_msg_id=None,
        event_id=None,
        allow_active_fallback=False,
        passive_route=None
    ):
        chat_type = 'qq_private' if flag_direct else 'qq_group'
        if flag_direct:
            this_msg = API.sendQQDirectMessage(get_SDK_bot_info_from_Event(target_event))
            this_msg.metadata.openid = str(chat_id)
        else:
            this_msg = API.sendQQMessage(get_SDK_bot_info_from_Event(target_event))
            this_msg.metadata.group_openid = str(chat_id)
        this_msg.data.content = content if file_info is None or bind_content else None
        tmp_log_content = event_action._get_qq_log_text_preview(this_msg.data.content)
        if file_info is None:
            this_msg.data.msg_type = 0
        else:
            # 上传接口返回的 file_info 必须包装到 media 对象中，再调用消息发送接口。
            this_msg.data.msg_type = 7
            this_msg.data.media = {'file_info': file_info}
        if quote_msg_id is not None and str(quote_msg_id) != '':
            this_msg.data.message_reference = {'message_id': str(quote_msg_id)}
        res_data = event_action._send_qq_api(
            target_event,
            this_msg,
            chat_type,
            chat_id,
            msg_id,
            event_id,
            allow_active_fallback=allow_active_fallback,
            passive_route=passive_route
        )
        event_action._attach_qq_log_content(res_data, tmp_log_content)
        fallback_used = res_data.get('data', {}).get('passive_fallback') is not None
        event_action._log_qq_send_result(
            target_event,
            this_msg,
            None if fallback_used else getattr(this_msg.data, 'msg_id', None),
            flag_direct=flag_direct,
            event_id=None if fallback_used else getattr(this_msg.data, 'event_id', None)
        )
        return res_data

    def _log_qq_send_result(target_event, api_obj, msg_id, flag_direct=False, event_id=None):
        if target_event.log_func is None:
            return
        res_obj = init_api_json(api_obj.res)
        api_code = event_action._get_api_error_code(res_obj)
        flag_success = (
            api_obj.res_code is not None
            and 200 <= api_obj.res_code < 300
            and (
                api_code in [None, 0]
                or event_action._is_api_async_accepted(
                    'send',
                    api_obj.res_code,
                    api_code
                )
            )
        )
        # 被动回复沿用现有简洁日志；主动消息额外记录平台结果，便于排查权限和审核问题。
        if flag_success and (msg_id is not None or event_id is not None):
            return
        if not flag_success and getattr(api_obj, '_qq_failure_logged', False):
            return
        send_mode = 'active' if msg_id is None and event_id is None else 'reply'
        chat_type = 'direct' if flag_direct else 'group'
        res_text = str(api_obj.res) if api_obj.res is not None else 'no response'
        if len(res_text) > _policy.API_ERROR_PREVIEW_LENGTH:
            res_text = res_text[:_policy.API_ERROR_PREVIEW_LENGTH] + '...'
        res_code_text = 'n/a' if api_obj.res_code is None else str(api_obj.res_code)
        try:
            target_event.log_func(
                2 if flag_success else 3,
                L10NAPI.t(
                    'OlivOS qqGuildv2SDK QQ {0} {1} message response: HTTP {2} {3}',
                    L10NAPI.t('private chat') if chat_type == 'direct' else L10NAPI.t('group chat'),
                    L10NAPI.t('passive reply') if send_mode == 'reply' else L10NAPI.t('active send'),
                    res_code_text,
                    res_text,
                ),
                [
                    (target_event.getBotIDStr(), 'default'),
                    (modelName, 'default'),
                    ('send_qq_msg', 'callback')
                ]
            )
        except Exception:
            traceback.print_exc()

    def upload_group_file(target_event, group_id, file, name='', folder_id=None):
        # QQ 群文件接口不支持 OneBot 的 folder_id，保留参数仅为统一 API 签名。
        context_error = event_action._get_qq_upload_context_error(
            target_event,
            flag_direct=False
        )
        if context_error is not None:
            return event_action._make_local_result(
                'qq_group', group_id, 'upload_group_file', context_error
            )
        file_info = event_action.setResourceUploadFast(
            target_event,
            file,
            group_id,
            type_path='files',
            type_chat='qq_groups',
            file_name=name,
            flag_send_msg=True
        )
        return event_action._make_resource_upload_result(
            'qq_group', group_id, file_info, 'upload_group_file'
        )

    def get_qq_group_member_list_standard(target_event, group_openid, cursor=None):
        return event_action._standard_group_member_list(
            event_action.get_qq_group_member_list(target_event, group_openid, cursor),
            fallback_group_id=group_openid
        )

    # ============ QQ 群 ============
    def _wrap_qq_group_api_result(api_res, operation, group_openid=None):
        res_data = OlivOS.contentAPI.api_result_data_template.universal_result()
        res_data['active'] = api_res.get('active', False)
        response = api_res.get('response', None)
        if response is None:
            response = api_res.get('raw_response', None)
        res_data['data'].update({
            'chat_type': 'qq_group',
            'chat_id': None if group_openid is None else str(group_openid),
            'operation': str(operation),
            'http_status': api_res.get('http_status', None),
            'error_code': api_res.get('error_code', None),
            'error': api_res.get('error', None),
            'response': response
        })
        return res_data

    def get_qq_group_member_list(target_event, group_openid, cursor=None):
        # 官方文档:GET /v2/groups/{group_openid}/members,60 QPM,每页最多 30 条,
        # cursor 分页(首页不传或空串,后续传上一页响应的 next_cursor)。
        # 走统一请求入口以受 11253 禁用、群退避与 60 QPM 限流约束；单页查询不阻塞等额。
        bot_info = get_SDK_bot_info_from_Event(target_event)
        this_msg = API.getQQGroupMembers(bot_info)
        this_msg.metadata.group_openid = str(group_openid)
        this_msg.query = {'cursor': cursor} if cursor else None
        api_res = _do_qq_group_api_request(
            bot_info,
            this_msg,
            'GET',
            'group_member_list',
            wait=False
        )
        return event_action._wrap_qq_group_api_result(
            api_res,
            'get_qq_group_member_list',
            group_openid=group_openid
        )

    # ---- QQ 群管理接口(内邀白名单能力,统一走滑动窗口限流与 11253 降级) ----
    def _run_qq_group_member_api(api_obj, operation, op_key, req_type='GET',
                                 wait=False, group_openid=None):
        api_res = _do_qq_group_api_request(
            api_obj.bot_info,
            api_obj,
            req_type,
            op_key,
            wait=wait
        )
        return event_action._wrap_qq_group_api_result(
            api_res,
            operation,
            group_openid=group_openid
        )

    def _request_qq_group_member_info(target_event, group_openid, member_openid):
        this_msg = API.getQQGroupMemberInfo(get_SDK_bot_info_from_Event(target_event))
        this_msg.metadata.group_openid = str(group_openid)
        this_msg.metadata.member_openid = str(member_openid)
        return event_action._run_qq_group_member_api(
            this_msg,
            'get_qq_group_member_info',
            'group_member_info',
            'GET',
            group_openid=group_openid
        )

    def _request_qq_group_member_blacklist_page(
        target_event,
        group_openid,
        limit=None,
        cursor=None
    ):
        this_msg = API.getQQGroupMemberBlacklist(get_SDK_bot_info_from_Event(target_event))
        this_msg.metadata.group_openid = str(group_openid)
        this_msg.query = {'cursor': cursor, 'limit': limit}
        return event_action._run_qq_group_member_api(
            this_msg,
            'get_qq_group_member_blacklist_page',
            'group_member_blacklist_get',
            'GET',
            group_openid=group_openid
        )

    def _request_qq_group_member_blacklist_set_page(
        target_event,
        group_openid,
        op,
        member_openids
    ):
        this_msg = API.setQQGroupMemberBlacklist(get_SDK_bot_info_from_Event(target_event))
        this_msg.metadata.group_openid = str(group_openid)
        this_msg.data.op = str(op)
        this_msg.data.member_openids = [str(item) for item in member_openids]
        return event_action._run_qq_group_member_api(
            this_msg,
            'set_qq_group_member_blacklist_page',
            'group_member_blacklist_set',
            'POST',
            group_openid=group_openid
        )

    def _request_qq_group_batch_remove_members_page(
        target_event,
        group_openid,
        member_openids,
        add_to_member_blacklist=None
    ):
        this_msg = API.setQQGroupBatchRemoveMembers(get_SDK_bot_info_from_Event(target_event))
        this_msg.metadata.group_openid = str(group_openid)
        this_msg.data.member_openids = [str(item) for item in member_openids]
        this_msg.data.add_to_member_blacklist = add_to_member_blacklist
        return event_action._run_qq_group_member_api(
            this_msg,
            'set_qq_group_batch_remove_members_page',
            'group_batch_remove_members',
            'POST',
            group_openid=group_openid
        )

    def get_qq_group_member_blacklist(target_event, group_openid, limit=None):
        """群黑名单查询(SDK 级)

        支持 cursor 分页与 limit,自动翻页到末页。
        limit 单页数量(默认 20,最大 100);内邀白名单能力,无权限时优雅降级。
        """
        res_data = OlivOS.contentAPI.api_result_data_template.universal_result()
        res_data['data'].update({
            'chat_type': 'qq_group',
            'chat_id': None if group_openid is None else str(group_openid),
            'operation': 'get_qq_group_member_blacklist',
            'blacklist': [],
            'total': 0,
            'page_size': None,
            'pages': 0,
            'batches': []
        })
        try:
            page_limit = min(_policy.GROUP_BLACKLIST_PAGE_MAX, max(1, int(limit)))
        except (TypeError, ValueError):
            page_limit = _policy.GROUP_BLACKLIST_PAGE_DEFAULT
        res_data['data']['page_size'] = page_limit
        cursor = ''
        page_res = None
        while res_data['data']['pages'] < _policy.GROUP_BLACKLIST_MAX_PAGES:
            page_res = event_action._request_qq_group_member_blacklist_page(
                target_event,
                group_openid,
                limit=page_limit,
                cursor=cursor if cursor != '' else None
            )
            res_data['data']['batches'].append(copy.deepcopy(page_res))
            res_data['data']['pages'] += 1
            if not page_res.get('active', False):
                if res_data['data']['total'] == 0:
                    res_data['data']['error'] = page_res['data'].get('error', None)
                    res_data['data']['error_code'] = page_res['data'].get('error_code', None)
                    return res_data
                # 后续页失败时保留已成功页的数据,并附错误说明。
                res_data['data']['error'] = page_res['data'].get('error', None)
                res_data['data']['error_code'] = page_res['data'].get('error_code', None)
                return res_data
            response = event_action._raw_response(page_res)
            users = response.get('users', None) if isinstance(response, dict) else None
            if isinstance(users, list):
                res_data['data']['blacklist'].extend(copy.deepcopy(users))
                res_data['data']['total'] = len(res_data['data']['blacklist'])
            next_cursor = response.get('next_cursor', '') if isinstance(response, dict) else ''
            if not isinstance(next_cursor, str) or next_cursor == '':
                break
            cursor = next_cursor
        res_data['active'] = True
        return res_data

    def set_qq_group_member_blacklist(target_event, group_openid, member_openids, op='add'):
        """群黑名单操作(SDK 级)

        op 支持 add(加入)/del(移出);单次接口上限 20 个,超出自动分批。
        内邀白名单能力,无权限时优雅降级(active=False + 明确错误信息)。
        """
        op = str(op)
        if op not in ['add', 'del']:
            return event_action._make_local_result(
                'qq_group',
                group_openid,
                'set_qq_group_member_blacklist',
                'op must be add or del'
            )
        valid_ids = []
        if isinstance(member_openids, (list, tuple, set)):
            for member_id in member_openids:
                member_id = str(member_id)
                if member_id != '' and member_id not in valid_ids:
                    valid_ids.append(member_id)
        if len(valid_ids) == 0:
            return event_action._make_local_result(
                'qq_group',
                group_openid,
                'set_qq_group_member_blacklist',
                'no valid member_openid provided'
            )
        res_data = OlivOS.contentAPI.api_result_data_template.universal_result()
        res_data['data'].update({
            'chat_type': 'qq_group',
            'chat_id': None if group_openid is None else str(group_openid),
            'operation': 'set_qq_group_member_blacklist',
            'op': op,
            'requested': len(valid_ids),
            'batches': 0,
            'batch_size': _policy.GROUP_BLACKLIST_BATCH_SIZE,
            'fail_openids': [],
            'results': []
        })
        batch_size = _policy.GROUP_BLACKLIST_BATCH_SIZE
        flag_all_ok = True
        last_error = None
        last_error_code = None
        for start in range(0, len(valid_ids), batch_size):
            page_res = event_action._request_qq_group_member_blacklist_set_page(
                target_event,
                group_openid,
                op,
                valid_ids[start:start + batch_size]
            )
            res_data['data']['batches'] += 1
            res_data['data']['results'].append(copy.deepcopy(page_res))
            if page_res.get('active', False):
                response = event_action._raw_response(page_res)
                fail_list = response.get('fail_openids', None) if isinstance(response, dict) else None
                if isinstance(fail_list, list):
                    res_data['data']['fail_openids'].extend(copy.deepcopy(fail_list))
            else:
                flag_all_ok = False
                last_error = page_res['data'].get('error', None)
                last_error_code = page_res['data'].get('error_code', None)
        res_data['active'] = flag_all_ok
        res_data['data']['error'] = last_error
        res_data['data']['error_code'] = last_error_code
        return res_data

    def set_qq_group_batch_remove_members(
        target_event,
        group_openid,
        member_openids,
        add_to_member_blacklist=False
    ):
        """群成员批量移除(SDK 级)

        底层走 batch_remove_members,单次接口上限 20 个,超出自动分批。
        成功移除的成员同步从本地群成员缓存中删除。
        内邀白名单能力,无权限时优雅降级(active=False + 明确错误信息)。
        """
        valid_ids = []
        if isinstance(member_openids, (list, tuple, set)):
            for member_id in member_openids:
                member_id = str(member_id)
                if member_id != '' and member_id not in valid_ids:
                    valid_ids.append(member_id)
        if len(valid_ids) == 0:
            return event_action._make_local_result(
                'qq_group',
                group_openid,
                'set_qq_group_batch_remove_members',
                'no valid member_openid provided'
            )
        res_data = OlivOS.contentAPI.api_result_data_template.universal_result()
        res_data['data'].update({
            'chat_type': 'qq_group',
            'chat_id': None if group_openid is None else str(group_openid),
            'operation': 'set_qq_group_batch_remove_members',
            'requested': len(valid_ids),
            'batches': 0,
            'batch_size': _policy.GROUP_REMOVE_MEMBER_BATCH_SIZE,
            'removed_openids': [],
            'add_to_member_blacklist_fail_openids': [],
            'results': []
        })
        batch_size = _policy.GROUP_REMOVE_MEMBER_BATCH_SIZE
        flag_all_ok = True
        last_error = None
        last_error_code = None
        bot_hash = target_event.bot_info.hash
        for start in range(0, len(valid_ids), batch_size):
            batch_ids = valid_ids[start:start + batch_size]
            page_res = event_action._request_qq_group_batch_remove_members_page(
                target_event,
                group_openid,
                batch_ids,
                add_to_member_blacklist=bool(add_to_member_blacklist)
            )
            res_data['data']['batches'] += 1
            res_data['data']['results'].append(copy.deepcopy(page_res))
            if page_res.get('active', False):
                # 移除成功即同步删本地缓存(GROUP_MEMBER_REMOVE 事件之外的一致性兜底)。
                removed_at = int(time.time())
                for member_id in batch_ids:
                    _qq_group_member_cache_remove_member(
                        bot_hash, group_openid, member_id, removed_at=removed_at
                    )
                res_data['data']['removed_openids'].extend(batch_ids)
                response = event_action._raw_response(page_res)
                fail_list = (
                    response.get('add_to_member_blacklist_fail_openids', None)
                    if isinstance(response, dict) else None
                )
                if isinstance(fail_list, list):
                    res_data['data']['add_to_member_blacklist_fail_openids'].extend(
                        copy.deepcopy(fail_list)
                    )
            else:
                flag_all_ok = False
                last_error = page_res['data'].get('error', None)
                last_error_code = page_res['data'].get('error_code', None)
                _, err_codes = _extract_qq_api_codes(page_res['data'].get('response', None))
                parsed_err = _parse_qq_api_code_value(last_error_code)
                if parsed_err is not None:
                    err_codes.add(parsed_err)
                if _policy.QQ_GROUP_REMOVE_NO_ADMIN_CODE in err_codes:
                    res_data['data']['permission_denied_reason'] = 'bot_not_admin'
                elif _policy.QQ_GROUP_REMOVE_NO_AUTH_CODE in err_codes:
                    res_data['data']['permission_denied_reason'] = 'remove_member_not_authorized'
                    _sync_qq_group_bot_state(
                        bot_hash,
                        group_openid,
                        admin_permission_changes={'remove_member': False},
                        update_passive_limit=False,
                    )
        res_data['active'] = flag_all_ok
        res_data['data']['error'] = last_error
        res_data['data']['error_code'] = last_error_code
        return res_data

    def refresh_qq_group_member_list(target_event, group_openid, max_pages=_policy.GROUP_MEMBER_REFRESH_MAX_PAGES):
        """全量刷新群成员列表(SDK 级,Tier 2 手动入口)

        分页拉取全量成员(每页 30 条,60 QPM 限速),逐页写入本地缓存。
        """
        res_data = OlivOS.contentAPI.api_result_data_template.universal_result()
        bot_info = get_SDK_bot_info_from_Event(target_event)
        bot_hash = str(target_event.bot_info.hash)
        _register_qq_group_for_calibration(bot_hash, bot_info, group_openid)
        fetch_result = _qq_group_fetch_member_pages(
            bot_info,
            group_openid,
            bot_hash=bot_hash,
            max_pages=max_pages,
            reconcile=True
        )
        error_code = fetch_result.get('error_code', None)
        if error_code is None and fetch_result.get('denied', False):
            error_code = qqGroupApiDeniedCode
        res_data['active'] = fetch_result.get('ok', False)
        res_data['data'].update({
            'chat_type': 'qq_group',
            'chat_id': None if group_openid is None else str(group_openid),
            'operation': 'refresh_qq_group_member_list',
            'pages': fetch_result.get('pages', 0),
            'member_count': fetch_result.get('members', 0),
            'error': fetch_result.get('error', None),
            'error_code': error_code,
            'denied': fetch_result.get('denied', False),
            'rate_limited': fetch_result.get('rate_limited', False)
        })
        return res_data

    def get_group_member_list(target_event, group_id):
        """群成员列表(统一层入口,本地缓存优先,非阻塞)

        大群全量需 60 次请求(30 条/页),正好吃满 60 QPM,因此优先读本地缓存:
        缓存为空且未被 11253 禁用、非 suspect 时仅同步拉 1 页,剩余页交给后台队列匀速续翻;
        缓存非空但尚未完整时也投递一次后台续翻并立即返回缓存。
        """
        bot_hash = str(target_event.bot_info.hash)

        def _get_sdk_bot_info():
            try:
                return get_SDK_bot_info_from_Event(target_event)
            except Exception:
                return None

        members = _get_qq_group_member_cache_members(bot_hash, group_id)
        group_row = qqStore.get_group(bot_hash, group_id)
        g_state = (group_row or {}).get('state', 'active')
        if len(members) == 0:
            if (
                g_state != 'suspect'
                and not _check_qq_group_api_denied(bot_hash, 'group_member_list')
            ):
                bot_info = _get_sdk_bot_info()
                if bot_info is not None:
                    _register_qq_group_for_calibration(bot_hash, bot_info, group_id)
                    scan_started_at = int(time.time())
                    fetch_result = _qq_group_fetch_member_pages(
                        bot_info,
                        group_id,
                        bot_hash=bot_hash,
                        wait=False,
                        max_pages=1,
                        reconcile=True,
                        sync_started_at=scan_started_at
                    )
                    # 无论翻页成功或中途失败都重读缓存，避免丢失已落库成员。
                    members = _get_qq_group_member_cache_members(bot_hash, group_id)
                    if fetch_result.get('ok', False):
                        next_cursor = fetch_result.get('next_cursor', '')
                        if isinstance(next_cursor, str) and next_cursor != '':
                            _enqueue_qq_group_warm(
                                bot_hash,
                                bot_info,
                                group_id,
                                start_cursor=next_cursor,
                                initial_seen=set(members.keys()),
                                scan_started_at=scan_started_at
                            )
        else:
            m_state = (group_row or {}).get('members_state', 'active')
            if (
                g_state == 'active'
                and m_state != 'complete'
                and not _check_qq_group_api_denied(bot_hash, 'group_member_list')
            ):
                bot_info = _get_sdk_bot_info()
                if bot_info is not None:
                    _register_qq_group_for_calibration(bot_hash, bot_info, group_id)
                    _enqueue_qq_group_warm(bot_hash, bot_info, group_id, start_cursor='')

        return _build_qq_group_member_list_result(bot_hash, group_id, members=members)

    def get_qq_group_bot_state(target_event, group_openid):
        gid, err = _validate_qq_group_openid(group_openid)
        if err is not None:
            return event_action._make_local_result(
                'qq_group',
                group_openid,
                'get_qq_group_bot_state',
                err
            )
        bot_info = get_SDK_bot_info_from_Event(target_event)
        this_msg = API.getQQGroupBotState(bot_info)
        this_msg.metadata.group_openid = parse.quote(gid, safe='')
        this_msg._qq_group_openid = gid
        api_res = _do_qq_group_api_request(
            bot_info,
            this_msg,
            'GET',
            'group_bot_state',
            wait=False
        )
        return event_action._wrap_qq_group_api_result(
            api_res,
            'get_qq_group_bot_state',
            group_openid=gid
        )

    def get_qq_group_bot_state_cache(target_event, group_openid):
        """只读本地群机器人状态缓存（含管理员权限项），不发起网络请求。"""
        res_data = OlivOS.contentAPI.api_result_data_template.universal_result()
        gid = None if group_openid is None else str(group_openid)
        res_data['data'].update({
            'chat_type': 'qq_group',
            'chat_id': gid,
            'operation': 'get_qq_group_bot_state_cache',
            'cached': False,
            'joined_at': None,
            'member_role': None,
            'allow_proactive_msg': None,
            'recv_msg_setting': None,
            'admin_permissions': None,
            'bot_state_updated_at': None,
            'proactive_msg_updated_at': None,
        })
        bot_hash = getattr(getattr(target_event, 'bot_info', None), 'hash', None)
        if bot_hash is None or str(bot_hash) == '' or gid is None or gid == '':
            return res_data
        row = qqStore.get_group(str(bot_hash), gid)
        if not isinstance(row, dict):
            return res_data
        has_state = any(
            row.get(key) is not None
            for key in (
                'joined_at', 'member_role', 'allow_proactive_msg',
                'recv_msg_setting', 'admin_permissions',
                'bot_state_updated_at', 'proactive_msg_updated_at',
            )
        )
        if not has_state:
            return res_data
        raw_allow = row.get('allow_proactive_msg', None)
        res_data['active'] = True
        res_data['data'].update({
            'cached': True,
            'joined_at': row.get('joined_at', None),
            'member_role': row.get('member_role', None),
            'allow_proactive_msg': None if raw_allow is None else bool(raw_allow),
            'recv_msg_setting': row.get('recv_msg_setting', None),
            'admin_permissions': _normalize_qq_admin_permissions(row.get('admin_permissions', None)),
            'bot_state_updated_at': row.get('bot_state_updated_at', None),
            'proactive_msg_updated_at': row.get('proactive_msg_updated_at', None),
        })
        return res_data

    def has_qq_group_admin_permission(target_event, group_openid, permission):
        """从本地缓存判断机器人是否获群主授权某管理员权限项；未知返回 None，不阻断调用。"""
        if not isinstance(permission, str) or permission.strip() == '':
            return None
        cache_res = event_action.get_qq_group_bot_state_cache(target_event, group_openid)
        if not cache_res.get('active', False):
            return None
        data = cache_res.get('data', {})
        if data.get('member_role') == 'member':
            return False
        perms = data.get('admin_permissions', None)
        if isinstance(perms, dict) and permission.strip() in perms:
            return bool(perms[permission.strip()])
        return None

    def _clamp_qq_announces_limit(limit, default):
        if isinstance(limit, bool):
            return default
        try:
            return min(_policy.GROUP_ANNOUNCES_PAGE_MAX, max(1, int(limit)))
        except (TypeError, ValueError):
            return default

    def _fill_qq_group_info_standard(res_data, gid, payload, source, extra_meta=None):
        member_num = payload.get('group_member_num', None)
        member_count = (
            member_num
            if isinstance(member_num, int) and not isinstance(member_num, bool)
            else 0
        )
        res_data['active'] = True
        res_data['data']['id'] = str(payload.get('group_openid') or gid)
        res_data['data']['name'] = payload.get('group_name', None)
        res_data['data']['memo'] = payload.get('group_finger_memo', None)
        res_data['data']['member_count'] = member_count
        res_data['data']['max_member_count'] = 0
        res_data['data']['extra'] = copy.deepcopy(payload)
        meta = {'source': source}
        if isinstance(extra_meta, dict):
            meta.update(extra_meta)
        res_data['extra'] = meta
        return res_data

    def get_qq_group_info(target_event, group_openid):
        """获取 QQ 群基本信息(SDK 级, GET /v2/groups/{group_openid}/info, 30 QPS)。"""
        gid, err = _validate_qq_group_openid(group_openid)
        if err is not None:
            return event_action._make_local_result(
                'qq_group',
                group_openid,
                'get_qq_group_info',
                err
            )
        bot_info = get_SDK_bot_info_from_Event(target_event)
        this_msg = API.getQQGroupInfo(bot_info)
        this_msg.metadata.group_openid = parse.quote(gid, safe='')
        this_msg._qq_group_openid = gid
        api_res = _do_qq_group_api_request(
            bot_info,
            this_msg,
            'GET',
            'group_info',
            wait=False
        )
        return event_action._wrap_qq_group_api_result(
            api_res,
            'get_qq_group_info',
            group_openid=gid
        )

    def get_qq_group_info_standard(target_event, group_openid, no_cache=False):
        """获取 QQ 群基本信息(统一层 get_group_info 映射, 默认 5 分钟本地缓存)。"""
        res_data = OlivOS.contentAPI.api_result_data_template.get_group_info()
        gid, err = _validate_qq_group_openid(group_openid)
        if err is not None:
            return res_data
        bot_hash = str(getattr(getattr(target_event, 'bot_info', None), 'hash', '') or '')
        if not no_cache and bot_hash != '':
            row = qqStore.get_group(bot_hash, gid)
            info_updated_at = row.get('info_updated_at', None) if isinstance(row, dict) else None
            if (
                isinstance(info_updated_at, (int, float))
                and info_updated_at > 0
                and max(0.0, time.time() - info_updated_at) < _policy.GROUP_INFO_CACHE_TTL
            ):
                tags = []
                raw_tags = row.get('group_tags', None)
                if isinstance(raw_tags, str) and raw_tags != '':
                    try:
                        parsed_tags = json.loads(raw_tags)
                        if isinstance(parsed_tags, list):
                            tags = [item for item in parsed_tags if isinstance(item, str)]
                    except (TypeError, ValueError):
                        tags = []
                cached_payload = {
                    'group_openid': gid,
                    'group_name': row.get('group_name', None),
                    'group_finger_memo': row.get('group_finger_memo', None),
                    'group_class_text': row.get('group_class_text', None),
                    'group_tags': tags,
                    'group_member_num': row.get('group_member_num', None),
                    'union_group_openid': row.get('union_group_openid', None),
                    'owner_openid': row.get('owner_openid', None),
                    'owner_union_openid': row.get('owner_union_openid', None),
                    'info_updated_at': info_updated_at,
                }
                return event_action._fill_qq_group_info_standard(
                    res_data,
                    gid,
                    cached_payload,
                    'cache',
                    extra_meta={'info_updated_at': info_updated_at},
                )
        raw_result = event_action.get_qq_group_info(target_event, gid)
        response = event_action._raw_response(raw_result)
        if (
            not isinstance(raw_result, dict)
            or not raw_result.get('active', False)
            or not isinstance(response, dict)
        ):
            return res_data
        payload = response
        if (
            'group_name' not in payload
            and 'owner_openid' not in payload
            and isinstance(payload.get('data'), dict)
        ):
            payload = payload['data']
        return event_action._fill_qq_group_info_standard(res_data, gid, payload, 'api')

    def get_qq_group_announces(
        target_event,
        group_openid,
        cursor=None,
        limit=None,
        wait=False
    ):
        """查询 QQ 群公告列表单页(SDK 级, GET /v2/groups/{group_openid}/announces, 30 QPS)。"""
        gid, err = _validate_qq_group_openid(group_openid)
        if err is not None:
            return event_action._make_local_result(
                'qq_group',
                group_openid,
                'get_qq_group_announces',
                err
            )
        bot_info = get_SDK_bot_info_from_Event(target_event)
        this_msg = API.getQQGroupAnnounces(bot_info)
        this_msg.metadata.group_openid = parse.quote(gid, safe='')
        this_msg._qq_group_openid = gid
        query = {}
        if cursor is not None and str(cursor) != '':
            query['cursor'] = str(cursor)
        if limit is not None:
            query['limit'] = event_action._clamp_qq_announces_limit(
                limit,
                _policy.GROUP_ANNOUNCES_PAGE_DEFAULT,
            )
        this_msg.query = query if query else None
        api_res = _do_qq_group_api_request(
            bot_info,
            this_msg,
            'GET',
            'group_announces',
            wait=wait
        )
        return event_action._wrap_qq_group_api_result(
            api_res,
            'get_qq_group_announces',
            group_openid=gid
        )

    def get_qq_group_notice_standard(target_event, group_openid, limit=None):
        """获取 QQ 群全部公告与入群须知(统一层 get_group_notice 映射, 自动翻页全量获取)。"""
        res_data = OlivOS.contentAPI.api_result_data_template.get_group_notice()
        gid, err = _validate_qq_group_openid(group_openid)
        if err is not None:
            return res_data
        bot_hash = str(getattr(getattr(target_event, 'bot_info', None), 'hash', '') or '')
        page_limit = (
            _policy.GROUP_ANNOUNCES_PAGE_MAX
            if limit is None
            else event_action._clamp_qq_announces_limit(limit, _policy.GROUP_ANNOUNCES_PAGE_MAX)
        )
        cursor = ''
        seen_cursors = set()
        pages = 0
        truncated = False
        while pages < _policy.GROUP_ANNOUNCES_MAX_PAGES:
            page_res = event_action.get_qq_group_announces(
                target_event,
                gid,
                cursor=cursor if cursor != '' else None,
                limit=page_limit,
                wait=(pages > 0)
            )
            pages += 1
            response = event_action._raw_response(page_res)
            if (
                not isinstance(page_res, dict)
                or not page_res.get('active', False)
                or not isinstance(response, dict)
            ):
                page_data = page_res.get('data', {}) if isinstance(page_res, dict) else {}
                res_data['extra'] = {
                    'pages': pages,
                    'truncated': pages > 1,
                    'next_cursor': cursor,
                    'error': page_data.get('error', None),
                    'error_code': page_data.get('error_code', None),
                }
                return res_data
            payload = (
                response['data']
                if 'announces' not in response and isinstance(response.get('data'), dict)
                else response
            )
            announces = payload.get('announces', None)
            if isinstance(announces, list):
                for raw_item in announces:
                    if not isinstance(raw_item, dict):
                        continue
                    raw_content = raw_item.get('content', '')
                    content = '' if raw_content is None else str(raw_content)
                    publish_time = _parse_qq_message_timestamp(
                        raw_item.get('publish_time', None),
                        default=0
                    )
                    pinned = bool(raw_item.get('pinned', False))
                    raw_publisher = raw_item.get('publisher_openid', None)
                    publisher_openid = (
                        str(raw_publisher).strip()
                        if raw_publisher is not None and str(raw_publisher).strip() != ''
                        else None
                    )
                    publisher_name = raw_item.get('publisher_name', None)
                    raw_read_count = raw_item.get('read_count', 0)
                    read_count = (
                        raw_read_count
                        if isinstance(raw_read_count, int) and not isinstance(raw_read_count, bool)
                        else 0
                    )
                    raw_images = raw_item.get('images', None)
                    images = (
                        [img for img in raw_images if isinstance(img, str) and img != '']
                        if isinstance(raw_images, list)
                        else []
                    )
                    announce_type = raw_item.get('type', None) or 'announcement'
                    if bot_hash != '' and publisher_openid is not None:
                        _register_qq_user_info(
                            bot_hash,
                            {
                                'member_openid': publisher_openid,
                                'username': publisher_name,
                            },
                            chat_type='qq_group',
                            chat_id=gid,
                            source='group_announce',
                        )
                    res_data['data'].append({
                        'sender_id': publisher_openid,
                        'publish_time': publish_time,
                        'message': {
                            'text': content,
                            'image': list(images),
                        },
                        'notice_id': None,
                        'extra': {
                            'type': announce_type,
                            'pinned': pinned,
                            'publisher_name': publisher_name,
                            'read_count': read_count,
                            'images': list(images),
                            'raw': copy.deepcopy(raw_item),
                        }
                    })
            next_cursor = payload.get('next_cursor', '')
            if not isinstance(next_cursor, str) or next_cursor == '':
                cursor = ''
                break
            if next_cursor in seen_cursors:
                truncated = True
                cursor = next_cursor
                break
            seen_cursors.add(next_cursor)
            cursor = next_cursor
        else:
            truncated = True
        res_data['active'] = True
        res_data['extra'] = {
            'pages': pages,
            'truncated': truncated,
            'next_cursor': cursor,
        }
        return res_data

    def get_qq_group_restrict_chat_setting(target_event, group_openid):
        this_msg = API.getQQGroupRestrictChatSetting(
            get_SDK_bot_info_from_Event(target_event)
        )
        this_msg.metadata.group_openid = str(group_openid)
        return event_action._run_raw_api(
            this_msg,
            'get_qq_group_restrict_chat_setting',
            'GET'
        )

    def _get_qq_group_restrict_chat_setting_cached(
        target_event,
        group_openid,
        no_cache=False
    ):
        cache_key = (
            str(target_event.bot_info.hash),
            str(group_openid)
        )
        now = time.monotonic()
        if not no_cache:
            with sdkGroupRestrictChatInfoLock:
                cache_data = sdkGroupRestrictChatInfo.get(cache_key, None)
                if (
                    isinstance(cache_data, dict)
                    and now - cache_data.get('cached_at', 0)
                    < _policy.sdkGroupRestrictChatInfoTTL
                ):
                    return copy.deepcopy(cache_data.get('result', None))
                sdkGroupRestrictChatInfo.pop(cache_key, None)

        raw_result = event_action.get_qq_group_restrict_chat_setting(
            target_event,
            group_openid
        )
        if (
            isinstance(raw_result, dict)
            and raw_result.get('active', False)
            and isinstance(event_action._raw_response(raw_result), dict)
        ):
            with sdkGroupRestrictChatInfoLock:
                expired_keys = [
                    this_key
                    for this_key, this_data in sdkGroupRestrictChatInfo.items()
                    if now - this_data.get('cached_at', 0)
                    >= _policy.sdkGroupRestrictChatInfoTTL
                ]
                for expired_key in expired_keys:
                    sdkGroupRestrictChatInfo.pop(expired_key, None)
                if (
                    cache_key not in sdkGroupRestrictChatInfo
                    and len(sdkGroupRestrictChatInfo)
                    >= _policy.sdkGroupRestrictChatInfoMaxSize
                ):
                    oldest_key = min(
                        sdkGroupRestrictChatInfo,
                        key=lambda this_key: sdkGroupRestrictChatInfo[
                            this_key
                        ].get('cached_at', 0)
                    )
                    sdkGroupRestrictChatInfo.pop(oldest_key, None)
                sdkGroupRestrictChatInfo[cache_key] = {
                    'cached_at': now,
                    'result': copy.deepcopy(raw_result)
                }
        return raw_result

    def set_qq_group_restrict_chat_setting(target_event, group_openid, members):
        this_msg = API.setQQGroupRestrictChatSetting(
            get_SDK_bot_info_from_Event(target_event)
        )
        this_msg.metadata.group_openid = str(group_openid)
        this_msg.data.members = copy.deepcopy(members)
        res_data = event_action._run_raw_api(
            this_msg,
            'set_qq_group_restrict_chat_setting',
            'POST'
        )
        if res_data.get('active', False):
            cache_key = (
                str(target_event.bot_info.hash),
                str(group_openid)
            )
            with sdkGroupRestrictChatInfoLock:
                sdkGroupRestrictChatInfo.pop(cache_key, None)
        return res_data

    def get_qq_group_join_request_list(
        target_event,
        group_openid,
        cursor=None,
        limit=None
    ):
        this_msg = API.getQQGroupJoinRequestList(
            get_SDK_bot_info_from_Event(target_event)
        )
        this_msg.metadata.group_openid = str(group_openid)
        this_msg.query = {'cursor': cursor, 'limit': limit}
        return event_action._run_raw_api(
            this_msg,
            'get_qq_group_join_request_list',
            'GET'
        )

    def approve_qq_group_join_request(
        target_event,
        group_openid,
        member_openid,
        op,
        join_request_id=None,
        reject_reason=None,
        add_to_member_blacklist=None
    ):
        this_msg = API.approveQQGroupJoinRequest(
            get_SDK_bot_info_from_Event(target_event)
        )
        this_msg.metadata.group_openid = str(group_openid)
        this_msg.metadata.member_openid = str(member_openid)
        this_msg.data.op = str(op)
        this_msg.data.join_request_id = (
            None if join_request_id is None else str(join_request_id)
        )
        this_msg.data.reject_reason = reject_reason
        this_msg.data.add_to_member_blacklist = add_to_member_blacklist
        return event_action._run_raw_api(
            this_msg,
            'approve_qq_group_join_request',
            'POST'
        )

    def get_qq_join_approval_strategy_list(
        target_event,
        cursor=None,
        limit=None
    ):
        this_msg = API.getQQJoinApprovalStrategyList(
            get_SDK_bot_info_from_Event(target_event)
        )
        this_msg.query = {'cursor': cursor, 'limit': limit}
        return event_action._run_raw_api(
            this_msg,
            'get_qq_join_approval_strategy_list',
            'GET'
        )

    def create_qq_join_approval_strategy(
        target_event,
        group_openids=None,
        group_ids=None,
        is_enable=None,
        expire_at=None,
        remark=None
    ):
        this_msg = API.createQQJoinApprovalStrategy(
            get_SDK_bot_info_from_Event(target_event)
        )
        this_msg.data.group_openids = copy.deepcopy(group_openids)
        this_msg.data.group_ids = copy.deepcopy(group_ids)
        this_msg.data.is_enable = is_enable
        this_msg.data.expire_at = expire_at
        this_msg.data.remark = remark
        return event_action._run_raw_api(
            this_msg,
            'create_qq_join_approval_strategy',
            'POST'
        )

    def patch_qq_join_approval_strategy(
        target_event,
        strategy_id,
        is_enable=None,
        expire_at=None,
        group_action=None,
        remark=None
    ):
        this_msg = API.patchQQJoinApprovalStrategy(
            get_SDK_bot_info_from_Event(target_event)
        )
        this_msg.metadata.strategy_id = str(strategy_id)
        this_msg.data.is_enable = is_enable
        this_msg.data.expire_at = expire_at
        this_msg.data.group_action = copy.deepcopy(group_action)
        this_msg.data.remark = remark
        return event_action._run_raw_api(
            this_msg,
            'patch_qq_join_approval_strategy',
            'PATCH'
        )

    def delete_qq_join_approval_strategy(target_event, strategy_id):
        this_msg = API.deleteQQJoinApprovalStrategy(
            get_SDK_bot_info_from_Event(target_event)
        )
        this_msg.metadata.strategy_id = str(strategy_id)
        return event_action._run_raw_api(
            this_msg,
            'delete_qq_join_approval_strategy',
            'DELETE'
        )

    def execute_qq_join_approval_strategy(target_event, strategy_id):
        this_msg = API.executeQQJoinApprovalStrategy(
            get_SDK_bot_info_from_Event(target_event)
        )
        this_msg.metadata.strategy_id = str(strategy_id)
        return event_action._run_raw_api(
            this_msg,
            'execute_qq_join_approval_strategy',
            'POST'
        )

    def update_qq_join_approval_strategy_whitelist(
        target_event,
        strategy_id,
        op,
        whitelist_users
    ):
        this_msg = API.updateQQJoinApprovalStrategyWhitelist(
            get_SDK_bot_info_from_Event(target_event)
        )
        this_msg.metadata.strategy_id = str(strategy_id)
        this_msg.data.op = str(op)
        this_msg.data.whitelist_users = copy.deepcopy(whitelist_users)
        return event_action._run_raw_api(
            this_msg,
            'update_qq_join_approval_strategy_whitelist',
            'POST'
        )

    def _get_qq_group_member_mute_state(raw_result, member_openid):
        response = event_action._raw_response(raw_result)
        if not isinstance(response, dict):
            return None
        members = response.get('members', None)
        if not isinstance(members, list):
            return None
        for member in members:
            if (
                isinstance(member, dict)
                and str(member.get('member_openid', '')) == str(member_openid)
            ):
                return member
        return None

    def set_qq_group_member_mute(
        target_event,
        group_openid,
        member_openid,
        duration=_policy.GROUP_MUTE_DEFAULT_DURATION
    ):
        try:
            duration = int(duration)
        except (TypeError, ValueError):
            return event_action._make_local_result(
                'qq_group',
                group_openid,
                'set_group_ban',
                'duration must be an integer'
            )
        if duration <= 0:
            operation = 'del'
            mute_expire_at = ''
        else:
            mute_result = event_action.get_qq_group_restrict_chat_setting(
                target_event,
                group_openid
            )
            mute_state = event_action._get_qq_group_member_mute_state(
                mute_result,
                member_openid
            )
            operation = 'update' if mute_state is not None else 'add'
            mute_expire_at = (
                datetime.now(timezone.utc) + timedelta(seconds=duration)
            ).isoformat(timespec='seconds')
        return event_action.set_qq_group_restrict_chat_setting(
            target_event,
            group_openid,
            [{
                'op': operation,
                'member_openid': str(member_openid),
                'mute_expire_at': mute_expire_at
            }]
        )

    def set_group_add_request(
        target_event,
        flag,
        sub_type,
        approve,
        reason=None
    ):
        flag_data = _parse_qq_join_request_flag(flag)
        if flag_data is None:
            return event_action._make_local_result(
                'qq_group',
                None,
                'set_group_add_request',
                'invalid QQ group join request flag'
            )
        if sub_type not in ['add', 'invite']:
            return event_action._make_local_result(
                'qq_group',
                flag_data['group_openid'],
                'set_group_add_request',
                'unsupported group request sub_type'
            )
        return event_action.approve_qq_group_join_request(
            target_event,
            flag_data['group_openid'],
            flag_data['member_openid'],
            'approve' if approve else 'decline',
            join_request_id=flag_data['join_request_id'],
            reject_reason=None if approve else reason
        )

    def get_qq_group_join_request_list_standard(
        target_event,
        group_openid,
        count=_policy.GROUP_JOIN_REQUEST_DEFAULT_COUNT
    ):
        res_data = OlivOS.contentAPI.api_result_data_template.get_group_system_msg()
        try:
            limit = min(_policy.GROUP_JOIN_REQUEST_MAX_COUNT, max(1, int(count)))
        except (TypeError, ValueError):
            limit = _policy.GROUP_JOIN_REQUEST_DEFAULT_COUNT
        raw_result = event_action.get_qq_group_join_request_list(
            target_event,
            group_openid,
            limit=limit
        )
        response = event_action._raw_response(raw_result)
        if (
            not isinstance(raw_result, dict)
            or not raw_result.get('active', False)
            or not isinstance(response, dict)
        ):
            return res_data
        request_list = response.get('list', None)
        if not isinstance(request_list, list):
            return res_data
        res_data['active'] = True
        res_data['data']['next_cursor'] = response.get('next_cursor', '')
        res_data['data']['qq_response'] = copy.deepcopy(response)
        for request_data in request_list:
            if not isinstance(request_data, dict):
                continue
            member_openid = request_data.get('member_openid', None)
            join_request_id = request_data.get('join_request_id', None)
            if member_openid is None or join_request_id is None:
                continue
            request_item = copy.deepcopy(request_data)
            request_item.update({
                'request_id': str(join_request_id),
                'group_id': str(group_openid),
                'user_id': str(member_openid),
                'comment': _get_qq_join_request_comment(request_data),
                'flag': _make_qq_join_request_flag(
                    group_openid,
                    member_openid,
                    join_request_id
                ),
                'sub_type': 'add',
                'time': _parse_qq_message_timestamp(
                    request_data.get('apply_at', None),
                    default=0
                ),
                'extra': copy.deepcopy(request_data)
            })
            res_data['data']['join_requests'].append(request_item)
        return res_data


class API_group(object):
    class getQQGroupBotState(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = None
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['qq_groups'] + '/{group_openid}/bot_state'

        class metadata_T(object):
            def __init__(self):
                self.group_openid = '-1'

    # GET /v2/groups/{group_openid}/info 获取群基本信息(内邀,30 QPS)
    class getQQGroupInfo(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = None
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['qq_groups'] + '/{group_openid}/info'

        class metadata_T(object):
            def __init__(self):
                self.group_openid = '-1'

    # GET /v2/groups/{group_openid}/announces 查询群公告列表(内邀,30 QPS,query: cursor/limit)
    class getQQGroupAnnounces(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = None
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['qq_groups'] + '/{group_openid}/announces'

        class metadata_T(object):
            def __init__(self):
                self.group_openid = '-1'

    # GET /v2/groups/{group_openid}/members/{member_openid} 获取群成员信息(内邀,30 QPM)
    class getQQGroupMemberInfo(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = None
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = (
                sdkAPIRoute['qq_groups']
                + '/{group_openid}/members/{member_openid}'
            )

        class metadata_T(object):
            def __init__(self):
                self.group_openid = '-1'
                self.member_openid = '-1'

    # GET /v2/groups/{group_openid}/member_blacklist 群黑名单查询(内邀,30 QPM,query: cursor/limit)
    class getQQGroupMemberBlacklist(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = None
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['qq_groups'] + '/{group_openid}/member_blacklist'

        class metadata_T(object):
            def __init__(self):
                self.group_openid = '-1'

    # POST /v2/groups/{group_openid}/member_blacklist 群黑名单操作(内邀,60 QPM,单次≤20)
    class setQQGroupMemberBlacklist(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = self.data_T()
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['qq_groups'] + '/{group_openid}/member_blacklist'

        class metadata_T(object):
            def __init__(self):
                self.group_openid = '-1'

        class data_T(object):
            def __init__(self):
                self.op = None            # str: 'add' 加入黑名单 / 'del' 移出黑名单
                self.member_openids = None  # list[str],单次最多 20 个

    # POST /v2/groups/{group_openid}/batch_remove_members 群成员批量移除(内邀,30 QPM,单次≤20)
    class setQQGroupBatchRemoveMembers(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = self.data_T()
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['qq_groups'] + '/{group_openid}/batch_remove_members'

        class metadata_T(object):
            def __init__(self):
                self.group_openid = '-1'

        class data_T(object):
            def __init__(self):
                self.member_openids = None          # list[str],单次最多 20 个
                self.add_to_member_blacklist = None  # bool,默认 False

    # ============ QQ 群 ============
    # GET /v2/groups/{group_openid}/members 获取群成员列表(query: cursor,内邀,60 QPM,每页≤30)
    class getQQGroupMembers(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = None
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['qq_groups'] + '/{group_openid}/members'

        class metadata_T(object):
            def __init__(self):
                self.group_openid = '-1'

    # GET /v2/groups/{group_openid}/restrict_chat_setting 查询群禁言状态
    class getQQGroupRestrictChatSetting(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = None
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = (
                sdkAPIRoute['qq_groups']
                + '/{group_openid}/restrict_chat_setting'
            )

        class metadata_T(object):
            def __init__(self):
                self.group_openid = '-1'

    # POST /v2/groups/{group_openid}/restrict_chat_setting 设置成员禁言
    class setQQGroupRestrictChatSetting(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = self.data_T()
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = (
                sdkAPIRoute['qq_groups']
                + '/{group_openid}/restrict_chat_setting'
            )

        class metadata_T(object):
            def __init__(self):
                self.group_openid = '-1'

        class data_T(object):
            def __init__(self):
                self.members = None  # list[SetMemberMuteState]

    # GET /v2/groups/{group_openid}/join_request_list 拉取入群申请
    class getQQGroupJoinRequestList(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = None
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = (
                sdkAPIRoute['qq_groups']
                + '/{group_openid}/join_request_list'
            )

        class metadata_T(object):
            def __init__(self):
                self.group_openid = '-1'

    # POST /v2/groups/{group_openid}/approval_join_request/{member_openid}
    class approveQQGroupJoinRequest(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = self.data_T()
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = (
                sdkAPIRoute['qq_groups']
                + '/{group_openid}/approval_join_request/{member_openid}'
            )

        class metadata_T(object):
            def __init__(self):
                self.group_openid = '-1'
                self.member_openid = '-1'

        class data_T(object):
            def __init__(self):
                self.op = None
                self.join_request_id = None
                self.reject_reason = None
                self.add_to_member_blacklist = None

    # GET /v2/groups/join_approval_strategy 查询自动审批策略
    class getQQJoinApprovalStrategyList(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = None
            self.metadata = None
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['qq_groups'] + '/join_approval_strategy'

    # POST /v2/groups/join_approval_strategy 创建自动审批策略
    class createQQJoinApprovalStrategy(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = self.data_T()
            self.metadata = None
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['qq_groups'] + '/join_approval_strategy'

        class data_T(object):
            def __init__(self):
                self.group_openids = None
                self.group_ids = None
                self.is_enable = None
                self.expire_at = None
                self.remark = None

    # PATCH /v2/groups/join_approval_strategy/{strategy_id}
    class patchQQJoinApprovalStrategy(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = self.data_T()
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = (
                sdkAPIRoute['qq_groups']
                + '/join_approval_strategy/{strategy_id}'
            )

        class metadata_T(object):
            def __init__(self):
                self.strategy_id = '-1'

        class data_T(object):
            def __init__(self):
                self.is_enable = None
                self.expire_at = None
                self.group_action = None
                self.remark = None

    # DELETE /v2/groups/join_approval_strategy/{strategy_id}
    class deleteQQJoinApprovalStrategy(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = None
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = (
                sdkAPIRoute['qq_groups']
                + '/join_approval_strategy/{strategy_id}'
            )

        class metadata_T(object):
            def __init__(self):
                self.strategy_id = '-1'

    # POST /v2/groups/join_approval_strategy/{strategy_id}/execute
    class executeQQJoinApprovalStrategy(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = None
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = (
                sdkAPIRoute['qq_groups']
                + '/join_approval_strategy/{strategy_id}/execute'
            )

        class metadata_T(object):
            def __init__(self):
                self.strategy_id = '-1'

    # POST /v2/groups/join_approval_strategy/{strategy_id}/whitelist_users
    class updateQQJoinApprovalStrategyWhitelist(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = self.data_T()
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = (
                sdkAPIRoute['qq_groups']
                + '/join_approval_strategy/{strategy_id}/whitelist_users'
            )

        class metadata_T(object):
            def __init__(self):
                self.strategy_id = '-1'

        class data_T(object):
            def __init__(self):
                self.op = None
                self.whitelist_users = None

    class sendQQMessage(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = self.data_T()
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['qq_groups'] + '/{group_openid}/messages'

        class metadata_T(object):
            def __init__(self):
                self.group_openid = '-1'

        class data_T(object):
            def __init__(self):
                self.content = None     # str
                self.media = None       # object
                self.msg_type = 0       # int
                self.markdown = None    # object
                self.keyboard = None    # object
                self.card = None        # object, msg_type=8
                self.ark = None         # object
                self.embed = None       # object
                self.message_reference = None  # object
                self.event_id = None    # str
                self.msg_id = None      # str
                self.msg_seq = None

    class deleteQQMessage(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = None
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['qq_groups'] + '/{group_openid}/messages/{message_id}'

        class metadata_T(object):
            def __init__(self):
                self.group_openid = '-1'
                self.message_id = '-1'
