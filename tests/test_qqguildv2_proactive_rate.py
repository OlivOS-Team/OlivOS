'''QQ 主动消息在实际 HTTP 请求前进行限流的离线回归。'''

import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import OlivOS
from OlivOS.adapter.qqGuild import qqGuildv2SDKCommon as common
from OlivOS.adapter.qqGuild.qqGuildv2ProactiveRate import ProactiveRateLimiter


SDK = OlivOS.qqGuildv2SDK
ACTION = SDK.event_action
TEXT = OlivOS.messageAPI.Message_templet('olivos_string', 'hello')


@pytest.fixture
def transport(monkeypatch):
    clock = SimpleNamespace(now=0)
    monkeypatch.setattr(common, '_qq_proactive_rate', ProactiveRateLimiter(lambda: clock.now))
    monkeypatch.setattr(common, 'getTokenNow', lambda _: 'offline')
    request = Mock(return_value=SimpleNamespace(status_code=200, text='{"id": "sent"}'))
    monkeypatch.setattr(common.req, 'request', request)
    return clock, request


def event(app_id, certified=None):
    bot = OlivOS.API.bot_info_T(
        id=app_id, platform_sdk='qqGuildv2_link', platform_platform='qqGuild', platform_model='public',
    )
    if certified is not None:
        bot.extends['qq_proactive_certified'] = certified
    return SimpleNamespace(bot_info=bot, log_func=None)


@pytest.mark.parametrize('certified,limit', [(None, 30), (True, 60), ('true', 30)])
def test_group_bot_minute_limit_is_shared_across_recipients(transport, certified, limit):
    clock, request = transport
    target = event(1, certified)
    for i in range(limit):
        assert ACTION.send_qq_msg(target, f'g-{i}', TEXT, force_active=True)['active']
    blocked = ACTION.create_markdown_message(target, 'qq_group', 'new-group', {'content': '# 标题'})
    assert not blocked['active']
    assert blocked['data']['rate_limit_scope'] == 'bot_minute'
    assert blocked['data']['retry_after'] == 60
    assert blocked['data']['http_status'] is None
    assert request.call_count == limit
    assert ACTION.send_qq_msg(event(2), 'new-group', TEXT, force_active=True)['active']
    assert ACTION.send_qq_msg(target, 'new-group', TEXT, force_active=True, flag_direct=True)['active']
    clock.now = 60
    assert ACTION.send_qq_msg(target, 'new-group', TEXT, force_active=True)['active']


@pytest.mark.parametrize('certified,limit', [(False, 5), (True, 10)])
def test_private_bot_second_and_minute_limits(transport, certified, limit):
    clock, request = transport
    target = event(1, certified)

    def send(i):
        return ACTION.create_markdown_message(
            target, 'qq_private', f'u-{i}', {'content': '# 标题'}, force_active=True,
        )

    for i in range(limit):
        assert send(i)['active']
    assert send('blocked')['data']['rate_limit_scope'] == 'bot_second'
    assert request.call_count == limit
    for second in range(1, 7):
        clock.now = second
        for i in range(limit):
            result = send(f'{second}-{i}')
            if not certified and second == 6:
                assert result['data']['rate_limit_scope'] == 'bot_minute'
            else:
                assert result['active']
    assert request.call_count == (70 if certified else 30)


def test_recipient_limit_is_atomic_and_passive_requests_use_no_active_quota(transport):
    _, request = transport
    target = event(1)
    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(
            lambda _: ACTION.create_markdown_message(target, 'qq_group', 'g', {'content': 'x'}, force_active=True),
            range(24),
        ))
    assert sum(result['active'] for result in results) == request.call_count == 20
    assert all(result['data']['rate_limit_scope'] == 'recipient_minute' for result in results if not result['active'])
    for credential in ({'msg_id': 'incoming'}, {'event_id': 'button-event'}):
        assert ACTION.create_markdown_message(target, 'qq_group', 'g', {'content': 'x'}, **credential)['active']
        assert json.loads(request.call_args.kwargs['data']).items() >= credential.items()
    assert ACTION.send_qq_msg(target, 'another-group', TEXT, force_active=True)['active']


def test_recipient_day_rolls_from_first_send_not_process_uptime():
    clock = SimpleNamespace(now=1200)
    limiter = ProactiveRateLimiter(lambda: clock.now)
    for i in range(1000):
        clock.now = 1200 + i * 4
        assert limiter.reserve(1, 'qq_group', 'g', False) is None
    clock.now = 1200 + 86400 - 1
    assert limiter.reserve(1, 'qq_group', 'g', False) == ('recipient_day', 1)
    assert limiter.reserve(1, 'qq_group', 'other', False) is None
    clock.now += 1
    assert limiter.reserve(1, 'qq_group', 'g', False) is None


