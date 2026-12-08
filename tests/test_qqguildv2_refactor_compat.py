# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   tests/test_qqguildv2_refactor_compat.py
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   Common 拆分的框架通用离线兼容契约，不依赖外部插件或 baseline 文件
'''

import importlib
import inspect
import json
import os
import pickle
import socket
import subprocess
import sys
import threading
from functools import wraps
from pathlib import Path
from types import FunctionType, SimpleNamespace

import pytest
import requests


COMMON_MODULE = 'OlivOS.adapter.qqGuild.qqGuildv2SDKCommon'
SDK_MODULE = 'OlivOS.adapter.qqGuild.qqGuildv2SDK'

# 固定的是原有导入契约，不从迁出模块或本机基线报告推导期望值。
GROUP_PRIVATE_HELPERS = (
    '_build_qq_group_member_list_result', '_check_qq_group_api_denied',
    '_do_qq_group_api_request', '_enqueue_qq_group_warm',
    '_get_qq_group_member_cache_members', '_get_qq_join_request_comment',
    '_make_qq_join_request_flag', '_parse_qq_join_request_flag',
    '_parse_qq_message_timestamp', '_qq_group_fetch_member_pages',
    '_qq_group_member_cache_remove_member', '_register_qq_group_for_calibration',
)
CACHE_NAMES = (
    'sdkTokenInfo', 'sdkSelfInfo', 'sdkSubSelfInfo', 'sdkSubSelfOpenInfo',
    'sdkMsgidinfo', 'sdkEventidinfo', 'sdkGroupPassiveLimitInfo', 'sdkDeleteRateInfo',
    'sdkResourceUploadInfo', 'sdkGroupRestrictChatInfo', 'sdkRxMessageInfo',
    'sdkForwardMessageInfo', 'sdkMsgIdxInfo', 'sdkUnhandledEventInfo', 'sdkUserInfo',
    'sdkQQGroupApiRateInfo', 'sdkQQGroupApiDenied', 'sdkQQGroupApiBackoff',
    'sdkQQGroupCalibrationGroups', 'sdkQQGroupWarmQueue', 'sdkQQGroupTier1Queue',
    'sdkMsgidinfoLock', 'sdkUserInfoLock', 'sdkRxMessageInfoLock',
    'sdkResourceUploadInfoLock', 'qqMarkdownImageFetchLock',
)
FUNCTION_CONTRACTS = (
    ('get_SDK_bot_info_from_Plugin_bot_info', '(plugin_bot_info)'),
    ('get_SDK_bot_info_from_Event', '(target_event)'),
    ('getTokenNow', '(bot_info: OlivOS.adapter.qqGuild.qqGuildv2SDKCommon.bot_info_T)'),
    ('get_Event_from_SDK', '(target_event)'),
    ('_get_qq_message_content', '(event_data)'),
    ('_get_qq_message_para', '(event_data, bot_hash=None)'),
    ('_get_qq_user_info', '(bot_hash, user_id)'),
    ('_get_qq_user_name_from_cache', '(bot_hash, user_id)'),
    ('_register_qq_user_info_from_mentions',
     '(bot_hash, mentions, chat_type=None, chat_id=None, exclude_ids=None)'),
    ('_qq_group_warm_step', '()'),
    ('_do_qq_group_api_request', '(bot_info, api_obj, req_type, op_key, wait=False)'),
    ('_get_qq_event_dedupe_keys', '(bot_id, event_type, event_data, payload_id=None)'),
    ('_get_qq_rx_message', '(bot_hash, message_id)'),
    ('_make_qq_join_request_flag', '(group_openid, member_openid, join_request_id)'),
    ('_send_channel_multipart', "(bot_info, metadata, data, host, port, route, req_type='POST')"),
    ('get_msgid', '(key: str, max_seq=None, *, source=None)'),
    ('_get_cached_resource_upload', '(cache_key)'),
    ('_cache_resource_upload', '(cache_key, file_info, ttl)'),
    ('init_api_json', '(raw_str)'),
    ('event_action_common._send_qq_api',
     '(target_event, api_obj, chat_type, chat_id, msg_id, event_id, allow_active_fallback=False, '
     'allow_length_fallback=True, passive_route=None, use_passive_pool=False)'),
    ('event_action_common._fetch_markdown_image_with_addresses', '(url, addresses)'),
    ('event_action_common.get_login_info', '(target_event)'),
    ('event_action_common.get_user_info', '(target_event, user_id)'),
    ('event_action_common.delete_message', '(target_event, chat_type, chat_id, message_id)'),
    ('event_action_common.upload_markdown_image', '(target_event, resource)'),
    ('event_action_common._get_resource_upload_parts', '(prepare_obj, file_size)'),
    ('api_templet.do_api', "(self, req_type='POST')"),
    ('api_templet._api_templet__switch_host', '(self)'),
    ('inde_interface.send_qq_message',
     '(self, chat_type, chat_id, message, reply_msg_id=None, quote_msg_id=None, flag_log=True, '
     'remote=False, event_id=None)'),
    ('inde_interface._inde_interface__send_qq_message',
     '(target_event, chat_type, chat_id, message, reply_msg_id=None, quote_msg_id=None, flag_log=True, '
     'event_id=None)'),
)
CLASS_NAMES = (
    'intents_T', 'bot_info_T', 'payload_template', 'payload_template.data_T', 'PAYLOAD',
    'PAYLOAD.rxPacket', 'PAYLOAD.sendIdentify', 'PAYLOAD.sendResume', 'event',
    'api_templet', 'event_action_common', 'inde_interface', 'markdown_tag', 'API_common',
    'API_common.getMe', 'API_common.prepareMediaImage', 'API_common.uploadMediaImage',
    '_QQPassiveRoute', '_InteractionAckPool',
)


def resolve(module, path):
    for part in path.split('.'):
        module = getattr(module, part)
    return module


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError('QQ compatibility tests must not access the network')

    monkeypatch.setattr(requests.sessions.Session, 'request', forbidden)
    monkeypatch.setattr(socket, 'getaddrinfo', forbidden)
    monkeypatch.setattr(socket, 'create_connection', forbidden)
    monkeypatch.setattr(socket.socket, 'connect', forbidden)


@pytest.fixture
def qq():
    import OlivOS
    from OlivOS.adapter.qqGuild import qqGuildv2Store as store

    store.close_db()
    modules = SimpleNamespace(
        common=importlib.import_module(COMMON_MODULE),
        sdk=importlib.import_module(SDK_MODULE),
        group=importlib.import_module('OlivOS.adapter.qqGuild.qqGuildv2SDKGroup'),
        guild=importlib.import_module('OlivOS.adapter.qqGuild.qqGuildv2SDKGuild'),
        guild_private=importlib.import_module('OlivOS.adapter.qqGuild.qqGuildv2SDKGuildPrivate'),
        private=importlib.import_module('OlivOS.adapter.qqGuild.qqGuildv2SDKPrivate'),
        olivos=OlivOS,
    )
    try:
        yield modules
    finally:
        store.close_db()


@pytest.fixture
def target_event(qq):
    from adapter_test_support import make_bot

    bot = make_bot('qqGuildv2SDK')
    return qq.olivos.API.Event(qq.olivos.contentAPI.fake_sdk_event(bot_info=bot, fakename='compat-contract'))


@pytest.fixture
def transport(qq, monkeypatch):
    calls = []

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return SimpleNamespace(text='{"id":"sent-contract","username":"Framework bot"}', status_code=200)

    monkeypatch.setattr(qq.common.req, 'request', request)
    monkeypatch.setattr(qq.common, 'getTokenNow', lambda bot: 'contract-token')
    return calls


@pytest.mark.parametrize('name', GROUP_PRIVATE_HELPERS)
def test_group_keeps_same_private_common_import(qq, name):
    assert getattr(qq.group, name) is getattr(qq.common, name)


@pytest.mark.parametrize('module_name', ['guild', 'guild_private'])
def test_guild_keeps_same_private_multipart_import(qq, module_name):
    assert getattr(qq, module_name)._send_channel_multipart is qq.common._send_channel_multipart


@pytest.mark.parametrize('name', CACHE_NAMES)
def test_sdk_exports_original_common_cache_object(qq, name):
    assert getattr(qq.sdk, name) is getattr(qq.common, name)


@pytest.mark.parametrize('payload_name', ['sendIdentify', 'sendResume'])
def test_payload_reads_reassigned_common_token_helper(qq, monkeypatch, payload_name):
    seen = []
    bot = qq.common.bot_info_T(id=10001, model='public')

    def token(bot_info):
        seen.append(bot_info)
        return 'patched-token'

    monkeypatch.setattr(qq.common, 'getTokenNow', token)
    constructor = getattr(qq.sdk.PAYLOAD, payload_name)
    payload = constructor(bot) if payload_name == 'sendIdentify' else constructor(bot, 'session-contract', 7)
    assert payload.active is True
    assert payload.data.d['token'] == 'QQBot patched-token'
    assert seen == [bot]


def test_api_subclass_keeps_custom_route_and_common_request_globals(qq, monkeypatch, transport):
    class CustomRoute(qq.common.api_templet):
        def __init__(self):
            super().__init__()
            self.bot_info = qq.common.bot_info_T(id=10001, model='public')
            self.host = 'https://framework.example.invalid'
            self.route = '/v2/custom/{contract_id}'
            self.metadata = SimpleNamespace(contract_id='route-contract')
            self.query = {'page': 2, 'cursor': None}
            self.data = SimpleNamespace(content='body-contract', omitted=None)

    token_calls = []
    monkeypatch.setattr(qq.common, 'getTokenNow', lambda bot: token_calls.append(bot) or 'route-token')
    api = CustomRoute()
    assert api.do_api(req_type='PATCH') == '{"id":"sent-contract","username":"Framework bot"}'
    method, url, options = transport[0]
    assert method == 'PATCH'
    assert url == 'https://framework.example.invalid:443/v2/custom/route-contract?page=2'
    assert options['headers']['Authorization'] == 'QQBot route-token'
    assert options['headers']['X-Union-Appid'] == '10001'
    assert json.loads(options['data']) == {'content': 'body-contract'}
    assert token_calls == [api.bot_info]
    assert api.res_code == 200


def test_action_reads_reassigned_common_api_namespace(qq, target_event, transport, monkeypatch):
    instances = []

    class GetMe(qq.common.API_common.getMe):
        def __init__(self, bot_info=None):
            super().__init__(bot_info)
            self.route = '/framework-contract/me'
            instances.append(self)

    class ReplacementAPI(qq.sdk.API):
        getMe = GetMe

    monkeypatch.setattr(qq.common, 'API', ReplacementAPI)
    monkeypatch.setattr(qq.common, 'sdkSelfInfo', {})
    result = qq.sdk.event_action.get_login_info(target_event=target_event)
    assert result['active'] is True
    assert result['data']['name'] == 'Framework bot'
    assert len(instances) == 1
    assert instances[0].res_code == 200
    assert transport[0][1].endswith('/framework-contract/me')


def test_user_cache_reads_reassigned_common_clock(qq, monkeypatch):
    now = [1000.0]
    clock = SimpleNamespace(monotonic=lambda: now[0], time=lambda: now[0] + 10000)
    monkeypatch.setattr(qq.common, 'time', clock)
    monkeypatch.setattr(qq.common, 'sdkUserInfo', {})
    monkeypatch.setattr(qq.common, 'sdkUserInfoLastCleanup', 0.0)
    qq.common._register_qq_user_info_from_mentions('bot-contract', [{'id': 'user-contract', 'username': 'Cached'}])
    record = qq.common._get_qq_user_info('bot-contract', 'user-contract')
    assert record['time_monotonic'] == 1000.0
    assert record['time'] == 11000
    assert qq.common.sdkUserInfoLastCleanup == 1000.0
    now[0] += qq.common._policy.sdkUserInfoTTL
    assert qq.common._get_qq_user_info('bot-contract', 'user-contract') is None
    assert qq.common.sdkUserInfo == {}


def test_event_conversion_uses_patched_common_cache_helper(qq, monkeypatch):
    from adapter_test_support import make_bot, make_sdk_group_event, prepare_sdk

    bot = make_bot('qqGuildv2SDK')
    sdk, network = prepare_sdk('qqGuildv2SDK', bot, monkeypatch)
    sdk_event = make_sdk_group_event('qqGuildv2SDK', sdk, bot, text='conversion-contract')
    sdk_event.payload.data.d['author'].pop('username')
    seen = []
    original = qq.common._get_qq_user_name_from_cache

    def cached_name(bot_hash, user_id):
        seen.append((bot_hash, user_id))
        return original(bot_hash, user_id) or 'Patched cache nickname'

    monkeypatch.setattr(qq.common, '_get_qq_user_name_from_cache', cached_name)
    event = qq.olivos.API.Event(sdk_event)
    assert event.active is True
    assert event.plugin_info['func_type'] == 'group_message'
    assert event.data.message_sdk.get('olivos_string') == 'conversion-contract'
    assert event.data.sender['nickname'] == 'Patched cache nickname'
    assert (bot.hash, '42') in seen
    network.assert_not_called()


def test_staticmethod_patch_on_original_common_class_intercepts_sdk_send(qq, target_event, transport, monkeypatch):
    original = qq.common.event_action_common._send_qq_api
    signature = inspect.signature(original)
    calls = []

    @wraps(original)
    def wrapper(*args, **kwargs):
        bound = signature.bind(*args, **kwargs)
        calls.append(bound.arguments)
        return original(*args, **kwargs)

    monkeypatch.setattr(qq.common.event_action_common, '_send_qq_api', staticmethod(wrapper))
    message = qq.olivos.messageAPI.Message_templet(
        'olivos_para', [qq.olivos.messageAPI.PARA.text('send-contract')])
    result = qq.sdk.event_action.send_qq_msg(
        target_event=target_event, chat_id='group-contract', message=message,
        force_active=True, allow_markdown=False)
    assert result['active'] is True
    assert result['data']['message_ids'] == ['sent-contract']
    assert len(calls) == 1
    assert calls[0]['target_event'] is target_event
    assert calls[0]['chat_type'] == 'qq_group'
    assert json.loads(transport[0][2]['data'])['content'] == 'send-contract'
    assert qq.sdk.event_action._send_qq_api is wrapper
    assert inspect.signature(qq.sdk.event_action._send_qq_api) == signature
    api = qq.sdk.API.sendQQMessage(qq.sdk.get_SDK_bot_info_from_Event(target_event))
    api.metadata.group_openid = 'group-contract'
    api.data.content = 'keyword-contract'
    keyword_result = qq.sdk.event_action._send_qq_api(
        target_event=target_event, api_obj=api, chat_type='qq_group', chat_id='group-contract',
        msg_id=None, event_id=None, allow_active_fallback=False, allow_length_fallback=False,
        passive_route=None, use_passive_pool=False)
    assert keyword_result['active'] is True
    assert len(calls) == 2
    assert calls[1]['allow_length_fallback'] is False


def test_mutating_sdk_cache_is_visible_to_real_common_action(qq, target_event, monkeypatch):
    assert qq.sdk.sdkSelfInfo is qq.common.sdkSelfInfo
    monkeypatch.setitem(qq.sdk.sdkSelfInfo, target_event.bot_info.hash, {
        'id': 'bot-contract', 'username': 'Shared SDK cache',
    })
    result = qq.sdk.event_action.get_login_info(target_event)
    assert result['active'] is True
    assert result['data']['name'] == 'Shared SDK cache'


@pytest.mark.parametrize('cached_name', ['First cache', 'Replacement cache'])
def test_action_reads_reassigned_common_self_cache(qq, target_event, monkeypatch, cached_name):
    replacement = {target_event.bot_info.hash: {'id': 'bot-contract', 'username': cached_name}}
    monkeypatch.setattr(qq.common, 'sdkSelfInfo', replacement)
    result = qq.sdk.event_action.get_login_info(target_event)
    assert result['active'] is True
    assert result['data']['id'] == 'bot-contract'
    assert result['data']['name'] == cached_name
    assert qq.common.sdkSelfInfo is replacement


def test_action_reads_reassigned_common_received_message_cache(qq, target_event, monkeypatch):
    replacement = {}
    monkeypatch.setattr(qq.common, 'sdkRxMessageInfo', replacement)
    monkeypatch.setattr(qq.common, 'sdkRxMessageInfoLastCleanup', 0.0)
    qq.common._register_qq_rx_message(
        target_event.bot_info.hash, 'qq_group', 'group-contract', 'message-contract',
        content='cache-contract', raw_content='raw-contract', timestamp=1000)
    assert (target_event.bot_info.hash, 'message-contract') in replacement
    result = qq.sdk.event_action.get_msg(target_event, 'message-contract')
    assert result['active'] is True
    assert result['data']['message'] == 'cache-contract'
    assert result['data']['raw_message'] == 'raw-contract'


def test_resource_helper_reads_and_writes_reassigned_common_cache(qq, monkeypatch):
    replacement = {}
    now = [1000.0]
    monkeypatch.setattr(qq.common, 'sdkResourceUploadInfo', replacement)
    monkeypatch.setattr(qq.common, 'time', SimpleNamespace(monotonic=lambda: now[0]))
    qq.common._cache_resource_upload('resource-contract', 'file-contract', 60)
    assert replacement['resource-contract']['file_info'] == 'file-contract'
    assert qq.common._get_cached_resource_upload('resource-contract') == 'file-contract'
    now[0] = replacement['resource-contract']['expires_at']
    assert qq.common._get_cached_resource_upload('resource-contract') is None
    assert replacement == {}


@pytest.mark.parametrize('name,expected', [
    ('send_message', True), ('send_qq_message', True), ('create_markdown_message', True),
    ('upload_markdown_image', True), ('get_qq_group_member_cache', True),
    ('_inde_interface__send_qq_message', True), ('framework_missing_api', False),
])
def test_independent_interface_preserves_has_api(qq, target_event, name, expected):
    assert target_event.indeAPI.hasAPI(name) is expected


@pytest.mark.parametrize('method_name,kwargs', [
    ('send_message', {'chat_type': 'qq_group', 'chat_id': 'group-contract', 'message': 'remote-contract'}),
    ('send_qq_message', {'chat_type': 'qq_private', 'chat_id': 'user-contract', 'message': 'remote-contract'}),
    ('delete_message', {'chat_type': 'qq_group', 'chat_id': 'group-contract', 'message_id': 'message-contract'}),
    ('generate_url_link', {'callback_data': 'remote-contract'}),
])
def test_independent_interface_remote_short_circuits(qq, target_event, method_name, kwargs):
    assert getattr(target_event.indeAPI, method_name)(remote=True, **kwargs) is None


@pytest.mark.parametrize('flag_log', [True, False])
def test_independent_interface_keeps_real_callback_logger(qq, target_event, transport, flag_log):
    logs = []
    target_event.log_func = lambda *args: logs.append(args)
    result = target_event.indeAPI.send_qq_message(
        chat_type='qq_group', chat_id='group-contract', message='logged-contract', flag_log=flag_log)
    assert result['active'] is True
    assert len(transport) == 1
    # flag_log 只控制接口的 callbackLogger，底层发送响应日志另有自己的开关。
    callbacks = [log for log in logs if ('qqGuildv2:send_qq_message', 'callback') in log[2]]
    if flag_log:
        assert len(callbacks) == 1
        assert callbacks[0][0] == 2
        assert 'content(logged-contract)' in callbacks[0][1]
    else:
        assert callbacks == []


@pytest.mark.parametrize('path,signature', FUNCTION_CONTRACTS)
def test_original_functions_keep_metadata_and_signature(qq, path, signature):
    function = resolve(qq.common, path)
    assert inspect.isfunction(function)
    qualname = path.replace('_inde_interface__', '__').replace('_api_templet__', '__')
    assert function.__module__ == COMMON_MODULE
    assert function.__qualname__ == qualname
    assert function.__name__ == qualname.rsplit('.', 1)[-1]
    assert str(inspect.signature(function)) == signature
    # wraps 可以令外层看起来兼容，但原函数本身也必须保留元数据。
    original = inspect.unwrap(function)
    assert original.__module__ == COMMON_MODULE
    assert original.__qualname__ == qualname
    assert inspect.signature(original) == inspect.signature(function)


@pytest.mark.parametrize('path', CLASS_NAMES)
def test_original_classes_remain_source_inspectable(qq, path):
    cls = resolve(qq.common, path)
    source = inspect.getsource(cls)
    assert 'class ' + cls.__name__ in source


@pytest.mark.parametrize('path', CLASS_NAMES)
def test_original_classes_keep_module_and_qualname(qq, path):
    cls = resolve(qq.common, path)
    assert inspect.isclass(cls)
    assert cls.__module__ == COMMON_MODULE
    assert cls.__qualname__ == path


@pytest.mark.parametrize('name', [
    '_send_qq_api', '_fetch_markdown_image_with_addresses', 'get_login_info', 'get_msg',
    'get_user_info', 'upload_markdown_image', '_get_resource_upload_parts', 'create_markdown_message',
])
def test_common_class_keeps_original_method_descriptor(qq, name):
    assert type(qq.common.event_action_common.__dict__[name]) is FunctionType
    assert getattr(qq.sdk.event_action, name) is getattr(qq.common.event_action_common, name)


@pytest.mark.parametrize('path', CLASS_NAMES + tuple(path for path, _ in FUNCTION_CONTRACTS if '.' not in path))
def test_original_classes_and_top_level_functions_pickle_to_same_object(qq, path):
    obj = resolve(qq.common, path)
    assert pickle.loads(pickle.dumps(obj, protocol=pickle.HIGHEST_PROTOCOL)) is obj


@pytest.mark.parametrize('name,bases', [
    ('event_action', ('event_action_common', 'event_action_guild', 'event_action_guild_private',
                      'event_action_group', 'event_action_private')),
    ('API', ('API_common', 'API_guild', 'API_guild_private', 'API_group', 'API_private')),
])
def test_sdk_composite_classes_keep_original_mro(qq, name, bases):
    owners = (qq.common, qq.guild, qq.guild_private, qq.group, qq.private)
    cls = getattr(qq.sdk, name)
    expected = tuple(getattr(owner, base) for owner, base in zip(owners, bases))
    assert cls.__bases__ == expected
    assert cls.__mro__ == (cls,) + expected + (object,)
    assert pickle.loads(pickle.dumps(cls)) is cls


@pytest.mark.parametrize('path', ['event_action_common', 'api_templet', 'inde_interface', 'API_common.getMe'])
def test_common_classes_keep_original_direct_bases(qq, path):
    cls = resolve(qq.common, path)
    base = {'inde_interface': qq.olivos.API.inde_interface_T,
            'API_common.getMe': qq.common.api_templet}.get(path, object)
    assert cls.__bases__ == (base,)
    expected = (cls, base, object) if base is not object else (cls, object)
    assert cls.__mro__ == expected


@pytest.mark.parametrize('request_raises', [False, True], ids=['success', 'request-error'])
def test_two_image_fetches_restore_original_resolver_after_lock_contention(qq, monkeypatch, request_raises):
    '''A 已钉住 DNS 时 B 开始等待同一把锁；B 不得捕获 A 的临时 resolver。'''
    a_fetching = threading.Event()
    b_contending = threading.Event()
    errors = []
    results = {}
    observations = {}
    delegated = []
    sentinel = object()

    def original_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
        delegated.append((host, port, family, type, proto, flags))
        return sentinel

    fake_socket = SimpleNamespace(
        getaddrinfo=original_getaddrinfo, AF_INET=socket.AF_INET, AF_INET6=socket.AF_INET6,
        SOCK_STREAM=socket.SOCK_STREAM,
    )

    class ContendedLock:
        def __init__(self):
            self.lock = threading.Lock()

        def __enter__(self):
            if threading.current_thread().name == 'image-fetch-B':
                b_contending.set()
            self.lock.acquire()
            return self

        def __exit__(self, *args):
            self.lock.release()

    def get(url, **kwargs):
        label = 'A' if 'image-a.example.invalid' in url else 'B'
        host = 'image-a.example.invalid' if label == 'A' else 'image-b.example.invalid'
        resolver = fake_socket.getaddrinfo
        observations[label] = resolver(host, 443, type=socket.SOCK_STREAM)
        assert kwargs['allow_redirects'] is False
        assert kwargs['stream'] is True
        assert resolver('unrelated.example.invalid', 443, type=socket.SOCK_STREAM) is sentinel
        if label == 'A':
            a_fetching.set()
            assert b_contending.wait(5), 'B did not reach the fetch lock'
        else:
            # B 不应继续为 A 的域名使用已经失效的临时钉住函数。
            results['delegated_a'] = resolver('image-a.example.invalid', 443, type=socket.SOCK_STREAM)
        if request_raises:
            raise RuntimeError('offline image request failure')
        return label

    monkeypatch.setattr(qq.common, 'socket', fake_socket)
    monkeypatch.setattr(qq.common, 'req', SimpleNamespace(get=get))
    monkeypatch.setattr(qq.common, 'qqMarkdownImageFetchLock', ContendedLock())

    def fetch(label, address):
        try:
            url = 'https://image-%s.example.invalid/image.png' % label.lower()
            results[label] = qq.sdk.event_action._fetch_markdown_image_with_addresses(url, [address])
        except Exception as exc:
            errors.append((label, exc))

    a = threading.Thread(target=fetch, args=('A', '8.8.8.8'), name='image-fetch-A', daemon=True)
    b = threading.Thread(target=fetch, args=('B', '1.1.1.1'), name='image-fetch-B', daemon=True)
    a.start()
    try:
        assert a_fetching.wait(5), 'A did not install the pinned resolver: %r' % errors
        b.start()
    finally:
        # 即使测试前置断言失败也释放 A，不能遗留运行线程或真实 socket 补丁。
        if b.ident is None:
            b_contending.set()
        a.join(5)
        if b.ident is not None:
            b.join(5)
    assert not a.is_alive() and not b.is_alive(), 'image fetch threads did not finish'
    if request_raises:
        assert len(errors) == 2
        assert all(isinstance(exc, RuntimeError) for _, exc in errors)
    else:
        assert errors == []
        assert results['A'] == 'A' and results['B'] == 'B'
    assert observations['A'][0][4] == ('8.8.8.8', 443)
    assert observations['B'][0][4] == ('1.1.1.1', 443)
    assert delegated
    assert fake_socket.getaddrinfo is original_getaddrinfo, 'B restored A\'s temporary DNS resolver'
    assert results['delegated_a'] is sentinel


@pytest.mark.parametrize('failure', ['invalid-length', 'stream-error'])
def test_remote_image_read_closes_response_on_failure(qq, target_event, monkeypatch, failure):
    closed = []

    def stream(size):
        raise RuntimeError('offline stream failure')

    response = SimpleNamespace(
        status_code=200,
        headers={'Content-Length': 'invalid'} if failure == 'invalid-length' else {},
        iter_content=stream,
        close=lambda: closed.append(True),
    )
    monkeypatch.setattr(qq.common.req, 'get', lambda *args, **kwargs: response)
    monkeypatch.setattr(qq.common.socket, 'getaddrinfo', lambda *args, **kwargs: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('8.8.8.8', 443)),
    ])
    image, uploaded, error = qq.sdk.event_action._read_markdown_image(
        target_event, 'https://image.example.invalid/image.png')
    assert image is None and uploaded is None
    assert error
    assert closed == [True]


@pytest.mark.parametrize('first', ['qqGuildv2SDKCommon', 'qqGuildv2SDKGroup', 'qqGuildv2SDKGuild', 'qqGuildv2SDK'])
def test_adapter_cold_import_keeps_legacy_runtime_bindings(qq, tmp_path, first):
    # 新解释器中验证 import 顺序，不清除当前 pytest 进程的 sys.modules。
    script = '''
