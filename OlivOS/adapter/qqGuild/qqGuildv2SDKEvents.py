# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/qqGuildv2SDKEvents.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   入站事件分派、Interaction ACK 与去重
'''


from . import qqGuildv2SDKCommon as _common


@_common._restore_qqguildv2_metadata
def _record_unhandled_qq_event(bot_hash, event_type, event_id, event_data):
    # 对不上 OlivOS 标准事件的平台事件留在 SDK 层:进 bot 维度的环形缓存。
    try:
        with _common.sdkUnhandledEventLock:
            event_deque = _common.sdkUnhandledEventInfo.setdefault(
                str(bot_hash),
                _common.deque(maxlen=_common._policy.sdkUnhandledEventMaxSize)
            )
            event_deque.append({
                'time': int(_common.time.time()),
                'event_type': str(event_type),
                'event_id': None if event_id is None else str(event_id),
                'data': _common.copy.deepcopy(event_data)
            })
    except Exception:
        _common.traceback.print_exc()


@_common._restore_qqguildv2_metadata
def _get_qq_interaction_info(event_data):
    if not isinstance(event_data, dict):
        return None, None, None
    interaction_id = event_data.get('id', None)
    if not isinstance(interaction_id, str) or interaction_id == '':
        interaction_id = None
    interaction_data = event_data.get('data', None)
    if not isinstance(interaction_data, dict):
        interaction_data = {}
    interaction_type = event_data.get('type', None)
    if interaction_type is None:
        interaction_type = interaction_data.get('type', None)
    return interaction_id, interaction_type, interaction_data.get('resolved', None)


@_common._restore_qqguildv2_metadata
def _get_qq_message_dedupe_scope(event_type):
    if event_type in ('GROUP_AT_MESSAGE_CREATE', 'GROUP_MESSAGE_CREATE'):
        return 'qq_group_message'
    if event_type in ('AT_MESSAGE_CREATE', 'MESSAGE_CREATE'):
        return 'guild_channel_message'
    return str(event_type)


@_common._restore_qqguildv2_metadata
def _get_qq_event_dedupe_keys(bot_id, event_type, event_data, payload_id=None):
    if not isinstance(event_data, dict):
        return []
    bot_key = str(bot_id)
    has_payload_id = payload_id is not None and str(payload_id) != ''
    keys = []
    if event_type in _common.qqMessageEventTypes:
        scope = _common._get_qq_message_dedupe_scope(event_type)
        if has_payload_id:
            keys.append((bot_key, 'payload_id', str(payload_id)))
        event_data_id = event_data.get('id', None)
        if event_data_id is not None and str(event_data_id) != '':
            keys.append((bot_key, 'message_id', scope, str(event_data_id)))
        scene_ext = _common._parse_qq_message_scene_ext(
            event_data.get('message_scene', None)
        )
        event_data_index = scene_ext.get('msg_idx', '')
        if event_data_index is not None and str(event_data_index) != '':
            keys.append((bot_key, 'msg_idx', scope, str(event_data_index)))
    elif event_type == 'GROUP_JOIN_REQUEST':
        event_data_id = event_data.get('join_request_id', None)
        if event_data_id is not None and str(event_data_id) != '':
            if has_payload_id:
                keys.append((bot_key, 'payload_id', str(payload_id)))
            keys.append((
                bot_key,
                'GROUP_JOIN_REQUEST',
                str(event_data_id),
                str(event_data.get('group_openid', ''))
            ))
    elif event_type == 'INTERACTION_CREATE':
        event_data_id, interaction_type, resolved = _common._get_qq_interaction_info(event_data)
        if (
            event_data_id is not None
            and str(event_data_id) != ''
            and interaction_type in [11, 12]
            and (interaction_type != 11 or isinstance(resolved, dict))
        ):
            keys.append((bot_key, 'INTERACTION_CREATE', str(event_data_id), ''))
    elif has_payload_id:
        keys.append((bot_key, 'payload_id', str(payload_id)))
    return keys


@_common._restore_qqguildv2_metadata
def _get_qq_event_dedupe_key(bot_id, event_type, event_data, payload_id=None):
    keys = _common._get_qq_event_dedupe_keys(
        bot_id,
        event_type,
        event_data,
        payload_id=payload_id
    )
    return keys[0] if len(keys) > 0 else None


@_common._restore_qqguildv2_metadata
def _normalize_qq_dedupe_keys(dedupe_keys):
    if dedupe_keys is None:
        return []
    if isinstance(dedupe_keys, tuple):
        if len(dedupe_keys) > 0 and isinstance(dedupe_keys[0], tuple):
            return [key for key in dedupe_keys if key is not None]
        return [dedupe_keys]
    if isinstance(dedupe_keys, (list, set)):
        return [key for key in dedupe_keys if key is not None]
    return [dedupe_keys]


@_common._restore_qqguildv2_metadata
def _check_and_record_qq_event_dedupe(cache, lock, dedupe_keys, now=None):
    key_list = _common._normalize_qq_dedupe_keys(dedupe_keys)
    if len(key_list) == 0:
        return False
    if now is None:
        now = _common.time.monotonic()
    with lock:
        expired_keys = [
            cache_key
            for cache_key, expires_at in cache.items()
            if expires_at <= now
        ]
        for cache_key in expired_keys:
            cache.pop(cache_key, None)
        is_duplicate = False
        for key in key_list:
            expires_at = cache.get(key, None)
            if expires_at is not None and expires_at > now:
                is_duplicate = True
                break
        new_expires_at = now + _common._policy.qqEventDedupeTTL
        for key in key_list:
            if key not in cache:
                cache[key] = new_expires_at
        overflow_size = len(cache) - _common._policy.qqEventDedupeMaxSize
        if overflow_size > 0:
            oldest_items = sorted(
                cache.items(),
                key=_common._restore_qqguildv2_metadata(lambda cache_item: cache_item[1])
            )[:overflow_size]
            for cache_key, _ in oldest_items:
                cache.pop(cache_key, None)
    return is_duplicate


@_common._restore_qqguildv2_metadata
def _is_qq_event_duplicate(dedupe_keys, now=None):
    return _common._check_and_record_qq_event_dedupe(
        _common.qqEventDedupeCache,
        _common.qqEventDedupeLock,
        dedupe_keys,
        now=now
    )


@_common._restore_qqguildv2_metadata
def _set_qq_group_member_event(
    target_event,
    event_data,
    flag_increase,
    operator_id,
    user_id,
    action
):
    target_event.active = True
    if flag_increase:
        target_event.plugin_info['func_type'] = 'group_member_increase'
        target_event.data = target_event.group_member_increase(
            str(event_data.get('group_openid', '')),
            str(operator_id),
            str(user_id),
            action=action
        )
    else:
        target_event.plugin_info['func_type'] = 'group_member_decrease'
        target_event.data = target_event.group_member_decrease(
            str(event_data.get('group_openid', '')),
            str(operator_id),
            str(user_id),
            action=action
        )
    target_event.data.extend = {
        'flag_from_qq': True,
        'timestamp': event_data.get('timestamp', None)
    }


@_common._restore_qqguildv2_metadata
def _get_qq_join_request_comment(event_data):
    if not isinstance(event_data, dict):
        return ''
    verify_info = event_data.get('verify_info', None)
    if not isinstance(verify_info, dict):
        return ''
    verify_message = verify_info.get('verify_message', None)
    if isinstance(verify_message, str) and verify_message != '':
        return verify_message
    review_qa_list = verify_info.get('review_qa_list', None)
    if not isinstance(review_qa_list, list):
        return ''
    comment_lines = []
    for review_qa in review_qa_list:
        if not isinstance(review_qa, dict):
            continue
        question = review_qa.get('question', '')
        answer = review_qa.get('answer', '')
        comment_lines.append('%s: %s' % (str(question), str(answer)))
    return '\n'.join(comment_lines)


@_common._restore_qqguildv2_metadata
def _make_qq_join_request_flag(group_openid, member_openid, join_request_id):
    return _common.json.dumps(
        {
            'group_openid': None if group_openid is None else str(group_openid),
            'member_openid': None if member_openid is None else str(member_openid),
            'join_request_id': (
                None if join_request_id is None else str(join_request_id)
            )
        },
        ensure_ascii=False,
        separators=(',', ':')
    )


@_common._restore_qqguildv2_metadata
def _parse_qq_join_request_flag(flag):
    if isinstance(flag, dict):
        flag_data = flag
    else:
        try:
            flag_data = _common.json.loads(str(flag))
        except (TypeError, ValueError):
            return None
    if not isinstance(flag_data, dict):
        return None
    result = {}
    for field_name in ['group_openid', 'member_openid', 'join_request_id']:
        field_value = flag_data.get(field_name, None)
        if field_value is None or str(field_value) == '':
            return None
        result[field_name] = str(field_value)
    return result


def _handle_qq_bot_membership(target_event, plugin_event_bot_hash):
    event_data = target_event.sdk_event.payload.data.d
    operator_openid = str(event_data.get('op_member_openid', ''))
    flag_increase = target_event.sdk_event.payload.data.t == 'GROUP_ADD_ROBOT'
    union_group_openid = event_data.get('union_group_openid', None)
    union_group_clean = (
        union_group_openid.strip()
        if isinstance(union_group_openid, str) and union_group_openid.strip() != ''
        else None
    )
    event_stamp = _common._parse_qq_message_timestamp(event_data.get('timestamp', None), default=0)
    if flag_increase and event_data.get('group_openid'):
        gid = str(event_data['group_openid'])
        _common._clear_qq_group_removed_state(plugin_event_bot_hash, gid, joined_at=event_stamp)
        if event_stamp <= 0 or not _common._is_qq_group_sync_superseded(plugin_event_bot_hash, gid, event_stamp):
            group_fields = {'union_group_openid': union_group_clean} if union_group_clean is not None else {}
            _common.qqStore.touch_group(plugin_event_bot_hash, gid, **group_fields)
            _common._clear_qq_group_suspect_state(plugin_event_bot_hash, gid)
            _common._clear_qq_group_backoff_for_group(plugin_event_bot_hash, gid)
    if not flag_increase:
        # 机器人退群/被移出群:清掉整个群的成员缓存(零成本)。
        _common._qq_group_member_cache_clear_group(
            plugin_event_bot_hash,
            event_data.get('group_openid', None),
            removed_at=event_stamp or None
        )
    _common._set_qq_group_member_event(
        target_event,
        event_data,
        flag_increase,
        operator_openid,
        target_event.base_info['self_id'],
        'invite' if flag_increase else 'kick_me'
    )
    if union_group_clean is not None:
        target_event.data.extend['union_group_openid'] = union_group_clean
    return event_data


def _handle_qq_member_change(target_event, plugin_event_bot_hash):
    event_data = target_event.sdk_event.payload.data.d
    member_openid = str(event_data.get('member_openid', ''))
    flag_increase = target_event.sdk_event.payload.data.t == 'GROUP_MEMBER_ADD'
    tmp_group_openid = event_data.get('group_openid', None)
    union_group_openid = event_data.get('union_group_openid', None)
    union_group_clean = (
        union_group_openid.strip()
        if isinstance(union_group_openid, str) and union_group_openid.strip() != ''
        else None
    )
    if tmp_group_openid is not None and str(tmp_group_openid) != '' and union_group_clean is not None:
        _common.qqStore.touch_group(
            plugin_event_bot_hash,
            str(tmp_group_openid),
            union_group_openid=union_group_clean
        )
    member_stamp = _common._parse_qq_message_timestamp(event_data.get('timestamp', None), default=0)
    if flag_increase:
        # Tier 1(1 QPM):入群事件只带 member_openid,先占位登记
        # (username=None 标记待补全),再后台调单成员接口补全。
        _common._record_qq_member_event_order(
            plugin_event_bot_hash,
            tmp_group_openid,
            member_openid,
            member_stamp,
            'add'
        )
        _common._qq_group_member_cache_record(
            plugin_event_bot_hash,
            tmp_group_openid,
            member_openid,
            union_openid=event_data.get('union_openid', None)
        )
        if (member_openid != '' and tmp_group_openid is not None
                and not _common._check_qq_group_api_denied(plugin_event_bot_hash, 'group_member_info')):
            _common._enqueue_qq_group_tier1(
                plugin_event_bot_hash,
                _common.bot_info_T(
                    id=target_event.sdk_event.base_info['self_id'],
                    access_token=target_event.sdk_event.base_info['token'],
                    model=target_event.platform.get('model', 'default')
                ),
                tmp_group_openid,
                member_openid
            )
    else:
        # GROUP_MEMBER_REMOVE 直接删缓存即可,不需要补全(零成本)。
        _common._qq_group_member_cache_remove_member(
            plugin_event_bot_hash,
            tmp_group_openid,
            member_openid,
            removed_at=member_stamp or int(_common.time.time())
        )
    _common._set_qq_group_member_event(
        target_event,
        event_data,
        flag_increase,
        member_openid,
        member_openid,
        'approve' if flag_increase else 'leave'
    )
    if union_group_clean is not None:
        target_event.data.extend['union_group_openid'] = union_group_clean
    return event_data


@_common._restore_qqguildv2_metadata
def _handle_qq_member_role_change(target_event, event_data, plugin_event_bot_hash):
    """处理 2026-12-11 GROUP_MEMBER_ROLE_CHANGE：同步角色/权限/被动档位并投递 group_admin。"""
    if not isinstance(event_data, dict):
        return event_data
    group_openid = event_data.get('group_openid', None)
    member_openid = event_data.get('member_openid', None)
    member_role = event_data.get('member_role', None)
    if (
        group_openid is None or str(group_openid) == ''
        or member_openid is None or str(member_openid) == ''
        or member_role not in ('member', 'admin', 'owner')
    ):
        return event_data
    gid = str(group_openid)
    mid = str(member_openid)
    op_raw = event_data.get('op_member_openid', None)
    operator_id = None if op_raw is None or str(op_raw) == '' else str(op_raw)
    bot_hash_str = str(plugin_event_bot_hash)
    parsed_perms = _common._normalize_qq_admin_permissions(event_data.get('admin_permissions', None))
    with _common.sdkSubSelfOpenInfoLock:
        self_openid = _common.sdkSubSelfOpenInfo.get(bot_hash_str, None)
    if self_openid is not None and str(self_openid) != '':
        is_self = (mid == str(self_openid))
    elif parsed_perms:
        # 仅机器人自身角色变更携带非空管理员权限快照，顺带零请求记住自身 openid。
        is_self = True
        _common._record_qq_bot_self_open_id(
            bot_hash_str,
            mid,
            appid=target_event.sdk_event.base_info['self_id'],
            group_openid=gid,
            source='event',
        )
    else:
        is_self = None
    observed_at = _common._parse_qq_message_timestamp(event_data.get('timestamp', None), default=0) or None
    _common._apply_qq_member_role_cache_update(
        bot_hash_str,
        gid,
        mid,
        member_role,
        timestamp=observed_at,
    )
    if is_self is True:
        _common._sync_qq_group_bot_state(
            bot_hash_str,
            gid,
            member_role=member_role,
            admin_permissions=event_data.get('admin_permissions', None) if parsed_perms else None,
            observed_at=observed_at,
            update_passive_limit=True,
            allow_empty_permissions=(member_role == 'member'),
        )
    elif is_self is None:
        # 未知是否为自身时同时作废持久化与内存中的角色/权限快照，避免读回旧权限或旧档位。
        _common._invalidate_qq_group_bot_state(bot_hash_str, gid, observed_at=observed_at)
    target_event.active = True
    target_event.plugin_info['func_type'] = 'group_admin'
    target_event.data = target_event.group_admin(gid, mid)
    target_event.data.action = 'set' if member_role in ('admin', 'owner') else 'unset'
    target_event.data.operator_id = operator_id
    target_event.data.extend = {
        'flag_from_qq': True,
        'flag_from_direct': False,
        'group_id': gid,
        'operator_id': operator_id,
        'timestamp': event_data.get('timestamp', None),
        'member_role': member_role,
        'previous_member_role': event_data.get('previous_member_role', None),
        'admin_permissions': (
            parsed_perms
            if parsed_perms is not None and (len(parsed_perms) > 0 or member_role == 'member')
            else ({} if member_role == 'member' else None)
        ),
        'raw_admin_permissions': _common.copy.deepcopy(event_data.get('admin_permissions', None)),
        'is_self': is_self,
    }
    return event_data


@_common._restore_qqguildv2_metadata
def _resolve_qq_interaction_scene(event_data, resolved=None):
    scene = event_data.get('scene', None)
    if scene not in ['group', 'c2c', 'guild']:
        chat_type = event_data.get('chat_type', None)
        if chat_type == 1:
            scene = 'group'
        elif chat_type == 2:
            scene = 'c2c'
        elif chat_type == 0 or event_data.get('channel_id', None):
            scene = 'guild'
        elif event_data.get('group_openid', None):
            scene = 'group'
        elif event_data.get('user_openid', None):
            scene = 'c2c'
    user_id, group_id, host_id, chat_type, chat_id = None, None, None, None, None
    if scene == 'group':
        user_id = event_data.get('group_member_openid', None)
        group_id = event_data.get('group_openid', None)
        chat_type, chat_id = 'qq_group', group_id
    elif scene == 'c2c':
        user_id = event_data.get('user_openid', None)
        chat_type, chat_id = 'qq_private', user_id
    elif scene == 'guild':
        if isinstance(resolved, dict):
            user_id = resolved.get('user_id', None)
        group_id = event_data.get('channel_id', None)
        host_id = event_data.get('guild_id', None)
        chat_type, chat_id = 'guild_channel', group_id
    return scene, user_id, group_id, host_id, chat_type, chat_id


@_common._restore_qqguildv2_metadata
def _set_qq_platform_event(target_event, event_type, event_data, extra_extend=None):
    """将无专属 OlivOS 标准事件映射的平台事件统一推送为 platform_event。"""
    data_dict = event_data if isinstance(event_data, dict) else {}

    def _clean_id(value):
        if value is None:
            return None
        text = str(value).strip()
        return text if text != '' else None

    def _first_id(*values):
        for val in values:
            cleaned = _clean_id(val)
            if cleaned is not None:
                return cleaned
        return None

    group_id = None
    host_id = None
    user_id = None
    operator_id = None
    flag_from_qq = False
    flag_from_direct = False

    if event_type in (
        'GROUP_BOT_PROACTIVE_MSG_CHANGE',
        'GROUP_BOT_RECV_SCOPE_CHANGE',
        'GROUP_BOT_PERMISSION_CHANGE',
    ):
        group_id = _clean_id(data_dict.get('group_openid', None))
        user_id = _clean_id(data_dict.get('bot_openid', None))
        operator_id = _clean_id(data_dict.get('op_member_openid', None))
        flag_from_qq = True
    elif event_type in ('C2C_MSG_RECEIVE', 'C2C_MSG_REJECT', 'FRIEND_DEL'):
        user_id = _first_id(data_dict.get('openid', None), data_dict.get('user_openid', None))
        flag_from_qq = True
        flag_from_direct = True
    elif event_type == 'INTERACTION_CREATE':
        _, _, resolved = _common._get_qq_interaction_info(data_dict)
        scene, u_id, g_id, h_id, _, _ = _common._resolve_qq_interaction_scene(data_dict, resolved=resolved)
        user_id = _clean_id(u_id)
        group_id = _clean_id(g_id)
        host_id = _clean_id(h_id)
        flag_from_qq = scene in ('group', 'c2c')
        flag_from_direct = scene == 'c2c'
    elif event_type in ('GUILD_CREATE', 'GUILD_UPDATE', 'GUILD_DELETE'):
        host_id = _first_id(data_dict.get('id', None), data_dict.get('guild_id', None))
        user_id = _clean_id(data_dict.get('owner_id', None))
        operator_id = _clean_id(data_dict.get('op_user_id', None))
    elif event_type in ('CHANNEL_CREATE', 'CHANNEL_UPDATE', 'CHANNEL_DELETE'):
        host_id = _clean_id(data_dict.get('guild_id', None))
        group_id = _first_id(data_dict.get('id', None), data_dict.get('channel_id', None))
        user_id = _clean_id(data_dict.get('owner_id', None))
        operator_id = _clean_id(data_dict.get('op_user_id', None))
    else:
        host_id = _clean_id(data_dict.get('guild_id', None))
        group_id = _first_id(data_dict.get('group_openid', None), data_dict.get('channel_id', None))
        user_obj = data_dict.get('user', None)
        author_obj = data_dict.get('author', None)
        user_id = _first_id(
            data_dict.get('user_id', None),
            data_dict.get('openid', None),
            data_dict.get('user_openid', None),
            data_dict.get('member_openid', None),
            data_dict.get('author_id', None),
            user_obj.get('id', None) if isinstance(user_obj, dict) else None,
            author_obj.get('id', None) if isinstance(author_obj, dict) else None,
        )
        operator_id = _first_id(
            data_dict.get('op_member_openid', None),
            data_dict.get('op_user_id', None),
        )
        flag_from_qq = _clean_id(data_dict.get('group_openid', None)) is not None

    target_event.active = True
    target_event.plugin_info['func_type'] = 'platform_event'
    target_event.data = target_event.platform_event(
        str(event_type),
        raw_data=_common.copy.deepcopy(data_dict),
        group_id=group_id,
        host_id=host_id,
        user_id=user_id,
        operator_id=operator_id,
    )
    extend = {
        'flag_from_qq': flag_from_qq,
        'flag_from_direct': flag_from_direct,
        'qq_event_type': str(event_type),
    }
    if group_id is not None:
        extend['group_id'] = group_id
    if host_id is not None:
        extend['host_group_id'] = host_id
    if operator_id is not None:
        extend['operator_id'] = operator_id
    if isinstance(extra_extend, dict):
        extend.update(extra_extend)
    target_event.data.extend = extend


@_common._restore_qqguildv2_metadata
def _handle_qq_bot_state_change_event(target_event, event_type, event_data, plugin_event_bot_hash):
    """处理 2026-12-11 的 3 类机器人状态/权限变更事件：同步本地缓存并推送 platform_event。"""
    _common._record_unhandled_qq_event(
        plugin_event_bot_hash,
        event_type,
        target_event.sdk_event.payload.data.id,
        event_data
    )
    data_dict = event_data if isinstance(event_data, dict) else {}
    group_openid = data_dict.get('group_openid', None)
    observed_at = _common._parse_qq_message_timestamp(data_dict.get('timestamp', None), default=0) or None
    extra_extend = {
        'bot_openid': data_dict.get('bot_openid', None),
        'timestamp': data_dict.get('timestamp', None),
    }
    if event_type == 'GROUP_BOT_PROACTIVE_MSG_CHANGE':
        extra_extend['allow_proactive_msg'] = data_dict.get('allow_proactive_msg', None)
        extra_extend['previous_allow_proactive_msg'] = data_dict.get('previous_allow_proactive_msg', None)
    elif event_type == 'GROUP_BOT_RECV_SCOPE_CHANGE':
        recv_setting = data_dict.get('recv_msg_setting', None)
        if group_openid is not None and str(group_openid) != '':
            _common._sync_qq_group_bot_state(
                plugin_event_bot_hash,
                group_openid,
                recv_msg_setting=recv_setting,
                observed_at=observed_at,
                update_passive_limit=False,
            )
        extra_extend['recv_msg_setting'] = recv_setting
        extra_extend['previous_recv_msg_setting'] = data_dict.get('previous_recv_msg_setting', None)
    elif event_type == 'GROUP_BOT_PERMISSION_CHANGE':
        raw_changes = data_dict.get('changes', None)
        parsed_delta = _common._normalize_qq_admin_permissions(raw_changes)
        if group_openid is not None and str(group_openid) != '':
            _common._sync_qq_group_bot_state(
                plugin_event_bot_hash,
                group_openid,
                admin_permission_changes=raw_changes,
                observed_at=observed_at,
                update_passive_limit=False,
            )
        extra_extend['changes'] = _common.copy.deepcopy(raw_changes)
        extra_extend['admin_permissions_delta'] = parsed_delta
    _common._set_qq_platform_event(target_event, event_type, data_dict, extra_extend=extra_extend)


def _handle_qq_join_request(target_event, event_data, plugin_event_bot_hash):
    group_openid = event_data.get('group_openid', None)
    member_openid = event_data.get('member_openid', None)
    join_request_id = event_data.get('join_request_id', None)
    if all(
        field_value is not None and str(field_value) != ''
        for field_value in [group_openid, member_openid, join_request_id]
    ):
        group_openid = str(group_openid)
        member_openid = str(member_openid)
        _common._register_qq_user_info(
            plugin_event_bot_hash,
            {
                'member_openid': member_openid,
                'union_openid': event_data.get('union_openid', None),
                'username': event_data.get('username', None),
                'bot': event_data.get('bot', None)
            },
            chat_type='qq_join_request',
            chat_id=group_openid
        )
        target_event.active = True
        target_event.plugin_info['func_type'] = 'group_add_request'
        target_event.data = target_event.group_add_request(
            group_openid,
            member_openid,
            _common._get_qq_join_request_comment(event_data)
        )
        target_event.data.flag = _common._make_qq_join_request_flag(
            group_openid,
            member_openid,
            join_request_id
        )
        target_event.data.extend = {
            'flag_from_qq': True,
            'flag_from_direct': False,
            'group_id': group_openid,
            'host_group_id': None,
            'qq_apply_source': event_data.get('apply_source', None),
            'qq_invited_by': event_data.get('invited_by', None),
            'qq_auto_approved': _common.copy.deepcopy(
                event_data.get('auto_approved', None)
            )
        }


def _handle_qq_friend_add(target_event, event_data, plugin_event_bot_hash):
    user_openid = event_data.get('openid', None)
    if user_openid is not None and str(user_openid) != '':
        tmp_friend_user = {'user_openid': str(user_openid)}
        if isinstance(event_data.get('author', None), dict):
            tmp_friend_user.update(event_data['author'])
        _common._register_qq_user_info(
            plugin_event_bot_hash,
            tmp_friend_user,
            chat_type='qq_private',
            chat_id=str(user_openid)
        )
        target_event.active = True
        target_event.plugin_info['func_type'] = 'friend_add'
        target_event.data = target_event.friend_add(str(user_openid))
        target_event.data.extend = {
            'flag_from_qq': True,
            'flag_from_direct': True,
            'timestamp': event_data.get('timestamp', None),
            'qq_scene': event_data.get('scene', None),
            'qq_scene_param': event_data.get('scene_param', None),
            'qq_author': _common.copy.deepcopy(event_data.get('author', None)),
            'qq_event_data': _common.copy.deepcopy(event_data)
        }


def _record_qq_message(target_event, bot_hash, chat_type, chat_id, event_data, author, sender_id, self_ids):
    # 戳一戳是通知，但仍使用原消息的 d.id、会话和被动回复额度。
    origin = _common._register_qq_passive_origin(
        bot_hash, chat_type, chat_id, event_data, author, sender_id, self_ids
    )
    if origin is not None:
        target_event._qq_passive_source = ((bot_hash, event_data['id']), origin)
    data = target_event.data
    message_obj = getattr(data, 'message_sdk', None)
    _common._register_qq_rx_message(
        bot_hash, chat_type, chat_id, event_data.get('id'),
        message_obj=message_obj,
        content=event_data.get('content') if message_obj is None else None,
        raw_content=event_data.get('content'),
        sender_id=sender_id,
        sender_name=data.sender['nickname'] if message_obj is not None else author.get('username'),
        timestamp=event_data.get('timestamp'),
        msg_idx=data.extend.get('qq_msg_idx'),
        passive_origin=origin,
    )


def _handle_qq_poke(target_event, event_type, event_data, bot_hash):
    nudge = event_data.get('nudge')
    if not isinstance(nudge, dict):
        return
    direct = event_type == 'C2C_MESSAGE_CREATE'
    group_id = None if direct else event_data.get('group_openid') or event_data.get('group_id')
    if not direct and (not isinstance(group_id, str) or not group_id.strip()):
        return
    sender = nudge.get('from')
    receiver = nudge.get('to')
    if not isinstance(sender, dict) or not isinstance(receiver, dict):
        return
    id_key = 'user_openid' if direct else 'member_openid'
    sender_id = sender.get(id_key) or sender.get('id')
    target_id = receiver.get(id_key) or receiver.get('id')
    if not all(isinstance(value, str) and value.strip() for value in (sender_id, target_id)):
        return

    # 插件用 target_id == self_id 判断戳自己。保留 qq_nudge 中未经转换的双方 OpenID。
    self_id = target_event.base_info['self_id']
    self_ids = {self_id}
    user_id = sender_id
    extend = _common._get_qq_message_event_extend(event_type, event_data, face_data=[])
    extend.update({'flag_from_qq': True, 'flag_from_direct': direct, 'reply_msg_id': event_data.get('id')})
    if bot_hash in _common.sdkSubSelfInfo:
        extend['sub_self_id'] = str(_common.sdkSubSelfInfo[bot_hash])
        self_ids.add(extend['sub_self_id'])
    if direct:
        # C2CNudgeUser 没有 is_you，单聊入站的接收方就是当前机器人。
        target_id = self_id
        chat_type, chat_id = 'qq_private', sender_id
    else:
        chat_type, chat_id = 'qq_group', group_id
        extend.update({'group_id': group_id, 'host_group_id': None})
        if receiver.get('is_you') is True or sender.get('is_you') is True:
            self_openid = target_id if receiver.get('is_you') is True else sender_id
            _common._record_qq_bot_self_open_id(bot_hash, self_openid, appid=self_id, group_openid=group_id)
        else:
            with _common.sdkSubSelfOpenInfoLock:
                self_openid = _common.sdkSubSelfOpenInfo.get(bot_hash)
        if self_openid:
            extend['sub_self_open_id'] = self_openid
            self_ids.add(self_openid)
        # bot 也可能指群内其他机器人，不能用它代替 is_you。
        if receiver.get('is_you', target_id in self_ids) is True:
            target_id = self_id
        if sender.get('is_you', sender_id in self_ids) is True:
            user_id = self_id
        union_group = event_data.get('union_group_openid')
        group_fields = {'union_group_openid': union_group} if union_group else {}
        _common.qqStore.touch_group(bot_hash, group_id, **group_fields)
        _common._clear_qq_group_suspect_state(bot_hash, group_id)

    target_event.active = True
    target_event.plugin_info['func_type'] = 'poke'
    target_event.data = target_event.poke(user_id, target_id, group_id=group_id)
    target_event.data.message_id = event_data.get('id')
    target_event.data.extend = extend
    author = event_data.get('author')
    if isinstance(author, dict):
        sender = {**author, **sender}
    _common._register_qq_user_info(bot_hash, sender, chat_type=chat_type, chat_id=chat_id)
    _common._attach_qq_user_event_fields(target_event, sender, sender_id, event_data, flag_group=not direct)
    _record_qq_message(target_event, bot_hash, chat_type, chat_id, event_data, sender, sender_id, self_ids)


def _handle_qq_group_message(target_event, event_type, event_data, plugin_event_bot_hash):
    author = event_data.get('author', {})
    # 群 AT 事件会移除机器人自身的 @，但保留其后的前导空格。
    message_obj, face_data = _common._build_incoming_message_obj(
        target_event,
        event_data,
        plugin_event_bot_hash,
        'qqGuildv2_string',
        strip_before_check=(event_type == 'GROUP_AT_MESSAGE_CREATE')
    )
    if message_obj.active:
        # QQ 新版事件使用 group_openid/member_openid，保留旧字段作为兼容回退。
        group_openid = event_data.get(
            'group_openid',
            event_data.get('group_id', None)
        )
        if group_openid is not None and str(group_openid) != '':
            group_fields = {}
            union_group_openid = event_data.get('union_group_openid', None)
            if isinstance(union_group_openid, str) and union_group_openid.strip() != '':
                group_fields['union_group_openid'] = union_group_openid.strip()
            _common.qqStore.touch_group(
                plugin_event_bot_hash, str(group_openid), **group_fields
            )
            _common._clear_qq_group_suspect_state(plugin_event_bot_hash, group_openid)
            tmp_bot_hash_str = str(plugin_event_bot_hash)
            if (
                tmp_bot_hash_str not in _common.sdkQQGroupCalibrationBotInfo
                and not _common._check_qq_group_api_denied(tmp_bot_hash_str, 'group_member_list')
            ):
                _common._register_qq_group_bot_for_calibration(
                    tmp_bot_hash_str,
                    _common.bot_info_T(
                        id=target_event.sdk_event.base_info['self_id'],
                        access_token=target_event.sdk_event.base_info['token'],
                        model=target_event.platform.get('model', 'default')
                    )
                )
        # 解析机器人自身 openid,供 mentions 回填时排除自身条目。
        sub_self_open_id = _common._get_qq_group_self_open_id(
            plugin_event_bot_hash,
            group_openid,
            _common.bot_info_T(
                id=target_event.sdk_event.base_info['self_id'],
                access_token=target_event.sdk_event.base_info['token'],
                model=target_event.platform.get('model', 'default')
            )
        )
        tmp_self_ids = {str(target_event.sdk_event.base_info['self_id'])}
        if plugin_event_bot_hash in _common.sdkSubSelfInfo:
            tmp_self_ids.add(str(_common.sdkSubSelfInfo[plugin_event_bot_hash]))
        if sub_self_open_id is not None:
            tmp_self_ids.add(str(sub_self_open_id))
        # 发送者与被 @ 用户进用户信息缓存(昵称/角色/union_openid 等)。
        # 角色仅在本条载荷明确携带时更新,缺省不得把缓存里的 admin/owner 冲成 member。
        tmp_author_role = author.get('member_role', None)
        if tmp_author_role not in ['member', 'admin', 'owner']:
            tmp_author_role = None
        _common._register_qq_user_info(
            plugin_event_bot_hash,
            author,
            role=tmp_author_role,
            chat_type='qq_group',
            chat_id=group_openid
        )
        _common._register_qq_user_info_from_mentions(
            plugin_event_bot_hash,
            event_data.get('mentions', None),
            chat_type='qq_group',
            chat_id=group_openid,
            exclude_ids=tmp_self_ids
        )
        _common._apply_qq_message_mentions(
            message_obj,
            event_data.get('mentions', None),
            self_ids=tmp_self_ids,
            flag_backfill=True,
            bot_hash=plugin_event_bot_hash
        )
        reference_message_id = _common._get_qq_reference_message_id(
            plugin_event_bot_hash,
            'qq_group',
            group_openid,
            event_data
        )
        _common._apply_qq_message_reference(message_obj, reference_message_id)
        member_openid = author.get(
            'member_openid',
            author.get('id', None)
        )
        target_event.active = True
        target_event.plugin_info['func_type'] = 'group_message'
        target_event.data = target_event.group_message(
            str(group_openid),
            str(member_openid),
            message_obj,
            'group'
        )
        _common._apply_incoming_message_payload(target_event, message_obj, event_data)
        _common._apply_incoming_sender(
            target_event,
            member_openid,
            _common._get_qq_author_name_cached(
                plugin_event_bot_hash, author, member_openid
            ),
            _common._get_qq_sender_role(author),
            card=_common._get_qq_group_member_card(
                plugin_event_bot_hash,
                author,
                event_data.get(
                    'group_openid', event_data.get('group_id', None)
                ),
                member_openid
            )
        )
        target_event.data.host_id = None
        target_event.data.extend['group_id'] = str(group_openid)
        target_event.data.extend['host_group_id'] = None
        target_event.data.extend['flag_from_direct'] = False
        target_event.data.extend['flag_from_qq'] = True
        target_event.data.extend['reply_msg_id'] = event_data.get('id', None)
        target_event.data.extend.update(
            _common._get_qq_message_event_extend(event_type, event_data, face_data)
        )
        _common._attach_qq_user_event_fields(
            target_event, author, member_openid, event_data, flag_group=True
        )
        if plugin_event_bot_hash in _common.sdkSubSelfInfo:
            target_event.data.extend['sub_self_id'] = str(_common.sdkSubSelfInfo[plugin_event_bot_hash])
        if sub_self_open_id is not None:
            target_event.data.extend['sub_self_open_id'] = sub_self_open_id
        if reference_message_id is not None:
            target_event.data.extend['qq_reference_message_id'] = str(reference_message_id)
        _record_qq_message(
            target_event, plugin_event_bot_hash, 'qq_group', group_openid,
            event_data, author, member_openid, tmp_self_ids,
        )


def _handle_qq_private_message(target_event, event_type, event_data, plugin_event_bot_hash):
    author = event_data.get('author', {})
    message_obj, face_data = _common._build_incoming_message_obj(
        target_event,
        event_data,
        plugin_event_bot_hash,
        'qqGuildv2_string'
    )
    if message_obj.active:
        tmp_self_ids = {str(target_event.sdk_event.base_info['self_id'])}
        if plugin_event_bot_hash in _common.sdkSubSelfInfo:
            tmp_self_ids.add(str(_common.sdkSubSelfInfo[plugin_event_bot_hash]))
        # C2C 新版事件的用户标识为 author.user_openid。
        user_openid = author.get(
            'user_openid',
            author.get('id', None)
        )
        _common._register_qq_user_info(
            plugin_event_bot_hash,
            author,
            chat_type='qq_private',
            chat_id=user_openid
        )
        _common._register_qq_user_info_from_mentions(
            plugin_event_bot_hash,
            event_data.get('mentions', None),
            chat_type='qq_private',
            chat_id=user_openid
        )
        _common._apply_qq_message_mentions(
            message_obj,
            event_data.get('mentions', None),
            self_ids=tmp_self_ids,
            flag_backfill=True,
            bot_hash=plugin_event_bot_hash
        )
        reference_message_id = _common._get_qq_reference_message_id(
            plugin_event_bot_hash,
            'qq_private',
            user_openid,
            event_data
        )
        _common._apply_qq_message_reference(message_obj, reference_message_id)
        target_event.active = True
        target_event.plugin_info['func_type'] = 'private_message'
        target_event.data = target_event.private_message(
            str(user_openid),
            message_obj,
            'friend'
        )
        _common._apply_incoming_message_payload(target_event, message_obj, event_data)
        _common._apply_incoming_sender(
            target_event,
            user_openid,
            _common._get_qq_author_name_cached(
                plugin_event_bot_hash, author, user_openid
            )
        )
        target_event.data.extend['flag_from_direct'] = True
        target_event.data.extend['flag_from_qq'] = True
        target_event.data.extend['reply_msg_id'] = event_data.get('id', None)
        target_event.data.extend.update(
            _common._get_qq_message_event_extend(event_type, event_data, face_data)
        )
        _common._attach_qq_user_event_fields(
            target_event, author, user_openid, event_data, flag_group=False
        )
        if plugin_event_bot_hash in _common.sdkSubSelfInfo:
            target_event.data.extend['sub_self_id'] = str(_common.sdkSubSelfInfo[plugin_event_bot_hash])
        if reference_message_id is not None:
            target_event.data.extend['qq_reference_message_id'] = str(reference_message_id)
        _record_qq_message(
            target_event, plugin_event_bot_hash, 'qq_private', user_openid,
            event_data, author, user_openid, tmp_self_ids,
        )


def _handle_guild_channel_message(target_event, event_type, event_data, plugin_event_bot_hash):
    author = event_data.get('author', {})
    message_obj, face_data = _common._build_incoming_message_obj(
        target_event,
        event_data,
        plugin_event_bot_hash,
        'qqGuild_string',
        strip_leading=True
    )
    if message_obj.active:
        author_id = author.get('id', None)
        tmp_member_obj = event_data.get('member', None)
        tmp_author_role = None
        if isinstance(tmp_member_obj, dict) and isinstance(tmp_member_obj.get('roles', None), list):
            tmp_author_role = _common._get_qq_guild_sender_role(tmp_member_obj)
        _common._register_qq_user_info(
            plugin_event_bot_hash,
            author,
            role=tmp_author_role,
            chat_type='guild_channel',
            chat_id=event_data.get('channel_id', None)
        )
        _common._register_qq_user_info_from_mentions(
            plugin_event_bot_hash,
            event_data.get('mentions', None),
            chat_type='guild_channel',
            chat_id=event_data.get('channel_id', None)
        )
        _common._apply_qq_message_mentions(
            message_obj,
            event_data.get('mentions', None),
            bot_hash=plugin_event_bot_hash
        )
        # 频道消息直接携带 message_reference.message_id,与 OneBot reply 段对齐。
        reference_message_id = _common._get_qq_reference_message_id(
            plugin_event_bot_hash,
            'guild_channel',
            event_data.get('channel_id', None),
            event_data
        )
        _common._apply_qq_message_reference(message_obj, reference_message_id)
        target_event.active = True
        target_event.plugin_info['func_type'] = 'group_message'
        target_event.data = target_event.group_message(
            str(event_data.get('channel_id', '')),
            str(author_id),
            message_obj,
            'group'
        )
        _common._apply_incoming_message_payload(target_event, message_obj, event_data)
        _common._apply_incoming_sender(
            target_event,
            author_id,
            _common._get_qq_author_name(author),
            _common._get_qq_guild_sender_role(event_data.get('member', None))
        )
        target_event.data.host_id = event_data.get('guild_id', None)
        target_event.data.extend['group_id'] = str(event_data.get('channel_id', ''))
        target_event.data.extend['host_group_id'] = str(event_data.get('guild_id', ''))
        target_event.data.extend['flag_from_direct'] = False
        target_event.data.extend['flag_from_qq'] = False
        target_event.data.extend['reply_msg_id'] = event_data.get('id', None)
        target_event.data.extend.update(
            _common._get_qq_message_event_extend(event_type, event_data, face_data)
        )
        if plugin_event_bot_hash in _common.sdkSubSelfInfo:
            target_event.data.extend['sub_self_id'] = str(_common.sdkSubSelfInfo[plugin_event_bot_hash])
        if reference_message_id is not None:
            target_event.data.extend['qq_reference_message_id'] = str(reference_message_id)
        _common._register_qq_rx_message(
            plugin_event_bot_hash,
            'guild_channel',
            event_data.get('channel_id', None),
            event_data.get('id', None),
            message_obj=message_obj,
            raw_content=event_data.get('content', None),
            sender_id=author_id,
            sender_name=target_event.data.sender['nickname'],
            timestamp=event_data.get('timestamp', None),
            channel_id=event_data.get('channel_id', None)
        )


def _handle_guild_private_message(target_event, event_type, event_data, plugin_event_bot_hash):
    author = event_data.get('author', {})
    message_obj, face_data = _common._build_incoming_message_obj(
        target_event,
        event_data,
        plugin_event_bot_hash,
        'qqGuild_string',
        strip_leading=True
    )
    if message_obj.active:
        author_id = author.get('id', None)
        _common._register_qq_user_info(
            plugin_event_bot_hash,
            author,
            chat_type='guild_private',
            chat_id=event_data.get('channel_id', None)
        )
        _common._register_qq_user_info_from_mentions(
            plugin_event_bot_hash,
            event_data.get('mentions', None),
            chat_type='guild_private',
            chat_id=event_data.get('channel_id', None)
        )
        _common._apply_qq_message_mentions(
            message_obj,
            event_data.get('mentions', None),
            bot_hash=plugin_event_bot_hash
        )
        reference_message_id = _common._get_qq_reference_message_id(
            plugin_event_bot_hash,
            'guild_private',
            event_data.get('channel_id', None),
            event_data
        )
        _common._apply_qq_message_reference(message_obj, reference_message_id)
        target_event.active = True
        target_event.plugin_info['func_type'] = 'private_message'
        target_event.data = target_event.private_message(
            str(author_id),
            message_obj,
            'friend'
        )
        _common._apply_incoming_message_payload(target_event, message_obj, event_data)
        _common._apply_incoming_sender(
            target_event,
            author_id,
            _common._get_qq_author_name(author)
        )
        target_event.data.extend['group_id'] = str(event_data.get('channel_id', ''))
        target_event.data.extend['host_group_id'] = str(event_data.get('guild_id', ''))
        target_event.data.extend['flag_from_direct'] = True
        target_event.data.extend['flag_from_qq'] = False
        target_event.data.extend['reply_msg_id'] = event_data.get('id', None)
        target_event.data.extend.update(
            _common._get_qq_message_event_extend(event_type, event_data, face_data)
        )
        if plugin_event_bot_hash in _common.sdkSubSelfInfo:
            target_event.data.extend['sub_self_id'] = str(_common.sdkSubSelfInfo[plugin_event_bot_hash])
        if reference_message_id is not None:
            target_event.data.extend['qq_reference_message_id'] = str(reference_message_id)
        _common._register_qq_rx_message(
            plugin_event_bot_hash,
            'guild_private',
            event_data.get('channel_id', None),
            event_data.get('id', None),
            message_obj=message_obj,
            raw_content=event_data.get('content', None),
            sender_id=author_id,
            sender_name=target_event.data.sender['nickname'],
            timestamp=event_data.get('timestamp', None),
            channel_id=event_data.get('channel_id', None)
        )


def _handle_guild_member_change(target_event, event_data, plugin_event_bot_hash):
    # 频道成员进出 -> OlivOS group_member_increase/decrease(group/host 维度均取 guild_id)
    if not isinstance(event_data, dict):
        event_data = {}
    member_user = event_data.get('user', {})
    if not isinstance(member_user, dict):
        member_user = {}
    member_user_id = str(member_user.get('id', ''))
    member_guild_id = str(event_data.get('guild_id', ''))
    member_operator_id = str(event_data.get('op_user_id', '') or member_user_id)
    _common._register_qq_user_info(
        plugin_event_bot_hash,
        member_user,
        chat_type='guild',
        chat_id=member_guild_id
    )
    flag_increase = target_event.sdk_event.payload.data.t == 'GUILD_MEMBER_ADD'
    target_event.active = True
    if flag_increase:
        target_event.plugin_info['func_type'] = 'group_member_increase'
        target_event.data = target_event.group_member_increase(
            member_guild_id,
            member_operator_id,
            member_user_id,
            host_id=member_guild_id,
            action='approve'
        )
    else:
        target_event.plugin_info['func_type'] = 'group_member_decrease'
        target_event.data = target_event.group_member_decrease(
            member_guild_id,
            member_operator_id,
            member_user_id,
            host_id=member_guild_id,
            action='leave' if member_operator_id == member_user_id else 'kick'
        )
    target_event.data.extend = {
        'flag_from_qq': False,
        'host_group_id': member_guild_id,
        'qq_username': member_user.get('username', None),
        'qq_nick': event_data.get('nick', None),
        'qq_roles': _common.copy.deepcopy(event_data.get('roles', None)),
        'qq_joined_at': event_data.get('joined_at', None)
    }
    return event_data


def _handle_guild_channel_recall(target_event, event_data):
    # 频道消息撤回 -> OlivOS group_message_recall(group 维度取 channel_id)
    if not isinstance(event_data, dict):
        event_data = {}
    deleted_message = event_data.get('message', {})
    if not isinstance(deleted_message, dict):
        deleted_message = {}
    deleted_author = deleted_message.get('author', {})
    if not isinstance(deleted_author, dict):
        deleted_author = {}
    recall_op_user = event_data.get('op_user', {})
    if not isinstance(recall_op_user, dict):
        recall_op_user = {}
    recall_author_id = str(deleted_author.get('id', ''))
    recall_operator_id = str(recall_op_user.get('id', '') or recall_author_id)
    target_event.active = True
    target_event.plugin_info['func_type'] = 'group_message_recall'
    target_event.data = target_event.group_message_recall(
        str(deleted_message.get('channel_id', '')),
        recall_operator_id,
        recall_author_id,
        str(deleted_message.get('id', ''))
    )
    target_event.data.extend = {
        'flag_from_qq': False,
        'flag_from_direct': False,
        'host_group_id': str(deleted_message.get('guild_id', ''))
    }
    return event_data


def _handle_guild_private_recall(target_event, event_data):
    # 频道私信撤回 -> OlivOS private_message_recall
    if not isinstance(event_data, dict):
        event_data = {}
    deleted_message = event_data.get('message', {})
    if not isinstance(deleted_message, dict):
        deleted_message = {}
    deleted_author = deleted_message.get('author', {})
    if not isinstance(deleted_author, dict):
        deleted_author = {}
    target_event.active = True
    target_event.plugin_info['func_type'] = 'private_message_recall'
    target_event.data = target_event.private_message_recall(
        str(deleted_author.get('id', '')),
        str(deleted_message.get('id', ''))
    )
    target_event.data.extend = {
        'flag_from_qq': False,
        'flag_from_direct': True,
        'host_group_id': str(deleted_message.get('guild_id', ''))
    }
    return event_data


def _handle_interaction_button(target_event, event_data, interaction_id, resolved, ack_scheduled, observation):
    # 回调按钮走独立通知,不把 button_data 当成普通消息或指令解析。
    scene, user_id, group_id, host_id, chat_type, chat_id = _common._resolve_qq_interaction_scene(
        event_data,
        resolved=resolved,
    )
    target_event.active = True
    target_event.plugin_info['func_type'] = 'button_click'
    target_event.data = target_event.button_click(
        user_id,
        button_id=resolved.get('button_id', None),
        button_data=resolved.get('button_data', None),
        group_id=group_id,
        host_id=host_id,
        message_id=resolved.get('message_id', None)
    )
    payload_id = target_event.sdk_event.payload.data.id
    target_event.data.extend = {
        'flag_from_qq': scene in ['group', 'c2c'],
        'flag_from_direct': scene == 'c2c',
        'chat_type': chat_type,
        'chat_id': chat_id,
        'interaction_id': interaction_id,
        # 应答使用 d.id；群聊、单聊被动发信使用平台下发的完整外层 id。
        'event_id': (payload_id or None) if scene in ('group', 'c2c') else interaction_id,
        'qq_auto_ack': ack_scheduled,
        'qq_interaction_observation': observation
    }


@_common._restore_qqguildv2_metadata
def get_Event_from_SDK(target_event):
    target_event.base_info['time'] = target_event.sdk_event.base_info['time']
    target_event.base_info['self_id'] = str(target_event.sdk_event.base_info['self_id'])
    target_event.base_info['type'] = target_event.sdk_event.base_info['post_type']
    target_event.platform['sdk'] = target_event.sdk_event.platform['sdk']
    target_event.platform['platform'] = target_event.sdk_event.platform['platform']
    target_event.platform['model'] = target_event.sdk_event.platform['model']
    target_event.plugin_info['message_mode_rx'] = 'olivos_para'
    plugin_event_bot_hash = _common.OlivOS.API.getBotHash(
        bot_id=target_event.base_info['self_id'],
        platform_sdk=target_event.platform['sdk'],
        platform_platform=target_event.platform['platform'],
        platform_model=target_event.platform['model']
    )
    payload_id = target_event.sdk_event.payload.data.id
    event_type = target_event.sdk_event.payload.data.t
    if event_type not in _common.qqDispatchEventTypes:
        return
    event_data = target_event.sdk_event.payload.data.d
    dedupe_keys = _common._get_qq_event_dedupe_keys(
        plugin_event_bot_hash,
        event_type,
        event_data,
        payload_id=payload_id
    )
    if _common._is_qq_event_duplicate(dedupe_keys):
        target_event.active = False
        return
    _common._track_qq_pool_permission_event(plugin_event_bot_hash, event_type, event_data)
    if event_type == 'INTERACTION_CREATE':
        received_at = _common.time.monotonic()
        interaction_id, interaction_type, resolved = _common._get_qq_interaction_info(event_data)
        valid_button = interaction_id is not None and interaction_type == 11 and isinstance(resolved, dict)
        observation = {'received_at': received_at} if valid_button else None
        ack_scheduled = False
        # ACK 不等首次 Bot 查询或群身份补全，避免把查询延迟算进按钮时限。
        if interaction_id is not None and (valid_button or interaction_type == 12):
            ack_bot = _common.bot_info_T(
                target_event.sdk_event.base_info['self_id'], target_event.sdk_event.base_info['token'],
                model=target_event.platform['model']
            )
            ack_scheduled = _common._interaction_ack_pool.submit(ack_bot, interaction_id, observation=observation)
            if not ack_scheduled and target_event.log_func is not None:
                target_event.log_func(
                    3,
                    _common.OlivOS.L10NAPI.t(
                        'OlivOS qqGuildv2SDK interaction ACK skipped: queue full or worker start failed',
                        prefix=_common.modelName
                    ),
                    [(_common.modelName, 'default')]
                )
    if isinstance(event_data, dict):
        bot_openid = event_data.get('bot_openid', None)
        if isinstance(bot_openid, str) and bot_openid.strip() != '':
            _common._record_qq_bot_self_open_id(
                plugin_event_bot_hash,
                bot_openid,
                appid=target_event.sdk_event.base_info['self_id'],
                group_openid=event_data.get('group_openid', None),
                source='event',
            )
    if (isinstance(event_data, dict) and event_data.get('group_openid')
            and event_type not in (
                'GROUP_AT_MESSAGE_CREATE', 'GROUP_MESSAGE_CREATE',
                'GROUP_DEL_ROBOT', 'INTERACTION_CREATE',
                'GROUP_BOT_PROACTIVE_MSG_CHANGE',
                'GROUP_BOT_RECV_SCOPE_CHANGE',
                'GROUP_BOT_PERMISSION_CHANGE',
            )):
        _common._get_qq_group_self_open_id(
            plugin_event_bot_hash, event_data['group_openid'],
            _common.bot_info_T(
                id=target_event.sdk_event.base_info['self_id'],
                access_token=target_event.sdk_event.base_info['token'],
                model=target_event.platform.get('model', 'default')
            )
        )
    if (
        event_type == 'READY'
        and isinstance(event_data, dict)
        and isinstance(event_data.get('user', None), dict)
        and 'id' in event_data['user']
        and 'username' in event_data['user']
    ):
        _common.sdkSelfInfo[plugin_event_bot_hash] = event_data['user']
    if plugin_event_bot_hash not in _common.sdkSelfInfo:
        tmp_bot_info = _common.bot_info_T(
            target_event.sdk_event.base_info['self_id'],
            target_event.sdk_event.base_info['token']
        )
        api_msg_obj = _common.API.getMe(tmp_bot_info)
        try:
            api_msg_obj.do_api('GET')
            _common._log_qq_api_failure(api_msg_obj, operation='get_me', target_event=target_event)
            api_res_json = _common.json.loads(api_msg_obj.res)
            if (
                type(api_res_json) is dict
                and 'id' in api_res_json
                and 'username' in api_res_json
            ):
                _common.sdkSelfInfo[plugin_event_bot_hash] = api_res_json
        except Exception:
            _common.traceback.print_exc()
    if (
        plugin_event_bot_hash in _common.sdkSelfInfo
        and type(_common.sdkSelfInfo[plugin_event_bot_hash]) is dict
        and 'id' in _common.sdkSelfInfo[plugin_event_bot_hash]
        and 'username' in _common.sdkSelfInfo[plugin_event_bot_hash]
    ):
        _common.sdkSubSelfInfo[plugin_event_bot_hash] = str(_common.sdkSelfInfo[plugin_event_bot_hash]['id'])
    if target_event.sdk_event.payload.data.t == 'READY':
        ready_data = event_data if isinstance(event_data, dict) else {}
        target_event.active = True
        target_event.plugin_info['func_type'] = 'lifecycle'
        target_event.data = target_event.lifecycle(action='connect')
        target_event.data.extend = {
            'flag_from_qq': False,
            'flag_from_direct': False,
            'session_id': ready_data.get('session_id', None),
            'user': _common.copy.deepcopy(ready_data.get('user', None)),
            'shard': _common.copy.deepcopy(ready_data.get('shard', None)),
            'version': ready_data.get('version', None),
        }
    elif target_event.sdk_event.payload.data.t == 'RESUMED':
        target_event.active = True
        target_event.plugin_info['func_type'] = 'lifecycle'
        target_event.data = target_event.lifecycle(action='resume')
        target_event.data.extend = {
            'flag_from_qq': False,
            'flag_from_direct': False,
            'raw_data': _common.copy.deepcopy(event_data),
        }
    elif target_event.sdk_event.payload.data.t in [
        'GROUP_ADD_ROBOT',
        'GROUP_DEL_ROBOT'
    ]:
        event_data = _common._handle_qq_bot_membership(target_event, plugin_event_bot_hash)
    elif target_event.sdk_event.payload.data.t in [
        'GROUP_MEMBER_ADD',
        'GROUP_MEMBER_REMOVE'
    ]:
        event_data = _common._handle_qq_member_change(target_event, plugin_event_bot_hash)
    elif target_event.sdk_event.payload.data.t == 'GROUP_MEMBER_ROLE_CHANGE':
        event_data = _common._handle_qq_member_role_change(target_event, event_data, plugin_event_bot_hash)
    elif target_event.sdk_event.payload.data.t == 'GROUP_JOIN_REQUEST':
        _common._handle_qq_join_request(target_event, event_data, plugin_event_bot_hash)
    elif target_event.sdk_event.payload.data.t == 'FRIEND_ADD':
        _common._handle_qq_friend_add(target_event, event_data, plugin_event_bot_hash)
    elif (
        event_type in ('GROUP_AT_MESSAGE_CREATE', 'GROUP_MESSAGE_CREATE', 'C2C_MESSAGE_CREATE')
        and _common._get_qq_message_type(event_data) == 104
    ):
        _handle_qq_poke(target_event, event_type, event_data, plugin_event_bot_hash)
    elif target_event.sdk_event.payload.data.t in [
        'GROUP_AT_MESSAGE_CREATE',
        'GROUP_MESSAGE_CREATE'
    ]:
        _common._handle_qq_group_message(target_event, event_type, event_data, plugin_event_bot_hash)
    elif target_event.sdk_event.payload.data.t == 'C2C_MESSAGE_CREATE':
        _common._handle_qq_private_message(target_event, event_type, event_data, plugin_event_bot_hash)
    elif target_event.sdk_event.payload.data.t in [
        'MESSAGE_CREATE',
        'AT_MESSAGE_CREATE'
    ]:
        _common._handle_guild_channel_message(target_event, event_type, event_data, plugin_event_bot_hash)
    elif target_event.sdk_event.payload.data.t == 'DIRECT_MESSAGE_CREATE':
        _common._handle_guild_private_message(target_event, event_type, event_data, plugin_event_bot_hash)
    elif target_event.sdk_event.payload.data.t in [
        'GUILD_MEMBER_ADD',
        'GUILD_MEMBER_REMOVE'
    ]:
        event_data = _common._handle_guild_member_change(target_event, event_data, plugin_event_bot_hash)
    elif target_event.sdk_event.payload.data.t in [
        'MESSAGE_DELETE',
        'PUBLIC_MESSAGE_DELETE'
    ]:
        event_data = _common._handle_guild_channel_recall(target_event, event_data)
    elif target_event.sdk_event.payload.data.t == 'DIRECT_MESSAGE_DELETE':
        event_data = _common._handle_guild_private_recall(target_event, event_data)
    elif target_event.sdk_event.payload.data.t == 'INTERACTION_CREATE':
        target_event.active = False
        if valid_button:
            _common._handle_interaction_button(
                target_event, event_data, interaction_id, resolved, ack_scheduled, observation
            )
        else:
            _common._record_unhandled_qq_event(
                plugin_event_bot_hash,
                'INTERACTION_CREATE',
                target_event.sdk_event.payload.data.id,
                event_data
            )
            if (
                isinstance(event_data, dict)
                and interaction_id is not None
                and interaction_type is not None
                and interaction_type != 11
            ):
                scene, _, _, _, chat_type, chat_id = _common._resolve_qq_interaction_scene(
                    event_data,
                    resolved=resolved,
                )
                _common._set_qq_platform_event(
                    target_event,
                    'INTERACTION_CREATE',
                    event_data,
                    extra_extend={
                        'scene': scene,
                        'chat_type': chat_type,
                        'chat_id': chat_id,
                        'interaction_id': interaction_id,
                        'interaction_type': interaction_type,
                        'event_id': (payload_id or None) if scene in ('group', 'c2c') else interaction_id,
                        'qq_auto_ack': ack_scheduled,
                    },
                )
    elif target_event.sdk_event.payload.data.t in (
        'GROUP_BOT_PROACTIVE_MSG_CHANGE',
        'GROUP_BOT_RECV_SCOPE_CHANGE',
        'GROUP_BOT_PERMISSION_CHANGE',
    ):
        _common._handle_qq_bot_state_change_event(
            target_event,
            event_type,
            event_data,
            plugin_event_bot_hash
        )
    elif target_event.sdk_event.payload.data.t in _common.qqInternalEventTypes:
        # 其余平台事件：保留 SDK 层环形缓存的同时，以 platform_event 推送给外部插件。
        _common._record_unhandled_qq_event(
            plugin_event_bot_hash,
            target_event.sdk_event.payload.data.t,
            target_event.sdk_event.payload.data.id,
            event_data
        )
        _common._set_qq_platform_event(target_event, event_type, event_data)

    event_id = target_event.sdk_event.payload.data.id
    if (
        target_event.active
        and hasattr(target_event.data, 'extend')
        and type(target_event.data.extend) is dict
    ):
        if event_type not in _common.qqMessageEventTypes:
            target_event.data.extend.update(
                _common._get_qq_event_extend(event_type, event_data)
            )
        payload_data = target_event.sdk_event.payload.data
        target_event.data.extend.setdefault('qq_event_type', str(event_type))
        if payload_data.op is not None:
            target_event.data.extend['qq_payload_op'] = payload_data.op
        if payload_data.s is not None:
            target_event.data.extend['qq_payload_seq'] = payload_data.s
        if event_id is not None:
            target_event.data.extend.setdefault('event_id', str(event_id))
            target_event.data.extend['qq_payload_id'] = str(event_id)


class event_action_common(object):
    # ============ 互动回调应答 ============
    @_common._restore_qqguildv2_metadata
    def _ack_interaction_plant(bot_info, interaction_id, code=0):
        # 供事件层后台线程直接调用(此时 target_event.bot_info 尚未挂载)
        try:
            this_msg = _common.API.putInteraction(bot_info)
            this_msg.metadata.interaction_id = str(interaction_id)
            this_msg.data.code = int(code)
            this_msg.do_api('PUT')
            _common._log_qq_api_failure(this_msg, operation='ack_interaction')
            return this_msg.res_code, _common.event_action._get_api_error_code(_common.init_api_json(this_msg.res))
        except Exception:
            _common.traceback.print_exc()

    @_common._restore_qqguildv2_metadata
    def set_interaction_callback(target_event, interaction_id, code=0):
        # code: 0成功 1操作失败 2操作频繁 3重复操作 4没有权限 5仅管理员操作
        this_msg = _common.API.putInteraction(_common.get_SDK_bot_info_from_Event(target_event))
        this_msg.metadata.interaction_id = str(interaction_id)
        this_msg.data.code = int(code)
        return _common.event_action._run_raw_api(this_msg, 'set_interaction_callback', 'PUT')

    # ============ 未映射平台事件查询 ============
    @_common._restore_qqguildv2_metadata
    def get_unhandled_events(target_event, limit=_common._policy.UNHANDLED_EVENT_QUERY_LIMIT, flag_clear=False):
        # 取本 bot 未映射到 OlivOS 标准事件的平台事件(非按钮 INTERACTION_CREATE、
        # MESSAGE_AUDIT_*、REACTION、FORUM、GUILD/CHANNEL 变更等),按时间正序。
        res_data = _common.OlivOS.contentAPI.api_result_data_template.universal_result()
        bot_hash = str(target_event.bot_info.hash)
        with _common.sdkUnhandledEventLock:
            event_deque = _common.sdkUnhandledEventInfo.get(bot_hash, None)
            if event_deque is None:
                event_list = []
            else:
                event_list = list(event_deque)[-int(limit):]
                if flag_clear:
                    event_deque.clear()
        res_data['active'] = True
        res_data['data']['events'] = _common.copy.deepcopy(event_list)
        return res_data