def test_expired_passive_credential_cannot_bypass_active_limit(transport):
    _, request = transport
    target = event(1)
    for _ in range(20):
        assert ACTION.send_qq_msg(target, 'g', TEXT, force_active=True)['active']
    request.return_value = SimpleNamespace(status_code=400, text='{"code": 40034025}')
    result = ACTION.create_markdown_message(target, 'qq_group', 'g', {'content': 'x'}, event_id='clicked')
    assert not result['active']
    assert result['data']['rate_limit_scope'] == 'recipient_minute'
    assert result['data']['passive_fallback']['passive_result']['data']['error_code'] == 40034025
    assert request.call_count == 21
    assert json.loads(request.call_args.kwargs['data'])['event_id'] == 'clicked'


@pytest.mark.parametrize('local_rejection', [False, True], ids=['qq-error', 'local-limit'])
@pytest.mark.parametrize('mode', ['explicit', 'mixed'])
def test_markdown_rate_limit_cleans_assets_without_plain_resend(transport, monkeypatch, local_rejection, mode):
    _, request = transport
    target = event(1)
    uploaded = [{'image_id': 'asset'}]
    monkeypatch.setattr(ACTION, '_upload_markdown_images', lambda *_: (
        {'image_0': '![cover](qqbot-media://example)'}, uploaded, None,
    ))
    cleanup = Mock()
    monkeypatch.setattr(ACTION, '_delete_markdown_images', cleanup)
    if local_rejection:
        for _ in range(20):
            assert ACTION.send_qq_msg(target, 'g', TEXT, force_active=True)['active']
        request.reset_mock()
    else:
        request.return_value = SimpleNamespace(status_code=400, text='{"err_code": "40034100"}')
    if mode == 'explicit':
        result = ACTION.create_markdown_message(
            target, 'qq_group', 'g', {'content': '内容 {{image_0}}'}, local_images={'image_0': 'cover.png'},
        )
    else:
        message = OlivOS.messageAPI.Message_templet('olivos_para', [
            OlivOS.messageAPI.PARA.text('内容'), OlivOS.messageAPI.PARA.image('cover.png'),
        ])
        result = ACTION.send_qq_msg(target, 'g', message)
    assert not result['active'] and result['data']['rate_limited']
    assert request.call_count == (0 if local_rejection else 1)
    if not local_rejection:
        assert result['data']['error_code'] == 40034100
    cleanup.assert_called_once_with(target, uploaded)


def test_media_upload_only_counts_when_it_also_sends(transport):
    _, request = transport
    target = event(1)
    bot = common.get_SDK_bot_info_from_Event(target)
    request.return_value = SimpleNamespace(status_code=200, text='{"file_info":"media"}')
    upload = SDK.API.setResourcePictureUpload(bot)
    upload.metadata.openid = 'g'
    upload.data.url = 'https://example.invalid/file'
    upload.data.srv_send_msg = True
    assert upload.do_api() is not None
    for _ in range(19):
        assert ACTION.send_qq_msg(target, 'g', TEXT, force_active=True)['active']
    assert not ACTION.send_qq_msg(target, 'g', TEXT, force_active=True)['active']
    assert upload.do_api() is None
    assert request.call_count == 20
    upload.data.srv_send_msg = False
    assert upload.do_api() is not None
    assert request.call_count == 21


def test_local_file_does_not_start_chunked_upload_after_rate_rejection(transport, monkeypatch):
    _, request = transport
    target = event(1)
    monkeypatch.setattr(ACTION, '_get_local_resource_data', lambda *_: b'test-file')
    request.return_value = SimpleNamespace(status_code=400, text='{"code": 40034100}')
    result = ACTION.upload_group_file(target, 'g', 'file.txt', 'file.txt')
    assert not result['active']
    request.assert_called_once()
    assert request.call_args.args[1].endswith('/v2/groups/g/files')


def test_active_retry_must_reserve_its_own_slot(transport, monkeypatch):
    _, request = transport
    target = event(1)
    for _ in range(19):
        assert ACTION.send_qq_msg(target, 'g', TEXT, force_active=True)['active']
    request.return_value = SimpleNamespace(status_code=400, text='{"code": 40054007}')
    monkeypatch.setattr(common, 'qqSendRetryDelays', (0,))
    result = ACTION.create_markdown_message(target, 'qq_group', 'g', {'content': 'x'}, force_active=True)
    assert not result['active']
    assert result['data']['rate_limit_scope'] == 'recipient_minute'
    assert result['data']['send_retry']['first_error_code'] == 40054007
    assert request.call_count == 20
