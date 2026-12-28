# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/qqGuildv2SDKMarkdown.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   Markdown/卡片构建、安全图片读取与素材生命周期
'''


from . import qqGuildv2SDKCommon as _common


def _dispose_qq_markdown_send_images(target_event, result, uploaded):
    """Share only result classification/material disposal, never fallback parameters."""
    status = result.get('data', {}).get('http_status')
    if result.get('active', False):
        _common.event_action._delete_markdown_images(target_event, uploaded)
    elif result['data'].get('rate_limited') and not result['data'].get('partial'):
        _common.event_action._delete_markdown_images(target_event, uploaded)
        return status, 'stop'
    elif status in (None, 408) or status >= 500 or result['data'].get('partial'):
        # Unknown delivery retains materials, including partial sends.
        _common.event_action._log_markdown_image(
            target_event,
            _common.OlivOS.L10NAPI.t(
                'Markdown send result uncertain (HTTP {0}); temporary image retained; '
                'if not sent, release image_id via the media query/delete API: {1}',
                'n/a' if status is None else status,
                ', '.join(str(image.get('image_id', '?')) for image in (uploaded or []))
                or _common.OlivOS.L10NAPI.t('None'),
            )
        )
    elif 400 <= status < 500:
        _common.event_action._delete_markdown_images(target_event, uploaded)
        if status == 429:
            return status, 'stop'
        _common.event_action._log_markdown_image(
            target_event,
            _common.OlivOS.L10NAPI.t(
                'Markdown send rejected (HTTP {0}); falling back to the original text/image flow',
                status,
            )
        )
        return status, 'fallback'
    return status, 'continue'


def _log_qq_rich_message_failure(target_event, api_obj, operation):
    """Same bounded response preview/logging, with the original per-entry callback label."""
    if getattr(api_obj, '_qq_failure_logged', False):
        return
    if target_event is None or getattr(target_event, 'log_func', None) is None:
        _common._log_qq_api_failure(
            api_obj,
            operation=operation,
            target_event=target_event,
            flag_success=False
        )
        return
    response_text = str(api_obj.res) if api_obj.res is not None else 'no response'
    if len(response_text) > _common._policy.API_ERROR_PREVIEW_LENGTH:
        response_text = response_text[:_common._policy.API_ERROR_PREVIEW_LENGTH] + '...'
    response_code = 'n/a' if api_obj.res_code is None else str(api_obj.res_code)
    try:
        target_event.log_func(
            3,
            (
                _common.OlivOS.L10NAPI.t('OlivOS qqGuildv2SDK Markdown message response: HTTP ')
                if operation == 'create_markdown_message'
                else _common.OlivOS.L10NAPI.t('OlivOS qqGuildv2SDK card message response: HTTP ')
            ) + f'{response_code} {response_text}',
            [
                (target_event.getBotIDStr(), 'default'),
                (_common.modelName, 'default'),
                (operation, 'callback')
            ]
        )
    except Exception:
        _common.traceback.print_exc()


class event_action_common(object):
    @_common._restore_qqguildv2_metadata
    def _log_markdown_image(target_event, message):
        try:
            if target_event.log_func is not None:
                target_event.log_func(
                    3,
                    _common.OlivOS.L10NAPI.t('OlivOS qqGuildv2SDK Markdown image: {0}', message),
                    [
                        (target_event.getBotIDStr(), 'default'),
                        (_common.modelName, 'default'),
                        # 段类型必须是 diagnoseAPI.segment_type 里注册过的键（default/callback），
                        # 之前用 'fallback' 会触发 KeyError 打死日志线程。
                        ('markdown_image', 'callback')
                    ]
                )
        except Exception:
            _common.traceback.print_exc()

    @_common._restore_qqguildv2_metadata
    def _log_markdown_quote_warning(target_event):
        try:
            if target_event.log_func is not None:
                target_event.log_func(
                    3,
                    _common.OlivOS.L10NAPI.t(
                        'A quoted Markdown message: on older QQ clients, all Markdown formatting and images '
                        'may be lost and the quoted content may appear again; consider building a quote '
                        'block with lines starting with > instead.'
                    ),
                    [
                        (target_event.getBotIDStr(), 'default'),
                        (_common.modelName, 'default'),
                        ('markdown_image', 'callback')
                    ]
                )
        except Exception:
            _common.traceback.print_exc()

    @_common._restore_qqguildv2_metadata
    def _resolve_public_image_addresses(url):
        """
        解析并校验远程图片域名，返回全部公网 IP（升序）。
        校验不通过时抛 ValueError，由调用方转成下载失败。
        """
        parsed = _common.parse.urlparse(url)
        if parsed.scheme not in ['http', 'https'] or not parsed.hostname:
            raise ValueError(_common.OlivOS.L10NAPI.t('Image URL must be an HTTP(S) URL with a hostname'))
        try:
            addresses = {
                item[4][0]
                for item in _common.socket.getaddrinfo(
                    parsed.hostname, parsed.port, type=_common.socket.SOCK_STREAM
                )
            }
        except OSError as exc:
            raise ValueError(_common.OlivOS.L10NAPI.t('Image URL domain cannot be resolved')) from exc
        for address in addresses:
            ip = _common.ipaddress.ip_address(address)
            if (
                ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
                or ip.is_multicast or ip.is_unspecified
            ):
                raise ValueError(_common.OlivOS.L10NAPI.t('Image URL must resolve to a public address'))
        return sorted(addresses)

    @_common._restore_qqguildv2_metadata
    def _validate_public_image_url(url):
        _common.event_action._resolve_public_image_addresses(url)

    # 远程图片下载极少并发；用全局锁串行化"钉住 DNS 解析"的窗口，避免影响
    # 其他线程的解析行为。窗口内只有目标域名被钉到已校验的 IP，其余域名照常解析。
    @_common._restore_qqguildv2_metadata
    def _fetch_markdown_image_with_addresses(url, addresses):
        hostname = _common.parse.urlparse(url).hostname

        @_common._restore_qqguildv2_metadata
        def pinned_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
            # 参数名必须与标准库一致（urllib3 以 type= 关键字传参），否则会 TypeError。
            if host == hostname:
                # 数值 IP 直接给出 sockaddr，不再走系统解析，彻底钉死连接目标；
                # 端口为 0 时由底层按默认端口处理， family/type/proto 原样透传。
                pinned = []
                for address in addresses:
                    try:
                        addr_info = _common.ipaddress.ip_address(address)
                    except ValueError:
                        continue
                    sockaddr = (
                        (str(addr_info), port)
                        if addr_info.version == 4
                        else (str(addr_info), port, 0, 0)
                    )
                    pinned.append((
                        _common.socket.AF_INET if addr_info.version == 4 else _common.socket.AF_INET6,
                        _common.socket.SOCK_STREAM,
                        6,  # IPPROTO_TCP
                        '',
                        sockaddr
                    ))
                if pinned:
                    return pinned
            return original_getaddrinfo(host, port, family, type, proto, flags)

        with _common.qqMarkdownImageFetchLock:
            # Capture only after acquiring the lock: a waiting fetch must not
            # save another fetch's temporary resolver as its restore target.
            original_getaddrinfo = _common.socket.getaddrinfo
            _common.socket.getaddrinfo = pinned_getaddrinfo
            try:
                return _common.req.get(
                    url,
                    timeout=_common.OlivOS.webTool.OlivOS_http_timeout_transfer,
                    allow_redirects=False,
                    stream=True
                )
            finally:
                _common.socket.getaddrinfo = original_getaddrinfo

    @_common._restore_qqguildv2_metadata
    def _read_markdown_image(target_event, resource):
        resource = str(resource)
        parsed = _common.parse.urlparse(resource)
        if parsed.scheme in ['http', 'https']:
            response = None
            try:
                max_size = _common._policy.MARKDOWN_IMAGE_MAX_BYTES
                request_url = resource
                for _ in range(_common._policy.MARKDOWN_IMAGE_DOWNLOAD_ATTEMPTS):
                    response = None  # A previous redirect has already been closed.
                    # 校验与请求必须基于同一次解析结果，否则 DNS 重绑定可以在
                    # "解析校验通过 → 实际连接"之间把域名换到内网地址。
                    addresses = _common.event_action._resolve_public_image_addresses(request_url)
                    if not addresses:
                        raise ValueError(_common.OlivOS.L10NAPI.t('Image URL must resolve to a public address'))
                    response = _common.event_action._fetch_markdown_image_with_addresses(
                        request_url, addresses
                    )
                    if response.status_code not in [301, 302, 303, 307, 308]:
                        break
                    request_url = _common.parse.urljoin(request_url, response.headers.get('Location', ''))
                    response.close()
                if response is None or response.status_code < 200 or response.status_code >= 300:
                    status = None if response is None else response.status_code
                    if response is not None:
                        response.close()
                    return None, None, _common.OlivOS.L10NAPI.t('Image download failed: HTTP {0}', status)
                content_length = response.headers.get('Content-Length')
                if content_length is not None and int(content_length) > max_size:
                    response.close()
                    return None, None, _common._policy.markdown_image_oversize_error()
                chunks = []
                total_size = 0
                for chunk in response.iter_content(_common._policy.MARKDOWN_IMAGE_READ_CHUNK_BYTES):
                    total_size += len(chunk)
                    if total_size > max_size:
                        response.close()
                        return None, None, _common._policy.markdown_image_oversize_error()
                    chunks.append(chunk)
                file_data = b''.join(chunks)
                file_name = _common.os.path.basename(_common.parse.unquote(_common.parse.urlparse(request_url).path))
                response.close()
            except Exception as exc:
                # Invalid Content-Length and streaming failures used to leave
                # the response open. Closing must not replace the original error.
                if response is not None:
                    try:
                        response.close()
                    except Exception:
                        pass
                return None, None, _common.OlivOS.L10NAPI.t('Image download failed: {0}', exc)
        else:
            try:
                file_data = _common.event_action._read_markdown_resource_data(
                    resource, _common._policy.MARKDOWN_IMAGE_MAX_BYTES
                )
                file_name = _common.os.path.basename(_common.parse.unquote(parsed.path or resource))
            except Exception as exc:
                return None, None, _common.OlivOS.L10NAPI.t('Image read failed: {0}', exc)
        if len(file_data) > _common._policy.MARKDOWN_IMAGE_MAX_BYTES:
            return None, None, _common._policy.markdown_image_oversize_error()
        try:
            with _common.Image.open(_common.io.BytesIO(file_data)) as image:
                width, height = image.size
                image_format = image.format
            if image_format is None:
                return None, None, _common.OlivOS.L10NAPI.t('Image format is not supported')
        except Exception as exc:
            return None, None, _common.OlivOS.L10NAPI.t('Image decode failed: {0}', exc)
        extension = _common.os.path.splitext(file_name)[1].lower()
        extension_mime = {
            '.png': ('PNG', 'image/png'),
            '.jpg': ('JPEG', 'image/jpeg'),
            '.jpeg': ('JPEG', 'image/jpeg'),
            '.gif': ('GIF', 'image/gif'),
            '.webp': ('WEBP', 'image/webp')
        }
        if extension not in extension_mime:
            extension = {
                'PNG': '.png', 'JPEG': '.jpg', 'GIF': '.gif', 'WEBP': '.webp'
            }.get(image_format)
        if extension not in extension_mime:
            return None, None, _common.OlivOS.L10NAPI.t('Image format must be png/jpeg/gif/webp')
        expected_format, content_type = extension_mime[extension]
        if image_format != expected_format:
            return None, None, _common.OlivOS.L10NAPI.t('Image extension does not match content format')
        if file_name == '' or _common.os.path.splitext(file_name)[1].lower() != extension:
            file_name = 'image' + extension
        return {
            'bytes': file_data,
            'file_name': file_name,
            'content_type': content_type,
            'width': width,
            'height': height,
            'alt': _common.os.path.splitext(file_name)[0] or 'image',
            'md5': _common.hashlib.md5(file_data).hexdigest(),
            'sha1': _common.hashlib.sha1(file_data).hexdigest(),
            'sha256': _common.hashlib.sha256(file_data).hexdigest()
        }, None, None

    @_common._restore_qqguildv2_metadata
    def _read_markdown_resource_data(resource, max_size):
        if resource.startswith('base64://'):
            encoded = resource[9:]
            if len(encoded) > max_size * 2:
                raise ValueError(_common._policy.markdown_image_oversize_error())
            data = _common.base64.b64decode(encoded.encode('utf-8'))
            if len(data) > max_size:
                raise ValueError(_common._policy.markdown_image_oversize_error())
            return data
        if resource.startswith('data:') and ',' in resource:
            data_meta, data_raw = resource.split(',', 1)
            if data_meta.endswith(';base64'):
                if len(data_raw) > max_size * 2:
                    raise ValueError(_common._policy.markdown_image_oversize_error())
                data = _common.base64.b64decode(data_raw.encode('utf-8'))
            else:
                data = _common.parse.unquote_to_bytes(data_raw)
            if len(data) > max_size:
                raise ValueError(_common._policy.markdown_image_oversize_error())
            return data
        parsed = _common.parse.urlparse(resource)
        if parsed.scheme == 'file':
            file_path = _common.parse.unquote(parsed.path)
            if parsed.netloc != '':
                file_path = '//' + parsed.netloc + file_path
            if _common.re.match(r'^/[a-zA-Z]:/', file_path):
                file_path = file_path[1:]
        else:
            file_path = resource
        file_path = _common.OlivOS.contentAPI.resourcePathTransform('images', file_path)
        chunks = []
        total_size = 0
        with open(file_path, 'rb') as file_obj:
            while True:
                chunk = file_obj.read(_common._policy.MARKDOWN_IMAGE_READ_CHUNK_BYTES)
                if not chunk:
                    break
                total_size += len(chunk)
                if total_size > max_size:
                    raise ValueError(_common._policy.markdown_image_oversize_error())
                chunks.append(chunk)
        return b''.join(chunks)

    @_common._restore_qqguildv2_metadata
    def _api_response_data(api_obj):
        raw_obj = _common.init_api_json(api_obj.res)
        if not isinstance(raw_obj, dict):
            return None
        data = raw_obj.get('data', raw_obj)
        return data if isinstance(data, dict) else None

    @_common._restore_qqguildv2_metadata
    def _markdown_image_api_http_ok(api_obj):
        return (
            api_obj is not None
            and api_obj.res_code is not None
            and 200 <= api_obj.res_code < 300
        )

    @_common._restore_qqguildv2_metadata
    def _should_retry_markdown_image_api(api_obj):
        if api_obj is None or api_obj.res_code is None:
            return True
        if api_obj.res_code >= 500 or api_obj.res_code == 429:
            return True
        return _common.event_action._get_api_error_code(
            _common.init_api_json(api_obj.res)
        ) in _common._policy.qqMediaImageRetryErrorCodes

    @_common._restore_qqguildv2_metadata
    def _retry_markdown_image_api(do_call, is_success, should_retry=None):
        # 按总时长预算重试（指数退避），而不是固定次数：素材接口的临时故障
        # （40035006/5xx/429）恢复时间不定，预算兜底避免打穿后直接失败。
        # should_retry 可按阶段覆盖默认判定（如 complete 的 md5 不符不重试）。
        api_obj = None
        extra = None
        deadline = _common.time.monotonic() + _common._policy.qqMediaImageApiRetryBudget
        attempt = 0
        while True:
            api_obj = do_call()
            attempt += 1
            succeeded, extra = is_success(api_obj)
            if succeeded:
                return api_obj, extra
            delay = _common._policy.qqMediaImageApiRetryBaseDelay * (2 ** (attempt - 1))
            retryable = (
                _common.event_action._should_retry_markdown_image_api(api_obj)
                if should_retry is None
                else should_retry(api_obj)
            )
            if (
                _common.time.monotonic() + delay > deadline
                or not retryable
            ):
                break
            _common.time.sleep(delay)
        return api_obj, extra

    @_common._restore_qqguildv2_metadata
    def _complete_stage_retryable(api_obj):
        # 40035003 是 md5 与 COS ETag 不一致：同 md5 重试永远得到同样结果，
        # 重试无意义，交给外层整段重启换新上传与 ETag；其余可重试错误照常。
        if api_obj is None or api_obj.res_code is None:
            return True
        if api_obj.res_code >= 500 or api_obj.res_code == 429:
            return True
        return _common.event_action._get_api_error_code(
            _common.init_api_json(api_obj.res)
        ) == 40035006

    @_common._restore_qqguildv2_metadata
    def _format_markdown_image_api_failure(stage, api_obj):
        status = 'n/a' if api_obj is None or api_obj.res_code is None else str(api_obj.res_code)
        response = _common.OlivOS.L10NAPI.t('No response')
        if api_obj is not None and api_obj.res is not None:
            response = str(api_obj.res)
        if len(response) > _common._policy.API_ERROR_PREVIEW_LENGTH:
            response = response[:_common._policy.API_ERROR_PREVIEW_LENGTH] + '...'
        raw_obj = _common.init_api_json(None if api_obj is None else api_obj.res)
        if isinstance(raw_obj, dict):
            error_code = _common.event_action._get_api_error_code(raw_obj)
            error_message = raw_obj.get('message', raw_obj.get('msg'))
            if error_code is not None:
                response = '%s (error_code=%s)' % (response, error_code)
            if error_message is not None:
                response = '%s (message=%s)' % (response, str(error_message)[:_common._policy.API_ERROR_MESSAGE_LENGTH])
        return _common.OlivOS.L10NAPI.t(
            'Image {0} failed: HTTP {1} response: {2}',
            _common.OlivOS.L10NAPI.t(_common.qqMarkdownImageStageNames.get(stage, stage)),
            status,
            response,
        )

    @_common._restore_qqguildv2_metadata
    def _extract_markdown_image_api_meta(api_obj):
        http_status = None if api_obj is None else api_obj.res_code
        raw_obj = _common.init_api_json(None if api_obj is None else api_obj.res)
        error_code = _common.event_action._get_api_error_code(raw_obj)
        return http_status, error_code, raw_obj

    @_common._restore_qqguildv2_metadata
    def _validate_markdown_image_sizes(local_images, image_sizes):
        if image_sizes is None:
            return None, None
        if local_images is None:
            return None, 'image_sizes requires local_images'
        if type(image_sizes) is not dict:
            return None, 'image_sizes must be a dict'
        normalized = {}
        for name, size in image_sizes.items():
            if name not in local_images:
                return None, 'image_sizes keys must exist in local_images'
            if not isinstance(size, (tuple, list)) or len(size) != 2:
                return None, 'image_sizes values must be (width, height) positive integers'
            width, height = size
            if (
                not isinstance(width, int)
                or isinstance(width, bool)
                or not isinstance(height, int)
                or isinstance(height, bool)
                or width <= 0
                or height <= 0
            ):
                return None, 'image_sizes values must be (width, height) positive integers'
            normalized[name] = (int(width), int(height))
        return normalized, None

    @_common._restore_qqguildv2_metadata
    def _upload_markdown_image_pipeline(target_event, image_data):
        bot_info = _common.get_SDK_bot_info_from_Event(target_event)

        # complete 的 md5 依赖直传阶段的 ETag；一旦 prepare 的 upload_id 被消耗，
        # 后续阶段失败时只能整段重来（重新 prepare 换新 upload_id），不能只重发单步。
        @_common._restore_qqguildv2_metadata
        def upload_pipeline():
            @_common._restore_qqguildv2_metadata
            def prepare_once():
                prepare = _common.API.prepareMediaImage(bot_info)
                prepare.data.file_name = image_data['file_name']
                prepare.data.file_size = len(image_data['bytes'])
                prepare.data.content_type = image_data['content_type']
                prepare.data.md5 = image_data['md5']
                prepare.data.sha1 = image_data['sha1']
                prepare.do_api('POST')
                return prepare

            @_common._restore_qqguildv2_metadata
            def prepare_ok(api_obj):
                data = _common.event_action._api_response_data(api_obj)
                ok = (
                    _common.event_action._markdown_image_api_http_ok(api_obj)
                    and data is not None
                    and data.get('upload_id')
                    and data.get('presigned_url')
                )
                return ok, data if ok else None

            prepare, prepared = _common.event_action._retry_markdown_image_api(prepare_once, prepare_ok)
            if prepared is None:
                return None, None, _common.event_action._format_markdown_image_api_failure('prepare', prepare), prepare

            @_common._restore_qqguildv2_metadata
            def upload_once():
                upload = _common.API.uploadMediaImage(
                    prepared['presigned_url'],
                    image_data['content_type'],
                    image_data['bytes']
                )
                upload.do_api('PUT')
                return upload

            @_common._restore_qqguildv2_metadata
            def upload_ok(api_obj):
                if not _common.event_action._markdown_image_api_http_ok(api_obj):
                    return False, None
                try:
                    etag = api_obj.res_headers.get('ETag')
                except Exception:
                    etag = None
                if etag is None or str(etag).strip().strip('"') == '':
                    # 文档口径：单文件直传的 ETag 即文件 md5，缺头时回退本地 md5。
                    etag = image_data.get('md5')
                if etag is None or str(etag).strip().strip('"') == '':
                    return False, None
                return True, str(etag).strip().strip('"').lower()

            upload, etag = _common.event_action._retry_markdown_image_api(
                upload_once,
                upload_ok,
                # 预签名 URL 一经 PUT 就算被使用，COS 侧对已用 URL 重传行为不可靠：
                # 5xx 时直接失败，交给外层整段重启（重新 prepare 换新 URL）。
                should_retry=_common._restore_qqguildv2_metadata(lambda api_obj: False)
            )
            if etag is None:
                return None, None, _common.event_action._format_markdown_image_api_failure('upload', upload), upload

            @_common._restore_qqguildv2_metadata
            def complete_once():
                complete = _common.API.completeMediaImage(bot_info)
                complete.data.upload_id = prepared['upload_id']
                complete.data.md5 = etag
                complete.do_api('POST')
                return complete

            @_common._restore_qqguildv2_metadata
            def complete_ok(api_obj):
                data = _common.event_action._api_response_data(api_obj)
                ok = (
                    _common.event_action._markdown_image_api_http_ok(api_obj)
                    and data is not None
                    and data.get('url')
                    and data.get('image_id')
                )
                return ok, data if ok else None

            complete, completed = _common.event_action._retry_markdown_image_api(
                complete_once,
                complete_ok,
                should_retry=_common.event_action._complete_stage_retryable
            )
            if completed is None:
                return (
                    None,
                    None,
                    _common.event_action._format_markdown_image_api_failure('complete', complete),
                    complete
                )
            return {
                'image_id': str(completed['image_id']),
                'url': str(completed['url'])
            }, None, None, complete

        # 直传已占用预签名 URL 后再失败（5xx/40035003/40035006），或 complete 不可重试地失败
        # （如 md5 比对 40035003 用尽预算），upload_id 都已失效，整段重新 prepare 再试一次。
        # 服务端只校验扩展名与 content_type，实际内容不变，重跑是幂等的。
        # 永久性错误（配额 40035007、格式 40035001/40035002 等）重跑也无济于事，直接失败。
        uploaded, _, error, last_api = upload_pipeline()
        for _ in range(1, _common._policy.MARKDOWN_IMAGE_UPLOAD_ATTEMPTS):
            if error is None or not _common.event_action._should_retry_markdown_image_api(last_api):
                break
            _common.event_action._log_markdown_image(
                target_event,
                _common.OlivOS.L10NAPI.t('{0}; retrying the whole segment after requesting upload again', error),
            )
            uploaded, _, error, last_api = upload_pipeline()
        return uploaded, error, last_api

    @_common._restore_qqguildv2_metadata
    def _upload_markdown_image(target_event, image_data):
        uploaded, error, _ = _common.event_action._upload_markdown_image_pipeline(target_event, image_data)
        return uploaded, error

    @_common._restore_qqguildv2_metadata
    def upload_markdown_image(target_event, resource):
        res_data = _common.OlivOS.contentAPI.api_result_data_template.universal_result()
        res_data['data'].update({
            'image_id': None,
            'url': None,
            'width': None,
            'height': None,
            'http_status': None,
            'error_code': None,
            'error': None
        })
        if isinstance(resource, _common.os.PathLike):
            resource = _common.os.fspath(resource)
        if not isinstance(resource, str) or resource.strip() == '':
            res_data['data']['error'] = 'resource must be a non-empty string'
            return res_data
        if target_event is None or getattr(target_event, 'bot_info', None) is None:
            res_data['data']['error'] = 'bot_info is required'
            return res_data
        image_data, _, read_error = _common.event_action._read_markdown_image(target_event, resource)
        if read_error is not None:
            res_data['data']['error'] = read_error
            return res_data
        uploaded_image, upload_error, last_api = _common.event_action._upload_markdown_image_pipeline(
            target_event,
            image_data
        )
        http_status, error_code, _ = _common.event_action._extract_markdown_image_api_meta(last_api)
        if upload_error is not None or uploaded_image is None:
            _common._log_qq_api_failure(
                last_api,
                operation='upload_markdown_image',
                target_event=target_event,
                flag_success=False
            )
            res_data['data'].update({
                'http_status': http_status,
                'error_code': error_code,
                'error': upload_error or _common.OlivOS.L10NAPI.t('Image upload failed')
            })
            return res_data
        res_data['active'] = True
        res_data['data'].update({
            'image_id': str(uploaded_image['image_id']),
            'url': str(uploaded_image['url']),
            'width': int(image_data['width']),
            'height': int(image_data['height']),
            'http_status': http_status,
            'error_code': None,
            'error': None
        })
        return res_data

    @_common._restore_qqguildv2_metadata
    def delete_markdown_image(target_event, image_id):
        res_data = _common.OlivOS.contentAPI.api_result_data_template.universal_result()
        res_data['data'].update({
            'image_id': None,
            'http_status': None,
            'error_code': None,
            'error': None,
            'response': None
        })
        if image_id is None or isinstance(image_id, bool) or not isinstance(image_id, (str, int)):
            res_data['data']['error'] = 'image_id is required'
            return res_data
        image_id_str = str(image_id)
        if image_id_str == '':
            res_data['data']['error'] = 'image_id is required'
            return res_data
        res_data['data']['image_id'] = image_id_str
        if (
            image_id_str in ('.', '..')
            or any(
                ch.isspace() or ord(ch) < 32 or ch in ('/', '\\', '?', '#', '%')
                for ch in image_id_str
            )
        ):
            res_data['data']['error'] = 'image_id is invalid'
            return res_data
        if target_event is None or getattr(target_event, 'bot_info', None) is None:
            res_data['data']['error'] = 'bot_info is required'
            return res_data

        bot_info = _common.get_SDK_bot_info_from_Event(target_event)

        @_common._restore_qqguildv2_metadata
        def delete_once():
            delete = _common.API.deleteMediaImage(bot_info)
            delete.metadata.image_id = image_id_str
            delete.do_api('DELETE')
            return delete

        @_common._restore_qqguildv2_metadata
        def delete_ok(api_obj):
            if not _common.event_action._markdown_image_api_http_ok(api_obj):
                return False, None
            raw_obj = _common.init_api_json(api_obj.res)
            api_code = _common.event_action._get_api_error_code(raw_obj)
            return api_code in [None, 0], None

        delete, _ = _common.event_action._retry_markdown_image_api(delete_once, delete_ok)
        http_status, error_code, parsed_raw = _common.event_action._extract_markdown_image_api_meta(delete)
        ok = (
            _common.event_action._markdown_image_api_http_ok(delete)
            and error_code in [None, 0]
        )
        res_data['active'] = ok
        if not ok:
            _common._log_qq_api_failure(
                delete,
                operation='delete_markdown_image',
                target_event=target_event,
                flag_success=False
            )
        res_data['data'].update({
            'http_status': http_status,
            'error_code': None if ok else error_code,
            'error': None if ok else _common.event_action._format_markdown_image_api_failure('delete', delete),
            'response': (
                parsed_raw if parsed_raw is not None
                else (None if delete is None else delete.res)
            )
        })
        return res_data

    @_common._restore_qqguildv2_metadata
    def get_markdown_images(target_event, cursor=None):
        res_data = _common.OlivOS.contentAPI.api_result_data_template.universal_result()
        res_data['data'].update({
            'images': [],
            'next_cursor': '',
            'total': None,
            'http_status': None,
            'error_code': None,
            'error': None,
            'response': None
        })
        if cursor is not None and not isinstance(cursor, str):
            res_data['data']['error'] = 'cursor must be a string'
            return res_data
        if target_event is None or getattr(target_event, 'bot_info', None) is None:
            res_data['data']['error'] = 'bot_info is required'
            return res_data

        bot_info = _common.get_SDK_bot_info_from_Event(target_event)
        query_cursor = cursor if (cursor is not None and cursor != '') else None

        @_common._restore_qqguildv2_metadata
        def list_once():
            listing = _common.API.getMediaImages(bot_info)
            if query_cursor is not None:
                listing.query = {'cursor': query_cursor}
            listing.do_api('GET')
            return listing

        @_common._restore_qqguildv2_metadata
        def list_ok(api_obj):
            if not _common.event_action._markdown_image_api_http_ok(api_obj):
                return False, None
            raw_obj = _common.init_api_json(api_obj.res)
            if not isinstance(raw_obj, dict):
                return False, None
            api_code = _common.event_action._get_api_error_code(raw_obj)
            if api_code not in [None, 0]:
                return False, None
            data = raw_obj.get('data', raw_obj)
            if not isinstance(data, dict):
                return False, None
            raw_images = data.get('images', None)
            if raw_images is not None and not isinstance(raw_images, list):
                return False, None
            return True, (raw_obj, data)

        listing, payload = _common.event_action._retry_markdown_image_api(list_once, list_ok)
        http_status, error_code, parsed_raw = _common.event_action._extract_markdown_image_api_meta(listing)
        if payload is None:
            _common._log_qq_api_failure(
                listing,
                operation='get_markdown_images',
                target_event=target_event,
                flag_success=False
            )
            res_data['data'].update({
                'http_status': http_status,
                'error_code': error_code,
                'error': _common.event_action._format_markdown_image_api_failure('list', listing),
                'response': (
                    parsed_raw if parsed_raw is not None
                    else (None if listing is None else listing.res)
                )
            })
            return res_data
        raw_obj, data = payload
        raw_images = data.get('images', None)
        images = _common.copy.deepcopy(raw_images) if isinstance(raw_images, list) else []
        raw_next_cursor = data.get('next_cursor', '')
        next_cursor = '' if raw_next_cursor is None else str(raw_next_cursor)
        total = data.get('total', None)
        res_data['active'] = True
        res_data['data'].update({
            'images': images,
            'next_cursor': next_cursor,
            'total': total,
            'http_status': http_status,
            'error_code': None,
            'error': None,
            'response': raw_obj
        })
        return res_data

    @_common._restore_qqguildv2_metadata
    def _delete_markdown_images(target_event, image_records):
        for image in image_records:
            try:
                result = _common.event_action.delete_markdown_image(target_event, image['image_id'])
                if not result.get('active', False):
                    _common.event_action._log_markdown_image(
                        target_event,
                        _common.OlivOS.L10NAPI.t(
                            'Temporary image cleanup failed: image_id={0}, '
                            'still failed after retry (HTTP {1})',
                            image['image_id'],
                            result.get('data', {}).get('http_status'),
                        )
                    )
            except Exception as exc:
                _common.event_action._log_markdown_image(
                    target_event,
                    _common.OlivOS.L10NAPI.t('Temporary image cleanup failed: {0}', exc)
                )

    @_common._restore_qqguildv2_metadata
    def _parse_markdown_image_edge(value):
        if value is None or isinstance(value, bool):
            return None
        if isinstance(value, int):
            return value if value >= 1 else None
        text = str(value).strip()
        if not text.isdecimal():
            return None
        try:
            edge = int(text)
        except ValueError:
            return None
        return edge if edge >= 1 else None

    @_common._restore_qqguildv2_metadata
    def _resolve_markdown_image_size(width, height, req_width=None, req_height=None):
        if req_width is not None and req_height is not None:
            return req_width, req_height
        if req_width is not None:
            return req_width, max(1, round(_common.Fraction(height * req_width, width)))
        if req_height is not None:
            return max(1, round(_common.Fraction(width * req_height, height))), req_height
        return width, height

    @_common._restore_qqguildv2_metadata
    def _get_message_image_size(target_event, segment):
        raw_width = segment.data.get('width')
        raw_height = segment.data.get('height')
        width = _common.event_action._parse_markdown_image_edge(raw_width)
        height = _common.event_action._parse_markdown_image_edge(raw_height)
        if (raw_width is not None and width is None) or (raw_height is not None and height is None):
            _common.event_action._log_markdown_image(
                target_event,
                _common.OlivOS.L10NAPI.t(
                    'Invalid Markdown image width/height ignored; valid edges or original pixels are used'
                )
            )
        return None if width is None and height is None else (width, height)

    @_common._restore_qqguildv2_metadata
    def _upload_markdown_images(target_event, local_images, image_sizes=None):
        uploaded = {}
        replacements = {}
        for name, resource in local_images.items():
            if not isinstance(name, str) or name == '':
                return None, None, _common.OlivOS.L10NAPI.t('Local image name cannot be empty')
            image_data, _, error = _common.event_action._read_markdown_image(target_event, resource)
            if error is not None:
                return None, list(uploaded.values()), '%s: %s' % (name, error)
            digest = image_data['sha256']
            if digest not in uploaded:
                uploaded_image, error = _common.event_action._upload_markdown_image(target_event, image_data)
                if error is not None:
                    return None, list(uploaded.values()), '%s: %s' % (name, error)
                uploaded[digest] = {
                    **uploaded_image,
                    'width': image_data['width'],
                    'height': image_data['height']
                }
            image = uploaded[digest]
            override_size = None if not image_sizes else image_sizes.get(name)
            width, height = image['width'], image['height']
            if override_size is not None:
                try:
                    req_width, req_height = _common.event_action._resolve_markdown_image_size(
                        image['width'], image['height'], override_size[0], override_size[1]
                    )
                    # 不设像素上限，但超出解释器整数转字符串位数限制的值无法写进 Markdown。
                    width, height = str(req_width), str(req_height)
                except (ValueError, OverflowError):
                    _common.event_action._log_markdown_image(
                        target_event,
                        _common.OlivOS.L10NAPI.t(
                            'Invalid Markdown image width/height ignored; valid edges or original pixels are used'
                        )
                    )
            replacements[name] = '![%s #%spx #%spx](%s)' % (
                name,
                width, height, image['url']
            )
        return replacements, list(uploaded.values()), None

    @_common._restore_qqguildv2_metadata
    def _markdown_image_fallback_message(content, local_images):
        if not isinstance(content, str) or not isinstance(local_images, dict):
            return None
        names = sorted(local_images, key=len, reverse=True)
        if any(not isinstance(name, str) or name == '' for name in names):
            return None
        pattern = _common.re.compile(r'\{\{(' + '|'.join(_common.re.escape(name) for name in names) + r')\}\}')
        segments = []
        cursor = 0
        for match in pattern.finditer(content):
            if match.start() > cursor:
                segments.append(_common.OlivOS.messageAPI.PARA.text(content[cursor:match.start()]))
            name = match.group(1)
            segments.append(_common.OlivOS.messageAPI.PARA.image(local_images[name]))
            cursor = match.end()
        if cursor < len(content):
            segments.append(_common.OlivOS.messageAPI.PARA.text(content[cursor:]))
        return _common.OlivOS.messageAPI.Message_templet('olivos_para', segments)

    @_common._restore_qqguildv2_metadata
    def _replace_markdown_image_markers(content, replacements):
        if not replacements:
            return content
        pattern = _common.re.compile(
            r'\{\{('
            + '|'.join(_common.re.escape(name) for name in sorted(replacements, key=len, reverse=True))
            + r')\}\}'
        )
        return pattern.sub(_common._restore_qqguildv2_metadata(lambda match: replacements[match.group(1)]), content)

    @_common._restore_qqguildv2_metadata
    def _send_markdown_mixed_message(
        target_event,
        chat_type,
        chat_id,
        message,
        reply_msg_id=None,
        quote_msg_id=None,
        event_id=None,
        force_active=False,
        *,
        ignore_event_passive=False,
        passive_route=None
    ):
        content_parts = []
        image_sources = {}
        image_sizes = {}
        image_segments = []
        has_text_content = False
        # 平台可以发送带引用的 Markdown 图文消息；只是低版本 QQ 客户端存在兼容问题，
        # 发送时由 create_markdown_message 输出一条警告日志提醒开发者。
        if quote_msg_id is None:
            quote_msg_id = _common.event_action._get_message_reference_id(message)
        for segment in message.data:
            if isinstance(segment, _common.OlivOS.messageAPI.PARA.reply):
                continue
            elif isinstance(segment, _common.OlivOS.messageAPI.PARA.text):
                text_content = segment.OP()
                content_parts.append(('text', text_content))
                has_text_content = has_text_content or text_content.strip() != ''
            elif isinstance(segment, _common.OlivOS.messageAPI.PARA.at):
                content_parts.append(('text', _common.markdown_tag.at_para(segment, flag_qq=True)))
                has_text_content = True
            elif isinstance(segment, _common.OlivOS.messageAPI.PARA.image):
                resource = _common.event_action._get_message_resource(segment)
                if resource is None:
                    return None, _common.OlivOS.L10NAPI.t('Image resource is empty')
                name = 'image_%s' % len(image_segments)
                image_sources[name] = resource
                image_size = _common.event_action._get_message_image_size(target_event, segment)
                if image_size is not None:
                    image_sizes[name] = image_size
                image_segments.append(name)
                content_parts.append(('image', name))
            else:
                return None, _common.OlivOS.L10NAPI.t(
                    'Mixed Markdown contains unsupported media segments: {0}',
                    type(segment).__name__,
                )
        if not image_segments or not has_text_content:
            return None, _common.OlivOS.L10NAPI.t('Message is not mixed text and images')
        if image_sizes:
            replacements, uploaded, error = _common.event_action._upload_markdown_images(
                target_event,
                image_sources,
                image_sizes=image_sizes
            )
        else:
            replacements, uploaded, error = _common.event_action._upload_markdown_images(
                target_event,
                image_sources
            )
        if error is not None:
            _common.event_action._delete_markdown_images(target_event, uploaded or [])
            return None, error
        content = ''.join(
            replacements[value] if part_type == 'image' else value
            for part_type, value in content_parts
        )
        result = _common.event_action.create_markdown_message(
            target_event,
            chat_type,
            chat_id,
            {'content': content},
            msg_id=reply_msg_id,
            event_id=event_id,
            quote_msg_id=quote_msg_id,
            force_active=force_active,
            ignore_event_passive=ignore_event_passive,
            passive_route=passive_route
        )
        status, image_action = _common._dispose_qq_markdown_send_images(target_event, result, uploaded)
        if image_action == 'stop':
            return result, None
        if image_action == 'fallback':
            if event_id is not None and result['data'].get('passive_fallback'):
                event_id, force_active = None, True
            fallback_result = _common.event_action.send_qq_msg(
                target_event,
                chat_id,
                message,
                reply_msg_id=reply_msg_id,
                flag_direct=chat_type == 'qq_private',
                quote_msg_id=quote_msg_id,
                event_id=event_id,
                force_active=force_active,
                allow_markdown=False,
                ignore_event_passive=ignore_event_passive,
                passive_route=passive_route
            )
            fallback_result.setdefault('data', {})['markdown_fallback'] = (
                _common.OlivOS.L10NAPI.t('Markdown send rejected (HTTP {0})', status)
            )
            return fallback_result, None
        return result, None

    @_common._restore_qqguildv2_metadata
    def create_markdown_message(
        target_event,
        chat_type,
        chat_id,
        markdown,
        msg_id=None,
        event_id=None,
        keyboard=None,
        quote_msg_id=None,
        force_verify_image_resource=None,
        local_images=None,
        force_active=False,
        image_sizes=None,
        *,
        ignore_event_passive=False,
        passive_route=None
    ):
        res_data = _common.OlivOS.contentAPI.api_result_data_template.universal_result()
        res_data['data']['chat_type'] = str(chat_type)
        res_data['data']['chat_id'] = None if chat_id is None else str(chat_id)

        if chat_type not in ['qq_group', 'qq_private', 'guild_channel', 'guild_private']:
            res_data['data']['error'] = 'unsupported chat_type'
            return res_data
        if force_active and (msg_id is not None or event_id is not None):
            # 互斥校验不限定 local_images：不带本地图时同样生效，
            # 避免静默丢弃 msg_id/event_id 让调用方误以为被动回复会生效。
            res_data['data']['error'] = 'force_active cannot be combined with msg_id or event_id'
            return res_data
        if local_images is not None:
            if chat_type not in ['qq_group', 'qq_private']:
                res_data['data']['error'] = 'local_images only supports qq_group and qq_private'
                return res_data
            if type(local_images) is not dict or len(local_images) == 0:
                res_data['data']['error'] = 'local_images must be a non-empty dict'
                return res_data
        normalized_image_sizes, image_sizes_error = _common.event_action._validate_markdown_image_sizes(
            local_images,
            image_sizes
        )
        if image_sizes_error is not None:
            res_data['data']['error'] = image_sizes_error
            return res_data
        if chat_id is None or str(chat_id) == '':
            res_data['data']['error'] = 'chat_id is required'
            return res_data
        if type(markdown) is not dict or len(markdown) == 0:
            res_data['data']['error'] = 'markdown must be a non-empty dict'
            return res_data

        flag_content = (
            type(markdown.get('content', None)) is str
            and markdown.get('content', '') != ''
        )
        flag_template = (
            type(markdown.get('custom_template_id', None)) is str
            and markdown.get('custom_template_id', '') != ''
        )
        if flag_content == flag_template:
            res_data['data']['error'] = 'markdown requires either content or custom_template_id'
            return res_data
        keyboard_error = _common.event_action._validate_keyboard_permissions(keyboard, chat_type)
        if keyboard_error is not None:
            res_data['data']['error'] = keyboard_error
            return res_data
        if msg_id is not None and event_id is not None:
            res_data['data']['error'] = 'msg_id and event_id are mutually exclusive'
            return res_data
        if 'params' in markdown and type(markdown['params']) is not list:
            res_data['data']['error'] = 'markdown params must be a list'
            return res_data
        if (
            'force_verify_image_resource' in markdown
            and type(markdown['force_verify_image_resource']) is not bool
        ):
            res_data['data']['error'] = (
                'markdown force_verify_image_resource must be a boolean'
            )
            return res_data
        if (
            force_verify_image_resource is not None
            and type(force_verify_image_resource) is not bool
        ):
            res_data['data']['error'] = (
                'force_verify_image_resource must be a boolean'
            )
            return res_data
        if (
            chat_type not in ['qq_group', 'qq_private']
            and (
                'force_verify_image_resource' in markdown
                or force_verify_image_resource is not None
            )
        ):
            res_data['data']['error'] = (
                'force_verify_image_resource only supports qq_group and qq_private'
            )
            return res_data
        markdown = _common.copy.deepcopy(markdown)
        fallback_markdown_content = markdown.get('content', None)
        if local_images is not None:
            markdown_content = markdown.get('content', None)
            if not isinstance(markdown_content, str):
                res_data['data']['error'] = 'local_images requires Markdown content'
                return res_data
            if any(
                not isinstance(name, str)
                or name == ''
                or '{{%s}}' % name not in markdown_content
                for name in local_images
            ):
                res_data['data']['error'] = 'every local image needs a matching {{name}} marker'
                return res_data
            if normalized_image_sizes:
                replacements, uploaded, upload_error = _common.event_action._upload_markdown_images(
                    target_event,
                    local_images,
                    image_sizes=normalized_image_sizes
                )
            else:
                replacements, uploaded, upload_error = _common.event_action._upload_markdown_images(
                    target_event,
                    local_images
                )
            if upload_error is not None:
                _common.event_action._delete_markdown_images(target_event, uploaded or [])
                _common.event_action._log_markdown_image(
                    target_event,
                    _common.OlivOS.L10NAPI.t('{0}; falling back to the original text/image send flow', upload_error)
                )
                fallback_message = _common.event_action._markdown_image_fallback_message(
                    markdown_content,
                    local_images
                )
                if fallback_message is None:
                    res_data['data']['error'] = upload_error
                    return res_data
                fallback_result = _common.event_action.send_qq_msg(
                    target_event,
                    chat_id,
                    fallback_message,
                    reply_msg_id=msg_id,
                    flag_direct=chat_type == 'qq_private',
                    quote_msg_id=quote_msg_id,
                    event_id=event_id,
                    force_active=force_active,
                    allow_markdown=False,
                    ignore_event_passive=ignore_event_passive,
                    passive_route=passive_route
                )
                fallback_result.setdefault('data', {})['markdown_fallback'] = upload_error
                return fallback_result
            markdown_content = _common.event_action._replace_markdown_image_markers(
                markdown_content,
                replacements
            )
            markdown['content'] = markdown_content
        else:
            uploaded = []
        if force_verify_image_resource is not None:
            markdown['force_verify_image_resource'] = force_verify_image_resource
        if chat_type in ['guild_channel', 'guild_private']:
            markdown = _common.event_action._normalize_guild_markdown(
                markdown,
                allow_at_all=chat_type == 'guild_channel'
            )

        if chat_type in ['qq_group', 'qq_private']:
            if force_active:
                msg_id = event_id = passive_route = None
            elif not ignore_event_passive and passive_route is None:
                msg_id, event_id = _common.event_action._resolve_qq_passive_ids(
                    target_event,
                    chat_type,
                    chat_id,
                    msg_id=msg_id,
                    event_id=event_id
                )
            allow_active_fallback = (
                msg_id is not None or event_id is not None
            )
            if passive_route is None:
                passive_route = _common.event_action._make_qq_passive_route(
                    target_event, chat_type, chat_id, msg_id, event_id, enabled=not force_active
                )
        else:
            allow_active_fallback = False

        this_msg = None
        if chat_type == 'qq_group':
            this_msg = _common.API.sendQQMessage(_common.get_SDK_bot_info_from_Event(target_event))
            this_msg.metadata.group_openid = str(chat_id)
            this_msg.data.msg_type = 2
        elif chat_type == 'qq_private':
            this_msg = _common.API.sendQQDirectMessage(_common.get_SDK_bot_info_from_Event(target_event))
            this_msg.metadata.openid = str(chat_id)
            this_msg.data.msg_type = 2
        elif chat_type == 'guild_channel':
            this_msg = _common.API.sendMessage(_common.get_SDK_bot_info_from_Event(target_event))
            this_msg.metadata.channel_id = str(chat_id)
        elif chat_type == 'guild_private':
            this_msg = _common.API.sendDirectMessage(_common.get_SDK_bot_info_from_Event(target_event))
            this_msg.metadata.guild_id = str(chat_id)

        this_msg.data.markdown = markdown
        tmp_markdown_content = markdown.get('content', None)
        if type(tmp_markdown_content) is str and tmp_markdown_content != '':
            tmp_log_content = _common.event_action._get_qq_log_text_preview(tmp_markdown_content)
        else:
            tmp_log_content = _common.event_action._get_qq_log_text_preview(
                'template=%s params=%s' % (
                    str(markdown.get('custom_template_id', '')),
                    str(markdown.get('params', []))
                )
            )
        this_msg.data.keyboard = keyboard
        if quote_msg_id is not None and str(quote_msg_id) != '':
            this_msg.data.message_reference = {'message_id': str(quote_msg_id)}
            if chat_type in ['qq_group', 'qq_private']:
                _common.event_action._log_markdown_quote_warning(target_event)
        res_data = _common.event_action._send_qq_api(
            target_event,
            this_msg,
            chat_type,
            chat_id,
            msg_id,
            event_id,
            allow_active_fallback=allow_active_fallback,
            # 带本地图片时不要在长度降级里把 markdown 转成纯文本（那会丢图），
            # 交给下面的图文回退流程处理。
            allow_length_fallback=local_images is None,
            passive_route=passive_route
        )
        _common.event_action._attach_qq_log_content(res_data, tmp_log_content)

        if local_images is not None:
            result_status, image_action = _common._dispose_qq_markdown_send_images(target_event, res_data, uploaded)
            if image_action == 'stop':
                return res_data
            if image_action == 'fallback':
                fallback_message = _common.event_action._markdown_image_fallback_message(
                    fallback_markdown_content,
                    local_images
                )
                if fallback_message is not None:
                    if event_id is not None and res_data['data'].get('passive_fallback'):
                        event_id, force_active = None, True
                    fallback_result = _common.event_action.send_qq_msg(
                        target_event,
                        chat_id,
                        fallback_message,
                        reply_msg_id=msg_id,
                        flag_direct=chat_type == 'qq_private',
                        quote_msg_id=quote_msg_id,
                        event_id=event_id,
                        force_active=force_active,
                        allow_markdown=False,
                        ignore_event_passive=True,
                        passive_route=passive_route
                    )
                    fallback_result.setdefault('data', {})['markdown_fallback'] = (
                        _common.OlivOS.L10NAPI.t('Markdown send rejected (HTTP {0})', result_status)
                    )
                    return fallback_result

        if not res_data['active'] and target_event.log_func is not None:
            _common._log_qq_rich_message_failure(target_event, this_msg, 'create_markdown_message')
        return res_data

    @_common._restore_qqguildv2_metadata
    def _is_https_url(value):
        if type(value) is not str or value == '':
            return False
        parsed = _common.parse.urlparse(value)
        return parsed.scheme.lower() == 'https' and parsed.netloc != ''

    @_common._restore_qqguildv2_metadata
    def _validate_card_message(card):
        if type(card) is not dict or len(card) == 0:
            return 'card must be a non-empty dict', None
        card = _common.copy.deepcopy(card)
        card_type = card.get('type', None)
        if card_type is None or card_type == '':
            card_type = 'tuwen'
            card['type'] = card_type
        if type(card_type) is not str:
            return 'card type must be a string', None
        if card_type not in _common._policy.qqCardMessageTypes:
            return 'unsupported card type: %s' % card_type, None
        content = card.get('content', None)
        if type(content) is not dict:
            return 'card content must be a dict', None
        rules = _common._policy.qqCardMessageTypes[card_type]
        for field, limit in rules.items():
            value = content.get(field, None)
            if type(limit) is tuple:
                min_len, max_len = limit
                if type(value) is not str:
                    return 'card content.%s must be a string' % field, None
                if len(value) < min_len or len(value) > max_len:
                    return (
                        'card content.%s must be %s-%s characters'
                        % (field, min_len, max_len)
                    ), None
                continue
            if type(value) is not str:
                return 'card content.%s must be a string' % field, None
            if len(value) < 1 or len(value) > limit:
                return (
                    'card content.%s must be 1-%s characters' % (field, limit)
                ), None
            if not _common.event_action._is_https_url(value):
                return 'card content.%s must be an https URL' % field, None
        return None, card

    @_common._restore_qqguildv2_metadata
    def create_card_message(
        target_event,
        chat_type,
        chat_id,
        card,
        msg_id=None,
        event_id=None,
        keyboard=None,
        quote_msg_id=None,
        force_active=False
    ):
        res_data = _common.OlivOS.contentAPI.api_result_data_template.universal_result()
        res_data['data']['chat_type'] = str(chat_type)
        res_data['data']['chat_id'] = None if chat_id is None else str(chat_id)

        if chat_type not in ['qq_group', 'qq_private']:
            res_data['data']['error'] = (
                'create_card_message only supports qq_group and qq_private'
            )
            return res_data
        if force_active and (msg_id is not None or event_id is not None):
            res_data['data']['error'] = (
                'force_active cannot be combined with msg_id or event_id'
            )
            return res_data
        if chat_id is None or str(chat_id) == '':
            res_data['data']['error'] = 'chat_id is required'
            return res_data
        card_error, card = _common.event_action._validate_card_message(card)
        if card_error is not None:
            res_data['data']['error'] = card_error
            return res_data
        keyboard_error = _common.event_action._validate_keyboard_permissions(keyboard, chat_type)
        if keyboard_error is not None:
            res_data['data']['error'] = keyboard_error
            return res_data
        if msg_id is not None and event_id is not None:
            res_data['data']['error'] = 'msg_id and event_id are mutually exclusive'
            return res_data

        if force_active:
            msg_id, event_id = None, None
        else:
            msg_id, event_id = _common.event_action._resolve_qq_passive_ids(
                target_event,
                chat_type,
                chat_id,
                msg_id=msg_id,
                event_id=event_id
            )
        allow_active_fallback = msg_id is not None or event_id is not None

        if chat_type == 'qq_group':
            this_msg = _common.API.sendQQMessage(_common.get_SDK_bot_info_from_Event(target_event))
            this_msg.metadata.group_openid = str(chat_id)
        else:
            this_msg = _common.API.sendQQDirectMessage(_common.get_SDK_bot_info_from_Event(target_event))
            this_msg.metadata.openid = str(chat_id)
        this_msg.data.msg_type = 8
        this_msg.data.card = card
        this_msg.data.keyboard = keyboard
        if quote_msg_id is not None and str(quote_msg_id) != '':
            this_msg.data.message_reference = {'message_id': str(quote_msg_id)}

        card_content = card.get('content', {})
        tmp_log_content = _common.event_action._get_qq_log_text_preview(
            '%s\n%s' % (
                card_content.get('title', ''),
                card_content.get('description', '')
            )
        )
        res_data = _common.event_action._send_qq_api(
            target_event,
            this_msg,
            chat_type,
            chat_id,
            msg_id,
            event_id,
            allow_active_fallback=allow_active_fallback,
            use_passive_pool=not force_active
        )
        _common.event_action._attach_qq_log_content(res_data, tmp_log_content)

        if not res_data['active'] and target_event.log_func is not None:
            _common._log_qq_rich_message_failure(target_event, this_msg, 'create_card_message')
        return res_data
