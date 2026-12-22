'''QQ 群与单聊通过框架和 SDK 发送的离线路由测试。'''

import json
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import OlivOS
from OlivOS.adapter.qqGuild import qqGuildv2Policy as _policy
from OlivOS.adapter.qqGuild import qqGuildv2SDKCommon as common

SDK = OlivOS.qqGuildv2SDK
CHAT_ID = 'target-openid'


@pytest.fixture(params=['group', 'private'], ids=['group', 'c2c'])
def chat(request, monkeypatch):
    send_type = request.param
    direct = send_type == 'private'
    bot = OlivOS.API.bot_info_T(
        id=10001, platform_sdk='qqGuildv2_link', platform_platform='qqGuild', platform_model='public'
    )
    monkeypatch.setattr(common, 'sdkSelfInfo', {bot.hash: {'id': 'bot', 'username': 'bot'}})
    for name in (
        'qqEventDedupeCache', 'sdkUserInfo', 'sdkSubSelfInfo', 'sdkRxMessageInfo', 'sdkMsgidinfo',
        'sdkEventidinfo', '_qq_seq_origins',
    ):
        monkeypatch.setattr(common, name, {})
    monkeypatch.setattr(common, '_qq_passive_pool', common._new_qq_passive_pool(common.sdkMsgidinfoLock))
    monkeypatch.setattr(common, '_qq_pool_permissions', OrderedDict())
    monkeypatch.setattr(common, '_qq_seq_deadlines', [])
    monkeypatch.setattr(common, '_qq_friend_events', OrderedDict())
    monkeypatch.setattr(common, '_qq_pool_permission_floor', 0)
    monkeypatch.setattr(common, '_register_qq_group_bot_for_calibration', Mock())
    monkeypatch.setattr(common, '_get_qq_group_self_open_id', lambda *args: 'bot')
    monkeypatch.setattr(common, 'getTokenNow', lambda _: 'test-token')
    monkeypatch.setattr(common.req, 'request', Mock(side_effect=AssertionError('Unexpected network call')))
    now = int(time.time())

    def receive(message_id, age=0):
        data = {
            'id': message_id,
            'content': 'incoming message',
            'timestamp': datetime.fromtimestamp(now - age, timezone.utc).isoformat(),
            'author': {'user_openid': CHAT_ID} if direct else {'member_openid': 'member-openid'},
        }
        if not direct:
            data['group_openid'] = CHAT_ID
        payload = SDK.PAYLOAD.rxPacket({
            'op': 0, 's': 1, 't': 'C2C_MESSAGE_CREATE' if direct else 'GROUP_MESSAGE_CREATE', 'd': data,
        })
        event = OlivOS.API.Event(SDK.event(payload, bot))
        event.bot_info = bot
        assert event.active
        return event

    chat_type = 'qq_private' if direct else 'qq_group'
    # 先投递当前消息，再投递较早的消息；池必须按到期时间而非到达顺序取用。
    current = receive('current', age=1)
    receive('earlier', age=60)
    return SimpleNamespace(
        event=current, send_type=send_type, direct=direct, receive=receive,
        path=f'/v2/{"users" if direct else "groups"}/{CHAT_ID}/messages',
        set_permission=lambda allowed: common._record_qq_pool_permission(bot.hash, chat_type, CHAT_ID, allowed, now),
    )


def _record_requests(monkeypatch, *responses):
    request = Mock(side_effect=[
        SimpleNamespace(text=json.dumps(body), status_code=status)
        for status, body in (responses or [(200, {'id': 'sent'})])
    ])
    monkeypatch.setattr(common.req, 'request', request)
    return request


def _post_bodies(request, path):
    bodies = []
    for call in request.call_args_list:
        assert call.args[0] == 'POST'
        assert call.args[1].endswith(path)
        bodies.append(json.loads(call.kwargs['data']))
    return bodies


def test_event_send_selects_earliest_pool_id_not_current_id(chat, monkeypatch):
    chat.set_permission(True)
    request = _record_requests(monkeypatch)

    result = chat.event.send(chat.send_type, CHAT_ID, 'hello')

    assert result['active']
    assert _post_bodies(request, chat.path) == [
        {'content': 'hello', 'msg_type': 0, 'msg_id': 'earlier', 'msg_seq': 1},
    ]


