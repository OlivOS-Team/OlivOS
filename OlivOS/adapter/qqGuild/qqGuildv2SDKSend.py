# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/qqGuildv2SDKSend.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   被动路由、发送编排、重试与查询结果
'''


from . import qqGuildv2SDKCommon as _common


def _finish_qq_active_result(target_event, api_obj, chat_type, chat_id, result, allow_length_fallback):
    """Post-process an already issued active fallback, preserving the action hooks."""
    result = _common.event_action._retry_qq_send(
        target_event, api_obj, chat_type, chat_id, None, None, result
    )
    if allow_length_fallback:
        result = _common.event_action._fallback_qq_length_send(
            target_event, api_obj, chat_type, chat_id, None, None, result
        )
    _common.event_action._check_qq_group_send_result_suspect(target_event, chat_type, chat_id, result)
    return result


def _qq_standard_group_fields(response, group_id, data):
    """Single-item field mapping; filtering and active/fallback rules stay at the callers."""
    data['id'] = None if group_id is None else str(group_id)
    data['name'] = response.get('name', response.get('title', None))
    data['memo'] = response.get('topic', response.get('description', None))
    data['max_member_count'] = response.get('max_member_count', response.get('max_members_count', 0))
    data['extra'] = _common.copy.deepcopy(response)
    return data


def _log_qq_api_failure(api_obj=None, operation='', target_event=None, detail=None, flag_success=None, level=3):
    """统一把失败 API 响应的错误码与原始响应打印到终端，不按错误码白名单过滤。"""
    if api_obj is None:
        return
    raw_obj = None
    if getattr(api_obj, 'res', None) is not None:
        raw_obj = _common.init_api_json(api_obj.res)
    api_code = None
    if isinstance(raw_obj, dict):
        api_code = raw_obj.get('err_code', None)
        if api_code is None:
            api_code = raw_obj.get('code', None)
    res_code = getattr(api_obj, 'res_code', None)
    if flag_success is None:
        flag_success = (
            res_code is not None
            and 200 <= res_code < 300
            and api_code in [None, 0]
        )
    if flag_success:
        return
    response_text = 'no response' if getattr(api_obj, 'res', None) is None else str(api_obj.res)
    if len(response_text) > _common._policy.API_ERROR_PREVIEW_LENGTH:
        response_text = response_text[:_common._policy.API_ERROR_PREVIEW_LENGTH] + '...'
    parts = []
    if detail:
        parts.append(str(detail))
    parts.append(
        'HTTP %s code=%s response: %s' % (
            'n/a' if res_code is None else str(res_code),
            'n/a' if api_code is None else str(api_code),
            response_text
        )
    )
    text = 'OlivOS qqGuildv2SDK API [%s] failed: %s' % (str(operation or 'request'), ' | '.join(parts))
    try:
        setattr(api_obj, '_qq_failure_logged', True)
    except Exception:
        pass
    log_func = None
    labels = []
    if target_event is not None:
        log_func = getattr(target_event, 'log_func', None)
        get_bot_id = getattr(target_event, 'getBotIDStr', None)
        if callable(get_bot_id):
            try:
                labels.append((get_bot_id(), 'default'))
            except Exception:
                pass
    if not callable(log_func):
        proc = getattr(_common.OlivOS.pluginAPI, 'gProc', None)
        log_func = getattr(proc, 'log', None)
    if callable(log_func):
        labels.extend([
            (_common.modelName, 'default'),
            (str(operation or 'api'), 'callback')
        ])
        try:
            log_func(level, text, labels)
        except Exception:
            _common.traceback.print_exc()
        return
    try:
        print(text)
    except Exception:
        pass


@_common._restore_qqguildv2_metadata
def _record_qq_pool_permission(bot_hash, chat_type, chat_id, allowed, timestamp):
    # Global state is owned by the compatibility namespace.
    if not isinstance(chat_id, str) or not chat_id or type(allowed) is not bool or timestamp <= 0:
        return
    key = (str(bot_hash), chat_type, chat_id)
    with _common.sdkMsgidinfoLock:
        if allowed and timestamp <= _common._qq_pool_permission_floor:
            return
        old = _common._qq_pool_permissions.get(key)
        # 同一秒内无法确定开关事件顺序时，关闭优先。
        if old is not None and (timestamp < old[0] or (timestamp == old[0] and not old[1])):
            return
        _common._qq_pool_permissions[key] = (timestamp, allowed)
        _common._qq_pool_permissions.move_to_end(key)
        if len(_common._qq_pool_permissions) > _common._policy.sdkMsgidinfoMaxSize:
            _, (evicted_at, _) = _common._qq_pool_permissions.popitem(last=False)
            _common._qq_pool_permission_floor = max(_common._qq_pool_permission_floor, evicted_at)


@_common._restore_qqguildv2_metadata
def _hydrate_qq_pool_permission(bot_hash, chat_type, chat_id):
    """冷启动时若内存权限表未命中，从 SQLite 群状态表回填主动推送开关。"""
    if chat_type != 'qq_group' or not isinstance(chat_id, str) or not chat_id:
        return
    key = (str(bot_hash), chat_type, chat_id)
    with _common.sdkMsgidinfoLock:
        if key in _common._qq_pool_permissions:
            return
    row = _common.qqStore.get_group(str(bot_hash), chat_id)
    if not isinstance(row, dict):
        return
    raw_allowed = row.get('allow_proactive_msg', None)
    if raw_allowed is None:
        return
    stamp = row.get('proactive_msg_updated_at', None) or row.get('bot_state_updated_at', None) or 0
    if isinstance(stamp, (int, float)) and stamp > 0:
        _common._record_qq_pool_permission(bot_hash, chat_type, chat_id, bool(raw_allowed), int(stamp))


@_common._restore_qqguildv2_metadata
def _track_qq_pool_permission_event(bot_hash, event_type, data):
    if not isinstance(data, dict):
        return
    if event_type == 'GROUP_BOT_PROACTIVE_MSG_CHANGE':
        chat_id = data.get('group_openid')
        allowed = data.get('allow_proactive_msg')
        stamp = _common._parse_qq_message_timestamp(data.get('timestamp'), default=0)
        if isinstance(chat_id, str) and chat_id and type(allowed) is bool and stamp > 0:
            _common._sync_qq_group_bot_state(
                bot_hash,
                chat_id,
                allow_proactive_msg=allowed,
                observed_at=stamp,
                update_passive_limit=False,
            )
        return
    if event_type == 'GROUP_ADD_ROBOT':
        chat_id = data.get('group_openid')
        stamp = _common._parse_qq_message_timestamp(data.get('timestamp'), default=0)
        if isinstance(chat_id, str) and chat_id:
            _common._clear_qq_group_removed_state(bot_hash, chat_id, joined_at=stamp)
        return
    if event_type in ('GROUP_MSG_RECEIVE', 'GROUP_MSG_REJECT', 'GROUP_DEL_ROBOT'):
        chat_type, chat_id = 'qq_group', data.get('group_openid')
    elif event_type in ('C2C_MSG_RECEIVE', 'C2C_MSG_REJECT', 'FRIEND_DEL', 'FRIEND_ADD'):
        chat_type, chat_id = 'qq_private', data.get('openid', data.get('user_openid'))
    else:
        return
    stamp = _common._parse_qq_message_timestamp(data.get('timestamp'), default=0)
    if chat_type == 'qq_group' and event_type == 'GROUP_DEL_ROBOT':
        del_stamp = stamp if stamp > 0 else int(_common.time.time())
        if isinstance(chat_id, str) and chat_id:
            # 与 _register_qq_passive_origin 共用 sdkQQGroupStateLock -> sdkMsgidinfoLock 锁序，保证清池与入池互斥。
            with _common.sdkQQGroupStateLock:
                _common._record_qq_group_removed(bot_hash, chat_id, removed_at=del_stamp)
                _common._qq_passive_pool.discard_chat(str(bot_hash), chat_type, chat_id)
                _common._record_qq_pool_permission(bot_hash, chat_type, chat_id, False, del_stamp)
        else:
            _common._record_qq_pool_permission(bot_hash, chat_type, chat_id, False, del_stamp)
        return
    if chat_type == 'qq_group' and event_type in ('GROUP_MSG_RECEIVE', 'GROUP_MSG_REJECT'):
        if isinstance(chat_id, str) and chat_id and stamp > 0:
            _common._sync_qq_group_bot_state(
                bot_hash,
                chat_id,
                allow_proactive_msg=(event_type == 'GROUP_MSG_RECEIVE'),
                observed_at=stamp,
                update_passive_limit=False,
            )
        return
    if chat_type == 'qq_private' and event_type in ('FRIEND_ADD', 'FRIEND_DEL') and isinstance(chat_id, str) and stamp:
        key = (str(bot_hash), chat_id)
        with _common.sdkMsgidinfoLock:
            previous = _common._qq_friend_events.get(key, (0, True))
            available = event_type == 'FRIEND_ADD'
            if stamp > previous[0] or (stamp == previous[0] and not available):
                _common._qq_friend_events[key] = (stamp, available)
                _common._qq_friend_events.move_to_end(key)
                if not available:
                    _common._qq_passive_pool.discard_chat(str(bot_hash), chat_type, chat_id)
                if len(_common._qq_friend_events) > _common._policy.sdkMsgidinfoMaxSize:
                    _common._qq_friend_events.popitem(last=False)
        if available:
            return
    _common._record_qq_pool_permission(bot_hash, chat_type, chat_id, event_type.endswith('_RECEIVE'), stamp)


@_common._restore_qqguildv2_metadata
def _classify_qq_recall_result(res_data):
    """按 2026-11-27 群消息撤回错误码规范提取结构化撤回状态。"""
    if res_data.get('active', False):
        return 'ok', False, 'self', False
    data = res_data.get('data', {}) if isinstance(res_data, dict) else {}
    _, all_codes = _common._extract_qq_api_codes(data.get('response', None))
    for field_name in ('error_code', 'code'):
        parsed = _common._parse_qq_api_code_value(data.get(field_name, None))
        if parsed is not None:
            all_codes.add(parsed)
    if all_codes & _common._policy.QQ_RECALL_BY_SELF_CODES:
        return 'recalled_by_self', True, 'self', False
    if all_codes & _common._policy.QQ_RECALL_BY_OTHER_CODES:
        return 'recalled_by_other', True, 'other', False
    if all_codes & _common._policy.QQ_RECALL_EXPIRED_CODES:
        return 'expired', False, None, False
    if all_codes & _common._policy.QQ_RECALL_NO_PERMISSION_CODES:
        return 'no_permission', False, None, False
    if all_codes & _common._policy.QQ_RECALL_INVALID_PARAM_CODES:
        return 'invalid_param', False, None, False
    if all_codes & _common._policy.QQ_RECALL_RETRYABLE_CODES:
        return 'retryable_error', False, None, True
    return 'failed', False, None, False


@_common._restore_qqguildv2_metadata
def _mark_qq_message_recalled(bot_hash, chat_type, chat_id, message_id, recalled_by=None):
    """消息确认已撤回后：剔除被动回复候选池并作废 seq，但保留正文缓存供防撤回读取。"""
    if message_id is None or str(message_id) == '':
        return
    bot_hash_str = str(bot_hash)
    msg_id_str = str(message_id)
    key = (bot_hash_str, msg_id_str)
    fallback_seq_key = '|'.join([bot_hash_str, str(chat_type), str(chat_id), msg_id_str])
    with _common.sdkMsgidinfoLock:
        _common._qq_passive_pool.discard(bot_hash_str, msg_id_str)
        seq_key = _common._qq_seq_origins.get(key, fallback_seq_key)
        record = _common.sdkMsgidinfo.get(seq_key, None)
        if isinstance(record, dict):
            record['invalid'] = True
    with _common.sdkRxMessageInfoLock:
        rx_item = _common.sdkRxMessageInfo.get(key, None)
        if isinstance(rx_item, dict):
            rx_item['recalled'] = True
            if recalled_by is not None:
                rx_item['recalled_by'] = recalled_by


@_common._restore_qqguildv2_metadata
def _register_qq_passive_origin(bot_hash, chat_type, chat_id, data, author, sender_id, self_ids):
    msg_id = data.get('id')
    if (not isinstance(msg_id, str) or not msg_id or msg_id.startswith('REFIDX_')
            or not isinstance(chat_id, str) or not chat_id or not isinstance(sender_id, str)
            or not sender_id or sender_id in self_ids or author.get('bot') is True):
        return None
    stamp = _common._parse_qq_message_timestamp(data.get('timestamp'), default=0)
    if stamp <= 0:
        return None
    now = _common.time.monotonic()
    age = max(0, _common.time.time() - stamp)
    origin = (chat_type, chat_id, sender_id, now + _common._policy.sdkMsgidinfoTTL - age)
    key = (str(bot_hash), msg_id)

    def _add_to_pool():
        nonlocal origin
        with _common.sdkMsgidinfoLock:
            if chat_type == 'qq_private' and not _common._qq_friend_events.get((key[0], chat_id), (0, True))[1]:
                return None
            seq_key = _common._qq_seq_origins.get(key)
            record = _common.sdkMsgidinfo.get(seq_key)
            if record is not None:
                _common._remember_qq_seq_source(seq_key, record, (key, origin))
                origin = record['origin']
            if record is None or not (record.get('invalid') or record.get('exhausted')):
                _common._qq_passive_pool.add(key[0], *origin[:2], msg_id, origin[2], origin[3], now)
        return origin

    if chat_type == 'qq_group':
        # 锁序与 GROUP_DEL_ROBOT 一致：先 sdkQQGroupStateLock 再 sdkMsgidinfoLock，防止退群后延迟消息回填候选池。
        with _common.sdkQQGroupStateLock:
            if _common._is_qq_group_sync_superseded(key[0], chat_id, stamp):
                return None
            origin = _add_to_pool()
    else:
        origin = _add_to_pool()
    if origin is None:
        return None
    if chat_type == 'qq_private' and age < _common._policy.sdkMsgidinfoTTL:
        _common._record_qq_pool_permission(bot_hash, chat_type, chat_id, author.get('allow_proactive_msg'), stamp)
    return origin


@_common._restore_qqguildv2_metadata
def _get_qq_passive_origin(bot_hash, msg_id, target_event=None):
    key = (str(bot_hash), str(msg_id))
    with _common.sdkMsgidinfoLock:
        old = _common.sdkMsgidinfo.get(_common._qq_seq_origins.get(key))
        if old is not None and 'origin' in old:
            return old['origin']
        event_source = getattr(target_event, '_qq_passive_source', None)
        if event_source is not None and event_source[0] == key:
            return event_source[1]
        origin = _common._qq_passive_pool.origin(*key, _common.time.monotonic())
        if origin is not None:
            return origin
    with _common.sdkRxMessageInfoLock:
        item = _common.sdkRxMessageInfo.get(key)
        return item.get('passive_origin') if item is not None else None


@_common._restore_qqguildv2_metadata
def prune_qq_passive_pool():
    """由插件进程维护循环调用，与发信共享同一份内存。"""
    now = _common.time.monotonic()
    with _common.sdkMsgidinfoLock:
        _common._qq_passive_pool.prune(now)
        _common._prune_qq_msgidinfo(now)


@_common._restore_qqguildv2_metadata
def _get_qq_passive_scope(target_event, chat_type, chat_id, msg_id):
    """确定 msg_id 被动回复的计数会话。

    平台 2026-11-17 起允许把群消息的 msg_id 传给发单聊消息接口，私聊回复该消息的
    发送者，且与群内回复共用同一个 msg_id 的次数上限。所以计数范围要跟着 msg_id
    的来处走，不能跟着本次发送的目标会话走。
    """
    bot_hash = str(getattr(getattr(target_event, 'bot_info', None), 'hash', ''))
    passive_origin = _common._get_qq_passive_origin(bot_hash, msg_id, target_event)
    if passive_origin is not None:
        return passive_origin[:2]
    origin = _common._get_qq_rx_message(bot_hash, msg_id)
    if isinstance(origin, dict):
        origin_chat_type = origin.get('chat_type', None)
        origin_chat_id = origin.get('chat_id', None)
        if (
            origin_chat_type in ['qq_group', 'qq_private']
            and origin_chat_id is not None
            and str(origin_chat_id) != ''
        ):
            return str(origin_chat_type), str(origin_chat_id)
    return str(chat_type), str(chat_id)


@_common._restore_qqguildv2_metadata
def _get_qq_passive_max_seq(scope_chat_type):
    """msg_seq 的基础上限：单聊 4 次，群聊按普通成员的 5 次起步。"""
    if scope_chat_type == 'qq_private':
        return _common._policy.qqPrivatePassiveLimit
    return _common._policy.qqGroupPassiveLimitStandard


@_common._restore_qqguildv2_metadata
def _remove_qq_seq(key, record):
    _common.sdkMsgidinfo.pop(key)
    if 'source_key' in record:
        _common._qq_seq_origins.pop(record['source_key'], None)


@_common._restore_qqguildv2_metadata
def _remember_qq_seq_source(key, record, source):
    source_key, origin = source
    if 'source_key' not in record:
        record['source_key'] = source_key
        _common._qq_seq_origins[source_key] = key
    if origin is not None and 'origin' not in record:
        record['origin'] = origin
        _common.heappush(_common._qq_seq_deadlines, (origin[3], key))


@_common._restore_qqguildv2_metadata
def _prune_qq_msgidinfo(now):
    while _common._qq_seq_deadlines and _common._qq_seq_deadlines[0][0] <= now:
        expires_at, key = _common.heappop(_common._qq_seq_deadlines)
        record = _common.sdkMsgidinfo.get(key)
        if record is not None and 'origin' in record and record['origin'][3] == expires_at:
            _common._remove_qq_seq(key, record)
    # 顺序按第一次分配保存；未过期的序号不能因容量被逐出。
    while _common.sdkMsgidinfo:
        oldest_key = next(iter(_common.sdkMsgidinfo))
        oldest = _common.sdkMsgidinfo[oldest_key]
        if now - oldest['created_at'] < _common._policy.sdkMsgidinfoTTL:
            break
        _common._remove_qq_seq(oldest_key, oldest)


@_common._restore_qqguildv2_metadata
def get_msgid(key: str, max_seq=None, *, source=None):
    """线程安全地分配被动回复序号；0 表示缓存已满，None 表示次数超限。"""
    key = str(key)
    now = _common.time.monotonic()
    with _common.sdkMsgidinfoLock:
        _common._prune_qq_msgidinfo(now)
        cache_data = _common.sdkMsgidinfo.get(key)
        # 不逐出仍有效的旧 key，避免同一 msg_id 从 seq=1 重新开始而绕过上限。
        if cache_data is None and len(_common.sdkMsgidinfo) >= _common._policy.sdkMsgidinfoMaxSize:
            return 0
        next_seq = 1 if cache_data is None else cache_data['seq'] + 1
        if max_seq is not None and next_seq > max_seq:
            return None
        if cache_data is None:
            cache_data = {'created_at': now}
            _common.sdkMsgidinfo[key] = cache_data
        cache_data['seq'] = next_seq
        cache_data['updated_at'] = now
        if source is not None:
            _common._remember_qq_seq_source(key, cache_data, source)
        return next_seq


@_common._restore_qqguildv2_metadata
def use_eventid(key: str, max_count: int, ttl: float):
    """登记 event_id 被动回复次数；event_id 不发送 msg_seq。"""
    key = str(key)
    now = _common.time.monotonic()
    with _common.sdkEventidinfoLock:
        expired_keys = [
            cache_key
            for cache_key, cache_data in _common.sdkEventidinfo.items()
            if now - cache_data['created_at'] >= cache_data['ttl']
        ]
        for cache_key in expired_keys:
            _common.sdkEventidinfo.pop(cache_key, None)

        cache_data = _common.sdkEventidinfo.get(key)
        if cache_data is None and len(_common.sdkEventidinfo) >= _common._policy.sdkEventidinfoMaxSize:
            return 0
        next_count = 1 if cache_data is None else cache_data['count'] + 1
        if next_count > max_count:
            return None
        _common.sdkEventidinfo[key] = {
            'count': next_count,
            'created_at': now if cache_data is None else cache_data['created_at'],
            'updated_at': now,
            'ttl': float(ttl)
        }
        return next_count


@_common._restore_qqguildv2_metadata
def _acquire_delete_rate(bot_hash):
    """遵循 QQ 撤回接口每个机器人 10 QPS 的限制。"""
    bot_hash = str(bot_hash)
    now = _common.time.monotonic()
    with _common.sdkDeleteRateInfoLock:
        history = _common.sdkDeleteRateInfo.setdefault(bot_hash, _common.deque())
        while history and now - history[0] >= _common._policy.QQ_DELETE_RATE_WINDOW:
            history.popleft()
        if _common._qq_rate_retry_after(
            history, now, _common._policy.QQ_DELETE_RATE_WINDOW, _common._policy.QQ_DELETE_RATE_LIMIT
        ):
            return False
        history.append(now)
        return True


class event_action_common(object):
    @_common._restore_qqguildv2_metadata
    def _get_reply_seq_key(target_event, chat_type, chat_id, msg_id):
        return '|'.join([
            str(target_event.bot_info.hash),
            str(chat_type),
            str(chat_id),
            str(msg_id)
        ])

    @_common._restore_qqguildv2_metadata
    def _resolve_qq_passive_ids(
        target_event,
        chat_type,
        chat_id,
        msg_id=None,
        event_id=None
    ):
        """仅为同一 QQ 会话自动复用官方允许的被动回复标识。"""
        if msg_id is not None or event_id is not None:
            return msg_id, event_id
        target_data = getattr(target_event, 'data', None)
        extend_data = getattr(target_data, 'extend', None)
        if not isinstance(extend_data, dict) or not extend_data.get('flag_from_qq', False):
            return None, None

        passive_disabled = extend_data.get('qq_passive_reply_disabled', None)
        if passive_disabled is True:
            return None, None
        if (
            isinstance(passive_disabled, dict)
            and passive_disabled.get('chat_type', None) == str(chat_type)
            and passive_disabled.get('chat_id', None) == str(chat_id)
        ):
            return None, None

        flag_direct = extend_data.get('flag_from_direct', False)
        if chat_type == 'qq_private' and flag_direct:
            source_chat_id = getattr(target_data, 'user_id', None)
        elif chat_type == 'qq_group' and not flag_direct:
            source_chat_id = getattr(target_data, 'group_id', None)
        elif chat_type == 'qq_private' and not flag_direct:
            # 群消息私聊回复（2026-11-17 起）：群消息的 msg_id 也可以用于发单聊消息，
            # 私聊回复该群消息的发送者；要求目标就是这条消息的发送者本人。
            source_chat_id = getattr(target_data, 'user_id', None)
        else:
            return None, None
        if source_chat_id is None or str(source_chat_id) != str(chat_id):
            return None, None

        event_type = extend_data.get('qq_event_type', None)
        if event_type in _common.qqEventReplyTypes.get(chat_type, set()):
            source_event_id = extend_data.get('event_id', None)
            if source_event_id is not None and str(source_event_id) != '':
                return None, str(source_event_id)
            return None, None

        # 兼容旧事件对象：未知事件类型时只沿用原有的 msg_id 被动回复。
        if event_type is None or event_type in _common.qqMessageEventTypes:
            source_msg_id = extend_data.get('reply_msg_id', None)
            if source_msg_id is not None and str(source_msg_id) != '':
                return str(source_msg_id), None
        return None, None

    @_common._restore_qqguildv2_metadata
    def _prepare_qq_passive_message(
        target_event,
        api_obj,
        chat_type,
        chat_id,
        msg_id,
        event_id,
        require_candidate=False,
        require_permission=False
    ):
        api_obj.data.msg_id = None if msg_id is None else str(msg_id)
        api_obj.data.event_id = None if event_id is None else str(event_id)
        if msg_id is not None and chat_type in ['qq_group', 'qq_private']:
            bot_hash = str(target_event.bot_info.hash)
            msg_id, chat_id = str(msg_id), str(chat_id)
            key = (bot_hash, msg_id)
            origin = _common._get_qq_passive_origin(*key, target_event=target_event)
            if origin is not None:
                scope_chat_type, scope_chat_id, sender_id, _ = origin
                if (origin[:2] != (chat_type, chat_id)
                        and not (scope_chat_type == 'qq_group' and chat_type == 'qq_private'
                                 and sender_id == chat_id)):
                    return _common.event_action._make_local_result(
                        chat_type, chat_id, 'send', 'passive reply message belongs to another conversation'
                    )
            else:
                scope_chat_type, scope_chat_id = _common._get_qq_passive_scope(target_event, chat_type, chat_id, msg_id)
            reply_seq_key = _common.event_action._get_reply_seq_key(
                target_event, scope_chat_type, scope_chat_id, msg_id
            )
            max_seq = _common._get_qq_passive_max_seq(scope_chat_type)
            if require_permission:
                _common._hydrate_qq_pool_permission(bot_hash, chat_type, chat_id)

            @_common._restore_qqguildv2_metadata
            def reserve(limit, confirmed):
                with _common.sdkMsgidinfoLock:
                    now = _common.time.monotonic()
                    if (chat_type == 'qq_private'
                            and not _common._qq_friend_events.get((bot_hash, chat_id), (0, True))[1]):
                        return -2
                    if require_permission and not _common._qq_pool_permissions.get(
                        (bot_hash, chat_type, chat_id), (0, False)
                    )[1]:
                        return -1
                    seq_key = _common._qq_seq_origins.get(key, reply_seq_key)
                    old = _common.sdkMsgidinfo.get(seq_key, {})
                    if (old.get('invalid') or (origin is not None and origin[3] <= now)
                            or (require_candidate and _common._qq_passive_pool.origin(*key, now) is None)):
                        return -1
                    seq = _common.get_msgid(seq_key, max_seq=limit, source=(key, origin))
                    if confirmed and (seq is None or seq == limit):
                        _common.sdkMsgidinfo[seq_key]['exhausted'] = True
                        _common._qq_passive_pool.discard(*key)
                    return seq

            msg_seq = reserve(max_seq, scope_chat_type == 'qq_private')
            if scope_chat_type == 'qq_group' and msg_seq in (None, max_seq):
                if msg_seq is None:
                    limit = _common._get_qq_group_passive_limit(
                        bot_hash, scope_chat_id, _common.get_SDK_bot_info_from_Event(target_event)
                    )
                    with _common.sdkGroupPassiveLimitLock:
                        cached = _common.sdkGroupPassiveLimitInfo.get((bot_hash, scope_chat_id), {})
                    known_member = (
                        cached.get('member_role') == 'member'
                        and _common.time.monotonic() - cached['cached_at'] < _common._policy.sdkGroupPassiveLimitTTL
                    )
                    msg_seq = reserve(limit, limit > max_seq or known_member)
                else:
                    with _common.sdkGroupPassiveLimitLock:
                        cached = _common.sdkGroupPassiveLimitInfo.get((bot_hash, scope_chat_id), {})
                    if (
                        cached.get('member_role') == 'member'
                        and _common.time.monotonic() - cached['cached_at'] < _common._policy.sdkGroupPassiveLimitTTL
                    ):
                        with _common.sdkMsgidinfoLock:
                            seq_key = _common._qq_seq_origins.get(key, reply_seq_key)
                            if seq_key in _common.sdkMsgidinfo:
                                _common.sdkMsgidinfo[seq_key]['exhausted'] = True
                            _common._qq_passive_pool.discard(*key)
            if msg_seq == -2:
                error = 'passive reply requires the QQ friendship to be active'
            elif msg_seq == -1:
                error = 'passive reply no longer available'
            elif msg_seq == 0:
                error = 'passive reply sequence cache is full'
            elif msg_seq is None:
                error = 'passive reply count exceeded'
            else:
                api_obj.data.msg_seq = msg_seq
                return None
            res_data = _common.event_action._make_local_result(chat_type, chat_id, 'send', error)
            res_data['data']['reply_msg_id'] = str(msg_id)
            return res_data
        if event_id is not None and chat_type in ['qq_group', 'qq_private']:
            reply_count = _common.use_eventid(
                _common.event_action._get_reply_seq_key(target_event, chat_type, chat_id, event_id),
                max_count=_common._policy.QQ_EVENT_REPLY_LIMITS[chat_type],
                ttl=_common._policy.sdkEventidinfoTTL
            )
            if reply_count == 0:
                error = 'passive event reply cache is full'
            elif reply_count is None:
                error = 'passive event reply count exceeded'
            else:
                return None
            res_data = _common.event_action._make_local_result(chat_type, chat_id, 'send', error)
            res_data['data']['reply_event_id'] = str(event_id)
            return res_data
        return None

    @_common._restore_qqguildv2_metadata
    def _make_local_result(chat_type, chat_id, operation, error, message_id=None):
        res_data = _common.OlivOS.contentAPI.api_result_data_template.universal_result()
        res_data['data'].update({
            'chat_type': str(chat_type),
            'chat_id': None if chat_id is None else str(chat_id),
            'operation': str(operation),
            'message_id': None if message_id is None else str(message_id),
            'http_status': None,
            'error_code': None,
            'code': None,
            'error': str(error),
            'response': None
        })
        return res_data

    @_common._restore_qqguildv2_metadata
    def _get_api_error_code(raw_obj):
        if type(raw_obj) is not dict:
            return None
        api_code = raw_obj.get('err_code', None)
        if api_code is None:
            api_code = raw_obj.get('code', None)
        if isinstance(api_code, str):
            try:
                api_code = int(api_code.strip())
            except (TypeError, ValueError):
                pass
        return api_code

    @_common._restore_qqguildv2_metadata
    def _is_api_async_accepted(operation, http_status, api_code):
        return (
            operation == 'send'
            and http_status in [201, 202]
            and api_code in _common.qqAsyncAcceptedCodes
        )

    @_common._restore_qqguildv2_metadata
    def _make_api_result(
        target_event,
        api_obj,
        chat_type,
        chat_id,
        operation,
        fallback_message_id=None
    ):
        res_data = _common.OlivOS.contentAPI.api_result_data_template.universal_result()
        raw_obj = _common.init_api_json(api_obj.res)
        api_code = _common.event_action._get_api_error_code(raw_obj)
        # code 保留平台原始短码(如 11255)，与 error_code(优先 8 位 err_code)并存，
        # 两者在部分场景一致(40064010)、部分场景不同(11255 / 40011028)。
        api_short_code = (
            _common._parse_qq_api_code_value(raw_obj.get('code', None))
            if type(raw_obj) is dict else None
        )
        if operation == 'delete' and chat_type in ['qq_group', 'qq_private']:
            # QQ 群/C2C 撤回文档明确以 HTTP 200 表示成功，响应体可为空。
            flag_http_success = api_obj.res_code == 200
        else:
            flag_http_success = (
                api_obj.res_code is not None
                and 200 <= api_obj.res_code < 300
            )
        flag_async_accepted = _common.event_action._is_api_async_accepted(
            operation,
            api_obj.res_code,
            api_code
        )
        flag_success = flag_http_success and (
            api_code in [None, 0]
            or flag_async_accepted
        )
        message_id = fallback_message_id
        timestamp = None
        error_message = None
        message_ref_idx = None
        if type(raw_obj) is dict:
            message_id = raw_obj.get('id', message_id)
            timestamp = raw_obj.get('timestamp', None)
            error_message = raw_obj.get('message', raw_obj.get('msg', None))
            if type(raw_obj.get('ext_info', None)) is dict:
                message_ref_idx = raw_obj['ext_info'].get('ref_idx', None)
            if type(raw_obj.get('data', None)) is dict:
                message_id = raw_obj['data'].get('id', message_id)
                timestamp = raw_obj['data'].get('timestamp', timestamp)
                if type(raw_obj['data'].get('ext_info', None)) is dict:
                    message_ref_idx = raw_obj['data']['ext_info'].get(
                        'ref_idx',
                        message_ref_idx
                    )
        # 错误或异步审核响应中的 id 可能是请求/追踪标识，不得冒充消息 ID。
        if flag_async_accepted:
            message_id = None
        elif not flag_success:
            if operation == 'send':
                message_id = None
            elif fallback_message_id is not None:
                message_id = fallback_message_id
        res_data['active'] = flag_success
        res_data['data'].update({
            'chat_type': str(chat_type),
            'chat_id': None if chat_id is None else str(chat_id),
            'operation': str(operation),
            'message_id': None if message_id is None else str(message_id),
            'timestamp': timestamp,
            'http_status': api_obj.res_code,
            'error_code': api_code,
            'code': api_short_code,
            'error': None if flag_success else error_message,
            'pending_review': flag_async_accepted,
            'response': raw_obj if raw_obj is not None else api_obj.res
        })
        if operation == 'send' and chat_type in ('qq_group', 'qq_private'):
            blocked = getattr(api_obj, '_qq_proactive_blocked', None)
            if blocked is not None:
                scope, retry_after = blocked
                res_data['data'].update({
                    'error': _common.OlivOS.L10NAPI.t('QQ active message reached local send limit'),
                    'rate_limited': True,
                    'rate_limit_scope': scope,
                    'retry_after': retry_after,
                })
            elif api_code == _common._policy.QQ_PROACTIVE_RATE_ERROR:
                res_data['data']['rate_limited'] = True
            extend = getattr(getattr(target_event, 'data', None), 'extend', {})
            observation = extend.get('qq_interaction_observation') if isinstance(extend, dict) else None
            event_id = getattr(getattr(api_obj, 'data', None), 'event_id', None)
            if observation is not None and event_id is not None:
                payload_id = extend.get('qq_payload_id')
                ack = observation.get('ack_result')
                diagnostic = {
                    'event_id_matches_body': event_id == extend.get('interaction_id'),
                    'event_id_matches_envelope': payload_id is not None and event_id == payload_id,
                    'envelope_prefixed': isinstance(payload_id, str) and payload_id.startswith('INTERACTION_CREATE:'),
                    'ack_queued': extend.get('qq_auto_ack'),
                    'ack_queue_expired': observation.get('ack_queue_expired', False),
                    'ack_http_status': None if ack is None or ack[1] is None else ack[1][0],
                    'ack_error_code': ack[1][1] if ack and ack[1] and type(ack[1][1]) is int else None,
                    'ack_finished_ms': None if ack is None else round((ack[0] - observation['received_at']) * 1000),
                    'send_elapsed_ms': round((_common.time.monotonic() - observation['received_at']) * 1000)
                }
                res_data['data']['interaction_delivery'] = diagnostic
                _common.event_action._log_qq_send_retry(
                    target_event, chat_type, chat_id,
                    _common.OlivOS.L10NAPI.t('Button passive send HTTP=%s code=%s %s') % (
                        api_obj.res_code, api_code if type(api_code) is int else None, diagnostic
                    ),
                    level=2 if flag_success else 3
                )
        if flag_success and operation == 'send' and message_id is not None:
            # 机器人自己发出的消息也进内容缓存:
            # 频道内用户引用机器人消息时,get_msg 凭该缓存取回内容。
            sent_sender_name = None
            sent_self_info = _common.sdkSelfInfo.get(target_event.bot_info.hash, None)
            if isinstance(sent_self_info, dict):
                sent_sender_name = sent_self_info.get('username', None)
            _common._register_qq_rx_message(
                target_event.bot_info.hash,
                chat_type,
                chat_id,
                message_id,
                content=getattr(api_obj.data, 'content', None),
                raw_content=getattr(api_obj.data, 'content', None),
                sender_id=str(target_event.bot_info.id),
                sender_name=sent_sender_name,
                timestamp=timestamp,
                channel_id=str(chat_id) if chat_type == 'guild_channel' else None,
                msg_idx=message_ref_idx
            )
        if not flag_success and operation != 'delete':
            _log_qq_api_failure(api_obj, operation=operation, target_event=target_event, flag_success=flag_success)
        return res_data

    @_common._restore_qqguildv2_metadata
    def _get_qq_passive_reply_info(msg_id, event_id):
        if event_id is not None:
            return 'event_id', str(event_id)
        if msg_id is not None:
            return 'msg_id', str(msg_id)
        return None, None

    @_common._restore_qqguildv2_metadata
    def _clear_qq_passive_message(api_obj):
        for data_key in ['msg_id', 'event_id', 'msg_seq']:
            if hasattr(api_obj.data, data_key):
                setattr(api_obj.data, data_key, None)

    @_common._restore_qqguildv2_metadata
    def _disable_qq_passive_reply(target_event, chat_type, chat_id):
        target_data = getattr(target_event, 'data', None)
        extend_data = getattr(target_data, 'extend', None)
        if isinstance(extend_data, dict):
            extend_data['qq_passive_reply_disabled'] = {
                'chat_type': str(chat_type),
                'chat_id': str(chat_id)
            }

    @_common._restore_qqguildv2_metadata
    def _should_fallback_qq_passive(passive_result, msg_id, event_id):
        if passive_result.get('active', False):
            return False
        http_status = passive_result.get('data', {}).get('http_status', None)
        if (
            type(http_status) is not int
            or http_status < 400
            or http_status >= 500
            or http_status in (408, 429)
        ):
            return False
        reply_type, _ = _common.event_action._get_qq_passive_reply_info(msg_id, event_id)
        if reply_type is None:
            return False
        error_code = passive_result.get('data', {}).get('error_code', None)
        return error_code in _common.qqPassiveFallbackErrorCodes[reply_type]

    @_common._restore_qqguildv2_metadata
    def _retry_qq_message_as_active(
        target_event,
        api_obj,
        chat_type,
        chat_id,
        msg_id,
        event_id,
        passive_result,
        reason
    ):
        reply_type, reply_id = _common.event_action._get_qq_passive_reply_info(
            msg_id,
            event_id
        )
        _common.event_action._clear_qq_passive_message(api_obj)
        _common.event_action._disable_qq_passive_reply(target_event, chat_type, chat_id)
        api_obj.do_api()
        active_result = _common.event_action._make_api_result(
            target_event,
            api_obj,
            chat_type,
            chat_id,
            'send'
        )
        active_result['data']['passive_fallback'] = {
            'attempted': True,
            'reply_type': reply_type,
            'reply_id': reply_id,
            'reason': str(reason),
            'passive_result': _common.copy.deepcopy(passive_result)
        }
        return active_result

    @_common._restore_qqguildv2_metadata
    def _qq_send_error_code(result):
        return result.get('data', {}).get('error_code', None)

    @_common._restore_qqguildv2_metadata
    def _should_retry_qq_send(result):
        """只对平台明确「没有发出去」的失败重试；结果不确定的一律不重试。"""
        if result.get('active', False):
            return False
        if result.get('data', {}).get('passive_fallback', None) is not None:
            return False
        http_status = result.get('data', {}).get('http_status', None)
        # 超时（没有状态码）、5xx、429 都可能其实已经发出去了，重发就是重复刷屏。
        if (
            type(http_status) is not int
            or http_status < 400
            or http_status >= 500
            or http_status in (408, 429)
        ):
            return False
        return _common.event_action._qq_send_error_code(result) in _common._policy.qqSendRetryErrorCodes

    @_common._restore_qqguildv2_metadata
    def _log_qq_send_retry(target_event, chat_type, chat_id, text, level=3):
        if getattr(target_event, 'log_func', None) is None:
            return
        try:
            target_event.log_func(
                level,
                'OlivOS qqGuildv2SDK %s：%s' % (
                    _common.OlivOS.L10NAPI.t('private chat')
                    if chat_type == 'qq_private' else _common.OlivOS.L10NAPI.t('group chat'),
                    text
                ),
                [
                    (target_event.getBotIDStr(), 'default'),
                    ('qqGuildv2SDK', 'default'),
                    ('send_retry', 'callback')
                ]
            )
        except Exception:
            _common.traceback.print_exc()

    @_common._restore_qqguildv2_metadata
    def _reserve_qq_passive_slot(target_event, api_obj, chat_type, chat_id, msg_id, event_id):
        """重试与拆段每发一条都要占用一次被动回复额度；额度用尽时返回本地错误结果。

        msg_id 与 event_id 两条被动回复通道都要占用额度：msg_id 走 msg_seq 计数，
        event_id 走 use_eventid 计数，漏掉任何一条都会让后面的分段被平台拒掉。
        """
        if chat_type not in ['qq_group', 'qq_private']:
            return None
        if msg_id is None and event_id is None:
            return None
        return _common.event_action._prepare_qq_passive_message(
            target_event,
            api_obj,
            chat_type,
            chat_id,
            msg_id,
            event_id
        )

    @_common._restore_qqguildv2_metadata
    def _retry_qq_send(target_event, api_obj, chat_type, chat_id, msg_id, event_id, result, *, passive_route=None):
        """发送明确未成功的失败，最多追加三次请求；不确定结果绝不重发。"""
        if not _common.event_action._should_retry_qq_send(result):
            return result
        first_code = _common.event_action._qq_send_error_code(result)
        first_result = _common.copy.deepcopy(result)
        current = result
        for attempt, delay in enumerate(_common._policy.qqSendRetryDelays, 1):
            if not _common.event_action._should_retry_qq_send(current):
                break
            _common.time.sleep(delay)
            if passive_route is not None:
                current = passive_route.send(api_obj)
            else:
                reserve_error = _common.event_action._reserve_qq_passive_slot(
                    target_event, api_obj, chat_type, chat_id, msg_id, event_id
                )
                if reserve_error is not None:
                    _common.event_action._log_qq_send_retry(
                        target_event, chat_type, chat_id,
                        _common.OlivOS.L10NAPI.t(
                            'Message send failed (error code %s); passive reply quota exhausted, stop retrying'
                        ) % first_code
                    )
                    return current
                api_obj.do_api()
                current = _common.event_action._make_api_result(target_event, api_obj, chat_type, chat_id, 'send')
            current['data']['send_retry'] = {
                'attempted': True,
                'attempts': attempt,
                'first_error_code': first_code,
                'first_result': _common.copy.deepcopy(first_result)
            }
            if current.get('active', False):
                _common.event_action._log_qq_send_retry(
                    target_event, chat_type, chat_id,
                    _common.OlivOS.L10NAPI.t(
                        'Message send failed (error code %s), retry succeeded on attempt %d'
                    ) % (first_code, attempt),
                    level=2
                )
                return current
        return current

    @_common._restore_qqguildv2_metadata
    def _qq_send_max_fallback_parts(chat_type, msg_id, event_id):
        """拆段数按剩余被动回复额度封顶。"""
        if msg_id is None and event_id is None:
            return _common._policy.qqSendLengthFallbackMaxParts
        return _common._policy.QQ_PASSIVE_LENGTH_MAX_PARTS[chat_type]

    @_common._restore_qqguildv2_metadata
    def _fallback_qq_length_send(
        target_event,
        api_obj,
        chat_type,
        chat_id,
        msg_id,
        event_id,
        result,
        *,
        passive_route=None
    ):
        """长度类错误重试仍失败时的降级：markdown 转纯文本，再按字节拆段重发。

        只处理群聊/单聊的文本与 markdown；带本地图片的 markdown 不在这里降级，
        交给图文回退保留图片。带键盘按钮的 markdown 会降级但丢掉按钮——按钮没了
        仍然比整条回复发不出去好，丢弃情况记在 keyboard_dropped 里。
        """
        if chat_type not in ['qq_group', 'qq_private']:
            return result
        if result.get('active', False):
            return result
        http_status = result['data'].get('http_status')
        if (type(http_status) is not int or not 400 <= http_status < 500 or http_status in (408, 429)
                or _common.event_action._qq_send_error_code(result) not in _common._policy.qqSendLengthErrorCodes):
            return result
        msg_type = getattr(api_obj.data, 'msg_type', None)
        if msg_type == 2:
            markdown = getattr(api_obj.data, 'markdown', None)
            content = ''
            if isinstance(markdown, dict):
                content = markdown.get('content', '') or ''
            text = _common.event_action._qq_markdown_to_plain_text(content)
            if text == '':
                return result
            keyboard_dropped = getattr(api_obj.data, 'keyboard', None) is not None
            # 纯文本 markdown 没有图文回退分支，被拒就是静默丢回复；
            # 这里降级成普通消息，宁可排版难看、按钮丢掉，也不能什么都不发。
            api_obj.data.msg_type = 0
            api_obj.data.markdown = None
            api_obj.data.keyboard = None
            api_obj.data.content = text
            degrade_reason = 'markdown_to_text'
        elif msg_type == 0:
            content = getattr(api_obj.data, 'content', None)
            if not isinstance(content, str) or content == '':
                return result
            text = content
            degrade_reason = 'split_text'
            keyboard_dropped = False
        else:
            return result
        max_parts = _common.event_action._qq_send_max_fallback_parts(chat_type, msg_id, event_id)
        if passive_route is not None and (passive_route.is_active or passive_route.has_alternatives()):
            max_parts = _common._policy.qqSendLengthFallbackMaxParts
        parts = _common.event_action._split_qq_text_by_bytes(text, max_parts=max_parts)
        if len(parts) == 0:
            return result
        total_bytes = len(text.encode('utf-8'))
        sent_bytes = sum(len(part.encode('utf-8')) for part in parts)
        dropped_bytes = total_bytes - sent_bytes
        passive_mode = msg_id is not None or event_id is not None
        active_mode = False
        active_parts = 0
        results = []
        for part in parts:
            api_obj.data.content = part
            if passive_route is not None:
                part_result = passive_route.send(api_obj)
                active = part_result['data'].get('qq_delivery') == 'active'
                part_result['data']['send_length_fallback'] = {
                    'reason': degrade_reason, 'part': len(results) + 1,
                    'parts': len(parts), 'bytes': len(part.encode('utf-8')), 'active': active
                }
                active_parts += active
                results.append(part_result)
                if not part_result.get('active', False):
                    break
                continue
            if passive_mode:
                # 每一段（包括第一段）都要拿新的 msg_seq / 新的 event 计数，
                # 复用上一次失败的凭据会被平台按去重拒掉。
                reserve_error = _common.event_action._reserve_qq_passive_slot(
                    target_event,
                    api_obj,
                    chat_type,
                    chat_id,
                    msg_id,
                    event_id
                )
                if reserve_error is not None:
                    # 被动回复额度用尽：这一段和它后面的全部改发主动消息。
                    # 复用既有的主动回退（清被动凭据 + 关掉本会话被动回复 + 记录原因），
                    # 不另写一套「清字段再发」。
                    active_result = _common.event_action._retry_qq_message_as_active(
                        target_event,
                        api_obj,
                        chat_type,
                        chat_id,
                        msg_id,
                        event_id,
                        reserve_error,
                        'length_fallback_quota_exhausted'
                    )
                    active_result['data']['send_length_fallback'] = {
                        'reason': degrade_reason,
                        'part': len(results) + 1,
                        'parts': len(parts),
                        'bytes': len(part.encode('utf-8')),
                        'active': True
                    }
                    results.append(active_result)
                    active_parts += 1
                    passive_mode = False
                    active_mode = True
                    if not active_result.get('active', False):
                        break
                    continue
            api_obj.do_api()
            part_result = _common.event_action._make_api_result(
                target_event,
                api_obj,
                chat_type,
                chat_id,
                'send'
            )
            part_result['data']['send_length_fallback'] = {
                'reason': degrade_reason,
                'part': len(results) + 1,
                'parts': len(parts),
                'bytes': len(part.encode('utf-8')),
                'active': active_mode
            }
            results.append(part_result)
            if active_mode:
                active_parts += 1
            if not part_result.get('active', False):
                break
        if len(results) == 0:
            return result
        fallback_result = _common.event_action._merge_send_results(chat_type, chat_id, results)
        failed = [
            item for item in results
            if not item.get('active', False)
        ]
        if len(failed) > 0:
            # 降级本身是明确失败时要把状态码带上去，否则带图 markdown 的调用方
            # 会把「确定没发出」当成「结果不确定」，一直留着已上传的临时素材。
            fallback_result['data']['http_status'] = failed[0].get('data', {}).get(
                'http_status',
                None
            )
        elif fallback_result.get('active', False):
            fallback_result['data']['http_status'] = 200
        fallback_result['data']['send_length_fallback'] = {
            'reason': degrade_reason,
            'parts': len(parts),
            'sent_parts': len(results),
            'active_parts': active_parts,
            'keyboard_dropped': keyboard_dropped,
            'dropped_bytes': dropped_bytes,
            'first_result': {
                'http_status': result.get('data', {}).get('http_status', None),
                'error_code': result.get('data', {}).get('error_code', None)
            }
        }
        detail = (
            _common.OlivOS.L10NAPI.t('success') if fallback_result.get('active', False)
            else _common.OlivOS.L10NAPI.t('still failing')
        )
        if active_parts > 0:
            detail += _common.OlivOS.L10NAPI.t(
                '; %d parts were sent as active messages because the passive quota was exhausted'
            ) % active_parts
        if keyboard_dropped:
            detail += _common.OlivOS.L10NAPI.t('; keyboard buttons were dropped')
        if dropped_bytes > 0:
            detail += _common.OlivOS.L10NAPI.t('; %d bytes exceeded the send limit and were not sent') % dropped_bytes
        _common.event_action._log_qq_send_retry(
            target_event,
            chat_type,
            chat_id,
            _common.OlivOS.L10NAPI.t('Message length exceeded; retry still failed; %s resent %d parts (%s)') % (
                _common.OlivOS.L10NAPI.t('converted to plain text')
                if degrade_reason == 'markdown_to_text' else _common.OlivOS.L10NAPI.t('split'),
                len(parts),
                detail
            ),
            level=2 if fallback_result.get('active', False) else 3
        )
        return fallback_result

    @_common._restore_qqguildv2_metadata
    def _make_qq_passive_route(target_event, chat_type, chat_id, msg_id, event_id, enabled, ignore_event=False):
        if not enabled or event_id is not None or chat_type not in ('qq_group', 'qq_private'):
            return None
        extend = getattr(getattr(target_event, 'data', None), 'extend', None)
        if (not ignore_event and isinstance(extend, dict) and msg_id is None
                and (extend.get('qq_event_type') == 'INTERACTION_CREATE'
                     or extend.get('qq_event_type') in _common.qqEventReplyTypes[chat_type])):
            return None
        return _common._QQPassiveRoute(target_event, chat_type, str(chat_id), msg_id)

    @_common._restore_qqguildv2_metadata
    def _send_qq_api(
        target_event,
        api_obj,
        chat_type,
        chat_id,
        msg_id,
        event_id,
        allow_active_fallback=False,
        allow_length_fallback=True,
        passive_route=None,
        use_passive_pool=False
    ):
        message_reference = getattr(api_obj.data, 'message_reference', None)
        if chat_type in ['qq_group', 'qq_private'] and isinstance(message_reference, dict):
            reference_message_id = message_reference.get('message_id', None)
            if (
                reference_message_id is not None
                and not str(reference_message_id).startswith('REFIDX_')
            ):
                reference_msg_idx = _common._resolve_qq_reference_msg_idx(
                    target_event,
                    chat_type,
                    chat_id,
                    reference_message_id
                )
                if reference_msg_idx is not None:
                    message_reference['message_id'] = reference_msg_idx
                else:
                    # 普通 message_id 无法映射为 REFIDX 时只取消可见引用，
                    # 不影响独立的 msg_id 被动回复凭据。
                    api_obj.data.message_reference = None
        if passive_route is None and use_passive_pool:
            passive_route = _common.event_action._make_qq_passive_route(
                target_event, chat_type, chat_id, msg_id, event_id, enabled=True
            )
        if passive_route is not None:
            result = passive_route.send(api_obj)
            result = _common.event_action._retry_qq_send(
                target_event, api_obj, chat_type, chat_id, msg_id, event_id, result, passive_route=passive_route
            )
            if allow_length_fallback:
                result = _common.event_action._fallback_qq_length_send(
                    target_event, api_obj, chat_type, chat_id, msg_id, event_id, result, passive_route=passive_route
                )
            _common.event_action._check_qq_group_send_result_suspect(target_event, chat_type, chat_id, result)
            return result
        passive_error = _common.event_action._prepare_qq_passive_message(
            target_event,
            api_obj,
            chat_type,
            chat_id,
            msg_id,
            event_id
        )
        if passive_error is not None:
            local_error = passive_error.get('data', {}).get('error', None)
            if (
                allow_active_fallback
                and local_error in _common.qqLocalPassiveFallbackErrors
            ):
                active_result = _common.event_action._retry_qq_message_as_active(
                    target_event,
                    api_obj,
                    chat_type,
                    chat_id,
                    msg_id,
                    event_id,
                    passive_error,
                    'local_passive_reply_count_exceeded'
                )
                return _common._finish_qq_active_result(
                    target_event, api_obj, chat_type, chat_id, active_result, allow_length_fallback
                )
            return passive_error

        api_obj.do_api()
        passive_result = _common.event_action._make_api_result(
            target_event,
            api_obj,
            chat_type,
            chat_id,
            'send'
        )
        # 平台明确没发出去的失败最多重试三次；不确定的（超时/5xx/429）保持原样。
        passive_result = _common.event_action._retry_qq_send(
            target_event,
            api_obj,
            chat_type,
            chat_id,
            msg_id,
            event_id,
            passive_result
        )
        if (
            allow_active_fallback
            and _common.event_action._should_fallback_qq_passive(
                passive_result,
                msg_id,
                event_id
            )
        ):
            active_result = _common.event_action._retry_qq_message_as_active(
                target_event,
                api_obj,
                chat_type,
                chat_id,
                msg_id,
                event_id,
                passive_result,
                'platform_rejected_passive_reply'
            )
            return _common._finish_qq_active_result(
                target_event, api_obj, chat_type, chat_id, active_result, allow_length_fallback
            )
        # 长度类错误重试仍失败时降级发送，避免整条回复静默消失。
        if not allow_length_fallback:
            final_result = passive_result
        else:
            final_result = _common.event_action._fallback_qq_length_send(
                target_event,
                api_obj,
                chat_type,
                chat_id,
                msg_id,
                event_id,
                passive_result
            )
        _common.event_action._check_qq_group_send_result_suspect(
            target_event, chat_type, chat_id, final_result
        )
        return final_result

    @_common._restore_qqguildv2_metadata
    def _merge_send_results(chat_type, chat_id, results):
        if len(results) == 0:
            return _common.event_action._make_local_result(
                chat_type,
                chat_id,
                'send',
                'message contains no supported content'
            )
        res_data = _common.OlivOS.contentAPI.api_result_data_template.universal_result()
        res_data['active'] = all(result.get('active', False) for result in results)
        message_ids = [
            result['data']['message_id']
            for result in results
            if (
                result.get('active', False)
                and result.get('data', {}).get('operation', None) == 'send'
                and result.get('data', {}).get('message_id', None) is not None
            )
        ]
        errors = [
            result.get('data', {}).get('error')
            for result in results
            if (
                not result.get('active', False)
                and result.get('data', {}).get('error') is not None
            )
        ]
        passive_fallbacks = [
            result.get('data', {}).get('passive_fallback')
            for result in results
            if result.get('data', {}).get('passive_fallback') is not None
        ]
        res_data['data'].update({
            'chat_type': str(chat_type),
            'chat_id': None if chat_id is None else str(chat_id),
            'operation': 'send',
            'message_id': message_ids[0] if len(message_ids) == 1 else None,
            'message_ids': message_ids,
            'partial': any(result.get('active', False) for result in results) and not res_data['active'],
            'error': errors[0] if len(errors) > 0 else None,
            'errors': errors,
            'passive_fallbacks': passive_fallbacks,
            'results': results
        })
        if any(result['data'].get('rate_limited') for result in results):
            res_data['data']['rate_limited'] = True
        return res_data

    @_common._restore_qqguildv2_metadata
    def _validate_keyboard_permissions(keyboard, chat_type):
        if keyboard is None:
            return None
        if type(keyboard) is not dict:
            return 'keyboard must be a dict'
        keyboard_content = keyboard.get('content', None)
        if keyboard_content is None:
            return None
        if type(keyboard_content) is not dict:
            return 'keyboard content must be a dict'
        rows = keyboard_content.get('rows', [])
        if type(rows) is not list:
            return 'keyboard rows must be a list'
        for row in rows:
            if type(row) is not dict or type(row.get('buttons', [])) is not list:
                return 'keyboard row buttons must be a list'
            for button in row.get('buttons', []):
                if type(button) is not dict:
                    return 'keyboard button must be a dict'
                action = button.get('action', None)
                if action is None:
                    continue
                if type(action) is not dict:
                    return 'keyboard action must be a dict'
                permission = action.get('permission', None)
                if permission is None:
                    continue
                if type(permission) is not dict:
                    return 'keyboard permission must be a dict'
                permission_type = permission.get('type', None)
                if (
                    permission_type is not None
                    and (
                        type(permission_type) is not int
                        or permission_type not in [0, 1, 2]
                    )
                ):
                    return 'keyboard permission type must be 0, 1 or 2'
                for data_key in ['specify_user_ids', 'specify_role_ids']:
                    data_value = permission.get(data_key, None)
                    if data_value is not None and type(data_value) is not list:
                        return 'keyboard permission %s must be a list' % data_key
                if (
                    chat_type in ['qq_group', 'qq_private']
                    and permission.get('specify_role_ids', None)
                ):
                    return 'specify_role_ids is only available for guild channels'
        return None

    @_common._restore_qqguildv2_metadata
    def delete_message(target_event, chat_type, chat_id, message_id):
        if chat_type not in ['qq_group', 'qq_private', 'guild_channel', 'guild_private']:
            return _common.event_action._make_local_result(
                chat_type,
                chat_id,
                'delete',
                'unsupported chat_type',
                message_id=message_id
            )
        if chat_id is None or str(chat_id) == '':
            return _common.event_action._make_local_result(
                chat_type,
                chat_id,
                'delete',
                'chat_id is required',
                message_id=message_id
            )
        if message_id is None or str(message_id) == '':
            return _common.event_action._make_local_result(
                chat_type,
                chat_id,
                'delete',
                'message_id is required'
            )

        if chat_type in ['qq_group', 'qq_private']:
            if not _common._acquire_delete_rate(target_event.bot_info.hash):
                return _common.event_action._make_local_result(
                    chat_type,
                    chat_id,
                    'delete',
                    'message recall rate limit exceeded',
                    message_id=message_id
                )

        this_msg = None
        if chat_type == 'qq_private':
            this_msg = _common.API.deleteQQDirectMessage(_common.get_SDK_bot_info_from_Event(target_event))
            this_msg.metadata.openid = str(chat_id)
        elif chat_type == 'qq_group':
            this_msg = _common.API.deleteQQMessage(_common.get_SDK_bot_info_from_Event(target_event))
            this_msg.metadata.group_openid = str(chat_id)
        elif chat_type == 'guild_private':
            this_msg = _common.API.deleteDirectMessage(_common.get_SDK_bot_info_from_Event(target_event))
            this_msg.metadata.guild_id = str(chat_id)
        else:
            this_msg = _common.API.deleteMessage(_common.get_SDK_bot_info_from_Event(target_event))
            this_msg.metadata.channel_id = str(chat_id)
        this_msg.metadata.message_id = str(message_id)
        this_msg.do_api('DELETE')
        res_data = _common.event_action._make_api_result(
            target_event,
            this_msg,
            chat_type,
            chat_id,
            'delete',
            fallback_message_id=message_id
        )
        already_recalled = False
        if chat_type in ['qq_group', 'qq_private']:
            recall_status, already_recalled, recalled_by, retryable = (
                _common._classify_qq_recall_result(res_data)
            )
            res_data['data']['recall_status'] = recall_status
            res_data['data']['already_recalled'] = already_recalled
            res_data['data']['recalled_by'] = recalled_by
            res_data['data']['retryable'] = retryable
            if res_data['active'] or already_recalled:
                _common._mark_qq_message_recalled(
                    target_event.bot_info.hash,
                    chat_type,
                    chat_id,
                    message_id,
                    recalled_by=recalled_by,
                )
        if (
            not res_data['active']
            and target_event.log_func is not None
            and not getattr(this_msg, '_qq_failure_logged', False)
        ):
            try:
                log_level = 1 if already_recalled else 3
                target_event.log_func(
                    log_level,
                    'OlivOS qqGuildv2SDK delete message response: HTTP %s %s' % (
                        str(this_msg.res_code),
                        str(this_msg.res)
                    ),
                    [
                        (target_event.getBotIDStr(), 'default'),
                        (_common.modelName, 'default'),
                        ('delete_msg', 'callback')
                    ]
                )
            except Exception:
                _common.traceback.print_exc()
        return res_data

    # 通过 OlivOS 既有 delete_msg 接口自动选择 QQ/频道撤回路由
    @_common._restore_qqguildv2_metadata
    def delete_msg(target_event, message_id):
        target_data = target_event.data
        if target_data is None or not hasattr(target_data, 'extend'):
            return _common.event_action._make_local_result(
                'unknown',
                None,
                'delete',
                'current event has no chat context',
                message_id=message_id
            )
        extend_data = target_data.extend
        flag_from_qq = extend_data.get('flag_from_qq', False)
        flag_from_direct = extend_data.get('flag_from_direct', False)
        if flag_from_qq and flag_from_direct:
            chat_type = 'qq_private'
            chat_id = target_data.user_id
        elif flag_from_qq:
            chat_type = 'qq_group'
            chat_id = target_data.group_id
        elif flag_from_direct:
            chat_type = 'guild_private'
            chat_id = extend_data.get('host_group_id', None)
            if chat_id is None:
                chat_id = getattr(target_data, 'group_id', None)
        else:
            chat_type = 'guild_channel'
            chat_id = getattr(target_data, 'group_id', None)
        return _common.event_action.delete_message(
            target_event,
            chat_type,
            chat_id,
            message_id
        )

    @_common._restore_qqguildv2_metadata
    def get_msg(target_event, message_id):
        """获取指定消息,返回结构与 OneBot get_msg 对齐。

        优先读消息内容缓存(收到的消息与机器人自己发出的消息都会登记);
        缓存未命中且处于频道上下文时,回源官方"获取指定消息"接口。
        QQ 群/C2C 没有对应官方接口,只能依赖缓存命中。
        """
        res_data = _common.OlivOS.contentAPI.api_result_data_template.get_msg()
        if message_id is None or str(message_id) == '':
            return res_data
        message_id = str(message_id)

        @_common._restore_qqguildv2_metadata
        def fill_from_record(record):
            res_data['active'] = True
            res_data['data']['message_id'] = record.get('message_id', message_id)
            res_data['data']['id'] = record.get('message_id', message_id)
            sender_id = record.get('sender_id', None)
            sender_name = record.get('sender_name', None)
            if sender_id is not None:
                res_data['data']['sender']['id'] = str(sender_id)
                res_data['data']['sender']['user_id'] = str(sender_id)
            res_data['data']['sender']['name'] = sender_name
            res_data['data']['sender']['nickname'] = sender_name
            res_data['data']['time'] = record.get('time', -1)
            res_data['data']['message'] = record.get('message', None)
            res_data['data']['raw_message'] = record.get('raw_message', None)

        cached_record = _common._get_qq_rx_message(target_event.bot_info.hash, message_id)
        if cached_record is not None:
            fill_from_record(cached_record)
            return res_data

        # 缓存未命中:仅频道消息可通过官方接口回源,channel_id 取当前事件上下文。
        target_data = getattr(target_event, 'data', None)
        extend_data = getattr(target_data, 'extend', None)
        if not isinstance(extend_data, dict) or extend_data.get('flag_from_qq', False):
            return res_data
        channel_id = extend_data.get('group_id', None)
        if channel_id is None or str(channel_id) in ['', 'None']:
            channel_id = getattr(target_data, 'group_id', None)
        if channel_id is None or str(channel_id) in ['', 'None']:
            return res_data
        try:
            this_msg = _common.API.getMessage(_common.get_SDK_bot_info_from_Event(target_event))
            this_msg.metadata.channel_id = str(channel_id)
            this_msg.metadata.message_id = message_id
            this_msg.do_api('GET')
            if (
                this_msg.res_code is None
                or not (200 <= this_msg.res_code < 300)
            ):
                _common._log_qq_api_failure(this_msg, operation='get_msg', target_event=target_event)
                return res_data
            raw_obj = _common.init_api_json(this_msg.res)
            if type(raw_obj) is not dict:
                return res_data
            # 响应为 {"message": {...}} 包装结构,兼容直接返回消息对象的情况。
            msg_data = raw_obj.get('message', raw_obj)
            if type(msg_data) is not dict or msg_data.get('id', None) is None:
                return res_data
            tmp_message_obj = _common.OlivOS.messageAPI.Message_templet(
                'qqGuild_string',
                str(msg_data.get('content', ''))
            )
            tmp_message_obj.mode_rx = 'olivos_para'
            tmp_message_obj.data_raw = tmp_message_obj.data.copy()
            tmp_message_obj.data_raw.extend(
                _common._get_message_attachments(msg_data.get('attachments', None))
            )
            try:
                tmp_message_obj.init_data()
            except Exception:
                tmp_message_obj.active = False
            tmp_reference = msg_data.get('message_reference', None)
            if isinstance(tmp_reference, dict):
                _common._apply_qq_message_reference(
                    tmp_message_obj,
                    tmp_reference.get('message_id', None)
                )
            author = msg_data.get('author', {})
            if not isinstance(author, dict):
                author = {}
            # 回源结果登记进缓存,后续同一消息的 get_msg 免请求。
            _common._register_qq_rx_message(
                target_event.bot_info.hash,
                'guild_channel',
                msg_data.get('channel_id', channel_id),
                msg_data.get('id', None),
                message_obj=tmp_message_obj if tmp_message_obj.active else None,
                content=None if tmp_message_obj.active else str(msg_data.get('content', '')),
                raw_content=msg_data.get('content', None),
                sender_id=author.get('id', None),
                sender_name=_common._get_qq_author_name(author),
                timestamp=msg_data.get('timestamp', None),
                channel_id=msg_data.get('channel_id', channel_id)
            )
            fetched_record = _common._get_qq_rx_message(
                target_event.bot_info.hash,
                str(msg_data.get('id', message_id))
            )
            if fetched_record is not None:
                fill_from_record(fetched_record)
        except Exception:
            _common.traceback.print_exc()
        return res_data

    @_common._restore_qqguildv2_metadata
    def get_forward_msg(target_event, message_id):
        """获取收到的 QQ 合并转发节点,返回与 OneBot 对齐的结果。"""
        res_data = _common.OlivOS.contentAPI.api_result_data_template.get_forward_msg()
        messages = _common._get_qq_forward_message(
            target_event.bot_info.hash,
            message_id
        )
        if messages is not None:
            res_data['active'] = True
            res_data['data']['messages'] = messages
        return res_data

    # ============ 通用原始接口调用结果包装 ============
    # 平台接口返回体差异较大(对象/数组/空体),统一包装为 universal_result,
    # 原始响应放在 data.response,由调用方按文档自行取字段。
    @_common._restore_qqguildv2_metadata
    def _make_raw_api_result(api_obj, operation):
        res_data = _common.OlivOS.contentAPI.api_result_data_template.universal_result()
        raw_obj = None
        if api_obj.res is not None:
            try:
                raw_obj = _common.json.loads(api_obj.res)
            except Exception:
                raw_obj = None
        api_code = None
        api_short_code = None
        error_message = None
        if type(raw_obj) is dict:
            api_code = _common.event_action._get_api_error_code(raw_obj)
            api_short_code = _common._parse_qq_api_code_value(raw_obj.get('code', None))
            error_message = raw_obj.get('message', raw_obj.get('msg', None))
        flag_success = (
            api_obj.res_code is not None
            and 200 <= api_obj.res_code < 300
            and api_code in [None, 0]
        )
        res_data['active'] = flag_success
        res_data['data'].update({
            'operation': str(operation),
            'http_status': api_obj.res_code,
            'error_code': api_code,
            'code': api_short_code,
            'error': None if flag_success else error_message,
            'response': raw_obj if raw_obj is not None else api_obj.res
        })
        if not flag_success:
            _log_qq_api_failure(api_obj, operation=operation, flag_success=flag_success)
        return res_data

    @_common._restore_qqguildv2_metadata
    def _run_raw_api(api_obj, operation, req_type='GET'):
        api_obj.do_api(req_type)
        return _common.event_action._make_raw_api_result(api_obj, operation)

    @_common._restore_qqguildv2_metadata
    def _raw_response(raw_result):
        if not isinstance(raw_result, dict):
            return None
        response = raw_result.get('data', {}).get('response', None)
        return response

    @_common._restore_qqguildv2_metadata
    def _standard_group_info(raw_result, fallback_id=None):
        res_data = _common.OlivOS.contentAPI.api_result_data_template.get_group_info()
        response = _common.event_action._raw_response(raw_result)
        if not isinstance(raw_result, dict) or not raw_result.get('active', False) or not isinstance(response, dict):
            return res_data
        group_id = response.get('id', fallback_id)
        res_data['active'] = group_id is not None
        _common._qq_standard_group_fields(response, group_id, res_data['data'])
        return res_data

    @_common._restore_qqguildv2_metadata
    def _standard_group_list(raw_result):
        res_data = _common.OlivOS.contentAPI.api_result_data_template.get_group_list()
        response = _common.event_action._raw_response(raw_result)
        if not isinstance(raw_result, dict) or not raw_result.get('active', False):
            return res_data
        if isinstance(response, dict):
            response_items = response.get('data', response.get('items', response.get('channels', None)))
            if isinstance(response_items, dict):
                response_items = response_items.get('items', response_items.get('channels', None))
        else:
            response_items = response
        if not isinstance(response_items, list):
            return res_data
        res_data['active'] = True
        for item in response_items:
            if not isinstance(item, dict):
                continue
            item_id = item.get('id', None)
            if item_id is None:
                continue
            res_data['data'].append(_common._qq_standard_group_fields(item, item_id, {}))
        return res_data

    @_common._restore_qqguildv2_metadata
    def _standard_group_member_list(raw_result, fallback_group_id=None):
        res_data = _common.OlivOS.contentAPI.api_result_data_template.get_group_member_list()
        response = _common.event_action._raw_response(raw_result)
        if not isinstance(raw_result, dict) or not raw_result.get('active', False):
            return res_data
        if isinstance(response, dict):
            response_items = response.get('data', response.get('members', response.get('items', None)))
            if isinstance(response_items, dict):
                response_items = response_items.get(
                    'members',
                    response_items.get('items', response_items.get('data', None))
                )
        else:
            response_items = response
        if not isinstance(response_items, list):
            return res_data
        res_data['active'] = True
        for item in response_items:
            if not isinstance(item, dict):
                continue
            user_info = item.get('user', None)
            if not isinstance(user_info, dict):
                user_info = {}
            user_id = item.get(
                'user_id',
                item.get('member_openid', item.get('id', user_info.get('id', None)))
            )
            if user_id is None:
                continue
            member = _common.OlivOS.contentAPI.api_result_data_template.get_group_member_info_strip()
            member['id'] = str(user_id)
            member['user_id'] = str(user_id)
            member['group_id'] = None if fallback_group_id is None else str(fallback_group_id)
            member['name'] = item.get(
                'username',
                item.get(
                    'nickname',
                    item.get('name', user_info.get('username', user_info.get('nickname', None)))
                )
            )
            member['card'] = item.get('nick', item.get('card', member['name']))
            member['role'] = item.get('role', None)
            member['extra'] = _common.copy.deepcopy(item)
            res_data['data'].append(member)
        return res_data