import importlib
import pickle
import socket
import sys

def offline(*args, **kwargs):
    raise AssertionError('cold import attempted network access')

socket.getaddrinfo = offline
socket.socket.connect = offline
import requests
requests.sessions.Session.request = offline
first = importlib.import_module('OlivOS.adapter.qqGuild.' + sys.argv[1])
common = importlib.import_module('OlivOS.adapter.qqGuild.qqGuildv2SDKCommon')
sdk = importlib.import_module('OlivOS.adapter.qqGuild.qqGuildv2SDK')
group = importlib.import_module('OlivOS.adapter.qqGuild.qqGuildv2SDKGroup')
guild = importlib.import_module('OlivOS.adapter.qqGuild.qqGuildv2SDKGuild')
assert common.API is sdk.API
assert common.event_action is sdk.event_action
assert group._parse_qq_join_request_flag is common._parse_qq_join_request_flag
assert guild._send_channel_multipart is common._send_channel_multipart
assert sdk.sdkUserInfo is common.sdkUserInfo
assert sdk.sdkRxMessageInfo is common.sdkRxMessageInfo
assert pickle.loads(pickle.dumps(common.get_Event_from_SDK)) is common.get_Event_from_SDK
assert common.event_action_common.__bases__ == (object,)
'''
    env = os.environ.copy()
    repo = str(Path(__file__).resolve().parents[1])
    env['PYTHONPATH'] = repo + os.pathsep + env.get('PYTHONPATH', '')
    completed = subprocess.run(
        [sys.executable, '-B', '-c', script, first], cwd=tmp_path, env=env,
        capture_output=True, text=True, timeout=60)
    assert completed.returncode == 0, completed.stdout + completed.stderr