@pytest.mark.parametrize('permission', [None, False], ids=['unknown', 'disabled'])
def test_event_send_borrows_pool_id_without_permission(chat, monkeypatch, permission):
    if permission is not None:
        chat.set_permission(permission)
    request = _record_requests(monkeypatch)

    result = chat.event.send(chat.send_type, CHAT_ID, 'hello')

    assert result['active']
    assert _post_bodies(request, chat.path) == [
        {'content': 'hello', 'msg_type': 0, 'msg_id': 'earlier', 'msg_seq': 1},
    ]


def test_event_send_falls_back_to_active_when_pool_is_empty(chat, monkeypatch):
    chat_type = 'qq_private' if chat.direct else 'qq_group'
    common._qq_passive_pool.discard_chat(str(chat.event.bot_info.hash), chat_type, CHAT_ID)
    request = _record_requests(monkeypatch)

    result = chat.event.send(chat.send_type, CHAT_ID, 'hello')

    assert result['active']
    assert _post_bodies(request, chat.path) == [{'content': 'hello', 'msg_type': 0}]


def test_passive_pool_still_delivers_when_active_rate_limit_is_full(chat, monkeypatch):
    chat.set_permission(True)
    scene = 'qq_private' if chat.direct else 'qq_group'
    limiter = common.ProactiveRateLimiter(lambda: 0)
    monkeypatch.setattr(common, '_qq_proactive_rate', limiter)
    for _ in range(10 if chat.direct else 20):
        assert limiter.reserve(chat.event.bot_info.id, scene, CHAT_ID) is None
    request = _record_requests(monkeypatch, (200, {'id': 'passive'}), (400, {'code': 40034031}),
                               (400, {'code': 40034031}))

    assert chat.event.send(chat.send_type, CHAT_ID, 'hello')['active']
    result = chat.event.send(chat.send_type, CHAT_ID, 'hello again')

    assert not result['active'] and result['data']['rate_limited']
    assert [body['msg_id'] for body in _post_bodies(request, chat.path)] == ['earlier', 'earlier', 'current']


def test_event_reply_uses_current_id_before_older_pool_id(chat, monkeypatch):
    chat.set_permission(False)
    request = _record_requests(monkeypatch, (400, {'code': 40034031}), (200, {'id': 'sent'}))

    result = chat.event.reply('hello')

    assert result['active']
    assert [body['msg_id'] for body in _post_bodies(request, chat.path)] == ['current', 'earlier']


def test_force_active_does_not_borrow_pool_or_use_explicit_msg_id(chat, monkeypatch):
    chat.set_permission(True)
    request = _record_requests(monkeypatch)
    message = OlivOS.messageAPI.Message_templet('olivos_string', 'hello')

    result = SDK.event_action.send_qq_msg(
        chat.event, CHAT_ID, message, reply_msg_id='current', flag_direct=chat.direct, force_active=True,
    )

    assert result['active']
    assert _post_bodies(request, chat.path) == [{'content': 'hello', 'msg_type': 0}]


@pytest.mark.parametrize('credential,expected', [
    ({'reply_msg_id': 'current'}, 'msg_id'), ({'event_id': 'clicked'}, 'event_id'),
])
def test_ignore_event_passive_still_honors_explicit_credentials(chat, monkeypatch, credential, expected):
    chat.set_permission(True)
    request = _record_requests(monkeypatch)
    message = OlivOS.messageAPI.Message_templet('olivos_string', 'hello')

    result = SDK.event_action.send_qq_msg(
        chat.event, CHAT_ID, message, flag_direct=chat.direct, ignore_event_passive=True, **credential,
    )

    assert result['active']
    assert [body[expected] for body in _post_bodies(request, chat.path)] == list(credential.values())


@pytest.fixture
def mixed_message(monkeypatch):
    monkeypatch.setattr(SDK.event_action, '_upload_markdown_images', Mock(return_value=(
        {'image_0': '![image](qqbot-media://image/v1/test)'}, [], None,
    )))
    monkeypatch.setattr(SDK.event_action, 'setResourceUploadFast', Mock(return_value='file-info'))
    return OlivOS.messageAPI.Message_templet('olivos_para', [
        OlivOS.messageAPI.PARA.text('first'),
        OlivOS.messageAPI.PARA.image('image.png'),
        OlivOS.messageAPI.PARA.text('second'),
    ])


