# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/qqGuildv2SDKResource.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   普通富媒体上传、分片与上传缓存操作
'''


from . import qqGuildv2SDKCommon as _common


@_common._restore_qqguildv2_metadata
def _get_cached_resource_upload(cache_key):
    """命中未过期的 file_info 缓存时直接复用，避免重复上传同一富媒体资源。"""
    now = _common.time.monotonic()
    with _common.sdkResourceUploadInfoLock:
        cache_data = _common.sdkResourceUploadInfo.get(cache_key, None)
        if cache_data is None:
            return None
        if cache_data['expires_at'] <= now:
            _common.sdkResourceUploadInfo.pop(cache_key, None)
            return None
        return cache_data['file_info']


@_common._restore_qqguildv2_metadata
def _cache_resource_upload(cache_key, file_info, ttl):
    """按平台返回的 ttl 缓存 file_info；0 表示长期有效，其余留出安全余量。"""
    try:
        ttl_value = float(ttl)
    except (TypeError, ValueError):
        return
    if ttl_value < 0:
        return
    now = _common.time.monotonic()
    if ttl_value == 0:
        expires_at = now + _common._policy.sdkResourceUploadTTLLongTerm
    else:
        ttl_value -= _common._policy.sdkResourceUploadTTLMargin
        if ttl_value <= 0:
            return
        expires_at = now + ttl_value
    with _common.sdkResourceUploadInfoLock:
        if (
            cache_key not in _common.sdkResourceUploadInfo
            and len(_common.sdkResourceUploadInfo) >= _common._policy.sdkResourceUploadInfoMaxSize
        ):
            expired_keys = [
                key_this
                for key_this, data_this in _common.sdkResourceUploadInfo.items()
                if data_this['expires_at'] <= now
            ]
            for key_this in expired_keys:
                _common.sdkResourceUploadInfo.pop(key_this, None)
            if len(_common.sdkResourceUploadInfo) >= _common._policy.sdkResourceUploadInfoMaxSize:
                oldest_key = min(
                    _common.sdkResourceUploadInfo,
                    key=_common._restore_qqguildv2_metadata(
                        lambda key_this: _common.sdkResourceUploadInfo[key_this]['expires_at']
                    )
                )
                _common.sdkResourceUploadInfo.pop(oldest_key, None)
        _common.sdkResourceUploadInfo[cache_key] = {
            'file_info': file_info,
            'expires_at': expires_at
        }


class event_action_common(object):
    @_common._restore_qqguildv2_metadata
    def _get_qq_upload_context_error(target_event, flag_direct):
        target_data = getattr(target_event, 'data', None)
        extend_data = getattr(target_data, 'extend', None)
        if not isinstance(extend_data, dict) or 'flag_from_qq' not in extend_data:
            return None
        if not extend_data.get('flag_from_qq', False):
            return 'QQ group/C2C file upload is unavailable in a guild context'
        if extend_data.get('flag_from_direct', False) != flag_direct:
            return 'current QQ event chat type does not match the file upload target'
        return None

    # ============ QQ 文件上传 ============
    @_common._restore_qqguildv2_metadata
    def _make_resource_upload_result(chat_type, chat_id, file_info, operation):
        res_data = _common.OlivOS.contentAPI.api_result_data_template.universal_result()
        res_data['active'] = file_info is not None
        res_data['data'].update({
            'operation': operation,
            'chat_type': chat_type,
            'chat_id': None if chat_id is None else str(chat_id),
            'file_info': file_info
        })
        return res_data

    # 富媒体优先使用 URL；自定义音乐使用 audio 字段中的实际音频资源。
    @_common._restore_qqguildv2_metadata
    def _get_message_resource(message_para):
        if message_para.data is None:
            return None
        if isinstance(message_para, _common.OlivOS.messageAPI.PARA.music):
            resource_keys = ['audio']
        else:
            resource_keys = ['path', 'url', 'file']
        for data_key in resource_keys:
            data_value = message_para.data.get(data_key, None)
            if data_value is None:
                continue
            data_value = str(data_value)
            if data_value not in ['', 'None']:
                return data_value
        return None

    # 读取 OlivOS 支持的 base64、data URI、file URI 或本地资源
    @_common._restore_qqguildv2_metadata
    def _get_local_resource_data(url: str, type_path: str = 'images'):
        if url.startswith('base64://'):
            return _common.base64.b64decode(url[9:].encode('utf-8'))
        if url.startswith('data:') and ',' in url:
            data_meta, data_raw = url.split(',', 1)
            if data_meta.endswith(';base64'):
                return _common.base64.b64decode(data_raw.encode('utf-8'))
            return _common.parse.unquote_to_bytes(data_raw)

        url_parsed = _common.parse.urlparse(url)
        if url_parsed.scheme == 'file':
            file_path = _common.parse.unquote(url_parsed.path)
            if url_parsed.netloc != '':
                file_path = '//' + url_parsed.netloc + file_path
            if _common.re.match(r'^/[a-zA-Z]:/', file_path):
                file_path = file_path[1:]
        else:
            file_path = url
        file_path = _common.OlivOS.contentAPI.resourcePathTransform(type_path, file_path)
        with open(file_path, 'rb') as file_obj:
            return file_obj.read()

    # 频道远程图片走 image，本地/二进制图片走 file_image 表单字段
    @_common._restore_qqguildv2_metadata
    def _get_channel_image_data(url: str):
        url_parsed = _common.parse.urlparse(url)
        if url_parsed.scheme in ['http', 'https']:
            return {'image': url}
        try:
            file_data = _common.event_action._get_local_resource_data(url, 'images')
            file_name = _common.os.path.basename(_common.parse.unquote(url_parsed.path))
            if file_name == '' or '.' not in file_name:
                file_name = str(_common.uuid.uuid4()) + '.png'
            file_mime = _common.mimetypes.guess_type(file_name)[0]
            if file_mime is None or not file_mime.startswith('image/'):
                file_mime = 'image/png'
            return {'file_image': (file_name, file_data, file_mime)}
        except Exception:
            _common.traceback.print_exc()
            return None

    # QQ 富媒体必须先上传获取 file_info，再由 send_qq_msg 调用消息发送接口。
    # 远程资源交平台拉取；本地小文件 base64 直传，直传失败或超限时走文档的分片上传；
    # 成功结果按平台返回的 ttl 缓存，同一资源有效期内重发免重复上传。
    @_common._restore_qqguildv2_metadata
    def setResourceUploadFast(
        target_event,
        url: str,
        chat_id,
        type_path: str,
        type_chat: str,
        file_name=None,
        flag_send_msg=False
    ):
        file_type_map = {
            'images': 1,
            'videos': 2,
            'audios': 3,
            'files': 4
        }
        file_type = file_type_map.get(type_path, 4)
        try:
            url_parsed = _common.parse.urlparse(url)
            flag_remote = url_parsed.scheme in ['http', 'https']
            file_data = None
            if flag_remote:
                if type_path == 'files':
                    file_name = _common.event_action._get_resource_file_name(
                        url,
                        type_path=type_path,
                        file_name=file_name
                    )
                resource_key = 'url:%s' % url
            else:
                file_data = _common.event_action._get_local_resource_data(url, type_path)
                file_name = _common.event_action._get_resource_file_name(
                    url,
                    type_path=type_path,
                    file_name=file_name
                )
                resource_key = 'md5:%s:%d' % (
                    _common.hashlib.md5(file_data).hexdigest(),
                    len(file_data)
                )
            cache_key = (
                str(target_event.bot_info.hash),
                str(type_chat),
                str(chat_id),
                str(file_type),
                resource_key
            )
            if not flag_send_msg:
                file_info = _common._get_cached_resource_upload(cache_key)
                if file_info is not None:
                    return file_info

            ttl = None
            if flag_remote:
                # 远程资源直接交给 QQ 平台拉取，避免 OlivOS 额外下载和重复编码。
                file_info, ttl, _ = _common.event_action._upload_resource_direct(
                    target_event,
                    chat_id,
                    type_chat,
                    file_type,
                    url=url,
                    file_name=file_name,
                    flag_send_msg=flag_send_msg
                )
            else:
                if len(file_data) <= _common._policy.sdkResourceUploadDirectMaxSize:
                    file_info, ttl, rate_limited = _common.event_action._upload_resource_direct(
                        target_event,
                        chat_id,
                        type_chat,
                        file_type,
                        file_data=file_data,
                        file_name=file_name,
                        flag_send_msg=flag_send_msg
                    )
                    if file_info is None and not rate_limited:
                        # file_data 直传失败时回退到文档的分片上传流程。
                        file_info, ttl = _common.event_action._upload_resource_chunked(
                            target_event,
                            chat_id,
                            type_chat,
                            file_type,
                            file_data,
                            file_name,
                            flag_send_msg=flag_send_msg
                        )
                else:
                    # 大文件按文档走分片上传，避免超长 base64 请求体。
                    file_info, ttl = _common.event_action._upload_resource_chunked(
                        target_event,
                        chat_id,
                        type_chat,
                        file_type,
                        file_data,
                        file_name,
                        flag_send_msg=flag_send_msg
                    )
            if file_info is not None and not flag_send_msg:
                _common._cache_resource_upload(cache_key, file_info, ttl)
            return file_info
        except Exception:
            _common.traceback.print_exc()
            return None

    # 富媒体直传：远程资源传 url，本地资源传 base64 file_data；
    # 普通消息传输不直接发消息，upload_*_file 调用则将 flag_send_msg 设为 True。
    @_common._restore_qqguildv2_metadata
    def _upload_resource_direct(
        target_event,
        chat_id,
        type_chat,
        file_type,
        url=None,
        file_data=None,
        file_name=None,
        flag_send_msg=False
    ):
        msg_upload_api = _common.API.setResourcePictureUpload(_common.get_SDK_bot_info_from_Event(target_event))
        msg_upload_api.resource_type = type_chat
        msg_upload_api.metadata.openid = str(chat_id)
        msg_upload_api.data.file_type = file_type
        msg_upload_api.data.file_name = file_name
        msg_upload_api.data.srv_send_msg = flag_send_msg
        if url is not None:
            msg_upload_api.data.url = url
        elif file_data is not None:
            msg_upload_api.data.file_data = _common.base64.b64encode(file_data).decode('ascii')
        msg_upload_api.do_api('POST')
        file_info, ttl = _common.event_action._parse_resource_upload_result(msg_upload_api)
        if file_info is None:
            _common.event_action._check_qq_group_api_obj_suspect(
                target_event, type_chat, chat_id, msg_upload_api, 'resource_upload'
            )
        _common.event_action._log_qq_upload(
            target_event,
            'direct',
            api_obj=msg_upload_api,
            flag_success=file_info is not None
        )
        return file_info, ttl, flag_send_msg and file_info is None and (
            getattr(msg_upload_api, '_qq_proactive_blocked', None) is not None
            or msg_upload_api.res_code == 429
            or _common.event_action._get_api_error_code(
                _common.init_api_json(msg_upload_api.res)
            ) == _common._policy.QQ_PROACTIVE_RATE_ERROR
        )

    # 按文档的分片上传流程处理本地文件：预上传换取 upload_id 与分片预签名 URL，
    # 逐片 PUT 并确认，最后携带 upload_id 调用上传接口合并取 file_info。
    @_common._restore_qqguildv2_metadata
    def _upload_resource_chunked(
        target_event,
        chat_id,
        type_chat,
        file_type,
        file_data,
        file_name,
        flag_send_msg=False
    ):
        sdk_bot_info = _common.get_SDK_bot_info_from_Event(target_event)
        prepare_api = _common.API.uploadPrepare(sdk_bot_info)
        prepare_api.resource_type = type_chat
        prepare_api.metadata.openid = str(chat_id)
        prepare_api.data.file_type = file_type
        prepare_api.data.file_size = str(len(file_data))
        prepare_api.data.file_name = file_name
        prepare_api.data.md5 = _common.hashlib.md5(file_data).hexdigest()
        prepare_api.data.sha1 = _common.hashlib.sha1(file_data).hexdigest()
        prepare_api.data.md5_10m = _common.hashlib.md5(
            file_data[:_common._policy.sdkResourceUploadMd5_10mSize]
        ).hexdigest()
        prepare_api.do_api('POST')
        prepare_obj = _common.init_api_json(prepare_api.res)
        flag_prepare_ok = (
            prepare_api.res_code is not None
            and 200 <= prepare_api.res_code < 300
            and type(prepare_obj) is dict
            and _common.event_action._get_api_error_code(prepare_obj) in [None, 0]
        )
        upload_id = None
        if flag_prepare_ok:
            upload_id = prepare_obj.get('upload_id', None)
        else:
            _common.event_action._check_qq_group_api_obj_suspect(
                target_event, type_chat, chat_id, prepare_api, 'resource_upload'
            )
        _common.event_action._log_qq_upload(
            target_event,
            'upload_prepare',
            api_obj=prepare_api,
            flag_success=(
                flag_prepare_ok
                and upload_id is not None
                and str(upload_id) != ''
            )
        )
        if upload_id is None or str(upload_id) == '':
            return None, None
        upload_id = str(upload_id)

        upload_parts = _common.event_action._get_resource_upload_parts(prepare_obj, len(file_data))
        if upload_parts is None:
            _common.event_action._log_qq_upload(
                target_event,
                'upload_prepare',
                detail=_common.OlivOS.L10NAPI.t('invalid parts in response')
            )
            return None, None

        upload_config = prepare_obj.get('upload_config', None)
        if type(upload_config) is not dict:
            upload_config = {}
        concurrency = _common.event_action._get_upload_int(
            upload_config.get('concurrency', None), _common._policy.MEDIA_PART_DEFAULT_CONCURRENCY
        )
        concurrency = max(1, min(
            concurrency,
            _common._policy.sdkResourceUploadPartMaxConcurrency,
            len(upload_parts)
        ))
        retry_timeout = _common.event_action._get_upload_float(
            upload_config.get('retry_timeout', None), _common._policy.MEDIA_PART_DEFAULT_RETRY_TIMEOUT
        )
        retry_delay = _common.event_action._get_upload_float(
            upload_config.get('retry_delay', None), _common._policy.MEDIA_PART_DEFAULT_RETRY_DELAY
        )

        @_common._restore_qqguildv2_metadata
        def upload_part_this(upload_part):
            return _common.event_action._upload_resource_part(
                sdk_bot_info,
                chat_id,
                type_chat,
                upload_id,
                upload_part,
                file_data,
                retry_timeout,
                retry_delay,
                target_event=target_event
            )

        if concurrency > 1:
            # 并发数由预上传响应的 upload_config 下发，官方默认为 1。
            with _common.ThreadPoolExecutor(max_workers=concurrency) as executor:
                part_results = list(executor.map(upload_part_this, upload_parts))
        else:
            part_results = []
            for upload_part in upload_parts:
                part_result = upload_part_this(upload_part)
                part_results.append(part_result)
                if not part_result:
                    break
        if len(part_results) != len(upload_parts) or not all(part_results):
            _common.event_action._log_qq_upload(
                target_event,
                'upload_part',
                detail=_common.OlivOS.L10NAPI.t(
                    'chunk upload failed ({0}/{1} parts done)',
                    sum(1 for part_result in part_results if part_result),
                    len(upload_parts),
                )
            )
            return None, None
        _common.event_action._log_qq_upload(
            target_event,
            'upload_part',
            detail=_common.OlivOS.L10NAPI.t(
                'chunk upload completed ({0}/{1} parts)',
                len(part_results),
                len(upload_parts),
            ),
            flag_success=True
        )

        merge_api = _common.API.setResourcePictureUpload(sdk_bot_info)
        merge_api.resource_type = type_chat
        merge_api.metadata.openid = str(chat_id)
        merge_api.data.file_type = file_type
        merge_api.data.file_name = file_name
        merge_api.data.upload_id = upload_id
        merge_api.data.srv_send_msg = flag_send_msg
        merge_api.do_api('POST')
        file_info, ttl = _common.event_action._parse_resource_upload_result(merge_api)
        if file_info is None:
            _common.event_action._check_qq_group_api_obj_suspect(
                target_event, type_chat, chat_id, merge_api, 'resource_upload'
            )
        _common.event_action._log_qq_upload(
            target_event,
            'chunk_merge',
            api_obj=merge_api,
            flag_success=file_info is not None
        )
        return file_info, ttl

    # 上传单个分片：PUT 预签名 URL 成功后调用 upload_part_finish 确认，
    # 失败时按平台下发的 retry_delay/retry_timeout 重试。
    @_common._restore_qqguildv2_metadata
    def _upload_resource_part(
        sdk_bot_info,
        chat_id,
        type_chat,
        upload_id,
        upload_part,
        file_data,
        retry_timeout,
        retry_delay,
        target_event=None
    ):
        part_data = file_data[upload_part['offset']:upload_part['offset'] + upload_part['size']]
        part_md5 = _common.hashlib.md5(part_data).hexdigest()
        retry_deadline = _common.time.monotonic() + retry_timeout
        attempt_count = 0
        while True:
            attempt_count += 1
            flag_put_ok = False
            try:
                # 预签名 URL 已含鉴权，不能附加额外头部，避免破坏签名校验。
                put_res = _common.req.request(
                    'PUT',
                    upload_part['presigned_url'],
                    data=part_data,
                    timeout=_common._policy.sdkResourceUploadPartTimeout
                )
                flag_put_ok = 200 <= put_res.status_code < 300
                if target_event is not None:
                    put_text = getattr(put_res, 'text', None)
                    if put_text is None:
                        put_text = str(put_res)
                    _common.event_action._log_qq_upload(
                        target_event,
                        'upload_part_put',
                        detail=_common.OlivOS.L10NAPI.t(
                            'part={0} attempt={1} HTTP {2} response: {3}',
                            upload_part['index'],
                            attempt_count,
                            str(put_res.status_code),
                            str(put_text),
                        ),
                        flag_success=flag_put_ok
                    )
            except Exception as exc:
                _common.traceback.print_exc()
                if target_event is not None:
                    _common.event_action._log_qq_upload(
                        target_event,
                        'upload_part_put',
                        detail=_common.OlivOS.L10NAPI.t(
                            'part={0} attempt={1} request exception: {2}',
                            upload_part['index'],
                            attempt_count,
                            str(exc),
                        )
                    )
            if flag_put_ok:
                finish_api = _common.API.uploadPartFinish(sdk_bot_info)
                finish_api.resource_type = type_chat
                finish_api.metadata.openid = str(chat_id)
                finish_api.data.upload_id = upload_id
                finish_api.data.part_index = upload_part['index']
                finish_api.data.block_size = str(upload_part['size'])
                finish_api.data.md5 = part_md5
                finish_api.do_api('POST')
                finish_obj = _common.init_api_json(finish_api.res)
                flag_finish_ok = (
                    finish_api.res_code is not None
                    and 200 <= finish_api.res_code < 300
                    and (
                        type(finish_obj) is not dict
                        or _common.event_action._get_api_error_code(finish_obj) in [None, 0]
                    )
                )
                _common.event_action._log_qq_upload(
                    target_event,
                    'upload_part_finish',
                    api_obj=finish_api,
                    detail='part=%d attempt=%d' % (
                        upload_part['index'],
                        attempt_count
                    ),
                    flag_success=flag_finish_ok
                )
                if flag_finish_ok:
                    return True
                _common.event_action._check_qq_group_api_obj_suspect(
                    target_event, type_chat, chat_id, finish_api, 'resource_upload'
                )
            if (
                attempt_count >= _common._policy.sdkResourceUploadPartRetryMax
                or _common.time.monotonic() + retry_delay >= retry_deadline
            ):
                return False
            _common.time.sleep(retry_delay)

    # 解析预上传返回的分片列表并换算每片的数据范围；结构非法时返回 None。
    @_common._restore_qqguildv2_metadata
    def _get_resource_upload_parts(prepare_obj, file_size):
        parts_raw = prepare_obj.get('parts', None)
        if type(parts_raw) is not list or len(parts_raw) == 0:
            return None
        block_size_default = _common.event_action._get_upload_int(
            prepare_obj.get('block_size', None),
            _common._policy.sdkResourceUploadBlockSize
        )
        if block_size_default <= 0:
            block_size_default = _common._policy.sdkResourceUploadBlockSize
        parts_sorted = []
        for part_this in parts_raw:
            if type(part_this) is not dict:
                return None
            part_index = _common.event_action._get_upload_int(part_this.get('index', None), -1)
            presigned_url = part_this.get('presigned_url', None)
            if (
                part_index < 0
                or type(presigned_url) is not str
                or presigned_url == ''
            ):
                return None
            part_block_size = _common.event_action._get_upload_int(
                part_this.get('block_size', None),
                block_size_default
            )
            if part_block_size <= 0:
                part_block_size = block_size_default
            parts_sorted.append((part_index, presigned_url, part_block_size))
        parts_sorted.sort(key=_common._restore_qqguildv2_metadata(lambda part_this: part_this[0]))
        upload_parts = []
        data_offset = 0
        for part_index, presigned_url, part_block_size in parts_sorted:
            data_end = min(data_offset + part_block_size, file_size)
            if data_end <= data_offset:
                return None
            upload_parts.append({
                'index': part_index,
                'presigned_url': presigned_url,
                'offset': data_offset,
                'size': data_end - data_offset
            })
            data_offset = data_end
        if data_offset != file_size:
            # 分片总长与文件不一致说明预上传结果异常，避免上传残缺数据。
            return None
        return upload_parts

    # 解析富媒体上传/合并响应；成功返回 (file_info, ttl)，失败返回 (None, None)。
    @_common._restore_qqguildv2_metadata
    def _parse_resource_upload_result(api_obj):
        raw_obj = _common.init_api_json(api_obj.res)
        if type(raw_obj) is not dict:
            return None, None
        if _common.event_action._get_api_error_code(raw_obj) not in [None, 0]:
            return None, None
        if api_obj.res_code is not None and not 200 <= api_obj.res_code < 300:
            return None, None
        # 当前接口成功时直接返回媒体对象；兼容部分环境的 data 包装格式。
        raw_data = raw_obj.get('data', raw_obj)
        if type(raw_data) is not dict:
            return None, None
        file_info = raw_data.get('file_info', None)
        if type(file_info) is not str or file_info == '':
            return None, None
        return file_info, raw_data.get('ttl', None)

    # 分片上传与文件消息需要文件名；优先用消息段提供的 name，再取 URL 路径，最后生成兜底名。
    @_common._restore_qqguildv2_metadata
    def _get_resource_file_name(url, type_path='files', file_name=None):
        if type(file_name) is str and file_name.strip() != '':
            return file_name.strip()
        try:
            url_path = _common.parse.urlparse(url).path
            base_name = _common.os.path.basename(_common.parse.unquote(url_path)).strip()
        except Exception:
            base_name = ''
        if base_name != '' and '.' in base_name:
            return base_name
        ext_map = {
            'images': 'png',
            'videos': 'mp4',
            'audios': 'silk',
            'files': 'dat'
        }
        return '%s.%s' % (str(_common.uuid.uuid4()), ext_map.get(type_path, 'dat'))

    @_common._restore_qqguildv2_metadata
    def _get_upload_int(value, default):
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    @_common._restore_qqguildv2_metadata
    def _get_upload_float(value, default):
        try:
            value = float(value)
        except (TypeError, ValueError):
            return default
        if value <= 0:
            return default
        return value

    @_common._restore_qqguildv2_metadata
    def _log_qq_upload(
        target_event,
        stage,
        api_obj=None,
        detail=None,
        flag_success=None
    ):
        if flag_success is True:
            return
        if target_event is None or getattr(target_event, 'log_func', None) is None:
            if api_obj is not None:
                _common._log_qq_api_failure(
                    api_obj,
                    operation=stage or 'upload',
                    target_event=target_event,
                    detail=detail,
                    flag_success=flag_success
                )
            return
        detail_parts = []
        if detail is not None:
            detail_parts.append(str(detail))
        if api_obj is not None:
            res_text = str(api_obj.res) if api_obj.res is not None else 'no response'
            res_code_text = 'n/a' if api_obj.res_code is None else str(api_obj.res_code)
            detail_parts.append('HTTP %s response: %s' % (res_code_text, res_text))
            if flag_success is None:
                flag_success = (
                    api_obj.res_code is not None
                    and 200 <= api_obj.res_code < 300
                )
        if flag_success is None:
            flag_success = False
        if flag_success:
            return
        if len(detail_parts) == 0:
            detail_parts.append(_common.OlivOS.L10NAPI.t('no response detail'))
        try:
            target_event.log_func(
                3,
                _common.OlivOS.L10NAPI.t(
                    'OlivOS qqGuildv2SDK rich media upload [{0}] failed: {1}',
                    _common.OlivOS.L10NAPI.t(_common.qqUploadStageNames.get(str(stage), str(stage))),
                    ' | '.join(detail_parts),
                ),
                [
                    (target_event.getBotIDStr(), 'default'),
                    (_common.modelName, 'default'),
                    ('setResourceUploadFast', 'callback')
                ]
            )
        except Exception:
            _common.traceback.print_exc()
