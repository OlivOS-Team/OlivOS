# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   tests/test_qqguildv2_passive_rules.py
@Author    :   Desom-fu
@Contact   :   desom233@outlook.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   2026-11-17 群消息被动回复规则：私聊回复、50 次上限、60 分钟有效期
'''

import json
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import OlivOS
from OlivOS.adapter.qqGuild import qqGuildv2Policy as _policy
from OlivOS.adapter.qqGuild import qqGuildv2SDKCommon as common

SDK = OlivOS.qqGuildv2SDK


@pytest.fixture
def bot(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    bot = OlivOS.API.bot_info_T(
        id=10001, platform_sdk='qqGuildv2_link',
        platform_platform='qqGuild', platform_model='public'
    )
    monkeypatch.setattr(common, 'sdkSelfInfo', {bot.hash: {'id': 'bot', 'username': 'bot'}})
    for name in [
        'qqEventDedupeCache', 'sdkUserInfo', 'sdkSubSelfInfo',
        'sdkRxMessageInfo', 'sdkForwardMessageInfo', 'sdkMsgIdxInfo',
        'sdkMsgidinfo', 'sdkEventidinfo',
        'sdkGroupPassiveLimitInfo'
    ]:
        monkeypatch.setattr(common, name, {})
    monkeypatch.setattr(common, '_qq_passive_pool', common._new_qq_passive_pool(common.sdkMsgidinfoLock))
    monkeypatch.setattr(common, '_qq_seq_origins', {})
    monkeypatch.setattr(common, '_qq_seq_deadlines', [])
    monkeypatch.setattr(common, '_qq_friend_events', common.OrderedDict())
    monkeypatch.setattr(common, '_qq_pool_permissions', common.OrderedDict())
    monkeypatch.setattr(common, '_qq_pool_permission_floor', 0)
    monkeypatch.setattr(common, '_get_qq_group_self_open_id', lambda *args: 'bot')
    monkeypatch.setattr(common.req, 'request', Mock(side_effect=AssertionError('Unexpected network call')))
    return bot


def message_event(bot, event_type, data=None):
    body = {
        'id': 'test-message',
        'author': {'member_openid': 'member', 'user_openid': 'user', 'username': 'tester'},
        'group_openid': 'group',
        'content': '',
        'timestamp': int(time.time()),
        **(data or {})
    }
    payload = SDK.PAYLOAD.rxPacket({'op': 0, 's': 1, 't': event_type, 'd': body})
    event = OlivOS.API.Event(SDK.event(payload, bot))
    event.bot_info = bot
    return event


def send_recorder(monkeypatch, responses=None):
    responses = responses or [(200, {'id': 'reply-message'})]
    request = Mock(side_effect=[
        SimpleNamespace(text=json.dumps(body), status_code=status)
        for status, body in responses
    ])
    monkeypatch.setattr(common.req, 'request', request)
    monkeypatch.setattr(common, 'getTokenNow', lambda _: None)
    return request


def test_group_message_id_resolves_for_private_reply_to_sender(bot):
    event = message_event(bot, 'GROUP_MESSAGE_CREATE')
    event.data.extend['reply_msg_id'] = 'group-msg'

    msg_id, event_id = SDK.event_action._resolve_qq_passive_ids(
        event, 'qq_private', 'member'
    )
    assert (msg_id, event_id) == ('group-msg', None)

    # 群消息的凭据只能用来回复这条消息的发送者，目标换成别人就没有凭据。
    assert SDK.event_action._resolve_qq_passive_ids(
        event, 'qq_private', 'other-member'
    ) == (None, None)


def test_private_reply_passes_group_message_id_to_direct_api(bot, monkeypatch):
    request = send_recorder(monkeypatch)
    event = message_event(bot, 'GROUP_MESSAGE_CREATE')
    message = OlivOS.messageAPI.Message_templet('olivos_string', 'hello')

    result = SDK.event_action.send_qq_msg(
        event, 'member', message, reply_msg_id='test-message', flag_direct=True
    )

    assert result['active'] is True
    payload = json.loads(request.call_args.kwargs['data'])
    assert payload == {'content': 'hello', 'msg_type': 0, 'msg_id': 'test-message', 'msg_seq': 1}
    assert request.call_args.args[1].endswith('/v2/users/member/messages')


def test_group_and_private_replies_share_one_message_quota(bot, monkeypatch):
    send_recorder(monkeypatch, [(200, {'id': 'a'}), (200, {'id': 'b'}), (200, {'id': 'c'})])
    event = message_event(bot, 'GROUP_MESSAGE_CREATE')
    common.sdkRxMessageInfo.clear()
    common._qq_passive_pool.discard(str(bot.hash), 'test-message')
    message = OlivOS.messageAPI.Message_templet('olivos_string', 'hello')

    SDK.event_action.send_qq_msg(event, 'group', message, reply_msg_id='test-message')
    SDK.event_action.send_qq_msg(event, 'group', message, reply_msg_id='test-message')
    SDK.event_action.send_qq_msg(
        event, 'member', message, reply_msg_id='test-message', flag_direct=True
    )

    # 同一个 msg_id 在群内和单聊共用次数，私聊回复接着群里的序号往下排。
    assert common.sdkMsgidinfo['|'.join([str(bot.hash), 'qq_group', 'group', 'test-message'])]['seq'] == 3


def test_late_group_origin_does_not_restart_msg_sequence(bot, monkeypatch):
    request = send_recorder(monkeypatch, [(200, {'id': 'private'}), (200, {'id': 'group'})])
    fake = OlivOS.API.Event(OlivOS.contentAPI.fake_sdk_event(bot))
    assert fake.indeAPI.send_message('qq_private', 'member', 'one', reply_msg_id='test-message')['active']
    message = message_event(bot, 'GROUP_MESSAGE_CREATE')
    assert message.reply('two')['active']
    assert [json.loads(call.kwargs['data'])['msg_seq'] for call in request.call_args_list] == [1, 2]


def test_deleted_friend_cannot_consume_group_message_slot(bot, monkeypatch):
    message_event(bot, 'C2C_MESSAGE_CREATE', {'author': {'user_openid': 'member'}})
    now = int(time.time())
    common._track_qq_pool_permission_event(bot.hash, 'FRIEND_DEL', {'openid': 'member', 'timestamp': now})
    event = message_event(bot, 'GROUP_MESSAGE_CREATE', {'id': 'group-message'})
    request = send_recorder(monkeypatch)
    result = event.indeAPI.send_message('qq_private', 'member', 'one', reply_msg_id='group-message')
    assert not result['active']
    request.assert_not_called()
    assert event.reply('in group')['active']
    assert json.loads(request.call_args.kwargs['data'])['msg_seq'] == 1


def test_group_reply_limit_defaults_to_five(bot, monkeypatch):
    monkeypatch.setattr(common, '_get_qq_group_passive_limit', lambda *args, **kwargs: 5)
    event = message_event(bot, 'GROUP_MESSAGE_CREATE')

    for index in range(5):
        assert SDK.event_action._prepare_qq_passive_message(
            event, SimpleNamespace(data=SimpleNamespace()), 'qq_group', 'group', 'group-msg', None
        ) is None
        assert common.sdkMsgidinfo['|'.join([str(bot.hash), 'qq_group', 'group', 'group-msg'])]['seq'] == index + 1

    rejected = SDK.event_action._prepare_qq_passive_message(
        event, SimpleNamespace(data=SimpleNamespace()), 'qq_group', 'group', 'group-msg', None
    )
    assert rejected['data']['error'] == 'passive reply count exceeded'


def test_group_reply_limit_reaches_fifty_for_administrator(bot, monkeypatch):
    monkeypatch.setattr(common, '_get_qq_group_passive_limit', lambda *args, **kwargs: 50)
    event = message_event(bot, 'GROUP_MESSAGE_CREATE')

    for _ in range(50):
        assert SDK.event_action._prepare_qq_passive_message(
            event, SimpleNamespace(data=SimpleNamespace()), 'qq_group', 'group', 'group-msg', None
        ) is None

    rejected = SDK.event_action._prepare_qq_passive_message(
        event, SimpleNamespace(data=SimpleNamespace()), 'qq_group', 'group', 'group-msg', None
    )
    assert rejected['data']['error'] == 'passive reply count exceeded'
    assert common.sdkMsgidinfo['|'.join([str(bot.hash), 'qq_group', 'group', 'group-msg'])]['seq'] == 50


def test_private_group_reply_uses_group_limit(bot, monkeypatch):
    monkeypatch.setattr(common, '_get_qq_group_passive_limit', lambda *args, **kwargs: 50)
    event = message_event(bot, 'GROUP_MESSAGE_CREATE')

    for _ in range(6):
        assert SDK.event_action._prepare_qq_passive_message(
            event, SimpleNamespace(data=SimpleNamespace()), 'qq_private', 'member', 'test-message', None
        ) is None

    assert common.sdkMsgidinfo['|'.join([str(bot.hash), 'qq_group', 'group', 'test-message'])]['seq'] == 6


def test_passive_reply_limit_is_cached_and_defaults_on_denied(bot, monkeypatch):
    calls = []

    def fake_request(bot_info, api_obj, req_type, op_key, wait=False):
        calls.append(api_obj.metadata.group_openid)
        return {
            'active': True,
            'response': {'member_role': 'admin'},
            'denied': False
        }

    monkeypatch.setattr(common, '_do_qq_group_api_request', fake_request)
    assert common._get_qq_group_passive_limit(bot.hash, 'group', bot) == 50
    assert common._get_qq_group_passive_limit(bot.hash, 'group', bot) == 50
    assert calls == ['group']

    monkeypatch.setattr(
        common, '_do_qq_group_api_request',
        lambda *args, **kwargs: {'active': False, 'response': None, 'denied': True}
    )
    assert common._get_qq_group_passive_limit(bot.hash, 'other-group', bot) == 5
    # 11253 之后也要落缓存，别每条消息都去撞一次接口。
    assert (str(bot.hash), 'other-group') in common.sdkGroupPassiveLimitInfo


def test_event_reply_window_is_sixty_minutes(bot, monkeypatch):
    captured = {}

    def fake_use_eventid(key, max_count, ttl):
        captured['ttl'] = ttl
        captured['max_count'] = max_count
        return 1

    monkeypatch.setattr(common, 'use_eventid', fake_use_eventid)
    event = message_event(bot, 'GROUP_ADD_ROBOT')

    assert SDK.event_action._prepare_qq_passive_message(
        event, SimpleNamespace(data=SimpleNamespace()), 'qq_group', 'group', None, 'event-1'
    ) is None
    assert captured['ttl'] == 3600.0
    assert _policy.sdkMsgidinfoTTL == 3600.0


def test_msgid_cache_survives_more_than_five_minutes(bot):
    # 平台有效期延长到 60 分钟，本地序号窗口如果还停在 300 秒，
    # 会把同一个 msg_id 从 seq=1 重新计数，被平台按重复消息拒掉。
    key = 'bot|qq_group|group|long-lived'
    assert common.get_msgid(key, max_seq=5) == 1
    for item in common.sdkMsgidinfo.values():
        item['created_at'] = time.monotonic() - 601.0
        item['updated_at'] = item['created_at']
    assert common.get_msgid(key, max_seq=5) == 2


def test_member_role_change_updates_passive_limit_immediately(bot, monkeypatch):
    monkeypatch.setattr(common, 'sdkSubSelfOpenInfo', {str(bot.hash): 'bot-self'})
    common.sdkGroupPassiveLimitInfo[(str(bot.hash), 'group')] = {
        'limit': 5, 'member_role': 'member', 'cached_at': time.monotonic()
    }
    promoted = message_event(bot, 'GROUP_MEMBER_ROLE_CHANGE', {
        'group_openid': 'group',
        'member_openid': 'bot-self',
        'op_member_openid': 'owner-1',
        'member_role': 'admin',
        'previous_member_role': 'member',
        'admin_permissions': [{'permission': 'remove_member', 'group_authorized': True}],
    })
    assert promoted.active and promoted.plugin_info['func_type'] == 'group_admin'
    assert promoted.data.action == 'set'
    assert common._get_qq_group_passive_limit(bot.hash, 'group', bot) == 50

    # 其他成员角色变更不影响机器人自身档位。
    other = message_event(bot, 'GROUP_MEMBER_ROLE_CHANGE', {
        'group_openid': 'group',
        'member_openid': 'other-member',
        'op_member_openid': 'owner-1',
        'member_role': 'member',
        'previous_member_role': 'admin',
    })
    assert other.active and other.data.extend['is_self'] is False
    assert common._get_qq_group_passive_limit(bot.hash, 'group', bot) == 50

    # 机器人自身被取消管理员：立刻回落到 5 次。
    demoted = message_event(bot, 'GROUP_MEMBER_ROLE_CHANGE', {
        'group_openid': 'group',
        'member_openid': 'bot-self',
        'op_member_openid': 'owner-1',
        'member_role': 'member',
        'previous_member_role': 'admin',
    })
    assert demoted.active and demoted.data.action == 'unset'
    assert common._get_qq_group_passive_limit(bot.hash, 'group', bot) == 5


def test_passive_limit_hydrates_from_fresh_sqlite_role_without_http(bot, monkeypatch):
    now = int(time.time())
    common._sync_qq_group_bot_state(
        bot.hash, 'group-sqlite', member_role='admin', observed_at=now, update_passive_limit=False
    )
    common.sdkGroupPassiveLimitInfo.clear()
    forbidden = Mock(side_effect=AssertionError('fresh sqlite role must not call bot_state'))
    monkeypatch.setattr(common, '_do_qq_group_api_request', forbidden)
    assert common._get_qq_group_passive_limit(bot.hash, 'group-sqlite', bot) == 50
    forbidden.assert_not_called()

    # 超过 6 小时 TTL 后必须重新请求 bot_state。
    common.sdkGroupPassiveLimitInfo.clear()
    common.qqStore.upsert_group(
        str(bot.hash), 'group-sqlite',
        bot_state_updated_at=now - int(_policy.sdkGroupPassiveLimitTTL) - 10
    )
    calls = []

    def fake_request(bot_info, api_obj, req_type, op_key, wait=False):
        calls.append(op_key)
        return {'active': True, 'response': {'member_role': 'member'}, 'denied': False}

    monkeypatch.setattr(common, '_do_qq_group_api_request', fake_request)
    assert common._get_qq_group_passive_limit(bot.hash, 'group-sqlite', bot) == 5
    assert calls == ['group_bot_state']


def test_group_del_robot_clears_passive_pool_and_limit_cache(bot):
    now = time.monotonic()
    common._qq_passive_pool.add(str(bot.hash), 'qq_group', 'group', 'm-del', 'u1', now + 3600, now)
    common.sdkGroupPassiveLimitInfo[(str(bot.hash), 'group')] = {
        'limit': 50, 'member_role': 'admin', 'cached_at': now
    }
    event = message_event(bot, 'GROUP_DEL_ROBOT', {
        'group_openid': 'group',
        'op_member_openid': 'owner-1',
    })
    assert event.active
    assert common._qq_passive_pool.origin(str(bot.hash), 'm-del', now) is None
    assert (str(bot.hash), 'group') not in common.sdkGroupPassiveLimitInfo
