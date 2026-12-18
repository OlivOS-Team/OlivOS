# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/qqGuildv2SDKUser.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   用户目录、自身身份与资料查询
'''


from . import qqGuildv2SDKCommon as _common


@_common._restore_qqguildv2_metadata
def _register_qq_user_info(
    bot_hash,
    user_obj,
    role=None,
    chat_type=None,
    chat_id=None,
    source=None
):
    # 登记/合并用户信息:author、mentions 条目、频道 user 对象均可直接传入。
    # 同一用户的各类 OpenID/统一账号各建一条索引,指向同一记录。
    # Global state is owned by the compatibility namespace.
    if not isinstance(user_obj, dict):
        return None
    id_keys = [
        'member_openid', 'user_openid', 'union_openid',
        'union_user_account', 'id'
    ]
    user_ids = []
    for id_key in id_keys:
        user_id = user_obj.get(id_key, None)
        if user_id is not None and str(user_id) != '' and str(user_id) not in user_ids:
            user_ids.append(str(user_id))
    if len(user_ids) == 0:
        return None
    username = user_obj.get('username', None)
    if (
        not isinstance(username, str)
        or username.strip() == ''
        or username in ['用户', 'Nobody']
    ):
        # 平台缺省昵称/框架占位名不入缓存,避免覆盖真实昵称。
        username = None
    now_monotonic = _common.time.monotonic()
    with _common.sdkUserInfoLock:
        if now_monotonic - _common.sdkUserInfoLastCleanup >= _common._policy.USER_INFO_CACHE_SWEEP_INTERVAL:
            expired_keys = [
                key for key, data in _common.sdkUserInfo.items()
                if now_monotonic - data['time_monotonic'] >= _common._policy.sdkUserInfoTTL
            ]
            for key in expired_keys:
                _common.sdkUserInfo.pop(key, None)
            _common.sdkUserInfoLastCleanup = now_monotonic
        record = None
        for user_id in user_ids:
            record = _common.sdkUserInfo.get((str(bot_hash), user_id), None)
            if record is not None:
                break
        if record is None:
            record = {
                'id': user_ids[0],
                'name': None,
                'member_openid': None,
                'user_openid': None,
                'union_openid': None,
                'union_user_account': None,
                'bot': None,
                'role': None,
                'chat_type': None,
                'chat_id': None,
                'time': 0,
                'time_monotonic': 0.0
            }
        for id_key in ['member_openid', 'user_openid', 'union_openid']:
            id_value = user_obj.get(id_key, None)
            if id_value is not None and str(id_value) != '':
                record[id_key] = str(id_value)
        union_user_account = user_obj.get('union_user_account', None)
        if union_user_account is not None and str(union_user_account) != '':
            record['union_user_account'] = str(union_user_account)
        if isinstance(user_obj.get('bot', None), bool):
            record['bot'] = user_obj['bot']
        if username is not None:
            record['name'] = username
        allow_flag = user_obj.get('allow_proactive_msg', None)
        if isinstance(allow_flag, bool):
            record['allow_proactive_msg'] = allow_flag
        if role is not None:
            record['role'] = str(role)
        if chat_type is not None:
            record['chat_type'] = str(chat_type)
        if chat_id is not None and str(chat_id) != '':
            record['chat_id'] = str(chat_id)
        record['time'] = int(_common.time.time())
        record['time_monotonic'] = now_monotonic
        # 容量上限:一次性淘汰最旧的一批,避免每条消息都全量扫描。
        if len(_common.sdkUserInfo) >= _common._policy.sdkUserInfoMaxSize:
            oldest_keys = sorted(
                _common.sdkUserInfo,
                key=_common._restore_qqguildv2_metadata(lambda key: _common.sdkUserInfo[key]['time_monotonic'])
            )[:max(
                _common._policy.USER_INFO_CACHE_EVICT_MIN,
                len(_common.sdkUserInfo) - _common._policy.sdkUserInfoMaxSize + len(user_ids)
            )]
            for key in oldest_keys:
                _common.sdkUserInfo.pop(key, None)
        for user_id in user_ids:
            _common.sdkUserInfo[(str(bot_hash), user_id)] = record
    # Tier 0(0 QPM):群消息事件的 author/mentions 自带昵称与角色,顺手写入
    # 群成员持久化缓存,这是零成本的补全来源。
    if chat_type == 'qq_group':
        member_openid = user_obj.get('member_openid', None)
        if member_openid is None:
            member_openid = user_obj.get('id', None)
        member_role = role
        if member_role is None:
            member_role = user_obj.get('member_role', None)
        member_nickname = user_obj.get('member_nickname', None)
        _common._qq_group_member_cache_record(
            bot_hash,
            chat_id,
            member_openid,
            username=username,
            member_role=member_role,
            bot=user_obj.get('bot', None),
            joined_at=user_obj.get('joined_at', None),
            union_openid=user_obj.get('union_openid', None),
            member_nickname=member_nickname,
            source=source
        )
    return record


@_common._restore_qqguildv2_metadata
def _clear_qq_user_role_in_cache(bot_hash, user_id, group_openid=None, expected_role=None):
    """清空内存用户缓存中已失效的角色（如群主转移时清理前任群主的 owner 角色）。"""
    if user_id is None or str(user_id) == '':
        return False
    bot_hash_str = str(bot_hash)
    user_id_str = str(user_id)
    gid = None if group_openid is None or str(group_openid) == '' else str(group_openid)
    with _common.sdkUserInfoLock:
        record = _common.sdkUserInfo.get((bot_hash_str, user_id_str), None)
        if record is None:
            return False
        if gid is not None:
            rec_chat_id = record.get('chat_id', None)
            if rec_chat_id is not None and str(rec_chat_id) != gid:
                return False
        if expected_role is not None and record.get('role', None) != str(expected_role):
            return False
        record['role'] = None
        return True


@_common._restore_qqguildv2_metadata
def _register_qq_user_info_from_mentions(
    bot_hash,
    mentions,
    chat_type=None,
    chat_id=None,
    exclude_ids=None
):
    if not isinstance(mentions, list):
        return
    exclude_set = (
        {str(item) for item in exclude_ids if item is not None}
        if exclude_ids else set()
    )
    id_keys = (
        'member_openid', 'user_openid', 'union_openid',
        'union_user_account', 'id'
    )
    for mention in mentions:
        if exclude_set and isinstance(mention, dict):
            mention_ids = {
                str(mention[id_key])
                for id_key in id_keys
                if mention.get(id_key, None) is not None and str(mention[id_key]) != ''
            }
            if mention_ids & exclude_set:
                continue
        _common._register_qq_user_info(
            bot_hash,
            mention,
            chat_type=chat_type,
            chat_id=chat_id
        )


@_common._restore_qqguildv2_metadata
def _get_qq_user_info(bot_hash, user_id):
    if user_id is None or str(user_id) == '':
        return None
    with _common.sdkUserInfoLock:
        record = _common.sdkUserInfo.get((str(bot_hash), str(user_id)), None)
        if record is None:
            return None
        if _common.time.monotonic() - record['time_monotonic'] >= _common._policy.sdkUserInfoTTL:
            _common.sdkUserInfo.pop((str(bot_hash), str(user_id)), None)
            return None
        return _common.copy.deepcopy(record)


@_common._restore_qqguildv2_metadata
def _get_qq_user_name_from_cache(bot_hash, user_id):
    record = _common._get_qq_user_info(bot_hash, user_id)
    if record is None:
        return None
    return record.get('name', None)


@_common._restore_qqguildv2_metadata
def _get_qq_author_name_cached(bot_hash, author, fallback_user_id=None):
    # 本条消息带昵称就用本条的;缺省时回退到该用户历史消息留下的缓存昵称。
    author_name = _common._get_qq_author_name(author)
    if author_name != '用户':
        return author_name
    lookup_ids = []
    if isinstance(author, dict):
        for id_key in [
            'member_openid', 'user_openid', 'union_openid',
            'union_user_account', 'id'
        ]:
            id_value = author.get(id_key, None)
            if id_value is not None and str(id_value) != '':
                lookup_ids.append(str(id_value))
    if fallback_user_id is not None and str(fallback_user_id) != '':
        lookup_ids.append(str(fallback_user_id))
    for lookup_id in lookup_ids:
        cached_name = _common._get_qq_user_name_from_cache(bot_hash, lookup_id)
        if cached_name is not None:
            return cached_name
    return '用户'


@_common._restore_qqguildv2_metadata
def _read_qq_bot_self():
    with _common.sdkSubSelfOpenInfoLock:
        try:
            with open(_common.sdkSubSelfOpenInfoFile, 'r', encoding='utf-8') as file_obj:
                data = _common.json.load(file_obj)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}


@_common._restore_qqguildv2_metadata
def _write_qq_bot_self(data):
    with _common.sdkSubSelfOpenInfoLock:
        directory = _common.os.path.dirname(_common.sdkSubSelfOpenInfoFile)
        _common.os.makedirs(directory, exist_ok=True)
        temporary = _common.sdkSubSelfOpenInfoFile + '.' + _common.uuid.uuid4().hex + '.tmp'
        try:
            with open(temporary, 'w', encoding='utf-8') as file_obj:
                _common.json.dump(data, file_obj, ensure_ascii=False)
            _common.os.replace(temporary, _common.sdkSubSelfOpenInfoFile)
        finally:
            if _common.os.path.exists(temporary):
                _common.os.remove(temporary)


@_common._restore_qqguildv2_metadata
def _set_qq_bot_self_open_id(bot_hash, openid):
    _common.sdkSubSelfOpenInfo[bot_hash] = openid
    proc = getattr(_common.OlivOS.pluginAPI, 'gProc', None)
    if proc is not None:
        proc.Proc_data.setdefault('qqGuildv2_self_openid', {})[bot_hash] = openid


@_common._restore_qqguildv2_metadata
def _record_qq_bot_self_open_id(bot_hash, openid, appid=None, group_openid=None, source='event'):
    """记录事件或接口直接携带的机器人自身群 openid，避免额外发起 bot_state 探测。"""
    if openid is None or str(openid).strip() == '':
        return None
    bot_hash = str(bot_hash)
    openid = str(openid).strip()
    with _common.sdkSubSelfOpenInfoLock:
        already_cached = _common.sdkSubSelfOpenInfo.get(bot_hash) == openid
        _common._set_qq_bot_self_open_id(bot_hash, openid)
        if already_cached:
            return openid
    seeds = _common.qqStore.list_seed_groups(bot_hash)
    if group_openid is not None and str(group_openid) != '':
        gid = str(group_openid)
        if gid not in seeds and len(seeds) < _common._policy.SELF_OPENID_SEED_LIMIT:
            seeds.append(gid)
    with _common.sdkSubSelfOpenInfoLock:
        data = _common._read_qq_bot_self()
        existing = data.get(bot_hash)
        if not (isinstance(existing, dict) and existing.get('openid') == openid):
            data[bot_hash] = {
                'openid': openid,
                'source': str(source),
                'appid': '' if appid is None else str(appid),
                'seed_groups': seeds,
                'updated_at': int(_common.time.time())
            }
            try:
                _common._write_qq_bot_self(data)
            except OSError:
                _common.traceback.print_exc()
        _common._set_qq_bot_self_open_id(bot_hash, openid)
    return openid


@_common._restore_qqguildv2_metadata
def _get_qq_group_self_open_id(bot_hash, group_openid, bot_info, now=None):
    bot_hash = str(bot_hash)
    api_bot_hash = None
    if bot_info is not None:
        api_bot_hash = str(_common.OlivOS.API.getBotHash(
            bot_id=bot_info.id,
            platform_sdk='qqGuildv2_link',
            platform_platform='qqGuild',
            platform_model=bot_info.model
        ))
    with _common.sdkSubSelfOpenInfoLock:
        openid = _common.sdkSubSelfOpenInfo.get(bot_hash)
        if openid:
            _common._set_qq_bot_self_open_id(bot_hash, openid)
            return openid
        saved = _common._read_qq_bot_self().get(bot_hash)
        if isinstance(saved, dict) and saved.get('openid'):
            openid = str(saved['openid'])
            _common._set_qq_bot_self_open_id(bot_hash, openid)
            return openid
        if (
            _common._check_qq_group_api_denied(bot_hash, 'group_bot_state')
            or (
                api_bot_hash is not None
                and _common._check_qq_group_api_denied(api_bot_hash, 'group_bot_state')
            )
            or bot_hash in _common.sdkSubSelfOpenInfoInFlight
        ):
            return None
        _common.sdkSubSelfOpenInfoInFlight.add(bot_hash)
    try:
        candidates = _common.qqStore.list_seed_groups(bot_hash)
        if group_openid is not None and str(group_openid) != '':
            group_openid = str(group_openid)
            if group_openid not in candidates and len(candidates) < _common._policy.SELF_OPENID_SEED_LIMIT:
                candidates.append(group_openid)
        for candidate in candidates:
            request_time = _common.time.monotonic() if now is None else now
            cache_key = (bot_hash, candidate)
            with _common.sdkSubSelfOpenInfoLock:
                if _common.sdkSubSelfOpenInfoRetryAt.get(cache_key, 0.0) > request_time:
                    continue
                history = _common.sdkSubSelfOpenInfoRequestHistory.setdefault(bot_hash, _common.deque())
                while history and history[0] <= request_time - _common._policy.sdkSubSelfOpenInfoRateWindow:
                    history.popleft()
                if len(history) >= _common._policy.sdkSubSelfOpenInfoRateLimit:
                    return None
                history.append(request_time)
                _common.sdkSubSelfOpenInfoRetryAt[cache_key] = (
                    request_time + _common._policy.sdkSubSelfOpenInfoRetryCooldown
                )
            api_msg_obj = _common.API.getQQGroupBotState(bot_info)
            api_msg_obj.metadata.group_openid = candidate
            api_res = _common._do_qq_group_api_request(
                bot_info, api_msg_obj, 'GET', 'group_bot_state'
            )
            if api_res.get('denied', False):
                return None
            if _common._qq_api_result_has_code(api_res, {11255}):
                # 11255 语义未公开：不在这里删库，只标 suspect 并换下一个种子群。
                _common.qqStore.mark_group_suspect(bot_hash, candidate)
                continue
            if _common._qq_api_result_has_code(api_res, {100017, 40023001}):
                with _common.sdkSubSelfOpenInfoLock:
                    _common.sdkSubSelfOpenInfoRetryAt[cache_key] = (
                        request_time + _common._policy.SELF_OPENID_THROTTLE_COOLDOWN
                    )
                continue
            if not api_res.get('active', False):
                continue
            response = api_res.get('response', None)
            if not isinstance(response, dict):
                continue
            openid = response.get('member_openid')
            if openid is None or str(openid) == '':
                continue
            openid = str(openid)
            _common.qqStore.touch_group(bot_hash, candidate)
            _common._clear_qq_group_suspect_state(bot_hash, candidate)
            _common._clear_qq_group_backoff_for_group(bot_hash, candidate)
            seeds = _common.qqStore.list_seed_groups(bot_hash)
            with _common.sdkSubSelfOpenInfoLock:
                data = _common._read_qq_bot_self()
                data[bot_hash] = {
                    'openid': openid, 'source': 'group', 'appid': str(bot_info.id),
                    'seed_groups': seeds, 'updated_at': int(_common.time.time())
                }
                try:
                    _common._write_qq_bot_self(data)
                except OSError:
                    _common.traceback.print_exc()
                _common._set_qq_bot_self_open_id(bot_hash, openid)
                _common.sdkSubSelfOpenInfoRetryAt.pop(cache_key, None)
            return openid
        return None
    finally:
        with _common.sdkSubSelfOpenInfoLock:
            _common.sdkSubSelfOpenInfoInFlight.discard(bot_hash)


@_common._restore_qqguildv2_metadata
def init_qq_bot_self(bot_info_dict):
    for bot_hash, plugin_bot_info in list(bot_info_dict.items()):
        if plugin_bot_info.platform.get('sdk') != 'qqGuildv2_link':
            continue
        try:
            _common._get_qq_group_self_open_id(
                str(bot_hash), None, _common.get_SDK_bot_info_from_Plugin_bot_info(plugin_bot_info)
            )
        except Exception:
            _common.traceback.print_exc()


@_common._restore_qqguildv2_metadata
def _qq_nickname_usable(value):
    return isinstance(value, str) and value.strip() not in ['', '用户', 'Nobody']


@_common._restore_qqguildv2_metadata
def _qq_user_avatar_url(appid, openid):
    # 官方返回的头像地址不入库。对外一律按 appid + openid 自己拼。
    if appid is None or openid is None:
        return None
    appid_text = str(appid).strip()
    openid_text = str(openid).strip()
    if appid_text in ['', '-1'] or openid_text in ['', '-1']:
        return None
    return 'https://q.qlogo.cn/qqapp/%s/%s/0' % (appid_text, openid_text)


@_common._restore_qqguildv2_metadata
def _get_qq_group_member_card(bot_hash, author, group_openid=None, fallback_user_id=None):
    # 只取群名片，不回落到 QQ 昵称：全局昵称由 _get_qq_author_name_cached 单独给。
    if isinstance(author, dict) and _common._qq_nickname_usable(author.get('member_nickname', None)):
        return author.get('member_nickname').strip()
    member_openid = None
    if isinstance(author, dict):
        member_openid = author.get('member_openid', author.get('id', None))
    if member_openid is None:
        member_openid = fallback_user_id
    if group_openid is None or member_openid is None:
        return None
    row = _common.qqStore.get_member(bot_hash, group_openid, member_openid)
    if isinstance(row, dict) and _common._qq_nickname_usable(row.get('member_nickname', None)):
        return row.get('member_nickname').strip()
    return None


@_common._restore_qqguildv2_metadata
def _attach_qq_user_event_fields(target_event, author, openid, event_data=None, flag_group=False):
    extend = getattr(getattr(target_event, 'data', None), 'extend', None)
    if not isinstance(extend, dict):
        return
    appid = None
    base_info = getattr(target_event, 'base_info', None)
    if isinstance(base_info, dict):
        appid = base_info.get('self_id', None)
    if appid is None:
        appid = getattr(getattr(target_event, 'bot_info', None), 'id', None)
    avatar = _common._qq_user_avatar_url(appid, openid)
    if avatar is not None:
        extend['avatar'] = avatar
    if isinstance(author, dict) and isinstance(author.get('allow_proactive_msg', None), bool):
        extend['allow_proactive_msg'] = author['allow_proactive_msg']
    if flag_group and isinstance(event_data, dict):
        union_group = event_data.get('union_group_openid', None)
        if isinstance(union_group, str) and union_group.strip() != '':
            extend['union_group_openid'] = union_group.strip()


@_common._restore_qqguildv2_metadata
def _acquire_qq_user_info_rate():
    now = _common.time.monotonic()
    with _common.sdkQQUserInfoRateLock:
        history = _common.sdkQQUserInfoRateHistory
        while history and now - history[0] >= _common._policy.qqUserInfoRateWindow:
            history.popleft()
        if len(history) >= _common._policy.qqUserInfoRateLimit:
            return False
        history.append(now)
        return True


@_common._restore_qqguildv2_metadata
def _log_qq_user_info_minor_mode(openid):
    # 同一个账号每日只提示一次,避免未成年模式的用户把日志刷满。
    now = _common.time.monotonic()
    key = str(openid)
    with _common.sdkQQUserInfoMinorLogLock:
        # 缺记录不能当 0：monotonic 从开机算起，新机器前 24 小时会被误判成「刚记过」。
        last = _common.sdkQQUserInfoMinorLogged.get(key)
        if last is not None and now - last < _common._policy.USER_INFO_MINOR_LOG_INTERVAL:
            return
        _common.sdkQQUserInfoMinorLogged[key] = now
    proc = getattr(_common.OlivOS.pluginAPI, 'gProc', None)
    log_func = getattr(proc, 'log', None)
    if callable(log_func):
        log_func(
            1,
            _common.OlivOS.L10NAPI.t('Get user basic info returned 40011033 (minor mode); treated as missing data'),
            [(_common.modelName, 'default')]
        )


@_common._restore_qqguildv2_metadata
def _qq_user_info_code(raw_obj):
    api_code, _ = _common._extract_qq_api_codes(raw_obj)
    return api_code


@_common._restore_qqguildv2_metadata
def _fetch_qq_user_basic_info(target_event, openid):
    # GET /v2/users/{openid}/info。失败、非好友、被限流都当 miss，不编数据。
    # 响应里的 avatar 故意不读。
    if openid is None or str(openid).strip() in ['', '-1'] or _common.API is None:
        return None
    if not _common._acquire_qq_user_info_rate():
        return None
    try:
        bot_info = _common.get_SDK_bot_info_from_Event(target_event)
        api_obj = _common.API.getQQUserInfo(bot_info)
        api_obj.metadata.openid = str(openid)
        api_obj.do_api('GET')
        _common._log_qq_api_failure(api_obj, operation='get_qq_user_info', target_event=target_event)
    except Exception:
        return None
    raw_obj = None
    if api_obj.res is not None:
        try:
            raw_obj = _common.json.loads(api_obj.res)
        except (TypeError, ValueError):
            raw_obj = None
    if not isinstance(raw_obj, dict):
        return None
    _, api_codes = _common._extract_qq_api_codes(raw_obj)
    flag_success = (
        api_obj.res_code is not None
        and 200 <= api_obj.res_code < 300
        and all(code_val == 0 for code_val in api_codes)
    )
    if not flag_success or _common.qqUserInfoNoFriendCode in api_codes:
        if bool(api_codes & _common.qqUserInfoMinorModeCodes):
            # 未成年人模式下平台不返回用户资料。这是账号自身状态,换接口也没用,
            # 只按 miss 处理:不进缓存、不编数据,调用方回落到事件里的昵称。
            _common._log_qq_user_info_minor_mode(openid)
        return None
    body = raw_obj
    if not _common._qq_nickname_usable(body.get('username', None)) and isinstance(body.get('data', None), dict):
        body = body['data']
    result = {}
    if _common._qq_nickname_usable(body.get('username', None)):
        result['username'] = body.get('username').strip()
    union_openid = body.get('union_openid', None)
    if isinstance(union_openid, str) and union_openid.strip() != '':
        result['union_openid'] = union_openid.strip()
    if isinstance(body.get('allow_proactive_msg', None), bool):
        result['allow_proactive_msg'] = body['allow_proactive_msg']
    return result


@_common._restore_qqguildv2_metadata
def _apply_qq_user_basic_info(bot_hash, user_id, fetched):
    if not isinstance(fetched, dict) or len(fetched) == 0:
        return None
    payload = {'id': str(user_id)}
    if _common._qq_nickname_usable(fetched.get('username', None)):
        payload['username'] = fetched['username']
    if fetched.get('union_openid', None):
        payload['union_openid'] = fetched['union_openid']
    if isinstance(fetched.get('allow_proactive_msg', None), bool):
        payload['allow_proactive_msg'] = fetched['allow_proactive_msg']
    return _common._register_qq_user_info(bot_hash, payload)


@_common._restore_qqguildv2_metadata
def _take_qq_group_member_profile(target_event, group_id, user_id):
    # 群成员详情未开放时，请求入口会把 11253 记在当前 bot 内存里，这里直接跳过。
    # 其它失败不当成永久禁用，交给调用方改打获取用户基本信息。
    if group_id is None or str(group_id) == '' or user_id is None or str(user_id) == '':
        return None
    if (
        _common._check_qq_group_api_denied(target_event.bot_info.hash, 'group_member_info')
        or _common.event_action is None
    ):
        return None
    raw_result = _common.event_action._request_qq_group_member_info(
        target_event, group_id, user_id
    )
    if not isinstance(raw_result, dict) or not raw_result.get('active', False):
        return None
    response = _common.event_action._raw_response(raw_result)
    if not isinstance(response, dict) or not _common._qq_nickname_usable(response.get('username', None)):
        return None
    member_role = response.get('member_role', None)
    if member_role not in ['member', 'admin', 'owner']:
        member_role = None
    username = response.get('username').strip()
    _common._register_qq_user_info(
        target_event.bot_info.hash,
        {
            'member_openid': response.get('member_openid', user_id),
            'username': username,
            'bot': response.get('bot', None),
            'joined_at': response.get('joined_at', None),
            'union_openid': response.get('union_openid', None),
            'member_nickname': response.get('member_nickname', None)
        },
        role=member_role,
        chat_type='qq_group',
        chat_id=str(group_id),
        source='api'
    )
    return {
        'name': username,
        'member_openid': str(response.get('member_openid', user_id)),
        'union_openid': response.get('union_openid', None),
        'role': member_role
    }


@_common._restore_qqguildv2_metadata
def _ensure_qq_user_basic_info(target_event, user_id, no_cache=False):
    # 只有无缓存、缓存没有昵称、或调用方强制不走缓存时才打接口。缺头像不因此打。
    bot_hash = target_event.bot_info.hash
    record = None if no_cache else _common._get_qq_user_info(bot_hash, user_id)
    need_fetch = (
        no_cache
        or record is None
        or not _common._qq_nickname_usable(record.get('name', None))
    )
    fetched = None
    if need_fetch:
        fetched = _common._fetch_qq_user_basic_info(target_event, user_id)
        if isinstance(fetched, dict) and len(fetched) > 0:
            _common._apply_qq_user_basic_info(bot_hash, user_id, fetched)
            if not no_cache:
                record = _common._get_qq_user_info(bot_hash, user_id)
    return record, fetched


@_common._restore_qqguildv2_metadata
def _fill_qq_stranger_result(res_data, target_event, user_id, record, fetched, no_cache):
    appid = getattr(getattr(target_event, 'bot_info', None), 'id', None)
    avatar = _common._qq_user_avatar_url(appid, user_id)
    if user_id is not None and str(user_id) != '':
        res_data['data']['id'] = str(user_id)
    if avatar is not None:
        res_data['data']['avatar'] = avatar
        res_data['active'] = True
    source = fetched if no_cache else record
    name = None
    if no_cache:
        if isinstance(fetched, dict) and _common._qq_nickname_usable(fetched.get('username', None)):
            name = fetched['username']
    elif record is not None and _common._qq_nickname_usable(record.get('name', None)):
        name = record.get('name')
    if name is not None:
        res_data['active'] = True
        res_data['data']['name'] = name
    if not no_cache and record is not None:
        for extra_key in [
            'member_openid', 'user_openid', 'union_openid',
            'union_user_account', 'role', 'chat_type', 'chat_id', 'time'
        ]:
            res_data['data'][extra_key] = record.get(extra_key, None)
        allow_flag = record.get('allow_proactive_msg', None)
    elif isinstance(fetched, dict):
        allow_flag = fetched.get('allow_proactive_msg', None)
        if fetched.get('union_openid', None):
            res_data['data']['union_openid'] = fetched['union_openid']
    else:
        allow_flag = None
    if isinstance(allow_flag, bool):
        res_data['data']['allow_proactive_msg'] = allow_flag
    return source


class event_action_common(object):
    @_common._restore_qqguildv2_metadata
    def get_login_info(target_event):
        res_data = _common.OlivOS.contentAPI.api_result_data_template.get_login_info()
        raw_obj = None
        if (
            target_event.bot_info.hash in _common.sdkSelfInfo
            and type(_common.sdkSelfInfo[target_event.bot_info.hash]) is dict
            and 'id' in _common.sdkSelfInfo[target_event.bot_info.hash]
            and 'username' in _common.sdkSelfInfo[target_event.bot_info.hash]
        ):
            res_data['active'] = True
            res_data['data']['name'] = str(_common.sdkSelfInfo[target_event.bot_info.hash]['username'])
            res_data['data']['id'] = str(_common.sdkSelfInfo[target_event.bot_info.hash]['id'])
        else:
            try:
                this_msg = _common.API.getMe(_common.get_SDK_bot_info_from_Event(target_event))
                this_msg.do_api('GET')
                _common._log_qq_api_failure(this_msg, operation='get_me', target_event=target_event)
                if this_msg.res is not None:
                    raw_obj = _common.init_api_json(this_msg.res)
                if raw_obj is not None:
                    if (
                        type(raw_obj) is dict
                        and _common.init_api_do_mapping_for_dict(raw_obj, ['id'], str) is not None
                        and _common.init_api_do_mapping_for_dict(raw_obj, ['username'], str) is not None
                    ):
                        res_data['active'] = True
                        res_data['data']['name'] = _common.init_api_do_mapping_for_dict(raw_obj, ['username'], str)
                        res_data['data']['id'] = str(_common.init_api_do_mapping_for_dict(raw_obj, ['id'], str))
            except Exception:
                res_data['active'] = False
        return res_data

    # ============ 用户信息(缓存优先，缺昵称再打获取用户基本信息) ============
    @_common._restore_qqguildv2_metadata
    def get_stranger_info(target_event, user_id, no_cache=False):
        # 私聊/通用查询:缓存优先。没有缓存、没有昵称、或 no_cache 时打
        # GET /v2/users/{openid}/info。群场景走 get_group_member_info，先群后个人。
        res_data = _common.OlivOS.contentAPI.api_result_data_template.get_stranger_info()
        record, fetched = _common._ensure_qq_user_basic_info(target_event, user_id, no_cache)
        _common._fill_qq_stranger_result(res_data, target_event, user_id, record, fetched, no_cache)
        return res_data

    @_common._restore_qqguildv2_metadata
    def get_group_member_info(target_event, group_id, user_id, no_cache=False):
        res_data = _common.OlivOS.contentAPI.api_result_data_template.get_group_member_info()
        bot_hash = target_event.bot_info.hash
        # 缓存够用就不打。不够时先打群成员详情；11253 记在本进程内存，之后跳过。
        # 群接口无效或已跳过，再打获取用户基本信息。
        record = None if no_cache else _common._get_qq_user_info(bot_hash, user_id)
        need_name = (
            no_cache
            or record is None
            or not _common._qq_nickname_usable(record.get('name', None))
        )
        fetched = None
        group_profile = None
        if need_name and group_id is not None and str(group_id) != '':
            group_profile = _common._take_qq_group_member_profile(
                target_event, group_id, user_id
            )
        if group_profile is not None:
            record = group_profile if no_cache else (
                _common._get_qq_user_info(bot_hash, user_id) or group_profile
            )
        elif need_name:
            record, fetched = _common._ensure_qq_user_basic_info(
                target_event, user_id, no_cache
            )
            if no_cache:
                record = None
                if isinstance(fetched, dict) and _common._qq_nickname_usable(fetched.get('username', None)):
                    record = {
                        'name': fetched['username'],
                        'union_openid': fetched.get('union_openid', None),
                        'allow_proactive_msg': fetched.get('allow_proactive_msg', None)
                    }
        if record is not None:
            res_data['active'] = True
            res_data['data']['name'] = record.get('name', None)
            res_data['data']['card'] = record.get('name', None)
            res_data['data']['id'] = str(user_id)
            if isinstance(record.get('allow_proactive_msg', None), bool) and not no_cache:
                res_data['data']['allow_proactive_msg'] = record['allow_proactive_msg']
            elif no_cache and isinstance(fetched, dict) and isinstance(fetched.get('allow_proactive_msg', None), bool):
                res_data['data']['allow_proactive_msg'] = fetched['allow_proactive_msg']
            res_data['data']['user_id'] = str(user_id)
            res_data['data']['group_id'] = None if group_id is None else str(group_id)
            res_data['data']['role'] = record.get('role', None)
            res_data['data']['times']['last_sent_time'] = record.get('time', 0)
            for extra_key in ['member_openid', 'user_openid', 'union_openid']:
                res_data['data'][extra_key] = record.get(extra_key, None)
        target_data = getattr(target_event, 'data', None)
        extend_data = getattr(target_data, 'extend', None)
        if (
            isinstance(extend_data, dict)
            and extend_data.get('flag_from_qq', False)
            and not extend_data.get('flag_from_direct', False)
            and group_id is not None
        ):
            mute_result = (
                _common.event_action._get_qq_group_restrict_chat_setting_cached(
                    target_event,
                    group_id,
                    no_cache=no_cache
                )
            )
            mute_response = _common.event_action._raw_response(mute_result)
            mute_state = _common.event_action._get_qq_group_member_mute_state(
                mute_result,
                user_id
            )
            if isinstance(mute_response, dict):
                res_data['data']['qq_restrict_chat_setting'] = mute_response
                res_data['data']['times']['shut_up_timestamp'] = 0
            if mute_state is not None:
                res_data['active'] = True
                res_data['data']['name'] = mute_state.get(
                    'username',
                    res_data['data'].get('name', None)
                )
                res_data['data']['card'] = res_data['data']['name']
                res_data['data']['id'] = str(user_id)
                res_data['data']['user_id'] = str(user_id)
                res_data['data']['group_id'] = str(group_id)
                res_data['data']['times']['shut_up_timestamp'] = (
                    _common._parse_qq_message_timestamp(
                        mute_state.get('mute_expire_at', None),
                        default=0
                    )
                )
                res_data['data']['qq_mute_state'] = _common.copy.deepcopy(mute_state)
        card = None
        if not no_cache and group_id is not None and str(group_id) != '':
            member_row = _common.qqStore.get_member(bot_hash, group_id, user_id)
            if isinstance(member_row, dict):
                if _common._qq_nickname_usable(member_row.get('member_nickname', None)):
                    card = member_row.get('member_nickname').strip()
                if (
                    res_data['data'].get('role', None) is None
                    and member_row.get('member_role', None) in ('member', 'admin', 'owner')
                ):
                    res_data['active'] = True
                    res_data['data']['role'] = member_row['member_role']
                    res_data['data']['id'] = str(user_id)
                    res_data['data']['user_id'] = str(user_id)
                    res_data['data']['group_id'] = str(group_id)
                if (
                    res_data['data'].get('union_openid', None) is None
                    and member_row.get('union_openid', None)
                ):
                    res_data['data']['union_openid'] = member_row['union_openid']
        if not _common._qq_nickname_usable(card):
            card = res_data['data'].get('name', None)
        if _common._qq_nickname_usable(card):
            res_data['active'] = True
            res_data['data']['card'] = card
            if res_data['data'].get('name', None) is None:
                res_data['data']['name'] = card
        avatar = _common._qq_user_avatar_url(getattr(target_event.bot_info, 'id', None), user_id)
        if avatar is not None:
            res_data['active'] = True
            res_data['data']['id'] = str(user_id)
            res_data['data']['user_id'] = str(user_id)
            res_data['data']['avatar'] = avatar
        if not no_cache and group_id is not None and str(group_id) != '':
            group_row = _common.qqStore.get_group(bot_hash, group_id)
            union_group = None if group_row is None else group_row.get('union_group_openid', None)
            if isinstance(union_group, str) and union_group.strip() != '':
                res_data['data']['union_group_openid'] = union_group
        if no_cache and isinstance(fetched, dict) and isinstance(fetched.get('allow_proactive_msg', None), bool):
            res_data['data']['allow_proactive_msg'] = fetched['allow_proactive_msg']
        return res_data

    @_common._restore_qqguildv2_metadata
    def get_user_info(target_event, user_id):
        # SDK 级完整记录。缺昵称时与 get_stranger_info 一样补一次基本信息。
        # avatar 只挂在返回副本上，不写进缓存。
        res_data = _common.OlivOS.contentAPI.api_result_data_template.universal_result()
        _common._ensure_qq_user_basic_info(target_event, user_id, no_cache=False)
        record = _common._get_qq_user_info(target_event.bot_info.hash, user_id)
        avatar = _common._qq_user_avatar_url(getattr(target_event.bot_info, 'id', None), user_id)
        if record is not None:
            record.pop('time_monotonic', None)
            if avatar is not None:
                record['avatar'] = avatar
            res_data['active'] = True
            res_data['data']['user_info'] = record
        elif avatar is not None:
            res_data['active'] = True
            res_data['data']['user_info'] = {
                'id': str(user_id),
                'avatar': avatar
            }
        return res_data
