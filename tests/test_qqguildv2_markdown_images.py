"""QQ API V2 Markdown local-image upload and cleanup behavior."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import OlivOS
from OlivOS.adapter.qqGuild import qqGuildv2Policy as _policy
from OlivOS.adapter.qqGuild import qqGuildv2SDKCommon as common


SDK = OlivOS.qqGuildv2SDK


def _target_event():
    bot = OlivOS.API.bot_info_T(
        id=10001,
        platform_sdk='qqGuildv2_link',
        platform_platform='qqGuild',
        platform_model='public'
    )
    return SimpleNamespace(bot_info=bot, log_func=None)


def _target_event_with_logger(logs):
    event = _target_event()
    event.log_func = lambda level, msg, segments: logs.append((level, msg, segments))
    event.getBotIDStr = lambda: 'qqGuild|10001'
    return event


def test_local_markdown_images_deduplicate_by_content(monkeypatch):
    image = {
        'bytes': b'image', 'file_name': 'image.png', 'content_type': 'image/png',
        'width': 20, 'height': 10, 'md5': 'a', 'sha1': 'b', 'sha256': 'same'
    }
    read = Mock(return_value=(image, None, None))
    upload = Mock(return_value=({'image_id': 'id-1', 'url': 'qqbot-media://image/v1/t'}, None))
    monkeypatch.setattr(SDK.event_action, '_read_markdown_image', read)
    monkeypatch.setattr(SDK.event_action, '_upload_markdown_image', upload)

    replacements, uploaded, error = SDK.event_action._upload_markdown_images(
        _target_event(), {'cover': 'cover.png', 'copy': 'copy.png'}
    )

    assert error is None
    assert upload.call_count == 1
    assert replacements['cover'] == '![cover #20px #10px](qqbot-media://image/v1/t)'
    assert replacements['copy'] == '![copy #20px #10px](qqbot-media://image/v1/t)'
    assert len(uploaded) == 1


def test_mixed_message_sends_markdown_then_cleans_up(monkeypatch):
    uploaded = [{'image_id': 'id-1', 'url': 'qqbot-media://image/v1/t'}]
    monkeypatch.setattr(
        SDK.event_action,
        '_upload_markdown_images',
        Mock(return_value=(
            {'image_0': '![image #20px #10px](qqbot-media://image/v1/t)'},
            uploaded,
            None
        ))
    )
    delete = Mock()
    monkeypatch.setattr(SDK.event_action, '_delete_markdown_images', delete)
    send = Mock(return_value={'active': True, 'data': {'http_status': 200}})
    monkeypatch.setattr(SDK.event_action, 'create_markdown_message', send)
    message = OlivOS.messageAPI.Message_templet('olivos_para', [
        OlivOS.messageAPI.PARA.text('before '),
        OlivOS.messageAPI.PARA.image('images/a.png'),
        OlivOS.messageAPI.PARA.text(' after')
    ])

    result, error = SDK.event_action._send_markdown_mixed_message(
        _target_event(), 'qq_group', 'group', message
    )

    assert result['active'] is True
    assert error is None
    markdown = send.call_args.args[3]['content']
    assert markdown == 'before ![image #20px #10px](qqbot-media://image/v1/t) after'
    delete.assert_called_once_with(send.call_args.args[0], uploaded)


def test_uncertain_markdown_send_keeps_uploaded_assets(monkeypatch):
    uploaded = [{'image_id': 'id-1', 'url': 'qqbot-media://image/v1/t'}]
    monkeypatch.setattr(
        SDK.event_action,
        '_upload_markdown_images',
        Mock(return_value=({'image_0': '![image](qqbot-media://image/v1/t)'}, uploaded, None))
    )
    delete = Mock()
    monkeypatch.setattr(SDK.event_action, '_delete_markdown_images', delete)
    monkeypatch.setattr(
        SDK.event_action,
        'create_markdown_message',
        Mock(return_value={'active': False, 'data': {'http_status': None}})
    )
    message = OlivOS.messageAPI.Message_templet('olivos_para', [
        OlivOS.messageAPI.PARA.text('text'),
        OlivOS.messageAPI.PARA.image('images/a.png')
    ])

    SDK.event_action._send_markdown_mixed_message(
        _target_event(), 'qq_group', 'group', message
    )

    delete.assert_not_called()


def test_manual_markdown_upload_failure_falls_back_to_image_message(monkeypatch):
    target = _target_event()
    monkeypatch.setattr(
        SDK.event_action,
        '_upload_markdown_images',
        Mock(return_value=(None, [], 'cover: 图片超过 10MB 素材上限'))
    )
    send = Mock(return_value={'active': True, 'data': {'message_ids': ['fallback-id']}})
    monkeypatch.setattr(SDK.event_action, 'send_qq_msg', send)

    result = SDK.event_action.create_markdown_message(
        target,
        'qq_group',
        'group',
        {'content': '# Report\n{{cover}}'},
        msg_id='reply-id',
        local_images={'cover': 'reports/cover.png'}
    )

    assert result['active'] is True
    assert result['data']['markdown_fallback'].startswith('cover: 图片超过')
    message = send.call_args.args[2]
    assert isinstance(message.data[0], OlivOS.messageAPI.PARA.text)
    assert message.data[0].data['text'] == '# Report\n'
    assert isinstance(message.data[1], OlivOS.messageAPI.PARA.image)
    assert message.data[1].data['file'] == 'reports/cover.png'
    assert send.call_args.kwargs['allow_markdown'] is False


def test_manual_markdown_rejection_cleans_assets_and_falls_back(monkeypatch):
    target = _target_event()
    uploaded = [{'image_id': 'id-1', 'url': 'qqbot-media://image/v1/t'}]
    monkeypatch.setattr(
        SDK.event_action,
        '_upload_markdown_images',
        Mock(return_value=(
            {'cover': '![cover](qqbot-media://image/v1/t)'},
            uploaded,
            None
        ))
    )
    cleanup = Mock()
    monkeypatch.setattr(SDK.event_action, '_delete_markdown_images', cleanup)
    monkeypatch.setattr(
        SDK.event_action,
        '_send_qq_api',
        Mock(return_value={
            'active': False,
            'data': {'http_status': 400, 'error': 'rejected'}
        })
    )
    fallback = Mock(return_value={'active': True, 'data': {'message_ids': ['fallback']}})
    monkeypatch.setattr(SDK.event_action, 'send_qq_msg', fallback)

    result = SDK.event_action.create_markdown_message(
        target,
        'qq_group',
        'group',
        {'content': '{{cover}}'},
        local_images={'cover': 'cover.png'}
    )

    assert result['active'] is True
    cleanup.assert_called_once_with(target, uploaded)
    assert fallback.call_args.kwargs['allow_markdown'] is False


def test_generated_markers_do_not_replace_matching_literal_text(monkeypatch):
    monkeypatch.setattr(
        SDK.event_action,
        '_upload_markdown_images',
        Mock(return_value=(
            {'image_0': '![image #20px #10px](qqbot-media://image/v1/t)'},
            [],
            None
        ))
    )
    send = Mock(return_value={'active': False, 'data': {'http_status': None}})
    monkeypatch.setattr(SDK.event_action, 'create_markdown_message', send)
    message = OlivOS.messageAPI.Message_templet('olivos_para', [
        OlivOS.messageAPI.PARA.text('literal {{image_0}} '),
        OlivOS.messageAPI.PARA.image('images/a.png')
    ])

    SDK.event_action._send_markdown_mixed_message(
        _target_event(), 'qq_group', 'group', message
    )

    content = send.call_args.args[3]['content']
    assert content.startswith('literal {{image_0}} ')
    assert content.endswith('![image #20px #10px](qqbot-media://image/v1/t)')


def test_mixed_markdown_keeps_skill_check_brackets(monkeypatch):
    monkeypatch.setattr(
        SDK.event_action,
        '_upload_markdown_images',
        Mock(return_value=(
            {'image_0': '![image #20px #10px](qqbot-media://image/v1/t)'},
            [],
            None
        ))
    )
    send = Mock(return_value={'active': True, 'data': {'http_status': 200}})
    monkeypatch.setattr(SDK.event_action, 'create_markdown_message', send)
    monkeypatch.setattr(SDK.event_action, '_delete_markdown_images', Mock())
    message = OlivOS.messageAPI.Message_templet('olivos_para', [
        OlivOS.messageAPI.PARA.text('[Desom]进行技能[50]检定: 1D100=53/50 失败。'),
        OlivOS.messageAPI.PARA.image('images/a.png')
    ])

    SDK.event_action._send_markdown_mixed_message(
        _target_event(), 'qq_group', 'group', message
    )

    content = send.call_args.args[3]['content']
    assert content.startswith('[Desom]进行技能[50]检定')
    assert r'\[' not in content
    assert '![image #20px #10px](qqbot-media://image/v1/t)' in content


def test_remote_markdown_image_rejects_private_network_targets(monkeypatch):
    request = Mock(side_effect=AssertionError('private URL must not be fetched'))
    monkeypatch.setattr(common.req, 'get', request)
    monkeypatch.setattr(
        SDK.event_action,
        '_validate_public_image_url',
        Mock(side_effect=ValueError('图片 URL 必须解析到公网地址'))
    )

    image, _, error = SDK.event_action._read_markdown_image(
        _target_event(), 'http://127.0.0.1/private.png'
    )

    assert image is None
    assert '公网地址' in error
    request.assert_not_called()


def test_remote_markdown_image_download_stops_at_size_limit(monkeypatch):
    monkeypatch.setattr(SDK.event_action, '_validate_public_image_url', Mock())
    response = SimpleNamespace(
        status_code=200,
        headers={},
        iter_content=Mock(return_value=[b'x' * (10 * 1024 * 1024 + 1)]),
        close=Mock()
    )
    request = Mock(return_value=response)
    monkeypatch.setattr(common.req, 'get', request)
    # 不依赖真实 DNS：下载走"解析→校验→钉住解析"流程，这里直接给出合法解析结果。
    monkeypatch.setattr(
        SDK.event_action,
        '_resolve_public_image_addresses',
        Mock(return_value=['203.0.113.10'])
    )

    image, _, error = SDK.event_action._read_markdown_image(
        _target_event(), 'https://example.invalid/large.png'
    )

    assert image is None
    assert '10MB' in error
    response.close.assert_called_once()
    assert request.call_args.kwargs['stream'] is True
    assert request.call_args.kwargs['allow_redirects'] is False
    assert request.call_args.kwargs['timeout'] == (5.0, 60.0)


def test_mixed_markdown_with_reply_sends_markdown_with_quote(monkeypatch):
    """带 reply 段的图文消息仍然走 Markdown，并把 reply 里的 id 透传给 quote_msg_id。"""
    uploaded = [{'image_id': 'id-1', 'url': 'qqbot-media://image/v1/t'}]
    upload = Mock(return_value=(
        {'image_0': '![image #20px #10px](qqbot-media://image/v1/t)'},
        uploaded,
        None
    ))
    monkeypatch.setattr(SDK.event_action, '_upload_markdown_images', upload)
    delete = Mock()
    monkeypatch.setattr(SDK.event_action, '_delete_markdown_images', delete)
    send = Mock(return_value={'active': True, 'data': {'http_status': 200}})
    monkeypatch.setattr(SDK.event_action, 'create_markdown_message', send)
    message = OlivOS.messageAPI.Message_templet('olivos_para', [
        OlivOS.messageAPI.PARA.reply('ROBOT1.0_quote'),
        OlivOS.messageAPI.PARA.image('https://i0.hdslb.com/cover.jpg'),
        OlivOS.messageAPI.PARA.text('BV号：BV184JQ6LEW9')
    ])

    result, error = SDK.event_action._send_markdown_mixed_message(
        _target_event(), 'qq_group', 'group', message
    )

    assert error is None
    assert result['active'] is True
    upload.assert_called_once()
    send.assert_called_once()
    assert send.call_args.kwargs['quote_msg_id'] == 'ROBOT1.0_quote'
    assert send.call_args.args[3]['content'] == (
        '![image #20px #10px](qqbot-media://image/v1/t)BV号：BV184JQ6LEW9'
    )
    delete.assert_called_once_with(send.call_args.args[0], uploaded)


def test_mixed_markdown_rejects_real_media_segments_with_type_name(monkeypatch):
    """视频/语音/文件这类 Markdown 表达不了的段仍然回退，并在错误里点出段类型。"""
    message = OlivOS.messageAPI.Message_templet('olivos_para', [
        OlivOS.messageAPI.PARA.text('text'),
        OlivOS.messageAPI.PARA.video('https://example.com/a.mp4'),
        OlivOS.messageAPI.PARA.image('images/a.png')
    ])

    result, error = SDK.event_action._send_markdown_mixed_message(
        _target_event(), 'qq_group', 'group', message
    )

    assert result is None
    assert '不支持的媒体段' in error
    assert 'video' in error


def test_force_active_mixed_message_does_not_reuse_passive_ids(monkeypatch):
    call = Mock(return_value=({'active': True, 'data': {}}, None))
    monkeypatch.setattr(SDK.event_action, '_send_markdown_mixed_message', call)
    message = OlivOS.messageAPI.Message_templet('olivos_para', [
        OlivOS.messageAPI.PARA.text('text'),
        OlivOS.messageAPI.PARA.image('image.png')
    ])

    result = SDK.event_action.send_qq_msg(
        _target_event(),
        'group',
        message,
        reply_msg_id='stale-reply-id',
        force_active=True
    )

    assert result['active'] is True
    assert call.call_args.kwargs['reply_msg_id'] is None
    assert call.call_args.kwargs['event_id'] is None
    assert call.call_args.kwargs['force_active'] is True


def test_force_active_conflicts_with_msg_id_even_without_local_images():
    """互斥校验不限定 local_images：不带本地图也必须报错，不能静默丢弃 msg_id。"""
    result = SDK.event_action.create_markdown_message(
        _target_event(),
        'qq_group',
        'group',
        {'content': 'hello'},
        msg_id='reply-id',
        force_active=True
    )

    assert result['data']['error'] == 'force_active cannot be combined with msg_id or event_id'


def test_media_upload_error_log_includes_platform_code_and_message():
    api = SimpleNamespace(
        res_code=400,
        res='{"code":40035007,"message":"图片数量超过上限"}'
    )

    error = SDK.event_action._format_markdown_image_api_failure('prepare', api)

    assert error.startswith('图片申请上传失败: HTTP 400 响应:')
    assert '40035007' in error
    assert '图片数量超过上限' in error


def test_complete_retries_platform_internal_error(monkeypatch):
    monkeypatch.setattr(common.time, 'sleep', Mock())

    class FakePrepare:
        def __init__(self, bot_info=None):
            self.data = SimpleNamespace(
                file_name=None, file_size=None, content_type=None, md5=None, sha1=None
            )
            self.res_code = 200
            self.res = json.dumps({
                'upload_id': 'u1',
                'presigned_url': 'https://cos.example.invalid/x'
            })

        def do_api(self, req_type='POST'):
            return self.res

    class FakeUpload:
        def __init__(self, *args, **kwargs):
            self.res_code = 200
            self.res = ''
            self.res_headers = {'ETag': '"%s"' % ('a' * 32)}

        def do_api(self, req_type='PUT'):
            return self.res

    class FakeComplete:
        calls = 0

        def __init__(self, bot_info=None):
            self.data = SimpleNamespace(upload_id=None, md5=None)
            self.res_code = None
            self.res = None

        def do_api(self, req_type='POST'):
            FakeComplete.calls += 1
            if FakeComplete.calls == 1:
                self.res_code = 400
                self.res = json.dumps({'code': 40035006, 'message': '服务端内部错误'})
            else:
                self.res_code = 200
                self.res = json.dumps({
                    'image_id': 'id-1',
                    'url': 'qqbot-media://image/v1/t'
                })
            return self.res

    monkeypatch.setattr(SDK.API, 'prepareMediaImage', FakePrepare)
    monkeypatch.setattr(SDK.API, 'uploadMediaImage', FakeUpload)
    monkeypatch.setattr(SDK.API, 'completeMediaImage', FakeComplete)

    uploaded, error = SDK.event_action._upload_markdown_image(
        _target_event(),
        {
            'bytes': b'image', 'file_name': 'image.png', 'content_type': 'image/png',
            'width': 20, 'height': 10, 'md5': 'a' * 32, 'sha1': 'b' * 40
        }
    )

    assert error is None
    assert uploaded['image_id'] == 'id-1'
    assert FakeComplete.calls == 2
    common.time.sleep.assert_called_once()


def test_upload_5xx_restarts_pipeline_with_new_prepare(monkeypatch):
    """直传 5xx 后预签名 URL 已被消耗，必须整段重跑并以新 upload_id 完成。"""
    monkeypatch.setattr(common.time, 'sleep', Mock())

    class FakePrepare:
        calls = 0

        def __init__(self, bot_info=None):
            self.data = SimpleNamespace(
                file_name=None, file_size=None, content_type=None, md5=None, sha1=None
            )
            self.res_code = 200

        def do_api(self, req_type='POST'):
            FakePrepare.calls += 1
            self.res = json.dumps({
                'upload_id': 'u%d' % FakePrepare.calls,
                'presigned_url': 'https://cos.example.invalid/x'
            })
            return self.res

    class FakeUpload:
        calls = 0

        def __init__(self, url=None, content_type=None, file_data=None):
            self.res_code = None
            self.res = ''
            self.res_headers = {'ETag': '"%s"' % ('a' * 32)}

        def do_api(self, req_type='PUT'):
            FakeUpload.calls += 1
            if FakeUpload.calls == 1:
                # 第一次直传服务端内部错误（可重试）。
                self.res_code = 502
                self.res = 'upstream error'
            else:
                self.res_code = 200
            return self.res

    class FakeComplete:
        submitted_upload_ids = []

        def __init__(self, bot_info=None):
            self.data = SimpleNamespace(upload_id=None, md5=None)
            self.res_code = 200
            self.res = json.dumps({'image_id': 'id-1', 'url': 'qqbot-media://image/v1/t'})

        def do_api(self, req_type='POST'):
            FakeComplete.submitted_upload_ids.append(self.data.upload_id)
            return self.res

    monkeypatch.setattr(SDK.API, 'prepareMediaImage', FakePrepare)
    monkeypatch.setattr(SDK.API, 'uploadMediaImage', FakeUpload)
    monkeypatch.setattr(SDK.API, 'completeMediaImage', FakeComplete)

    uploaded, error = SDK.event_action._upload_markdown_image(
        _target_event(),
        {
            'bytes': b'image', 'file_name': 'image.png', 'content_type': 'image/png',
            'width': 20, 'height': 10, 'md5': 'a' * 32, 'sha1': 'b' * 40
        }
    )

    assert error is None
    assert uploaded['image_id'] == 'id-1'
    # 整段重跑：prepare 两次，complete 用的是第二轮的新 upload_id。
    assert FakePrepare.calls == 2
    assert FakeUpload.calls == 2
    assert FakeComplete.submitted_upload_ids == ['u2']


def test_complete_md5_mismatch_restarts_pipeline_with_new_upload_id(monkeypatch):
    """complete 报 40035003（md5 比对失败）时单步重试无意义，整段重跑换新任务。"""
    monkeypatch.setattr(common.time, 'sleep', Mock())

    class FakePrepare:
        calls = 0

        def __init__(self, bot_info=None):
            self.data = SimpleNamespace(
                file_name=None, file_size=None, content_type=None, md5=None, sha1=None
            )
            self.res_code = 200

        def do_api(self, req_type='POST'):
            FakePrepare.calls += 1
            self.res = json.dumps({
                'upload_id': 'u%d' % FakePrepare.calls,
                'presigned_url': 'https://cos.example.invalid/x'
            })
            return self.res

    class FakeUpload:
        def __init__(self, url=None, content_type=None, file_data=None):
            self.res_code = 200
            self.res = ''
            self.res_headers = {'ETag': '"%s"' % ('a' * 32)}

        def do_api(self, req_type='PUT'):
            return self.res

    class FakeComplete:
        calls = 0

        def __init__(self, bot_info=None):
            self.data = SimpleNamespace(upload_id=None, md5=None)
            self.res_code = None
            self.res = None

        def do_api(self, req_type='POST'):
            FakeComplete.calls += 1
            if FakeComplete.calls == 1:
                self.res_code = 400
                self.res = json.dumps({'code': 40035003, 'message': 'MD5 校验失败'})
            else:
                self.res_code = 200
                self.res = json.dumps({'image_id': 'id-1', 'url': 'qqbot-media://image/v1/t'})
            return self.res

    monkeypatch.setattr(SDK.API, 'prepareMediaImage', FakePrepare)
    monkeypatch.setattr(SDK.API, 'uploadMediaImage', FakeUpload)
    monkeypatch.setattr(SDK.API, 'completeMediaImage', FakeComplete)

    uploaded, error = SDK.event_action._upload_markdown_image(
        _target_event(),
        {
            'bytes': b'image', 'file_name': 'image.png', 'content_type': 'image/png',
            'width': 20, 'height': 10, 'md5': 'a' * 32, 'sha1': 'b' * 40
        }
    )

    assert error is None
    assert uploaded['image_id'] == 'id-1'
    assert FakePrepare.calls == 2


def test_upload_pipeline_gives_up_after_retry_budget(monkeypatch):
    """持续 5xx 时按重试预算止损，最终返回失败原因；prepare 只跑整段两次。"""
    monkeypatch.setattr(common.time, 'sleep', Mock())
    # 预算收紧，避免真实等待。
    monkeypatch.setattr(_policy, 'qqMediaImageApiRetryBudget', 0.05)

    class FakePrepare:
        calls = 0

        def __init__(self, bot_info=None):
            self.data = SimpleNamespace(
                file_name=None, file_size=None, content_type=None, md5=None, sha1=None
            )
            self.res_code = 200

        def do_api(self, req_type='POST'):
            FakePrepare.calls += 1
            self.res = json.dumps({
                'upload_id': 'u%d' % FakePrepare.calls,
                'presigned_url': 'https://cos.example.invalid/x'
            })
            return self.res

    class FakeUpload:
        def __init__(self, url=None, content_type=None, file_data=None):
            self.res_code = 500
            self.res = 'server error'
            self.res_headers = {}

        def do_api(self, req_type='PUT'):
            return self.res

    monkeypatch.setattr(SDK.API, 'prepareMediaImage', FakePrepare)
    monkeypatch.setattr(SDK.API, 'uploadMediaImage', FakeUpload)

    uploaded, error = SDK.event_action._upload_markdown_image(
        _target_event(),
        {
            'bytes': b'image', 'file_name': 'image.png', 'content_type': 'image/png',
            'width': 20, 'height': 10, 'md5': 'a' * 32, 'sha1': 'b' * 40
        }
    )

    assert uploaded is None
    assert '图片直传图片失败' in error
    # PUT 不做同 URL 重试，两轮整段（各一次 prepare + 一次 PUT）后止损。
    assert FakePrepare.calls == 2


def test_prepare_does_not_retry_quota_exceeded(monkeypatch):
    monkeypatch.setattr(common.time, 'sleep', Mock())

    class FakePrepare:
        calls = 0

        def __init__(self, bot_info=None):
            self.data = SimpleNamespace(
                file_name=None, file_size=None, content_type=None, md5=None, sha1=None
            )
            self.res_code = None
            self.res = None

        def do_api(self, req_type='POST'):
            FakePrepare.calls += 1
            self.res_code = 400
            self.res = json.dumps({'code': 40035007, 'message': '图片数量超过上限'})
            return self.res

    monkeypatch.setattr(SDK.API, 'prepareMediaImage', FakePrepare)

    uploaded, error = SDK.event_action._upload_markdown_image(
        _target_event(),
        {
            'bytes': b'image', 'file_name': 'image.png', 'content_type': 'image/png',
            'width': 20, 'height': 10, 'md5': 'a' * 32, 'sha1': 'b' * 40
        }
    )

    assert uploaded is None
    assert '40035007' in error
    assert '图片数量超过上限' in error
    assert FakePrepare.calls == 1
    common.time.sleep.assert_not_called()


def test_mixed_markdown_rejection_fallback_keeps_force_active(monkeypatch):
    uploaded = [{'image_id': 'id-1', 'url': 'qqbot-media://image/v1/t'}]
    monkeypatch.setattr(
        SDK.event_action,
        '_upload_markdown_images',
        Mock(return_value=(
            {'image_0': '![image](qqbot-media://image/v1/t)'},
            uploaded,
            None
        ))
    )
    monkeypatch.setattr(SDK.event_action, '_delete_markdown_images', Mock())
    monkeypatch.setattr(
        SDK.event_action,
        'create_markdown_message',
        Mock(return_value={'active': False, 'data': {'http_status': 400}})
    )
    fallback = Mock(return_value={'active': True, 'data': {}})
    monkeypatch.setattr(SDK.event_action, 'send_qq_msg', fallback)
    message = OlivOS.messageAPI.Message_templet('olivos_para', [
        OlivOS.messageAPI.PARA.text('text'),
        OlivOS.messageAPI.PARA.image('image.png')
    ])

    result, error = SDK.event_action._send_markdown_mixed_message(
        _target_event(), 'qq_group', 'group', message, force_active=True
    )

    assert error is None
    assert result['active'] is True
    assert fallback.call_args.kwargs['force_active'] is True
    assert fallback.call_args.kwargs['allow_markdown'] is False


@pytest.mark.parametrize('chat_type', ['qq_group', 'qq_private'])
def test_create_markdown_message_warns_when_quote_msg_id_is_set(monkeypatch, chat_type):
    """QQ 群/私聊发送带引用的 Markdown 消息时，应打一条 WARN 级兼容警告日志。"""
    logs = []
    target = _target_event_with_logger(logs)
    send_api = Mock(return_value={'active': True, 'data': {'http_status': 200}})
    monkeypatch.setattr(SDK.event_action, '_send_qq_api', send_api)

    result = SDK.event_action.create_markdown_message(
        target,
        chat_type,
        'target-id',
        {'content': 'hello **markdown**'},
        quote_msg_id='ROBOT1.0_quote'
    )

    assert result['active'] is True
    assert send_api.call_args.args[1].data.message_reference == {'message_id': 'ROBOT1.0_quote'}
    assert len(logs) == 1
    level, message, segments = logs[0]
    assert level == 3
    assert '引用' in message
    assert 'Markdown' in message
    assert 'QQ' in message
    assert segments == [
        ('qqGuild|10001', 'default'),
        (common.modelName, 'default'),
        ('markdown_image', 'callback')
    ]


@pytest.mark.parametrize(
    'chat_type,quote_msg_id',
    [
        ('qq_group', None),
        ('qq_group', ''),
        ('qq_private', None),
        ('guild_channel', 'ROBOT1.0_quote'),
    ]
)
def test_create_markdown_message_does_not_warn_without_qq_quote(monkeypatch, chat_type, quote_msg_id):
    """未带引用（或空引用、非 QQ 群/私聊场景）发 Markdown 时，不应触发引用警告日志。"""
    logs = []
    target = _target_event_with_logger(logs)
    monkeypatch.setattr(
        SDK.event_action,
        '_send_qq_api',
        Mock(return_value={'active': True, 'data': {'http_status': 200}})
    )

    result = SDK.event_action.create_markdown_message(
        target,
        chat_type,
        'target-id',
        {'content': 'hello **markdown**'},
        quote_msg_id=quote_msg_id
    )

    assert result['active'] is True
    assert logs == []


def test_local_markdown_images_apply_image_sizes_override_and_deduplicate(monkeypatch):
    image = {
        'bytes': b'image', 'file_name': 'image.png', 'content_type': 'image/png',
        'width': 800, 'height': 600, 'md5': 'a', 'sha1': 'b', 'sha256': 'same'
    }
    monkeypatch.setattr(SDK.event_action, '_read_markdown_image', Mock(return_value=(image, None, None)))
    upload = Mock(return_value=({'image_id': 'id-1', 'url': 'qqbot-media://image/v1/t'}, None))
    monkeypatch.setattr(SDK.event_action, '_upload_markdown_image', upload)

    replacements, uploaded, error = SDK.event_action._upload_markdown_images(
        _target_event(),
        {'big': 'cover.png', 'thumb': 'cover.png'},
        image_sizes={'thumb': [300, 200]}
    )

    assert error is None
    assert upload.call_count == 1
    assert len(uploaded) == 1
    assert replacements['big'] == '![big #800px #600px](qqbot-media://image/v1/t)'
    assert replacements['thumb'] == '![thumb #300px #200px](qqbot-media://image/v1/t)'


def test_create_markdown_message_passes_image_sizes_and_cleans_up(monkeypatch):
    target = _target_event()
    image = {
        'bytes': b'image', 'file_name': 'cover.png', 'content_type': 'image/png',
        'width': 1200, 'height': 800, 'md5': 'a', 'sha1': 'b', 'sha256': 'sha-cover'
    }
    monkeypatch.setattr(SDK.event_action, '_read_markdown_image', Mock(return_value=(image, None, None)))
    monkeypatch.setattr(
        SDK.event_action,
        '_upload_markdown_image',
        Mock(return_value=({'image_id': 'id-cover', 'url': 'qqbot-media://image/v1/cover'}, None))
    )
    cleanup = Mock()
    monkeypatch.setattr(SDK.event_action, '_delete_markdown_images', cleanup)
    sent_payloads = []

    def fake_send_qq_api(ev, api_obj, *args, **kwargs):
        sent_payloads.append(api_obj.data.markdown['content'])
        return {'active': True, 'data': {'http_status': 200, 'message_id': 'msg-1'}}

    monkeypatch.setattr(SDK.event_action, '_send_qq_api', fake_send_qq_api)

    iface = SDK.inde_interface(target, 'qqGuild')
    result = iface.create_markdown_message(
        chat_type='qq_group',
        chat_id='group-1',
        markdown={'content': '# 封面\n{{cover}}'},
        local_images={'cover': 'reports/cover.png'},
        image_sizes={'cover': (300, 300)}
    )

    assert result['active'] is True
    assert sent_payloads == ['# 封面\n![cover #300px #300px](qqbot-media://image/v1/cover)']
    cleanup.assert_called_once()
    assert cleanup.call_args.args[1][0]['image_id'] == 'id-cover'


def test_create_markdown_message_allows_empty_image_sizes_dict(monkeypatch):
    target = _target_event()
    upload = Mock(return_value=(
        {'cover': '![cover #20px #10px](qqbot-media://image/v1/t)'},
        [{'image_id': 'id-1', 'url': 'qqbot-media://image/v1/t'}],
        None
    ))
    monkeypatch.setattr(SDK.event_action, '_upload_markdown_images', upload)
    monkeypatch.setattr(SDK.event_action, '_delete_markdown_images', Mock())
    monkeypatch.setattr(
        SDK.event_action,
        '_send_qq_api',
        Mock(return_value={'active': True, 'data': {'http_status': 200}})
    )

    result = SDK.event_action.create_markdown_message(
        target,
        'qq_group',
        'group-1',
        {'content': '{{cover}}'},
        local_images={'cover': 'cover.png'},
        image_sizes={}
    )

    assert result['active'] is True
    upload.assert_called_once_with(target, {'cover': 'cover.png'})


@pytest.mark.parametrize(
    'local_images,image_sizes,expected_error',
    [
        (None, {'cover': (300, 300)}, 'image_sizes requires local_images'),
        ({'cover': 'a.png'}, [(300, 300)], 'image_sizes must be a dict'),
        ({'cover': 'a.png'}, {'other': (300, 300)}, 'image_sizes keys must exist in local_images'),
        ({'cover': 'a.png'}, {'cover': (0, 300)}, 'image_sizes values must be (width, height) positive integers'),
        ({'cover': 'a.png'}, {'cover': (-10, 300)}, 'image_sizes values must be (width, height) positive integers'),
        ({'cover': 'a.png'}, {'cover': (True, 300)}, 'image_sizes values must be (width, height) positive integers'),
        ({'cover': 'a.png'}, {'cover': (300, False)}, 'image_sizes values must be (width, height) positive integers'),
        ({'cover': 'a.png'}, {'cover': (300.5, 200)}, 'image_sizes values must be (width, height) positive integers'),
        ({'cover': 'a.png'}, {'cover': ('300', '300')}, 'image_sizes values must be (width, height) positive integers'),
        ({'cover': 'a.png'}, {'cover': (300,)}, 'image_sizes values must be (width, height) positive integers'),
        (
            {'cover': 'a.png'},
            {'cover': (300, 200, 100)},
            'image_sizes values must be (width, height) positive integers'
        ),
        ({'cover': 'a.png'}, {'cover': None}, 'image_sizes values must be (width, height) positive integers'),
    ]
)
def test_create_markdown_message_rejects_invalid_image_sizes(
    monkeypatch, local_images, image_sizes, expected_error
):
    upload = Mock(side_effect=AssertionError('should fail before upload'))
    monkeypatch.setattr(SDK.event_action, '_upload_markdown_images', upload)

    result = SDK.event_action.create_markdown_message(
        _target_event(),
        'qq_group',
        'group-1',
        {'content': '{{cover}}'},
        local_images=local_images,
        image_sizes=image_sizes
    )

    assert result['active'] is False
    assert result['data']['error'] == expected_error
    upload.assert_not_called()


def test_upload_markdown_image_public_api_returns_media_contract(monkeypatch):
    logs = []
    target = _target_event_with_logger(logs)
    target.plugin_info = {'name': 'test-plugin', 'func_type': 'group_message'}
    image = {
        'bytes': b'png-bytes', 'file_name': 'cover.png', 'content_type': 'image/png',
        'width': 640, 'height': 360, 'md5': 'a' * 32, 'sha1': 'b' * 40, 'sha256': 'c' * 64
    }
    read = Mock(return_value=(image, None, None))
    monkeypatch.setattr(SDK.event_action, '_read_markdown_image', read)

    class FakePrepare:
        def __init__(self, bot_info=None):
            self.data = SimpleNamespace(
                file_name=None, file_size=None, content_type=None, md5=None, sha1=None
            )
            self.res_code = 200
            self.res = json.dumps({'upload_id': 'u1', 'presigned_url': 'https://cos.invalid/put'})

        def do_api(self, req_type='POST'):
            return self.res

    class FakeUpload:
        def __init__(self, *args, **kwargs):
            self.res_code = 200
            self.res = ''
            self.res_headers = {'ETag': '"%s"' % ('a' * 32)}

        def do_api(self, req_type='PUT'):
            return self.res

    class FakeComplete:
        def __init__(self, bot_info=None):
            self.data = SimpleNamespace(upload_id=None, md5=None)
            self.res_code = 200
            self.res = json.dumps({'image_id': 'img-1', 'url': 'qqbot-media://image/v1/ok'})

        def do_api(self, req_type='POST'):
            return self.res

    monkeypatch.setattr(SDK.API, 'prepareMediaImage', FakePrepare)
    monkeypatch.setattr(SDK.API, 'uploadMediaImage', FakeUpload)
    monkeypatch.setattr(SDK.API, 'completeMediaImage', FakeComplete)

    iface = SDK.inde_interface(target, 'qqGuild')
    assert iface.hasAPI('upload_markdown_image') is True
    assert iface.hasAPI('delete_markdown_image') is True
    assert iface.hasAPI('get_markdown_images') is True
    assert iface.hasAPI('_upload_markdown_image') is False
    assert iface.upload_markdown_image('cover.png', remote=True) is None

    result = iface.upload_markdown_image(Path('reports/cover.png'))

    assert result['active'] is True
    assert result['data'] == {
        'image_id': 'img-1',
        'url': 'qqbot-media://image/v1/ok',
        'width': 640,
        'height': 360,
        'http_status': 200,
        'error_code': None,
        'error': None
    }
    read.assert_called_once_with(target, str(Path('reports/cover.png')))
    assert any('image_id(img-1)' in msg and 'width(640)' in msg for _, msg, _ in logs)


def test_upload_markdown_image_validation_and_quota_error(monkeypatch):
    monkeypatch.setattr(common.time, 'sleep', Mock())
    target = _target_event()

    for bad_resource in (None, '', '   ', 123):
        bad = SDK.event_action.upload_markdown_image(target, bad_resource)
        assert bad['active'] is False
        assert bad['data']['error'] == 'resource must be a non-empty string'

    no_bot = SDK.event_action.upload_markdown_image(SimpleNamespace(bot_info=None), 'a.png')
    assert no_bot['active'] is False
    assert no_bot['data']['error'] == 'bot_info is required'

    monkeypatch.setattr(
        SDK.event_action,
        '_read_markdown_image',
        Mock(return_value=(None, None, '图片超过 10MB 素材上限'))
    )
    oversize = SDK.event_action.upload_markdown_image(target, 'huge.png')
    assert oversize['active'] is False
    assert oversize['data']['http_status'] is None
    assert oversize['data']['error_code'] is None
    assert '10MB' in oversize['data']['error']

    image = {
        'bytes': b'png-bytes', 'file_name': 'a.png', 'content_type': 'image/png',
        'width': 20, 'height': 10, 'md5': 'a' * 32, 'sha1': 'b' * 40, 'sha256': 'c' * 64
    }
    monkeypatch.setattr(SDK.event_action, '_read_markdown_image', Mock(return_value=(image, None, None)))

    class QuotaPrepare:
        calls = 0

        def __init__(self, bot_info=None):
            self.data = SimpleNamespace(
                file_name=None, file_size=None, content_type=None, md5=None, sha1=None
            )
            self.res_code = None
            self.res = None

        def do_api(self, req_type='POST'):
            QuotaPrepare.calls += 1
            self.res_code = 400
            self.res = json.dumps({'code': 40035007, 'message': '图片数量超过上限'})
            return self.res

    monkeypatch.setattr(SDK.API, 'prepareMediaImage', QuotaPrepare)
    quota_res = SDK.event_action.upload_markdown_image(target, 'a.png')
    assert quota_res['active'] is False
    assert quota_res['data']['http_status'] == 400
    assert quota_res['data']['error_code'] == 40035007
    assert '40035007' in quota_res['data']['error']
    assert QuotaPrepare.calls == 1


def test_delete_markdown_image_retries_and_validates(monkeypatch):
    monkeypatch.setattr(common.time, 'sleep', Mock())
    target = _target_event()

    bad_ids = (
        None, '', True, [], {'image_id': 'x'},
        'a/b', 'a\\b', '../x', 'id?x=1', 'id#1', 'a%2fb', 'id\n1', 'bad id'
    )
    for bad_id in bad_ids:
        bad = SDK.event_action.delete_markdown_image(target, bad_id)
        assert bad['active'] is False
        assert bad['data']['error'] in ('image_id is required', 'image_id is invalid')

    no_bot = SDK.event_action.delete_markdown_image(SimpleNamespace(bot_info=None), 'img-1')
    assert no_bot['active'] is False
    assert no_bot['data']['error'] == 'bot_info is required'

    class RetryingDelete:
        calls = 0
        seen_ids = []

        def __init__(self, bot_info=None):
            self.metadata = SimpleNamespace(image_id=None)
            self.res_code = None
            self.res = None

        def do_api(self, req_type='DELETE'):
            RetryingDelete.calls += 1
            RetryingDelete.seen_ids.append(self.metadata.image_id)
            if RetryingDelete.calls == 1:
                self.res_code = 500
                self.res = json.dumps({'code': 40035006, 'message': '服务端内部错误'})
            else:
                self.res_code = 200
                self.res = ''
            return self.res

    monkeypatch.setattr(SDK.API, 'deleteMediaImage', RetryingDelete)
    iface = SDK.inde_interface(target, 'qqGuild')
    assert iface.delete_markdown_image('img-1', remote=True) is None
    ok = iface.delete_markdown_image('img-1')
    assert ok['active'] is True
    assert ok['data']['image_id'] == 'img-1'
    assert ok['data']['http_status'] == 200
    assert ok['data']['error'] is None
    assert RetryingDelete.calls == 2
    assert RetryingDelete.seen_ids == ['img-1', 'img-1']

    class NotFoundDelete:
        calls = 0

        def __init__(self, bot_info=None):
            self.metadata = SimpleNamespace(image_id=None)
            self.res_code = None
            self.res = None

        def do_api(self, req_type='DELETE'):
            NotFoundDelete.calls += 1
            self.res_code = 400
            self.res = json.dumps({'code': 40035004, 'message': '图片不存在'})
            return self.res

    monkeypatch.setattr(SDK.API, 'deleteMediaImage', NotFoundDelete)
    failed = SDK.event_action.delete_markdown_image(target, 'missing-id')
    assert failed['active'] is False
    assert failed['data']['http_status'] == 400
    assert failed['data']['error_code'] == 40035004
    assert '删除素材失败' in failed['data']['error']
    assert NotFoundDelete.calls == 1


def test_get_markdown_images_pagination_empty_and_errors(monkeypatch):
    monkeypatch.setattr(common.time, 'sleep', Mock())
    target = _target_event()

    bad_cursor = SDK.event_action.get_markdown_images(target, cursor=123)
    assert bad_cursor['active'] is False
    assert bad_cursor['data']['error'] == 'cursor must be a string'

    no_bot = SDK.event_action.get_markdown_images(SimpleNamespace(bot_info=None))
    assert no_bot['active'] is False
    assert no_bot['data']['error'] == 'bot_info is required'

    queries = []

    class FakeList:
        responses = [
            (500, json.dumps({'code': 40035006, 'message': 'temp'})),
            (200, json.dumps({
                'images': [{'image_id': 'img-1', 'url': 'qqbot-media://image/v1/1'}],
                'next_cursor': 'cursor-2',
                'total': 2
            })),
            (200, json.dumps({
                'code': 0,
                'data': {'images': None, 'next_cursor': '', 'total': 0}
            })),
            (200, 'not-json')
        ]

        def __init__(self, bot_info=None):
            self.query = None
            self.res_code = None
            self.res = None

        def do_api(self, req_type='GET'):
            queries.append(self.query)
            self.res_code, self.res = FakeList.responses.pop(0)
            return self.res

    monkeypatch.setattr(SDK.API, 'getMediaImages', FakeList)
    iface = SDK.inde_interface(target, 'qqGuild')
    assert iface.get_markdown_images(remote=True) is None

    page1 = iface.get_markdown_images(cursor='')
    assert page1['active'] is True
    assert page1['data']['images'] == [{'image_id': 'img-1', 'url': 'qqbot-media://image/v1/1'}]
    assert page1['data']['next_cursor'] == 'cursor-2'
    assert page1['data']['total'] == 2
    assert page1['data']['http_status'] == 200
    assert queries[:2] == [None, None]

    page2 = iface.get_markdown_images(cursor='cursor-2')
    assert page2['active'] is True
    assert page2['data']['images'] == []
    assert page2['data']['next_cursor'] == ''
    assert page2['data']['total'] == 0
    assert queries[2] == {'cursor': 'cursor-2'}

    broken = iface.get_markdown_images()
    assert broken['active'] is False
    assert '查询素材失败' in broken['data']['error']


def test_delete_markdown_images_helper_logs_cleanup_failure(monkeypatch):
    logs = []
    target = _target_event_with_logger(logs)
    monkeypatch.setattr(
        SDK.event_action,
        'delete_markdown_image',
        Mock(return_value={'active': False, 'data': {'http_status': 400, 'error': 'failed'}})
    )

    SDK.event_action._delete_markdown_images(target, [{'image_id': 'img-stuck'}])

    assert len(logs) == 1
    assert 'img-stuck' in logs[0][1]
    assert 'HTTP 400' in logs[0][1]


@pytest.mark.parametrize('mode,prefix', [('old_string', 'CQ'), ('olivos_string', 'OP')])
@pytest.mark.parametrize('parameters,width,height', [
    ('file=images/a.png,width=160', '160', None),
    ('width=160,file=images/a.png', '160', None),
    ('height=128,file=images/a.png', None, '128'),
    ('height=128,width=160,file=images/a.png', '160', '128'),
    ('width=abc,file=images/a.png', 'abc', None)
])
def test_image_size_parameters_survive_code_parsing(mode, prefix, parameters, width, height):
    message = OlivOS.messageAPI.Message_templet(mode, '[%s:image,%s]' % (prefix, parameters))

    assert message.active is True
    assert message.data[0].data['file'] == 'images/a.png'
    assert message.data[0].data['width'] == width
    assert message.data[0].data['height'] == height


@pytest.mark.parametrize('width,height,req_width,req_height,expected', [
    (500, 500, 160, None, (160, 160)),
    (1000, 500, 200, None, (200, 100)),
    (1000, 500, None, 128, (256, 128)),
    (500, 500, 160, 128, (160, 128)),
    (20, 10, None, None, (20, 10)),
    (1000, 1, 1, None, (1, 1)),
    (1, 1000, None, 1, (1, 1)),
    (4, 1, 10, None, (10, 2)),
    (4, 1, 14, None, (14, 4)),
    (500, 500, 10 ** 100, None, (10 ** 100, 10 ** 100))
])
def test_markdown_image_size_resolves_proportion(width, height, req_width, req_height, expected):
    assert SDK.event_action._resolve_markdown_image_size(width, height, req_width, req_height) == expected


@pytest.fixture
def markdown_size_transport(monkeypatch):
    image = {
        'bytes': b'image-demo', 'file_name': 'a.png', 'content_type': 'image/png',
        'width': 500, 'height': 500, 'sha256': 'digest-demo'
    }
    read = Mock(return_value=(image, None, None))
    upload = Mock(return_value=({'image_id': 'image-demo', 'url': 'qqbot-media://image/v1/demo'}, None))
    send = Mock(return_value={'active': True, 'data': {'http_status': 200}})
    cleanup = Mock()
    monkeypatch.setattr(SDK.event_action, '_read_markdown_image', read)
    monkeypatch.setattr(SDK.event_action, '_upload_markdown_image', upload)
    monkeypatch.setattr(SDK.event_action, 'create_markdown_message', send)
    monkeypatch.setattr(SDK.event_action, '_delete_markdown_images', cleanup)
    return upload, send, cleanup


@pytest.mark.parametrize('invalid', [0, -1, '160px', 'abc', '1.5', 1.5, True, False, '', '²'])
@pytest.mark.parametrize('valid_height', [None, 128])
def test_invalid_segment_image_edge_warns_but_sends(markdown_size_transport, invalid, valid_height):
    upload, send, _ = markdown_size_transport
    logs = []
    target = _target_event_with_logger(logs)
    message = OlivOS.messageAPI.Message_templet('olivos_para', [
        OlivOS.messageAPI.PARA.text('结果'),
        OlivOS.messageAPI.PARA.image('images/a.png', width=invalid, height=valid_height)
    ])

    result, error = SDK.event_action._send_markdown_mixed_message(
        target, 'qq_group', 'group-openid-demo', message
    )

    assert result['active'] is True
    assert error is None
    expected = 500 if valid_height is None else valid_height
    assert '#%spx #%spx' % (expected, expected) in send.call_args.args[3]['content']
    assert len(logs) == 1
    assert logs[0][0] == 3
    assert '非法' in logs[0][1]
    assert 'width' in logs[0][1]
    upload.assert_called_once()


def test_both_invalid_image_edges_warn_only_once(markdown_size_transport):
    _, send, _ = markdown_size_transport
    logs = []
    message = OlivOS.messageAPI.Message_templet('olivos_para', [
        OlivOS.messageAPI.PARA.text('结果'),
        OlivOS.messageAPI.PARA.image('images/a.png', width='abc', height=0)
    ])

    result, error = SDK.event_action._send_markdown_mixed_message(
        _target_event_with_logger(logs), 'qq_group', 'group-openid-demo', message
    )

    assert result['active'] is True
    assert error is None
    assert len(logs) == 1
    assert '#500px #500px' in send.call_args.args[3]['content']


@pytest.mark.parametrize('value', [99999, '99999'])
def test_segment_image_edge_has_no_pixel_limit(value):
    logs = []
    segment = OlivOS.messageAPI.PARA.image('images/a.png', width=value)

    assert SDK.event_action._get_message_image_size(_target_event_with_logger(logs), segment) == (99999, None)
    assert logs == []


def test_missing_image_sizes_do_not_warn():
    logs = []

    assert SDK.event_action._get_message_image_size(
        _target_event_with_logger(logs), OlivOS.messageAPI.PARA.image('images/a.png')
    ) is None
    assert logs == []


@pytest.mark.parametrize('size_request,expected', [((160, None), (160, 160)), ((None, 128), (128, 128))])
def test_upload_markdown_images_accepts_single_edge(markdown_size_transport, size_request, expected):
    upload, _, _ = markdown_size_transport

    replacements, uploaded, error = SDK.event_action._upload_markdown_images(
        _target_event(), {'x': 'images/a.png'}, image_sizes={'x': size_request}
    )

    assert error is None
    assert replacements['x'] == '![x #%spx #%spx](qqbot-media://image/v1/demo)' % expected
    assert (uploaded[0]['width'], uploaded[0]['height']) == (500, 500)
    assert (upload.call_args.args[1]['width'], upload.call_args.args[1]['height']) == (500, 500)
    assert upload.call_args.args[1]['bytes'] == b'image-demo'


@pytest.mark.parametrize('size_request', [
    (10 ** 5000, None),
    (None, 10 ** 5000),
    (10 ** 4300, 128),
])
def test_unformattable_image_size_falls_back_to_original_pixels(markdown_size_transport, size_request):
    # 不设像素上限；但超出整数转字符串位数限制的值写不进 Markdown，应回退原图像素并告警，不中止发送。
    logs = []

    replacements, _, error = SDK.event_action._upload_markdown_images(
        _target_event_with_logger(logs), {'x': 'images/a.png'}, image_sizes={'x': size_request}
    )

    assert error is None
    assert replacements['x'] == '![x #500px #500px](qqbot-media://image/v1/demo)'
    assert len(logs) == 1
    assert logs[0][0] == 3


def test_large_formattable_image_size_is_kept(markdown_size_transport):
    edge = 10 ** 4000

    replacements, _, error = SDK.event_action._upload_markdown_images(
        _target_event(), {'x': 'images/a.png'}, image_sizes={'x': (edge, None)}
    )

    assert error is None
    assert replacements['x'] == '![x #%spx #%spx](qqbot-media://image/v1/demo)' % (edge, edge)


@pytest.mark.parametrize('chat_type', ['qq_group', 'qq_private'])
def test_mixed_images_apply_each_segment_size_independently(markdown_size_transport, chat_type):
    upload, send, cleanup = markdown_size_transport
    message = OlivOS.messageAPI.Message_templet(
        'old_string', '结果[CQ:image,file=images/a.png,width=160][CQ:image,file=images/a.png]'
    )

    result, error = SDK.event_action._send_markdown_mixed_message(
        _target_event(), chat_type, 'target-openid-demo', message
    )

    assert result['active'] is True
    assert error is None
    assert send.call_args.args[3]['content'] == (
        '结果![image_0 #160px #160px](qqbot-media://image/v1/demo)'
        '![image_1 #500px #500px](qqbot-media://image/v1/demo)'
    )
    upload.assert_called_once()
    cleanup.assert_called_once()


def test_mixed_image_without_sizes_keeps_original_upload_call(monkeypatch):
    upload = Mock(return_value=({'image_0': 'image-demo'}, [], None))
    monkeypatch.setattr(SDK.event_action, '_upload_markdown_images', upload)
    monkeypatch.setattr(SDK.event_action, '_delete_markdown_images', Mock())
    monkeypatch.setattr(SDK.event_action, 'create_markdown_message',
                        Mock(return_value={'active': True, 'data': {'http_status': 200}}))
    target = _target_event()
    message = OlivOS.messageAPI.Message_templet('old_string', '结果[CQ:image,file=images/a.png]')

    SDK.event_action._send_markdown_mixed_message(target, 'qq_group', 'group-openid-demo', message)

    upload.assert_called_once_with(target, {'image_0': 'images/a.png'})


def test_sized_mixed_image_upload_failure_uses_plain_fallback(monkeypatch):
    monkeypatch.setattr(SDK.event_action, '_upload_markdown_image', Mock(return_value=(None, 'upload-failed-demo')))
    monkeypatch.setattr(SDK.event_action, '_read_markdown_image', Mock(return_value=(
        {'width': 500, 'height': 500, 'sha256': 'digest-demo'}, None, None
    )))
    cleanup = Mock()
    monkeypatch.setattr(SDK.event_action, '_delete_markdown_images', cleanup)
    fallback_upload = Mock(return_value='file-info-demo')
    monkeypatch.setattr(SDK.event_action, 'setResourceUploadFast', fallback_upload)
    send = Mock(return_value={'active': True, 'data': {'http_status': 200}})
    monkeypatch.setattr(SDK.event_action, '_send_qq_api', send)
    message = OlivOS.messageAPI.Message_templet('old_string', '结果[CQ:image,file=images/a.png,width=160]')

    result = SDK.event_action.send_qq_msg(_target_event(), 'group-openid-demo', message, force_active=True)

    assert result['active'] is True
    fallback_upload.assert_called_once()
    assert send.call_args.args[1].data.media == {'file_info': 'file-info-demo'}
    cleanup.assert_called_once()


@pytest.mark.parametrize('type_value,url,expected_cq,expected_op,expected_para,expected_obv12', [
    (None, None, '[CQ:image,file=a.png]', '[OP:image,file=a.png]',
     '{"type": "image", "data": {"file": "a.png"}}',
     {'type': 'image', 'data': {'file_id': 'a.png', 'url': None, 'flush': False}}),
    (None, 'https://x/y.png', '[CQ:image,file=https://x/y.png]', '[OP:image,file=a.png,url=https://x/y.png]',
     '{"type": "image", "data": {"file": "a.png", "url": "https://x/y.png"}}',
     {'type': 'image', 'data': {'file_id': 'a.png', 'url': 'https://x/y.png', 'flush': False}}),
    ('flash', None, '[CQ:image,file=a.png,type=flash]', '[OP:image,file=a.png,type=flash]',
     '{"type": "image", "data": {"file": "a.png", "type": "flash"}}',
     {'type': 'image', 'data': {'file_id': 'a.png', 'url': None, 'flush': False}})
])
def test_unsized_image_serialization_keeps_existing_bytes(
    type_value, url, expected_cq, expected_op, expected_para, expected_obv12
):
    image = OlivOS.messageAPI.PARA.image('a.png', type=type_value, url=url)

    assert image.CQ() == expected_cq
    assert image.OP() == expected_op
    assert image.PARA() == expected_para
    assert image.OBV12() == expected_obv12


@pytest.mark.parametrize('msg_type', ['msg', 'para'])
def test_onebot_format_message_discards_markdown_image_sizes(msg_type):
    result = OlivOS.onebotSDK.formatMessage('[CQ:image,file=images/a.png,width=160,height=128]', msgType=msg_type)

    if msg_type == 'msg':
        assert result == '[CQ:image,file=images/a.png]'
    else:
        # para 模式会序列化整个 data；键必须被删掉，协议端收到的图片字段与改动前一致。
        assert 'width' not in result[0]['data']
        assert 'height' not in result[0]['data']
        assert set(result[0]['data']) == {'file', 'type', 'url', 'cache', 'proxy', 'timeout'}
        assert result[0]['data']['file'] == 'images/a.png'
