# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   tests/test_qqguildv2_group_20261211.py
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   QQ Bot 2026-12-11 群公告/群信息/状态权限事件与全量事件外推离线测试
'''

import json
import queue
import threading
import time
from collections import OrderedDict
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import OlivOS
from OlivOS.adapter.qqGuild import qqGuildv2Policy as _policy
from OlivOS.adapter.qqGuild import qqGuildv2SDK as SDK
from OlivOS.adapter.qqGuild import qqGuildv2SDKCommon as common
from OlivOS.adapter.qqGuild import qqGuildv2Store as store


@pytest.fixture
def qq_env(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    store.close_db()
    bot = OlivOS.API.bot_info_T(
        id=10001,
        platform_sdk='qqGuildv2_link',
        platform_platform='qqGuild',
        platform_model='public',
    )
    proc = SimpleNamespace(Proc_data={})
    monkeypatch.setattr(OlivOS.pluginAPI, 'gProc', proc)
    monkeypatch.setattr(common, 'sdkSelfInfo', {bot.hash: {'id': '10001', 'username': 'bot'}})
    for name in (
        'qqEventDedupeCache', 'sdkUserInfo', 'sdkSubSelfInfo', 'sdkSubSelfOpenInfo',
        'sdkSubSelfOpenInfoRetryAt', 'sdkSubSelfOpenInfoRequestHistory',
        'sdkRxMessageInfo', 'sdkForwardMessageInfo', 'sdkMsgIdxInfo',
        'sdkMsgidinfo', 'sdkEventidinfo', 'sdkGroupPassiveLimitInfo',
        'sdkUnhandledEventInfo', 'sdkQQGroupApiRateInfo', 'sdkQQGroupApiBackoff',
        'sdkQQGroupSuspectState', 'sdkQQGroupSuspectGeneration',
        'sdkQQGroupSuspectPending', '_qq_seq_origins',
    ):
        monkeypatch.setattr(common, name, {})
    for name in ('sdkQQGroupApiDenied', 'sdkSubSelfOpenInfoDisabled', 'sdkQQGroupSuspectVerifying'):
        monkeypatch.setattr(common, name, set())
    monkeypatch.setattr(common, 'sdkQQGroupSuspectDue', [])
    monkeypatch.setattr(common, '_qq_passive_pool', common._new_qq_passive_pool(common.sdkMsgidinfoLock))
    monkeypatch.setattr(common, '_qq_pool_permissions', OrderedDict())
    monkeypatch.setattr(common, '_qq_friend_events', OrderedDict())
    monkeypatch.setattr(common, 'sdkQQGroupRemovalGeneration', OrderedDict())
    monkeypatch.setattr(common, 'sdkQQGroupRemovedAt', OrderedDict())
    monkeypatch.setattr(common, 'sdkQQMemberEventOrder', OrderedDict())
    monkeypatch.setattr(common, '_qq_seq_deadlines', [])
    monkeypatch.setattr(common, '_qq_pool_permission_floor', 0)
    monkeypatch.setattr(common, '_register_qq_group_bot_for_calibration', Mock())
    monkeypatch.setattr(common, '_enqueue_qq_group_tier1', Mock())
    monkeypatch.setattr(common, 'getTokenNow', lambda _: 'test-token')
    monkeypatch.setattr(common.req, 'request', Mock(side_effect=AssertionError('Unexpected network call')))

    def fake_event():
        ev = OlivOS.API.Event(OlivOS.contentAPI.fake_sdk_event(bot))
        ev.bot_info = bot
        return ev

    def dispatch_event(event_type, data, payload_id='evt-1'):
        payload = SDK.PAYLOAD.rxPacket({
            'op': 0,
            's': 1,
            'id': payload_id,
            't': event_type,
            'd': data,
        })
        ev = OlivOS.API.Event(SDK.event(payload, bot))
        ev.bot_info = bot
        return ev

    yield SimpleNamespace(
        bot=bot,
        proc=proc,
        tmp_path=tmp_path,
        fake_event=fake_event,
        dispatch_event=dispatch_event,
    )
    store.close_db()


def _mock_http(monkeypatch, responses):
    calls = []
    it = iter(responses)

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        status, body = next(it)
        return SimpleNamespace(status_code=status, text=json.dumps(body))

    monkeypatch.setattr(common.req, 'request', request)
    return calls


def test_group_info_api_syncs_store_owner_and_30qps_rate_limit(qq_env, monkeypatch):
    '''获取群基本信息应走 30 QPS 限频，并同步群资料与群主身份到 SQLite（不覆盖既有昵称）。'''

    common._register_qq_user_info(
        qq_env.bot.hash,
        {'member_openid': 'owner-1', 'username': '群主本尊'},
        chat_type='qq_group',
        chat_id='g-info',
    )
    calls = _mock_http(monkeypatch, [(200, {
        'group_openid': 'g-info',
        'group_name': '读书分享会',
        'group_finger_memo': '每周共读一本好书',
        'group_class_text': '文化',
        'group_tags': ['阅读', '文学'],
        'group_member_num': 256,
        'union_group_openid': 'ug-info',
        'owner_openid': 'owner-1',
        'owner_union_openid': 'uo-1',
    })])
    ev = qq_env.fake_event()
    res = ev.indeAPI.get_qq_group_info('g-info')
    assert res['active'] is True
    assert calls[0][0] == 'GET'
    assert calls[0][1].endswith('/v2/groups/g-info/info')

    row = store.get_group(qq_env.bot.hash, 'g-info')
    assert row['group_name'] == '读书分享会'
    assert row['group_member_num'] == 256
    assert row['owner_openid'] == 'owner-1'
    assert row['owner_union_openid'] == 'uo-1'
    assert row['union_group_openid'] == 'ug-info'

    member_row = store.get_member(qq_env.bot.hash, 'g-info', 'owner-1')
    assert member_row['member_role'] == 'owner'
    assert member_row['union_openid'] == 'uo-1'
    assert member_row['username'] == '群主本尊'

    # 清空内存用户缓存后，get_group_member_info 仍能从 SQLite 回填群主 role 与 union_openid。
    common.sdkUserInfo.clear()
    member_res = SDK.event_action.get_group_member_info(ev, 'g-info', 'owner-1')
    assert member_res['active'] is True
    assert member_res['data']['role'] == 'owner'
    assert member_res['data']['union_openid'] == 'uo-1'

    # 验证 group_info 使用 1 秒 30 次窗口（30 QPS）。
    assert _policy.qqGroupApiRateWindowMap['group_info'] == 1.0
    assert _policy.qqGroupApiRateLimitMap['group_info'] == 30
    now_mono = [1000.0]
    monkeypatch.setattr(common.time, 'monotonic', lambda: now_mono[0])
    common.sdkQQGroupApiRateInfo.clear()
    for _ in range(30):
        assert common._acquire_qq_group_api_rate(qq_env.bot.hash, 'group_info') is True
    assert common._acquire_qq_group_api_rate(qq_env.bot.hash, 'group_info') is False
    now_mono[0] += 1.01
    assert common._acquire_qq_group_api_rate(qq_env.bot.hash, 'group_info') is True


def test_get_group_info_standard_uses_cache_and_respects_no_cache(qq_env, monkeypatch):
    '''统一层 get_group_info 在 5 分钟缓存期内复用 SQLite，no_cache=True 或过期后重新请求。'''

    calls = _mock_http(monkeypatch, [
        (200, {
            'group_openid': 'g-cache',
            'group_name': '旧群名',
            'group_finger_memo': '旧简介',
            'group_tags': ['标签1'],
            'group_member_num': 10,
            'owner_openid': 'owner-a',
        }),
        (200, {
            'group_openid': 'g-cache',
            'group_name': '新群名',
            'group_finger_memo': '新简介',
            'group_tags': ['标签2'],
            'group_member_num': 12,
            'owner_openid': 'owner-b',
        }),
    ])
    ev = qq_env.fake_event()
    first = ev.get_group_info('g-cache')
    assert first['active'] is True
    assert first['data']['name'] == '旧群名'
    assert first['data']['member_count'] == 10
    assert first['extra']['source'] == 'api'
    assert len(calls) == 1

    cached = ev.get_group_info('g-cache')
    assert cached['active'] is True
    assert cached['data']['name'] == '旧群名'
    assert cached['data']['extra']['owner_openid'] == 'owner-a'
    assert cached['data']['extra']['group_tags'] == ['标签1']
    assert cached['extra']['source'] == 'cache'
    assert len(calls) == 1

    refreshed = ev.get_group_info('g-cache', no_cache=True)
    assert refreshed['active'] is True
    assert refreshed['data']['name'] == '新群名'
    assert refreshed['data']['member_count'] == 12
    assert refreshed['extra']['source'] == 'api'
    assert len(calls) == 2


def test_get_group_notice_paginates_all_pages_and_maps_announcements(qq_env, monkeypatch):
    '''统一层 get_group_notice 应全量翻页获取公告与入群须知，并顺带缓存发布人昵称。'''

    calls = _mock_http(monkeypatch, [
        (200, {
            'announces': [
                {
                    'content': '入群须知测试',
                    'publish_time': '2026-12-03T16:20:34+08:00',
                    'pinned': False,
                    'publisher_openid': 'pub-1',
                    'publisher_name': '管理甲',
                    'read_count': 0,
                    'images': [],
                    'type': 'instruction',
                },
                {
                    'content': '置顶公告',
                    'publish_time': '2026-12-03T16:31:08+08:00',
                    'pinned': True,
                    'publisher_openid': 'pub-2',
                    'publisher_name': '管理乙',
                    'read_count': 5,
                    'images': ['https://example.invalid/a.png'],
                    'type': 'announcement',
                },
            ],
            'next_cursor': 'cursor-page-2',
        }),
        (200, {
            'announces': [
                {
                    'content': '历史公告',
                    'publish_time': '2026-12-01T10:00:00+08:00',
                    'pinned': False,
                    'publisher_openid': 'pub-3',
                    'publisher_name': '群主丙',
                    'read_count': 12,
                    'images': [],
                    'type': 'announcement',
                },
            ],
            'next_cursor': '',
        }),
    ])
    ev = qq_env.fake_event()
    res = ev.get_group_notice('g-notice')
    assert res['active'] is True
    assert res['extra'] == {'pages': 2, 'truncated': False, 'next_cursor': ''}
    assert len(res['data']) == 3
    assert [item['message']['text'] for item in res['data']] == ['入群须知测试', '置顶公告', '历史公告']
    assert res['data'][0]['extra']['type'] == 'instruction'
    assert res['data'][0]['notice_id'] is None
    assert res['data'][1]['message']['image'] == ['https://example.invalid/a.png']
    assert res['data'][1]['extra']['pinned'] is True
    assert res['data'][1]['extra']['read_count'] == 5
    assert res['data'][1]['sender_id'] == 'pub-2'
    assert res['data'][1]['publish_time'] > 0
    assert 'cursor=cursor-page-2' in calls[1][1]
    assert 'limit=50' in calls[0][1]
    assert common._get_qq_user_name_from_cache(qq_env.bot.hash, 'pub-1') == '管理甲'
    assert common._get_qq_user_name_from_cache(qq_env.bot.hash, 'pub-3') == '群主丙'


def test_get_group_notice_stops_on_repeated_cursor_and_marks_truncated(qq_env, monkeypatch):
    '''服务端异常返回重复 next_cursor 时全量翻页必须立即终止，防止死循环。'''

    calls = _mock_http(monkeypatch, [
        (200, {'announces': [{'content': '第一页', 'type': 'announcement'}], 'next_cursor': 'loop-cursor'}),
        (200, {'announces': [{'content': '第二页', 'type': 'announcement'}], 'next_cursor': 'loop-cursor'}),
    ])
    res = qq_env.fake_event().get_group_notice('g-loop')
    assert res['active'] is True
    assert res['extra']['truncated'] is True
    assert res['extra']['pages'] == 2
    assert len(calls) == 2


@pytest.mark.parametrize('limit_in,expected_limit', [
    (0, 'limit=1'),
    (100, 'limit=50'),
    ('invalid', 'limit=10'),
    (25, 'limit=25'),
])
def test_get_qq_group_announces_single_page_passes_cursor_and_clamps_limit(
    qq_env, monkeypatch, limit_in, expected_limit
):
    '''indeAPI 单页群公告接口应透传 cursor 并把 limit 夹紧在平台 [1, 50] 范围内。'''

    calls = _mock_http(monkeypatch, [(200, {'announces': [], 'next_cursor': ''})])
    res = qq_env.fake_event().indeAPI.get_qq_group_announces('g-page', cursor='c1', limit=limit_in)
    assert res['active'] is True
    assert 'cursor=c1' in calls[0][1]
    assert expected_limit in calls[0][1]


def test_bot_state_syncs_admin_permissions_and_cache_helpers(qq_env, monkeypatch):
    '''bot_state 响应中的 admin_permissions 应落库并供只读缓存助手查询。'''

    _mock_http(monkeypatch, [(200, {
        'member_openid': 'bot-open-1',
        'joined_at': '2025-06-15T14:30:00+08:00',
        'allow_proactive_msg': True,
        'recv_msg_setting': 'only_mention',
        'member_role': 'admin',
        'admin_permissions': [
            {'permission': 'remove_member', 'group_authorized': True},
            {'permission': 'recall_others_message', 'group_authorized': True},
            {'permission': 'at_all_members', 'group_authorized': False},
        ],
    })])
    ev = qq_env.fake_event()
    assert ev.indeAPI.get_qq_group_bot_state_cache('g-state')['active'] is False
    assert ev.indeAPI.has_qq_group_admin_permission('g-state', 'remove_member') is None

    res = ev.indeAPI.get_qq_group_bot_state('g-state')
    assert res['active'] is True

    cached = ev.indeAPI.get_qq_group_bot_state_cache('g-state')
    assert cached['active'] is True
    assert cached['data']['member_role'] == 'admin'
    assert cached['data']['allow_proactive_msg'] is True
    assert cached['data']['recv_msg_setting'] == 'only_mention'
    assert cached['data']['admin_permissions'] == {
        'remove_member': True,
        'recall_others_message': True,
        'at_all_members': False,
    }
    assert ev.indeAPI.has_qq_group_admin_permission('g-state', 'remove_member') is True
    assert ev.indeAPI.has_qq_group_admin_permission('g-state', 'at_all_members') is False
    assert ev.indeAPI.has_qq_group_admin_permission('g-state', 'unknown_perm') is None


@pytest.mark.parametrize('error_code,expected_reason,updates_cache', [
    (40103011, 'bot_not_admin', False),
    (40103012, 'remove_member_not_authorized', True),
])
def test_batch_remove_members_annotates_permission_error_and_updates_cache(
    qq_env, monkeypatch, error_code, expected_reason, updates_cache
):
    '''批量踢人返回 40103011/40103012 时应标注权限原因，40103012 同步更新本地授权缓存。'''

    common._sync_qq_group_bot_state(
        qq_env.bot.hash,
        'g-kick',
        member_role='admin',
        admin_permissions={'remove_member': True, 'at_all_members': True},
    )
    _mock_http(monkeypatch, [(403, {'code': error_code, 'err_code': error_code, 'message': 'no auth'})])
    ev = qq_env.fake_event()
    res = SDK.event_action.set_qq_group_batch_remove_members(ev, 'g-kick', ['u1'])
    assert res['active'] is False
    assert res['data']['permission_denied_reason'] == expected_reason
    expected_perm = False if updates_cache else True
    assert ev.indeAPI.has_qq_group_admin_permission('g-kick', 'remove_member') is expected_perm
    assert ev.indeAPI.has_qq_group_admin_permission('g-kick', 'at_all_members') is True


@pytest.mark.parametrize('event_type,extra_fields', [
    ('GROUP_BOT_PROACTIVE_MSG_CHANGE', {'allow_proactive_msg': False, 'previous_allow_proactive_msg': True}),
    ('GROUP_BOT_RECV_SCOPE_CHANGE', {'recv_msg_setting': 'all', 'previous_recv_msg_setting': 'only_mention'}),
    ('GROUP_BOT_PERMISSION_CHANGE', {'changes': [{'permission': 'recall_others_message', 'enabled': True}]}),
])
def test_group_bot_events_populate_self_openid_without_bot_state_probe(qq_env, monkeypatch, event_type, extra_fields):
    '''3 类机器人状态事件自带 bot_openid，应零 HTTP 写入自身 openid 且不触发 bot_state 探测。'''

    probe = Mock(side_effect=AssertionError('must not probe bot_state when bot_openid is provided'))
    monkeypatch.setattr(common, '_get_qq_group_self_open_id', probe)
    data = {
        'timestamp': int(time.time()),
        'group_openid': 'g-self',
        'bot_openid': 'bot-openid-direct',
        'op_member_openid': 'owner-1',
        **extra_fields,
    }
    ev = qq_env.dispatch_event(event_type, data, payload_id='evt-' + event_type)
    assert ev.active is True
    assert ev.plugin_info['func_type'] == 'platform_event'
    assert ev.data.event_type == event_type
    assert ev.data.group_id == 'g-self'
    assert ev.data.user_id == 'bot-openid-direct'
    assert ev.data.operator_id == 'owner-1'
    probe.assert_not_called()
    assert common.sdkSubSelfOpenInfo[str(qq_env.bot.hash)] == 'bot-openid-direct'
    assert qq_env.proc.Proc_data['qqGuildv2_self_openid'][str(qq_env.bot.hash)] == 'bot-openid-direct'
    saved = json.loads((qq_env.tmp_path / 'data' / 'qqGuildv2' / 'bot_self.json').read_text(encoding='utf-8'))
    assert saved[str(qq_env.bot.hash)]['openid'] == 'bot-openid-direct'


def test_recv_scope_and_permission_change_sync_store_incrementally(qq_env):
    '''接收范围变更不污染角色新鲜度，权限变更按增量合并而不清空其它权限项。'''

    now = int(time.time())
    old_role_ts = now - 3600
    common._sync_qq_group_bot_state(
        qq_env.bot.hash,
        'g-sync',
        member_role='admin',
        recv_msg_setting='only_mention',
        admin_permissions={'remove_member': True, 'recall_others_message': False, 'at_all_members': False},
        observed_at=old_role_ts,
    )
    scope_ev = qq_env.dispatch_event('GROUP_BOT_RECV_SCOPE_CHANGE', {
        'timestamp': now,
        'group_openid': 'g-sync',
        'bot_openid': 'bot-open',
        'op_member_openid': 'owner-1',
        'recv_msg_setting': 'all',
        'previous_recv_msg_setting': 'only_mention',
    }, payload_id='evt-scope')
    assert scope_ev.active and scope_ev.data.extend['recv_msg_setting'] == 'all'

    perm_ev = qq_env.dispatch_event('GROUP_BOT_PERMISSION_CHANGE', {
        'timestamp': now + 1,
        'group_openid': 'g-sync',
        'bot_openid': 'bot-open',
        'op_member_openid': 'owner-1',
        'changes': [{'permission': 'recall_others_message', 'enabled': True}],
    }, payload_id='evt-perm')
    assert perm_ev.active and perm_ev.data.extend['admin_permissions_delta'] == {'recall_others_message': True}

    ev = qq_env.fake_event()
    cached = ev.indeAPI.get_qq_group_bot_state_cache('g-sync')['data']
    assert cached['recv_msg_setting'] == 'all'
    assert cached['bot_state_updated_at'] == old_role_ts
    assert cached['admin_permissions'] == {
        'remove_member': True,
        'recall_others_message': True,
        'at_all_members': False,
    }


def test_role_change_preserves_permissions_on_empty_snapshot_and_clears_on_demote(qq_env, monkeypatch):
    '''设为管理员时若平台快照查询失败返回空列表不应冲毁旧权限；取消管理员时清空权限。'''

    monkeypatch.setattr(common, 'sdkSubSelfOpenInfo', {str(qq_env.bot.hash): 'bot-open'})
    monkeypatch.setattr(common, '_get_qq_group_self_open_id', lambda *args: 'bot-open')
    common._sync_qq_group_bot_state(
        qq_env.bot.hash,
        'g-role',
        member_role='admin',
        admin_permissions={'remove_member': True, 'at_all_members': False},
    )
    empty_snap_ev = qq_env.dispatch_event('GROUP_MEMBER_ROLE_CHANGE', {
        'timestamp': int(time.time()),
        'group_openid': 'g-role',
        'member_openid': 'bot-open',
        'op_member_openid': 'owner-1',
        'member_role': 'admin',
        'previous_member_role': 'member',
        'admin_permissions': [],
    }, payload_id='evt-role-1')
    assert empty_snap_ev.active and empty_snap_ev.plugin_info['func_type'] == 'group_admin'
    assert empty_snap_ev.data.action == 'set'
    assert qq_env.fake_event().indeAPI.has_qq_group_admin_permission('g-role', 'remove_member') is True

    demote_ev = qq_env.dispatch_event('GROUP_MEMBER_ROLE_CHANGE', {
        'timestamp': int(time.time()) + 1,
        'group_openid': 'g-role',
        'member_openid': 'bot-open',
        'op_member_openid': 'owner-1',
        'member_role': 'member',
        'previous_member_role': 'admin',
        'admin_permissions': [],
    }, payload_id='evt-role-2')
    assert demote_ev.active and demote_ev.data.action == 'unset'
    assert qq_env.fake_event().indeAPI.has_qq_group_admin_permission('g-role', 'remove_member') is False


@pytest.mark.parametrize('event_type,payload_data,expected_func_type,expected_fields', [
    (
        'READY',
        {'version': 1, 'session_id': 'sess-1', 'user': {'id': '10001', 'username': 'bot'}, 'shard': [0, 1]},
        'lifecycle',
        {'action': 'connect'},
    ),
    ('RESUMED', '', 'lifecycle', {'action': 'resume'}),
    (
        'GROUP_BOT_RECV_SCOPE_CHANGE',
        {'group_openid': 'g1', 'op_member_openid': 'op1', 'bot_openid': 'bot-open', 'recv_msg_setting': 'all'},
        'platform_event',
        {'event_type': 'GROUP_BOT_RECV_SCOPE_CHANGE', 'group_id': 'g1', 'operator_id': 'op1'},
    ),
    (
        'C2C_MSG_REJECT',
        {'timestamp': 1796119333, 'openid': 'u1'},
        'platform_event',
        {'event_type': 'C2C_MSG_REJECT', 'user_id': 'u1'},
    ),
    (
        'C2C_MSG_RECEIVE',
        {'timestamp': 1796119332, 'openid': 'u1'},
        'platform_event',
        {'event_type': 'C2C_MSG_RECEIVE', 'user_id': 'u1'},
    ),
    (
        'FRIEND_DEL',
        {'timestamp': 1796119332, 'openid': 'u1'},
        'platform_event',
        {'event_type': 'FRIEND_DEL', 'user_id': 'u1'},
    ),
    (
        'GUILD_CREATE',
        {'id': 'guild-1', 'name': 'test', 'owner_id': 'owner-1', 'op_user_id': 'op-1'},
        'platform_event',
        {'event_type': 'GUILD_CREATE', 'host_id': 'guild-1', 'user_id': 'owner-1'},
    ),
    (
        'CHANNEL_CREATE',
        {'id': 'chan-1', 'guild_id': 'guild-1', 'owner_id': 'owner-1', 'op_user_id': 'op-1'},
        'platform_event',
        {'event_type': 'CHANNEL_CREATE', 'host_id': 'guild-1', 'group_id': 'chan-1'},
    ),
    (
        'GUILD_MEMBER_UPDATE',
        {'guild_id': 'guild-1', 'user': {'id': 'u-guild'}, 'nick': 'nick'},
        'platform_event',
        {'event_type': 'GUILD_MEMBER_UPDATE', 'host_id': 'guild-1', 'user_id': 'u-guild'},
    ),
    (
        'MESSAGE_REACTION_ADD',
        {'guild_id': 'guild-1', 'channel_id': 'chan-1', 'user_id': 'u1', 'target': {'id': 'm1'}},
        'platform_event',
        {'event_type': 'MESSAGE_REACTION_ADD', 'host_id': 'guild-1', 'group_id': 'chan-1', 'user_id': 'u1'},
    ),
    (
        'MESSAGE_AUDIT_PASS',
        {'guild_id': 'guild-1', 'channel_id': 'chan-1', 'audit_id': 'a1'},
        'platform_event',
        {'event_type': 'MESSAGE_AUDIT_PASS', 'host_id': 'guild-1', 'group_id': 'chan-1'},
    ),
    (
        'FORUM_THREAD_CREATE',
        {'guild_id': 'guild-1', 'channel_id': 'chan-1', 'author_id': 'u-author'},
        'platform_event',
        {'event_type': 'FORUM_THREAD_CREATE', 'host_id': 'guild-1', 'group_id': 'chan-1', 'user_id': 'u-author'},
    ),
    (
        'AUDIO_START',
        {'guild_id': 'guild-1', 'channel_id': 'chan-1'},
        'platform_event',
        {'event_type': 'AUDIO_START', 'host_id': 'guild-1', 'group_id': 'chan-1'},
    ),
    (
        'SUBSCRIBE_MESSAGE_STATUS',
        {'guild_id': 'guild-1', 'channel_id': 'chan-1', 'openid': 'u-sub'},
        'platform_event',
        {'event_type': 'SUBSCRIBE_MESSAGE_STATUS', 'host_id': 'guild-1', 'group_id': 'chan-1', 'user_id': 'u-sub'},
    ),
])
def test_all_qqguildv2_events_push_externally_and_route_to_plugin(
    qq_env, monkeypatch, event_type, payload_data, expected_func_type, expected_fields
):
    '''qqGuildv2 所有已知事件均应推送到外部插件，并保持 get_unhandled_events 缓存兼容。'''

    monkeypatch.setattr(common, '_get_qq_group_self_open_id', lambda *args: 'bot-open')
    ev = qq_env.dispatch_event(event_type, payload_data, payload_id='evt-all-' + event_type)
    assert ev.active is True
    assert ev.plugin_info['func_type'] == expected_func_type
    for key, val in expected_fields.items():
        assert getattr(ev.data, key) == val

    # 验证 pluginAPI.shallow.plugin_event_router 能把事件路由到插件的对应回调。
    received = []
    handler = Mock(side_effect=lambda plugin_event, Proc: received.append(plugin_event))
    plugin_model = SimpleNamespace(main=SimpleNamespace(Event=SimpleNamespace(**{expected_func_type: handler})))
    shallow = OlivOS.pluginAPI.shallow.__new__(OlivOS.pluginAPI.shallow)
    shallow.log = Mock()
    shallow.plugin_event_router(ev, plugin_model, 'probe_plugin')
    handler.assert_called_once()
    assert received == [ev]

    if expected_func_type == 'platform_event':
        unhandled = ev.indeAPI.get_unhandled_events()
        assert unhandled['active'] is True
        assert unhandled['data']['events'][-1]['event_type'] == event_type


@pytest.fixture(params=['websocket', 'webhook'])
def deliver(qq_env, request, monkeypatch):
    '''从协议入口到实际插件加载器，平台请求限于本地 Flask 客户端。'''
    bot = qq_env.bot
    packets = queue.Queue()
    loader = OlivOS.pluginAPI.shallow(rx_queue=packets, bot_info_dict={bot.hash: bot})
    loader.log = Mock()
    monkeypatch.setattr(OlivOS.pluginAPI, 'gProc', loader)
    received = []

    def capture(name):
        def callback(plugin_event, Proc):
            received.append((name, plugin_event))
        return callback

    routes = ('poke', 'group_message', 'private_message', 'group_admin', 'platform_event')
    callbacks = SimpleNamespace(**{name: capture(name) for name in routes})
    loader.plugin_models_call_list.append('probe')
    loader.plugin_models_dict['probe'] = {
        'name': 'probe', 'namespace': 'probe', 'support': [bot.platform],
        'model': SimpleNamespace(main=SimpleNamespace(Event=callbacks)),
    }
    if request.param == 'websocket':
        server = OlivOS.qqGuildv2LinkServerAPI.server('probe-link', tx_queue=packets, bot_info_dict=bot)

        def push(payload):
            server.on_message(None, json.dumps(payload))
    else:
        server = OlivOS.qqGuildv2WebhookServerAPI.server(
            'probe-webhook', 'probe', ['POST'], '127.0.0.1', 0, tx_queue=packets, bot_info_dict={bot.hash: bot},
        )
        client = server.app().test_client()
        server.set_config()
        monkeypatch.setattr(SDK, 'verify_qqGuildv2_webhook_signature', lambda *args: True)
        workers = []

        def track(**kwargs):
            worker = threading.Thread(**kwargs)
            workers.append(worker)
            return worker

        monkeypatch.setattr(
            OlivOS.qqGuildv2WebhookServerAPI, 'threading', SimpleNamespace(Thread=track, Lock=threading.Lock)
        )

        def push(payload):
            response = client.post('/OlivOSQQGuildv2Webhook/10001', json=payload)
            assert response.status_code == 200 and response.get_json()['op'] == 12
            for worker in workers:
                worker.join(timeout=2)
                assert not worker.is_alive()
            workers.clear()

    server.log = Mock()

    def dispatch(event_type, data, payload_id='outer-id', support=None):
        if support is not None:
            loader.plugin_models_dict['probe']['support'] = support
        received.clear()
        push({'op': 0, 't': event_type, 'id': payload_id, 's': 5, 'd': data})
        while not packets.empty():
            loader.run_plugin(packets.get_nowait().sdk_event)
        for name, event in received:
            assert name == event.plugin_info['func_type']
        return [event for _, event in received]

    return dispatch


@pytest.mark.parametrize('model', ['default', 'all', 'public'])
def test_qq_plugin_matches_model_only_within_one_support_entry(deliver, model):
    support = [
        {'sdk': 'qqGuildv2_link', 'platform': 'qqGuild', 'model': 'private'},
        {'sdk': 'qqGuild_link', 'platform': 'qqGuild', 'model': 'public'},
    ]
    assert deliver('C2C_MESSAGE_CREATE', _nudge(True), support=support) == []
    support.append({'sdk': 'qqGuildv2_link', 'platform': 'qqGuild', 'model': model})
    event, = deliver('C2C_MESSAGE_CREATE', dict(_nudge(True), id='next'), 'next-id', support=support)
    assert event.plugin_info['func_type'] == 'poke'


def _nudge(direct=False):
    key = 'user_openid' if direct else 'member_openid'
    sender = {key: 'user-open', 'username': '小华'}
    receiver = {key: 'bot-open'}
    data = {
        'id': 'poke-message', 'timestamp': int(time.time()), 'message_type': 104,
        'author': sender.copy(), 'content': '小华戳了戳你',
        'nudge': {'from': sender, 'to': receiver, 'action': '戳一戳'},
    }
    if not direct:
        data['group_openid'] = 'g-poke'
        receiver.update(bot=True, is_you=True)
    return data


@pytest.mark.parametrize('event_type', ['C2C_MESSAGE_CREATE', 'GROUP_AT_MESSAGE_CREATE', 'GROUP_MESSAGE_CREATE'])
def test_nudge_reaches_only_the_standard_poke_callback(deliver, event_type):
    direct = event_type == 'C2C_MESSAGE_CREATE'
    data = _nudge(direct)
    event, = deliver(event_type, data)
    assert event.plugin_info['func_type'] == 'poke'
    assert isinstance(event.data, OlivOS.API.Event.poke)
    assert event.data.user_id == 'user-open'
    assert event.data.target_id == event.base_info['self_id'] == '10001'
    assert event.data.group_id == (None if direct else 'g-poke')
    assert event.data.extend['qq_nudge'] == data['nudge']
    assert event.data.extend['qq_event_type'] == event_type
    assert event.data.extend['qq_payload_id'] == 'outer-id'
    assert event.data.extend['qq_raw_content'] == data['content']
    common.req.request.assert_not_called()


@pytest.mark.parametrize('event_type,fields,callback', [
    ('GROUP_BOT_PROACTIVE_MSG_CHANGE', {'previous_allow_proactive_msg': True, 'allow_proactive_msg': False},
     'platform_event'),
    ('GROUP_BOT_RECV_SCOPE_CHANGE', {'previous_recv_msg_setting': 'all', 'recv_msg_setting': 'mention_and_context'},
     'platform_event'),
    ('GROUP_BOT_PERMISSION_CHANGE', {'changes': [
        {'permission': 'remove_member', 'enabled': False}, {'permission': 'at_all_members', 'enabled': True},
    ]}, 'platform_event'),
    ('GROUP_MEMBER_ROLE_CHANGE', {'member_openid': 'bot-open', 'member_role': 'admin',
                                  'previous_member_role': 'member'}, 'group_admin'),
])
def test_group_changes_reach_plugins_once(deliver, qq_env, event_type, fields, callback):
    common.sdkSubSelfOpenInfo[qq_env.bot.hash] = 'bot-open'
    data = {'timestamp': int(time.time()), 'group_openid': 'g1', 'op_member_openid': 'op1', **fields}
    if callback == 'platform_event':
        data['bot_openid'] = 'bot-open'
    event, = deliver(event_type, data)
    assert event.plugin_info['func_type'] == callback
    assert event.data.group_id == 'g1' and event.data.operator_id == 'op1'
    assert event.data.extend['qq_event_data'] == data
    assert deliver(event_type, data) == []


@pytest.mark.parametrize('old_event', ['GROUP_MSG_RECEIVE', 'GROUP_MSG_REJECT'])
def test_retired_group_switch_cannot_override_proactive_state(deliver, qq_env, old_event):
    now = int(time.time())
    allowed = old_event == 'GROUP_MSG_REJECT'
    common._sync_qq_group_bot_state(qq_env.bot.hash, 'g1', allow_proactive_msg=allowed, observed_at=now - 1)
    data = {'group_openid': 'g1', 'op_member_openid': 'op1', 'timestamp': now}
    assert deliver(old_event, data) == []
    assert not qq_env.dispatch_event(old_event, data).active
    assert store.get_group(qq_env.bot.hash, 'g1')['allow_proactive_msg'] == int(allowed)
    assert common._qq_pool_permissions[(qq_env.bot.hash, 'qq_group', 'g1')][1] is allowed
    data.update(bot_openid='bot-open', recv_msg_setting='only_mention', previous_recv_msg_setting='all')
    event, = deliver('GROUP_BOT_RECV_SCOPE_CHANGE', data)
    assert event.data.extend['recv_msg_setting'] == 'only_mention'
    assert store.get_group(qq_env.bot.hash, 'g1')['allow_proactive_msg'] == int(allowed)


@pytest.mark.parametrize('first,second', [
    ('GROUP_MESSAGE_CREATE', 'GROUP_AT_MESSAGE_CREATE'),
    ('GROUP_AT_MESSAGE_CREATE', 'GROUP_MESSAGE_CREATE'),
])
def test_same_poke_in_both_group_feeds_is_delivered_once(deliver, first, second):
    data = _nudge()
    event, = deliver(first, data)
    assert event.plugin_info['func_type'] == 'poke'
    assert deliver(second, data, 'other-delivery') == []
    data['id'] = 'second-poke'
    another, = deliver(first, data, 'second-delivery')
    assert another.data.message_id == 'second-poke'


@pytest.mark.parametrize('is_bot', [True, False])
def test_group_poke_preserves_other_targets(qq_env, is_bot):
    data = _nudge()
    data['nudge']['to'] = {'member_openid': 'someone-else', 'bot': is_bot, 'is_you': False}
    data.pop('content')
    ev = qq_env.dispatch_event('GROUP_MESSAGE_CREATE', data)
    assert ev.plugin_info['func_type'] == 'poke'
    assert ev.data.target_id == 'someone-else'
    assert qq_env.bot.hash not in common.sdkSubSelfOpenInfo


def test_bot_poke_uses_openid_for_qq_lookups_and_account_id_for_plugins(qq_env):
    data = _nudge()
    sender = {'member_openid': 'bot-open', 'username': '机器人', 'is_you': True, 'bot': True}
    data.update(author=sender.copy(), content='你戳了戳小华')
    data['nudge'].update({'from': sender, 'to': {'member_openid': 'user-open'}})
    ev = qq_env.dispatch_event('GROUP_MESSAGE_CREATE', data)
    assert (ev.data.user_id, ev.data.target_id) == ('10001', 'user-open')
    assert ev.data.extend['avatar'].endswith('/10001/bot-open/0')
    assert SDK.event_action.get_msg(ev, data['id'])['data']['sender']['user_id'] == 'bot-open'
    assert store.get_member(qq_env.bot.hash, 'g-poke', '10001') is None


@pytest.mark.parametrize('direct', [True, False])
def test_poke_reply_uses_original_message_not_outer_event(qq_env, monkeypatch, direct):
    common._sync_qq_group_bot_state(qq_env.bot.hash, 'g-poke', member_role='member')
    event_type = 'C2C_MESSAGE_CREATE' if direct else 'GROUP_MESSAGE_CREATE'
    older = _nudge(direct)
    older.update(id='older-id', timestamp=older['timestamp'] - 60)
    qq_env.dispatch_event(event_type, older, 'older-outer-id')
    event = qq_env.dispatch_event(event_type, _nudge(direct))
    calls = _mock_http(monkeypatch, [(200, {'id': 'sent'})])
    assert event.reply('收到了')['active']
    path = 'users/user-open' if direct else 'groups/g-poke'
    assert calls[0][1].endswith('/v2/' + path + '/messages')
    body = json.loads(calls[0][2]['data'])
    assert body['msg_id'] == 'poke-message' and 'event_id' not in body


@pytest.mark.parametrize('nudge', [None, {}, {'from': {}, 'to': {}}, {'from': 'invalid', 'to': {}}])
def test_malformed_nudge_does_not_turn_into_chat_or_hide_next_text(qq_env, nudge):
    data = _nudge(direct=True)
    data['nudge'] = nudge
    assert not qq_env.dispatch_event('C2C_MESSAGE_CREATE', data).active
    data.update(id='text', message_type=0)
    data.pop('nudge')
    text = qq_env.dispatch_event('C2C_MESSAGE_CREATE', data, 'next')
    assert text.plugin_info['func_type'] == 'private_message'
    assert text.data.message_sdk.get('olivos_string') == '小华戳了戳你'


def test_recv_scope_and_c2c_receive_resolve_passive_event_id(qq_env, monkeypatch):
    '''接收范围变更使用外层事件 ID 回复，单聊开关不受群事件迁移影响。'''

    monkeypatch.setattr(common, '_get_qq_group_self_open_id', lambda *args: 'bot-open')
    g_ev = qq_env.dispatch_event(
        'GROUP_BOT_RECV_SCOPE_CHANGE',
        {'timestamp': 1796119332, 'group_openid': 'g-recv', 'op_member_openid': 'op1',
         'bot_openid': 'bot-open', 'previous_recv_msg_setting': 'only_mention', 'recv_msg_setting': 'all'},
        payload_id='group-recv-evt-id',
    )
    assert SDK.event_action._resolve_qq_passive_ids(g_ev, 'qq_group', 'g-recv') == (None, 'group-recv-evt-id')
    assert SDK.event_action._resolve_qq_passive_ids(g_ev, 'qq_group', 'other') == (None, None)
    calls = _mock_http(monkeypatch, [(200, {'id': 'sent'})])
    assert g_ev.reply('已切换')['active']
    assert calls[0][1].endswith('/v2/groups/g-recv/messages')
    body = json.loads(calls[0][2]['data'])
    assert body['event_id'] == 'group-recv-evt-id' and 'msg_id' not in body

    c_ev = qq_env.dispatch_event(
        'C2C_MSG_RECEIVE',
        {'timestamp': 1796119332, 'openid': 'u-recv'},
        payload_id='c2c-recv-evt-id',
    )
    assert SDK.event_action._resolve_qq_passive_ids(c_ev, 'qq_private', 'u-recv') == (None, 'c2c-recv-evt-id')


def test_membership_events_persist_union_group_openid(qq_env, monkeypatch):
    '''GROUP_ADD_ROBOT / GROUP_MEMBER_ADD / GROUP_MEMBER_REMOVE 应落库并透传 union_group_openid。'''

    monkeypatch.setattr(common, '_get_qq_group_self_open_id', lambda *args: 'bot-open')
    add_bot = qq_env.dispatch_event('GROUP_ADD_ROBOT', {
        'timestamp': 1796119332,
        'group_openid': 'g-union',
        'op_member_openid': 'op-1',
        'union_group_openid': 'ug-1',
    }, payload_id='evt-u1')
    assert add_bot.active and add_bot.data.extend['union_group_openid'] == 'ug-1'
    assert store.get_group(qq_env.bot.hash, 'g-union')['union_group_openid'] == 'ug-1'

    add_mem = qq_env.dispatch_event('GROUP_MEMBER_ADD', {
        'timestamp': 1796119333,
        'group_openid': 'g-union',
        'member_openid': 'm-1',
        'union_group_openid': 'ug-2',
    }, payload_id='evt-u2')
    assert add_mem.active and add_mem.data.extend['union_group_openid'] == 'ug-2'
    assert SDK.event_action._resolve_qq_passive_ids(add_mem, 'qq_group', 'g-union') == (None, None)
    assert store.get_group(qq_env.bot.hash, 'g-union')['union_group_openid'] == 'ug-2'


def test_stale_bot_state_snapshot_does_not_overwrite_newer_role_change(qq_env):
    '''乱序晚到的旧 bot_state 快照不得覆盖更新时间戳的角色与管理员权限。'''

    now = int(time.time())
    common._sync_qq_group_bot_state(
        qq_env.bot.hash,
        'g-order',
        member_role='member',
        admin_permissions={},
        observed_at=now + 10,
        allow_empty_permissions=True,
    )
    common._sync_qq_group_bot_state(
        qq_env.bot.hash,
        'g-order',
        member_role='admin',
        admin_permissions={'remove_member': True},
        observed_at=now,
    )
    ev = qq_env.fake_event()
    cached = ev.indeAPI.get_qq_group_bot_state_cache('g-order')['data']
    assert cached['member_role'] == 'member'
    assert cached['admin_permissions'] == {}
    assert common.sdkGroupPassiveLimitInfo[(str(qq_env.bot.hash), 'g-order')]['limit'] == 5


def test_role_change_learns_self_openid_from_admin_permissions_for_future_demote(qq_env, monkeypatch):
    '''自身 openid 未知时，带管理员权限快照的角色事件应记住自身 openid，便于后续降权准确清权。'''

    monkeypatch.setattr(common, '_get_qq_group_self_open_id', lambda *args: None)
    now = int(time.time())
    promote = qq_env.dispatch_event('GROUP_MEMBER_ROLE_CHANGE', {
        'timestamp': now,
        'group_openid': 'g-learn',
        'member_openid': 'bot-learned-open',
        'op_member_openid': 'owner-1',
        'member_role': 'admin',
        'previous_member_role': 'member',
        'admin_permissions': [{'permission': 'remove_member', 'group_authorized': True}],
    }, payload_id='evt-learn-1')
    assert promote.active and promote.data.extend['is_self'] is True
    assert common.sdkSubSelfOpenInfo[str(qq_env.bot.hash)] == 'bot-learned-open'

    demote = qq_env.dispatch_event('GROUP_MEMBER_ROLE_CHANGE', {
        'timestamp': now + 1,
        'group_openid': 'g-learn',
        'member_openid': 'bot-learned-open',
        'op_member_openid': 'owner-1',
        'member_role': 'member',
        'previous_member_role': 'admin',
        'admin_permissions': [],
    }, payload_id='evt-learn-2')
    assert demote.active and demote.data.extend['is_self'] is True
    assert qq_env.fake_event().indeAPI.has_qq_group_admin_permission('g-learn', 'remove_member') is False
    assert common.sdkGroupPassiveLimitInfo[(str(qq_env.bot.hash), 'g-learn')]['limit'] == 5


@pytest.mark.parametrize('bad_group', [None, '', '   '])
def test_group_info_and_announces_reject_empty_group_openid_before_network(qq_env, bad_group):
    '''缺少 group_openid 时应在本地拒绝，不向平台发 /v2/groups/None/... 请求。'''

    ev = qq_env.fake_event()
    info_res = ev.indeAPI.get_qq_group_info(bad_group)
    ann_res = ev.indeAPI.get_qq_group_announces(bad_group)
    assert info_res['active'] is False and info_res['data']['error'] == 'group_openid is required'
    assert ann_res['active'] is False and ann_res['data']['error'] == 'group_openid is required'


@pytest.mark.parametrize('bool_limit', [True, False])
def test_get_qq_group_announces_ignores_bool_limit(qq_env, monkeypatch, bool_limit):
    '''布尔值 limit 不应被 int() 转成 1/0，应回退默认单页条数 10。'''

    calls = _mock_http(monkeypatch, [(200, {'announces': [], 'next_cursor': ''})])
    res = qq_env.fake_event().indeAPI.get_qq_group_announces('g-bool', limit=bool_limit)
    assert res['active'] is True
    assert 'limit=10' in calls[0][1]


def test_group_del_robot_without_timestamp_still_revokes_pool_permission(qq_env):
    '''GROUP_DEL_ROBOT 缺失 timestamp 时也必须撤回内存主动推送借池权限。'''

    common._record_qq_pool_permission(qq_env.bot.hash, 'qq_group', 'g-nots', True, int(time.time()) - 10)
    ev = qq_env.dispatch_event('GROUP_DEL_ROBOT', {
        'group_openid': 'g-nots',
        'op_member_openid': 'owner-1',
    }, payload_id='evt-del-nots')
    assert ev.active is True
    assert common._qq_pool_permissions[(str(qq_env.bot.hash), 'qq_group', 'g-nots')][1] is False


def test_platform_event_falls_through_empty_id_keys(qq_env):
    '''platform_event 提取 ID 时，空字符串键不应遮蔽后续回退字段。'''

    ev = qq_env.dispatch_event('MESSAGE_REACTION_ADD', {
        'guild_id': 'guild-1',
        'group_openid': '',
        'channel_id': 'chan-fallback',
        'user_id': '',
        'openid': 'u-fallback',
    }, payload_id='evt-empty-key')
    assert ev.active is True
    assert ev.data.group_id == 'chan-fallback'
    assert ev.data.user_id == 'u-fallback'
    assert ev.data.extend['flag_from_qq'] is False


def test_role_change_with_unknown_self_invalidates_sqlite_role_and_permissions(qq_env, monkeypatch):
    '''自身 openid 未知时，角色变更必须同步作废 SQLite 角色与管理员权限，防止读回旧 50 档与旧授权。'''

    monkeypatch.setattr(common, '_get_qq_group_self_open_id', lambda *args: None)
    now = int(time.time())
    common._sync_qq_group_bot_state(
        qq_env.bot.hash,
        'g-unknown-self',
        member_role='admin',
        admin_permissions={'remove_member': True},
        observed_at=now,
    )
    ev = qq_env.dispatch_event('GROUP_MEMBER_ROLE_CHANGE', {
        'timestamp': now + 5,
        'group_openid': 'g-unknown-self',
        'member_openid': 'maybe-bot-openid',
        'op_member_openid': 'owner-1',
        'member_role': 'member',
        'previous_member_role': 'admin',
        'admin_permissions': [],
    }, payload_id='evt-unknown-self')
    assert ev.active is True
    assert ev.data.extend['is_self'] is None
    assert (str(qq_env.bot.hash), 'g-unknown-self') not in common.sdkGroupPassiveLimitInfo
    assert qq_env.fake_event().indeAPI.has_qq_group_admin_permission('g-unknown-self', 'remove_member') is None

    # 后续查被动档位不能从 SQLite 读回旧 50，必须重新向平台拉取最新 bot_state。
    calls = _mock_http(monkeypatch, [(200, {'member_role': 'member', 'admin_permissions': []})])
    bot_info = SDK.get_SDK_bot_info_from_Event(qq_env.fake_event())
    assert common._get_qq_group_passive_limit(qq_env.bot.hash, 'g-unknown-self', bot_info) == 5
    assert len(calls) == 1


def test_stale_proactive_enable_event_after_restart_does_not_reenable_memory_pool(qq_env):
    '''重启后内存权限表为空时，延迟到达的旧开启事件不得覆盖 SQLite 中更新的关闭状态。'''

    now = int(time.time())
    common._sync_qq_group_bot_state(
        qq_env.bot.hash,
        'g-pro-order',
        allow_proactive_msg=False,
        observed_at=now + 100,
        update_passive_limit=False,
    )
    # 模拟进程重启清空内存主动权限表。
    common._qq_pool_permissions.clear()

    ev = qq_env.dispatch_event('GROUP_BOT_PROACTIVE_MSG_CHANGE', {
        'timestamp': now,
        'group_openid': 'g-pro-order',
        'bot_openid': 'bot-open',
        'op_member_openid': 'owner-1',
        'allow_proactive_msg': True,
        'previous_allow_proactive_msg': False,
    }, payload_id='evt-stale-pro')
    assert ev.active is True
    key = (str(qq_env.bot.hash), 'qq_group', 'g-pro-order')
    assert common._qq_pool_permissions[key] == (now + 100, False)
    assert store.get_group(qq_env.bot.hash, 'g-pro-order')['allow_proactive_msg'] == 0


@pytest.mark.parametrize('malformed_group', [
    '../users/@me',
    'a/b',
    'a\\b',
    'g?foo=1',
    'g#frag',
    'g%2f1',
    '.',
    '..',
    'g bad',
    'g\nbad',
])
def test_group_endpoints_reject_malformed_group_openid_before_network(qq_env, malformed_group):
    '''包含路径分隔符、相对段、查询片段或控制字符的 group_openid 必须在发请求前拒绝。'''

    ev = qq_env.fake_event()
    info_res = ev.indeAPI.get_qq_group_info(malformed_group)
    ann_res = ev.indeAPI.get_qq_group_announces(malformed_group)
    state_res = ev.indeAPI.get_qq_group_bot_state(malformed_group)
    std_info = ev.get_group_info(malformed_group)
    std_notice = ev.get_group_notice(malformed_group)
    assert info_res['active'] is False and info_res['data']['error'] == 'invalid group_openid'
    assert ann_res['active'] is False and ann_res['data']['error'] == 'invalid group_openid'
    assert state_res['active'] is False and state_res['data']['error'] == 'invalid group_openid'
    assert std_info['active'] is False
    assert std_notice['active'] is False


def test_group_endpoints_url_encode_route_segment_and_keep_canonical_store_key(qq_env, monkeypatch):
    '''合法但含保留字符的 group_openid 在请求 URL 中应百分号编码，落库仍保持原始 ID。'''

    calls = _mock_http(monkeypatch, [(200, {'group_openid': 'g:1', 'group_name': '编码测试群'})])
    res = qq_env.fake_event().indeAPI.get_qq_group_info('g:1')
    assert res['active'] is True
    assert calls[0][1].endswith('/v2/groups/g%3A1/info')
    assert store.get_group(qq_env.bot.hash, 'g:1')['group_name'] == '编码测试群'


def test_stale_recv_scope_and_permission_updates_do_not_overwrite_newer_state(qq_env):
    '''旧时间戳的接收范围、权限增量或在途 bot_state 快照不得覆盖更新的群状态。'''

    now = int(time.time())
    common._sync_qq_group_bot_state(
        qq_env.bot.hash,
        'g-mono',
        member_role='admin',
        recv_msg_setting='all',
        admin_permissions={'remove_member': False, 'at_all_members': True},
        observed_at=now + 50,
    )
    # 乱序晚到的旧接收范围变更和旧权限增量。
    common._sync_qq_group_bot_state(
        qq_env.bot.hash,
        'g-mono',
        recv_msg_setting='only_mention',
        admin_permission_changes=[{'permission': 'remove_member', 'enabled': True}],
        observed_at=now + 10,
        update_passive_limit=False,
    )
    # 乱序晚到的旧 bot_state 全量快照（即便仅角色时间戳更旧或权限时间戳更旧）。
    common._sync_qq_group_bot_state(
        qq_env.bot.hash,
        'g-mono',
        member_role='admin',
        recv_msg_setting='only_mention',
        admin_permissions={'remove_member': True, 'at_all_members': False},
        observed_at=now + 20,
    )
    cached = qq_env.fake_event().indeAPI.get_qq_group_bot_state_cache('g-mono')['data']
    assert cached['recv_msg_setting'] == 'all'
    assert cached['admin_permissions'] == {'remove_member': False, 'at_all_members': True}


def test_stale_member_role_change_does_not_overwrite_newer_role_or_revive_removed_member(qq_env, monkeypatch):
    '''过期的 GROUP_MEMBER_ROLE_CHANGE 不得覆盖更新的成员角色，也不得复活已移出群成员。'''

    monkeypatch.setattr(common, '_get_qq_group_self_open_id', lambda *args: 'bot-open')
    monkeypatch.setattr(common, 'sdkSubSelfOpenInfo', {str(qq_env.bot.hash): 'bot-open'})
    now = int(time.time())

    # 1. 新角色为 member(t+20)，乱序晚到的旧事件 admin(t+10) 不应覆盖。
    qq_env.dispatch_event('GROUP_MEMBER_ROLE_CHANGE', {
        'timestamp': now + 20,
        'group_openid': 'g-mem-order',
        'member_openid': 'u-role',
        'member_role': 'member',
    }, payload_id='evt-mrole-new')
    qq_env.dispatch_event('GROUP_MEMBER_ROLE_CHANGE', {
        'timestamp': now + 10,
        'group_openid': 'g-mem-order',
        'member_openid': 'u-role',
        'member_role': 'admin',
    }, payload_id='evt-mrole-old')
    assert store.get_member(qq_env.bot.hash, 'g-mem-order', 'u-role')['member_role'] == 'member'
    assert common._get_qq_user_info(qq_env.bot.hash, 'u-role')['role'] == 'member'

    # 2. 成员已在 t+30 退群，乱序晚到的 t+25 角色变更不得把该成员重新写回群成员表。
    store.upsert_member(qq_env.bot.hash, 'g-mem-order', 'u-gone', username='离群成员', member_role='admin')
    qq_env.dispatch_event('GROUP_MEMBER_REMOVE', {
        'timestamp': now + 30,
        'group_openid': 'g-mem-order',
        'member_openid': 'u-gone',
    }, payload_id='evt-mrem')
    assert store.get_member(qq_env.bot.hash, 'g-mem-order', 'u-gone') is None

    qq_env.dispatch_event('GROUP_MEMBER_ROLE_CHANGE', {
        'timestamp': now + 25,
        'group_openid': 'g-mem-order',
        'member_openid': 'u-gone',
        'member_role': 'admin',
    }, payload_id='evt-mrole-after-rem')
    assert store.get_member(qq_env.bot.hash, 'g-mem-order', 'u-gone') is None


def test_group_info_ownership_transfer_clears_former_owner_role(qq_env):
    '''/info 反映群主转让时，必须清理前任群主在 SQLite 与内存中的 owner 角色，且不影响他群。'''

    now = int(time.time())
    common._sync_qq_group_info(
        qq_env.bot.hash,
        'g-transfer',
        {'group_name': '原群', 'owner_openid': 'owner-old'},
        observed_at=now,
    )
    common._sync_qq_group_info(
        qq_env.bot.hash,
        'g-other',
        {'group_name': '他群', 'owner_openid': 'owner-other'},
        observed_at=now,
    )
    assert store.get_member(qq_env.bot.hash, 'g-transfer', 'owner-old')['member_role'] == 'owner'
    assert common._get_qq_user_info(qq_env.bot.hash, 'owner-old')['role'] == 'owner'

    common._sync_qq_group_info(
        qq_env.bot.hash,
        'g-transfer',
        {'group_name': '新群', 'owner_openid': 'owner-new'},
        observed_at=now + 10,
    )
    assert store.get_member(qq_env.bot.hash, 'g-transfer', 'owner-old')['member_role'] is None
    assert common._get_qq_user_info(qq_env.bot.hash, 'owner-old')['role'] is None
    assert store.get_member(qq_env.bot.hash, 'g-transfer', 'owner-new')['member_role'] == 'owner'
    assert common._get_qq_user_info(qq_env.bot.hash, 'owner-new')['role'] == 'owner'
    assert store.get_member(qq_env.bot.hash, 'g-other', 'owner-other')['member_role'] == 'owner'


def test_concurrent_permission_changes_preserve_all_deltas(qq_env):
    '''同群并发处理多条权限变更事件时不得互相覆盖，所有权限增量均须保留。'''

    now = int(time.time())
    common._sync_qq_group_bot_state(
        qq_env.bot.hash,
        'g-race',
        member_role='admin',
        admin_permissions={
            'remove_member': False,
            'recall_others_message': False,
            'at_all_members': False,
        },
        observed_at=now,
    )
    barrier = threading.Barrier(3)
    errors = []

    def worker(perm):
        try:
            barrier.wait(timeout=5.0)
            common._sync_qq_group_bot_state(
                qq_env.bot.hash,
                'g-race',
                admin_permission_changes=[{'permission': perm, 'enabled': True}],
                observed_at=now + 1,
                update_passive_limit=False,
            )
        except Exception as exc:
            errors.append(exc)

    threads = [
        threading.Thread(target=worker, args=(perm,))
        for perm in ('remove_member', 'recall_others_message', 'at_all_members')
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5.0)
    assert errors == []
    cached = qq_env.fake_event().indeAPI.get_qq_group_bot_state_cache('g-race')['data']
    assert cached['admin_permissions'] == {
        'remove_member': True,
        'recall_others_message': True,
        'at_all_members': True,
    }


def test_stale_group_info_does_not_overwrite_newer_cached_info(qq_env):
    '''更旧 observed_at 的 /info 响应不得覆盖更新的群资料与群主缓存。'''

    now = int(time.time())
    common._sync_qq_group_info(
        qq_env.bot.hash,
        'g-info-mono',
        {'group_name': '最新群名', 'group_member_num': 88, 'owner_openid': 'owner-new'},
        observed_at=now + 50,
    )
    res = common._sync_qq_group_info(
        qq_env.bot.hash,
        'g-info-mono',
        {'group_name': '过期群名', 'group_member_num': 10, 'owner_openid': 'owner-old'},
        observed_at=now + 10,
    )
    assert res is None
    row = store.get_group(qq_env.bot.hash, 'g-info-mono')
    assert row['group_name'] == '最新群名'
    assert row['group_member_num'] == 88
    assert row['owner_openid'] == 'owner-new'


def test_inflight_bot_state_and_group_info_do_not_revive_group_after_del_robot(qq_env, monkeypatch):
    '''GROUP_DEL_ROBOT 期间在途的 bot_state 与 group_info 响应返回后不得复活已退群记录，重进后恢复正常。'''

    now = int(time.time())
    common._sync_qq_group_bot_state(
        qq_env.bot.hash,
        'g-depart',
        member_role='admin',
        allow_proactive_msg=True,
        observed_at=now - 10,
    )
    req_started = threading.Event()
    allow_finish = threading.Event()

    def slow_request(method, url, **kwargs):
        req_started.set()
        assert allow_finish.wait(timeout=5.0)
        if url.endswith('/bot_state'):
            return SimpleNamespace(status_code=200, text=json.dumps({
                'member_role': 'admin',
                'allow_proactive_msg': True,
                'admin_permissions': [{'permission': 'remove_member', 'group_authorized': True}],
            }))
        return SimpleNamespace(status_code=200, text=json.dumps({
            'group_openid': 'g-depart',
            'group_name': '已退群',
            'owner_openid': 'owner-1',
        }))

    monkeypatch.setattr(common.req, 'request', slow_request)
    ev = qq_env.fake_event()
    bot_info = SDK.get_SDK_bot_info_from_Event(ev)
    results = []

    def call_passive():
        results.append(common._get_qq_group_passive_limit(qq_env.bot.hash, 'g-depart', bot_info, no_cache=True))

    worker = threading.Thread(target=call_passive)
    worker.start()
    assert req_started.wait(timeout=5.0)

    # 请求在途时收到退群事件。
    del_ev = qq_env.dispatch_event('GROUP_DEL_ROBOT', {
        'timestamp': now,
        'group_openid': 'g-depart',
        'op_member_openid': 'owner-1',
    }, payload_id='evt-del-inflight')
    assert del_ev.active is True
    assert store.get_group(qq_env.bot.hash, 'g-depart') is None

    allow_finish.set()
    worker.join(timeout=5.0)

    # 在途 bot_state 返回后不得复活群行、不得恢复被动 50 档、不得恢复主动权限。
    assert results == [5]
    assert store.get_group(qq_env.bot.hash, 'g-depart') is None
    assert (str(qq_env.bot.hash), 'g-depart') not in common.sdkGroupPassiveLimitInfo
    assert common._qq_pool_permissions[(str(qq_env.bot.hash), 'qq_group', 'g-depart')][1] is False

    # 同样验证退群前快照代数的 group_info 在途返回也不复活群。
    req_started.clear()
    allow_finish.clear()
    info_results = []
    # 模拟重进 -> 在途请求 -> 再退群 -> 请求完成。
    monkeypatch.setattr(common, '_get_qq_group_self_open_id', lambda *args: 'bot-open')
    qq_env.dispatch_event('GROUP_ADD_ROBOT', {
        'timestamp': now + 5,
        'group_openid': 'g-depart',
        'op_member_openid': 'owner-1',
    }, payload_id='evt-rejoin-1')

    def call_info():
        info_results.append(ev.indeAPI.get_qq_group_info('g-depart'))

    info_worker = threading.Thread(target=call_info)
    info_worker.start()
    assert req_started.wait(timeout=5.0)
    qq_env.dispatch_event('GROUP_DEL_ROBOT', {
        'timestamp': now + 6,
        'group_openid': 'g-depart',
        'op_member_openid': 'owner-1',
    }, payload_id='evt-del-inflight-2')
    allow_finish.set()
    info_worker.join(timeout=5.0)
    assert len(info_results) == 1
    assert store.get_group(qq_env.bot.hash, 'g-depart') is None

    # 再次重进后，新发起的 group_info 可以正常同步落库。
    qq_env.dispatch_event('GROUP_ADD_ROBOT', {
        'timestamp': now + 10,
        'group_openid': 'g-depart',
        'op_member_openid': 'owner-1',
    }, payload_id='evt-rejoin-2')
    _mock_http(monkeypatch, [(200, {'group_openid': 'g-depart', 'group_name': '重进群', 'owner_openid': 'owner-2'})])
    rejoin_info = ev.indeAPI.get_qq_group_info('g-depart')
    assert rejoin_info['active'] is True
    assert store.get_group(qq_env.bot.hash, 'g-depart')['group_name'] == '重进群'
