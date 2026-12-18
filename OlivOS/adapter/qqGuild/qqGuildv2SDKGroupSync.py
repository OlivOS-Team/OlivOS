# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/qqGuildv2SDKGroupSync.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   群缓存桥接、访问策略与后台成员同步
'''


from . import qqGuildv2SDKCommon as _common


def _finish_qq_group_warm_failure(bot_hash, gid, key):
    """Reset the database outside WarmLock, then release ownership and set cooldown."""
    _common._reset_qq_group_warming_state(bot_hash, gid)
    with _common.sdkQQGroupWarmLock:
        _common.sdkQQGroupWarmPending.discard(key)
        _common.sdkQQGroupWarmSeen.pop(key, None)
        _common.sdkQQGroupWarmStartedAt.pop(key, None)
        _common._set_qq_group_warm_fail_cooldown_locked(key)


# ============ QQ 群成员持久化缓存 ============
@_common._restore_qqguildv2_metadata
def _qq_group_member_cache_record(
    bot_hash,
    group_openid,
    member_openid,
    username=None,
    member_role=None,
    bot=None,
    joined_at=None,
    union_openid=None,
    member_nickname=None,
    flag_full_sync=False,
    source=None
):
    if group_openid is None or str(group_openid) == '':
        return
    if member_openid is None or str(member_openid) == '':
        return
    if member_role not in ['member', 'admin', 'owner']:
        member_role = None
    if isinstance(username, str) and username.strip() in ['', '用户', 'Nobody']:
        username = None
    if not _common._qq_nickname_usable(member_nickname):
        member_nickname = None
    else:
        member_nickname = member_nickname.strip()
    actual_source = source if source is not None else ('sync' if flag_full_sync else 'event')
    _common.qqStore.touch_group(str(bot_hash), str(group_openid))
    _common._clear_qq_group_suspect_state(bot_hash, group_openid)
    _common.qqStore.upsert_member(
        str(bot_hash), str(group_openid), str(member_openid),
        username=username, member_role=member_role, bot=bot,
        joined_at=joined_at, union_openid=union_openid,
        member_nickname=member_nickname,
        source=actual_source
    )


@_common._restore_qqguildv2_metadata
def _qq_group_member_cache_record_members(bot_hash, group_openid, member_list):
    if not isinstance(member_list, list):
        return
    for member_data in member_list:
        if not isinstance(member_data, dict):
            continue
        _common._qq_group_member_cache_record(
            bot_hash,
            group_openid,
            member_data.get('member_openid', None),
            username=member_data.get('username', None),
            member_role=member_data.get('member_role', None),
            bot=member_data.get('bot', None),
            joined_at=member_data.get('joined_at', None),
            union_openid=member_data.get('union_openid', None),
            flag_full_sync=True
        )


@_common._restore_qqguildv2_metadata
def _qq_group_member_cache_remove_member(bot_hash, group_openid, member_openid, removed_at=None):
    if group_openid is None or member_openid is None:
        return
    bot_hash_str = str(bot_hash)
    gid = str(group_openid)
    mid = str(member_openid)
    with _common.sdkQQGroupStateLock:
        if removed_at is not None:
            _common._record_qq_member_event_order(bot_hash_str, gid, mid, removed_at, 'remove')
        _common.qqStore.touch_group(bot_hash_str, gid)
        _common._clear_qq_group_suspect_state(bot_hash_str, gid)
        _common.qqStore.remove_member(bot_hash_str, gid, mid)


@_common._restore_qqguildv2_metadata
def _validate_qq_group_openid(group_openid):
    """校验群 openid 为单个安全路径段，防止路径穿越、查询注入或控制字符篡改请求路由。"""
    if group_openid is None:
        return None, 'group_openid is required'
    raw = str(group_openid)
    gid = raw.strip()
    if gid == '':
        return None, 'group_openid is required'
    if (
        gid in ('.', '..')
        or any(ord(ch) < 0x20 or ord(ch) == 0x7f for ch in raw)
        or any(ch in '/\\?#%' or ch.isspace() for ch in gid)
    ):
        return None, 'invalid group_openid'
    return gid, None


@_common._restore_qqguildv2_metadata
def _get_qq_group_removal_generation(bot_hash, group_openid):
    if group_openid is None or str(group_openid) == '':
        return 0
    with _common.sdkQQGroupStateLock:
        return _common.sdkQQGroupRemovalGeneration.get((str(bot_hash), str(group_openid)), 0)


@_common._restore_qqguildv2_metadata
def _record_qq_group_removed(bot_hash, group_openid, removed_at=None):
    if group_openid is None or str(group_openid) == '':
        return 0
    key = (str(bot_hash), str(group_openid))
    stamp = (
        int(_common.time.time())
        if removed_at is None or int(removed_at) <= 0
        else int(removed_at)
    )
    with _common.sdkQQGroupStateLock:
        gen = _common.sdkQQGroupRemovalGeneration.get(key, 0) + 1
        _common.sdkQQGroupRemovalGeneration[key] = gen
        _common.sdkQQGroupRemovalGeneration.move_to_end(key)
        if len(_common.sdkQQGroupRemovalGeneration) > _common._policy.sdkQQGroupApiBackoffMaxSize:
            _common.sdkQQGroupRemovalGeneration.popitem(last=False)
        prev_removed = _common.sdkQQGroupRemovedAt.get(key, 0)
        if stamp >= prev_removed:
            _common.sdkQQGroupRemovedAt[key] = stamp
            _common.sdkQQGroupRemovedAt.move_to_end(key)
            if len(_common.sdkQQGroupRemovedAt) > _common._policy.sdkQQGroupApiBackoffMaxSize:
                _common.sdkQQGroupRemovedAt.popitem(last=False)
        return gen


@_common._restore_qqguildv2_metadata
def _clear_qq_group_removed_state(bot_hash, group_openid, joined_at=None):
    if group_openid is None or str(group_openid) == '':
        return
    key = (str(bot_hash), str(group_openid))
    join_ts = 0 if joined_at is None else int(joined_at)
    with _common.sdkQQGroupStateLock:
        prev_removed = _common.sdkQQGroupRemovedAt.get(key, 0)
        if prev_removed and (join_ts <= 0 or join_ts >= prev_removed):
            _common.sdkQQGroupRemovedAt.pop(key, None)


@_common._restore_qqguildv2_metadata
def _is_qq_group_sync_superseded(bot_hash, group_openid, stamp, expected_removal_gen=None):
    key = (str(bot_hash), str(group_openid))
    with _common.sdkQQGroupStateLock:
        if expected_removal_gen is not None:
            if _common.sdkQQGroupRemovalGeneration.get(key, 0) != expected_removal_gen:
                return True
        removed_at = _common.sdkQQGroupRemovedAt.get(key, 0)
        if removed_at > 0 and int(stamp) <= removed_at:
            return True
        return False


@_common._restore_qqguildv2_metadata
def _record_qq_member_event_order(bot_hash, group_openid, member_openid, timestamp, kind):
    if (
        group_openid is None or str(group_openid) == ''
        or member_openid is None or str(member_openid) == ''
    ):
        return
    stamp = (
        int(_common.time.time())
        if timestamp is None or int(timestamp) <= 0
        else int(timestamp)
    )
    key = (str(bot_hash), str(group_openid), str(member_openid))
    with _common.sdkQQGroupStateLock:
        prev = _common.sdkQQMemberEventOrder.get(key, None)
        if (
            prev is None
            or stamp > prev[0]
            or (stamp == prev[0] and (kind == 'remove' or prev[1] != 'remove'))
        ):
            _common.sdkQQMemberEventOrder[key] = (stamp, str(kind))
            _common.sdkQQMemberEventOrder.move_to_end(key)
            if len(_common.sdkQQMemberEventOrder) > _common._policy.sdkUserInfoMaxSize:
                _common.sdkQQMemberEventOrder.popitem(last=False)


@_common._restore_qqguildv2_metadata
def _apply_qq_member_role_cache_update(bot_hash, group_openid, member_openid, member_role, timestamp=None):
    """原子校验成员事件顺序，防止过期角色事件覆写新角色或复活已移出成员/已退群记录。"""
    if (
        group_openid is None or str(group_openid) == ''
        or member_openid is None or str(member_openid) == ''
        or member_role not in ('member', 'admin', 'owner')
    ):
        return False
    bot_hash_str = str(bot_hash)
    gid = str(group_openid)
    mid = str(member_openid)
    stamp = (
        int(_common.time.time())
        if timestamp is None or int(timestamp) <= 0
        else int(timestamp)
    )
    key = (bot_hash_str, gid, mid)
    with _common.sdkQQGroupStateLock:
        if _common._is_qq_group_sync_superseded(bot_hash_str, gid, stamp):
            return False
        prev = _common.sdkQQMemberEventOrder.get(key, None)
        if prev is not None:
            prev_ts, prev_kind = prev
            if prev_kind == 'remove' and stamp <= prev_ts:
                return False
            if prev_kind in ('role', 'add') and stamp < prev_ts:
                return False
        _common.sdkQQMemberEventOrder[key] = (stamp, 'role')
        _common.sdkQQMemberEventOrder.move_to_end(key)
        if len(_common.sdkQQMemberEventOrder) > _common._policy.sdkUserInfoMaxSize:
            _common.sdkQQMemberEventOrder.popitem(last=False)
        _common._register_qq_user_info(
            bot_hash_str,
            {'member_openid': mid, 'member_role': member_role},
            role=member_role,
            chat_type='qq_group',
            chat_id=gid,
            source='event',
        )
        return True


@_common._restore_qqguildv2_metadata
def _invalidate_qq_group_bot_state(bot_hash, group_openid, observed_at=None):
    """作废本地持久化与内存中的群机器人角色/权限快照（用于无法确认事件目标是否为自身时）。"""
    if group_openid is None or str(group_openid) == '':
        return False
    bot_hash_str = str(bot_hash)
    gid = str(group_openid)
    stamp = (
        int(_common.time.time())
        if observed_at is None or int(observed_at) <= 0
        else int(observed_at)
    )
    with _common.sdkQQGroupStateLock:
        existing = _common.qqStore.get_group(bot_hash_str, gid)
        old_role_ts = existing.get('bot_state_updated_at') if isinstance(existing, dict) else None
        stale_for_role = (
            isinstance(old_role_ts, (int, float))
            and old_role_ts > 0
            and stamp < old_role_ts
        )
        invalidated = False
        if existing is not None:
            invalidated = _common.qqStore.invalidate_group_bot_state(
                bot_hash_str,
                gid,
                observed_at=stamp,
            )
        if not stale_for_role:
            with _common.sdkGroupPassiveLimitLock:
                _common.sdkGroupPassiveLimitInfo.pop((bot_hash_str, gid), None)
        return invalidated or (not stale_for_role)


@_common._restore_qqguildv2_metadata
def _qq_group_member_cache_clear_group(bot_hash, group_openid, removed_at=None):
    if group_openid is None or str(group_openid) == '':
        return
    bot_hash_str = str(bot_hash)
    gid = str(group_openid)
    with _common.sdkQQGroupStateLock:
        _common._record_qq_group_removed(bot_hash_str, gid, removed_at=removed_at)
        _common.qqStore.remove_group(bot_hash_str, gid)
        _common._clear_qq_group_suspect_state(bot_hash_str, gid)
        _common._clear_qq_group_backoff_for_group(bot_hash_str, gid)
        _common._clear_qq_group_warm_for_group(bot_hash_str, gid)
        with _common.sdkGroupPassiveLimitLock:
            _common.sdkGroupPassiveLimitInfo.pop((bot_hash_str, gid), None)
        _common._qq_passive_pool.discard_chat(bot_hash_str, 'qq_group', gid)
        with _common.sdkQQGroupCalibrationLock:
            groups_map = _common.sdkQQGroupCalibrationGroups.get(bot_hash_str, None)
            if isinstance(groups_map, dict):
                groups_map.pop(gid, None)
                if not groups_map:
                    _common.sdkQQGroupCalibrationGroups.pop(bot_hash_str, None)


@_common._restore_qqguildv2_metadata
def _normalize_qq_admin_permissions(raw):
    """将管理员权限项（列表、变更项、字典或 JSON 串）规范为 {permission: bool}。"""
    if raw is None:
        return None
    if isinstance(raw, str):
        text = raw.strip()
        if text == '':
            return None
        try:
            raw = _common.json.loads(text)
        except (TypeError, ValueError):
            return None
    if isinstance(raw, dict):
        result = {}
        for perm, enabled in raw.items():
            if isinstance(perm, str) and perm.strip() != '' and type(enabled) is bool:
                result[perm.strip()] = enabled
        return result
    if isinstance(raw, list):
        result = {}
        for item in raw:
            if not isinstance(item, dict):
                continue
            perm = item.get('permission', None)
            if not isinstance(perm, str) or perm.strip() == '':
                continue
            if type(item.get('group_authorized', None)) is bool:
                result[perm.strip()] = item['group_authorized']
            elif type(item.get('enabled', None)) is bool:
                result[perm.strip()] = item['enabled']
        return result
    return None


@_common._restore_qqguildv2_metadata
def _sync_qq_group_bot_state(
    bot_hash,
    group_openid,
    joined_at=None,
    member_role=None,
    allow_proactive_msg=None,
    recv_msg_setting=None,
    admin_permissions=None,
    admin_permission_changes=None,
    observed_at=None,
    update_passive_limit=True,
    allow_empty_permissions=False,
    expected_removal_gen=None,
):
    """同步机器人在指定群的状态快照或增量变更到 SQLite、权限表和被动回复档位。"""
    if group_openid is None or str(group_openid) == '':
        return None
    bot_hash_str = str(bot_hash)
    gid = str(group_openid)
    stamp = int(_common.time.time()) if observed_at is None else int(observed_at)
    if stamp <= 0:
        stamp = int(_common.time.time())
    with _common.sdkQQGroupStateLock:
        if _common._is_qq_group_sync_superseded(
            bot_hash_str,
            gid,
            stamp,
            expected_removal_gen=expected_removal_gen,
        ):
            return None
        existing = _common.qqStore.get_group(bot_hash_str, gid) or {}
        fields = {}
        old_role_ts = existing.get('bot_state_updated_at')
        is_stale_role_snapshot = (
            isinstance(old_role_ts, (int, float))
            and old_role_ts > 0
            and stamp < old_role_ts
        )
        if (
            isinstance(joined_at, str)
            and joined_at.strip() != ''
            and (not is_stale_role_snapshot or not existing.get('joined_at'))
        ):
            fields['joined_at'] = joined_at.strip()
        if member_role in ('member', 'admin', 'owner') and not is_stale_role_snapshot:
            fields['member_role'] = member_role
            fields['bot_state_updated_at'] = stamp
        old_recv_ts = existing.get('recv_scope_updated_at')
        if old_recv_ts is None and existing.get('recv_msg_setting') is not None:
            if isinstance(old_role_ts, (int, float)) and old_role_ts > 0:
                old_recv_ts = int(old_role_ts)
        is_stale_recv = (
            isinstance(old_recv_ts, (int, float))
            and old_recv_ts > 0
            and stamp < old_recv_ts
        )
        if isinstance(recv_msg_setting, str) and recv_msg_setting.strip() != '' and not is_stale_recv:
            fields['recv_msg_setting'] = recv_msg_setting.strip()
            fields['recv_scope_updated_at'] = stamp
        if type(allow_proactive_msg) is bool:
            old_pro_ts = existing.get('proactive_msg_updated_at')
            old_pro_val = existing.get('allow_proactive_msg')
            if old_pro_ts is None and old_pro_val is not None:
                if isinstance(old_role_ts, (int, float)) and old_role_ts > 0:
                    old_pro_ts = int(old_role_ts)
            should_update_pro = (
                old_pro_ts is None
                or stamp > old_pro_ts
                or (
                    stamp == old_pro_ts
                    and (old_pro_val is None or (bool(old_pro_val) and not allow_proactive_msg))
                )
            )
            if should_update_pro:
                fields['allow_proactive_msg'] = 1 if allow_proactive_msg else 0
                fields['proactive_msg_updated_at'] = stamp
                _common._record_qq_pool_permission(
                    bot_hash_str, 'qq_group', gid, allow_proactive_msg, stamp
                )
            elif old_pro_val is not None and isinstance(old_pro_ts, (int, float)) and old_pro_ts > 0:
                _common._record_qq_pool_permission(
                    bot_hash_str, 'qq_group', gid, bool(old_pro_val), int(old_pro_ts)
                )
        old_perm_ts = existing.get('admin_permissions_updated_at')
        if old_perm_ts is None and existing.get('admin_permissions') is not None:
            if isinstance(old_role_ts, (int, float)) and old_role_ts > 0:
                old_perm_ts = int(old_role_ts)
        is_stale_perm = (
            isinstance(old_perm_ts, (int, float))
            and old_perm_ts > 0
            and stamp < old_perm_ts
        )
        merged_perms = None
        if not is_stale_role_snapshot and not is_stale_perm:
            if admin_permissions is not None:
                parsed_perms = _common._normalize_qq_admin_permissions(admin_permissions)
                if parsed_perms is not None and (len(parsed_perms) > 0 or allow_empty_permissions):
                    merged_perms = dict(parsed_perms)
            elif fields.get('member_role') == 'member':
                # 角色降回普通成员后，旧的管理员权限项全部失效。
                merged_perms = {}
        if admin_permission_changes is not None and not is_stale_perm:
            delta = _common._normalize_qq_admin_permissions(admin_permission_changes)
            if delta:
                base_perms = (
                    merged_perms
                    if merged_perms is not None
                    else (_common._normalize_qq_admin_permissions(existing.get('admin_permissions')) or {})
                )
                merged_perms = dict(base_perms)
                merged_perms.update(delta)
        if merged_perms is not None:
            fields['admin_permissions'] = _common.json.dumps(merged_perms, ensure_ascii=False, sort_keys=True)
            fields['admin_permissions_updated_at'] = stamp
        if fields:
            _common.qqStore.touch_group(bot_hash_str, gid, **fields)
            _common._clear_qq_group_suspect_state(bot_hash_str, gid)
        if update_passive_limit and fields.get('member_role') in ('member', 'admin', 'owner'):
            limit = (
                _common._policy.qqGroupPassiveLimitManager
                if fields['member_role'] in _common._policy.qqGroupPassiveLimitRelation
                else _common._policy.qqGroupPassiveLimitStandard
            )
            with _common.sdkGroupPassiveLimitLock:
                _common.sdkGroupPassiveLimitInfo[(bot_hash_str, gid)] = {
                    'limit': limit,
                    'member_role': fields['member_role'],
                    'cached_at': _common.time.monotonic()
                }
        return fields


@_common._restore_qqguildv2_metadata
def _sync_qq_group_info(bot_hash, group_openid, info_obj, observed_at=None, expected_removal_gen=None):
    """同步 /v2/groups/{group_openid}/info 返回的群资料与群主信息到本地缓存。"""
    if not isinstance(info_obj, dict):
        return None
    payload = info_obj
    if (
        'group_name' not in payload
        and 'owner_openid' not in payload
        and isinstance(payload.get('data'), dict)
    ):
        payload = payload['data']
    gid = group_openid if group_openid is not None and str(group_openid) != '' else payload.get('group_openid')
    if gid is None or str(gid) == '':
        return None
    bot_hash_str = str(bot_hash)
    gid = str(gid)
    stamp = int(_common.time.time()) if observed_at is None else int(observed_at)
    if stamp <= 0:
        stamp = int(_common.time.time())
    with _common.sdkQQGroupStateLock:
        if _common._is_qq_group_sync_superseded(
            bot_hash_str,
            gid,
            stamp,
            expected_removal_gen=expected_removal_gen,
        ):
            return None
        existing = _common.qqStore.get_group(bot_hash_str, gid) or {}
        old_info_ts = existing.get('info_updated_at')
        if isinstance(old_info_ts, (int, float)) and old_info_ts > 0 and stamp < old_info_ts:
            return None
        fields = {'info_updated_at': stamp}
        for key in (
            'group_name', 'group_finger_memo', 'group_class_text',
            'union_group_openid', 'owner_openid', 'owner_union_openid'
        ):
            val = payload.get(key, None)
            if isinstance(val, str) and val != '':
                fields[key] = val
        raw_tags = payload.get('group_tags', None)
        if isinstance(raw_tags, list):
            tags = [item for item in raw_tags if isinstance(item, str)]
            fields['group_tags'] = _common.json.dumps(tags, ensure_ascii=False)
        member_num = payload.get('group_member_num', None)
        if isinstance(member_num, int) and not isinstance(member_num, bool):
            fields['group_member_num'] = member_num
        _common.qqStore.touch_group(bot_hash_str, gid, **fields)
        _common._clear_qq_group_suspect_state(bot_hash_str, gid)
        owner_openid = fields.get('owner_openid', None)
        if owner_openid is not None:
            former_owners = set()
            prev_owner = existing.get('owner_openid', None)
            if isinstance(prev_owner, str) and prev_owner != '' and prev_owner != owner_openid:
                former_owners.add(prev_owner)
            cached_members = _common.qqStore.get_members(bot_hash_str, gid)
            for cached_mid, member_row in cached_members.items():
                if (
                    isinstance(member_row, dict)
                    and member_row.get('member_role') == 'owner'
                    and str(cached_mid) != owner_openid
                ):
                    former_owners.add(str(cached_mid))
            for former_owner in former_owners:
                _common.qqStore.clear_member_role(
                    bot_hash_str,
                    gid,
                    former_owner,
                    expected_role='owner',
                )
                _common._clear_qq_user_role_in_cache(
                    bot_hash_str,
                    former_owner,
                    group_openid=gid,
                    expected_role='owner',
                )
            owner_user = {
                'member_openid': owner_openid,
                'member_role': 'owner',
            }
            if 'owner_union_openid' in fields:
                owner_user['union_openid'] = fields['owner_union_openid']
            _common._register_qq_user_info(
                bot_hash_str,
                owner_user,
                role='owner',
                chat_type='qq_group',
                chat_id=gid,
                source='group_info',
            )
        return fields


@_common._restore_qqguildv2_metadata
def _get_qq_group_member_cache_members(bot_hash, group_openid):
    if group_openid is None or str(group_openid) == '':
        return {}
    return _common.qqStore.get_members(str(bot_hash), str(group_openid))


@_common._restore_qqguildv2_metadata
def _build_qq_group_member_list_result(bot_hash, group_openid, members=None):
    """把本地群成员缓存组装为与统一层 get_group_member_list 一致的返回结构。"""
    res_data = _common.OlivOS.contentAPI.api_result_data_template.get_group_member_list()
    bot_hash = str(bot_hash)
    group_openid = None if group_openid is None else str(group_openid)
    if members is None:
        members = _common._get_qq_group_member_cache_members(bot_hash, group_openid)
    group_row = (
        _common.qqStore.get_group(bot_hash, group_openid)
        if group_openid is not None and group_openid != ''
        else None
    )
    m_state = (group_row or {}).get('members_state', 'active')
    res_data['extra'] = {
        'source': 'cache',
        'members_state': m_state,
        'verified_at': (group_row or {}).get('verified_at', None),
        'complete': m_state == 'complete',
        'partial': m_state != 'complete',
        'api_denied': _common._check_qq_group_api_denied(bot_hash, 'group_member_list'),
        'stale_count': sum(1 for r in members.values() if r.get('stale')),
        'placeholder_count': sum(
            1 for r in members.values()
            if not r.get('username') and not r.get('member_nickname')
        )
    }
    if len(members) == 0:
        return res_data
    res_data['active'] = True
    for member_id in sorted(members.keys()):
        record = members[member_id]
        member = _common.OlivOS.contentAPI.api_result_data_template.get_group_member_info_strip()
        member['id'] = str(member_id)
        member['user_id'] = str(member_id)
        member['group_id'] = group_openid
        # username=None 表示「待补全」,调用方可据此区分已知昵称与占位成员。
        member['name'] = record.get('username', None)
        member['card'] = record.get('member_nickname') or record.get('username')
        member['role'] = record.get('member_role', None)
        member['times']['join_time'] = _common._parse_qq_message_timestamp(
            record.get('joined_at', None),
            default=0
        )
        member['extra'] = {
            'cached': True,
            'bot': record.get('bot', None),
            'union_openid': record.get('union_openid', None),
            'updated_at': record.get('updated_at', 0),
            'stale': record.get('stale', False),
            'source': record.get('source', None)
        }
        res_data['data'].append(member)
    return res_data


# ============ 群管理接口滑动窗口限流与 11253 降级 ============
@_common._restore_qqguildv2_metadata
def _acquire_qq_group_api_rate(bot_hash, op_key, wait=False, wait_timeout=_common._policy.GROUP_API_WAIT_TIMEOUT):
    # 每个 bot 的每个接口独立滑动窗口;wait=True 时短暂阻塞等额(全量翻页场景),超时放弃。
    raw_limit = _common._policy.qqGroupApiRateLimitMap.get(op_key, _common._policy.qqGroupApiRateDefault)
    if isinstance(raw_limit, tuple) and len(raw_limit) == 2:
        window, limit = float(raw_limit[0]), int(raw_limit[1])
    else:
        limit = int(raw_limit)
        window = float(_common._policy.qqGroupApiRateWindowMap.get(op_key, _common._policy.qqGroupApiRateWindow))
    rate_key = (str(bot_hash), str(op_key))
    deadline = _common.time.monotonic() + wait_timeout
    while True:
        now = _common.time.monotonic()
        with _common.sdkQQGroupApiRateInfoLock:
            history = _common.sdkQQGroupApiRateInfo.setdefault(rate_key, _common.deque())
            while history and now - history[0] >= window:
                history.popleft()
            wait_time = _common._qq_rate_retry_after(history, now, window, limit)
            if not wait_time:
                history.append(now)
                return True
        if not wait or _common.time.monotonic() + wait_time > deadline:
            return False
        _common.time.sleep(min(
            max(wait_time, _common._policy.GROUP_API_WAIT_MIN_SLEEP), _common._policy.GROUP_API_WAIT_MAX_SLEEP
        ))


@_common._restore_qqguildv2_metadata
def _mark_qq_group_api_denied(bot_hash, op_key):
    bot_hash = str(bot_hash)
    op_key = str(op_key)
    denied_key = (bot_hash, op_key)
    with _common.sdkQQGroupApiRateInfoLock:
        if denied_key in _common.sdkQQGroupApiDenied:
            return
        _common.sdkQQGroupApiDenied.add(denied_key)
    if op_key == 'group_member_list':
        with _common.sdkQQGroupCalibrationLock:
            _common.sdkQQGroupCalibrationGroups.pop(bot_hash, None)
        _common._clear_qq_group_warm_for_bot(bot_hash)
    elif op_key == 'group_member_info':
        _common._clear_qq_group_tier1_for_bot(bot_hash)
    proc = getattr(_common.OlivOS.pluginAPI, 'gProc', None)
    log_func = getattr(proc, 'log', None)
    if callable(log_func):
        log_func(
            3,
            _common.OlivOS.L10NAPI.t(
                'QQ group API %s returned 11253; bot %s stops requesting this API'
            ) % (op_key, bot_hash),
            [(_common.modelName, 'default')]
        )


@_common._restore_qqguildv2_metadata
def _check_qq_group_api_denied(bot_hash, op_key):
    with _common.sdkQQGroupApiRateInfoLock:
        return (str(bot_hash), str(op_key)) in _common.sdkQQGroupApiDenied


@_common._restore_qqguildv2_metadata
def _set_qq_group_api_backoff(bot_hash, op_key, group_openid, duration, now=None):
    now_mono = _common.time.monotonic() if now is None else now
    backoff_key = (str(bot_hash), str(op_key), str(group_openid))
    with _common.sdkQQGroupApiRateInfoLock:
        _common.sdkQQGroupApiBackoff[backoff_key] = now_mono + float(duration)
        if len(_common.sdkQQGroupApiBackoff) > _common._policy.sdkQQGroupApiBackoffMaxSize:
            expired = [
                item_key for item_key, until in _common.sdkQQGroupApiBackoff.items()
                if until <= now_mono
            ]
            for expired_key in expired:
                _common.sdkQQGroupApiBackoff.pop(expired_key, None)


@_common._restore_qqguildv2_metadata
def _clear_qq_group_backoff_for_group(bot_hash, group_openid):
    if group_openid is None or str(group_openid) == '':
        return
    bot_hash_str = str(bot_hash)
    gid = str(group_openid)
    with _common.sdkQQGroupApiRateInfoLock:
        to_remove = [
            item_key for item_key in _common.sdkQQGroupApiBackoff
            if len(item_key) == 3 and item_key[0] == bot_hash_str and item_key[2] == gid
        ]
        for item_key in to_remove:
            _common.sdkQQGroupApiBackoff.pop(item_key, None)


@_common._restore_qqguildv2_metadata
def _clear_qq_group_suspect_state(bot_hash, group_openid):
    if group_openid is None or str(group_openid) == '':
        return
    key = (str(bot_hash), str(group_openid))
    # 热路径无锁快查，命中时再进锁清理 suspect 内存计数并使旧代次复核作废。
    if (
        key not in _common.sdkQQGroupSuspectState
        and key not in _common.sdkQQGroupSuspectPending
        and key not in _common.sdkQQGroupSuspectVerifying
    ):
        return
    cleared = False
    with _common.sdkQQGroupSuspectLock:
        if _common.sdkQQGroupSuspectState.pop(key, None) is not None:
            cleared = True
        if _common.sdkQQGroupSuspectPending.pop(key, None) is not None:
            cleared = True
        if cleared or key in _common.sdkQQGroupSuspectVerifying:
            _common.sdkQQGroupSuspectGeneration[key] = _common.sdkQQGroupSuspectGeneration.get(key, 0) + 1
            cleared = True
    if cleared:
        _common._clear_qq_group_backoff_for_group(key[0], key[1])


@_common._restore_qqguildv2_metadata
def _mark_qq_group_suspect(bot_hash, bot_info, group_openid, op_key=None):
    # 11255 不直接删群：先降级为 suspect 并设 24h 群级退避，后台延迟复核后再决定。
    if group_openid is None or str(group_openid) == '':
        return
    bot_hash = str(bot_hash)
    gid = str(group_openid)
    key = (bot_hash, gid)
    with _common.sdkQQGroupSuspectLock:
        if key in _common.sdkQQGroupSuspectVerifying:
            # 复核请求在途时触发 11255：由复核逻辑校验代次后再写状态与退避，避免污染已恢复群。
            return
    now = _common.time.monotonic()
    if op_key is not None and str(op_key) != '':
        _common._set_qq_group_api_backoff(
            bot_hash, str(op_key), gid, _common._policy.GROUP_API_SUSPECT_BACKOFF, now=now
        )
    if not _common.qqStore.mark_group_suspect(bot_hash, gid):
        # 群已从库中删除时只保留接口退避，避免复活已删群行。
        return
    with _common.sdkQQGroupSuspectLock:
        if key in _common.sdkQQGroupSuspectVerifying:
            return
        state = _common.sdkQQGroupSuspectState.get(key, None)
        if state is None:
            _common.sdkQQGroupSuspectState[key] = {
                'count': 1, 'last_at': now, 'reschedules': 0
            }
        elif key not in _common.sdkQQGroupSuspectPending:
            state['count'] = state.get('count', 0) + 1
            state['last_at'] = now
    _common._schedule_qq_group_suspect_verify(bot_hash, bot_info, gid)


@_common._restore_qqguildv2_metadata
def _schedule_qq_group_suspect_verify(
    bot_hash, bot_info, group_openid, delay=None, generation=None
):
    if bot_info is None or group_openid is None or str(group_openid) == '':
        return False
    bot_hash = str(bot_hash)
    gid = str(group_openid)
    key = (bot_hash, gid)
    wait_delay = _common._policy.sdkQQGroupSuspectVerifyDelay if delay is None else max(0.0, float(delay))
    due_at = _common.time.monotonic() + wait_delay
    with _common.sdkQQGroupSuspectLock:
        current_gen = _common.sdkQQGroupSuspectGeneration.get(key, 0)
        if generation is not None and generation != current_gen:
            return False
        target_gen = current_gen
        if _common.sdkQQGroupSuspectPending.get(key) == target_gen:
            return False
        while len(_common.sdkQQGroupSuspectDue) >= _common._policy.sdkQQGroupSuspectQueueMaxSize:
            old_item = _common.sdkQQGroupSuspectDue.pop(0)
            old_key = (old_item[1], old_item[3])
            if _common.sdkQQGroupSuspectPending.get(old_key) == old_item[4]:
                _common.sdkQQGroupSuspectPending.pop(old_key, None)
        _common.sdkQQGroupSuspectPending[key] = target_gen
        _common.sdkQQGroupSuspectDue.append((due_at, bot_hash, bot_info, gid, target_gen))
        _common.sdkQQGroupSuspectDue.sort(key=_common._restore_qqguildv2_metadata(lambda item: item[0]))
    _common.sdkQQGroupSuspectEvent.set()
    _common._ensure_qq_group_suspect_thread()
    return True


@_common._restore_qqguildv2_metadata
def _cleanup_expired_suspect_state_locked(now):
    cutoff = now - _common._policy.sdkQQGroupSuspectStateTTL
    expired = [
        item_key for item_key, state in _common.sdkQQGroupSuspectState.items()
        if state.get('last_at', 0.0) < cutoff
        and item_key not in _common.sdkQQGroupSuspectPending
        and item_key not in _common.sdkQQGroupSuspectVerifying
    ]
    for item_key in expired:
        _common.sdkQQGroupSuspectState.pop(item_key, None)
    if len(_common.sdkQQGroupSuspectGeneration) > (
        _common._policy.sdkQQGroupSuspectQueueMaxSize * _common._policy.GROUP_SUSPECT_GENERATION_COMPACT_FACTOR
    ):
        in_due = {(item[1], item[3]) for item in _common.sdkQQGroupSuspectDue}
        stale_gens = [
            item_key for item_key in _common.sdkQQGroupSuspectGeneration
            if item_key not in _common.sdkQQGroupSuspectState
            and item_key not in _common.sdkQQGroupSuspectPending
            and item_key not in _common.sdkQQGroupSuspectVerifying
            and item_key not in in_due
        ]
        for item_key in stale_gens:
            _common.sdkQQGroupSuspectGeneration.pop(item_key, None)


@_common._restore_qqguildv2_metadata
def _qq_group_suspect_step():
    now = _common.time.monotonic()
    item = None
    next_wait = None
    with _common.sdkQQGroupSuspectLock:
        _common._cleanup_expired_suspect_state_locked(now)
        while _common.sdkQQGroupSuspectDue and _common.sdkQQGroupSuspectDue[0][0] <= now:
            candidate = _common.sdkQQGroupSuspectDue.pop(0)
            c_key = (candidate[1], candidate[3])
            c_gen = candidate[4]
            if _common.sdkQQGroupSuspectPending.get(c_key) == c_gen:
                _common.sdkQQGroupSuspectPending.pop(c_key, None)
            if _common.sdkQQGroupSuspectGeneration.get(c_key, 0) != c_gen:
                # 代次已失效（期间群已恢复或被删除），直接丢弃旧任务。
                continue
            item = candidate
            break
        if item is None and _common.sdkQQGroupSuspectDue:
            next_wait = max(0.0, _common.sdkQQGroupSuspectDue[0][0] - now)
    if item is None:
        return False, next_wait
    _, bot_hash, bot_info, gid, gen = item
    _common._verify_qq_group_suspect(bot_hash, bot_info, gid, expected_generation=gen)
    return True, 0.0


@_common._restore_qqguildv2_metadata
def _qq_group_suspect_worker():
    current = _common.threading.current_thread()
    while True:
        if _common.sdkQQGroupSuspectThread is not current:
            return
        _common.sdkQQGroupSuspectEvent.clear()
        try:
            processed, next_wait = _common._qq_group_suspect_step()
        except Exception:
            _common.traceback.print_exc()
            processed, next_wait = False, 1.0
        if not processed:
            timeout = _common._policy.GROUP_BACKGROUND_CHECK_INTERVAL
            if next_wait is not None:
                timeout = min(timeout, next_wait)
            if timeout > 0.0:
                _common.sdkQQGroupSuspectEvent.wait(timeout=timeout)


@_common._restore_qqguildv2_metadata
def _ensure_qq_group_suspect_thread():
    # Global state is owned by the compatibility namespace.
    if _common.sdkQQGroupSuspectThread is not None and _common.sdkQQGroupSuspectThread.is_alive():
        return
    with _common.sdkQQGroupSuspectLock:
        if _common.sdkQQGroupSuspectThread is not None and _common.sdkQQGroupSuspectThread.is_alive():
            return
        thread = _common.threading.Thread(
            target=_common._qq_group_suspect_worker,
            daemon=True,
            name='qqguildv2-suspect-verify'
        )
        _common.sdkQQGroupSuspectThread = thread
        thread.start()


@_common._restore_qqguildv2_metadata
def _verify_qq_group_suspect(
    bot_hash, bot_info, group_openid, expected_generation=None
):
    if bot_info is None or group_openid is None or str(group_openid) == '':
        return
    bot_hash = str(bot_hash)
    gid = str(group_openid)
    key = (bot_hash, gid)
    with _common.sdkQQGroupSuspectLock:
        current_gen = _common.sdkQQGroupSuspectGeneration.get(key, 0)
        if expected_generation is not None and current_gen != expected_generation:
            return
        verify_gen = current_gen
    row = _common.qqStore.get_group(bot_hash, gid)
    if row is None or row.get('state') != 'suspect':
        _common._clear_qq_group_suspect_state(bot_hash, gid)
        return
    with _common.sdkQQGroupSuspectLock:
        if _common.sdkQQGroupSuspectGeneration.get(key, 0) != verify_gen:
            return
        _common.sdkQQGroupSuspectVerifying.add(key)
    try:
        # 复核前只清除当前群的 group_bot_state 退避，避免被自身 24h 退避短路。
        with _common.sdkQQGroupApiRateInfoLock:
            _common.sdkQQGroupApiBackoff.pop((bot_hash, 'group_bot_state', gid), None)
        api_obj = _common.API.getQQGroupBotState(bot_info)
        api_obj.metadata.group_openid = gid
        api_res = _common._do_qq_group_api_request(bot_info, api_obj, 'GET', 'group_bot_state')
    except Exception:
        _common.traceback.print_exc()
        return
    finally:
        with _common.sdkQQGroupSuspectLock:
            _common.sdkQQGroupSuspectVerifying.discard(key)
    with _common.sdkQQGroupSuspectLock:
        if _common.sdkQQGroupSuspectGeneration.get(key, 0) != verify_gen:
            return
    if (
        api_res.get('active', False)
        and api_res.get('http_status', None) == 200
        and isinstance(api_res.get('response', None), dict)
    ):
        _common.qqStore.restore_group_active_if_suspect(bot_hash, gid)
        _common._clear_qq_group_suspect_state(bot_hash, gid)
        _common._clear_qq_group_backoff_for_group(bot_hash, gid)
        return
    if _common._qq_api_result_has_code(api_res, {11255}):
        now = _common.time.monotonic()
        should_remove = False
        reschedule_delay = None
        with _common.sdkQQGroupSuspectLock:
            if _common.sdkQQGroupSuspectGeneration.get(key, 0) != verify_gen:
                return
            state = _common.sdkQQGroupSuspectState.get(key, None)
            if state is None:
                _common.sdkQQGroupSuspectState[key] = {
                    'count': 1, 'last_at': now, 'reschedules': 0
                }
                reschedule_delay = _common._policy.sdkQQGroupSuspectVerifyDelay
            else:
                prev_at = state.get('last_at', now)
                elapsed = now - prev_at
                new_count = state.get('count', 0) + 1
                state['count'] = new_count
                if new_count >= 2 and elapsed >= _common._policy.sdkQQGroupSuspectVerifyDelay:
                    should_remove = True
                    _common.sdkQQGroupSuspectState.pop(key, None)
                    _common.sdkQQGroupSuspectPending.pop(key, None)
                    _common.sdkQQGroupSuspectGeneration[key] = verify_gen + 1
                else:
                    # 间隔不足 600 秒：保留 prev_at，按剩余时间重排复核（最多 3 次）。
                    reschedules = state.get('reschedules', 0)
                    if reschedules < _common._policy.sdkQQGroupSuspectMaxReschedules:
                        state['reschedules'] = reschedules + 1
                        remaining = max(0.0, _common._policy.sdkQQGroupSuspectVerifyDelay - elapsed)
                        reschedule_delay = (
                            remaining if remaining > 0.0 else _common._policy.sdkQQGroupSuspectVerifyDelay
                        )
                    else:
                        state['last_at'] = now
        # 代次一致且复核确认 11255 后再写 group_bot_state 24h 退避。
        _common._set_qq_group_api_backoff(
            bot_hash, 'group_bot_state', gid, _common._policy.GROUP_API_SUSPECT_BACKOFF, now=now
        )
        if should_remove:
            _common.qqStore.remove_group_if_suspect(bot_hash, gid)
        elif reschedule_delay is not None:
            _common._schedule_qq_group_suspect_verify(
                bot_hash, bot_info, gid, delay=reschedule_delay, generation=verify_gen
            )
        return
    # 11253 / 网络失败 / 限流 / 退避：保持 suspect，什么都不删。
    proc = getattr(_common.OlivOS.pluginAPI, 'gProc', None)
    log_func = getattr(proc, 'log', None)
    if callable(log_func):
        log_func(
            2,
            _common.OlivOS.L10NAPI.t(
                'QQ group %s suspect review not completed; keeping suspect state (error_code=%s, error=%s)'
            ) % (
                gid,
                api_res.get('error_code', None),
                api_res.get('error', None)
            ),
            [(_common.modelName, 'default')]
        )


@_common._restore_qqguildv2_metadata
def _parse_qq_api_code_value(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        text = value.strip()
        if text == '':
            return None
        try:
            return int(text)
        except ValueError:
            return text
    return value


@_common._restore_qqguildv2_metadata
def _extract_qq_api_codes(raw_obj):
    """同时解析 err_code 与 code，避免新版 8 位 err_code 或 err_code=None 遮蔽 5 位 code。"""
    if not isinstance(raw_obj, dict):
        return None, set()
    err_code = _common._parse_qq_api_code_value(raw_obj.get('err_code', None))
    code = _common._parse_qq_api_code_value(raw_obj.get('code', None))
    all_codes = set()
    if err_code is not None:
        all_codes.add(err_code)
    if code is not None:
        all_codes.add(code)
    primary = err_code if err_code is not None else code
    return primary, all_codes


@_common._restore_qqguildv2_metadata
def _qq_api_result_has_code(api_res, target_codes):
    if not isinstance(api_res, dict):
        return False
    error_code = _common._parse_qq_api_code_value(api_res.get('error_code', None))
    if error_code in target_codes:
        return True
    _, all_codes = _common._extract_qq_api_codes(api_res.get('response', None))
    return bool(all_codes & target_codes)


@_common._restore_qqguildv2_metadata
def _do_qq_group_api_request(bot_info, api_obj, req_type, op_key, wait=False):
    # 统一请求入口:按 bot 隔离的权限禁用、群级退避与接口滑动窗口。
    raw_group_openid = getattr(api_obj, '_qq_group_openid', None)
    meta_group_openid = getattr(getattr(api_obj, 'metadata', None), 'group_openid', None)
    group_openid = raw_group_openid if raw_group_openid is not None else meta_group_openid
    if group_openid is not None:
        cleaned_gid, gid_err = _common._validate_qq_group_openid(group_openid)
        if gid_err is not None:
            return {
                'active': False,
                'http_status': None,
                'error_code': None,
                'code': None,
                'error': gid_err,
                'response': None,
                'raw_response': None,
                'denied': False,
                'rate_limited': False,
                'backed_off': False
            }
        group_openid = cleaned_gid
        if getattr(api_obj, 'metadata', None) is not None:
            api_obj.metadata.group_openid = _common.parse.quote(cleaned_gid, safe='')
    bot_hash = str(_common.OlivOS.API.getBotHash(
        bot_id=bot_info.id, platform_sdk='qqGuildv2_link', platform_platform='qqGuild',
        platform_model=bot_info.model
    ))
    if _common._check_qq_group_api_denied(bot_hash, op_key):
        return {
            'active': False,
            'http_status': None,
            'error_code': _common.qqGroupApiDeniedCode,
            'code': None,
            'error': 'QQ official API %d denied for this bot' % _common.qqGroupApiDeniedCode,
            'response': None,
            'raw_response': None,
            'denied': True,
            'rate_limited': False,
            'backed_off': False
        }
    backoff_key = (bot_hash, op_key, str(group_openid))
    now_mono = _common.time.monotonic()
    with _common.sdkQQGroupApiRateInfoLock:
        backoff_until = _common.sdkQQGroupApiBackoff.get(backoff_key, 0.0)
        if backoff_until > 0.0 and backoff_until <= now_mono:
            _common.sdkQQGroupApiBackoff.pop(backoff_key, None)
            backoff_until = 0.0
    if backoff_until > now_mono:
        return {
            'active': False, 'http_status': None, 'error_code': None,
            'code': None,
            'error': 'QQ group API backoff (%s)' % op_key, 'response': None,
            'raw_response': None,
            'denied': False, 'rate_limited': False, 'backed_off': True
        }
    if not _common._acquire_qq_group_api_rate(bot_hash, op_key, wait=wait):
        return {
            'active': False,
            'http_status': None,
            'error_code': None,
            'code': None,
            'error': 'QQ group API rate limit reached (%s)' % op_key,
            'response': None,
            'raw_response': None,
            'denied': False,
            'rate_limited': True,
            'backed_off': False
        }
    start_removal_gen = (
        _common._get_qq_group_removal_generation(bot_hash, group_openid)
        if group_openid is not None and op_key in ('group_bot_state', 'group_info')
        else None
    )
    req_observed_at = getattr(api_obj, '_qq_observed_at', None)
    observed_at = (
        (
            int(req_observed_at)
            if isinstance(req_observed_at, (int, float)) and req_observed_at > 0
            else int(_common.time.time())
        )
        if op_key in ('group_bot_state', 'group_info')
        else None
    )
    api_obj.do_api(req_type)
    raw_obj = None
    if api_obj.res is not None:
        try:
            raw_obj = _common.json.loads(api_obj.res)
        except Exception:
            raw_obj = None
    api_code, api_codes = _common._extract_qq_api_codes(raw_obj)
    api_short_code = (
        _common._parse_qq_api_code_value(raw_obj.get('code', None))
        if type(raw_obj) is dict else None
    )
    error_message = None
    if type(raw_obj) is dict:
        error_message = raw_obj.get('message', raw_obj.get('msg', None))
    flag_success = (
        api_obj.res_code is not None
        and 200 <= api_obj.res_code < 300
        and all(code_val == 0 for code_val in api_codes)
    )
    if flag_success and observed_at is not None and isinstance(raw_obj, dict):
        if op_key == 'group_bot_state':
            state_obj = raw_obj
            if (
                not any(
                    k in state_obj for k in (
                        'member_openid', 'member_role', 'allow_proactive_msg',
                        'recv_msg_setting', 'admin_permissions', 'joined_at'
                    )
                )
                and isinstance(state_obj.get('data'), dict)
            ):
                state_obj = state_obj['data']
            role_val = state_obj.get('member_role', None)
            _common._sync_qq_group_bot_state(
                bot_hash,
                group_openid,
                joined_at=state_obj.get('joined_at', None),
                member_role=role_val,
                allow_proactive_msg=state_obj.get('allow_proactive_msg', None),
                recv_msg_setting=state_obj.get('recv_msg_setting', None),
                admin_permissions=state_obj.get('admin_permissions', None),
                observed_at=observed_at,
                update_passive_limit=True,
                allow_empty_permissions=(role_val == 'member'),
                expected_removal_gen=start_removal_gen,
            )
        elif op_key == 'group_info':
            _common._sync_qq_group_info(
                bot_hash,
                group_openid,
                raw_obj,
                observed_at=observed_at,
                expected_removal_gen=start_removal_gen,
            )
    is_denied = bool(api_codes & _common.qqGroupApiDeniedCodes)
    if is_denied:
        _common._mark_qq_group_api_denied(bot_hash, op_key)
        error_message = (
            'QQ official API %d: application has no access permission '
            '(invitation whitelist required)' % _common.qqGroupApiDeniedCode
        )
    elif 11255 in api_codes and group_openid is not None:
        _common._mark_qq_group_suspect(bot_hash, bot_info, str(group_openid), op_key)
    elif bool(api_codes & {100017, 40023001}):
        _common._set_qq_group_api_backoff(
            bot_hash, op_key, str(group_openid), _common._policy.GROUP_API_THROTTLE_BACKOFF
        )
    if not flag_success and not is_denied:
        _common._log_qq_api_failure(api_obj, operation=op_key, flag_success=flag_success)
    return {
        'active': flag_success,
        'http_status': api_obj.res_code,
        'error_code': api_code,
        'code': api_short_code,
        'error': None if flag_success else error_message,
        'response': raw_obj,
        'raw_response': api_obj.res,
        'denied': is_denied,
        'rate_limited': False,
        'backed_off': False
    }


# ============ 群消息被动回复条数：群主/管理员 50 次 ============
@_common._restore_qqguildv2_metadata
def _get_qq_group_passive_limit(bot_hash, group_openid, bot_info, no_cache=False, now=None):
    """返回该群消息的被动回复次数上限（5 或 50）。

    平台 2026-11-17 起把群消息的被动回复上限分档：普通成员 5 次，机器人账号的
    开发者（管理员）是该群群主或管理员时 50 次；群内回复与群消息私聊回复共用
    同一个 msg_id 的次数上限。群内角色变化很少，结果按 (bot, group) 缓存 6 小时，
    接口不可用（11253 / 频控 / 退避）时按普通成员保守处理。
    """
    cleaned_gid, gid_err = _common._validate_qq_group_openid(group_openid)
    if gid_err is not None:
        return _common._policy.qqGroupPassiveLimitStandard
    group_openid = cleaned_gid
    bot_hash = str(bot_hash)
    cache_key = (bot_hash, group_openid)
    now = _common.time.monotonic() if now is None else now
    if not no_cache:
        with _common.sdkGroupPassiveLimitLock:
            cache_data = _common.sdkGroupPassiveLimitInfo.get(cache_key, None)
            if (
                isinstance(cache_data, dict)
                and now - cache_data.get('cached_at', 0.0) < _common._policy.sdkGroupPassiveLimitTTL
            ):
                return cache_data['limit']
        group_row = _common.qqStore.get_group(bot_hash, group_openid)
        if isinstance(group_row, dict):
            stored_role = group_row.get('member_role', None)
            stored_at = group_row.get('bot_state_updated_at', None)
            if (
                stored_role in ('member', 'admin', 'owner')
                and isinstance(stored_at, (int, float))
                and stored_at > 0
            ):
                age = max(0.0, _common.time.time() - stored_at)
                if age < _common._policy.sdkGroupPassiveLimitTTL:
                    limit = (
                        _common._policy.qqGroupPassiveLimitManager
                        if stored_role in _common._policy.qqGroupPassiveLimitRelation
                        else _common._policy.qqGroupPassiveLimitStandard
                    )
                    with _common.sdkGroupPassiveLimitLock:
                        _common.sdkGroupPassiveLimitInfo[cache_key] = {
                            'limit': limit,
                            'member_role': stored_role,
                            'cached_at': now - age
                        }
                    return limit
    req_started_at = int(_common.time.time())
    start_removal_gen = _common._get_qq_group_removal_generation(bot_hash, group_openid)
    try:
        api_obj = _common.API.getQQGroupBotState(bot_info)
        api_obj.metadata.group_openid = _common.parse.quote(group_openid, safe='')
        api_obj._qq_group_openid = group_openid
        api_obj._qq_observed_at = req_started_at
        api_result = _common._do_qq_group_api_request(
            bot_info, api_obj, 'GET', 'group_bot_state'
        )
    except Exception:
        _common.traceback.print_exc()
        return _common._policy.qqGroupPassiveLimitStandard
    member_role = None
    if api_result.get('active', False):
        response = api_result.get('response', None)
        if isinstance(response, dict):
            member_role = response.get('member_role', None)
    # 11253 也缓存：本进程已永久停用该接口，别每条消息都去撞一次。
    if api_result.get('active', False) or api_result.get('denied', False):
        with _common.sdkQQGroupStateLock:
            if _common._get_qq_group_removal_generation(bot_hash, group_openid) != start_removal_gen:
                return _common._policy.qqGroupPassiveLimitStandard
            if api_result.get('active', False):
                current_row = _common.qqStore.get_group(bot_hash, group_openid)
                if isinstance(current_row, dict):
                    cur_ts = current_row.get('bot_state_updated_at')
                    if isinstance(cur_ts, (int, float)) and cur_ts > req_started_at:
                        cur_role = current_row.get('member_role')
                        if cur_role in ('member', 'admin', 'owner'):
                            return (
                                _common._policy.qqGroupPassiveLimitManager
                                if cur_role in _common._policy.qqGroupPassiveLimitRelation
                                else _common._policy.qqGroupPassiveLimitStandard
                            )
                        return _common._policy.qqGroupPassiveLimitStandard
            limit = (
                _common._policy.qqGroupPassiveLimitManager
                if member_role in _common._policy.qqGroupPassiveLimitRelation
                else _common._policy.qqGroupPassiveLimitStandard
            )
            with _common.sdkGroupPassiveLimitLock:
                _common.sdkGroupPassiveLimitInfo[cache_key] = {
                    'limit': limit,
                    'member_role': member_role,
                    'cached_at': now
                }
            return limit
    return _common._policy.qqGroupPassiveLimitStandard


@_common._restore_qqguildv2_metadata
def get_qq_group_passive_limit(bot_info, group_openid, no_cache=False):
    """插件入口：返回群消息被动回复次数上限（普通成员 5、群主/管理员 50）。

    星号导入不会带出下划线开头的名字，插件侧要用这个公开入口。
    """
    try:
        bot_hash = _common.OlivOS.API.getBotHash(
            bot_id=bot_info.id,
            platform_sdk='qqGuildv2_link',
            platform_platform='qqGuild',
            platform_model=bot_info.model
        )
    except Exception:
        _common.traceback.print_exc()
        return _common._policy.qqGroupPassiveLimitStandard
    return _common._get_qq_group_passive_limit(bot_hash, group_openid, bot_info, no_cache=no_cache)


# ============ Tier 2:定期全量错峰校准 ============
@_common._restore_qqguildv2_metadata
def _register_qq_group_bot_for_calibration(bot_hash, bot_info):
    if bot_info is None or _common._check_qq_group_api_denied(bot_hash, 'group_member_list'):
        return
    bot_hash = str(bot_hash)
    with _common.sdkQQGroupCalibrationLock:
        _common.sdkQQGroupCalibrationBotInfo[bot_hash] = bot_info
    _common._ensure_qq_group_calibration_thread()


@_common._restore_qqguildv2_metadata
def _register_qq_group_calibration_bot(bot_hash, bot_info):
    _common._register_qq_group_bot_for_calibration(bot_hash, bot_info)


@_common._restore_qqguildv2_metadata
def _register_qq_group_for_calibration(bot_hash, bot_info, group_openid):
    if (
        bot_info is None
        or group_openid is None
        or str(group_openid) == ''
        or _common._check_qq_group_api_denied(bot_hash, 'group_member_list')
        or _common._is_qq_group_warm_daily_budget_exhausted(bot_hash)
    ):
        return
    bot_hash = str(bot_hash)
    gid = str(group_openid)
    with _common.sdkQQGroupCalibrationLock:
        _common.sdkQQGroupCalibrationBotInfo[bot_hash] = bot_info
        groups_map = _common.sdkQQGroupCalibrationGroups.setdefault(bot_hash, {})
        if gid not in groups_map and len(groups_map) < _common._policy.GROUP_CALIBRATION_QUEUE_PER_BOT:
            groups_map[gid] = 0.0
    _common._ensure_qq_group_calibration_thread()


@_common._restore_qqguildv2_metadata
def _qq_group_fetch_member_pages(
    bot_info,
    group_openid,
    bot_hash=None,
    wait=True,
    max_pages=_common._policy.GROUP_MEMBER_REFRESH_MAX_PAGES,
    start_cursor=None,
    reconcile=False,
    seen=None,
    sync_started_at=None
):
    # 全量翻页拉取(每页≤30,cursor 分页),逐页写入持久化缓存。
    initial_cursor = start_cursor if isinstance(start_cursor, str) else ''
    cursor = initial_cursor
    sync_started_at = int(_common.time.time()) if sync_started_at is None else int(sync_started_at)
    external_seen = isinstance(seen, set)
    seen_set = seen if external_seen else set()
    result = {
        'ok': False,
        'error': None,
        'error_code': None,
        'http_status': None,
        'denied': False,
        'rate_limited': False,
        'backed_off': False,
        'pages': 0,
        'members': 0,
        'next_cursor': cursor,
        'complete': False,
        'truncated': False
    }
    if bot_info is None or group_openid is None or str(group_openid) == '':
        result['error'] = 'invalid bot_info or group_openid'
        return result
    if bot_hash is None:
        bot_hash = _common.OlivOS.API.getBotHash(
            bot_id=bot_info.id,
            platform_sdk='qqGuildv2_link',
            platform_platform='qqGuild',
            platform_model=bot_info.model
        )
    while result['pages'] < max_pages:
        api_obj = _common.API.getQQGroupMembers(bot_info)
        api_obj.metadata.group_openid = str(group_openid)
        api_obj.query = {'cursor': cursor} if cursor != '' else None
        api_res = _common._do_qq_group_api_request(bot_info, api_obj, 'GET', 'group_member_list', wait=wait)
        # 只有实际发出了 HTTP 请求才计入页数，避免本地限流/禁用虚增预算消耗。
        if api_res.get('http_status') is not None:
            result['pages'] += 1
        if not api_res.get('active', False):
            result['error'] = api_res.get('error', 'api request failed')
            result['error_code'] = api_res.get('error_code', None)
            result['http_status'] = api_res.get('http_status', None)
            result['denied'] = api_res.get('denied', False)
            result['rate_limited'] = api_res.get('rate_limited', False)
            result['backed_off'] = api_res.get('backed_off', False)
            result['next_cursor'] = cursor
            return result
        response = api_res.get('response', None)
        member_list = response.get('members', None) if isinstance(response, dict) else None
        if isinstance(member_list, list) and len(member_list) > 0:
            for member_data in member_list:
                if isinstance(member_data, dict):
                    member_openid = member_data.get('member_openid', None)
                    if member_openid is not None and str(member_openid) != '':
                        seen_set.add(str(member_openid))
            _common._qq_group_member_cache_record_members(bot_hash, group_openid, member_list)
            result['members'] += len(member_list)
        next_cursor = response.get('next_cursor', '') if isinstance(response, dict) else ''
        if not isinstance(next_cursor, str) or next_cursor == '':
            result['ok'] = True
            result['next_cursor'] = ''
            result['complete'] = True
            result['truncated'] = False
            _common.qqStore.upsert_group(
                str(bot_hash), str(group_openid),
                verified_at=int(_common.time.time()), members_state='complete'
            )
            with _common.sdkQQGroupWarmLock:
                _common.sdkQQGroupWarmFailCooldown.pop((str(bot_hash), str(group_openid)), None)
            # 传入外部 seen 时支持跨轮累计后的全量差集；未传时仅单次从首页翻完才对账。
            if reconcile and seen_set and (external_seen or initial_cursor == ''):
                _common.qqStore.reconcile_group_members(
                    str(bot_hash), str(group_openid), seen_set, sync_started_at
                )
            return result
        cursor = next_cursor
        result['next_cursor'] = cursor
    # 达到页数保护上限:已拉到的部分仍然有效,保留最后一次非空游标供后续续翻。
    result['ok'] = True
    result['next_cursor'] = cursor
    result['complete'] = False
    result['truncated'] = True
    return result


@_common._restore_qqguildv2_metadata
def _qq_group_calibration_tick(now=None, per_tick=None):
    """执行单轮两段式校准入队：优先队列 -> SQL 巡检，具体节流交给后台续翻 worker。"""
    now_ts = int(_common.time.time()) if now is None else int(now)
    limit = max(0, _common._policy.sdkQQGroupCalibrationPerTick if per_tick is None else int(per_tick))
    if limit == 0:
        return 0
    active_since = now_ts - _common._policy.sdkQQGroupCalibrationActiveWindow
    stale_before = now_ts - _common._policy.sdkQQGroupCalibrationStaleAge
    enqueued = 0
    stage1_by_bot = {}
    with _common.sdkQQGroupCalibrationLock:
        bot_items = list(_common.sdkQQGroupCalibrationBotInfo.items())
    # 第一段：优先队列（_register_qq_group_for_calibration 登记的刚需群），受 per_tick 限制。
    for bot_hash, bot_info in bot_items:
        if (
            bot_info is None
            or _common._check_qq_group_api_denied(bot_hash, 'group_member_list')
            or _common._is_qq_group_warm_daily_budget_exhausted(bot_hash)
        ):
            continue
        with _common.sdkQQGroupCalibrationLock:
            priority_groups = _common.sdkQQGroupCalibrationGroups.pop(bot_hash, None)
        if not priority_groups:
            continue
        bot_enqueued = 0
        remaining = {}
        group_keys = list(priority_groups)
        for idx, group_openid in enumerate(group_keys):
            if bot_enqueued >= limit:
                for rest_gid in group_keys[idx:]:
                    remaining[rest_gid] = priority_groups[rest_gid]
                break
            if (
                _common._check_qq_group_api_denied(bot_hash, 'group_member_list')
                or _common._is_qq_group_warm_daily_budget_exhausted(bot_hash)
            ):
                break
            row = _common.qqStore.get_group(bot_hash, group_openid)
            if row is None or row.get('state') != 'active':
                continue
            verified_at = row.get('verified_at', None)
            if (
                row.get('members_state') == 'complete'
                and verified_at is not None
                and verified_at >= stale_before
            ):
                continue
            if _common._enqueue_qq_group_warm(
                bot_hash, bot_info, group_openid, start_cursor='', allow_complete=True
            ):
                enqueued += 1
                bot_enqueued += 1
        stage1_by_bot[bot_hash] = bot_enqueued
        if (
            remaining
            and not _common._check_qq_group_api_denied(bot_hash, 'group_member_list')
            and not _common._is_qq_group_warm_daily_budget_exhausted(bot_hash)
        ):
            with _common.sdkQQGroupCalibrationLock:
                existing = _common.sdkQQGroupCalibrationGroups.setdefault(bot_hash, {})
                for rest_gid, ts in remaining.items():
                    if rest_gid not in existing and len(existing) < _common._policy.GROUP_CALIBRATION_QUEUE_PER_BOT:
                        existing[rest_gid] = ts
    # 第二段：SQL 巡检，为每个未禁用且预算未耗尽的 bot 拉取 14 天内活跃且未完整/超 7 天未校准的群。
    for bot_hash, bot_info in bot_items:
        if (
            bot_info is None
            or _common._check_qq_group_api_denied(bot_hash, 'group_member_list')
            or _common._is_qq_group_warm_daily_budget_exhausted(bot_hash)
        ):
            continue
        bot_remaining = max(0, limit - stage1_by_bot.get(bot_hash, 0))
        if bot_remaining == 0:
            continue
        sql_groups = _common.qqStore.list_groups_for_calibration(
            bot_hash, active_since, stale_before, bot_remaining
        )
        for group_openid in sql_groups:
            if (
                _common._check_qq_group_api_denied(bot_hash, 'group_member_list')
                or _common._is_qq_group_warm_daily_budget_exhausted(bot_hash)
            ):
                break
            if _common._enqueue_qq_group_warm(
                bot_hash, bot_info, group_openid, start_cursor='', allow_complete=True
            ):
                enqueued += 1
    return enqueued


@_common._restore_qqguildv2_metadata
def _qq_group_calibration_loop():
    while True:
        _common.time.sleep(_common._policy.sdkQQGroupCalibrationCheckInterval)
        try:
            _common._qq_group_calibration_tick()
        except Exception:
            _common.traceback.print_exc()


@_common._restore_qqguildv2_metadata
def _ensure_qq_group_calibration_thread():
    # Global state is owned by the compatibility namespace.
    if _common.sdkQQGroupCalibrationThread is not None and _common.sdkQQGroupCalibrationThread.is_alive():
        return
    with _common.sdkQQGroupCalibrationLock:
        if _common.sdkQQGroupCalibrationThread is not None and _common.sdkQQGroupCalibrationThread.is_alive():
            return
        _common.sdkQQGroupCalibrationThread = _common.threading.Thread(
            target=_common._qq_group_calibration_loop,
            daemon=True,
            name='qqguildv2-calibration'
        )
        _common.sdkQQGroupCalibrationThread.start()


@_common._restore_qqguildv2_metadata
def _reset_qq_group_warming_state(bot_hash, group_openid):
    # 原子把处于 warming 的群回退为 active，防止复活已删群或降级已 complete 群。
    if group_openid is None or str(group_openid) == '':
        return False
    return _common.qqStore.reset_group_warming(str(bot_hash), str(group_openid))


@_common._restore_qqguildv2_metadata
def _reset_dropped_warm_groups(dropped_keys):
    # 只负责锁外复位被淘汰群的 warming 状态；Pending 占位由调用方在复位完成后释放。
    if not dropped_keys:
        return
    for old_key in dropped_keys:
        _common._reset_qq_group_warming_state(old_key[0], old_key[1])


@_common._restore_qqguildv2_metadata
def _evict_warm_queue_for_slot_locked():
    # 持 sdkQQGroupWarmLock 淘汰满队旧任务：不提前释放 Pending，阻止复位前并发重入。
    dropped_keys = []
    while (
        len(_common.sdkQQGroupWarmQueue) >= _common._policy.sdkQQGroupWarmQueueMaxSize
        and _common.sdkQQGroupWarmQueue
    ):
        old_task = _common._pop_warm_queue_victim_locked()
        old_key = (old_task[0], old_task[2])
        _common.sdkQQGroupWarmSeen.pop(old_key, None)
        _common.sdkQQGroupWarmStartedAt.pop(old_key, None)
        dropped_keys.append(old_key)
    return dropped_keys


@_common._restore_qqguildv2_metadata
def _finalize_dropped_warm_groups(dropped_keys):
    # 锁外完成 DB warming 复位，再在 finally 里持锁释放 Pending 占位。
    if not dropped_keys:
        return
    try:
        _common._reset_dropped_warm_groups(dropped_keys)
    finally:
        with _common.sdkQQGroupWarmLock:
            for old_key in dropped_keys:
                _common.sdkQQGroupWarmPending.discard(old_key)


@_common._restore_qqguildv2_metadata
def _clear_qq_group_warm_for_group(bot_hash, group_openid):
    if group_openid is None or str(group_openid) == '':
        return
    bot_hash_str = str(bot_hash)
    gid = str(group_openid)
    key = (bot_hash_str, gid)
    with _common.sdkQQGroupWarmLock:
        kept_queue = _common.deque()
        removed_in_queue = False
        while _common.sdkQQGroupWarmQueue:
            task = _common.sdkQQGroupWarmQueue.popleft()
            if task[0] == bot_hash_str and task[2] == gid:
                removed_in_queue = True
                continue
            kept_queue.append(task)
        _common.sdkQQGroupWarmQueue.extend(kept_queue)
        # 只有真正从队列里移除了该群任务，才清理 Pending/Seen/StartedAt；
        # 若任务正被 worker 在途执行，保持这些状态由该任务自己的收尾路径释放，
        # 避免破坏 Pending 的单一所有权。
        if removed_in_queue:
            _common.sdkQQGroupWarmPending.discard(key)
            _common.sdkQQGroupWarmSeen.pop(key, None)
            _common.sdkQQGroupWarmStartedAt.pop(key, None)
        _common.sdkQQGroupWarmFailCooldown.pop(key, None)


@_common._restore_qqguildv2_metadata
def _clear_qq_group_warm_for_bot(bot_hash):
    bot_hash = str(bot_hash)
    removed_keys = []
    with _common.sdkQQGroupWarmLock:
        kept_queue = _common.deque()
        while _common.sdkQQGroupWarmQueue:
            task = _common.sdkQQGroupWarmQueue.popleft()
            if task[0] == bot_hash:
                task_key = (task[0], task[2])
                _common.sdkQQGroupWarmPending.discard(task_key)
                _common.sdkQQGroupWarmSeen.pop(task_key, None)
                _common.sdkQQGroupWarmStartedAt.pop(task_key, None)
                removed_keys.append(task_key)
            else:
                kept_queue.append(task)
        _common.sdkQQGroupWarmQueue.extend(kept_queue)
        _common.sdkQQGroupWarmRateLimitUntilByBot.pop(bot_hash, None)
    for old_bh, old_gid in removed_keys:
        _common._reset_qq_group_warming_state(old_bh, old_gid)


@_common._restore_qqguildv2_metadata
def _get_qq_group_warm_daily_key(bot_hash, day_str=None):
    today = _common.time.strftime('%Y-%m-%d') if day_str is None else str(day_str)
    return (str(bot_hash), today)


@_common._restore_qqguildv2_metadata
def _get_qq_group_warm_daily_remaining(bot_hash, day_str=None):
    key = _common._get_qq_group_warm_daily_key(bot_hash, day_str=day_str)
    with _common.sdkQQGroupWarmDailyLock:
        used = _common.sdkQQGroupWarmDailyPages.get(key, 0)
    return max(0, int(_common._policy.sdkQQGroupWarmDailyPageLimit) - int(used))


@_common._restore_qqguildv2_metadata
def _is_qq_group_warm_daily_budget_exhausted(bot_hash, day_str=None):
    key = _common._get_qq_group_warm_daily_key(bot_hash, day_str=day_str)
    with _common.sdkQQGroupWarmDailyLock:
        return _common.sdkQQGroupWarmDailyPages.get(key, 0) >= _common._policy.sdkQQGroupWarmDailyPageLimit


@_common._restore_qqguildv2_metadata
def _add_qq_group_warm_daily_pages(bot_hash, pages, day_str=None):
    pages = int(pages or 0)
    if pages <= 0:
        return 0
    today = _common.time.strftime('%Y-%m-%d') if day_str is None else str(day_str)
    key = (str(bot_hash), today)
    with _common.sdkQQGroupWarmDailyLock:
        stale_keys = [item_key for item_key in _common.sdkQQGroupWarmDailyPages if item_key[1] != today]
        for stale_key in stale_keys:
            _common.sdkQQGroupWarmDailyPages.pop(stale_key, None)
        total = _common.sdkQQGroupWarmDailyPages.get(key, 0) + pages
        _common.sdkQQGroupWarmDailyPages[key] = total
        return total


@_common._restore_qqguildv2_metadata
def _pop_warm_queue_victim_locked():
    # 队列满时优先淘汰当日预算已耗尽 bot 的排队任务，否则淘汰队头最旧任务。
    for idx, queued_task in enumerate(_common.sdkQQGroupWarmQueue):
        if _common._is_qq_group_warm_daily_budget_exhausted(queued_task[0]):
            del _common.sdkQQGroupWarmQueue[idx]
            return queued_task
    return _common.sdkQQGroupWarmQueue.popleft()


@_common._restore_qqguildv2_metadata
def _set_qq_group_warm_fail_cooldown_locked(key):
    now_mono = _common.time.monotonic()
    if len(_common.sdkQQGroupWarmFailCooldown) >= _common._policy.GROUP_WARM_COOLDOWN_SWEEP_THRESHOLD:
        expired = [k for k, v in _common.sdkQQGroupWarmFailCooldown.items() if v <= now_mono]
        for expired_key in expired:
            _common.sdkQQGroupWarmFailCooldown.pop(expired_key, None)
    _common.sdkQQGroupWarmFailCooldown[key] = now_mono + _common._policy.sdkQQGroupWarmFailCooldownSeconds


@_common._restore_qqguildv2_metadata
def _enqueue_qq_group_warm(
    bot_hash,
    bot_info,
    group_openid,
    start_cursor='',
    initial_seen=None,
    scan_started_at=None,
    allow_complete=False
):
    if (
        bot_info is None
        or group_openid is None
        or str(group_openid) == ''
        or _common._check_qq_group_api_denied(bot_hash, 'group_member_list')
        or _common._is_qq_group_warm_daily_budget_exhausted(bot_hash)
    ):
        return False
    bot_hash = str(bot_hash)
    gid = str(group_openid)
    cursor = start_cursor if isinstance(start_cursor, str) else ''
    key = (bot_hash, gid)
    started_at = int(_common.time.time()) if scan_started_at is None else int(scan_started_at)
    # 先在锁内检查 pending 与失败冷却并占位，释放锁后再执行 store 原子置 warming，避免锁嵌套。
    with _common.sdkQQGroupWarmLock:
        if key in _common.sdkQQGroupWarmPending:
            return False
        now_mono = _common.time.monotonic()
        cooldown_until = _common.sdkQQGroupWarmFailCooldown.get(key, 0.0)
        if cooldown_until > now_mono:
            return False
        if cooldown_until > 0.0:
            _common.sdkQQGroupWarmFailCooldown.pop(key, None)
        _common.sdkQQGroupWarmPending.add(key)
    marked_warming = False
    can_enqueue = False
    try:
        marked_warming = _common.qqStore.mark_group_warming(bot_hash, gid)
        if marked_warming:
            can_enqueue = True
        elif allow_complete:
            row = _common.qqStore.get_group(bot_hash, gid)
            if (
                row is not None
                and row.get('state') == 'active'
                and row.get('members_state') == 'complete'
            ):
                can_enqueue = True
    except Exception:
        with _common.sdkQQGroupWarmLock:
            _common.sdkQQGroupWarmPending.discard(key)
        raise
    if not can_enqueue:
        with _common.sdkQQGroupWarmLock:
            _common.sdkQQGroupWarmPending.discard(key)
        return False
    dropped_keys = []
    aborted = False
    with _common.sdkQQGroupWarmLock:
        if _common._check_qq_group_api_denied(bot_hash, 'group_member_list'):
            aborted = True
        else:
            dropped_keys = _common._evict_warm_queue_for_slot_locked()
            if cursor == '':
                _common.sdkQQGroupWarmSeen[key] = set(initial_seen) if initial_seen else set()
                _common.sdkQQGroupWarmStartedAt[key] = started_at
            elif initial_seen is not None:
                _common.sdkQQGroupWarmSeen[key] = set(initial_seen)
                _common.sdkQQGroupWarmStartedAt[key] = started_at
            else:
                _common.sdkQQGroupWarmSeen.pop(key, None)
                _common.sdkQQGroupWarmStartedAt.pop(key, None)
            _common.sdkQQGroupWarmQueue.append((bot_hash, bot_info, gid, cursor, 0, 0))
    if aborted:
        try:
            if marked_warming:
                _common._reset_qq_group_warming_state(bot_hash, gid)
        finally:
            with _common.sdkQQGroupWarmLock:
                _common.sdkQQGroupWarmPending.discard(key)
        return False
    try:
        _common._finalize_dropped_warm_groups(dropped_keys)
    finally:
        # 即使复位被淘汰群时抛异常，也要保证新任务能被唤醒调度。
        _common.sdkQQGroupWarmEvent.set()
        _common._ensure_qq_group_warm_thread()
    return True


@_common._restore_qqguildv2_metadata
def _qq_group_warm_step_with_wait():
    task = None
    min_wait = None
    now_mono = _common.time.monotonic()
    with _common.sdkQQGroupWarmLock:
        expired_bots = [
            bh for bh, until in _common.sdkQQGroupWarmRateLimitUntilByBot.items()
            if until <= now_mono
        ]
        for bh in expired_bots:
            _common.sdkQQGroupWarmRateLimitUntilByBot.pop(bh, None)
        queue_len = len(_common.sdkQQGroupWarmQueue)
        if queue_len == 0:
            return False, None
        for _ in range(queue_len):
            candidate = _common.sdkQQGroupWarmQueue.popleft()
            c_bot_hash = candidate[0]
            if _common._check_qq_group_api_denied(c_bot_hash, 'group_member_list'):
                task = candidate
                break
            if _common._is_qq_group_warm_daily_budget_exhausted(c_bot_hash):
                # 每日页预算达上限：保留任务放回队尾，不出队、不消耗接口配额。
                _common.sdkQQGroupWarmQueue.append(candidate)
                wait_sec = _common._policy.sdkQQGroupWarmDailyWaitTimeout
                min_wait = wait_sec if min_wait is None else min(min_wait, wait_sec)
                continue
            rl_until = _common.sdkQQGroupWarmRateLimitUntilByBot.get(c_bot_hash, 0.0)
            if rl_until > now_mono:
                # 该 bot 仍在限流冷却期：放回队尾，继续尝试执行其它 bot 的任务。
                _common.sdkQQGroupWarmQueue.append(candidate)
                wait_sec = max(0.0, rl_until - now_mono)
                min_wait = wait_sec if min_wait is None else min(min_wait, wait_sec)
                continue
            task = candidate
            break
    if task is None:
        return False, min_wait
    if len(task) >= 6:
        bot_hash, bot_info, gid, cursor, rounds, rate_waits = task[:6]
    else:
        bot_hash, bot_info, gid, cursor, rounds = task
        rate_waits = 0
    key = (bot_hash, gid)
    if _common._check_qq_group_api_denied(bot_hash, 'group_member_list'):
        _common._reset_qq_group_warming_state(bot_hash, gid)
        with _common.sdkQQGroupWarmLock:
            _common.sdkQQGroupWarmPending.discard(key)
            _common.sdkQQGroupWarmSeen.pop(key, None)
            _common.sdkQQGroupWarmStartedAt.pop(key, None)
        return True, 0.0
    row = _common.qqStore.get_group(bot_hash, gid)
    if row is None or row.get('state') != 'active':
        if row is not None:
            _common._reset_qq_group_warming_state(bot_hash, gid)
        with _common.sdkQQGroupWarmLock:
            _common.sdkQQGroupWarmPending.discard(key)
            _common.sdkQQGroupWarmSeen.pop(key, None)
            _common.sdkQQGroupWarmStartedAt.pop(key, None)
        return True, 0.0
    with _common.sdkQQGroupWarmLock:
        seen_set = _common.sdkQQGroupWarmSeen.get(key, None)
        scan_started_at = _common.sdkQQGroupWarmStartedAt.get(key, None)
        if seen_set is None and cursor == '' and rounds == 0:
            seen_set = set()
            _common.sdkQQGroupWarmSeen[key] = seen_set
        if seen_set is not None and scan_started_at is None:
            scan_started_at = int(_common.time.time())
            _common.sdkQQGroupWarmStartedAt[key] = scan_started_at
    try:
        fetch_result = _common._qq_group_fetch_member_pages(
            bot_info,
            gid,
            bot_hash=bot_hash,
            wait=False,
            max_pages=_common._policy.sdkQQGroupWarmPageBatch,
            start_cursor=cursor,
            reconcile=True,
            seen=seen_set,
            sync_started_at=scan_started_at
        )
    except Exception:
        _common.traceback.print_exc()
        _common._finish_qq_group_warm_failure(bot_hash, gid, key)
        return True, 0.0
    _common._add_qq_group_warm_daily_pages(bot_hash, fetch_result.get('pages', 0))
    if fetch_result.get('complete', False):
        with _common.sdkQQGroupWarmLock:
            _common.sdkQQGroupWarmPending.discard(key)
            _common.sdkQQGroupWarmSeen.pop(key, None)
            _common.sdkQQGroupWarmStartedAt.pop(key, None)
            _common.sdkQQGroupWarmFailCooldown.pop(key, None)
        return True, 0.0
    if fetch_result.get('ok', False):
        next_cursor = fetch_result.get('next_cursor', '')
        next_round = rounds + 1
        if (
            isinstance(next_cursor, str)
            and next_cursor != ''
            and next_round < _common._policy.sdkQQGroupWarmMaxRounds
        ):
            with _common.sdkQQGroupWarmLock:
                dropped_keys = _common._evict_warm_queue_for_slot_locked()
                _common.sdkQQGroupWarmPending.add(key)
                _common.sdkQQGroupWarmQueue.append((bot_hash, bot_info, gid, next_cursor, next_round, 0))
            _common._finalize_dropped_warm_groups(dropped_keys)
            return True, 0.0
        _common._finish_qq_group_warm_failure(bot_hash, gid, key)
        proc = getattr(_common.OlivOS.pluginAPI, 'gProc', None)
        log_func = getattr(proc, 'log', None)
        if callable(log_func):
            log_func(
                2,
                _common.OlivOS.L10NAPI.t(
                    'QQ group %s member background paging reached the round limit (%d); '
                    'falling back to incremental cache'
                ) % (
                    gid,
                    _common._policy.sdkQQGroupWarmMaxRounds
                ),
                [(_common.modelName, 'default')]
            )
        return True, 0.0
    if (
        fetch_result.get('rate_limited', False)
        and not fetch_result.get('denied', False)
        and not fetch_result.get('backed_off', False)
    ):
        next_rate_waits = rate_waits + 1
        if next_rate_waits < _common._policy.sdkQQGroupWarmMaxRateWaits:
            resume_cursor = fetch_result.get('next_cursor', cursor)
            with _common.sdkQQGroupWarmLock:
                dropped_keys = _common._evict_warm_queue_for_slot_locked()
                _common.sdkQQGroupWarmPending.add(key)
                _common.sdkQQGroupWarmQueue.append(
                    (bot_hash, bot_info, gid, resume_cursor, rounds, next_rate_waits)
                )
                prev_until = _common.sdkQQGroupWarmRateLimitUntilByBot.get(bot_hash, 0.0)
                _common.sdkQQGroupWarmRateLimitUntilByBot[bot_hash] = max(
                    prev_until,
                    _common.time.monotonic() + _common._policy.sdkQQGroupWarmRateLimitWait
                )
            _common._finalize_dropped_warm_groups(dropped_keys)
            return True, 0.0
    # 失败（denied / backed_off / 连续限流超限 / 其它错误）回退 warming 状态并写入群级失败冷却。
    _common._finish_qq_group_warm_failure(bot_hash, gid, key)
    proc = getattr(_common.OlivOS.pluginAPI, 'gProc', None)
    log_func = getattr(proc, 'log', None)
    if callable(log_func):
        log_func(
            2,
            _common.OlivOS.L10NAPI.t(
                'QQ group %s member background paging stopped; falling back to incremental cache '
                '(denied=%s, rate_limited=%s, backed_off=%s, http_status=%s, error_code=%s, error=%s)'
            ) % (
                gid,
                fetch_result.get('denied', False),
                fetch_result.get('rate_limited', False),
                fetch_result.get('backed_off', False),
                fetch_result.get('http_status', None),
                fetch_result.get('error_code', None),
                fetch_result.get('error', None)
            ),
            [(_common.modelName, 'default')]
        )
    return True, 0.0


@_common._restore_qqguildv2_metadata
def _qq_group_warm_step():
    processed, _ = _common._qq_group_warm_step_with_wait()
    return processed


@_common._restore_qqguildv2_metadata
def _qq_group_warm_worker():
    current = _common.threading.current_thread()
    while True:
        if _common.sdkQQGroupWarmThread is not current:
            return
        _common.sdkQQGroupWarmEvent.clear()
        try:
            processed, next_wait = _common._qq_group_warm_step_with_wait()
        except Exception:
            _common.traceback.print_exc()
            processed, next_wait = False, 1.0
        if processed:
            if _common._policy.sdkQQGroupWarmSpacing > 0.0:
                _common.sdkQQGroupWarmEvent.wait(timeout=_common._policy.sdkQQGroupWarmSpacing)
        else:
            wait_timeout = _common._policy.GROUP_BACKGROUND_CHECK_INTERVAL if next_wait is None else next_wait
            if wait_timeout > 0.0:
                _common.sdkQQGroupWarmEvent.wait(timeout=wait_timeout)


@_common._restore_qqguildv2_metadata
def _ensure_qq_group_warm_thread():
    # Global state is owned by the compatibility namespace.
    if _common.sdkQQGroupWarmThread is not None and _common.sdkQQGroupWarmThread.is_alive():
        return
    with _common.sdkQQGroupWarmLock:
        if _common.sdkQQGroupWarmThread is not None and _common.sdkQQGroupWarmThread.is_alive():
            return
        thread = _common.threading.Thread(
            target=_common._qq_group_warm_worker,
            daemon=True,
            name='qqguildv2-member-warm'
        )
        _common.sdkQQGroupWarmThread = thread
        thread.start()


@_common._restore_qqguildv2_metadata
def _clear_qq_group_tier1_for_bot(bot_hash):
    bot_hash = str(bot_hash)
    with _common.sdkQQGroupTier1Lock:
        kept_queue = _common.deque()
        while _common.sdkQQGroupTier1Queue:
            task = _common.sdkQQGroupTier1Queue.popleft()
            if task[0] == bot_hash:
                _common.sdkQQGroupTier1Pending.discard((task[0], task[2], task[3]))
            else:
                kept_queue.append(task)
        _common.sdkQQGroupTier1Queue.extend(kept_queue)
        kept_delayed = []
        for due_at, task in _common.sdkQQGroupTier1Delayed:
            if task[0] == bot_hash:
                _common.sdkQQGroupTier1Pending.discard((task[0], task[2], task[3]))
            else:
                kept_delayed.append((due_at, task))
        _common.sdkQQGroupTier1Delayed[:] = kept_delayed


@_common._restore_qqguildv2_metadata
def _enqueue_qq_group_tier1(bot_hash, bot_info, group_openid, member_openid, attempt=0):
    if (
        bot_info is None
        or group_openid is None
        or str(group_openid) == ''
        or member_openid is None
        or str(member_openid) == ''
        or _common._check_qq_group_api_denied(bot_hash, 'group_member_info')
    ):
        return False
    bot_hash = str(bot_hash)
    gid = str(group_openid)
    mid = str(member_openid)
    key = (bot_hash, gid, mid)
    with _common.sdkQQGroupTier1Lock:
        if key in _common.sdkQQGroupTier1Pending:
            return False
        while (
            len(_common.sdkQQGroupTier1Queue) + len(_common.sdkQQGroupTier1Delayed)
            >= _common._policy.sdkQQGroupTier1MaxSize
        ):
            if _common.sdkQQGroupTier1Queue:
                old_task = _common.sdkQQGroupTier1Queue.popleft()
            elif _common.sdkQQGroupTier1Delayed:
                _, old_task = _common.sdkQQGroupTier1Delayed.pop(0)
            else:
                break
            _common.sdkQQGroupTier1Pending.discard((old_task[0], old_task[2], old_task[3]))
        _common.sdkQQGroupTier1Pending.add(key)
        _common.sdkQQGroupTier1Queue.append((bot_hash, bot_info, gid, mid, int(attempt)))
    _common.sdkQQGroupTier1Event.set()
    _common._ensure_qq_group_tier1_thread()
    return True


@_common._restore_qqguildv2_metadata
def _qq_group_member_tier1_complete(bot_hash, bot_info, group_openid, member_openid):
    # Tier 1 补全:调一次单成员接口(30 QPM,不等待),返回执行状态供 worker 决定是否重试。
    if _common._check_qq_group_api_denied(bot_hash, 'group_member_info'):
        return 'denied'
    try:
        _common._register_qq_group_calibration_bot(bot_hash, bot_info)
        api_obj = _common.API.getQQGroupMemberInfo(bot_info)
        api_obj.metadata.group_openid = str(group_openid)
        api_obj.metadata.member_openid = str(member_openid)
        api_res = _common._do_qq_group_api_request(bot_info, api_obj, 'GET', 'group_member_info')
        if (
            api_res.get('denied', False)
            or _common._qq_api_result_has_code(api_res, _common.qqGroupApiDeniedCodes)
        ):
            return 'denied'
        if api_res.get('backed_off', False):
            return 'failed'
        if _common._qq_api_result_has_code(api_res, {11255}):
            # 11255 群异常已交给 suspect 流程，单成员不再重试。
            return 'suspect'
        if api_res.get('rate_limited', False):
            return 'retry'
        response = api_res.get('response', None)
        if not api_res.get('active', False) or not isinstance(response, dict):
            http_status = api_res.get('http_status', None)
            if http_status is None or (isinstance(http_status, int) and http_status >= 500):
                return 'retry'
            return 'failed'
        member_role = response.get('member_role', None)
        _common._register_qq_user_info(
            bot_hash,
            {
                'member_openid': response.get('member_openid', member_openid),
                'username': response.get('username', None),
                'bot': response.get('bot', None),
                'joined_at': response.get('joined_at', None),
                'union_openid': response.get('union_openid', None),
                'member_nickname': response.get('member_nickname', None)
            },
            role=member_role,
            chat_type='qq_group',
            chat_id=str(group_openid),
            source='api'
        )
        return 'ok'
    except Exception:
        _common.traceback.print_exc()
        return 'retry'


@_common._restore_qqguildv2_metadata
def _qq_group_tier1_step():
    now = _common.time.monotonic()
    task = None
    next_wait = None
    with _common.sdkQQGroupTier1Lock:
        while _common.sdkQQGroupTier1Delayed and _common.sdkQQGroupTier1Delayed[0][0] <= now:
            _, due_task = _common.sdkQQGroupTier1Delayed.pop(0)
            _common.sdkQQGroupTier1Queue.append(due_task)
        if _common.sdkQQGroupTier1Queue:
            task = _common.sdkQQGroupTier1Queue.popleft()
        elif _common.sdkQQGroupTier1Delayed:
            next_wait = max(0.0, _common.sdkQQGroupTier1Delayed[0][0] - now)
    if task is None:
        return False, next_wait
    bot_hash, bot_info, gid, mid, attempt = task
    key = (bot_hash, gid, mid)
    if _common._check_qq_group_api_denied(bot_hash, 'group_member_info'):
        with _common.sdkQQGroupTier1Lock:
            _common.sdkQQGroupTier1Pending.discard(key)
        _common._clear_qq_group_tier1_for_bot(bot_hash)
        return True, 0.0
    status = _common._qq_group_member_tier1_complete(bot_hash, bot_info, gid, mid)
    if status == 'denied':
        with _common.sdkQQGroupTier1Lock:
            _common.sdkQQGroupTier1Pending.discard(key)
        _common._clear_qq_group_tier1_for_bot(bot_hash)
        return True, 0.0
    if status == 'retry' and attempt < len(_common._policy.sdkQQGroupTier1RetryDelays):
        delay = _common._policy.sdkQQGroupTier1RetryDelays[attempt]
        due_at = _common.time.monotonic() + delay
        next_task = (bot_hash, bot_info, gid, mid, attempt + 1)
        with _common.sdkQQGroupTier1Lock:
            if _common._check_qq_group_api_denied(bot_hash, 'group_member_info'):
                _common.sdkQQGroupTier1Pending.discard(key)
                return True, 0.0
            # 重排任务留在 pending 集合防重复入队，按到期时间有序放进延迟表。
            _common.sdkQQGroupTier1Delayed.append((due_at, next_task))
            _common.sdkQQGroupTier1Delayed.sort(key=_common._restore_qqguildv2_metadata(lambda item: item[0]))
        _common.sdkQQGroupTier1Event.set()
        return True, 0.0
    with _common.sdkQQGroupTier1Lock:
        _common.sdkQQGroupTier1Pending.discard(key)
    return True, 0.0


@_common._restore_qqguildv2_metadata
def _qq_group_tier1_worker():
    current = _common.threading.current_thread()
    while True:
        if _common.sdkQQGroupTier1Thread is not current:
            return
        _common.sdkQQGroupTier1Event.clear()
        try:
            processed, next_wait = _common._qq_group_tier1_step()
        except Exception:
            _common.traceback.print_exc()
            processed, next_wait = False, 1.0
        if processed:
            if _common._policy.sdkQQGroupTier1Spacing > 0.0:
                _common.time.sleep(_common._policy.sdkQQGroupTier1Spacing)
        else:
            timeout = _common._policy.GROUP_BACKGROUND_CHECK_INTERVAL
            if next_wait is not None:
                timeout = min(timeout, next_wait)
            if timeout > 0.0:
                _common.sdkQQGroupTier1Event.wait(timeout=timeout)


@_common._restore_qqguildv2_metadata
def _ensure_qq_group_tier1_thread():
    # Global state is owned by the compatibility namespace.
    if _common.sdkQQGroupTier1Thread is not None and _common.sdkQQGroupTier1Thread.is_alive():
        return
    with _common.sdkQQGroupTier1Lock:
        if _common.sdkQQGroupTier1Thread is not None and _common.sdkQQGroupTier1Thread.is_alive():
            return
        thread = _common.threading.Thread(
            target=_common._qq_group_tier1_worker,
            daemon=True,
            name='qqguildv2-member-tier1'
        )
        _common.sdkQQGroupTier1Thread = thread
        thread.start()


class event_action_common(object):
    @_common._restore_qqguildv2_metadata
    def _mark_qq_group_suspect_from_event(target_event, chat_id, op_key):
        if target_event is None or chat_id is None or str(chat_id) == '':
            return
        bot_info = getattr(target_event, 'bot_info', None)
        if bot_info is None:
            return
        bot_hash = getattr(bot_info, 'hash', None)
        if bot_hash is None or str(bot_hash) == '':
            return
        try:
            sdk_bot_info = _common.get_SDK_bot_info_from_Event(target_event)
        except Exception:
            sdk_bot_info = None
        _common._mark_qq_group_suspect(bot_hash, sdk_bot_info, str(chat_id), op_key)

    @_common._restore_qqguildv2_metadata
    def _check_qq_group_send_result_suspect(target_event, chat_type, chat_id, result):
        if chat_type != 'qq_group' or not isinstance(result, dict):
            return
        if _common._qq_api_result_has_code(result.get('data', None), {11255}):
            _common.event_action._mark_qq_group_suspect_from_event(
                target_event, chat_id, 'send_message'
            )

    @_common._restore_qqguildv2_metadata
    def _check_qq_group_api_obj_suspect(target_event, type_chat, chat_id, api_obj, op_key):
        if type_chat != 'qq_groups' or api_obj is None:
            return
        raw_obj = _common.init_api_json(getattr(api_obj, 'res', None))
        _, all_codes = _common._extract_qq_api_codes(raw_obj)
        if 11255 in all_codes:
            _common.event_action._mark_qq_group_suspect_from_event(
                target_event, chat_id, op_key
            )
