# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/qqGuildv2SDKMessage.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   消息解析、mentions、引用与正文缓存操作
'''


from . import qqGuildv2SDKCommon as _common


@_common._restore_qqguildv2_metadata
def _unquote_qq_face_value(value):
    value = str(value).strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ['"', "'"]:
        return value[1:-1]
    return value


@_common._restore_qqguildv2_metadata
def _strip_qq_face_tags(content):
    """移除 QQ 原始表情标签,同时返回可供 extend 使用的结构化信息。"""
    if content is None:
        return None, []
    if not isinstance(content, str):
        return '', []
    face_data = []

    @_common._restore_qqguildv2_metadata
    def replace_face_tag(match):
        face_item = {
            'face_type': _common._unquote_qq_face_value(match.group('face_type')),
            'raw': match.group(0)
        }
        for attribute_match in _common.qqFaceAttributePattern.finditer(match.group('extra')):
            key = attribute_match.group('key')
            if key == 'faceId':
                key = 'face_id'
            face_item[key] = _common._unquote_qq_face_value(
                attribute_match.group('value')
            )
        face_data.append(face_item)
        return ''

    return _common.qqFaceTagPattern.sub(replace_face_tag, content), face_data


@_common._restore_qqguildv2_metadata
def _get_qq_message_content(event_data):
    """统一取得清理后的消息正文及 QQ 表情扩展数据。"""
    if not isinstance(event_data, dict):
        return None, []
    return _common._strip_qq_face_tags(event_data.get('content', None))


@_common._restore_qqguildv2_metadata
def _get_qq_mface_data(face_item):
    if not isinstance(face_item, dict):
        return None
    mface_data = {}
    for key in ['face_type', 'face_id', 'ext']:
        if face_item.get(key, None) is not None:
            mface_data[key] = str(face_item[key])
    return mface_data if len(mface_data) > 0 else None


@_common._restore_qqguildv2_metadata
def _get_qq_face_fallback_data(face_data, image_count):
    if not isinstance(face_data, list):
        return []
    fallback_data = []
    skipped_images = 0
    for face_item in face_data:
        if not isinstance(face_item, dict):
            continue
        if skipped_images < image_count:
            skipped_images += 1
            continue
        face_id = face_item.get('face_id')
        if face_id is not None and str(face_id).strip():
            fallback_data.append({'type': 'face', 'data': {'id': str(face_id).strip()}})
            continue
        mface_data = _common._get_qq_mface_data(face_item)
        if mface_data is not None:
            fallback_data.append({'type': 'mface', 'data': mface_data})
    return fallback_data


# 将 QQ 事件中的附件地址规范化为 OlivOS 可直接使用的 URL
@_common._restore_qqguildv2_metadata
def _get_attachment_url(attachment):
    attachment_url = attachment.get('url', None)
    if type(attachment_url) is not str or attachment_url == '':
        attachment_url = attachment.get('voice_wav_url', None)
    if type(attachment_url) is not str or attachment_url == '':
        return None
    if attachment_url.startswith('http://') or attachment_url.startswith('https://'):
        return attachment_url
    if attachment_url.startswith('//'):
        return 'https:' + attachment_url
    return 'https://' + attachment_url.lstrip('/')


# 按事件文档把图片、视频、语音和文件附件转换为统一消息段
@_common._restore_qqguildv2_metadata
def _get_message_attachments(attachments):
    message_list = []
    if type(attachments) is not list:
        return message_list
    for attachment_this in attachments:
        if type(attachment_this) is not dict:
            continue
        attachment_url = _common._get_attachment_url(attachment_this)
        if attachment_url is None:
            continue
        content_type = str(attachment_this.get('content_type', '')).lower()
        if content_type.startswith('image'):
            message_list.append(
                _common.OlivOS.messageAPI.PARA.image(file=attachment_url, url=attachment_url)
            )
        elif content_type.startswith('video'):
            message_list.append(
                _common.OlivOS.messageAPI.PARA.video(file=attachment_url, url=attachment_url)
            )
        elif content_type == 'voice' or content_type.startswith('audio'):
            message_list.append(
                _common.OlivOS.messageAPI.PARA.record(file=attachment_url, url=attachment_url)
            )
        else:
            message_list.append(
                _common.OlivOS.messageAPI.PARA.file(
                    file=attachment_url,
                    url=attachment_url,
                    name=attachment_this.get('filename', None),
                    size=attachment_this.get('size', None)
                )
            )
    return message_list


@_common._restore_qqguildv2_metadata
def _append_qq_message_attachments(
    message_obj,
    attachments,
    face_data=None,
    skip=False
):
    if skip:
        return
    attachment_data = _common._get_message_attachments(attachments)
    attachment_image_count = sum(
        isinstance(attachment, _common.OlivOS.messageAPI.PARA.image)
        for attachment in attachment_data
    )
    existing_image_count = sum(
        isinstance(segment, _common.OlivOS.messageAPI.PARA.image)
        for segment in message_obj.data
    )
    image_count = max(attachment_image_count, existing_image_count)
    fallback_data = _common._get_qq_face_fallback_data(face_data, image_count)
    face_segments = [
        _common.OlivOS.messageAPI.PARA.face(**segment['data'])
        if segment['type'] == 'face' else _common.OlivOS.messageAPI.PARA.mface(**segment['data'])
        for segment in fallback_data
    ]
    message_data = attachment_data + face_segments
    if len(message_data) == 0:
        return
    message_obj.data.extend(message_data)
    if isinstance(message_obj.data_raw, list):
        message_obj.data_raw.extend(_common.copy.deepcopy(message_data))


@_common._restore_qqguildv2_metadata
def _get_qq_message_type(event_data):
    if not isinstance(event_data, dict):
        return 0
    try:
        return int(event_data.get('message_type', 0))
    except (TypeError, ValueError):
        return 0


@_common._restore_qqguildv2_metadata
def _get_qq_attachment_message_segment(attachment):
    if not isinstance(attachment, dict):
        return None
    attachment_url = _common._get_attachment_url(attachment)
    if attachment_url is None:
        return None
    content_type = str(attachment.get('content_type', '')).lower()
    if content_type.startswith('image'):
        segment_type = 'image'
    elif content_type.startswith('video'):
        segment_type = 'video'
    elif content_type == 'voice' or content_type.startswith('audio'):
        segment_type = 'record'
    else:
        segment_type = 'file'
    segment_data = {
        'file': attachment_url,
        'url': attachment_url
    }
    for key in [
        'filename', 'size', 'width', 'height', 'content_type',
        'voice_wav_url', 'asr_refer_text'
    ]:
        if attachment.get(key, None) is not None:
            segment_data[key] = _common.copy.deepcopy(attachment[key])
    if 'filename' in segment_data:
        segment_data['name'] = segment_data['filename']
    return {
        'type': segment_type,
        'data': segment_data
    }


@_common._restore_qqguildv2_metadata
def _get_qq_forward_segment(nested_nodes, forward_id=None):
    if not isinstance(nested_nodes, list) or not nested_nodes:
        return None
    segment_data = {'content': nested_nodes}
    if forward_id is not None and str(forward_id) != '':
        segment_data = {
            'content': nested_nodes,
            'id': str(forward_id)
        }
    return {
        'type': 'forward',
        'data': segment_data
    }


@_common._restore_qqguildv2_metadata
def _get_qq_forward_element_content(element, include_nested=True):
    if not isinstance(element, dict):
        return []
    content = []
    content_text = element.get('content', None)
    face_data = []
    if isinstance(content_text, str) and content_text not in ['', ' ']:
        content_text, face_data = _common._strip_qq_face_tags(content_text)
        if content_text not in ['', ' ']:
            content.append({
                'type': 'text',
                'data': {'text': content_text}
            })
    if isinstance(element.get('ark_data', None), dict):
        ark_para = _common._get_qq_structured_message_para(element)
        if ark_para is not None:
            content.append({'type': ark_para.type, 'data': _common.copy.deepcopy(ark_para.data)})
    for attachment in element.get('attachments', []):
        segment = _common._get_qq_attachment_message_segment(attachment)
        if segment is not None:
            content.append(segment)
    image_count = sum(
        segment.get('type', None) == 'image'
        for segment in content
        if isinstance(segment, dict)
    )
    content.extend(_common._get_qq_face_fallback_data(face_data, image_count))
    nested_elements = element.get('msg_elements', None)
    if include_nested and isinstance(nested_elements, list):
        nested_nodes = _common._get_qq_forward_nodes_from_elements(nested_elements)
        segment = _common._get_qq_forward_segment(
            nested_nodes,
            element.get('id', None)
        )
        if segment is not None:
            content.append(segment)
    if not content and isinstance(content_text, str) and content_text != '':
        content.append({
            'type': 'text',
            'data': {'text': content_text}
        })
    return content


@_common._restore_qqguildv2_metadata
def _get_qq_forward_node(element, content=None):
    if not isinstance(element, dict):
        element = {}
    author = element.get('author', None)
    if not isinstance(author, dict):
        author = {}
    user_id = (
        author.get('member_openid', None)
        or author.get('user_openid', None)
        or author.get('union_openid', None)
        or author.get('id', None)
    )
    if user_id is not None:
        user_id = str(user_id)
    sender_name = author.get('username', author.get('nickname', None))
    if sender_name is not None:
        sender_name = str(sender_name)
    node_data = {
        'user_id': user_id,
        'uin': user_id,
        'name': sender_name,
        'nickname': sender_name,
        'content': (
            _common._get_qq_forward_element_content(element)
            if content is None else content
        )
    }
    msg_idx = element.get('msg_idx', None)
    if msg_idx is not None and str(msg_idx) != '':
        node_data['seq'] = str(msg_idx)
    message_id = element.get('id', None)
    if message_id is not None and str(message_id) != '':
        node_data['id'] = str(message_id)
    return {
        'type': 'node',
        'data': node_data
    }


@_common._restore_qqguildv2_metadata
def _get_qq_forward_nodes_from_elements(elements):
    nodes = []
    if not isinstance(elements, list):
        return nodes
    for element in elements:
        if not isinstance(element, dict):
            continue
        nested_elements = element.get('msg_elements', None)
        message_type = _common._get_qq_message_type(element)
        if message_type == 101 and isinstance(nested_elements, list):
            nested_nodes = _common._get_qq_forward_nodes_from_elements(nested_elements)
            if nested_nodes:
                nodes.extend(nested_nodes)
                continue
        nodes.append(_common._get_qq_forward_node(element))
    return nodes


@_common._restore_qqguildv2_metadata
def _split_qq_forward_text_blocks(content, marker_pattern):
    matches = list(_common.re.finditer(marker_pattern, content, flags=_common.re.M))
    if not matches:
        return []
    min_indent = min(len(match.group('indent').expandtabs(4)) for match in matches)
    matches = [
        match
        for match in matches
        if len(match.group('indent').expandtabs(4)) == min_indent
    ]
    blocks = []
    for index, marker_match in enumerate(matches):
        block_end = (
            matches[index + 1].start()
            if index + 1 < len(matches)
            else len(content)
        )
        blocks.append(content[marker_match.end():block_end].strip())
    return blocks


@_common._restore_qqguildv2_metadata
def _get_qq_forward_text_field(block, field_name):
    field_match = _common.re.search(
        r'(?m)^[ \t]*\[%s\][ \t]*(.*)$' % _common.re.escape(field_name),
        block
    )
    if field_match is None:
        return None
    value_lines = [field_match.group(1)]
    remainder = block[field_match.end():]
    for line in remainder.splitlines():
        if _common.re.match(
            r'^[ \t]*\[(?:消息内容|发送者|消息类型|关联消息|附件\d+)\]',
            line
        ):
            break
        if _common.re.match(r'^[ \t]*(?:===|---)\s*', line):
            break
        value_lines.append(line.strip())
    value = '\n'.join(value_lines).strip()
    return value if value != '' else None


@_common._restore_qqguildv2_metadata
def _get_qq_forward_text_attachment(attachment_text):
    url_match = _common.re.search(r'URL:\s*(\S+)', attachment_text)
    if url_match is None:
        return None
    type_match = _common.re.search(r'类型:\s*([^\s]+)', attachment_text)
    type_name = type_match.group(1).lower() if type_match else ''
    if '图片' in type_name or 'image' in type_name:
        content_type = 'image'
    elif '视频' in type_name or 'video' in type_name:
        content_type = 'video'
    elif '语音' in type_name or '音频' in type_name or 'audio' in type_name:
        content_type = 'audio'
    else:
        content_type = 'file'
    attachment = {
        'url': url_match.group(1),
        'content_type': content_type
    }
    filename_match = _common.re.search(
        r'文件名:\s*(.*?)(?=\s+(?:尺寸|大小|URL):|$)',
        attachment_text
    )
    if filename_match is not None:
        attachment['filename'] = filename_match.group(1).strip()
    size_match = _common.re.search(r'大小:\s*([^\s]+)', attachment_text)
    if size_match is not None:
        attachment['size'] = size_match.group(1)
    dimension_match = _common.re.search(r'尺寸:\s*(\d+)\s*[xX×]\s*(\d+)', attachment_text)
    if dimension_match is not None:
        attachment['width'] = int(dimension_match.group(1))
        attachment['height'] = int(dimension_match.group(2))
    return _common._get_qq_attachment_message_segment(attachment)


@_common._restore_qqguildv2_metadata
def _get_qq_forward_text_node(block, attachment_state):
    sender_name = _common._get_qq_forward_text_field(block, '发送者')
    message_text = _common._get_qq_forward_text_field(block, '消息内容')
    content_segments = []
    face_data = []
    if message_text is not None:
        message_text, face_data = _common._strip_qq_face_tags(message_text)
        if message_text != '':
            content_segments.append({
                'type': 'text',
                'data': {'text': message_text}
            })
    attachment_matches = list(_common.re.finditer(
        r'(?m)^[ \t]*\[附件\d+\][ \t]*(.*)$',
        block
    ))
    for attachment_match in attachment_matches:
        segment = _common._get_qq_forward_text_attachment(attachment_match.group(1))
        if segment is None and attachment_state['index'] < len(attachment_state['items']):
            segment = _common._get_qq_attachment_message_segment(
                attachment_state['items'][attachment_state['index']]
            )
            attachment_state['index'] += 1
        if segment is not None:
            content_segments.append(segment)
    image_count = sum(
        segment.get('type', None) == 'image'
        for segment in content_segments
        if isinstance(segment, dict)
    )
    content_segments.extend(_common._get_qq_face_fallback_data(face_data, image_count))
    if not content_segments and block != '':
        content_segments.append({
            'type': 'text',
            'data': {'text': block}
        })
    return _common._get_qq_forward_node({
        'author': {'username': sender_name} if sender_name else {}
    }, content=content_segments)


@_common._restore_qqguildv2_metadata
def _get_qq_forward_text_block_nodes(block, attachment_state):
    related_blocks = _common._split_qq_forward_text_blocks(
        block,
        r'^(?P<indent>[ \t]*)---\s*第\s*\d+\s*条\s*---\s*$'
    )
    if related_blocks:
        nodes = []
        for related_block in related_blocks:
            nodes.extend(_common._get_qq_forward_text_block_nodes(
                related_block,
                attachment_state
            ))
        if nodes:
            marker_match = _common.re.search(
                r'(?m)^[ \t]*\[关联消息\][ \t]*$',
                block
            )
            outer_block = (
                block[:marker_match.start()]
                if marker_match is not None
                else block
            )
            has_outer = _common.re.search(
                r'(?m)^[ \t]*\[(?:消息内容|发送者|附件\d+)\]',
                outer_block
            )
            if has_outer:
                outer_node = _common._get_qq_forward_text_node(
                    outer_block,
                    attachment_state
                )
                segment = _common._get_qq_forward_segment(nodes)
                if segment is not None:
                    outer_node['data']['content'].append(segment)
                return [outer_node]
            return nodes
    return [_common._get_qq_forward_text_node(block, attachment_state)]


@_common._restore_qqguildv2_metadata
def _get_qq_forward_text_nodes(content, attachments=None):
    if not isinstance(content, str):
        return []
    normalized_content = content.replace('\\r\\n', '\n')
    normalized_content = normalized_content.replace('\\n', '\n').replace('\r', '\n')
    message_blocks = _common._split_qq_forward_text_blocks(
        normalized_content,
        r'^(?P<indent>[ \t]*)===\s*消息\s+\d+\s*===\s*$'
    )
    if not message_blocks:
        message_blocks = [normalized_content]
        if not _common.re.search(
            r'(?m)^\s*\[(?:消息内容|发送者|附件\d+)\]',
            normalized_content
        ) and not _common.re.search(
            r'(?m)^\s*---\s*第\s*\d+\s*条\s*---\s*$',
            normalized_content
        ):
            return []
    attachment_state = {
        'items': attachments if isinstance(attachments, list) else [],
        'index': 0
    }
    nodes = []
    for message_block in message_blocks:
        nodes.extend(_common._get_qq_forward_text_block_nodes(
            message_block,
            attachment_state
        ))
    if len(nodes) == 1 and attachment_state['index'] == 0:
        for attachment in attachment_state['items']:
            segment = _common._get_qq_attachment_message_segment(attachment)
            if segment is not None:
                nodes[0]['data']['content'].append(segment)
    return nodes


@_common._restore_qqguildv2_metadata
def _get_qq_forward_messages(event_data):
    if not isinstance(event_data, dict):
        return []
    elements = event_data.get('msg_elements', None)
    element_contents = []
    if isinstance(elements, list):
        for element in elements:
            if isinstance(element, dict) and isinstance(element.get('content', None), str):
                element_contents.append(element['content'])
        text_nodes = _common._get_qq_forward_text_nodes(
            '\n'.join(element_contents),
            event_data.get('attachments', None)
        )
        if text_nodes:
            return text_nodes
        element_nodes = _common._get_qq_forward_nodes_from_elements(elements)
        if element_nodes:
            return element_nodes
    text_nodes = _common._get_qq_forward_text_nodes(
        event_data.get('content', None),
        event_data.get('attachments', None)
    )
    if text_nodes:
        return text_nodes
    fallback_element = {
        'author': event_data.get('author', {}),
        'content': event_data.get('content', ''),
        'attachments': event_data.get('attachments', [])
    }
    return [_common._get_qq_forward_node(fallback_element)]


@_common._restore_qqguildv2_metadata
def _get_qq_message_para(event_data, bot_hash=None):
    if _common._get_qq_message_type(event_data) == 102:
        forward_id = event_data.get('id', None) if isinstance(event_data, dict) else None
        if forward_id is not None and str(forward_id) != '':
            forward_id = str(forward_id)
            if bot_hash is not None:
                _common._register_qq_forward_message(
                    bot_hash,
                    forward_id,
                    _common._get_qq_forward_messages(event_data)
                )
            return _common.OlivOS.messageAPI.PARA.forward(id=forward_id)
    return _common._get_qq_structured_message_para(event_data)


@_common._restore_qqguildv2_metadata
def _get_qq_structured_message_para(event_data):
    if not isinstance(event_data, dict):
        return None
    structured_data = event_data.get('ark_data', None)
    if not isinstance(structured_data, dict):
        structured_data = event_data.get('ark', None)
    if not isinstance(structured_data, dict):
        # 频道 Message 模型还定义了 embeds 卡片；目前官方不投递这类
        # 入站消息，但若网关实际携带，仍按结构化消息完整交给插件。
        embeds = event_data.get('embeds', None)
        if isinstance(embeds, list) and len(embeds) > 0:
            structured_data = {'embeds': _common.copy.deepcopy(embeds)}
    if not isinstance(structured_data, dict):
        return None
    # 2026-09-16: ARKData.ark_type 新增 picture。附件优先，preview 仅作图片回退；
    # 原始卡片仍由 qq_ark_data / qq_msg_elements 保留，其他卡片继续使用 JSON 消息段。
    if structured_data.get('ark_type', None) == 'picture':
        if any(
            isinstance(attachment, _common.OlivOS.messageAPI.PARA.image)
            for attachment in _common._get_message_attachments(event_data.get('attachments', None))
        ):
            return None
        fields = structured_data.get('fields', None)
        preview = fields.get('preview', None) if isinstance(fields, dict) else None
        if isinstance(preview, str):
            preview = preview.strip()
            if preview.startswith('//'):
                preview = 'https:' + preview
            try:
                preview_url = _common.parse.urlparse(preview)
                if preview_url.scheme in ['http', 'https'] and preview_url.netloc:
                    return _common.OlivOS.messageAPI.PARA.image(file=preview, url=preview)
            except ValueError:
                pass
    try:
        structured_json = _common.json.dumps(
            structured_data,
            ensure_ascii=False,
            separators=(',', ':')
        )
    except (TypeError, ValueError):
        return None
    return _common.OlivOS.messageAPI.PARA.json(data=structured_json)


@_common._restore_qqguildv2_metadata
def _get_qq_author_name(author):
    if not isinstance(author, dict):
        return '用户'
    username = author.get('username', None)
    if isinstance(username, str) and username.strip() != '':
        return username
    return '用户'


@_common._restore_qqguildv2_metadata
def _get_qq_sender_role(author):
    if not isinstance(author, dict):
        return 'member'
    member_role = author.get('member_role', None)
    if member_role in {'member', 'admin', 'owner'}:
        return member_role
    return 'member'


@_common._restore_qqguildv2_metadata
def _get_qq_guild_sender_role(member):
    if not isinstance(member, dict):
        return 'member'
    roles = member.get('roles', None)
    if not isinstance(roles, list):
        return 'member'
    roles = {str(role) for role in roles}
    if '4' in roles:
        return 'owner'
    if '2' in roles or '5' in roles:
        return 'admin'
    return 'member'


@_common._restore_qqguildv2_metadata
def _parse_qq_message_scene_ext(message_scene):
    result = {}
    if not isinstance(message_scene, dict):
        return result
    scene_ext = message_scene.get('ext', None)
    if not isinstance(scene_ext, list):
        return result
    for ext_item in scene_ext:
        if not isinstance(ext_item, str) or '=' not in ext_item:
            continue
        key, value = ext_item.split('=', 1)
        key = key.strip()
        if key == '':
            continue
        result[key] = value
    return result


@_common._restore_qqguildv2_metadata
def _get_qq_event_extend(event_type, event_data):
    if not isinstance(event_data, dict):
        event_data = {}
    raw_event = _common.copy.deepcopy(event_data)
    result = {
        'qq_event_type': str(event_type),
        'qq_event_data': raw_event
    }
    # 官方事件 data 的每个顶层字段均提供稳定的 qq_ 前缀入口。
    # 复用 raw_event 中的对象，避免大型转发/附件数据在单个事件内重复占用内存。
    for field_name, field_value in raw_event.items():
        if isinstance(field_name, str) and field_name != '':
            result.setdefault('qq_%s' % field_name, field_value)
    return result


@_common._restore_qqguildv2_metadata
def _get_qq_message_event_extend(event_type, event_data, face_data=None):
    if not isinstance(event_data, dict):
        event_data = {}
    result = _common._get_qq_event_extend(event_type, event_data)
    result.update({
        # 全量群消息事件本身不能证明消息是否 @ 机器人；保留未知态，
        # 避免其先于 GROUP_AT_MESSAGE_CREATE 到达时被错误标记为 False。
        'qq_at_bot': (
            None
            if event_type == 'GROUP_MESSAGE_CREATE'
            else event_type in _common.qqAtBotEventTypes
        ),
        'qq_at_bot_known': event_type != 'GROUP_MESSAGE_CREATE',
        'qq_raw_content': result.get('qq_content', None)
    })
    if face_data is None:
        _, face_data = _common._get_qq_message_content(event_data)
    if len(face_data) > 0:
        result['qq_face_data'] = _common.copy.deepcopy(face_data)
    if 'id' in event_data:
        # 保留既有消息专用名称；qq_id 则由通用入口提供。
        result['qq_message_id'] = result.get('qq_id', event_data['id'])
    message_scene = event_data.get('message_scene', None)
    attachment_segments = []
    attachments = event_data.get('attachments', None)
    if isinstance(attachments, list):
        for attachment in attachments:
            attachment_segment = _common._get_qq_attachment_message_segment(attachment)
            if attachment_segment is not None:
                attachment_segments.append(attachment_segment)
    if len(attachment_segments) > 0:
        result['qq_attachment_segments'] = attachment_segments
    if 'ark_data' not in event_data and 'ark' in event_data:
        result['qq_ark_data'] = result.get('qq_ark', event_data['ark'])
    if 'message_scene' in event_data:
        scene_ext = _common._parse_qq_message_scene_ext(message_scene)
        result['qq_message_scene_ext'] = scene_ext
        if 'msg_idx' in scene_ext:
            result['qq_msg_idx'] = scene_ext['msg_idx']
        if 'ref_msg_idx' in scene_ext:
            # ref_msg_idx 是 QQ 的消息索引，不是可发送的 message_id。
            result['qq_ref_msg_idx'] = scene_ext['ref_msg_idx']
    return result


@_common._restore_qqguildv2_metadata
def _get_qq_mention_map(mentions):
    result = {}
    if not isinstance(mentions, list):
        return result
    for mention in mentions:
        if not isinstance(mention, dict):
            continue
        username = mention.get('username', None)
        if not isinstance(username, str) or username.strip() == '':
            username = None
        for id_key in ['id', 'user_openid', 'member_openid']:
            user_id = mention.get(id_key, None)
            if user_id is not None and str(user_id) != '':
                result[str(user_id)] = username
    return result


@_common._restore_qqguildv2_metadata
def _parse_qq_message_timestamp(timestamp, default=None):
    # 平台时间戳既可能是 RFC3339 字符串(频道/群/C2C 事件),也可能是秒级数字。
    if default is None:
        default = int(_common.time.time())
    if timestamp is None:
        return default
    if isinstance(timestamp, bool):
        return default
    if isinstance(timestamp, (int, float)):
        try:
            return int(timestamp)
        except (ValueError, OverflowError):
            return default
    if isinstance(timestamp, str):
        tmp_timestamp = timestamp.strip()
        if tmp_timestamp == '':
            return default
        try:
            return int(tmp_timestamp)
        except ValueError:
            pass
        try:
            if tmp_timestamp.endswith('Z'):
                tmp_timestamp = tmp_timestamp[:-1] + '+00:00'
            return int(_common.datetime.fromisoformat(tmp_timestamp).timestamp())
        except Exception:
            return default
    return default


@_common._restore_qqguildv2_metadata
def _register_qq_msg_idx(bot_hash, chat_type, chat_id, msg_idx, message_id):
    if (
        msg_idx is None or str(msg_idx) == ''
        or message_id is None or str(message_id) == ''
        or chat_id is None or str(chat_id) == ''
    ):
        return
    # Global state is owned by the compatibility namespace.
    now = _common.time.monotonic()
    cache_key = (str(bot_hash), str(chat_type), str(chat_id), str(msg_idx))
    with _common.sdkMsgIdxInfoLock:
        # 过期清理按 60s 节流,避免每条消息全量扫描。
        if now - _common.sdkMsgIdxInfoLastCleanup >= _common._policy.MESSAGE_CACHE_SWEEP_INTERVAL:
            expired_keys = [
                key for key, data in _common.sdkMsgIdxInfo.items()
                if now - data['created_monotonic'] >= _common._policy.sdkMsgIdxInfoTTL
            ]
            for key in expired_keys:
                _common.sdkMsgIdxInfo.pop(key, None)
            _common.sdkMsgIdxInfoLastCleanup = now
        if (
            cache_key not in _common.sdkMsgIdxInfo
            and len(_common.sdkMsgIdxInfo) >= _common._policy.sdkMsgIdxInfoMaxSize
        ):
            # 一次性淘汰最旧的一批,摊薄满载时的每条消息开销。
            oldest_keys = sorted(
                _common.sdkMsgIdxInfo,
                key=_common._restore_qqguildv2_metadata(lambda key: _common.sdkMsgIdxInfo[key]['created_monotonic'])
            )[:_common._policy.MESSAGE_CACHE_EVICT_BATCH]
            for key in oldest_keys:
                _common.sdkMsgIdxInfo.pop(key, None)
        _common.sdkMsgIdxInfo[cache_key] = {
            'message_id': str(message_id),
            'created_monotonic': now
        }


@_common._restore_qqguildv2_metadata
def _get_qq_message_id_by_idx(bot_hash, chat_type, chat_id, msg_idx):
    if msg_idx is None or str(msg_idx) == '' or chat_id is None:
        return None
    now = _common.time.monotonic()
    cache_key = (str(bot_hash), str(chat_type), str(chat_id), str(msg_idx))
    with _common.sdkMsgIdxInfoLock:
        cache_data = _common.sdkMsgIdxInfo.get(cache_key, None)
        if cache_data is None:
            return None
        if now - cache_data['created_monotonic'] >= _common._policy.sdkMsgIdxInfoTTL:
            _common.sdkMsgIdxInfo.pop(cache_key, None)
            return None
        return cache_data['message_id']


@_common._restore_qqguildv2_metadata
def _register_qq_rx_message(
    bot_hash,
    chat_type,
    chat_id,
    message_id,
    message_obj=None,
    content=None,
    raw_content=None,
    sender_id=None,
    sender_name=None,
    timestamp=None,
    channel_id=None,
    msg_idx=None,
    passive_origin=None
):
    # Global state is owned by the compatibility namespace.
    if message_id is None or str(message_id) == '':
        return
    message_str = content
    if message_str is None and message_obj is not None:
        try:
            message_str = message_obj.get('olivos_string')
        except Exception:
            message_str = None
    # 超长内容截断,防御异常长消息撑大缓存。
    if isinstance(message_str, str) and len(message_str) > _common._policy.sdkRxMessageContentMaxLen:
        message_str = message_str[:_common._policy.sdkRxMessageContentMaxLen]
    raw_message_str = raw_content if raw_content is not None else message_str
    if isinstance(raw_message_str, str) and len(raw_message_str) > _common._policy.sdkRxMessageContentMaxLen:
        raw_message_str = raw_message_str[:_common._policy.sdkRxMessageContentMaxLen]
    now = _common.time.monotonic()
    cache_key = (str(bot_hash), str(message_id))
    with _common.sdkRxMessageInfoLock:
        if now - _common.sdkRxMessageInfoLastCleanup >= _common._policy.MESSAGE_CACHE_SWEEP_INTERVAL:
            expired_keys = [
                key for key, data in _common.sdkRxMessageInfo.items()
                if now - data['created_monotonic'] >= _common._policy.sdkRxMessageInfoTTL
            ]
            for key in expired_keys:
                _common.sdkRxMessageInfo.pop(key, None)
            _common.sdkRxMessageInfoLastCleanup = now
        if (
            cache_key not in _common.sdkRxMessageInfo
            and len(_common.sdkRxMessageInfo) >= _common._policy.sdkRxMessageInfoMaxSize
        ):
            # 一次性淘汰最旧的一批,摊薄满载时的每条消息开销。
            oldest_keys = sorted(
                _common.sdkRxMessageInfo,
                key=_common._restore_qqguildv2_metadata(lambda key: _common.sdkRxMessageInfo[key]['created_monotonic'])
            )[:_common._policy.MESSAGE_CACHE_EVICT_BATCH]
            for key in oldest_keys:
                _common.sdkRxMessageInfo.pop(key, None)
        _common.sdkRxMessageInfo[cache_key] = {
            'message_id': str(message_id),
            'chat_type': str(chat_type),
            'chat_id': None if chat_id is None else str(chat_id),
            'channel_id': None if channel_id is None else str(channel_id),
            'msg_idx': None if msg_idx is None else str(msg_idx),
            'message': message_str,
            'raw_message': raw_message_str,
            'sender_id': None if sender_id is None else str(sender_id),
            'sender_name': sender_name,
            'time': _common._parse_qq_message_timestamp(timestamp),
            'created_monotonic': now
        }
        if passive_origin is not None:
            _common.sdkRxMessageInfo[cache_key]['passive_origin'] = passive_origin
    _common._register_qq_msg_idx(bot_hash, chat_type, chat_id, msg_idx, message_id)
    if sender_id is not None and str(sender_id) != '':
        _common._register_qq_user_info(
            bot_hash,
            {'id': str(sender_id), 'username': sender_name},
            chat_type=chat_type,
            chat_id=chat_id
        )


@_common._restore_qqguildv2_metadata
def _get_qq_rx_message(bot_hash, message_id):
    if message_id is None or str(message_id) == '':
        return None
    now = _common.time.monotonic()
    cache_key = (str(bot_hash), str(message_id))
    with _common.sdkRxMessageInfoLock:
        cache_data = _common.sdkRxMessageInfo.get(cache_key, None)
        if cache_data is None:
            return None
        if now - cache_data['created_monotonic'] >= _common._policy.sdkRxMessageInfoTTL:
            _common.sdkRxMessageInfo.pop(cache_key, None)
            return None
        return _common.copy.deepcopy(cache_data)


@_common._restore_qqguildv2_metadata
def _get_qq_msg_idx_by_message_id(bot_hash, chat_type, chat_id, message_id):
    cache_data = _common._get_qq_rx_message(bot_hash, message_id)
    if cache_data is None:
        return None
    if (
        cache_data.get('chat_type', None) != str(chat_type)
        or cache_data.get('chat_id', None) != str(chat_id)
    ):
        return None
    msg_idx = cache_data.get('msg_idx', None)
    if msg_idx is None or not str(msg_idx).startswith('REFIDX_'):
        return None
    return str(msg_idx)


@_common._restore_qqguildv2_metadata
def _resolve_qq_reference_msg_idx(target_event, chat_type, chat_id, message_id):
    if message_id is None or str(message_id) == '':
        return None
    target_data = getattr(target_event, 'data', None)
    extend_data = getattr(target_data, 'extend', None)
    if isinstance(extend_data, dict):
        if chat_type == 'qq_private':
            source_chat_id = getattr(target_data, 'user_id', None)
        else:
            source_chat_id = getattr(target_data, 'group_id', None)
        source_message_id = extend_data.get(
            'qq_message_id',
            extend_data.get('reply_msg_id', None)
        )
        source_msg_idx = extend_data.get('qq_msg_idx', None)
        if (
            source_chat_id is not None
            and str(source_chat_id) == str(chat_id)
            and source_message_id is not None
            and str(source_message_id) == str(message_id)
            and source_msg_idx is not None
            and str(source_msg_idx).startswith('REFIDX_')
        ):
            return str(source_msg_idx)
    return _common._get_qq_msg_idx_by_message_id(
        target_event.bot_info.hash,
        chat_type,
        chat_id,
        message_id
    )


@_common._restore_qqguildv2_metadata
def _get_qq_reference_message_id(bot_hash, chat_type, chat_id, event_data):
    # 频道事件直接携带 message_reference.message_id;
    # QQ 群/C2C 事件只有 message_scene.ext 的 ref_msg_idx,需经 msg_idx 索引换回 message_id。
    if not isinstance(event_data, dict):
        return None
    message_reference = event_data.get('message_reference', None)
    if isinstance(message_reference, dict):
        reference_id = message_reference.get('message_id', None)
        if reference_id is not None and str(reference_id) != '':
            return str(reference_id)
    scene_ext = _common._parse_qq_message_scene_ext(event_data.get('message_scene', None))
    ref_msg_idx = scene_ext.get('ref_msg_idx', None)
    if ref_msg_idx is not None and str(ref_msg_idx) != '':
        reference_message_id = _common._get_qq_message_id_by_idx(
            bot_hash,
            chat_type,
            chat_id,
            ref_msg_idx
        )
        if reference_message_id is not None:
            return reference_message_id
        # 与 OneBot V11 一样保留 reply 段；缓存未命中时使用 QQ 原始索引。
        return str(ref_msg_idx)
    return None


@_common._restore_qqguildv2_metadata
def _apply_qq_message_reference(message_obj, reference_message_id):
    # 与 OneBot 行为对齐:引用作为 reply 消息段插在消息段列表最前。
    if reference_message_id is None or str(reference_message_id) == '':
        return
    reply_para = _common.OlivOS.messageAPI.PARA.reply(id=str(reference_message_id))
    message_obj.data.insert(0, reply_para)
    if isinstance(message_obj.data_raw, list):
        message_obj.data_raw.insert(0, _common.copy.deepcopy(reply_para))


@_common._restore_qqguildv2_metadata
def _get_qq_ordered_mention_ids(mentions):
    # 按 mentions 数组原始顺序提取真实用户标识(群优先 member_openid,C2C 为 user_openid)。
    result = []
    if not isinstance(mentions, list):
        return result
    for mention in mentions:
        if not isinstance(mention, dict):
            continue
        for id_key in ['member_openid', 'user_openid', 'id']:
            user_id = mention.get(id_key, None)
            if user_id is not None and str(user_id) != '':
                result.append(str(user_id))
                break
    return result


@_common._restore_qqguildv2_metadata
def _apply_qq_message_mentions(message_obj, mentions, self_ids=None, flag_backfill=False, bot_hash=None):
    if not isinstance(message_obj.data, list):
        return
    mention_map = _common._get_qq_mention_map(mentions)
    flag_updated = False
    message_data = []

    @_common._restore_qqguildv2_metadata
    def get_mention_username(user_id):
        # mentions 优先,取不到时回退用户信息缓存里的历史昵称。
        username = mention_map.get(user_id, None)
        if username is None and bot_hash is not None:
            username = _common._get_qq_user_name_from_cache(bot_hash, user_id)
        return username

    if mention_map:
        for message_item in message_obj.data:
            if isinstance(message_item, _common.OlivOS.messageAPI.PARA.at):
                user_id = str(message_item.data.get('id', ''))
                username = get_mention_username(user_id)
                if message_item.data.get('name', None) is None and username is not None:
                    message_item.data['name'] = username
                    flag_updated = True
                message_data.append(message_item)
                continue
            if not isinstance(message_item, _common.OlivOS.messageAPI.PARA.text):
                message_data.append(message_item)
                continue
            text_content = message_item.data.get('text', '')
            if not isinstance(text_content, str):
                message_data.append(message_item)
                continue
            last_index = 0
            flag_text_updated = False
            for match in _common.re.finditer(r'<@([^<>]+)>', text_content):
                user_id = str(match.group(1))
                if user_id not in mention_map:
                    continue
                if match.start() > last_index:
                    message_data.append(
                        _common.OlivOS.messageAPI.PARA.text(text_content[last_index:match.start()])
                    )
                message_data.append(
                    _common.OlivOS.messageAPI.PARA.at(
                        id=user_id,
                        name=mention_map[user_id]
                    )
                )
                last_index = match.end()
                flag_text_updated = True
            if flag_text_updated:
                if last_index < len(text_content):
                    message_data.append(
                        _common.OlivOS.messageAPI.PARA.text(text_content[last_index:])
                    )
                flag_updated = True
            else:
                message_data.append(message_item)
    else:
        message_data = list(message_obj.data)
        # 无 mentions 时也尝试用缓存补全 at 段昵称。
        if bot_hash is not None:
            for message_item in message_data:
                if (
                    isinstance(message_item, _common.OlivOS.messageAPI.PARA.at)
                    and message_item.data.get('name', None) is None
                ):
                    user_id = str(message_item.data.get('id', ''))
                    if user_id in ['', 'all', 'everyone']:
                        continue
                    cached_name = _common._get_qq_user_name_from_cache(bot_hash, user_id)
                    if cached_name is not None:
                        message_item.data['name'] = cached_name
                        flag_updated = True

    if flag_backfill:
        # QQ 群/C2C 修正:平台把 @成员 降级为 <qqbot-at-user id=""/> 或
        # <qqbot-at-everyone/>(群聊 @全体，2026-10-26 起平台支持)时,content 中拿不到 openid,
        # 但事件 mentions 数组按出现顺序携带真实 openid,这里按序回填。
        tmp_self_ids = set()
        if self_ids is not None:
            tmp_self_ids = {str(self_id) for self_id in self_ids if self_id is not None}
        used_ids = set()
        for message_item in message_data:
            if isinstance(message_item, _common.OlivOS.messageAPI.PARA.at):
                user_id = str(message_item.data.get('id', ''))
                if user_id not in ['', 'all', 'everyone']:
                    used_ids.add(user_id)
        candidate_ids = [
            mention_id
            for mention_id in _common._get_qq_ordered_mention_ids(mentions)
            if mention_id not in used_ids and mention_id not in tmp_self_ids
        ]
        placeholder_paras = [
            message_item
            for message_item in message_data
            if isinstance(message_item, _common.OlivOS.messageAPI.PARA.at)
            and str(message_item.data.get('id', '')) == ''
        ]
        degraded_all_paras = [
            message_item
            for message_item in message_data
            if isinstance(message_item, _common.OlivOS.messageAPI.PARA.at)
            and str(message_item.data.get('id', '')) in ['all', 'everyone']
        ]
        # 空 id 占位:能填多少填多少,按出现顺序对应 mentions 顺序。
        for message_item in placeholder_paras:
            if len(candidate_ids) == 0:
                break
            message_item.data['id'] = candidate_ids.pop(0)
            username = get_mention_username(message_item.data['id'])
            if username is not None and message_item.data.get('name', None) is None:
                message_item.data['name'] = username
            flag_updated = True
        # 降级成 all 的 at:仅在数量与剩余 mentions 完全对应时按序回填,
        # 数量对不上时保持原样,避免误改(保守处理)。
        if (
            len(degraded_all_paras) > 0
            and len(candidate_ids) > 0
            and len(degraded_all_paras) == len(candidate_ids)
        ):
            for message_item in degraded_all_paras:
                message_item.data['id'] = candidate_ids.pop(0)
                username = get_mention_username(message_item.data['id'])
                if username is not None and message_item.data.get('name', None) is None:
                    message_item.data['name'] = username
            flag_updated = True
        # 未能回填的空 id 占位段没有任何可用语义,直接清理,避免误当 at 全体。
        tmp_message_data = []
        for message_item in message_data:
            if (
                isinstance(message_item, _common.OlivOS.messageAPI.PARA.at)
                and str(message_item.data.get('id', '')) == ''
            ):
                flag_updated = True
                continue
            tmp_message_data.append(message_item)
        message_data = tmp_message_data

    if flag_updated:
        message_obj.data = message_data
        if isinstance(message_obj.data_raw, list):
            # 兼容层会处理 data_raw，避免其浅拷贝误删 message_sdk.data 中的 name。
            message_obj.data_raw = _common.copy.deepcopy(message_obj.data)


@_common._restore_qqguildv2_metadata
def _build_incoming_message_obj(
    target_event,
    event_data,
    plugin_event_bot_hash,
    message_mode,
    strip_leading=False,
    strip_before_check=False
):
    message_content, face_data = _common._get_qq_message_content(event_data)
    structured_message_para = _common._get_qq_message_para(event_data, plugin_event_bot_hash)
    if strip_before_check and isinstance(message_content, str):
        message_content = message_content.lstrip(' ')
    is_picture = isinstance(structured_message_para, _common.OlivOS.messageAPI.PARA.image)
    if structured_message_para is not None and not is_picture:
        message_obj = _common.OlivOS.messageAPI.Message_templet(
            'olivos_para',
            [structured_message_para]
        )
    elif message_content is not None:
        if message_content != '':
            if strip_leading:
                message_content = message_content.lstrip(' ')
            message_obj = _common.OlivOS.messageAPI.Message_templet(
                message_mode,
                message_content
            )
            message_obj.mode_rx = target_event.plugin_info['message_mode_rx']
            message_obj.data_raw = message_obj.data.copy()
        else:
            message_obj = _common.OlivOS.messageAPI.Message_templet('olivos_para', [])
    else:
        message_obj = _common.OlivOS.messageAPI.Message_templet('olivos_para', [])
    if is_picture:
        message_obj.data.append(structured_message_para)
        message_obj.data_raw.append(_common.copy.deepcopy(structured_message_para))
    _common._append_qq_message_attachments(
        message_obj,
        event_data.get('attachments', None),
        face_data=face_data,
        skip=isinstance(structured_message_para, _common.OlivOS.messageAPI.PARA.forward)
    )
    return message_obj, face_data


@_common._restore_qqguildv2_metadata
def _apply_incoming_message_payload(target_event, message_obj, event_data):
    target_event.data.message_sdk = message_obj
    target_event.data.message_id = str(event_data.get('id', ''))
    target_event.data.raw_message = message_obj
    target_event.data.raw_message_sdk = message_obj
    target_event.data.font = None


@_common._restore_qqguildv2_metadata
def _qq_user_fallback_name(user_id):
    # 平台没下发 username 时,下游插件(如 OlivaDiceCore 的 tUserName)会拿到空名字。
    # 这里按 openid 生成一个稳定的占位名,保证插件侧永远拿到非空用户名。
    # 占位名只用于展示,不写进用户缓存,真正昵称一到就会被覆盖。
    text = '' if user_id is None else str(user_id).strip()
    if text == '':
        return _common.OlivOS.L10NAPI.t('QQ user')
    tail = ''.join(char for char in text if char.isalnum())[-6:]
    if tail == '':
        return _common.OlivOS.L10NAPI.t('QQ user')
    return _common.OlivOS.L10NAPI.t('QQ user%s') % tail


@_common._restore_qqguildv2_metadata
def _apply_incoming_sender(target_event, user_id, nickname, role='member', card=None):
    # nickname/name 只放全局昵称（QQ 用户名）。群名片单独放 card，
    # 避免插件把群名片当成用户全局名（如 OlivaDiceCore 的 tUserName 读 sender['name']）。
    user_id_text = str(user_id)
    # 缺 username 时补稳定占位名,别让插件拿到空用户名或占位词「用户」。
    if not _common._qq_nickname_usable(nickname):
        nickname = _common._qq_user_fallback_name(user_id_text)
    target_event.data.sender['user_id'] = user_id_text
    target_event.data.sender['nickname'] = nickname
    target_event.data.sender['id'] = user_id_text
    target_event.data.sender['name'] = nickname
    target_event.data.sender['sex'] = 'unknown'
    target_event.data.sender['age'] = 0
    target_event.data.sender['role'] = role
    if _common._qq_nickname_usable(card):
        target_event.data.sender['card'] = card.strip()


@_common._restore_qqguildv2_metadata
def _register_qq_forward_message(bot_hash, forward_id, messages):
    # Global state is owned by the compatibility namespace.
    if forward_id is None:
        return
    bot_hash = str(bot_hash)
    forward_id = str(forward_id)
    now = _common.time.monotonic()
    with _common.sdkForwardMessageInfoLock:
        if now - _common.sdkForwardMessageInfoLastCleanup >= _common._policy.MESSAGE_CACHE_SWEEP_INTERVAL:
            expired_keys = [
                key_this
                for key_this, data_this in _common.sdkForwardMessageInfo.items()
                if data_this['expires_at'] <= now
            ]
            for key_this in expired_keys:
                _common.sdkForwardMessageInfo.pop(key_this, None)
            _common.sdkForwardMessageInfoLastCleanup = now
        cache_key = (bot_hash, forward_id)
        if (
            cache_key not in _common.sdkForwardMessageInfo
            and len(_common.sdkForwardMessageInfo) >= _common._policy.sdkForwardMessageInfoMaxSize
        ):
            oldest_key = min(
                _common.sdkForwardMessageInfo,
                key=_common._restore_qqguildv2_metadata(
                    lambda key_this: _common.sdkForwardMessageInfo[key_this]['expires_at']
                )
            )
            _common.sdkForwardMessageInfo.pop(oldest_key, None)
        _common.sdkForwardMessageInfo[cache_key] = {
            'messages': _common.copy.deepcopy(messages),
            'expires_at': now + _common._policy.sdkForwardMessageInfoTTL
        }


@_common._restore_qqguildv2_metadata
def _get_qq_forward_message(bot_hash, forward_id):
    if forward_id is None:
        return None
    cache_key = (str(bot_hash), str(forward_id))
    now = _common.time.monotonic()
    with _common.sdkForwardMessageInfoLock:
        cache_data = _common.sdkForwardMessageInfo.get(cache_key, None)
        if cache_data is None:
            return None
        if cache_data['expires_at'] <= now:
            _common.sdkForwardMessageInfo.pop(cache_key, None)
            return None
        return _common.copy.deepcopy(cache_data['messages'])


class event_action_common(object):
    @_common._restore_qqguildv2_metadata
    def _normalize_outgoing_message(target_event, message):
        if isinstance(message, _common.OlivOS.messageAPI.Message_templet):
            return message
        message_mode = target_event.plugin_info.get(
            'message_mode_tx',
            _common.OlivOS.infoAPI.OlivOS_message_mode_tx_unity
        )
        if type(message) is list:
            if all(
                isinstance(message_item, _common.OlivOS.messageAPI.PARA_templet)
                for message_item in message
            ):
                return _common.OlivOS.messageAPI.Message_templet('olivos_para', message)
            return _common.OlivOS.messageAPI.Message_templet('olivos_para', [])
        if type(message) not in [str, list]:
            message = str(message)
        return _common.OlivOS.messageAPI.Message_templet(message_mode, message)

    @_common._restore_qqguildv2_metadata
    def _get_message_reference_id(message):
        for message_this in message.data:
            if not isinstance(message_this, _common.OlivOS.messageAPI.PARA.reply):
                continue
            message_id = message_this.data.get('id', None)
            if message_id is not None and str(message_id) != '':
                return str(message_id)
        return None

    @_common._restore_qqguildv2_metadata
    def _qq_markdown_to_plain_text(content):
        """把 markdown 卡片降级成普通文本：去图片、去链接语法与表格分隔行。"""
        lines = []
        for raw_line in str(content).replace('\r\n', '\n').replace('\r', '\n').split('\n'):
            line = raw_line
            line = _common.re.sub(r'!\[[^\]]*\]\([^)]*\)', '', line)
            line = _common.re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', line)
            line = _common.re.sub(r'^\s{0,3}#{1,6}\s*', '', line)
            line = line.replace('**', '').replace('__', '').replace('`', '')
            if '|' in line:
                if _common.re.fullmatch(r'\s*\|?[\s:|-]+\|?\s*', line):
                    continue
                line = _common.re.sub(r'\s*\|\s*', ' ', line).strip()
            if line.startswith('> '):
                line = line[2:]
            lines.append(line.rstrip())
        text = '\n'.join(lines)
        text = _common.re.sub(r'\n{3,}', '\n\n', text)
        return text.strip()

    @_common._restore_qqguildv2_metadata
    def _qq_text_tokens(text):
        """把文本切成最小不可分单元：内联标签整体保留，其余按字符。"""
        tokens = []
        index = 0
        length = len(text)
        while index < length:
            if text[index] == '<':
                close = text.find('>', index)
                # QQ 的内联标签（<qqbot-at-user .../> 等）不允许从中间切开。
                if close != -1 and close - index <= _common._policy.MESSAGE_INLINE_TAG_MAX_LENGTH:
                    tokens.append(text[index:close + 1])
                    index = close + 1
                    continue
            tokens.append(text[index])
            index += 1
        return tokens

    @_common._restore_qqguildv2_metadata
    def _split_qq_text_by_bytes(
        text,
        max_bytes=_common._policy.qqSendLengthFallbackMaxBytes,
        max_parts=_common._policy.qqSendLengthFallbackMaxParts
    ):
        """按 UTF-8 字节切段：单段不超过 max_bytes，最多 max_parts 段。

        超出的内容不硬塞进最后一段（那样反而会被平台整段拒掉），由调用方按
        丢弃字节数如实记录。内联标签作为整体参与切分，不会被切断。
        """
        if len(text.encode('utf-8')) <= max_bytes:
            return [text]
        parts = []
        current = []
        size = 0
        for token in _common.event_action._qq_text_tokens(text):
            token_size = len(token.encode('utf-8'))
            if size > 0 and size + token_size > max_bytes:
                parts.append(''.join(current))
                current = []
                size = 0
                if len(parts) >= max_parts:
                    return parts
            current.append(token)
            size += token_size
        if len(current) > 0:
            if len(parts) < max_parts:
                parts.append(''.join(current))
        return parts

    # 按首个有效消息段确定图文方向，并将每个富媒体与相邻文字分组
    @_common._restore_qqguildv2_metadata
    def _get_message_send_chunks(
        message,
        media_types,
        allow_at_all=True,
        flag_qq=True
    ):
        media_types = tuple(media_types)
        message_items = []
        for message_this in message.data:
            if isinstance(message_this, _common.OlivOS.messageAPI.PARA.text):
                text_content = message_this.OP()
                # 空文字段不应改变整条消息按图片开头还是按文字开头分组。
                if text_content != '':
                    message_items.append(('text', text_content))
            elif isinstance(message_this, _common.OlivOS.messageAPI.PARA.at):
                at_content = _common.markdown_tag.at_para(
                    message_this,
                    allow_at_all=allow_at_all,
                    flag_qq=flag_qq
                )
                if at_content != '':
                    message_items.append(('text', at_content))
            elif isinstance(message_this, media_types):
                message_items.append(('media', message_this))

        if len(message_items) == 0:
            return []

        message_chunks = []
        text_buffer = ''
        media_buffer = None
        if message_items[0][0] == 'media':
            # 图片开头时，后续文字归属前一张图片：图片1-文字1-图片2-文字2。
            for item_type, item_data in message_items:
                if item_type == 'text':
                    text_buffer += item_data
                else:
                    if media_buffer is not None:
                        message_chunks.append((text_buffer, media_buffer))
                        text_buffer = ''
                    media_buffer = item_data
            if media_buffer is not None:
                message_chunks.append((text_buffer, media_buffer))
        else:
            # 文字开头时，前置文字归属后一张图片：文字1-图片1-文字2-图片2。
            for item_type, item_data in message_items:
                if item_type == 'text':
                    text_buffer += item_data
                else:
                    message_chunks.append((text_buffer, item_data))
                    text_buffer = ''
            if text_buffer != '':
                message_chunks.append((text_buffer, None))
        return message_chunks

    @_common._restore_qqguildv2_metadata
    def _get_qq_log_text_preview(content):
        """把正文压成单行日志正文（换行写成字面量 \\n，内容不截断）。

        callbackLogger 只输出 val_list 里点名的字段，正文不在其中，
        导致日志只看得到「发了 markdown、message_id 是多少」。这里把正文
        压成单行，交给 send 时挂回 res_data['data']['content']。
        """
        if content is None:
            return None
        tmp_raw = str(content)
        if tmp_raw.strip() == '':
            return None
        # 日志一行一条：换行写字面量 \\n，正文一条都不截断。
        return tmp_raw.replace('\r\n', '\n').replace('\r', '\n').replace('\n', '\\n')

    @_common._restore_qqguildv2_metadata
    def _attach_qq_log_content(res_data, content):
        """把正文摘要挂到返回值上，供 callbackLogger 的 content 字段输出。"""
        # res_data 是 dict 的子类（universal_result），不能用 type() is dict 判断
        if not isinstance(res_data, dict) or content is None:
            return res_data
        tmp_data = res_data.get('data', None)
        if not isinstance(tmp_data, dict):
            tmp_data = {}
            res_data['data'] = tmp_data
        tmp_data['content'] = content
        return res_data