def test_markdown_fallback_continues_pool_route_across_plain_chunks(chat, monkeypatch, mixed_message):
    chat.set_permission(True)
    request = _record_requests(monkeypatch)
    responses = iter([
        (400, {'code': 40034031}), (400, {'code': 40035001}),
        (200, {'id': 'first'}), (200, {'id': 'second'}),
    ])

    def respond(*args, **kwargs):
        if request.call_count == 2:
            chat.receive('arrived-during-send', age=120)
        status, body = next(responses)
        return SimpleNamespace(text=json.dumps(body), status_code=status)

    request.side_effect = respond
    result = chat.event.send(chat.send_type, CHAT_ID, mixed_message)

    assert result['active']
    assert [(body['msg_type'], body['msg_id'], body['msg_seq']) for body in _post_bodies(request, chat.path)] == [
        (2, 'earlier', 1), (2, 'current', 1), (7, 'current', 2), (0, 'current', 3),
    ]


def test_mixed_markdown_uncertain_response_does_not_send_plain_fallback(chat, monkeypatch, mixed_message):
    chat.set_permission(True)
    request = _record_requests(monkeypatch, (429, {'message': 'too many requests'}))

    result = chat.event.send(chat.send_type, CHAT_ID, mixed_message)

    assert not result['active']
    assert [body['msg_type'] for body in _post_bodies(request, chat.path)] == [2]
    SDK.event_action.setResourceUploadFast.assert_not_called()


def test_two_sends_cannot_take_same_last_passive_slot(chat, monkeypatch):
    chat.set_permission(True)
    chat_type = 'qq_private' if chat.direct else 'qq_group'
    limit = 4 if chat.direct else 5
    for seq in range(1, limit):
        request = SimpleNamespace(data=SimpleNamespace())
        assert SDK.event_action._prepare_qq_passive_message(
            chat.event, request, chat_type, CHAT_ID, 'earlier', None
        ) is None
        assert request.data.msg_seq == seq
    monkeypatch.setattr(common, '_get_qq_group_passive_limit', lambda *args: 5)
    posts = _record_requests(monkeypatch, (200, {'id': 'one'}), (200, {'id': 'two'}))
    with ThreadPoolExecutor(max_workers=2) as workers:
        futures = [workers.submit(chat.event.send, chat.send_type, CHAT_ID, text) for text in ('one', 'two')]
        assert all(future.result(timeout=2)['active'] for future in futures)
    payloads = _post_bodies(posts, chat.path)
    assert sorted((body['msg_id'], body['msg_seq']) for body in payloads) == [('current', 1), ('earlier', limit)]


def test_pool_checks_third_candidate_before_active(chat, monkeypatch):
    chat.set_permission(True)
    chat.receive('latest')
    request = _record_requests(monkeypatch, (400, {'code': 40034031}), (400, {'code': 40034031}),
                               (200, {'id': 'posted'}))
    result = chat.event.send(chat.send_type, CHAT_ID, 'hello')
    assert result['active']
    assert [body['msg_id'] for body in _post_bodies(request, chat.path)] == ['earlier', 'current', 'latest']


def test_evicted_revocation_cannot_be_replaced_by_older_grant(chat, monkeypatch):
    chat_type = 'qq_private' if chat.direct else 'qq_group'
    bot_hash = chat.event.bot_info.hash
    monkeypatch.setattr(_policy, 'sdkMsgidinfoMaxSize', 1)
    common._record_qq_pool_permission(bot_hash, chat_type, CHAT_ID, False, 200)
    common._record_qq_pool_permission(bot_hash, chat_type, 'another', True, 201)
    common._record_qq_pool_permission(bot_hash, chat_type, CHAT_ID, True, 199)
    assert (str(bot_hash), chat_type, CHAT_ID) not in common._qq_pool_permissions


def test_expired_known_msg_releases_last_sequence_slot(chat, monkeypatch):
    chat_type = 'qq_private' if chat.direct else 'qq_group'
    bot_hash = str(chat.event.bot_info.hash)
    now = time.monotonic()
    monkeypatch.setattr(_policy, 'sdkMsgidinfoMaxSize', 1)
    send = chat.event.indeAPI.send_message
    common._qq_passive_pool.add(bot_hash, chat_type, CHAT_ID, 'expiring', CHAT_ID, now + 2, now)
    request = _record_requests(monkeypatch, (200, {'id': 'one'}), (200, {'id': 'two'}))
    assert send(chat_type, CHAT_ID, 'one', reply_msg_id='expiring')['active']
    monkeypatch.setattr(common.time, 'monotonic', lambda: now + 3)
    common.prune_qq_passive_pool()
    assert send(chat_type, CHAT_ID, 'two', reply_msg_id='current')['active']
    assert [(p['msg_id'], p['msg_seq']) for p in _post_bodies(request, chat.path)] == [('expiring', 1), ('current', 1)]


