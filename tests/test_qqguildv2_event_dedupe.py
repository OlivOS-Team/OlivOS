# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   tests/test_qqguildv2_event_dedupe.py
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   QQGuildv2 入站事件多键去重与 Webhook 入口去重测试
'''

import json
import queue
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import OlivOS
from OlivOS.adapter.qqGuild import qqGuildv2Policy as _policy
from OlivOS.adapter.qqGuild import qqGuildv2SDKCommon as common
from OlivOS.adapter.qqGuild import qqGuildv2WebhookServerAPI as webhook_api

SDK = OlivOS.qqGuildv2SDK


@pytest.fixture
def bot(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    bot_info = OlivOS.API.bot_info_T(
        id=10001,
        platform_sdk='qqGuildv2_link',
        platform_platform='qqGuild',
        platform_model='public'
    )
    monkeypatch.setattr(common, 'sdkSelfInfo', {bot_info.hash: {'id': 'bot', 'username': 'bot'}})
    for name in [
        'qqEventDedupeCache', 'sdkUserInfo', 'sdkSubSelfInfo',
        'sdkRxMessageInfo', 'sdkForwardMessageInfo', 'sdkMsgIdxInfo'
    ]:
        monkeypatch.setattr(common, name, {})
    monkeypatch.setattr(common, '_qq_passive_pool', common._new_qq_passive_pool(common.sdkMsgidinfoLock))
    monkeypatch.setattr(common, '_qq_seq_origins', {})
    monkeypatch.setattr(common, '_get_qq_group_self_open_id', lambda *args: 'bot')
    monkeypatch.setattr(common.req, 'request', Mock(side_effect=AssertionError('Unexpected network call')))
    return bot_info


def make_group_message_event(bot_info, event_type='GROUP_MESSAGE_CREATE', payload_id=None,
                             msg_id='ROBOT1.0_msg_1', msg_idx='REFIDX_idx_1', content='.rd+335',
                             timestamp=None):
    data = {
        'id': msg_id,
        'group_openid': 'GROUP_OPENID_1',
        'author': {'member_openid': 'MEMBER_1', 'username': 'tester'},
        'content': content,
        'timestamp': timestamp if timestamp is not None else int(time.time()),
    }
    if msg_idx is not None:
        data['message_scene'] = {'source': 'default', 'ext': ['msg_idx=%s' % msg_idx]}
    raw_payload = {'op': 0, 's': 1, 't': event_type, 'd': data}
    if payload_id is not None:
        raw_payload['id'] = payload_id
    payload = SDK.PAYLOAD.rxPacket(raw_payload)
    event = OlivOS.API.Event(SDK.event(payload, bot_info))
    event.bot_info = bot_info
    return event


def test_group_message_dedupes_by_outer_payload_id_when_inner_ids_change(bot):
    first = make_group_message_event(
        bot,
        payload_id='GROUP_MESSAGE_CREATE:evt-1',
        msg_id='ROBOT1.0_first',
        msg_idx='REFIDX_first',
    )
    second = make_group_message_event(
        bot,
        payload_id='GROUP_MESSAGE_CREATE:evt-1',
        msg_id='ROBOT1.0_second',
        msg_idx='REFIDX_second',
    )
    # 别名联动：第二次重复推送里的新 msg_id 也被记入缓存，避免无外层 id 的第三次重放漏网。
    third = make_group_message_event(
        bot,
        payload_id=None,
        msg_id='ROBOT1.0_second',
        msg_idx='REFIDX_third',
    )

    assert first.active is True
    assert second.active is False
    assert third.active is False


def test_group_message_dedupes_by_msg_idx_independently_of_message_id(bot):
    first = make_group_message_event(bot, msg_id='ROBOT1.0_a', msg_idx='REFIDX_shared')
    second = make_group_message_event(bot, msg_id='ROBOT1.0_b', msg_idx='REFIDX_shared')

    assert first.active is True
    assert second.active is False


def test_group_message_dedupes_across_group_all_and_group_at_events(bot):
    first = make_group_message_event(
        bot,
        event_type='GROUP_MESSAGE_CREATE',
        payload_id='EVT_ALL_1',
        msg_id='ROBOT1.0_same',
        msg_idx='REFIDX_1',
    )
    second = make_group_message_event(
        bot,
        event_type='GROUP_AT_MESSAGE_CREATE',
        payload_id='EVT_AT_1',
        msg_id='ROBOT1.0_same',
        msg_idx='REFIDX_2',
    )
    third = make_group_message_event(
        bot,
        event_type='GROUP_AT_MESSAGE_CREATE',
        payload_id='EVT_AT_2',
        msg_id='ROBOT1.0_other',
        msg_idx='REFIDX_1',
    )

    assert first.active is True
    assert second.active is False
    assert third.active is False


def test_distinct_same_second_identical_text_messages_are_not_deduped(bot):
    ts = int(time.time())
    first = make_group_message_event(
        bot,
        payload_id='EVT_CK_1',
        msg_id='ROBOT1.0_ck_1',
        msg_idx='REFIDX_ck_1',
        content='/ck',
        timestamp=ts,
    )
    second = make_group_message_event(
        bot,
        payload_id='EVT_CK_2',
        msg_id='ROBOT1.0_ck_2',
        msg_idx='REFIDX_ck_2',
        content='/ck',
        timestamp=ts,
    )

    assert first.active is True
    assert second.active is True


def test_non_message_event_dedupes_by_outer_payload_id(bot):
    def join_event(payload_id):
        payload = SDK.PAYLOAD.rxPacket({
            'op': 0,
            's': 2,
            'id': payload_id,
            't': 'GROUP_ADD_ROBOT',
            'd': {'group_openid': 'GROUP_1', 'op_member_openid': 'OP_1', 'timestamp': int(time.time())},
        })
        return OlivOS.API.Event(SDK.event(payload, bot))

    assert join_event('GROUP_ADD_ROBOT:join-1').active is True
    assert join_event('GROUP_ADD_ROBOT:join-1').active is False
    assert join_event('GROUP_ADD_ROBOT:join-2').active is True


def test_dedupe_supports_legacy_tuple_ttl_expiry_and_eviction(monkeypatch):
    monkeypatch.setattr(common, 'qqEventDedupeCache', {})
    monkeypatch.setattr(_policy, 'qqEventDedupeTTL', 10.0)
    monkeypatch.setattr(_policy, 'qqEventDedupeMaxSize', 2)

    legacy_key = ('bot-1', 'GROUP_MESSAGE_CREATE', 'msg-1', '')
    assert common._is_qq_event_duplicate(legacy_key, now=100.0) is False
    assert common._is_qq_event_duplicate(legacy_key, now=105.0) is True
    assert common._is_qq_event_duplicate(legacy_key, now=110.1) is False

    assert common._is_qq_event_duplicate([('bot-1', 'payload_id', 'p1')], now=200.0) is False
    assert common._is_qq_event_duplicate([('bot-1', 'payload_id', 'p2')], now=201.0) is False
    assert common._is_qq_event_duplicate([('bot-1', 'payload_id', 'p3')], now=202.0) is False
    assert len(common.qqEventDedupeCache) == 2
    assert ('bot-1', 'payload_id', 'p1') not in common.qqEventDedupeCache


def test_webhook_entrypoint_dedupes_retry_before_dispatch(monkeypatch):
    tx_queue = queue.Queue()
    bot_info = OlivOS.API.bot_info_T(
        id=10001,
        platform_sdk='qqGuildv2_link',
        platform_platform='qqGuild',
        platform_model='public'
    )
    bot_info.post_info = SimpleNamespace(access_token='secret-fixture', model='webhook')
    server = webhook_api.server(
        Proc_name='dedupe-probe',
        Flask_namespace='dedupe_probe',
        Flask_server_methods=['POST'],
        Flask_host='127.0.0.1',
        Flask_port=0,
        bot_info_dict={bot_info.hash: bot_info},
        tx_queue=tx_queue,
    )
    server.log = Mock()
    server.app()
    server.set_config()
    monkeypatch.setattr(SDK, 'verify_qqGuildv2_webhook_signature', lambda *args: True)

    spawned = []
    real_thread = threading.Thread

    def tracked_thread(*args, **kwargs):
        thread = real_thread(*args, **kwargs)
        spawned.append(thread)
        return thread

    monkeypatch.setattr(webhook_api.threading, 'Thread', tracked_thread)
    client = server.Proc_config['Flask_app'].test_client()

    def post_event(payload_id, msg_id, msg_idx):
        body = {
            'op': 0,
            's': 1,
            'id': payload_id,
            't': 'GROUP_MESSAGE_CREATE',
            'd': {
                'id': msg_id,
                'group_openid': 'GROUP_1',
                'author': {'member_openid': 'USER_1'},
                'content': '.rd+335',
                'timestamp': int(time.time()),
                'message_scene': {'source': 'default', 'ext': ['msg_idx=%s' % msg_idx]},
            },
        }
        return client.post(
            '/OlivOSQQGuildv2Webhook/10001',
            data=json.dumps(body),
            content_type='application/json',
            headers={'X-Signature-Ed25519': '00', 'X-Signature-Timestamp': '1'},
        )

    resp1 = post_event('EVT-WH-1', 'ROBOT1.0_wh_1', 'REFIDX_wh_1')
    resp2 = post_event('EVT-WH-1', 'ROBOT1.0_wh_2', 'REFIDX_wh_2')
    resp3 = post_event('EVT-WH-2', 'ROBOT1.0_wh_3', 'REFIDX_wh_3')

    for thread in spawned:
        thread.join(timeout=3)

    assert resp1.status_code == 200 and json.loads(resp1.data)['op'] == 12
    assert resp2.status_code == 200 and json.loads(resp2.data)['op'] == 12
    assert resp3.status_code == 200 and json.loads(resp3.data)['op'] == 12
    assert len(spawned) == 2
    dispatched = []
    while not tx_queue.empty():
        dispatched.append(tx_queue.get_nowait())
    assert len(dispatched) == 2
    assert [pkt.sdk_event.payload.data.id for pkt in dispatched] == ['EVT-WH-1', 'EVT-WH-2']


def test_webhook_entrypoint_does_not_swallow_malformed_payload(monkeypatch):
    bot_info = OlivOS.API.bot_info_T(
        id=10001,
        platform_sdk='qqGuildv2_link',
        platform_platform='qqGuild',
        platform_model='public'
    )
    bot_info.post_info = SimpleNamespace(access_token='secret-fixture', model='webhook')
    server = webhook_api.server(
        Proc_name='dedupe-malformed-probe',
        Flask_namespace='dedupe_malformed_probe',
        Flask_server_methods=['POST'],
        Flask_host='127.0.0.1',
        Flask_port=0,
        bot_info_dict={bot_info.hash: bot_info},
        tx_queue=queue.Queue(),
    )
    server.log = Mock()
    server.app()
    server.set_config()
    monkeypatch.setattr(SDK, 'verify_qqGuildv2_webhook_signature', lambda *args: True)

    dispatched_calls = []
    monkeypatch.setattr(
        server,
        '_handle_dispatch',
        lambda payload_obj, bot_obj: dispatched_calls.append(payload_obj)
    )
    client = server.Proc_config['Flask_app'].test_client()

    # id 非字符串属于畸形网关负载，不能被去重缓存静默吞掉，应继续交由 _handle_dispatch 记错误日志。
    bad_body = {'op': 0, 'id': 12345, 't': 'GROUP_MESSAGE_CREATE', 'd': {'id': 'M1'}}
    resp = client.post(
        '/OlivOSQQGuildv2Webhook/10001',
        data=json.dumps(bad_body),
        content_type='application/json',
        headers={'X-Signature-Ed25519': '00', 'X-Signature-Timestamp': '1'},
    )
    assert resp.status_code == 200
    deadline = time.monotonic() + 2.0
    while len(dispatched_calls) == 0 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(dispatched_calls) == 1
    assert server._event_dedupe_cache == {}