def test_proactive_msg_change_updates_pool_permission_and_hydrates_after_restart(monkeypatch, tmp_path):
    from OlivOS.adapter.qqGuild import qqGuildv2Store as store

    monkeypatch.chdir(tmp_path)
    store.close_db()
    try:
        bot = OlivOS.API.bot_info_T(
            id=10001, platform_sdk='qqGuildv2_link', platform_platform='qqGuild', platform_model='public'
        )
        monkeypatch.setattr(common, 'sdkSelfInfo', {bot.hash: {'id': 'bot', 'username': 'bot'}})
        for name in (
            'qqEventDedupeCache', 'sdkUserInfo', 'sdkSubSelfInfo', 'sdkRxMessageInfo', 'sdkMsgidinfo',
            'sdkEventidinfo', '_qq_seq_origins',
        ):
            monkeypatch.setattr(common, name, {})
        monkeypatch.setattr(common, '_qq_passive_pool', common._new_qq_passive_pool(common.sdkMsgidinfoLock))
        monkeypatch.setattr(common, '_qq_pool_permissions', OrderedDict())
        monkeypatch.setattr(common, '_qq_seq_deadlines', [])
        monkeypatch.setattr(common, '_qq_friend_events', OrderedDict())
        monkeypatch.setattr(common, '_qq_pool_permission_floor', 0)
        monkeypatch.setattr(common, '_register_qq_group_bot_for_calibration', Mock())
        monkeypatch.setattr(common, '_get_qq_group_self_open_id', lambda *args: 'bot')
        monkeypatch.setattr(common, 'getTokenNow', lambda _: 'test-token')
        now = int(time.time())

        def make_event(event_type, data):
            payload = SDK.PAYLOAD.rxPacket({'op': 0, 's': 1, 't': event_type, 'd': data})
            ev = OlivOS.API.Event(SDK.event(payload, bot))
            ev.bot_info = bot
            return ev

        msg_ev = make_event('GROUP_MESSAGE_CREATE', {
            'id': 'pool-msg-1',
            'group_openid': 'g-proactive',
            'content': 'hello',
            'timestamp': datetime.fromtimestamp(now - 5, timezone.utc).isoformat(),
            'author': {'member_openid': 'member-1'},
        })
        assert msg_ev.active

        # 收到开启主动消息事件 -> 内存和 SQLite 同步允许借池。
        on_ev = make_event('GROUP_BOT_PROACTIVE_MSG_CHANGE', {
            'timestamp': now,
            'group_openid': 'g-proactive',
            'bot_openid': 'bot-self-open',
            'op_member_openid': 'owner-1',
            'allow_proactive_msg': True,
            'previous_allow_proactive_msg': False,
        })
        assert on_ev.active and on_ev.plugin_info['func_type'] == 'platform_event'

        # 模拟进程重启后内存权限表为空 -> 从 SQLite 回填状态仍有效，且发送优先借用被动候选池。
        common._qq_pool_permissions.clear()
        common._hydrate_qq_pool_permission(bot.hash, 'qq_group', 'g-proactive')
        assert common._qq_pool_permissions[(str(bot.hash), 'qq_group', 'g-proactive')][1] is True
        request = _record_requests(monkeypatch, (200, {'id': 'sent-1'}))
        assert msg_ev.send('group', 'g-proactive', 'after-restart')['active']
        assert _post_bodies(request, '/v2/groups/g-proactive/messages')[0]['msg_id'] == 'pool-msg-1'

        # 收到关闭主动消息事件 -> 权限状态更新为 False，但池内有候选时仍优先借池。
        off_ev = make_event('GROUP_BOT_PROACTIVE_MSG_CHANGE', {
            'timestamp': now + 1,
            'group_openid': 'g-proactive',
            'bot_openid': 'bot-self-open',
            'op_member_openid': 'owner-1',
            'allow_proactive_msg': False,
            'previous_allow_proactive_msg': True,
        })
        assert off_ev.active
        assert common._qq_pool_permissions[(str(bot.hash), 'qq_group', 'g-proactive')][1] is False
        assert store.get_group(bot.hash, 'g-proactive')['allow_proactive_msg'] == 0
        request = _record_requests(monkeypatch, (200, {'id': 'sent-2'}))
        assert msg_ev.send('group', 'g-proactive', 'after-close')['active']
        assert _post_bodies(request, '/v2/groups/g-proactive/messages')[0]['msg_id'] == 'pool-msg-1'
    finally:
        store.close_db()


def test_delayed_group_message_after_bot_removal_does_not_repopulate_pool(monkeypatch):
    bot = OlivOS.API.bot_info_T(
        id=10001, platform_sdk='qqGuildv2_link', platform_platform='qqGuild', platform_model='public'
    )
    monkeypatch.setattr(common, 'sdkSelfInfo', {bot.hash: {'id': 'bot', 'username': 'bot'}})
    for name in (
        'qqEventDedupeCache', 'sdkUserInfo', 'sdkSubSelfInfo', 'sdkRxMessageInfo', 'sdkMsgidinfo',
        'sdkEventidinfo', '_qq_seq_origins',
    ):
        monkeypatch.setattr(common, name, {})
    monkeypatch.setattr(common, '_qq_passive_pool', common._new_qq_passive_pool(common.sdkMsgidinfoLock))
    monkeypatch.setattr(common, '_qq_pool_permissions', OrderedDict())
    monkeypatch.setattr(common, '_qq_seq_deadlines', [])
    monkeypatch.setattr(common, '_qq_friend_events', OrderedDict())
    monkeypatch.setattr(common, '_qq_pool_permission_floor', 0)
    monkeypatch.setattr(common, 'sdkQQGroupRemovedAt', OrderedDict())
    monkeypatch.setattr(common, 'sdkQQGroupRemovalGeneration', OrderedDict())
    monkeypatch.setattr(common, '_register_qq_group_bot_for_calibration', Mock())
    monkeypatch.setattr(common, '_get_qq_group_self_open_id', lambda *args: 'bot')
    monkeypatch.setattr(common, 'getTokenNow', lambda _: 'test-token')
    monkeypatch.setattr(common.qqStore, 'touch_group', Mock())
    now = int(time.time())

    def make_event(event_type, data):
        payload = SDK.PAYLOAD.rxPacket({'op': 0, 's': 1, 't': event_type, 'd': data})
        ev = OlivOS.API.Event(SDK.event(payload, bot))
        ev.bot_info = bot
        return ev

    del_ev = make_event('GROUP_DEL_ROBOT', {
        'timestamp': now,
        'group_openid': 'g-removed',
        'op_member_openid': 'owner-1',
    })
    assert del_ev.active

    # 退群前产生、退群后才延迟到达的群消息不得重新填回被动候选池。
    delayed_ev = make_event('GROUP_MESSAGE_CREATE', {
        'id': 'delayed-msg',
        'group_openid': 'g-removed',
        'content': 'stale message',
        'timestamp': datetime.fromtimestamp(now - 5, timezone.utc).isoformat(),
        'author': {'member_openid': 'member-1'},
    })
    assert delayed_ev.active
    assert common._qq_passive_pool.candidates(str(bot.hash), 'qq_group', 'g-removed', time.monotonic()) == ()
    request = _record_requests(monkeypatch, (200, {'id': 'sent-active'}))
    assert delayed_ev.send('group', 'g-removed', 'after-del')['active']
    assert 'msg_id' not in _post_bodies(request, '/v2/groups/g-removed/messages')[0]

    # 重新进群后，新群消息恢复入池并可被 send 借用。
    add_ev = make_event('GROUP_ADD_ROBOT', {
        'timestamp': now + 10,
        'group_openid': 'g-removed',
        'op_member_openid': 'owner-1',
    })
    assert add_ev.active
    rejoined_ev = make_event('GROUP_MESSAGE_CREATE', {
        'id': 'rejoined-msg',
        'group_openid': 'g-removed',
        'content': 'fresh message',
        'timestamp': datetime.fromtimestamp(now + 15, timezone.utc).isoformat(),
        'author': {'member_openid': 'member-1'},
    })
    assert rejoined_ev.active
    request = _record_requests(monkeypatch, (200, {'id': 'sent-passive'}))
    assert rejoined_ev.send('group', 'g-removed', 'after-rejoin')['active']
    assert _post_bodies(request, '/v2/groups/g-removed/messages')[0]['msg_id'] == 'rejoined-msg'
