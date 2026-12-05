# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/qqGuildv2SDKCommon.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   qqGuildv2 公用常量、事件解析、基础请求与跨场景能力
'''

import base64
import copy
import hashlib
import io
import ipaddress
import json
import mimetypes
import os
import re
import socket
import threading
import time
import traceback
import uuid
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from enum import IntEnum
from fractions import Fraction
from heapq import heappop, heappush
from urllib import parse

import requests as req
from PIL import Image
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from requests_toolbelt import MultipartEncoder

import OlivOS

from . import qqGuildv2Store as qqStore
from .qqGuildv2PassivePool import PassivePool
from . import qqGuildv2Policy as _policy

modelName = 'qqGuildv2SDK'
event_action = None
API = None


class intents_T(IntEnum):
    GUILDS = (1 << 0)  # 频道变更
    GUILD_MEMBERS = (1 << 1)  # 频道成员变更
    GUILD_MESSAGES = (1 << 9)  # 消息事件，仅 *私域* 机器人能够设置此 intents。
    GUILD_MESSAGE_REACTIONS = (1 << 10)  # 表情表态事件
    DIRECT_MESSAGE = (1 << 12)  # 私聊消息
    OPEN_FORUMS_EVENT = (1 << 18)  # 开放论坛事件
    AUDIO_OR_LIVE_CHANNEL_MEMBER = (1 << 19)  # 音视频/直播子频道成员进出
    INTERACTION = (1 << 26)  # 互动事件变更(按钮回调等)
    MESSAGE_AUDIT = (1 << 27)  # 消息审核变更
    FORUMS_EVENT = (1 << 28)  # 论坛事件，仅 *私域* 机器人能够设置此 intents。
    AUDIO_ACTION = (1 << 29)  # 语音消息
    PUBLIC_GUILD_MESSAGES = (1 << 30)  # 消息事件，此为公域的频道消息事件
    PUBLIC_QQ_GROUP_MEMBERS = (1 << 24)  # QQ 群成员及机器人进退群事件(实测生效位,官方文档写 1<<15 有误)
    GROUP_AND_C2C_EVENT = (1 << 25)  # QQ 群消息与 C2C 单聊消息事件
    PUBLIC_QQ_MESSAGES = GROUP_AND_C2C_EVENT  # 兼容旧名称


sdkAPIHost = {
    'default': 'https://api.bot.qq.com',
    'sandbox': 'https://api.bot.qq.com',
    'bots': 'https://api.bot.qq.com'
}

sdkAPIRoute = {
    'guilds': '/guilds',
    'channels': '/channels',
    'dms': '/dms',
    'users': '/users',
    'users_me': '/users/@me',
    'gateway': '/gateway',
    'interactions': '/interactions',
    'qq_users': '/v2/users',
    'qq_groups': '/v2/groups',
    'generate_url_link': '/v2/generate_url_link',
    'menu': '/v2/menu',
    'panels': '/v2/panels',
    'media_images': '/v2/media-images',
    'getAppAccessToken': '/app/getAppAccessToken'
}

sdkAPIRouteTemp = {
    'guild_id': '-1',
    'channel_id': '-1',
    'user_id': '-1',
    'openid': '-1',
    'group_openid': '-1',
    'message_id': '-1',
    'member_openid': '-1',
    'strategy_id': '-1',
    'panel_id': '-1',
    'image_id': '-1'
}


def _new_qq_passive_pool(lock):
    return PassivePool(
        lock, max_size=_policy.QQ_PASSIVE_POOL_SIZE, per_chat=_policy.QQ_PASSIVE_POOL_PER_CHAT,
        protected_depth=_policy.QQ_PASSIVE_POOL_PROTECTED_DEPTH
    )


_QQ_MESSAGE_ROUTES = {
    sdkAPIRoute['qq_groups'] + '/{group_openid}/messages': ('qq_group', 'group_openid'),
    sdkAPIRoute['qq_users'] + '/{openid}/messages': ('qq_private', 'openid'),
}
_QQ_MEDIA_ROUTES = {
    sdkAPIRoute['qq_groups'] + '/{openid}/files': 'qq_group',
    sdkAPIRoute['qq_users'] + '/{openid}/files': 'qq_private',
}

sdkSubSelfInfo = {}
sdkSubSelfOpenInfo = {}
sdkSubSelfOpenInfoLock = threading.RLock()
sdkSubSelfOpenInfoRetryAt = {}
sdkSubSelfOpenInfoRequestHistory = {}
# 兼容保留：11253 禁用状态已收编到 sdkQQGroupApiDenied[(bot_hash, 'group_bot_state')]。
sdkSubSelfOpenInfoDisabled = set()
sdkSubSelfOpenInfoInFlight = set()
sdkSubSelfOpenInfoFile = os.path.join('data', 'qqGuildv2', 'bot_self.json')
sdkTokenInfo = {}
sdkMsgidinfo = {}
sdkMsgidinfoLock = threading.RLock()
_qq_passive_pool = _new_qq_passive_pool(sdkMsgidinfoLock)
_qq_seq_origins = {}
_qq_pool_permissions = OrderedDict()
_qq_pool_permission_floor = int(time.time()) - 1
_qq_friend_events = OrderedDict()
_qq_seq_deadlines = []
sdkEventidinfo = {}
sdkEventidinfoLock = threading.Lock()
# 群聊被动回复档位缓存。
sdkGroupPassiveLimitInfo = {}
sdkGroupPassiveLimitLock = threading.RLock()
sdkDeleteRateInfo = {}
sdkDeleteRateInfoLock = threading.Lock()
sdkSelfInfo = {}
# 富媒体上传 file_info 缓存:同一资源在平台返回的 ttl 内重发时免重复上传。
sdkResourceUploadInfo = {}
sdkResourceUploadInfoLock = threading.Lock()
sdkGroupRestrictChatInfo = {}
sdkGroupRestrictChatInfoLock = threading.Lock()

qqMessageEventTypes = {
    'MESSAGE_CREATE',
    'AT_MESSAGE_CREATE',
    'DIRECT_MESSAGE_CREATE',
    'GROUP_AT_MESSAGE_CREATE',
    'GROUP_MESSAGE_CREATE',
    'C2C_MESSAGE_CREATE'
}
qqAtBotEventTypes = {
    'AT_MESSAGE_CREATE',
    'GROUP_AT_MESSAGE_CREATE'
}
# 映射到 OlivOS 标准事件的平台事件
qqGuildMemberEventTypes = {
    'GUILD_MEMBER_ADD',
    'GUILD_MEMBER_REMOVE'
}
qqRecallEventTypes = {
    'MESSAGE_DELETE',
    'PUBLIC_MESSAGE_DELETE',
    'DIRECT_MESSAGE_DELETE'
}
# 对不上 OlivOS 标准事件的平台事件:在 SDK 层解析并记录
# (event_action.get_unhandled_events 可查); INTERACTION_CREATE 的按钮另行投递。
qqInternalEventTypes = {
    'GUILD_CREATE', 'GUILD_UPDATE', 'GUILD_DELETE',
    'CHANNEL_CREATE', 'CHANNEL_UPDATE', 'CHANNEL_DELETE',
    'GUILD_MEMBER_UPDATE',
    'MESSAGE_REACTION_ADD', 'MESSAGE_REACTION_REMOVE',
    'MESSAGE_AUDIT_PASS', 'MESSAGE_AUDIT_REJECT',
    'INTERACTION_CREATE',
    'FRIEND_DEL', 'C2C_MSG_REJECT', 'C2C_MSG_RECEIVE',
    'GROUP_MSG_REJECT', 'GROUP_MSG_RECEIVE',
    'SUBSCRIBE_MESSAGE_STATUS',
    'FORUM_THREAD_CREATE', 'FORUM_THREAD_UPDATE', 'FORUM_THREAD_DELETE',
    'FORUM_POST_CREATE', 'FORUM_POST_DELETE',
    'FORUM_REPLY_CREATE', 'FORUM_REPLY_DELETE',
    'FORUM_PUBLISH_AUDIT_RESULT',
    'OPEN_FORUM_THREAD_CREATE', 'OPEN_FORUM_THREAD_UPDATE', 'OPEN_FORUM_THREAD_DELETE',
    'OPEN_FORUM_POST_CREATE', 'OPEN_FORUM_POST_DELETE',
    'OPEN_FORUM_REPLY_CREATE', 'OPEN_FORUM_REPLY_DELETE',
    'AUDIO_START', 'AUDIO_FINISH', 'AUDIO_ON_MIC', 'AUDIO_OFF_MIC',
    'AUDIO_OR_LIVE_CHANNEL_MEMBER_ENTER', 'AUDIO_OR_LIVE_CHANNEL_MEMBER_EXIT'
}
qqDispatchEventTypes = (
    qqMessageEventTypes
    | qqGuildMemberEventTypes
    | qqRecallEventTypes
    | qqInternalEventTypes
    | {
        'FRIEND_ADD',
        'GROUP_ADD_ROBOT',
        'GROUP_DEL_ROBOT',
        'GROUP_MEMBER_ADD',
        'GROUP_MEMBER_REMOVE',
        'GROUP_JOIN_REQUEST',
        'READY'
    }
)
qqEventReplyTypes = {
    'qq_group': {
        'INTERACTION_CREATE',
        'GROUP_ADD_ROBOT',
        'GROUP_MEMBER_ADD',
        'GROUP_MSG_RECEIVE'
    },
    'qq_private': {
        'INTERACTION_CREATE',
        'C2C_MSG_RECEIVE',
        'FRIEND_ADD'
    }
}
qqAsyncAcceptedCodes = {304023, 304024}
qqPassiveFallbackErrorCodes = {
    # 40034031：msgid 已经过期，清除被动回复凭据后尝试主动发送。
    'msg_id': {304103, 40034005, 40034024, 40034031, 40034128},
    'event_id': {40034025, 40034026, 40034027, 40034128}
}
qqLocalPassiveFallbackErrors = {
    'passive reply no longer available',
    'passive reply sequence cache is full',
    'passive reply count exceeded',
    'passive event reply cache is full',
    'passive event reply count exceeded'
}

qqMarkdownImageStageNames = {
    'prepare': 'Request upload',
    'upload': 'Upload image',
    'complete': 'Complete upload',
    'list': 'Query media',
    'delete': 'Delete media'
}
# 富媒体（分片）上传各阶段的中文名，用于失败日志。
qqUploadStageNames = {
    'direct': 'Direct upload',
    'upload_prepare': 'Pre-upload',
    'upload_part': 'Part upload',
    'upload_part_put': 'Part direct upload',
    'upload_part_finish': 'Part confirm',
    'chunk_merge': 'Part merge'
}
qqEventDedupeCache = {}
qqEventDedupeLock = threading.Lock()
# 远程图片下载"钉住 DNS 解析"窗口的互斥锁（见 event_action._fetch_markdown_image_with_addresses）。
qqMarkdownImageFetchLock = threading.Lock()
# 消息内容缓存:收到/发出的消息按 message_id 暂存,供 get_msg 取引用文本。
# QQ 群/C2C 无"获取指定消息"官方接口,该缓存是取引用文本的唯一来源;频道可回源官方接口。
sdkRxMessageInfo = {}
sdkRxMessageInfoLock = threading.Lock()
sdkRxMessageInfoLastCleanup = 0.0
# 合并转发节点缓存:OneBot 风格通过外层消息 ID 再取回节点列表。
sdkForwardMessageInfo = {}
sdkForwardMessageInfoLock = threading.Lock()
sdkForwardMessageInfoLastCleanup = 0.0
# QQ 群/C2C 引用索引:message_scene.ext 的 msg_idx <-> message_id。
# 接收时把 ref_msg_idx 还原为业务层 message_id，发送时再反向转为 REFIDX。
sdkMsgIdxInfo = {}
sdkMsgIdxInfoLock = threading.Lock()
sdkMsgIdxInfoLastCleanup = 0.0
# 未映射到 OlivOS 标准事件的平台事件环形缓存(按 bot 维度),供 SDK 层查询。
sdkUnhandledEventInfo = {}
sdkUnhandledEventLock = threading.Lock()
# 用户信息缓存:消息/事件/mentions 中出现过的用户,按各类 openid 建索引,
# 记录昵称/角色/union_openid 等,供 get_stranger_info / at 昵称补全使用。
sdkUserInfo = {}
sdkUserInfoLock = threading.Lock()
sdkUserInfoLastCleanup = 0.0
# QQ 群成员持久化缓存由 SQLite 存储层统一管理。
# 群管理接口滑动窗口限流:各接口独立配额(QPM),不与消息/撤回等共享池子互抢。
sdkQQGroupApiRateInfo = {}
sdkQQGroupApiRateInfoLock = threading.Lock()
sdkQQUserInfoRateHistory = deque()
sdkQQUserInfoRateLock = threading.Lock()
qqUserInfoNoFriendCode = 40184001
# 未成年人模式:该账号在未成年人模式下不提供用户资料,按 miss 处理,不进缓存也不重试。
qqUserInfoMinorModeCodes = {40011033}
sdkQQUserInfoMinorLogged = {}
sdkQQUserInfoMinorLogLock = threading.Lock()
# 11253 按 (bot_hash, op_key) 在本进程永久禁用；其他权限/频控错误按群退避。
sdkQQGroupApiDenied = set()
sdkQQGroupApiBackoff = {}
qqGroupApiDeniedCode = 11253
# QQ OpenAPI V2 常见同时返回旧 code(11253) 与新版 8 位 err_code(40012010)。
qqGroupApiDeniedCodes = {11253, 40012010}
# 11255 降级为 suspect 后的复核状态（按 (bot_hash, group_openid) 隔离，单后台线程消费）。
sdkQQGroupSuspectState = {}
sdkQQGroupSuspectDue = []
sdkQQGroupSuspectGeneration = {}
sdkQQGroupSuspectPending = {}
sdkQQGroupSuspectVerifying = set()
sdkQQGroupSuspectLock = threading.Lock()
sdkQQGroupSuspectThread = None
sdkQQGroupSuspectEvent = threading.Event()
# Tier 2 定期全量错峰校准:优先队列 + SQL 巡检，统一投递后台续翻 worker。
sdkQQGroupCalibrationGroups = {}
sdkQQGroupCalibrationBotInfo = {}
sdkQQGroupCalibrationLock = threading.Lock()
sdkQQGroupCalibrationThread = None
# 群成员后台续翻队列：统一层首屏仅拉 1 页，剩余页由单线程后台匀速补全。
sdkQQGroupWarmQueue = deque()
sdkQQGroupWarmPending = set()
sdkQQGroupWarmSeen = {}
sdkQQGroupWarmStartedAt = {}
sdkQQGroupWarmFailCooldown = {}
sdkQQGroupWarmLock = threading.Lock()
sdkQQGroupWarmThread = None
sdkQQGroupWarmEvent = threading.Event()
sdkQQGroupWarmRateLimitUntilByBot = {}
# 手动全量刷新群成员冷却：同一 (bot_hash, group_openid) 60 秒内不重复触发全量翻页。
sdkQQGroupRefreshCooldown = {}
sdkQQGroupRefreshCooldownLock = threading.Lock()
# 后台续翻每日页预算（按 (bot_hash, 'YYYY-MM-DD') 隔离），防止大号无限消耗配额。
sdkQQGroupWarmDailyPages = {}
sdkQQGroupWarmDailyLock = threading.Lock()
# Tier 1 单成员补全队列：入群事件触发，单线程消费 + 有界延迟重试。
sdkQQGroupTier1Queue = deque()
sdkQQGroupTier1Delayed = []
sdkQQGroupTier1Pending = set()
sdkQQGroupTier1Lock = threading.Lock()
sdkQQGroupTier1Thread = None
sdkQQGroupTier1Event = threading.Event()


class bot_info_T(object):
    def __init__(self, id=-1, access_token=None, model='private', intents=0):
        self.id = id
        self.access_token = access_token
        self.model = model
        self.intents = intents
        self.debug_mode = False
        self.debug_logger = None


def get_SDK_bot_info_from_Plugin_bot_info(plugin_bot_info):
    res = bot_info_T(
        id=plugin_bot_info.id,
        access_token=plugin_bot_info.post_info.access_token,
        model=plugin_bot_info.platform.get('model', 'private'),
        intents=plugin_bot_info.post_info.port
    )
    res.debug_mode = plugin_bot_info.debug_mode
    return res


def get_SDK_bot_info_from_Event(target_event):
    res = get_SDK_bot_info_from_Plugin_bot_info(target_event.bot_info)
    return res


def is_qqGuildv2_webhook_account(bot_info):
    try:
        if bot_info is None:
            return False
        if bot_info.platform.get('sdk', None) != 'qqGuildv2_link':
            return False
        tmp_type = None
        if getattr(bot_info, 'post_info', None) is not None:
            tmp_type = bot_info.post_info.type
        return str(tmp_type) == 'post'
    except Exception:
        return False


def _get_qqGuildv2_ed25519_seed_bytes(secret):
    if secret is None:
        return None
    seed = str(secret)
    if seed == '':
        return None
    while len(seed) < 32:
        seed = seed + seed
    return seed[:32].encode('utf-8')


def _get_qqGuildv2_ed25519_private_key(secret):
    try:
        seed = _get_qqGuildv2_ed25519_seed_bytes(secret)
        if seed is None:
            return None
        return Ed25519PrivateKey.from_private_bytes(seed)
    except Exception:
        return None


def sign_qqGuildv2_webhook_validation(secret, event_ts, plain_token):
    try:
        private_key = _get_qqGuildv2_ed25519_private_key(secret)
        if private_key is None:
            return None
        msg = ('%s%s' % (str(event_ts), str(plain_token))).encode('utf-8')
        return private_key.sign(msg).hex()
    except Exception:
        return None


def verify_qqGuildv2_webhook_signature(secret, timestamp, body, signature):
    try:
        if timestamp is None or signature is None or body is None:
            return False
        tmp_timestamp = str(timestamp)
        tmp_signature = str(signature).strip()
        if tmp_timestamp == '' or tmp_signature == '':
            return False
        if type(body) is str:
            body = body.encode('utf-8')
        sig = bytes.fromhex(tmp_signature)
        if len(sig) != 64 or sig[63] & 224 != 0:
            return False
        private_key = _get_qqGuildv2_ed25519_private_key(secret)
        if private_key is None:
            return False
        public_key = private_key.public_key()
        msg = tmp_timestamp.encode('utf-8') + body
        public_key.verify(sig, msg)
        return True
    except Exception:
        return False


def get_qqGuildv2_webhook_validation(payload_obj):
    try:
        if type(payload_obj) is not dict:
            return None, None
        if payload_obj.get('op', None) != 13:
            return None, None
        data = payload_obj.get('d', None)
        if type(data) is not dict:
            return None, None
        plain_token = data.get('plain_token', None)
        event_ts = data.get('event_ts', None)
        if plain_token is None or event_ts is None:
            return None, None
        return str(plain_token), str(event_ts)
    except Exception:
        return None, None


'''
对于WEBSOCKET接口的PAYLOAD实现
'''


class payload_template(object):
    def __init__(self, data=None, is_rx=False):
        self.active = True
        self.data = self.data_T()
        self.load(data, is_rx)

    class data_T(object):
        def __init__(self):
            self.id = None
            self.op = None
            self.d = None
            self.s = None
            self.t = None

    def dump(self):
        res_obj = {}
        for data_this in self.data.__dict__:
            if self.data.__dict__[data_this] is not None:
                res_obj[data_this] = self.data.__dict__[data_this]
        res = json.dumps(obj=res_obj)
        return res

    def load(self, data, is_rx):
        if data is not None:
            if type(data) is dict:
                if 'id' in data:
                    if type(data['id']) is str:
                        self.data.id = data['id']
                    else:
                        self.active = False
                if 'op' in data:
                    if type(data['op']) is int:
                        self.data.op = data['op']
                    else:
                        self.active = False
                else:
                    self.active = False
                if 'd' in data:
                    self.data.d = data['d']
                if 's' in data:
                    if type(data['s']) is int:
                        self.data.s = data['s']
                    else:
                        self.active = False
                if 't' in data:
                    if type(data['t']) is str:
                        self.data.t = data['t']
                    else:
                        self.active = False
                elif is_rx and self.data.op == 0:
                    self.active = False
            else:
                self.active = False
        return self


class PAYLOAD(object):
    class rxPacket(payload_template):
        def __init__(self, data):
            payload_template.__init__(self, data, True)

    class sendIdentify(payload_template):
        def __init__(self, bot_info: bot_info_T, intents=(int(intents_T.GUILDS) | int(intents_T.DIRECT_MESSAGE))):
            tmp_intents = intents
            # 频道通用可订阅事件位(公私域均可):成员变更/表情表态/互动回调/消息审核。
            tmp_common_intents = (
                int(intents_T.GUILD_MEMBERS)
                | int(intents_T.GUILD_MESSAGE_REACTIONS)
                | int(intents_T.INTERACTION)
                | int(intents_T.MESSAGE_AUDIT)
            )
            if bot_info.model in ['private']:
                tmp_intents |= int(intents_T.GUILD_MESSAGES)
                tmp_intents |= int(intents_T.FORUMS_EVENT)
                tmp_intents |= tmp_common_intents
            elif bot_info.model in ['public', 'sandbox']:
                tmp_intents |= int(intents_T.PUBLIC_GUILD_MESSAGES)
                tmp_intents |= int(intents_T.GROUP_AND_C2C_EVENT)
                tmp_intents |= int(intents_T.PUBLIC_QQ_GROUP_MEMBERS)
                tmp_intents |= tmp_common_intents
            elif bot_info.model in ['public_guild_only']:
                tmp_intents |= int(intents_T.PUBLIC_GUILD_MESSAGES)
                tmp_intents |= tmp_common_intents
            elif bot_info.model in ['private_intents', 'public_intents', 'sandbox_intents']:
                tmp_intents = bot_info.intents
            # QQ 群成员进退群事件实测走 1<<24,群/C2C 消息走 1<<25,两位互为兼容:
            # 有其一即两个都订。官方文档标注的 1<<15 实测无效,不参与订阅。
            qq_group_compat_intents = (
                int(intents_T.PUBLIC_QQ_GROUP_MEMBERS)
                | int(intents_T.GROUP_AND_C2C_EVENT)
            )
            if tmp_intents & qq_group_compat_intents:
                tmp_intents |= qq_group_compat_intents
            payload_template.__init__(self)
            self.data.op = 2
            try:
                self.data.d = {
                    'token': 'QQBot %s' % (getTokenNow(bot_info)),
                    'intents': tmp_intents,
                    'shard': [0, 1],
                    'properties': {
                        'os': OlivOS.infoAPI.OlivOS_Header_UA
                    }
                }
            except Exception:
                self.active = False

    class sendResume(payload_template):
        # 恢复登录态:重连后凭 session_id + 已收到的最新 seq 续传断线期间的事件。
        def __init__(self, bot_info: bot_info_T, session_id, last_s):
            payload_template.__init__(self)
            self.data.op = 6
            try:
                self.data.d = {
                    'token': 'QQBot %s' % (getTokenNow(bot_info)),
                    'session_id': session_id,
                    'seq': last_s
                }
            except Exception:
                self.active = False

    class sendHeartbeat(payload_template):
        def __init__(self, last_s=None):
            payload_template.__init__(self)
            self.data.op = 1
            self.data.d = last_s

        def dump(self):
            res_obj = {}
            for data_this in self.data.__dict__:
                if self.data.__dict__[data_this] is not None or data_this == 'd':
                    res_obj[data_this] = self.data.__dict__[data_this]
            res = json.dumps(obj=res_obj)
            return res

    class sendWebhookAck(payload_template):
        def __init__(self):
            payload_template.__init__(self)
            self.data.op = 12


'''
对于POST接口的实现
'''


def _qq_rate_retry_after(history, now, window, limit):
    # 不修改计数；多级限额必须全部通过后才能记账。
    if len(history) < limit:
        return 0.0
    return max(0.0, window - (now - history[-limit]))


class ProactiveRateLimiter:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._scopes = {}

    def reserve(self, app_id, scene, recipient):
        """原子检查 Bot 和接收方额度；超额立即返回限制维度和剩余秒数。"""
        scope = (str(app_id), scene)
        window, limit, label = _policy.QQ_ACTIVE_BOT_RATES[scene]
        day_window = _policy.QQ_ACTIVE_RECIPIENT_RATES[-1][0]
        with self._lock:
            now = self._clock()
            state = self._scopes.get(scope)
            if state is None:
                state = self._scopes[scope] = (deque(), OrderedDict())
            bot, recipients = state
            while bot and now - bot[0] >= window:
                bot.popleft()
            remaining = _qq_rate_retry_after(bot, now, window, limit)
            if remaining:
                return label, remaining

            # 按最后发信时间回收过期接收方，不遍历仍在窗口内的记录。
            while recipients:
                oldest = next(iter(recipients.values()))
                if now - oldest[-1] < day_window:
                    break
                recipients.popitem(last=False)
            history = recipients.get(recipient)
            if history is None:
                history = recipients[recipient] = deque()
            else:
                while history and now - history[0] >= day_window:
                    history.popleft()
                for window, limit, label in _policy.QQ_ACTIVE_RECIPIENT_RATES:
                    remaining = _qq_rate_retry_after(history, now, window, limit)
                    if remaining:
                        return label, remaining
                recipients.move_to_end(recipient)
            bot.append(now)
            history.append(now)
            return None


_qq_proactive_rate = ProactiveRateLimiter()


def _reserve_qq_proactive_request(bot_info, route, metadata, payload):
    scene = _QQ_MESSAGE_ROUTES.get(route)
    if scene is not None:
        if (payload.get('msg_id') or payload.get('event_id') or payload.get('is_wakeup') is True
                or payload.get('msg_type') == 6):
            return None
        chat_type, target_key = scene
    else:
        chat_type = _QQ_MEDIA_ROUTES.get(route)
        if chat_type is None or payload.get('srv_send_msg') is not True:
            return None
        target_key = 'openid'
    return _qq_proactive_rate.reserve(bot_info.id, chat_type, str(metadata[target_key]))


class api_templet(object):
    def __init__(self):
        self.bot_info = None
        self.data = None
        self.metadata = None
        self.query = None  # dict:GET 类接口的 query 参数,None 值自动剔除
        self.host = None
        self.port = 443
        self.route = None
        self.res = None
        self.res_code = None

    def _get_query_string(self):
        if type(self.query) is not dict:
            return ''
        tmp_query_dict = {
            key: value
            for key, value in self.query.items()
            if value is not None
        }
        if len(tmp_query_dict) == 0:
            return ''
        return '?' + parse.urlencode(tmp_query_dict)

    def __switch_host(self):
        if self.bot_info.model in ['sandbox', 'sandbox_intents']:
            if self.host == sdkAPIHost['default']:
                self.host = sdkAPIHost['sandbox']

    def do_api_plant(self, req_type='POST'):
        self.res = None
        self.res_code = None
        try:
            self.__switch_host()
            tmp_payload_dict = {}
            tmp_sdkAPIRouteTemp = sdkAPIRouteTemp.copy()
            if self.metadata is not None:
                tmp_sdkAPIRouteTemp.update(self.metadata.__dict__)
            if self.data is not None:
                for data_this in self.data.__dict__:
                    if self.data.__dict__[data_this] is not None:
                        tmp_payload_dict[data_this] = self.data.__dict__[data_this]

            payload = json.dumps(obj=tmp_payload_dict)
            send_url_temp = self.host + ':' + str(self.port) + self.route
            send_url = send_url_temp.format(**tmp_sdkAPIRouteTemp)
            headers = {
                'Content-Type': 'application/json',
                'User-Agent': OlivOS.infoAPI.OlivOS_Header_UA
            }

            msg_res = None
            if req_type == 'POST':
                msg_res = req.request(
                    "POST", send_url, headers=headers, data=payload,
                    timeout=OlivOS.webTool.OlivOS_http_timeout
                )
            elif req_type == 'GET':
                msg_res = req.request(
                    "GET", send_url, headers=headers,
                    timeout=OlivOS.webTool.OlivOS_http_timeout
                )

            self.res = msg_res.text
            self.res_code = msg_res.status_code
            return msg_res.text
        except Exception:
            return None

    def do_api(self, req_type='POST'):
        self.res = None
        self.res_code = None
        self._qq_proactive_blocked = None
        try:
            self.__switch_host()
            tmp_payload_dict = {}
            tmp_sdkAPIRouteTemp = sdkAPIRouteTemp.copy()
            if self.metadata is not None:
                tmp_sdkAPIRouteTemp.update(self.metadata.__dict__)
            if self.data is not None:
                for data_this in self.data.__dict__:
                    if self.data.__dict__[data_this] is not None:
                        tmp_payload_dict[data_this] = self.data.__dict__[data_this]

            payload = json.dumps(obj=tmp_payload_dict)
            # print(payload)
            send_url_temp = self.host + ':' + str(self.port) + self.route
            send_url = send_url_temp.format(**tmp_sdkAPIRouteTemp) + self._get_query_string()
            headers = {
                'Content-Type': 'application/json',
                'User-Agent': OlivOS.infoAPI.OlivOS_Header_UA,
                'Authorization': 'QQBot %s' % (getTokenNow(self.bot_info)),
                'X-Union-Appid': str(self.bot_info.id)
            }

            msg_res = None
            if req_type == 'POST':
                timeout = OlivOS.webTool.OlivOS_http_timeout
                deadline = getattr(self, '_qq_send_deadline', None)
                if deadline is not None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return None
                    connect, read = timeout if isinstance(timeout, tuple) else (timeout, timeout)
                    timeout = req.adapters.TimeoutSauce(connect=connect, read=read, total=remaining)
                self._qq_proactive_blocked = _reserve_qq_proactive_request(
                    self.bot_info, self.route, tmp_sdkAPIRouteTemp, tmp_payload_dict
                )
                if self._qq_proactive_blocked is not None:
                    return None
                msg_res = req.request("POST", send_url, headers=headers, data=payload, timeout=timeout)
            elif req_type == 'GET':
                msg_res = req.request(
                    "GET", send_url, headers=headers,
                    timeout=OlivOS.webTool.OlivOS_http_timeout
                )
            elif req_type == 'DELETE':
                # 部分 DELETE 接口(如删除频道成员)带请求体,无 data 时不发 body。
                if self.data is not None:
                    msg_res = req.request(
                        "DELETE", send_url, headers=headers, data=payload,
                        timeout=OlivOS.webTool.OlivOS_http_timeout
                    )
                else:
                    msg_res = req.request(
                        "DELETE", send_url, headers=headers,
                        timeout=OlivOS.webTool.OlivOS_http_timeout
                    )
            elif req_type in ['PUT', 'PATCH']:
                if self.data is not None:
                    msg_res = req.request(
                        req_type, send_url, headers=headers, data=payload,
                        timeout=OlivOS.webTool.OlivOS_http_timeout
                    )
                else:
                    msg_res = req.request(
                        req_type, send_url, headers=headers,
                        timeout=OlivOS.webTool.OlivOS_http_timeout
                    )

            self.res = msg_res.text
            self.res_code = msg_res.status_code
            # print(self.res)
            return msg_res.text
        except Exception:
            traceback.print_exc()
            return None


def _send_channel_multipart(bot_info, metadata, data, host, port, route, req_type='POST'):
    try:
        if bot_info.model in ['sandbox', 'sandbox_intents']:
            if host == sdkAPIHost['default']:
                host = sdkAPIHost['sandbox']
        tmp_payload_dict = {}
        tmp_sdkAPIRouteTemp = sdkAPIRouteTemp.copy()
        if metadata is not None:
            tmp_sdkAPIRouteTemp.update(metadata.__dict__)
        if data is not None:
            for data_this in data.__dict__:
                if data_this != 'file_image' and data.__dict__[data_this] is not None:
                    data_value = data.__dict__[data_this]
                    if type(data_value) in [dict, list]:
                        data_value = json.dumps(obj=data_value)
                    elif type(data_value) is bool:
                        data_value = str(data_value).lower()
                    else:
                        data_value = str(data_value)
                    tmp_payload_dict[data_this] = data_value
        tmp_payload_dict['file_image'] = data.file_image
        payload = MultipartEncoder(fields=tmp_payload_dict)
        send_url_temp = host + ':' + str(port) + route
        send_url = send_url_temp.format(**tmp_sdkAPIRouteTemp)
        headers = {
            'Content-Type': payload.content_type,
            'User-Agent': OlivOS.infoAPI.OlivOS_Header_UA,
            'Authorization': 'QQBot %s' % (getTokenNow(bot_info)),
            'X-Union-Appid': str(bot_info.id)
        }
        msg_res = None
        if req_type == 'POST':
            msg_res = req.request(
                "POST", send_url, headers=headers, data=payload,
                timeout=OlivOS.webTool.OlivOS_http_timeout_transfer
            )
        return msg_res
    except Exception:
        traceback.print_exc()
        return None


def getTokenNow(bot_info: bot_info_T):
    access_token = None
    plugin_event_bot_hash = OlivOS.API.getBotHash(
        bot_id=bot_info.id,
        platform_sdk='qqGuildv2_link',
        platform_platform='qqGuild',
        platform_model='default'
    )
    client_secret = bot_info.access_token
    # 同一个 AppID 重新扫码会更换密钥；旧凭据的令牌不能参与命中或失败回退。
    credential_tag = hashlib.sha256(str(client_secret).encode('utf-8')).digest() if client_secret is not None else None
    cached_tag, cached_token, cached_expiry = sdkTokenInfo.get(plugin_event_bot_hash, (None, None, -1))
    if cached_tag != credential_tag:
        cached_token = None
    tmpTime = int(datetime.now(timezone.utc).timestamp())
    if (
        cached_token is not None
        and cached_expiry > tmpTime + _policy.sdkTokenRefreshAhead
    ):
        # 距过期还早,直接用缓存 token
        access_token = cached_token
    else:
        # 文档建议在过期前 60s 内换取新 token,旧 token 在此期间仍然有效
        tmp_new_token = None
        tmp_new_expire_at = -1
        try:
            msg_this = API.getAppAccessToken(bot_info)
            msg_this.data.clientSecret = client_secret
            msg_this.data.appId = str(bot_info.id)
            msg_this.do_api_plant()
            if msg_this.res is not None:
                raw_obj = init_api_json(msg_this.res)
                if (
                    type(raw_obj) is dict
                    and raw_obj.get('access_token', None) is not None
                ):
                    tmp_new_token = raw_obj['access_token']
                    tmp_new_expire_at = tmpTime + int(raw_obj.get('expires_in', _policy.TOKEN_DEFAULT_TTL))
        except Exception:
            tmp_new_token = None
        if tmp_new_token is not None:
            sdkTokenInfo[plugin_event_bot_hash] = (credential_tag, tmp_new_token, tmp_new_expire_at)
            access_token = tmp_new_token
            try:
                tmp_Proc = None
                if OlivOS.bootAPI.gLoggerProc is not None:
                    tmp_Proc = OlivOS.bootAPI.gLoggerProc
                if OlivOS.pluginAPI.gProc is not None:
                    tmp_Proc = OlivOS.pluginAPI.gProc
                log_func = getattr(tmp_Proc, 'log', None)
                if callable(log_func):
                    log_func(
                        2,
                        OlivOS.L10NAPI.t(
                            'OlivOS qqGuildv2SDK bot [{0}] refresh TOKEN',
                            plugin_event_bot_hash,
                            prefix=modelName)
                    )
            except Exception:
                traceback.print_exc()
        elif (
            cached_token is not None
            and cached_expiry > tmpTime
        ):
            # 同一凭据刷新失败但令牌尚未过期时，保留原有回退行为。
            access_token = cached_token
    return access_token


class event(object):
    def __init__(self, payload_obj=None, bot_info=None):
        self.payload = payload_obj
        self.platform = {'sdk': 'qqGuildv2_link', 'platform': 'qqGuild', 'model': 'default'}
        self.active = False
        if self.payload is not None:
            self.active = True
        self.base_info = {}
        if self.active:
            self.base_info['time'] = int(time.time())
            self.base_info['self_id'] = bot_info.id
            self.base_info['token'] = bot_info.post_info.access_token
            self.base_info['post_type'] = None


# QQ 消息会把表情编码成正文前缀,正文不应把该平台标记原样暴露给插件。
qqFaceTagPattern = re.compile(
    r'<faceType\s*=\s*(?P<face_type>[^,>]+)'
    r'(?P<extra>(?:,[^>]*)?)\s*/?>'
)
qqFaceAttributePattern = re.compile(
    r'(?:^|,)\s*(?P<key>[A-Za-z_][\w-]*)\s*=\s*'
    r'(?P<value>"[^"]*"|\'[^\']*\'|[^,>]*)'
)


def _unquote_qq_face_value(value):
    value = str(value).strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ['"', "'"]:
        return value[1:-1]
    return value


def _strip_qq_face_tags(content):
    """移除 QQ 原始表情标签,同时返回可供 extend 使用的结构化信息。"""
    if content is None:
        return None, []
    if not isinstance(content, str):
        return '', []
    face_data = []

    def replace_face_tag(match):
        face_item = {
            'face_type': _unquote_qq_face_value(match.group('face_type')),
            'raw': match.group(0)
        }
        for attribute_match in qqFaceAttributePattern.finditer(match.group('extra')):
            key = attribute_match.group('key')
            if key == 'faceId':
                key = 'face_id'
            face_item[key] = _unquote_qq_face_value(
                attribute_match.group('value')
            )
        face_data.append(face_item)
        return ''

    return qqFaceTagPattern.sub(replace_face_tag, content), face_data


def _get_qq_message_content(event_data):
    """统一取得清理后的消息正文及 QQ 表情扩展数据。"""
    if not isinstance(event_data, dict):
        return None, []
    return _strip_qq_face_tags(event_data.get('content', None))


def _get_qq_mface_data(face_item):
    if not isinstance(face_item, dict):
        return None
    mface_data = {}
    for key in ['face_type', 'face_id', 'ext']:
        if face_item.get(key, None) is not None:
            mface_data[key] = str(face_item[key])
    return mface_data if len(mface_data) > 0 else None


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
        mface_data = _get_qq_mface_data(face_item)
        if mface_data is not None:
            fallback_data.append({'type': 'mface', 'data': mface_data})
    return fallback_data


# 将 QQ 事件中的附件地址规范化为 OlivOS 可直接使用的 URL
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
def _get_message_attachments(attachments):
    message_list = []
    if type(attachments) is not list:
        return message_list
    for attachment_this in attachments:
        if type(attachment_this) is not dict:
            continue
        attachment_url = _get_attachment_url(attachment_this)
        if attachment_url is None:
            continue
        content_type = str(attachment_this.get('content_type', '')).lower()
        if content_type.startswith('image'):
            message_list.append(
                OlivOS.messageAPI.PARA.image(file=attachment_url, url=attachment_url)
            )
        elif content_type.startswith('video'):
            message_list.append(
                OlivOS.messageAPI.PARA.video(file=attachment_url, url=attachment_url)
            )
        elif content_type == 'voice' or content_type.startswith('audio'):
            message_list.append(
                OlivOS.messageAPI.PARA.record(file=attachment_url, url=attachment_url)
            )
        else:
            message_list.append(
                OlivOS.messageAPI.PARA.file(
                    file=attachment_url,
                    url=attachment_url,
                    name=attachment_this.get('filename', None),
                    size=attachment_this.get('size', None)
                )
            )
    return message_list


def _append_qq_message_attachments(
    message_obj,
    attachments,
    face_data=None,
    skip=False
):
    if skip:
        return
    attachment_data = _get_message_attachments(attachments)
    attachment_image_count = sum(
        isinstance(attachment, OlivOS.messageAPI.PARA.image)
        for attachment in attachment_data
    )
    existing_image_count = sum(
        isinstance(segment, OlivOS.messageAPI.PARA.image)
        for segment in message_obj.data
    )
    image_count = max(attachment_image_count, existing_image_count)
    fallback_data = _get_qq_face_fallback_data(face_data, image_count)
    face_segments = [
        OlivOS.messageAPI.PARA.face(**segment['data'])
        if segment['type'] == 'face' else OlivOS.messageAPI.PARA.mface(**segment['data'])
        for segment in fallback_data
    ]
    message_data = attachment_data + face_segments
    if len(message_data) == 0:
        return
    message_obj.data.extend(message_data)
    if isinstance(message_obj.data_raw, list):
        message_obj.data_raw.extend(copy.deepcopy(message_data))


def _get_qq_message_type(event_data):
    if not isinstance(event_data, dict):
        return 0
    try:
        return int(event_data.get('message_type', 0))
    except (TypeError, ValueError):
        return 0


def _get_qq_attachment_message_segment(attachment):
    if not isinstance(attachment, dict):
        return None
    attachment_url = _get_attachment_url(attachment)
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
            segment_data[key] = copy.deepcopy(attachment[key])
    if 'filename' in segment_data:
        segment_data['name'] = segment_data['filename']
    return {
        'type': segment_type,
        'data': segment_data
    }


def _get_qq_forward_element_content(element):
    if not isinstance(element, dict):
        return []
    content = []
    content_text = element.get('content', None)
    face_data = []
    if isinstance(content_text, str) and content_text not in ['', ' ']:
        content_text, face_data = _strip_qq_face_tags(content_text)
        if content_text not in ['', ' ']:
            content.append({
                'type': 'text',
                'data': {'text': content_text}
            })
    if isinstance(element.get('ark_data', None), dict):
        ark_para = _get_qq_structured_message_para(element)
        if ark_para is not None:
            content.append({'type': ark_para.type, 'data': copy.deepcopy(ark_para.data)})
    for attachment in element.get('attachments', []):
        segment = _get_qq_attachment_message_segment(attachment)
        if segment is not None:
            content.append(segment)
    image_count = sum(
        segment.get('type', None) == 'image'
        for segment in content
        if isinstance(segment, dict)
    )
    content.extend(_get_qq_face_fallback_data(face_data, image_count))
    nested_elements = element.get('msg_elements', None)
    if isinstance(nested_elements, list):
        for nested_element in nested_elements:
            content.extend(_get_qq_forward_element_content(nested_element))
    if not content and isinstance(content_text, str) and content_text != '':
        content.append({
            'type': 'text',
            'data': {'text': content_text}
        })
    return content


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
            _get_qq_forward_element_content(element)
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


def _get_qq_forward_nodes_from_elements(elements):
    nodes = []
    if not isinstance(elements, list):
        return nodes
    for element in elements:
        if not isinstance(element, dict):
            continue
        nested_elements = element.get('msg_elements', None)
        message_type = _get_qq_message_type(element)
        if message_type in [101, 102] and isinstance(nested_elements, list):
            nested_nodes = _get_qq_forward_nodes_from_elements(nested_elements)
            if nested_nodes:
                nodes.extend(nested_nodes)
                continue
        nodes.append(_get_qq_forward_node(element))
    return nodes


def _split_qq_forward_text_blocks(content, marker_pattern):
    matches = list(re.finditer(marker_pattern, content, flags=re.M))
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


def _get_qq_forward_text_field(block, field_name):
    field_match = re.search(
        r'(?m)^[ \t]*\[%s\][ \t]*(.*)$' % re.escape(field_name),
        block
    )
    if field_match is None:
        return None
    value_lines = [field_match.group(1)]
    remainder = block[field_match.end():]
    for line in remainder.splitlines():
        if re.match(
            r'^[ \t]*\[(?:消息内容|发送者|消息类型|关联消息|附件\d+)\]',
            line
        ):
            break
        if re.match(r'^[ \t]*(?:===|---)\s*', line):
            break
        value_lines.append(line.strip())
    value = '\n'.join(value_lines).strip()
    return value if value != '' else None


def _get_qq_forward_text_attachment(attachment_text):
    url_match = re.search(r'URL:\s*(\S+)', attachment_text)
    if url_match is None:
        return None
    type_match = re.search(r'类型:\s*([^\s]+)', attachment_text)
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
    filename_match = re.search(
        r'文件名:\s*(.*?)(?=\s+(?:尺寸|大小|URL):|$)',
        attachment_text
    )
    if filename_match is not None:
        attachment['filename'] = filename_match.group(1).strip()
    size_match = re.search(r'大小:\s*([^\s]+)', attachment_text)
    if size_match is not None:
        attachment['size'] = size_match.group(1)
    dimension_match = re.search(r'尺寸:\s*(\d+)\s*[xX×]\s*(\d+)', attachment_text)
    if dimension_match is not None:
        attachment['width'] = int(dimension_match.group(1))
        attachment['height'] = int(dimension_match.group(2))
    return _get_qq_attachment_message_segment(attachment)


def _get_qq_forward_text_node(block, attachment_state):
    sender_name = _get_qq_forward_text_field(block, '发送者')
    message_text = _get_qq_forward_text_field(block, '消息内容')
    content_segments = []
    face_data = []
    if message_text is not None:
        message_text, face_data = _strip_qq_face_tags(message_text)
        if message_text != '':
            content_segments.append({
                'type': 'text',
                'data': {'text': message_text}
            })
    attachment_matches = list(re.finditer(
        r'(?m)^[ \t]*\[附件\d+\][ \t]*(.*)$',
        block
    ))
    for attachment_match in attachment_matches:
        segment = _get_qq_forward_text_attachment(attachment_match.group(1))
        if segment is None and attachment_state['index'] < len(attachment_state['items']):
            segment = _get_qq_attachment_message_segment(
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
    content_segments.extend(_get_qq_face_fallback_data(face_data, image_count))
    if not content_segments and block != '':
        content_segments.append({
            'type': 'text',
            'data': {'text': block}
        })
    return _get_qq_forward_node({
        'author': {'username': sender_name} if sender_name else {}
    }, content=content_segments)


def _get_qq_forward_text_block_nodes(block, attachment_state):
    related_blocks = _split_qq_forward_text_blocks(
        block,
        r'^(?P<indent>[ \t]*)---\s*第\s*\d+\s*条\s*---\s*$'
    )
    if related_blocks:
        nodes = []
        for related_block in related_blocks:
            nodes.extend(_get_qq_forward_text_block_nodes(
                related_block,
                attachment_state
            ))
        if nodes:
            return nodes
    return [_get_qq_forward_text_node(block, attachment_state)]


def _get_qq_forward_text_nodes(content, attachments=None):
    if not isinstance(content, str):
        return []
    normalized_content = content.replace('\\r\\n', '\n')
    normalized_content = normalized_content.replace('\\n', '\n').replace('\r', '\n')
    message_blocks = _split_qq_forward_text_blocks(
        normalized_content,
        r'^(?P<indent>[ \t]*)===\s*消息\s+\d+\s*===\s*$'
    )
    if not message_blocks:
        message_blocks = [normalized_content]
        if not re.search(
            r'(?m)^\s*\[(?:消息内容|发送者|附件\d+)\]',
            normalized_content
        ) and not re.search(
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
        nodes.extend(_get_qq_forward_text_block_nodes(
            message_block,
            attachment_state
        ))
    if len(nodes) == 1 and attachment_state['index'] == 0:
        for attachment in attachment_state['items']:
            segment = _get_qq_attachment_message_segment(attachment)
            if segment is not None:
                nodes[0]['data']['content'].append(segment)
    return nodes


def _get_qq_forward_messages(event_data):
    if not isinstance(event_data, dict):
        return []
    elements = event_data.get('msg_elements', None)
    element_contents = []
    if isinstance(elements, list):
        for element in elements:
            if isinstance(element, dict) and isinstance(element.get('content', None), str):
                element_contents.append(element['content'])
        text_nodes = _get_qq_forward_text_nodes(
            '\n'.join(element_contents),
            event_data.get('attachments', None)
        )
        if text_nodes:
            return text_nodes
        element_nodes = _get_qq_forward_nodes_from_elements(elements)
        if element_nodes:
            return element_nodes
    text_nodes = _get_qq_forward_text_nodes(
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
    return [_get_qq_forward_node(fallback_element)]


def _get_qq_message_para(event_data, bot_hash=None):
    if _get_qq_message_type(event_data) == 102:
        forward_id = event_data.get('id', None) if isinstance(event_data, dict) else None
        if forward_id is not None and str(forward_id) != '':
            forward_id = str(forward_id)
            if bot_hash is not None:
                _register_qq_forward_message(
                    bot_hash,
                    forward_id,
                    _get_qq_forward_messages(event_data)
                )
            return OlivOS.messageAPI.PARA.forward(id=forward_id)
    return _get_qq_structured_message_para(event_data)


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
            structured_data = {'embeds': copy.deepcopy(embeds)}
    if not isinstance(structured_data, dict):
        return None
    # 2026-09-16: ARKData.ark_type 新增 picture。附件优先，preview 仅作图片回退；
    # 原始卡片仍由 qq_ark_data / qq_msg_elements 保留，其他卡片继续使用 JSON 消息段。
    if structured_data.get('ark_type', None) == 'picture':
        if any(
            isinstance(attachment, OlivOS.messageAPI.PARA.image)
            for attachment in _get_message_attachments(event_data.get('attachments', None))
        ):
            return None
        fields = structured_data.get('fields', None)
        preview = fields.get('preview', None) if isinstance(fields, dict) else None
        if isinstance(preview, str):
            preview = preview.strip()
            if preview.startswith('//'):
                preview = 'https:' + preview
            try:
                preview_url = parse.urlparse(preview)
                if preview_url.scheme in ['http', 'https'] and preview_url.netloc:
                    return OlivOS.messageAPI.PARA.image(file=preview, url=preview)
            except ValueError:
                pass
    try:
        structured_json = json.dumps(
            structured_data,
            ensure_ascii=False,
            separators=(',', ':')
        )
    except (TypeError, ValueError):
        return None
    return OlivOS.messageAPI.PARA.json(data=structured_json)


def _get_qq_author_name(author):
    if not isinstance(author, dict):
        return '用户'
    username = author.get('username', None)
    if isinstance(username, str) and username.strip() != '':
        return username
    return '用户'


def _get_qq_sender_role(author):
    if not isinstance(author, dict):
        return 'member'
    member_role = author.get('member_role', None)
    if member_role in {'member', 'admin', 'owner'}:
        return member_role
    return 'member'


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


def _register_qq_user_info(
    bot_hash,
    user_obj,
    role=None,
    chat_type=None,
    chat_id=None,
    source=None
):
    # 登记/合并用户信息:author、mentions 条目、频道 user 对象均可直接传入。
    # 同一用户的各类 OpenID/统一账号各建一条索引,指向同一记录。
    global sdkUserInfoLastCleanup
    if not isinstance(user_obj, dict):
        return None
    id_keys = [
        'member_openid', 'user_openid', 'union_openid',
        'union_user_account', 'id'
    ]
    user_ids = []
    for id_key in id_keys:
        user_id = user_obj.get(id_key, None)
        if user_id is not None and str(user_id) != '' and str(user_id) not in user_ids:
            user_ids.append(str(user_id))
    if len(user_ids) == 0:
        return None
    username = user_obj.get('username', None)
    if (
        not isinstance(username, str)
        or username.strip() == ''
        or username in ['用户', 'Nobody']
    ):
        # 平台缺省昵称/框架占位名不入缓存,避免覆盖真实昵称。
        username = None
    now_monotonic = time.monotonic()
    with sdkUserInfoLock:
        if now_monotonic - sdkUserInfoLastCleanup >= _policy.USER_INFO_CACHE_SWEEP_INTERVAL:
            expired_keys = [
                key for key, data in sdkUserInfo.items()
                if now_monotonic - data['time_monotonic'] >= _policy.sdkUserInfoTTL
            ]
            for key in expired_keys:
                sdkUserInfo.pop(key, None)
            sdkUserInfoLastCleanup = now_monotonic
        record = None
        for user_id in user_ids:
            record = sdkUserInfo.get((str(bot_hash), user_id), None)
            if record is not None:
                break
        if record is None:
            record = {
                'id': user_ids[0],
                'name': None,
                'member_openid': None,
                'user_openid': None,
                'union_openid': None,
                'union_user_account': None,
                'bot': None,
                'role': None,
                'chat_type': None,
                'chat_id': None,
                'time': 0,
                'time_monotonic': 0.0
            }
        for id_key in ['member_openid', 'user_openid', 'union_openid']:
            id_value = user_obj.get(id_key, None)
            if id_value is not None and str(id_value) != '':
                record[id_key] = str(id_value)
        union_user_account = user_obj.get('union_user_account', None)
        if union_user_account is not None and str(union_user_account) != '':
            record['union_user_account'] = str(union_user_account)
        if isinstance(user_obj.get('bot', None), bool):
            record['bot'] = user_obj['bot']
        if username is not None:
            record['name'] = username
        allow_flag = user_obj.get('allow_proactive_msg', None)
        if isinstance(allow_flag, bool):
            record['allow_proactive_msg'] = allow_flag
        if role is not None:
            record['role'] = str(role)
        if chat_type is not None:
            record['chat_type'] = str(chat_type)
        if chat_id is not None and str(chat_id) != '':
            record['chat_id'] = str(chat_id)
        record['time'] = int(time.time())
        record['time_monotonic'] = now_monotonic
        # 容量上限:一次性淘汰最旧的一批,避免每条消息都全量扫描。
        if len(sdkUserInfo) >= _policy.sdkUserInfoMaxSize:
            oldest_keys = sorted(
                sdkUserInfo,
                key=lambda key: sdkUserInfo[key]['time_monotonic']
            )[:max(_policy.USER_INFO_CACHE_EVICT_MIN, len(sdkUserInfo) - _policy.sdkUserInfoMaxSize + len(user_ids))]
            for key in oldest_keys:
                sdkUserInfo.pop(key, None)
        for user_id in user_ids:
            sdkUserInfo[(str(bot_hash), user_id)] = record
    # Tier 0(0 QPM):群消息事件的 author/mentions 自带昵称与角色,顺手写入
    # 群成员持久化缓存,这是零成本的补全来源。
    if chat_type == 'qq_group':
        member_openid = user_obj.get('member_openid', None)
        if member_openid is None:
            member_openid = user_obj.get('id', None)
        member_role = role
        if member_role is None:
            member_role = user_obj.get('member_role', None)
        member_nickname = user_obj.get('member_nickname', None)
        _qq_group_member_cache_record(
            bot_hash,
            chat_id,
            member_openid,
            username=username,
            member_role=member_role,
            bot=user_obj.get('bot', None),
            joined_at=user_obj.get('joined_at', None),
            union_openid=user_obj.get('union_openid', None),
            member_nickname=member_nickname,
            source=source
        )
    return record


def _register_qq_user_info_from_mentions(
    bot_hash,
    mentions,
    chat_type=None,
    chat_id=None,
    exclude_ids=None
):
    if not isinstance(mentions, list):
        return
    exclude_set = (
        {str(item) for item in exclude_ids if item is not None}
        if exclude_ids else set()
    )
    id_keys = (
        'member_openid', 'user_openid', 'union_openid',
        'union_user_account', 'id'
    )
    for mention in mentions:
        if exclude_set and isinstance(mention, dict):
            mention_ids = {
                str(mention[id_key])
                for id_key in id_keys
                if mention.get(id_key, None) is not None and str(mention[id_key]) != ''
            }
            if mention_ids & exclude_set:
                continue
        _register_qq_user_info(
            bot_hash,
            mention,
            chat_type=chat_type,
            chat_id=chat_id
        )


def _get_qq_user_info(bot_hash, user_id):
    if user_id is None or str(user_id) == '':
        return None
    with sdkUserInfoLock:
        record = sdkUserInfo.get((str(bot_hash), str(user_id)), None)
        if record is None:
            return None
        if time.monotonic() - record['time_monotonic'] >= _policy.sdkUserInfoTTL:
            sdkUserInfo.pop((str(bot_hash), str(user_id)), None)
            return None
        return copy.deepcopy(record)


def _get_qq_user_name_from_cache(bot_hash, user_id):
    record = _get_qq_user_info(bot_hash, user_id)
    if record is None:
        return None
    return record.get('name', None)


def _get_qq_author_name_cached(bot_hash, author, fallback_user_id=None):
    # 本条消息带昵称就用本条的;缺省时回退到该用户历史消息留下的缓存昵称。
    author_name = _get_qq_author_name(author)
    if author_name != '用户':
        return author_name
    lookup_ids = []
    if isinstance(author, dict):
        for id_key in [
            'member_openid', 'user_openid', 'union_openid',
            'union_user_account', 'id'
        ]:
            id_value = author.get(id_key, None)
            if id_value is not None and str(id_value) != '':
                lookup_ids.append(str(id_value))
    if fallback_user_id is not None and str(fallback_user_id) != '':
        lookup_ids.append(str(fallback_user_id))
    for lookup_id in lookup_ids:
        cached_name = _get_qq_user_name_from_cache(bot_hash, lookup_id)
        if cached_name is not None:
            return cached_name
    return '用户'


# ============ QQ 群成员持久化缓存 ============
def _qq_group_member_cache_record(
    bot_hash,
    group_openid,
    member_openid,
    username=None,
    member_role=None,
    bot=None,
    joined_at=None,
    union_openid=None,
    member_nickname=None,
    flag_full_sync=False,
    source=None
):
    if group_openid is None or str(group_openid) == '':
        return
    if member_openid is None or str(member_openid) == '':
        return
    if member_role not in ['member', 'admin', 'owner']:
        member_role = None
    if isinstance(username, str) and username.strip() in ['', '用户', 'Nobody']:
        username = None
    if not _qq_nickname_usable(member_nickname):
        member_nickname = None
    else:
        member_nickname = member_nickname.strip()
    actual_source = source if source is not None else ('sync' if flag_full_sync else 'event')
    qqStore.touch_group(str(bot_hash), str(group_openid))
    _clear_qq_group_suspect_state(bot_hash, group_openid)
    qqStore.upsert_member(
        str(bot_hash), str(group_openid), str(member_openid),
        username=username, member_role=member_role, bot=bot,
        joined_at=joined_at, union_openid=union_openid,
        member_nickname=member_nickname,
        source=actual_source
    )


def _qq_group_member_cache_record_members(bot_hash, group_openid, member_list):
    if not isinstance(member_list, list):
        return
    for member_data in member_list:
        if not isinstance(member_data, dict):
            continue
        _qq_group_member_cache_record(
            bot_hash,
            group_openid,
            member_data.get('member_openid', None),
            username=member_data.get('username', None),
            member_role=member_data.get('member_role', None),
            bot=member_data.get('bot', None),
            joined_at=member_data.get('joined_at', None),
            union_openid=member_data.get('union_openid', None),
            flag_full_sync=True
        )


def _qq_group_member_cache_remove_member(bot_hash, group_openid, member_openid):
    if group_openid is None or member_openid is None:
        return
    qqStore.touch_group(str(bot_hash), str(group_openid))
    _clear_qq_group_suspect_state(bot_hash, group_openid)
    qqStore.remove_member(str(bot_hash), str(group_openid), str(member_openid))


def _qq_group_member_cache_clear_group(bot_hash, group_openid):
    if group_openid is None or str(group_openid) == '':
        return
    bot_hash_str = str(bot_hash)
    gid = str(group_openid)
    qqStore.remove_group(bot_hash_str, gid)
    _clear_qq_group_suspect_state(bot_hash_str, gid)
    _clear_qq_group_backoff_for_group(bot_hash_str, gid)
    _clear_qq_group_warm_for_group(bot_hash_str, gid)
    with sdkQQGroupCalibrationLock:
        groups_map = sdkQQGroupCalibrationGroups.get(bot_hash_str, None)
        if isinstance(groups_map, dict):
            groups_map.pop(gid, None)
            if not groups_map:
                sdkQQGroupCalibrationGroups.pop(bot_hash_str, None)


def _get_qq_group_member_cache_members(bot_hash, group_openid):
    if group_openid is None or str(group_openid) == '':
        return {}
    return qqStore.get_members(str(bot_hash), str(group_openid))


def _build_qq_group_member_list_result(bot_hash, group_openid, members=None):
    """把本地群成员缓存组装为与统一层 get_group_member_list 一致的返回结构。"""
    res_data = OlivOS.contentAPI.api_result_data_template.get_group_member_list()
    bot_hash = str(bot_hash)
    group_openid = None if group_openid is None else str(group_openid)
    if members is None:
        members = _get_qq_group_member_cache_members(bot_hash, group_openid)
    group_row = (
        qqStore.get_group(bot_hash, group_openid)
        if group_openid is not None and group_openid != ''
        else None
    )
    m_state = (group_row or {}).get('members_state', 'active')
    res_data['extra'] = {
        'source': 'cache',
        'members_state': m_state,
        'verified_at': (group_row or {}).get('verified_at', None),
        'complete': m_state == 'complete',
        'partial': m_state != 'complete',
        'api_denied': _check_qq_group_api_denied(bot_hash, 'group_member_list'),
        'stale_count': sum(1 for r in members.values() if r.get('stale')),
        'placeholder_count': sum(
            1 for r in members.values()
            if not r.get('username') and not r.get('member_nickname')
        )
    }
    if len(members) == 0:
        return res_data
    res_data['active'] = True
    for member_id in sorted(members.keys()):
        record = members[member_id]
        member = OlivOS.contentAPI.api_result_data_template.get_group_member_info_strip()
        member['id'] = str(member_id)
        member['user_id'] = str(member_id)
        member['group_id'] = group_openid
        # username=None 表示「待补全」,调用方可据此区分已知昵称与占位成员。
        member['name'] = record.get('username', None)
        member['card'] = record.get('member_nickname') or record.get('username')
        member['role'] = record.get('member_role', None)
        member['times']['join_time'] = _parse_qq_message_timestamp(
            record.get('joined_at', None),
            default=0
        )
        member['extra'] = {
            'cached': True,
            'bot': record.get('bot', None),
            'union_openid': record.get('union_openid', None),
            'updated_at': record.get('updated_at', 0),
            'stale': record.get('stale', False),
            'source': record.get('source', None)
        }
        res_data['data'].append(member)
    return res_data


# ============ 群管理接口滑动窗口限流与 11253 降级 ============
def _acquire_qq_group_api_rate(bot_hash, op_key, wait=False, wait_timeout=_policy.GROUP_API_WAIT_TIMEOUT):
    # 每个 bot 的每个接口独立滑动窗口;wait=True 时短暂阻塞等额(全量翻页场景),超时放弃。
    limit = _policy.qqGroupApiRateLimitMap.get(op_key, _policy.qqGroupApiRateDefault)
    window = _policy.qqGroupApiRateWindow
    rate_key = (str(bot_hash), str(op_key))
    deadline = time.monotonic() + wait_timeout
    while True:
        now = time.monotonic()
        with sdkQQGroupApiRateInfoLock:
            history = sdkQQGroupApiRateInfo.setdefault(rate_key, deque())
            while history and now - history[0] >= window:
                history.popleft()
            wait_time = _qq_rate_retry_after(history, now, window, limit)
            if not wait_time:
                history.append(now)
                return True
        if not wait or time.monotonic() + wait_time > deadline:
            return False
        time.sleep(min(max(wait_time, _policy.GROUP_API_WAIT_MIN_SLEEP), _policy.GROUP_API_WAIT_MAX_SLEEP))


def _mark_qq_group_api_denied(bot_hash, op_key):
    bot_hash = str(bot_hash)
    op_key = str(op_key)
    denied_key = (bot_hash, op_key)
    with sdkQQGroupApiRateInfoLock:
        if denied_key in sdkQQGroupApiDenied:
            return
        sdkQQGroupApiDenied.add(denied_key)
    if op_key == 'group_member_list':
        with sdkQQGroupCalibrationLock:
            sdkQQGroupCalibrationGroups.pop(bot_hash, None)
        _clear_qq_group_warm_for_bot(bot_hash)
    elif op_key == 'group_member_info':
        _clear_qq_group_tier1_for_bot(bot_hash)
    proc = getattr(OlivOS.pluginAPI, 'gProc', None)
    log_func = getattr(proc, 'log', None)
    if callable(log_func):
        log_func(
            3,
            OlivOS.L10NAPI.t('QQ group API %s returned 11253; bot %s stops requesting this API') % (op_key, bot_hash),
            [(modelName, 'default')]
        )


def _check_qq_group_api_denied(bot_hash, op_key):
    with sdkQQGroupApiRateInfoLock:
        return (str(bot_hash), str(op_key)) in sdkQQGroupApiDenied


def _set_qq_group_api_backoff(bot_hash, op_key, group_openid, duration, now=None):
    now_mono = time.monotonic() if now is None else now
    backoff_key = (str(bot_hash), str(op_key), str(group_openid))
    with sdkQQGroupApiRateInfoLock:
        sdkQQGroupApiBackoff[backoff_key] = now_mono + float(duration)
        if len(sdkQQGroupApiBackoff) > _policy.sdkQQGroupApiBackoffMaxSize:
            expired = [
                item_key for item_key, until in sdkQQGroupApiBackoff.items()
                if until <= now_mono
            ]
            for expired_key in expired:
                sdkQQGroupApiBackoff.pop(expired_key, None)


def _clear_qq_group_backoff_for_group(bot_hash, group_openid):
    if group_openid is None or str(group_openid) == '':
        return
    bot_hash_str = str(bot_hash)
    gid = str(group_openid)
    with sdkQQGroupApiRateInfoLock:
        to_remove = [
            item_key for item_key in sdkQQGroupApiBackoff
            if len(item_key) == 3 and item_key[0] == bot_hash_str and item_key[2] == gid
        ]
        for item_key in to_remove:
            sdkQQGroupApiBackoff.pop(item_key, None)


def _clear_qq_group_suspect_state(bot_hash, group_openid):
    if group_openid is None or str(group_openid) == '':
        return
    key = (str(bot_hash), str(group_openid))
    # 热路径无锁快查，命中时再进锁清理 suspect 内存计数并使旧代次复核作废。
    if (
        key not in sdkQQGroupSuspectState
        and key not in sdkQQGroupSuspectPending
        and key not in sdkQQGroupSuspectVerifying
    ):
        return
    cleared = False
    with sdkQQGroupSuspectLock:
        if sdkQQGroupSuspectState.pop(key, None) is not None:
            cleared = True
        if sdkQQGroupSuspectPending.pop(key, None) is not None:
            cleared = True
        if cleared or key in sdkQQGroupSuspectVerifying:
            sdkQQGroupSuspectGeneration[key] = sdkQQGroupSuspectGeneration.get(key, 0) + 1
            cleared = True
    if cleared:
        _clear_qq_group_backoff_for_group(key[0], key[1])


def _mark_qq_group_suspect(bot_hash, bot_info, group_openid, op_key=None):
    # 11255 不直接删群：先降级为 suspect 并设 24h 群级退避，后台延迟复核后再决定。
    if group_openid is None or str(group_openid) == '':
        return
    bot_hash = str(bot_hash)
    gid = str(group_openid)
    key = (bot_hash, gid)
    with sdkQQGroupSuspectLock:
        if key in sdkQQGroupSuspectVerifying:
            # 复核请求在途时触发 11255：由复核逻辑校验代次后再写状态与退避，避免污染已恢复群。
            return
    now = time.monotonic()
    if op_key is not None and str(op_key) != '':
        _set_qq_group_api_backoff(bot_hash, str(op_key), gid, _policy.GROUP_API_SUSPECT_BACKOFF, now=now)
    if not qqStore.mark_group_suspect(bot_hash, gid):
        # 群已从库中删除时只保留接口退避，避免复活已删群行。
        return
    with sdkQQGroupSuspectLock:
        if key in sdkQQGroupSuspectVerifying:
            return
        state = sdkQQGroupSuspectState.get(key, None)
        if state is None:
            sdkQQGroupSuspectState[key] = {
                'count': 1, 'last_at': now, 'reschedules': 0
            }
        elif key not in sdkQQGroupSuspectPending:
            state['count'] = state.get('count', 0) + 1
            state['last_at'] = now
    _schedule_qq_group_suspect_verify(bot_hash, bot_info, gid)


def _schedule_qq_group_suspect_verify(
    bot_hash, bot_info, group_openid, delay=None, generation=None
):
    if bot_info is None or group_openid is None or str(group_openid) == '':
        return False
    bot_hash = str(bot_hash)
    gid = str(group_openid)
    key = (bot_hash, gid)
    wait_delay = _policy.sdkQQGroupSuspectVerifyDelay if delay is None else max(0.0, float(delay))
    due_at = time.monotonic() + wait_delay
    with sdkQQGroupSuspectLock:
        current_gen = sdkQQGroupSuspectGeneration.get(key, 0)
        if generation is not None and generation != current_gen:
            return False
        target_gen = current_gen
        if sdkQQGroupSuspectPending.get(key) == target_gen:
            return False
        while len(sdkQQGroupSuspectDue) >= _policy.sdkQQGroupSuspectQueueMaxSize:
            old_item = sdkQQGroupSuspectDue.pop(0)
            old_key = (old_item[1], old_item[3])
            if sdkQQGroupSuspectPending.get(old_key) == old_item[4]:
                sdkQQGroupSuspectPending.pop(old_key, None)
        sdkQQGroupSuspectPending[key] = target_gen
        sdkQQGroupSuspectDue.append((due_at, bot_hash, bot_info, gid, target_gen))
        sdkQQGroupSuspectDue.sort(key=lambda item: item[0])
    sdkQQGroupSuspectEvent.set()
    _ensure_qq_group_suspect_thread()
    return True


def _cleanup_expired_suspect_state_locked(now):
    cutoff = now - _policy.sdkQQGroupSuspectStateTTL
    expired = [
        item_key for item_key, state in sdkQQGroupSuspectState.items()
        if state.get('last_at', 0.0) < cutoff
        and item_key not in sdkQQGroupSuspectPending
        and item_key not in sdkQQGroupSuspectVerifying
    ]
    for item_key in expired:
        sdkQQGroupSuspectState.pop(item_key, None)
    if len(sdkQQGroupSuspectGeneration) > (
        _policy.sdkQQGroupSuspectQueueMaxSize * _policy.GROUP_SUSPECT_GENERATION_COMPACT_FACTOR
    ):
        in_due = {(item[1], item[3]) for item in sdkQQGroupSuspectDue}
        stale_gens = [
            item_key for item_key in sdkQQGroupSuspectGeneration
            if item_key not in sdkQQGroupSuspectState
            and item_key not in sdkQQGroupSuspectPending
            and item_key not in sdkQQGroupSuspectVerifying
            and item_key not in in_due
        ]
        for item_key in stale_gens:
            sdkQQGroupSuspectGeneration.pop(item_key, None)


def _qq_group_suspect_step():
    now = time.monotonic()
    item = None
    next_wait = None
    with sdkQQGroupSuspectLock:
        _cleanup_expired_suspect_state_locked(now)
        while sdkQQGroupSuspectDue and sdkQQGroupSuspectDue[0][0] <= now:
            candidate = sdkQQGroupSuspectDue.pop(0)
            c_key = (candidate[1], candidate[3])
            c_gen = candidate[4]
            if sdkQQGroupSuspectPending.get(c_key) == c_gen:
                sdkQQGroupSuspectPending.pop(c_key, None)
            if sdkQQGroupSuspectGeneration.get(c_key, 0) != c_gen:
                # 代次已失效（期间群已恢复或被删除），直接丢弃旧任务。
                continue
            item = candidate
            break
        if item is None and sdkQQGroupSuspectDue:
            next_wait = max(0.0, sdkQQGroupSuspectDue[0][0] - now)
    if item is None:
        return False, next_wait
    _, bot_hash, bot_info, gid, gen = item
    _verify_qq_group_suspect(bot_hash, bot_info, gid, expected_generation=gen)
    return True, 0.0


def _qq_group_suspect_worker():
    current = threading.current_thread()
    while True:
        if sdkQQGroupSuspectThread is not current:
            return
        sdkQQGroupSuspectEvent.clear()
        try:
            processed, next_wait = _qq_group_suspect_step()
        except Exception:
            traceback.print_exc()
            processed, next_wait = False, 1.0
        if not processed:
            timeout = _policy.GROUP_BACKGROUND_CHECK_INTERVAL
            if next_wait is not None:
                timeout = min(timeout, next_wait)
            if timeout > 0.0:
                sdkQQGroupSuspectEvent.wait(timeout=timeout)


def _ensure_qq_group_suspect_thread():
    global sdkQQGroupSuspectThread
    if sdkQQGroupSuspectThread is not None and sdkQQGroupSuspectThread.is_alive():
        return
    with sdkQQGroupSuspectLock:
        if sdkQQGroupSuspectThread is not None and sdkQQGroupSuspectThread.is_alive():
            return
        thread = threading.Thread(
            target=_qq_group_suspect_worker,
            daemon=True,
            name='qqguildv2-suspect-verify'
        )
        sdkQQGroupSuspectThread = thread
        thread.start()


def _verify_qq_group_suspect(
    bot_hash, bot_info, group_openid, expected_generation=None
):
    if bot_info is None or group_openid is None or str(group_openid) == '':
        return
    bot_hash = str(bot_hash)
    gid = str(group_openid)
    key = (bot_hash, gid)
    with sdkQQGroupSuspectLock:
        current_gen = sdkQQGroupSuspectGeneration.get(key, 0)
        if expected_generation is not None and current_gen != expected_generation:
            return
        verify_gen = current_gen
    row = qqStore.get_group(bot_hash, gid)
    if row is None or row.get('state') != 'suspect':
        _clear_qq_group_suspect_state(bot_hash, gid)
        return
    with sdkQQGroupSuspectLock:
        if sdkQQGroupSuspectGeneration.get(key, 0) != verify_gen:
            return
        sdkQQGroupSuspectVerifying.add(key)
    try:
        # 复核前只清除当前群的 group_bot_state 退避，避免被自身 24h 退避短路。
        with sdkQQGroupApiRateInfoLock:
            sdkQQGroupApiBackoff.pop((bot_hash, 'group_bot_state', gid), None)
        api_obj = API.getQQGroupBotState(bot_info)
        api_obj.metadata.group_openid = gid
        api_res = _do_qq_group_api_request(bot_info, api_obj, 'GET', 'group_bot_state')
    except Exception:
        traceback.print_exc()
        return
    finally:
        with sdkQQGroupSuspectLock:
            sdkQQGroupSuspectVerifying.discard(key)
    with sdkQQGroupSuspectLock:
        if sdkQQGroupSuspectGeneration.get(key, 0) != verify_gen:
            return
    if (
        api_res.get('active', False)
        and api_res.get('http_status', None) == 200
        and isinstance(api_res.get('response', None), dict)
    ):
        qqStore.restore_group_active_if_suspect(bot_hash, gid)
        _clear_qq_group_suspect_state(bot_hash, gid)
        _clear_qq_group_backoff_for_group(bot_hash, gid)
        return
    if _qq_api_result_has_code(api_res, {11255}):
        now = time.monotonic()
        should_remove = False
        reschedule_delay = None
        with sdkQQGroupSuspectLock:
            if sdkQQGroupSuspectGeneration.get(key, 0) != verify_gen:
                return
            state = sdkQQGroupSuspectState.get(key, None)
            if state is None:
                sdkQQGroupSuspectState[key] = {
                    'count': 1, 'last_at': now, 'reschedules': 0
                }
                reschedule_delay = _policy.sdkQQGroupSuspectVerifyDelay
            else:
                prev_at = state.get('last_at', now)
                elapsed = now - prev_at
                new_count = state.get('count', 0) + 1
                state['count'] = new_count
                if new_count >= 2 and elapsed >= _policy.sdkQQGroupSuspectVerifyDelay:
                    should_remove = True
                    sdkQQGroupSuspectState.pop(key, None)
                    sdkQQGroupSuspectPending.pop(key, None)
                    sdkQQGroupSuspectGeneration[key] = verify_gen + 1
                else:
                    # 间隔不足 600 秒：保留 prev_at，按剩余时间重排复核（最多 3 次）。
                    reschedules = state.get('reschedules', 0)
                    if reschedules < _policy.sdkQQGroupSuspectMaxReschedules:
                        state['reschedules'] = reschedules + 1
                        remaining = max(0.0, _policy.sdkQQGroupSuspectVerifyDelay - elapsed)
                        reschedule_delay = (
                            remaining if remaining > 0.0 else _policy.sdkQQGroupSuspectVerifyDelay
                        )
                    else:
                        state['last_at'] = now
        # 代次一致且复核确认 11255 后再写 group_bot_state 24h 退避。
        _set_qq_group_api_backoff(bot_hash, 'group_bot_state', gid, _policy.GROUP_API_SUSPECT_BACKOFF, now=now)
        if should_remove:
            qqStore.remove_group_if_suspect(bot_hash, gid)
        elif reschedule_delay is not None:
            _schedule_qq_group_suspect_verify(
                bot_hash, bot_info, gid, delay=reschedule_delay, generation=verify_gen
            )
        return
    # 11253 / 网络失败 / 限流 / 退避：保持 suspect，什么都不删。
    proc = getattr(OlivOS.pluginAPI, 'gProc', None)
    log_func = getattr(proc, 'log', None)
    if callable(log_func):
        log_func(
            2,
            OlivOS.L10NAPI.t(
                'QQ group %s suspect review not completed; keeping suspect state (error_code=%s, error=%s)'
            ) % (
                gid,
                api_res.get('error_code', None),
                api_res.get('error', None)
            ),
            [(modelName, 'default')]
        )


def _parse_qq_api_code_value(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        text = value.strip()
        if text == '':
            return None
        try:
            return int(text)
        except ValueError:
            return text
    return value


def _extract_qq_api_codes(raw_obj):
    """同时解析 err_code 与 code，避免新版 8 位 err_code 或 err_code=None 遮蔽 5 位 code。"""
    if not isinstance(raw_obj, dict):
        return None, set()
    err_code = _parse_qq_api_code_value(raw_obj.get('err_code', None))
    code = _parse_qq_api_code_value(raw_obj.get('code', None))
    all_codes = set()
    if err_code is not None:
        all_codes.add(err_code)
    if code is not None:
        all_codes.add(code)
    primary = err_code if err_code is not None else code
    return primary, all_codes


def _qq_api_result_has_code(api_res, target_codes):
    if not isinstance(api_res, dict):
        return False
    error_code = _parse_qq_api_code_value(api_res.get('error_code', None))
    if error_code in target_codes:
        return True
    _, all_codes = _extract_qq_api_codes(api_res.get('response', None))
    return bool(all_codes & target_codes)


def _do_qq_group_api_request(bot_info, api_obj, req_type, op_key, wait=False):
    # 统一请求入口:按 bot 隔离的权限禁用、群级退避与接口滑动窗口。
    group_openid = getattr(getattr(api_obj, 'metadata', None), 'group_openid', None)
    bot_hash = str(OlivOS.API.getBotHash(
        bot_id=bot_info.id, platform_sdk='qqGuildv2_link', platform_platform='qqGuild',
        platform_model=bot_info.model
    ))
    if _check_qq_group_api_denied(bot_hash, op_key):
        return {
            'active': False,
            'http_status': None,
            'error_code': qqGroupApiDeniedCode,
            'code': None,
            'error': 'QQ official API %d denied for this bot' % qqGroupApiDeniedCode,
            'response': None,
            'raw_response': None,
            'denied': True,
            'rate_limited': False,
            'backed_off': False
        }
    backoff_key = (bot_hash, op_key, str(group_openid))
    now_mono = time.monotonic()
    with sdkQQGroupApiRateInfoLock:
        backoff_until = sdkQQGroupApiBackoff.get(backoff_key, 0.0)
        if backoff_until > 0.0 and backoff_until <= now_mono:
            sdkQQGroupApiBackoff.pop(backoff_key, None)
            backoff_until = 0.0
    if backoff_until > now_mono:
        return {
            'active': False, 'http_status': None, 'error_code': None,
            'code': None,
            'error': 'QQ group API backoff (%s)' % op_key, 'response': None,
            'raw_response': None,
            'denied': False, 'rate_limited': False, 'backed_off': True
        }
    if not _acquire_qq_group_api_rate(bot_hash, op_key, wait=wait):
        return {
            'active': False,
            'http_status': None,
            'error_code': None,
            'code': None,
            'error': 'QQ group API rate limit reached (%s)' % op_key,
            'response': None,
            'raw_response': None,
            'denied': False,
            'rate_limited': True,
            'backed_off': False
        }
    observed_at = int(time.time()) if op_key == 'group_bot_state' else None
    api_obj.do_api(req_type)
    raw_obj = None
    if api_obj.res is not None:
        try:
            raw_obj = json.loads(api_obj.res)
        except Exception:
            raw_obj = None
    api_code, api_codes = _extract_qq_api_codes(raw_obj)
    api_short_code = (
        _parse_qq_api_code_value(raw_obj.get('code', None))
        if type(raw_obj) is dict else None
    )
    error_message = None
    if type(raw_obj) is dict:
        error_message = raw_obj.get('message', raw_obj.get('msg', None))
    flag_success = (
        api_obj.res_code is not None
        and 200 <= api_obj.res_code < 300
        and all(code_val == 0 for code_val in api_codes)
    )
    if flag_success and observed_at is not None and isinstance(raw_obj, dict):
        allowed = raw_obj.get('allow_proactive_msg')
        if type(allowed) is not bool and isinstance(raw_obj.get('data'), dict):
            allowed = raw_obj['data'].get('allow_proactive_msg')
        _record_qq_pool_permission(bot_hash, 'qq_group', group_openid, allowed, observed_at)
    is_denied = bool(api_codes & qqGroupApiDeniedCodes)
    if is_denied:
        _mark_qq_group_api_denied(bot_hash, op_key)
        error_message = (
            'QQ official API %d: application has no access permission '
            '(invitation whitelist required)' % qqGroupApiDeniedCode
        )
    elif 11255 in api_codes and group_openid is not None:
        _mark_qq_group_suspect(bot_hash, bot_info, str(group_openid), op_key)
    elif bool(api_codes & {100017, 40023001}):
        _set_qq_group_api_backoff(bot_hash, op_key, str(group_openid), _policy.GROUP_API_THROTTLE_BACKOFF)
    return {
        'active': flag_success,
        'http_status': api_obj.res_code,
        'error_code': api_code,
        'code': api_short_code,
        'error': None if flag_success else error_message,
        'response': raw_obj,
        'raw_response': api_obj.res,
        'denied': is_denied,
        'rate_limited': False,
        'backed_off': False
    }


# ============ 群消息被动回复条数：群主/管理员 50 次 ============
def _get_qq_group_passive_limit(bot_hash, group_openid, bot_info, no_cache=False, now=None):
    """返回该群消息的被动回复次数上限（5 或 50）。

    平台 2026-11-17 起把群消息的被动回复上限分档：普通成员 5 次，机器人账号的
    开发者（管理员）是该群群主或管理员时 50 次；群内回复与群消息私聊回复共用
    同一个 msg_id 的次数上限。群内角色变化很少，结果按 (bot, group) 缓存 6 小时，
    接口不可用（11253 / 频控 / 退避）时按普通成员保守处理。
    """
    group_openid = None if group_openid is None else str(group_openid)
    if group_openid is None or group_openid == '':
        return _policy.qqGroupPassiveLimitStandard
    bot_hash = str(bot_hash)
    cache_key = (bot_hash, group_openid)
    now = time.monotonic() if now is None else now
    if not no_cache:
        with sdkGroupPassiveLimitLock:
            cache_data = sdkGroupPassiveLimitInfo.get(cache_key, None)
            if (
                isinstance(cache_data, dict)
                and now - cache_data.get('cached_at', 0.0) < _policy.sdkGroupPassiveLimitTTL
            ):
                return cache_data['limit']
    try:
        api_obj = API.getQQGroupBotState(bot_info)
        api_obj.metadata.group_openid = group_openid
        api_result = _do_qq_group_api_request(
            bot_info, api_obj, 'GET', 'group_bot_state'
        )
    except Exception:
        traceback.print_exc()
        return _policy.qqGroupPassiveLimitStandard
    member_role = None
    if api_result.get('active', False):
        response = api_result.get('response', None)
        if isinstance(response, dict):
            member_role = response.get('member_role', None)
    # 11253 也缓存：本进程已永久停用该接口，别每条消息都去撞一次。
    if api_result.get('active', False) or api_result.get('denied', False):
        limit = (
            _policy.qqGroupPassiveLimitManager
            if member_role in _policy.qqGroupPassiveLimitRelation
            else _policy.qqGroupPassiveLimitStandard
        )
        with sdkGroupPassiveLimitLock:
            sdkGroupPassiveLimitInfo[cache_key] = {
                'limit': limit,
                'member_role': member_role,
                'cached_at': now
            }
        return limit
    return _policy.qqGroupPassiveLimitStandard


def get_qq_group_passive_limit(bot_info, group_openid, no_cache=False):
    """插件入口：返回群消息被动回复次数上限（普通成员 5、群主/管理员 50）。

    星号导入不会带出下划线开头的名字，插件侧要用这个公开入口。
    """
    try:
        bot_hash = OlivOS.API.getBotHash(
            bot_id=bot_info.id,
            platform_sdk='qqGuildv2_link',
            platform_platform='qqGuild',
            platform_model=bot_info.model
        )
    except Exception:
        traceback.print_exc()
        return _policy.qqGroupPassiveLimitStandard
    return _get_qq_group_passive_limit(bot_hash, group_openid, bot_info, no_cache=no_cache)


# ============ Tier 2:定期全量错峰校准 ============
def _register_qq_group_bot_for_calibration(bot_hash, bot_info):
    if bot_info is None or _check_qq_group_api_denied(bot_hash, 'group_member_list'):
        return
    bot_hash = str(bot_hash)
    with sdkQQGroupCalibrationLock:
        sdkQQGroupCalibrationBotInfo[bot_hash] = bot_info
    _ensure_qq_group_calibration_thread()


def _register_qq_group_calibration_bot(bot_hash, bot_info):
    _register_qq_group_bot_for_calibration(bot_hash, bot_info)


def _register_qq_group_for_calibration(bot_hash, bot_info, group_openid):
    if (
        bot_info is None
        or group_openid is None
        or str(group_openid) == ''
        or _check_qq_group_api_denied(bot_hash, 'group_member_list')
        or _is_qq_group_warm_daily_budget_exhausted(bot_hash)
    ):
        return
    bot_hash = str(bot_hash)
    gid = str(group_openid)
    with sdkQQGroupCalibrationLock:
        sdkQQGroupCalibrationBotInfo[bot_hash] = bot_info
        groups_map = sdkQQGroupCalibrationGroups.setdefault(bot_hash, {})
        if gid not in groups_map and len(groups_map) < _policy.GROUP_CALIBRATION_QUEUE_PER_BOT:
            groups_map[gid] = 0.0
    _ensure_qq_group_calibration_thread()


def _qq_group_fetch_member_pages(
    bot_info,
    group_openid,
    bot_hash=None,
    wait=True,
    max_pages=_policy.GROUP_MEMBER_REFRESH_MAX_PAGES,
    start_cursor=None,
    reconcile=False,
    seen=None,
    sync_started_at=None
):
    # 全量翻页拉取(每页≤30,cursor 分页),逐页写入持久化缓存。
    initial_cursor = start_cursor if isinstance(start_cursor, str) else ''
    cursor = initial_cursor
    sync_started_at = int(time.time()) if sync_started_at is None else int(sync_started_at)
    external_seen = isinstance(seen, set)
    seen_set = seen if external_seen else set()
    result = {
        'ok': False,
        'error': None,
        'error_code': None,
        'http_status': None,
        'denied': False,
        'rate_limited': False,
        'backed_off': False,
        'pages': 0,
        'members': 0,
        'next_cursor': cursor,
        'complete': False,
        'truncated': False
    }
    if bot_info is None or group_openid is None or str(group_openid) == '':
        result['error'] = 'invalid bot_info or group_openid'
        return result
    if bot_hash is None:
        bot_hash = OlivOS.API.getBotHash(
            bot_id=bot_info.id,
            platform_sdk='qqGuildv2_link',
            platform_platform='qqGuild',
            platform_model=bot_info.model
        )
    while result['pages'] < max_pages:
        api_obj = API.getQQGroupMembers(bot_info)
        api_obj.metadata.group_openid = str(group_openid)
        api_obj.query = {'cursor': cursor} if cursor != '' else None
        api_res = _do_qq_group_api_request(bot_info, api_obj, 'GET', 'group_member_list', wait=wait)
        # 只有实际发出了 HTTP 请求才计入页数，避免本地限流/禁用虚增预算消耗。
        if api_res.get('http_status') is not None:
            result['pages'] += 1
        if not api_res.get('active', False):
            result['error'] = api_res.get('error', 'api request failed')
            result['error_code'] = api_res.get('error_code', None)
            result['http_status'] = api_res.get('http_status', None)
            result['denied'] = api_res.get('denied', False)
            result['rate_limited'] = api_res.get('rate_limited', False)
            result['backed_off'] = api_res.get('backed_off', False)
            result['next_cursor'] = cursor
            return result
        response = api_res.get('response', None)
        member_list = response.get('members', None) if isinstance(response, dict) else None
        if isinstance(member_list, list) and len(member_list) > 0:
            for member_data in member_list:
                if isinstance(member_data, dict):
                    member_openid = member_data.get('member_openid', None)
                    if member_openid is not None and str(member_openid) != '':
                        seen_set.add(str(member_openid))
            _qq_group_member_cache_record_members(bot_hash, group_openid, member_list)
            result['members'] += len(member_list)
        next_cursor = response.get('next_cursor', '') if isinstance(response, dict) else ''
        if not isinstance(next_cursor, str) or next_cursor == '':
            result['ok'] = True
            result['next_cursor'] = ''
            result['complete'] = True
            result['truncated'] = False
            qqStore.upsert_group(
                str(bot_hash), str(group_openid),
                verified_at=int(time.time()), members_state='complete'
            )
            with sdkQQGroupWarmLock:
                sdkQQGroupWarmFailCooldown.pop((str(bot_hash), str(group_openid)), None)
            # 传入外部 seen 时支持跨轮累计后的全量差集；未传时仅单次从首页翻完才对账。
            if reconcile and seen_set and (external_seen or initial_cursor == ''):
                qqStore.reconcile_group_members(
                    str(bot_hash), str(group_openid), seen_set, sync_started_at
                )
            return result
        cursor = next_cursor
        result['next_cursor'] = cursor
    # 达到页数保护上限:已拉到的部分仍然有效,保留最后一次非空游标供后续续翻。
    result['ok'] = True
    result['next_cursor'] = cursor
    result['complete'] = False
    result['truncated'] = True
    return result


def _qq_group_calibration_tick(now=None, per_tick=None):
    """执行单轮两段式校准入队：优先队列 -> SQL 巡检，具体节流交给后台续翻 worker。"""
    now_ts = int(time.time()) if now is None else int(now)
    limit = max(0, _policy.sdkQQGroupCalibrationPerTick if per_tick is None else int(per_tick))
    if limit == 0:
        return 0
    active_since = now_ts - _policy.sdkQQGroupCalibrationActiveWindow
    stale_before = now_ts - _policy.sdkQQGroupCalibrationStaleAge
    enqueued = 0
    stage1_by_bot = {}
    with sdkQQGroupCalibrationLock:
        bot_items = list(sdkQQGroupCalibrationBotInfo.items())
    # 第一段：优先队列（_register_qq_group_for_calibration 登记的刚需群），受 per_tick 限制。
    for bot_hash, bot_info in bot_items:
        if (
            bot_info is None
            or _check_qq_group_api_denied(bot_hash, 'group_member_list')
            or _is_qq_group_warm_daily_budget_exhausted(bot_hash)
        ):
            continue
        with sdkQQGroupCalibrationLock:
            priority_groups = sdkQQGroupCalibrationGroups.pop(bot_hash, None)
        if not priority_groups:
            continue
        bot_enqueued = 0
        remaining = {}
        group_keys = list(priority_groups)
        for idx, group_openid in enumerate(group_keys):
            if bot_enqueued >= limit:
                for rest_gid in group_keys[idx:]:
                    remaining[rest_gid] = priority_groups[rest_gid]
                break
            if (
                _check_qq_group_api_denied(bot_hash, 'group_member_list')
                or _is_qq_group_warm_daily_budget_exhausted(bot_hash)
            ):
                break
            row = qqStore.get_group(bot_hash, group_openid)
            if row is None or row.get('state') != 'active':
                continue
            verified_at = row.get('verified_at', None)
            if (
                row.get('members_state') == 'complete'
                and verified_at is not None
                and verified_at >= stale_before
            ):
                continue
            if _enqueue_qq_group_warm(
                bot_hash, bot_info, group_openid, start_cursor='', allow_complete=True
            ):
                enqueued += 1
                bot_enqueued += 1
        stage1_by_bot[bot_hash] = bot_enqueued
        if (
            remaining
            and not _check_qq_group_api_denied(bot_hash, 'group_member_list')
            and not _is_qq_group_warm_daily_budget_exhausted(bot_hash)
        ):
            with sdkQQGroupCalibrationLock:
                existing = sdkQQGroupCalibrationGroups.setdefault(bot_hash, {})
                for rest_gid, ts in remaining.items():
                    if rest_gid not in existing and len(existing) < _policy.GROUP_CALIBRATION_QUEUE_PER_BOT:
                        existing[rest_gid] = ts
    # 第二段：SQL 巡检，为每个未禁用且预算未耗尽的 bot 拉取 14 天内活跃且未完整/超 7 天未校准的群。
    for bot_hash, bot_info in bot_items:
        if (
            bot_info is None
            or _check_qq_group_api_denied(bot_hash, 'group_member_list')
            or _is_qq_group_warm_daily_budget_exhausted(bot_hash)
        ):
            continue
        bot_remaining = max(0, limit - stage1_by_bot.get(bot_hash, 0))
        if bot_remaining == 0:
            continue
        sql_groups = qqStore.list_groups_for_calibration(
            bot_hash, active_since, stale_before, bot_remaining
        )
        for group_openid in sql_groups:
            if (
                _check_qq_group_api_denied(bot_hash, 'group_member_list')
                or _is_qq_group_warm_daily_budget_exhausted(bot_hash)
            ):
                break
            if _enqueue_qq_group_warm(
                bot_hash, bot_info, group_openid, start_cursor='', allow_complete=True
            ):
                enqueued += 1
    return enqueued


def _qq_group_calibration_loop():
    while True:
        time.sleep(_policy.sdkQQGroupCalibrationCheckInterval)
        try:
            _qq_group_calibration_tick()
        except Exception:
            traceback.print_exc()


def _ensure_qq_group_calibration_thread():
    global sdkQQGroupCalibrationThread
    if sdkQQGroupCalibrationThread is not None and sdkQQGroupCalibrationThread.is_alive():
        return
    with sdkQQGroupCalibrationLock:
        if sdkQQGroupCalibrationThread is not None and sdkQQGroupCalibrationThread.is_alive():
            return
        sdkQQGroupCalibrationThread = threading.Thread(
            target=_qq_group_calibration_loop,
            daemon=True,
            name='qqguildv2-calibration'
        )
        sdkQQGroupCalibrationThread.start()


def _reset_qq_group_warming_state(bot_hash, group_openid):
    # 原子把处于 warming 的群回退为 active，防止复活已删群或降级已 complete 群。
    if group_openid is None or str(group_openid) == '':
        return False
    return qqStore.reset_group_warming(str(bot_hash), str(group_openid))


def _reset_dropped_warm_groups(dropped_keys):
    # 只负责锁外复位被淘汰群的 warming 状态；Pending 占位由调用方在复位完成后释放。
    if not dropped_keys:
        return
    for old_key in dropped_keys:
        _reset_qq_group_warming_state(old_key[0], old_key[1])


def _evict_warm_queue_for_slot_locked():
    # 持 sdkQQGroupWarmLock 淘汰满队旧任务：不提前释放 Pending，阻止复位前并发重入。
    dropped_keys = []
    while len(sdkQQGroupWarmQueue) >= _policy.sdkQQGroupWarmQueueMaxSize and sdkQQGroupWarmQueue:
        old_task = _pop_warm_queue_victim_locked()
        old_key = (old_task[0], old_task[2])
        sdkQQGroupWarmSeen.pop(old_key, None)
        sdkQQGroupWarmStartedAt.pop(old_key, None)
        dropped_keys.append(old_key)
    return dropped_keys


def _finalize_dropped_warm_groups(dropped_keys):
    # 锁外完成 DB warming 复位，再在 finally 里持锁释放 Pending 占位。
    if not dropped_keys:
        return
    try:
        _reset_dropped_warm_groups(dropped_keys)
    finally:
        with sdkQQGroupWarmLock:
            for old_key in dropped_keys:
                sdkQQGroupWarmPending.discard(old_key)


def _clear_qq_group_warm_for_group(bot_hash, group_openid):
    if group_openid is None or str(group_openid) == '':
        return
    bot_hash_str = str(bot_hash)
    gid = str(group_openid)
    key = (bot_hash_str, gid)
    with sdkQQGroupWarmLock:
        kept_queue = deque()
        removed_in_queue = False
        while sdkQQGroupWarmQueue:
            task = sdkQQGroupWarmQueue.popleft()
            if task[0] == bot_hash_str and task[2] == gid:
                removed_in_queue = True
                continue
            kept_queue.append(task)
        sdkQQGroupWarmQueue.extend(kept_queue)
        # 只有真正从队列里移除了该群任务，才清理 Pending/Seen/StartedAt；
        # 若任务正被 worker 在途执行，保持这些状态由该任务自己的收尾路径释放，
        # 避免破坏 Pending 的单一所有权。
        if removed_in_queue:
            sdkQQGroupWarmPending.discard(key)
            sdkQQGroupWarmSeen.pop(key, None)
            sdkQQGroupWarmStartedAt.pop(key, None)
        sdkQQGroupWarmFailCooldown.pop(key, None)


def _clear_qq_group_warm_for_bot(bot_hash):
    bot_hash = str(bot_hash)
    removed_keys = []
    with sdkQQGroupWarmLock:
        kept_queue = deque()
        while sdkQQGroupWarmQueue:
            task = sdkQQGroupWarmQueue.popleft()
            if task[0] == bot_hash:
                task_key = (task[0], task[2])
                sdkQQGroupWarmPending.discard(task_key)
                sdkQQGroupWarmSeen.pop(task_key, None)
                sdkQQGroupWarmStartedAt.pop(task_key, None)
                removed_keys.append(task_key)
            else:
                kept_queue.append(task)
        sdkQQGroupWarmQueue.extend(kept_queue)
        sdkQQGroupWarmRateLimitUntilByBot.pop(bot_hash, None)
    for old_bh, old_gid in removed_keys:
        _reset_qq_group_warming_state(old_bh, old_gid)


def _get_qq_group_warm_daily_key(bot_hash, day_str=None):
    today = time.strftime('%Y-%m-%d') if day_str is None else str(day_str)
    return (str(bot_hash), today)


def _get_qq_group_warm_daily_remaining(bot_hash, day_str=None):
    key = _get_qq_group_warm_daily_key(bot_hash, day_str=day_str)
    with sdkQQGroupWarmDailyLock:
        used = sdkQQGroupWarmDailyPages.get(key, 0)
    return max(0, int(_policy.sdkQQGroupWarmDailyPageLimit) - int(used))


def _is_qq_group_warm_daily_budget_exhausted(bot_hash, day_str=None):
    key = _get_qq_group_warm_daily_key(bot_hash, day_str=day_str)
    with sdkQQGroupWarmDailyLock:
        return sdkQQGroupWarmDailyPages.get(key, 0) >= _policy.sdkQQGroupWarmDailyPageLimit


def _add_qq_group_warm_daily_pages(bot_hash, pages, day_str=None):
    pages = int(pages or 0)
    if pages <= 0:
        return 0
    today = time.strftime('%Y-%m-%d') if day_str is None else str(day_str)
    key = (str(bot_hash), today)
    with sdkQQGroupWarmDailyLock:
        stale_keys = [item_key for item_key in sdkQQGroupWarmDailyPages if item_key[1] != today]
        for stale_key in stale_keys:
            sdkQQGroupWarmDailyPages.pop(stale_key, None)
        total = sdkQQGroupWarmDailyPages.get(key, 0) + pages
        sdkQQGroupWarmDailyPages[key] = total
        return total


def _pop_warm_queue_victim_locked():
    # 队列满时优先淘汰当日预算已耗尽 bot 的排队任务，否则淘汰队头最旧任务。
    for idx, queued_task in enumerate(sdkQQGroupWarmQueue):
        if _is_qq_group_warm_daily_budget_exhausted(queued_task[0]):
            del sdkQQGroupWarmQueue[idx]
            return queued_task
    return sdkQQGroupWarmQueue.popleft()


def _set_qq_group_warm_fail_cooldown_locked(key):
    now_mono = time.monotonic()
    if len(sdkQQGroupWarmFailCooldown) >= _policy.GROUP_WARM_COOLDOWN_SWEEP_THRESHOLD:
        expired = [k for k, v in sdkQQGroupWarmFailCooldown.items() if v <= now_mono]
        for expired_key in expired:
            sdkQQGroupWarmFailCooldown.pop(expired_key, None)
    sdkQQGroupWarmFailCooldown[key] = now_mono + _policy.sdkQQGroupWarmFailCooldownSeconds


def _enqueue_qq_group_warm(
    bot_hash,
    bot_info,
    group_openid,
    start_cursor='',
    initial_seen=None,
    scan_started_at=None,
    allow_complete=False
):
    if (
        bot_info is None
        or group_openid is None
        or str(group_openid) == ''
        or _check_qq_group_api_denied(bot_hash, 'group_member_list')
        or _is_qq_group_warm_daily_budget_exhausted(bot_hash)
    ):
        return False
    bot_hash = str(bot_hash)
    gid = str(group_openid)
    cursor = start_cursor if isinstance(start_cursor, str) else ''
    key = (bot_hash, gid)
    started_at = int(time.time()) if scan_started_at is None else int(scan_started_at)
    # 先在锁内检查 pending 与失败冷却并占位，释放锁后再执行 store 原子置 warming，避免锁嵌套。
    with sdkQQGroupWarmLock:
        if key in sdkQQGroupWarmPending:
            return False
        now_mono = time.monotonic()
        cooldown_until = sdkQQGroupWarmFailCooldown.get(key, 0.0)
        if cooldown_until > now_mono:
            return False
        if cooldown_until > 0.0:
            sdkQQGroupWarmFailCooldown.pop(key, None)
        sdkQQGroupWarmPending.add(key)
    marked_warming = False
    can_enqueue = False
    try:
        marked_warming = qqStore.mark_group_warming(bot_hash, gid)
        if marked_warming:
            can_enqueue = True
        elif allow_complete:
            row = qqStore.get_group(bot_hash, gid)
            if (
                row is not None
                and row.get('state') == 'active'
                and row.get('members_state') == 'complete'
            ):
                can_enqueue = True
    except Exception:
        with sdkQQGroupWarmLock:
            sdkQQGroupWarmPending.discard(key)
        raise
    if not can_enqueue:
        with sdkQQGroupWarmLock:
            sdkQQGroupWarmPending.discard(key)
        return False
    dropped_keys = []
    aborted = False
    with sdkQQGroupWarmLock:
        if _check_qq_group_api_denied(bot_hash, 'group_member_list'):
            aborted = True
        else:
            dropped_keys = _evict_warm_queue_for_slot_locked()
            if cursor == '':
                sdkQQGroupWarmSeen[key] = set(initial_seen) if initial_seen else set()
                sdkQQGroupWarmStartedAt[key] = started_at
            elif initial_seen is not None:
                sdkQQGroupWarmSeen[key] = set(initial_seen)
                sdkQQGroupWarmStartedAt[key] = started_at
            else:
                sdkQQGroupWarmSeen.pop(key, None)
                sdkQQGroupWarmStartedAt.pop(key, None)
            sdkQQGroupWarmQueue.append((bot_hash, bot_info, gid, cursor, 0, 0))
    if aborted:
        try:
            if marked_warming:
                _reset_qq_group_warming_state(bot_hash, gid)
        finally:
            with sdkQQGroupWarmLock:
                sdkQQGroupWarmPending.discard(key)
        return False
    try:
        _finalize_dropped_warm_groups(dropped_keys)
    finally:
        # 即使复位被淘汰群时抛异常，也要保证新任务能被唤醒调度。
        sdkQQGroupWarmEvent.set()
        _ensure_qq_group_warm_thread()
    return True


def _qq_group_warm_step_with_wait():
    task = None
    min_wait = None
    now_mono = time.monotonic()
    with sdkQQGroupWarmLock:
        expired_bots = [
            bh for bh, until in sdkQQGroupWarmRateLimitUntilByBot.items()
            if until <= now_mono
        ]
        for bh in expired_bots:
            sdkQQGroupWarmRateLimitUntilByBot.pop(bh, None)
        queue_len = len(sdkQQGroupWarmQueue)
        if queue_len == 0:
            return False, None
        for _ in range(queue_len):
            candidate = sdkQQGroupWarmQueue.popleft()
            c_bot_hash = candidate[0]
            if _check_qq_group_api_denied(c_bot_hash, 'group_member_list'):
                task = candidate
                break
            if _is_qq_group_warm_daily_budget_exhausted(c_bot_hash):
                # 每日页预算达上限：保留任务放回队尾，不出队、不消耗接口配额。
                sdkQQGroupWarmQueue.append(candidate)
                wait_sec = _policy.sdkQQGroupWarmDailyWaitTimeout
                min_wait = wait_sec if min_wait is None else min(min_wait, wait_sec)
                continue
            rl_until = sdkQQGroupWarmRateLimitUntilByBot.get(c_bot_hash, 0.0)
            if rl_until > now_mono:
                # 该 bot 仍在限流冷却期：放回队尾，继续尝试执行其它 bot 的任务。
                sdkQQGroupWarmQueue.append(candidate)
                wait_sec = max(0.0, rl_until - now_mono)
                min_wait = wait_sec if min_wait is None else min(min_wait, wait_sec)
                continue
            task = candidate
            break
    if task is None:
        return False, min_wait
    if len(task) >= 6:
        bot_hash, bot_info, gid, cursor, rounds, rate_waits = task[:6]
    else:
        bot_hash, bot_info, gid, cursor, rounds = task
        rate_waits = 0
    key = (bot_hash, gid)
    if _check_qq_group_api_denied(bot_hash, 'group_member_list'):
        _reset_qq_group_warming_state(bot_hash, gid)
        with sdkQQGroupWarmLock:
            sdkQQGroupWarmPending.discard(key)
            sdkQQGroupWarmSeen.pop(key, None)
            sdkQQGroupWarmStartedAt.pop(key, None)
        return True, 0.0
    row = qqStore.get_group(bot_hash, gid)
    if row is None or row.get('state') != 'active':
        if row is not None:
            _reset_qq_group_warming_state(bot_hash, gid)
        with sdkQQGroupWarmLock:
            sdkQQGroupWarmPending.discard(key)
            sdkQQGroupWarmSeen.pop(key, None)
            sdkQQGroupWarmStartedAt.pop(key, None)
        return True, 0.0
    with sdkQQGroupWarmLock:
        seen_set = sdkQQGroupWarmSeen.get(key, None)
        scan_started_at = sdkQQGroupWarmStartedAt.get(key, None)
        if seen_set is None and cursor == '' and rounds == 0:
            seen_set = set()
            sdkQQGroupWarmSeen[key] = seen_set
        if seen_set is not None and scan_started_at is None:
            scan_started_at = int(time.time())
            sdkQQGroupWarmStartedAt[key] = scan_started_at
    try:
        fetch_result = _qq_group_fetch_member_pages(
            bot_info,
            gid,
            bot_hash=bot_hash,
            wait=False,
            max_pages=_policy.sdkQQGroupWarmPageBatch,
            start_cursor=cursor,
            reconcile=True,
            seen=seen_set,
            sync_started_at=scan_started_at
        )
    except Exception:
        traceback.print_exc()
        _reset_qq_group_warming_state(bot_hash, gid)
        with sdkQQGroupWarmLock:
            sdkQQGroupWarmPending.discard(key)
            sdkQQGroupWarmSeen.pop(key, None)
            sdkQQGroupWarmStartedAt.pop(key, None)
            _set_qq_group_warm_fail_cooldown_locked(key)
        return True, 0.0
    _add_qq_group_warm_daily_pages(bot_hash, fetch_result.get('pages', 0))
    if fetch_result.get('complete', False):
        with sdkQQGroupWarmLock:
            sdkQQGroupWarmPending.discard(key)
            sdkQQGroupWarmSeen.pop(key, None)
            sdkQQGroupWarmStartedAt.pop(key, None)
            sdkQQGroupWarmFailCooldown.pop(key, None)
        return True, 0.0
    if fetch_result.get('ok', False):
        next_cursor = fetch_result.get('next_cursor', '')
        next_round = rounds + 1
        if (
            isinstance(next_cursor, str)
            and next_cursor != ''
            and next_round < _policy.sdkQQGroupWarmMaxRounds
        ):
            with sdkQQGroupWarmLock:
                dropped_keys = _evict_warm_queue_for_slot_locked()
                sdkQQGroupWarmPending.add(key)
                sdkQQGroupWarmQueue.append((bot_hash, bot_info, gid, next_cursor, next_round, 0))
            _finalize_dropped_warm_groups(dropped_keys)
            return True, 0.0
        _reset_qq_group_warming_state(bot_hash, gid)
        with sdkQQGroupWarmLock:
            sdkQQGroupWarmPending.discard(key)
            sdkQQGroupWarmSeen.pop(key, None)
            sdkQQGroupWarmStartedAt.pop(key, None)
            _set_qq_group_warm_fail_cooldown_locked(key)
        proc = getattr(OlivOS.pluginAPI, 'gProc', None)
        log_func = getattr(proc, 'log', None)
        if callable(log_func):
            log_func(
                2,
                OlivOS.L10NAPI.t(
                    'QQ group %s member background paging reached the round limit (%d); '
                    'falling back to incremental cache'
                ) % (
                    gid,
                    _policy.sdkQQGroupWarmMaxRounds
                ),
                [(modelName, 'default')]
            )
        return True, 0.0
    if (
        fetch_result.get('rate_limited', False)
        and not fetch_result.get('denied', False)
        and not fetch_result.get('backed_off', False)
    ):
        next_rate_waits = rate_waits + 1
        if next_rate_waits < _policy.sdkQQGroupWarmMaxRateWaits:
            resume_cursor = fetch_result.get('next_cursor', cursor)
            with sdkQQGroupWarmLock:
                dropped_keys = _evict_warm_queue_for_slot_locked()
                sdkQQGroupWarmPending.add(key)
                sdkQQGroupWarmQueue.append(
                    (bot_hash, bot_info, gid, resume_cursor, rounds, next_rate_waits)
                )
                prev_until = sdkQQGroupWarmRateLimitUntilByBot.get(bot_hash, 0.0)
                sdkQQGroupWarmRateLimitUntilByBot[bot_hash] = max(
                    prev_until,
                    time.monotonic() + _policy.sdkQQGroupWarmRateLimitWait
                )
            _finalize_dropped_warm_groups(dropped_keys)
            return True, 0.0
    # 失败（denied / backed_off / 连续限流超限 / 其它错误）回退 warming 状态并写入群级失败冷却。
    _reset_qq_group_warming_state(bot_hash, gid)
    with sdkQQGroupWarmLock:
        sdkQQGroupWarmPending.discard(key)
        sdkQQGroupWarmSeen.pop(key, None)
        sdkQQGroupWarmStartedAt.pop(key, None)
        _set_qq_group_warm_fail_cooldown_locked(key)
    proc = getattr(OlivOS.pluginAPI, 'gProc', None)
    log_func = getattr(proc, 'log', None)
    if callable(log_func):
        log_func(
            2,
            OlivOS.L10NAPI.t(
                'QQ group %s member background paging stopped; falling back to incremental cache '
                '(denied=%s, rate_limited=%s, backed_off=%s, http_status=%s, error_code=%s, error=%s)'
            ) % (
                gid,
                fetch_result.get('denied', False),
                fetch_result.get('rate_limited', False),
                fetch_result.get('backed_off', False),
                fetch_result.get('http_status', None),
                fetch_result.get('error_code', None),
                fetch_result.get('error', None)
            ),
            [(modelName, 'default')]
        )
    return True, 0.0


def _qq_group_warm_step():
    processed, _ = _qq_group_warm_step_with_wait()
    return processed


def _qq_group_warm_worker():
    current = threading.current_thread()
    while True:
        if sdkQQGroupWarmThread is not current:
            return
        sdkQQGroupWarmEvent.clear()
        try:
            processed, next_wait = _qq_group_warm_step_with_wait()
        except Exception:
            traceback.print_exc()
            processed, next_wait = False, 1.0
        if processed:
            if _policy.sdkQQGroupWarmSpacing > 0.0:
                sdkQQGroupWarmEvent.wait(timeout=_policy.sdkQQGroupWarmSpacing)
        else:
            wait_timeout = _policy.GROUP_BACKGROUND_CHECK_INTERVAL if next_wait is None else next_wait
            if wait_timeout > 0.0:
                sdkQQGroupWarmEvent.wait(timeout=wait_timeout)


def _ensure_qq_group_warm_thread():
    global sdkQQGroupWarmThread
    if sdkQQGroupWarmThread is not None and sdkQQGroupWarmThread.is_alive():
        return
    with sdkQQGroupWarmLock:
        if sdkQQGroupWarmThread is not None and sdkQQGroupWarmThread.is_alive():
            return
        thread = threading.Thread(
            target=_qq_group_warm_worker,
            daemon=True,
            name='qqguildv2-member-warm'
        )
        sdkQQGroupWarmThread = thread
        thread.start()


def _clear_qq_group_tier1_for_bot(bot_hash):
    bot_hash = str(bot_hash)
    with sdkQQGroupTier1Lock:
        kept_queue = deque()
        while sdkQQGroupTier1Queue:
            task = sdkQQGroupTier1Queue.popleft()
            if task[0] == bot_hash:
                sdkQQGroupTier1Pending.discard((task[0], task[2], task[3]))
            else:
                kept_queue.append(task)
        sdkQQGroupTier1Queue.extend(kept_queue)
        kept_delayed = []
        for due_at, task in sdkQQGroupTier1Delayed:
            if task[0] == bot_hash:
                sdkQQGroupTier1Pending.discard((task[0], task[2], task[3]))
            else:
                kept_delayed.append((due_at, task))
        sdkQQGroupTier1Delayed[:] = kept_delayed


def _enqueue_qq_group_tier1(bot_hash, bot_info, group_openid, member_openid, attempt=0):
    if (
        bot_info is None
        or group_openid is None
        or str(group_openid) == ''
        or member_openid is None
        or str(member_openid) == ''
        or _check_qq_group_api_denied(bot_hash, 'group_member_info')
    ):
        return False
    bot_hash = str(bot_hash)
    gid = str(group_openid)
    mid = str(member_openid)
    key = (bot_hash, gid, mid)
    with sdkQQGroupTier1Lock:
        if key in sdkQQGroupTier1Pending:
            return False
        while len(sdkQQGroupTier1Queue) + len(sdkQQGroupTier1Delayed) >= _policy.sdkQQGroupTier1MaxSize:
            if sdkQQGroupTier1Queue:
                old_task = sdkQQGroupTier1Queue.popleft()
            elif sdkQQGroupTier1Delayed:
                _, old_task = sdkQQGroupTier1Delayed.pop(0)
            else:
                break
            sdkQQGroupTier1Pending.discard((old_task[0], old_task[2], old_task[3]))
        sdkQQGroupTier1Pending.add(key)
        sdkQQGroupTier1Queue.append((bot_hash, bot_info, gid, mid, int(attempt)))
    sdkQQGroupTier1Event.set()
    _ensure_qq_group_tier1_thread()
    return True


def _qq_group_member_tier1_complete(bot_hash, bot_info, group_openid, member_openid):
    # Tier 1 补全:调一次单成员接口(30 QPM,不等待),返回执行状态供 worker 决定是否重试。
    if _check_qq_group_api_denied(bot_hash, 'group_member_info'):
        return 'denied'
    try:
        _register_qq_group_calibration_bot(bot_hash, bot_info)
        api_obj = API.getQQGroupMemberInfo(bot_info)
        api_obj.metadata.group_openid = str(group_openid)
        api_obj.metadata.member_openid = str(member_openid)
        api_res = _do_qq_group_api_request(bot_info, api_obj, 'GET', 'group_member_info')
        if (
            api_res.get('denied', False)
            or _qq_api_result_has_code(api_res, qqGroupApiDeniedCodes)
        ):
            return 'denied'
        if api_res.get('backed_off', False):
            return 'failed'
        if _qq_api_result_has_code(api_res, {11255}):
            # 11255 群异常已交给 suspect 流程，单成员不再重试。
            return 'suspect'
        if api_res.get('rate_limited', False):
            return 'retry'
        response = api_res.get('response', None)
        if not api_res.get('active', False) or not isinstance(response, dict):
            http_status = api_res.get('http_status', None)
            if http_status is None or (isinstance(http_status, int) and http_status >= 500):
                return 'retry'
            return 'failed'
        member_role = response.get('member_role', None)
        _register_qq_user_info(
            bot_hash,
            {
                'member_openid': response.get('member_openid', member_openid),
                'username': response.get('username', None),
                'bot': response.get('bot', None),
                'joined_at': response.get('joined_at', None),
                'union_openid': response.get('union_openid', None),
                'member_nickname': response.get('member_nickname', None)
            },
            role=member_role,
            chat_type='qq_group',
            chat_id=str(group_openid),
            source='api'
        )
        return 'ok'
    except Exception:
        traceback.print_exc()
        return 'retry'


def _qq_group_tier1_step():
    now = time.monotonic()
    task = None
    next_wait = None
    with sdkQQGroupTier1Lock:
        while sdkQQGroupTier1Delayed and sdkQQGroupTier1Delayed[0][0] <= now:
            _, due_task = sdkQQGroupTier1Delayed.pop(0)
            sdkQQGroupTier1Queue.append(due_task)
        if sdkQQGroupTier1Queue:
            task = sdkQQGroupTier1Queue.popleft()
        elif sdkQQGroupTier1Delayed:
            next_wait = max(0.0, sdkQQGroupTier1Delayed[0][0] - now)
    if task is None:
        return False, next_wait
    bot_hash, bot_info, gid, mid, attempt = task
    key = (bot_hash, gid, mid)
    if _check_qq_group_api_denied(bot_hash, 'group_member_info'):
        with sdkQQGroupTier1Lock:
            sdkQQGroupTier1Pending.discard(key)
        _clear_qq_group_tier1_for_bot(bot_hash)
        return True, 0.0
    status = _qq_group_member_tier1_complete(bot_hash, bot_info, gid, mid)
    if status == 'denied':
        with sdkQQGroupTier1Lock:
            sdkQQGroupTier1Pending.discard(key)
        _clear_qq_group_tier1_for_bot(bot_hash)
        return True, 0.0
    if status == 'retry' and attempt < len(_policy.sdkQQGroupTier1RetryDelays):
        delay = _policy.sdkQQGroupTier1RetryDelays[attempt]
        due_at = time.monotonic() + delay
        next_task = (bot_hash, bot_info, gid, mid, attempt + 1)
        with sdkQQGroupTier1Lock:
            if _check_qq_group_api_denied(bot_hash, 'group_member_info'):
                sdkQQGroupTier1Pending.discard(key)
                return True, 0.0
            # 重排任务留在 pending 集合防重复入队，按到期时间有序放进延迟表。
            sdkQQGroupTier1Delayed.append((due_at, next_task))
            sdkQQGroupTier1Delayed.sort(key=lambda item: item[0])
        sdkQQGroupTier1Event.set()
        return True, 0.0
    with sdkQQGroupTier1Lock:
        sdkQQGroupTier1Pending.discard(key)
    return True, 0.0


def _qq_group_tier1_worker():
    current = threading.current_thread()
    while True:
        if sdkQQGroupTier1Thread is not current:
            return
        sdkQQGroupTier1Event.clear()
        try:
            processed, next_wait = _qq_group_tier1_step()
        except Exception:
            traceback.print_exc()
            processed, next_wait = False, 1.0
        if processed:
            if _policy.sdkQQGroupTier1Spacing > 0.0:
                time.sleep(_policy.sdkQQGroupTier1Spacing)
        else:
            timeout = _policy.GROUP_BACKGROUND_CHECK_INTERVAL
            if next_wait is not None:
                timeout = min(timeout, next_wait)
            if timeout > 0.0:
                sdkQQGroupTier1Event.wait(timeout=timeout)


def _ensure_qq_group_tier1_thread():
    global sdkQQGroupTier1Thread
    if sdkQQGroupTier1Thread is not None and sdkQQGroupTier1Thread.is_alive():
        return
    with sdkQQGroupTier1Lock:
        if sdkQQGroupTier1Thread is not None and sdkQQGroupTier1Thread.is_alive():
            return
        thread = threading.Thread(
            target=_qq_group_tier1_worker,
            daemon=True,
            name='qqguildv2-member-tier1'
        )
        sdkQQGroupTier1Thread = thread
        thread.start()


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


def _get_qq_event_extend(event_type, event_data):
    if not isinstance(event_data, dict):
        event_data = {}
    raw_event = copy.deepcopy(event_data)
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


def _get_qq_message_event_extend(event_type, event_data, face_data=None):
    if not isinstance(event_data, dict):
        event_data = {}
    result = _get_qq_event_extend(event_type, event_data)
    result.update({
        # 全量群消息事件本身不能证明消息是否 @ 机器人；保留未知态，
        # 避免其先于 GROUP_AT_MESSAGE_CREATE 到达时被错误标记为 False。
        'qq_at_bot': (
            None
            if event_type == 'GROUP_MESSAGE_CREATE'
            else event_type in qqAtBotEventTypes
        ),
        'qq_at_bot_known': event_type != 'GROUP_MESSAGE_CREATE',
        'qq_raw_content': result.get('qq_content', None)
    })
    if face_data is None:
        _, face_data = _get_qq_message_content(event_data)
    if len(face_data) > 0:
        result['qq_face_data'] = copy.deepcopy(face_data)
    if 'id' in event_data:
        # 保留既有消息专用名称；qq_id 则由通用入口提供。
        result['qq_message_id'] = result.get('qq_id', event_data['id'])
    message_scene = event_data.get('message_scene', None)
    attachment_segments = []
    attachments = event_data.get('attachments', None)
    if isinstance(attachments, list):
        for attachment in attachments:
            attachment_segment = _get_qq_attachment_message_segment(attachment)
            if attachment_segment is not None:
                attachment_segments.append(attachment_segment)
    if len(attachment_segments) > 0:
        result['qq_attachment_segments'] = attachment_segments
    if 'ark_data' not in event_data and 'ark' in event_data:
        result['qq_ark_data'] = result.get('qq_ark', event_data['ark'])
    if 'message_scene' in event_data:
        scene_ext = _parse_qq_message_scene_ext(message_scene)
        result['qq_message_scene_ext'] = scene_ext
        if 'msg_idx' in scene_ext:
            result['qq_msg_idx'] = scene_ext['msg_idx']
        if 'ref_msg_idx' in scene_ext:
            # ref_msg_idx 是 QQ 的消息索引，不是可发送的 message_id。
            result['qq_ref_msg_idx'] = scene_ext['ref_msg_idx']
    return result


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


def _parse_qq_message_timestamp(timestamp, default=None):
    # 平台时间戳既可能是 RFC3339 字符串(频道/群/C2C 事件),也可能是秒级数字。
    if default is None:
        default = int(time.time())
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
            return int(datetime.fromisoformat(tmp_timestamp).timestamp())
        except Exception:
            return default
    return default


def _register_qq_msg_idx(bot_hash, chat_type, chat_id, msg_idx, message_id):
    if (
        msg_idx is None or str(msg_idx) == ''
        or message_id is None or str(message_id) == ''
        or chat_id is None or str(chat_id) == ''
    ):
        return
    global sdkMsgIdxInfoLastCleanup
    now = time.monotonic()
    cache_key = (str(bot_hash), str(chat_type), str(chat_id), str(msg_idx))
    with sdkMsgIdxInfoLock:
        # 过期清理按 60s 节流,避免每条消息全量扫描。
        if now - sdkMsgIdxInfoLastCleanup >= _policy.MESSAGE_CACHE_SWEEP_INTERVAL:
            expired_keys = [
                key for key, data in sdkMsgIdxInfo.items()
                if now - data['created_monotonic'] >= _policy.sdkMsgIdxInfoTTL
            ]
            for key in expired_keys:
                sdkMsgIdxInfo.pop(key, None)
            sdkMsgIdxInfoLastCleanup = now
        if cache_key not in sdkMsgIdxInfo and len(sdkMsgIdxInfo) >= _policy.sdkMsgIdxInfoMaxSize:
            # 一次性淘汰最旧的一批,摊薄满载时的每条消息开销。
            oldest_keys = sorted(
                sdkMsgIdxInfo,
                key=lambda key: sdkMsgIdxInfo[key]['created_monotonic']
            )[:_policy.MESSAGE_CACHE_EVICT_BATCH]
            for key in oldest_keys:
                sdkMsgIdxInfo.pop(key, None)
        sdkMsgIdxInfo[cache_key] = {
            'message_id': str(message_id),
            'created_monotonic': now
        }


def _get_qq_message_id_by_idx(bot_hash, chat_type, chat_id, msg_idx):
    if msg_idx is None or str(msg_idx) == '' or chat_id is None:
        return None
    now = time.monotonic()
    cache_key = (str(bot_hash), str(chat_type), str(chat_id), str(msg_idx))
    with sdkMsgIdxInfoLock:
        cache_data = sdkMsgIdxInfo.get(cache_key, None)
        if cache_data is None:
            return None
        if now - cache_data['created_monotonic'] >= _policy.sdkMsgIdxInfoTTL:
            sdkMsgIdxInfo.pop(cache_key, None)
            return None
        return cache_data['message_id']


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
    global sdkRxMessageInfoLastCleanup
    if message_id is None or str(message_id) == '':
        return
    message_str = content
    if message_str is None and message_obj is not None:
        try:
            message_str = message_obj.get('olivos_string')
        except Exception:
            message_str = None
    # 超长内容截断,防御异常长消息撑大缓存。
    if isinstance(message_str, str) and len(message_str) > _policy.sdkRxMessageContentMaxLen:
        message_str = message_str[:_policy.sdkRxMessageContentMaxLen]
    raw_message_str = raw_content if raw_content is not None else message_str
    if isinstance(raw_message_str, str) and len(raw_message_str) > _policy.sdkRxMessageContentMaxLen:
        raw_message_str = raw_message_str[:_policy.sdkRxMessageContentMaxLen]
    now = time.monotonic()
    cache_key = (str(bot_hash), str(message_id))
    with sdkRxMessageInfoLock:
        if now - sdkRxMessageInfoLastCleanup >= _policy.MESSAGE_CACHE_SWEEP_INTERVAL:
            expired_keys = [
                key for key, data in sdkRxMessageInfo.items()
                if now - data['created_monotonic'] >= _policy.sdkRxMessageInfoTTL
            ]
            for key in expired_keys:
                sdkRxMessageInfo.pop(key, None)
            sdkRxMessageInfoLastCleanup = now
        if cache_key not in sdkRxMessageInfo and len(sdkRxMessageInfo) >= _policy.sdkRxMessageInfoMaxSize:
            # 一次性淘汰最旧的一批,摊薄满载时的每条消息开销。
            oldest_keys = sorted(
                sdkRxMessageInfo,
                key=lambda key: sdkRxMessageInfo[key]['created_monotonic']
            )[:_policy.MESSAGE_CACHE_EVICT_BATCH]
            for key in oldest_keys:
                sdkRxMessageInfo.pop(key, None)
        sdkRxMessageInfo[cache_key] = {
            'message_id': str(message_id),
            'chat_type': str(chat_type),
            'chat_id': None if chat_id is None else str(chat_id),
            'channel_id': None if channel_id is None else str(channel_id),
            'msg_idx': None if msg_idx is None else str(msg_idx),
            'message': message_str,
            'raw_message': raw_message_str,
            'sender_id': None if sender_id is None else str(sender_id),
            'sender_name': sender_name,
            'time': _parse_qq_message_timestamp(timestamp),
            'created_monotonic': now
        }
        if passive_origin is not None:
            sdkRxMessageInfo[cache_key]['passive_origin'] = passive_origin
    _register_qq_msg_idx(bot_hash, chat_type, chat_id, msg_idx, message_id)
    if sender_id is not None and str(sender_id) != '':
        _register_qq_user_info(
            bot_hash,
            {'id': str(sender_id), 'username': sender_name},
            chat_type=chat_type,
            chat_id=chat_id
        )


def _get_qq_rx_message(bot_hash, message_id):
    if message_id is None or str(message_id) == '':
        return None
    now = time.monotonic()
    cache_key = (str(bot_hash), str(message_id))
    with sdkRxMessageInfoLock:
        cache_data = sdkRxMessageInfo.get(cache_key, None)
        if cache_data is None:
            return None
        if now - cache_data['created_monotonic'] >= _policy.sdkRxMessageInfoTTL:
            sdkRxMessageInfo.pop(cache_key, None)
            return None
        return copy.deepcopy(cache_data)


def _get_qq_msg_idx_by_message_id(bot_hash, chat_type, chat_id, message_id):
    cache_data = _get_qq_rx_message(bot_hash, message_id)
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
    return _get_qq_msg_idx_by_message_id(
        target_event.bot_info.hash,
        chat_type,
        chat_id,
        message_id
    )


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
    scene_ext = _parse_qq_message_scene_ext(event_data.get('message_scene', None))
    ref_msg_idx = scene_ext.get('ref_msg_idx', None)
    if ref_msg_idx is not None and str(ref_msg_idx) != '':
        reference_message_id = _get_qq_message_id_by_idx(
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


def _record_unhandled_qq_event(bot_hash, event_type, event_id, event_data):
    # 对不上 OlivOS 标准事件的平台事件留在 SDK 层:进 bot 维度的环形缓存。
    try:
        with sdkUnhandledEventLock:
            event_deque = sdkUnhandledEventInfo.setdefault(
                str(bot_hash),
                deque(maxlen=_policy.sdkUnhandledEventMaxSize)
            )
            event_deque.append({
                'time': int(time.time()),
                'event_type': str(event_type),
                'event_id': None if event_id is None else str(event_id),
                'data': copy.deepcopy(event_data)
            })
    except Exception:
        traceback.print_exc()


def _apply_qq_message_reference(message_obj, reference_message_id):
    # 与 OneBot 行为对齐:引用作为 reply 消息段插在消息段列表最前。
    if reference_message_id is None or str(reference_message_id) == '':
        return
    reply_para = OlivOS.messageAPI.PARA.reply(id=str(reference_message_id))
    message_obj.data.insert(0, reply_para)
    if isinstance(message_obj.data_raw, list):
        message_obj.data_raw.insert(0, copy.deepcopy(reply_para))


def _read_qq_bot_self():
    with sdkSubSelfOpenInfoLock:
        try:
            with open(sdkSubSelfOpenInfoFile, 'r', encoding='utf-8') as file_obj:
                data = json.load(file_obj)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}


def _write_qq_bot_self(data):
    with sdkSubSelfOpenInfoLock:
        directory = os.path.dirname(sdkSubSelfOpenInfoFile)
        os.makedirs(directory, exist_ok=True)
        temporary = sdkSubSelfOpenInfoFile + '.' + uuid.uuid4().hex + '.tmp'
        try:
            with open(temporary, 'w', encoding='utf-8') as file_obj:
                json.dump(data, file_obj, ensure_ascii=False)
            os.replace(temporary, sdkSubSelfOpenInfoFile)
        finally:
            if os.path.exists(temporary):
                os.remove(temporary)


def _set_qq_bot_self_open_id(bot_hash, openid):
    sdkSubSelfOpenInfo[bot_hash] = openid
    proc = getattr(OlivOS.pluginAPI, 'gProc', None)
    if proc is not None:
        proc.Proc_data.setdefault('qqGuildv2_self_openid', {})[bot_hash] = openid


def _get_qq_group_self_open_id(bot_hash, group_openid, bot_info, now=None):
    bot_hash = str(bot_hash)
    api_bot_hash = None
    if bot_info is not None:
        api_bot_hash = str(OlivOS.API.getBotHash(
            bot_id=bot_info.id,
            platform_sdk='qqGuildv2_link',
            platform_platform='qqGuild',
            platform_model=bot_info.model
        ))
    with sdkSubSelfOpenInfoLock:
        openid = sdkSubSelfOpenInfo.get(bot_hash)
        if openid:
            _set_qq_bot_self_open_id(bot_hash, openid)
            return openid
        saved = _read_qq_bot_self().get(bot_hash)
        if isinstance(saved, dict) and saved.get('openid'):
            openid = str(saved['openid'])
            _set_qq_bot_self_open_id(bot_hash, openid)
            return openid
        if (
            _check_qq_group_api_denied(bot_hash, 'group_bot_state')
            or (
                api_bot_hash is not None
                and _check_qq_group_api_denied(api_bot_hash, 'group_bot_state')
            )
            or bot_hash in sdkSubSelfOpenInfoInFlight
        ):
            return None
        sdkSubSelfOpenInfoInFlight.add(bot_hash)
    try:
        candidates = qqStore.list_seed_groups(bot_hash)
        if group_openid is not None and str(group_openid) != '':
            group_openid = str(group_openid)
            if group_openid not in candidates and len(candidates) < _policy.SELF_OPENID_SEED_LIMIT:
                candidates.append(group_openid)
        for candidate in candidates:
            request_time = time.monotonic() if now is None else now
            cache_key = (bot_hash, candidate)
            with sdkSubSelfOpenInfoLock:
                if sdkSubSelfOpenInfoRetryAt.get(cache_key, 0.0) > request_time:
                    continue
                history = sdkSubSelfOpenInfoRequestHistory.setdefault(bot_hash, deque())
                while history and history[0] <= request_time - _policy.sdkSubSelfOpenInfoRateWindow:
                    history.popleft()
                if len(history) >= _policy.sdkSubSelfOpenInfoRateLimit:
                    return None
                history.append(request_time)
                sdkSubSelfOpenInfoRetryAt[cache_key] = request_time + _policy.sdkSubSelfOpenInfoRetryCooldown
            api_msg_obj = API.getQQGroupBotState(bot_info)
            api_msg_obj.metadata.group_openid = candidate
            api_res = _do_qq_group_api_request(
                bot_info, api_msg_obj, 'GET', 'group_bot_state'
            )
            if api_res.get('denied', False):
                return None
            if _qq_api_result_has_code(api_res, {11255}):
                # 11255 语义未公开：不在这里删库，只标 suspect 并换下一个种子群。
                qqStore.mark_group_suspect(bot_hash, candidate)
                continue
            if _qq_api_result_has_code(api_res, {100017, 40023001}):
                with sdkSubSelfOpenInfoLock:
                    sdkSubSelfOpenInfoRetryAt[cache_key] = request_time + _policy.SELF_OPENID_THROTTLE_COOLDOWN
                continue
            if not api_res.get('active', False):
                continue
            response = api_res.get('response', None)
            if not isinstance(response, dict):
                continue
            openid = response.get('member_openid')
            if openid is None or str(openid) == '':
                continue
            openid = str(openid)
            qqStore.touch_group(bot_hash, candidate)
            _clear_qq_group_suspect_state(bot_hash, candidate)
            _clear_qq_group_backoff_for_group(bot_hash, candidate)
            seeds = qqStore.list_seed_groups(bot_hash)
            with sdkSubSelfOpenInfoLock:
                data = _read_qq_bot_self()
                data[bot_hash] = {
                    'openid': openid, 'source': 'group', 'appid': str(bot_info.id),
                    'seed_groups': seeds, 'updated_at': int(time.time())
                }
                try:
                    _write_qq_bot_self(data)
                except OSError:
                    traceback.print_exc()
                _set_qq_bot_self_open_id(bot_hash, openid)
                sdkSubSelfOpenInfoRetryAt.pop(cache_key, None)
            return openid
        return None
    finally:
        with sdkSubSelfOpenInfoLock:
            sdkSubSelfOpenInfoInFlight.discard(bot_hash)


def init_qq_bot_self(bot_info_dict):
    for bot_hash, plugin_bot_info in list(bot_info_dict.items()):
        if plugin_bot_info.platform.get('sdk') != 'qqGuildv2_link':
            continue
        try:
            _get_qq_group_self_open_id(
                str(bot_hash), None, get_SDK_bot_info_from_Plugin_bot_info(plugin_bot_info)
            )
        except Exception:
            traceback.print_exc()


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


def _apply_qq_message_mentions(message_obj, mentions, self_ids=None, flag_backfill=False, bot_hash=None):
    if not isinstance(message_obj.data, list):
        return
    mention_map = _get_qq_mention_map(mentions)
    flag_updated = False
    message_data = []

    def get_mention_username(user_id):
        # mentions 优先,取不到时回退用户信息缓存里的历史昵称。
        username = mention_map.get(user_id, None)
        if username is None and bot_hash is not None:
            username = _get_qq_user_name_from_cache(bot_hash, user_id)
        return username

    if mention_map:
        for message_item in message_obj.data:
            if isinstance(message_item, OlivOS.messageAPI.PARA.at):
                user_id = str(message_item.data.get('id', ''))
                username = get_mention_username(user_id)
                if message_item.data.get('name', None) is None and username is not None:
                    message_item.data['name'] = username
                    flag_updated = True
                message_data.append(message_item)
                continue
            if not isinstance(message_item, OlivOS.messageAPI.PARA.text):
                message_data.append(message_item)
                continue
            text_content = message_item.data.get('text', '')
            if not isinstance(text_content, str):
                message_data.append(message_item)
                continue
            last_index = 0
            flag_text_updated = False
            for match in re.finditer(r'<@([^<>]+)>', text_content):
                user_id = str(match.group(1))
                if user_id not in mention_map:
                    continue
                if match.start() > last_index:
                    message_data.append(
                        OlivOS.messageAPI.PARA.text(text_content[last_index:match.start()])
                    )
                message_data.append(
                    OlivOS.messageAPI.PARA.at(
                        id=user_id,
                        name=mention_map[user_id]
                    )
                )
                last_index = match.end()
                flag_text_updated = True
            if flag_text_updated:
                if last_index < len(text_content):
                    message_data.append(
                        OlivOS.messageAPI.PARA.text(text_content[last_index:])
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
                    isinstance(message_item, OlivOS.messageAPI.PARA.at)
                    and message_item.data.get('name', None) is None
                ):
                    user_id = str(message_item.data.get('id', ''))
                    if user_id in ['', 'all', 'everyone']:
                        continue
                    cached_name = _get_qq_user_name_from_cache(bot_hash, user_id)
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
            if isinstance(message_item, OlivOS.messageAPI.PARA.at):
                user_id = str(message_item.data.get('id', ''))
                if user_id not in ['', 'all', 'everyone']:
                    used_ids.add(user_id)
        candidate_ids = [
            mention_id
            for mention_id in _get_qq_ordered_mention_ids(mentions)
            if mention_id not in used_ids and mention_id not in tmp_self_ids
        ]
        placeholder_paras = [
            message_item
            for message_item in message_data
            if isinstance(message_item, OlivOS.messageAPI.PARA.at)
            and str(message_item.data.get('id', '')) == ''
        ]
        degraded_all_paras = [
            message_item
            for message_item in message_data
            if isinstance(message_item, OlivOS.messageAPI.PARA.at)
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
                isinstance(message_item, OlivOS.messageAPI.PARA.at)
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
            message_obj.data_raw = copy.deepcopy(message_obj.data)


class _InteractionAckPool(object):
    def __init__(
        self, max_workers=_policy.sdkInteractionAckMaxConcurrency, max_pending=_policy.sdkInteractionAckMaxPending
    ):
        self.max_workers = max_workers
        self.max_pending = max_pending
        self.pending = deque()
        self.lock = threading.Lock()
        self.workers = 0

    def submit(self, bot_info, interaction_id, code=0, *, observation=None):
        with self.lock:
            if len(self.pending) >= self.max_pending:
                return False
            self.pending.append((
                time.monotonic(), event_action._ack_interaction_plant, bot_info, interaction_id, code, observation
            ))
            if self.workers < self.max_workers:
                self.workers += 1
                try:
                    threading.Thread(target=self._run, name='qqGuildv2-interaction-ack', daemon=True).start()
                except Exception:
                    self.workers -= 1
                    self.pending.pop()
                    traceback.print_exc()
                    return False
        return True

    def _run(self):
        while True:
            with self.lock:
                if not self.pending:
                    self.workers -= 1
                    return
                queued_at, callback, bot_info, interaction_id, code, observation = self.pending.popleft()
            try:
                # 网络阻塞后不继续发送积压的旧应答;仅限制排队时间,不替代 HTTP 超时。
                if time.monotonic() - queued_at <= _policy.sdkInteractionAckMaxQueueAge:
                    if observation is not None:
                        observation['ack_started'] = time.monotonic()
                    ack_result = callback(bot_info, interaction_id, code)
                    if observation is not None:
                        observation['ack_result'] = (time.monotonic(), ack_result)
                elif observation is not None:
                    observation['ack_queue_expired'] = True
            except Exception:
                traceback.print_exc()


_interaction_ack_pool = _InteractionAckPool()


def _get_qq_interaction_info(event_data):
    if not isinstance(event_data, dict):
        return None, None, None
    interaction_id = event_data.get('id', None)
    if not isinstance(interaction_id, str) or interaction_id == '':
        interaction_id = None
    interaction_data = event_data.get('data', None)
    if not isinstance(interaction_data, dict):
        interaction_data = {}
    interaction_type = event_data.get('type', None)
    if interaction_type is None:
        interaction_type = interaction_data.get('type', None)
    return interaction_id, interaction_type, interaction_data.get('resolved', None)


def _get_qq_message_dedupe_scope(event_type):
    if event_type in ('GROUP_AT_MESSAGE_CREATE', 'GROUP_MESSAGE_CREATE'):
        return 'qq_group_message'
    if event_type in ('AT_MESSAGE_CREATE', 'MESSAGE_CREATE'):
        return 'guild_channel_message'
    return str(event_type)


def _get_qq_event_dedupe_keys(bot_id, event_type, event_data, payload_id=None):
    if not isinstance(event_data, dict):
        return []
    bot_key = str(bot_id)
    has_payload_id = payload_id is not None and str(payload_id) != ''
    keys = []
    if event_type in qqMessageEventTypes:
        scope = _get_qq_message_dedupe_scope(event_type)
        if has_payload_id:
            keys.append((bot_key, 'payload_id', str(payload_id)))
        event_data_id = event_data.get('id', None)
        if event_data_id is not None and str(event_data_id) != '':
            keys.append((bot_key, 'message_id', scope, str(event_data_id)))
        scene_ext = _parse_qq_message_scene_ext(
            event_data.get('message_scene', None)
        )
        event_data_index = scene_ext.get('msg_idx', '')
        if event_data_index is not None and str(event_data_index) != '':
            keys.append((bot_key, 'msg_idx', scope, str(event_data_index)))
    elif event_type == 'GROUP_JOIN_REQUEST':
        event_data_id = event_data.get('join_request_id', None)
        if event_data_id is not None and str(event_data_id) != '':
            if has_payload_id:
                keys.append((bot_key, 'payload_id', str(payload_id)))
            keys.append((
                bot_key,
                'GROUP_JOIN_REQUEST',
                str(event_data_id),
                str(event_data.get('group_openid', ''))
            ))
    elif event_type == 'INTERACTION_CREATE':
        event_data_id, interaction_type, resolved = _get_qq_interaction_info(event_data)
        if (
            event_data_id is not None
            and str(event_data_id) != ''
            and interaction_type in [11, 12]
            and (interaction_type != 11 or isinstance(resolved, dict))
        ):
            keys.append((bot_key, 'INTERACTION_CREATE', str(event_data_id), ''))
    elif has_payload_id:
        keys.append((bot_key, 'payload_id', str(payload_id)))
    return keys


def _get_qq_event_dedupe_key(bot_id, event_type, event_data, payload_id=None):
    keys = _get_qq_event_dedupe_keys(
        bot_id,
        event_type,
        event_data,
        payload_id=payload_id
    )
    return keys[0] if len(keys) > 0 else None


def _normalize_qq_dedupe_keys(dedupe_keys):
    if dedupe_keys is None:
        return []
    if isinstance(dedupe_keys, tuple):
        if len(dedupe_keys) > 0 and isinstance(dedupe_keys[0], tuple):
            return [key for key in dedupe_keys if key is not None]
        return [dedupe_keys]
    if isinstance(dedupe_keys, (list, set)):
        return [key for key in dedupe_keys if key is not None]
    return [dedupe_keys]


def _check_and_record_qq_event_dedupe(cache, lock, dedupe_keys, now=None):
    key_list = _normalize_qq_dedupe_keys(dedupe_keys)
    if len(key_list) == 0:
        return False
    if now is None:
        now = time.monotonic()
    with lock:
        expired_keys = [
            cache_key
            for cache_key, expires_at in cache.items()
            if expires_at <= now
        ]
        for cache_key in expired_keys:
            cache.pop(cache_key, None)
        is_duplicate = False
        for key in key_list:
            expires_at = cache.get(key, None)
            if expires_at is not None and expires_at > now:
                is_duplicate = True
                break
        new_expires_at = now + _policy.qqEventDedupeTTL
        for key in key_list:
            if key not in cache:
                cache[key] = new_expires_at
        overflow_size = len(cache) - _policy.qqEventDedupeMaxSize
        if overflow_size > 0:
            oldest_items = sorted(
                cache.items(),
                key=lambda cache_item: cache_item[1]
            )[:overflow_size]
            for cache_key, _ in oldest_items:
                cache.pop(cache_key, None)
    return is_duplicate


def _is_qq_event_duplicate(dedupe_keys, now=None):
    return _check_and_record_qq_event_dedupe(
        qqEventDedupeCache,
        qqEventDedupeLock,
        dedupe_keys,
        now=now
    )


def _set_qq_group_member_event(
    target_event,
    event_data,
    flag_increase,
    operator_id,
    user_id,
    action
):
    target_event.active = True
    if flag_increase:
        target_event.plugin_info['func_type'] = 'group_member_increase'
        target_event.data = target_event.group_member_increase(
            str(event_data.get('group_openid', '')),
            str(operator_id),
            str(user_id),
            action=action
        )
    else:
        target_event.plugin_info['func_type'] = 'group_member_decrease'
        target_event.data = target_event.group_member_decrease(
            str(event_data.get('group_openid', '')),
            str(operator_id),
            str(user_id),
            action=action
        )
    target_event.data.extend = {
        'flag_from_qq': True,
        'timestamp': event_data.get('timestamp', None)
    }


def _get_qq_join_request_comment(event_data):
    if not isinstance(event_data, dict):
        return ''
    verify_info = event_data.get('verify_info', None)
    if not isinstance(verify_info, dict):
        return ''
    verify_message = verify_info.get('verify_message', None)
    if isinstance(verify_message, str) and verify_message != '':
        return verify_message
    review_qa_list = verify_info.get('review_qa_list', None)
    if not isinstance(review_qa_list, list):
        return ''
    comment_lines = []
    for review_qa in review_qa_list:
        if not isinstance(review_qa, dict):
            continue
        question = review_qa.get('question', '')
        answer = review_qa.get('answer', '')
        comment_lines.append('%s: %s' % (str(question), str(answer)))
    return '\n'.join(comment_lines)


def _make_qq_join_request_flag(group_openid, member_openid, join_request_id):
    return json.dumps(
        {
            'group_openid': None if group_openid is None else str(group_openid),
            'member_openid': None if member_openid is None else str(member_openid),
            'join_request_id': (
                None if join_request_id is None else str(join_request_id)
            )
        },
        ensure_ascii=False,
        separators=(',', ':')
    )


def _parse_qq_join_request_flag(flag):
    if isinstance(flag, dict):
        flag_data = flag
    else:
        try:
            flag_data = json.loads(str(flag))
        except (TypeError, ValueError):
            return None
    if not isinstance(flag_data, dict):
        return None
    result = {}
    for field_name in ['group_openid', 'member_openid', 'join_request_id']:
        field_value = flag_data.get(field_name, None)
        if field_value is None or str(field_value) == '':
            return None
        result[field_name] = str(field_value)
    return result


def _build_incoming_message_obj(
    target_event,
    event_data,
    plugin_event_bot_hash,
    message_mode,
    strip_leading=False,
    strip_before_check=False
):
    message_content, face_data = _get_qq_message_content(event_data)
    structured_message_para = _get_qq_message_para(event_data, plugin_event_bot_hash)
    if strip_before_check and isinstance(message_content, str):
        message_content = message_content.lstrip(' ')
    is_picture = isinstance(structured_message_para, OlivOS.messageAPI.PARA.image)
    if structured_message_para is not None and not is_picture:
        message_obj = OlivOS.messageAPI.Message_templet(
            'olivos_para',
            [structured_message_para]
        )
    elif message_content is not None:
        if message_content != '':
            if strip_leading:
                message_content = message_content.lstrip(' ')
            message_obj = OlivOS.messageAPI.Message_templet(
                message_mode,
                message_content
            )
            message_obj.mode_rx = target_event.plugin_info['message_mode_rx']
            message_obj.data_raw = message_obj.data.copy()
        else:
            message_obj = OlivOS.messageAPI.Message_templet('olivos_para', [])
    else:
        message_obj = OlivOS.messageAPI.Message_templet('olivos_para', [])
    if is_picture:
        message_obj.data.append(structured_message_para)
        message_obj.data_raw.append(copy.deepcopy(structured_message_para))
    _append_qq_message_attachments(
        message_obj,
        event_data.get('attachments', None),
        face_data=face_data,
        skip=isinstance(structured_message_para, OlivOS.messageAPI.PARA.forward)
    )
    return message_obj, face_data


def _apply_incoming_message_payload(target_event, message_obj, event_data):
    target_event.data.message_sdk = message_obj
    target_event.data.message_id = str(event_data.get('id', ''))
    target_event.data.raw_message = message_obj
    target_event.data.raw_message_sdk = message_obj
    target_event.data.font = None


def _qq_user_fallback_name(user_id):
    # 平台没下发 username 时,下游插件(如 OlivaDiceCore 的 tUserName)会拿到空名字。
    # 这里按 openid 生成一个稳定的占位名,保证插件侧永远拿到非空用户名。
    # 占位名只用于展示,不写进用户缓存,真正昵称一到就会被覆盖。
    text = '' if user_id is None else str(user_id).strip()
    if text == '':
        return OlivOS.L10NAPI.t('QQ user')
    tail = ''.join(char for char in text if char.isalnum())[-6:]
    if tail == '':
        return OlivOS.L10NAPI.t('QQ user')
    return OlivOS.L10NAPI.t('QQ user%s') % tail


def _apply_incoming_sender(target_event, user_id, nickname, role='member', card=None):
    # nickname/name 只放全局昵称（QQ 用户名）。群名片单独放 card，
    # 避免插件把群名片当成用户全局名（如 OlivaDiceCore 的 tUserName 读 sender['name']）。
    user_id_text = str(user_id)
    # 缺 username 时补稳定占位名,别让插件拿到空用户名或占位词「用户」。
    if not _qq_nickname_usable(nickname):
        nickname = _qq_user_fallback_name(user_id_text)
    target_event.data.sender['user_id'] = user_id_text
    target_event.data.sender['nickname'] = nickname
    target_event.data.sender['id'] = user_id_text
    target_event.data.sender['name'] = nickname
    target_event.data.sender['sex'] = 'unknown'
    target_event.data.sender['age'] = 0
    target_event.data.sender['role'] = role
    if _qq_nickname_usable(card):
        target_event.data.sender['card'] = card.strip()


def _record_qq_pool_permission(bot_hash, chat_type, chat_id, allowed, timestamp):
    global _qq_pool_permission_floor
    if not isinstance(chat_id, str) or not chat_id or type(allowed) is not bool or timestamp <= 0:
        return
    key = (str(bot_hash), chat_type, chat_id)
    with sdkMsgidinfoLock:
        if allowed and timestamp <= _qq_pool_permission_floor:
            return
        old = _qq_pool_permissions.get(key)
        # 同一秒内无法确定开关事件顺序时，关闭优先。
        if old is not None and (timestamp < old[0] or (timestamp == old[0] and not old[1])):
            return
        _qq_pool_permissions[key] = (timestamp, allowed)
        _qq_pool_permissions.move_to_end(key)
        if len(_qq_pool_permissions) > _policy.sdkMsgidinfoMaxSize:
            _, (evicted_at, _) = _qq_pool_permissions.popitem(last=False)
            _qq_pool_permission_floor = max(_qq_pool_permission_floor, evicted_at)


def _track_qq_pool_permission_event(bot_hash, event_type, data):
    if not isinstance(data, dict):
        return
    if event_type in ('GROUP_MSG_RECEIVE', 'GROUP_MSG_REJECT', 'GROUP_DEL_ROBOT'):
        chat_type, chat_id = 'qq_group', data.get('group_openid')
    elif event_type in ('C2C_MSG_RECEIVE', 'C2C_MSG_REJECT', 'FRIEND_DEL', 'FRIEND_ADD'):
        chat_type, chat_id = 'qq_private', data.get('openid', data.get('user_openid'))
    else:
        return
    stamp = _parse_qq_message_timestamp(data.get('timestamp'), default=0)
    if chat_type == 'qq_private' and event_type in ('FRIEND_ADD', 'FRIEND_DEL') and isinstance(chat_id, str) and stamp:
        key = (str(bot_hash), chat_id)
        with sdkMsgidinfoLock:
            previous = _qq_friend_events.get(key, (0, True))
            available = event_type == 'FRIEND_ADD'
            if stamp > previous[0] or (stamp == previous[0] and not available):
                _qq_friend_events[key] = (stamp, available)
                _qq_friend_events.move_to_end(key)
                if not available:
                    _qq_passive_pool.discard_chat(str(bot_hash), chat_type, chat_id)
                if len(_qq_friend_events) > _policy.sdkMsgidinfoMaxSize:
                    _qq_friend_events.popitem(last=False)
        if available:
            return
    _record_qq_pool_permission(bot_hash, chat_type, chat_id, event_type.endswith('_RECEIVE'), stamp)


def _register_qq_passive_origin(bot_hash, chat_type, chat_id, data, author, sender_id, self_ids):
    msg_id = data.get('id')
    if (not isinstance(msg_id, str) or not msg_id or msg_id.startswith('REFIDX_')
            or not isinstance(chat_id, str) or not chat_id or not isinstance(sender_id, str)
            or not sender_id or sender_id in self_ids or author.get('bot') is True):
        return None
    stamp = _parse_qq_message_timestamp(data.get('timestamp'), default=0)
    if stamp <= 0:
        return None
    now = time.monotonic()
    age = max(0, time.time() - stamp)
    origin = (chat_type, chat_id, sender_id, now + _policy.sdkMsgidinfoTTL - age)
    key = (str(bot_hash), msg_id)
    with sdkMsgidinfoLock:
        if chat_type == 'qq_private' and not _qq_friend_events.get((key[0], chat_id), (0, True))[1]:
            return None
        seq_key = _qq_seq_origins.get(key)
        record = sdkMsgidinfo.get(seq_key)
        if record is not None:
            _remember_qq_seq_source(seq_key, record, (key, origin))
            origin = record['origin']
        if record is None or not (record.get('invalid') or record.get('exhausted')):
            _qq_passive_pool.add(key[0], *origin[:2], msg_id, origin[2], origin[3], now)
    if chat_type == 'qq_private' and age < _policy.sdkMsgidinfoTTL:
        _record_qq_pool_permission(bot_hash, chat_type, chat_id, author.get('allow_proactive_msg'), stamp)
    return origin


def _get_qq_passive_origin(bot_hash, msg_id, target_event=None):
    key = (str(bot_hash), str(msg_id))
    with sdkMsgidinfoLock:
        old = sdkMsgidinfo.get(_qq_seq_origins.get(key))
        if old is not None and 'origin' in old:
            return old['origin']
        event_source = getattr(target_event, '_qq_passive_source', None)
        if event_source is not None and event_source[0] == key:
            return event_source[1]
        origin = _qq_passive_pool.origin(*key, time.monotonic())
        if origin is not None:
            return origin
    with sdkRxMessageInfoLock:
        item = sdkRxMessageInfo.get(key)
        return item.get('passive_origin') if item is not None else None


def prune_qq_passive_pool():
    """由插件进程维护循环调用，与发信共享同一份内存。"""
    now = time.monotonic()
    with sdkMsgidinfoLock:
        _qq_passive_pool.prune(now)
        _prune_qq_msgidinfo(now)


def get_Event_from_SDK(target_event):
    target_event.base_info['time'] = target_event.sdk_event.base_info['time']
    target_event.base_info['self_id'] = str(target_event.sdk_event.base_info['self_id'])
    target_event.base_info['type'] = target_event.sdk_event.base_info['post_type']
    target_event.platform['sdk'] = target_event.sdk_event.platform['sdk']
    target_event.platform['platform'] = target_event.sdk_event.platform['platform']
    target_event.platform['model'] = target_event.sdk_event.platform['model']
    target_event.plugin_info['message_mode_rx'] = 'olivos_para'
    plugin_event_bot_hash = OlivOS.API.getBotHash(
        bot_id=target_event.base_info['self_id'],
        platform_sdk=target_event.platform['sdk'],
        platform_platform=target_event.platform['platform'],
        platform_model=target_event.platform['model']
    )
    payload_id = target_event.sdk_event.payload.data.id
    event_type = target_event.sdk_event.payload.data.t
    event_data = target_event.sdk_event.payload.data.d
    dedupe_keys = _get_qq_event_dedupe_keys(
        plugin_event_bot_hash,
        event_type,
        event_data,
        payload_id=payload_id
    )
    if _is_qq_event_duplicate(dedupe_keys):
        target_event.active = False
        return
    _track_qq_pool_permission_event(plugin_event_bot_hash, event_type, event_data)
    if event_type == 'INTERACTION_CREATE':
        received_at = time.monotonic()
        interaction_id, interaction_type, resolved = _get_qq_interaction_info(event_data)
        valid_button = interaction_id is not None and interaction_type == 11 and isinstance(resolved, dict)
        observation = {'received_at': received_at} if valid_button else None
        ack_scheduled = False
        # ACK 不等首次 Bot 查询或群身份补全，避免把查询延迟算进按钮时限。
        if interaction_id is not None and (valid_button or interaction_type == 12):
            ack_bot = bot_info_T(
                target_event.sdk_event.base_info['self_id'], target_event.sdk_event.base_info['token'],
                model=target_event.platform['model']
            )
            ack_scheduled = _interaction_ack_pool.submit(ack_bot, interaction_id, observation=observation)
            if not ack_scheduled and target_event.log_func is not None:
                target_event.log_func(3, OlivOS.L10NAPI.t(
                                             'OlivOS qqGuildv2SDK interaction ACK skipped: queue full or worker start failed',  # noqa: E501
                                             prefix=modelName), [(modelName, 'default')])
    if (isinstance(event_data, dict) and event_data.get('group_openid')
            and event_type not in ('GROUP_AT_MESSAGE_CREATE', 'GROUP_MESSAGE_CREATE',
                                   'GROUP_DEL_ROBOT', 'INTERACTION_CREATE')):
        _get_qq_group_self_open_id(
            plugin_event_bot_hash, event_data['group_openid'],
            bot_info_T(id=target_event.sdk_event.base_info['self_id'],
                       access_token=target_event.sdk_event.base_info['token'],
                       model=target_event.platform.get('model', 'default'))
        )
    if plugin_event_bot_hash not in sdkSelfInfo:
        tmp_bot_info = bot_info_T(
            target_event.sdk_event.base_info['self_id'],
            target_event.sdk_event.base_info['token']
        )
        api_msg_obj = API.getMe(tmp_bot_info)
        try:
            api_msg_obj.do_api('GET')
            api_res_json = json.loads(api_msg_obj.res)
            if (
                type(api_res_json) is dict
                and 'id' in api_res_json
                and 'username' in api_res_json
            ):
                sdkSelfInfo[plugin_event_bot_hash] = api_res_json
        except Exception:
            traceback.print_exc()
    if (
        plugin_event_bot_hash in sdkSelfInfo
        and type(sdkSelfInfo[plugin_event_bot_hash]) is dict
        and 'id' in sdkSelfInfo[plugin_event_bot_hash]
        and 'username' in sdkSelfInfo[plugin_event_bot_hash]
    ):
        sdkSubSelfInfo[plugin_event_bot_hash] = str(sdkSelfInfo[plugin_event_bot_hash]['id'])
    if target_event.sdk_event.payload.data.t == 'READY':
        target_event.active = False
        if (
            type(target_event.sdk_event.payload.data.d) is dict
            and 'user' in target_event.sdk_event.payload.data.d
            and type(target_event.sdk_event.payload.data.d['user']) is dict
        ):
            sdkSelfInfo[plugin_event_bot_hash] = target_event.sdk_event.payload.data.d['user']
    elif target_event.sdk_event.payload.data.t in [
        'GROUP_ADD_ROBOT',
        'GROUP_DEL_ROBOT'
    ]:
        event_data = target_event.sdk_event.payload.data.d
        operator_openid = str(event_data.get('op_member_openid', ''))
        flag_increase = target_event.sdk_event.payload.data.t == 'GROUP_ADD_ROBOT'
        if flag_increase and event_data.get('group_openid'):
            qqStore.touch_group(plugin_event_bot_hash, str(event_data['group_openid']))
            _clear_qq_group_suspect_state(plugin_event_bot_hash, event_data['group_openid'])
            _clear_qq_group_backoff_for_group(plugin_event_bot_hash, event_data['group_openid'])
        if not flag_increase:
            # 机器人退群/被移出群:清掉整个群的成员缓存(零成本)。
            _qq_group_member_cache_clear_group(
                plugin_event_bot_hash,
                event_data.get('group_openid', None)
            )
        _set_qq_group_member_event(
            target_event,
            event_data,
            flag_increase,
            operator_openid,
            target_event.base_info['self_id'],
            'invite' if flag_increase else 'kick_me'
        )
    elif target_event.sdk_event.payload.data.t in [
        'GROUP_MEMBER_ADD',
        'GROUP_MEMBER_REMOVE'
    ]:
        event_data = target_event.sdk_event.payload.data.d
        member_openid = str(event_data.get('member_openid', ''))
        flag_increase = target_event.sdk_event.payload.data.t == 'GROUP_MEMBER_ADD'
        tmp_group_openid = event_data.get('group_openid', None)
        if flag_increase:
            # Tier 1(1 QPM):入群事件只带 member_openid,先占位登记
            # (username=None 标记待补全),再后台调单成员接口补全。
            _qq_group_member_cache_record(
                plugin_event_bot_hash,
                tmp_group_openid,
                member_openid,
                union_openid=event_data.get('union_openid', None)
            )
            if (member_openid != '' and tmp_group_openid is not None
                    and not _check_qq_group_api_denied(plugin_event_bot_hash, 'group_member_info')):
                _enqueue_qq_group_tier1(
                    plugin_event_bot_hash,
                    bot_info_T(
                        id=target_event.sdk_event.base_info['self_id'],
                        access_token=target_event.sdk_event.base_info['token'],
                        model=target_event.platform.get('model', 'default')
                    ),
                    tmp_group_openid,
                    member_openid
                )
        else:
            # GROUP_MEMBER_REMOVE 直接删缓存即可,不需要补全(零成本)。
            _qq_group_member_cache_remove_member(
                plugin_event_bot_hash,
                tmp_group_openid,
                member_openid
            )
        _set_qq_group_member_event(
            target_event,
            event_data,
            flag_increase,
            member_openid,
            member_openid,
            'approve' if flag_increase else 'leave'
        )
    elif target_event.sdk_event.payload.data.t == 'GROUP_JOIN_REQUEST':
        group_openid = event_data.get('group_openid', None)
        member_openid = event_data.get('member_openid', None)
        join_request_id = event_data.get('join_request_id', None)
        if all(
            field_value is not None and str(field_value) != ''
            for field_value in [group_openid, member_openid, join_request_id]
        ):
            group_openid = str(group_openid)
            member_openid = str(member_openid)
            _register_qq_user_info(
                plugin_event_bot_hash,
                {
                    'member_openid': member_openid,
                    'union_openid': event_data.get('union_openid', None),
                    'username': event_data.get('username', None),
                    'bot': event_data.get('bot', None)
                },
                chat_type='qq_join_request',
                chat_id=group_openid
            )
            target_event.active = True
            target_event.plugin_info['func_type'] = 'group_add_request'
            target_event.data = target_event.group_add_request(
                group_openid,
                member_openid,
                _get_qq_join_request_comment(event_data)
            )
            target_event.data.flag = _make_qq_join_request_flag(
                group_openid,
                member_openid,
                join_request_id
            )
            target_event.data.extend = {
                'flag_from_qq': True,
                'flag_from_direct': False,
                'group_id': group_openid,
                'host_group_id': None,
                'qq_apply_source': event_data.get('apply_source', None),
                'qq_invited_by': event_data.get('invited_by', None),
                'qq_auto_approved': copy.deepcopy(
                    event_data.get('auto_approved', None)
                )
            }
    elif target_event.sdk_event.payload.data.t == 'FRIEND_ADD':
        user_openid = event_data.get('openid', None)
        if user_openid is not None and str(user_openid) != '':
            tmp_friend_user = {'user_openid': str(user_openid)}
            if isinstance(event_data.get('author', None), dict):
                tmp_friend_user.update(event_data['author'])
            _register_qq_user_info(
                plugin_event_bot_hash,
                tmp_friend_user,
                chat_type='qq_private',
                chat_id=str(user_openid)
            )
            target_event.active = True
            target_event.plugin_info['func_type'] = 'friend_add'
            target_event.data = target_event.friend_add(str(user_openid))
            target_event.data.extend = {
                'flag_from_qq': True,
                'flag_from_direct': True,
                'timestamp': event_data.get('timestamp', None),
                'qq_scene': event_data.get('scene', None),
                'qq_scene_param': event_data.get('scene_param', None),
                'qq_author': copy.deepcopy(event_data.get('author', None)),
                'qq_event_data': copy.deepcopy(event_data)
            }
    elif target_event.sdk_event.payload.data.t in [
        'GROUP_AT_MESSAGE_CREATE',
        'GROUP_MESSAGE_CREATE'
    ]:
        author = event_data.get('author', {})
        # 群 AT 事件会移除机器人自身的 @，但保留其后的前导空格。
        message_obj, face_data = _build_incoming_message_obj(
            target_event,
            event_data,
            plugin_event_bot_hash,
            'qqGuildv2_string',
            strip_before_check=(event_type == 'GROUP_AT_MESSAGE_CREATE')
        )
        if message_obj.active:
            # QQ 新版事件使用 group_openid/member_openid，保留旧字段作为兼容回退。
            group_openid = event_data.get(
                'group_openid',
                event_data.get('group_id', None)
            )
            if group_openid is not None and str(group_openid) != '':
                group_fields = {}
                union_group_openid = event_data.get('union_group_openid', None)
                if isinstance(union_group_openid, str) and union_group_openid.strip() != '':
                    group_fields['union_group_openid'] = union_group_openid.strip()
                qqStore.touch_group(
                    plugin_event_bot_hash, str(group_openid), **group_fields
                )
                _clear_qq_group_suspect_state(plugin_event_bot_hash, group_openid)
                tmp_bot_hash_str = str(plugin_event_bot_hash)
                if (
                    tmp_bot_hash_str not in sdkQQGroupCalibrationBotInfo
                    and not _check_qq_group_api_denied(tmp_bot_hash_str, 'group_member_list')
                ):
                    _register_qq_group_bot_for_calibration(
                        tmp_bot_hash_str,
                        bot_info_T(
                            id=target_event.sdk_event.base_info['self_id'],
                            access_token=target_event.sdk_event.base_info['token'],
                            model=target_event.platform.get('model', 'default')
                        )
                    )
            # 解析机器人自身 openid,供 mentions 回填时排除自身条目。
            sub_self_open_id = _get_qq_group_self_open_id(
                plugin_event_bot_hash,
                group_openid,
                bot_info_T(
                    id=target_event.sdk_event.base_info['self_id'],
                    access_token=target_event.sdk_event.base_info['token'],
                    model=target_event.platform.get('model', 'default')
                )
            )
            tmp_self_ids = {str(target_event.sdk_event.base_info['self_id'])}
            if plugin_event_bot_hash in sdkSubSelfInfo:
                tmp_self_ids.add(str(sdkSubSelfInfo[plugin_event_bot_hash]))
            if sub_self_open_id is not None:
                tmp_self_ids.add(str(sub_self_open_id))
            # 发送者与被 @ 用户进用户信息缓存(昵称/角色/union_openid 等)。
            # 角色仅在本条载荷明确携带时更新,缺省不得把缓存里的 admin/owner 冲成 member。
            tmp_author_role = author.get('member_role', None)
            if tmp_author_role not in ['member', 'admin', 'owner']:
                tmp_author_role = None
            _register_qq_user_info(
                plugin_event_bot_hash,
                author,
                role=tmp_author_role,
                chat_type='qq_group',
                chat_id=group_openid
            )
            _register_qq_user_info_from_mentions(
                plugin_event_bot_hash,
                event_data.get('mentions', None),
                chat_type='qq_group',
                chat_id=group_openid,
                exclude_ids=tmp_self_ids
            )
            _apply_qq_message_mentions(
                message_obj,
                event_data.get('mentions', None),
                self_ids=tmp_self_ids,
                flag_backfill=True,
                bot_hash=plugin_event_bot_hash
            )
            reference_message_id = _get_qq_reference_message_id(
                plugin_event_bot_hash,
                'qq_group',
                group_openid,
                event_data
            )
            _apply_qq_message_reference(message_obj, reference_message_id)
            member_openid = author.get(
                'member_openid',
                author.get('id', None)
            )
            target_event.active = True
            target_event.plugin_info['func_type'] = 'group_message'
            target_event.data = target_event.group_message(
                str(group_openid),
                str(member_openid),
                message_obj,
                'group'
            )
            _apply_incoming_message_payload(target_event, message_obj, event_data)
            _apply_incoming_sender(
                target_event,
                member_openid,
                _get_qq_author_name_cached(
                    plugin_event_bot_hash, author, member_openid
                ),
                _get_qq_sender_role(author),
                card=_get_qq_group_member_card(
                    plugin_event_bot_hash,
                    author,
                    event_data.get(
                        'group_openid', event_data.get('group_id', None)
                    ),
                    member_openid
                )
            )
            target_event.data.host_id = None
            target_event.data.extend['group_id'] = str(group_openid)
            target_event.data.extend['host_group_id'] = None
            target_event.data.extend['flag_from_direct'] = False
            target_event.data.extend['flag_from_qq'] = True
            target_event.data.extend['reply_msg_id'] = event_data.get('id', None)
            target_event.data.extend.update(
                _get_qq_message_event_extend(event_type, event_data, face_data)
            )
            _attach_qq_user_event_fields(
                target_event, author, member_openid, event_data, flag_group=True
            )
            if plugin_event_bot_hash in sdkSubSelfInfo:
                target_event.data.extend['sub_self_id'] = str(sdkSubSelfInfo[plugin_event_bot_hash])
            if sub_self_open_id is not None:
                target_event.data.extend['sub_self_open_id'] = sub_self_open_id
            if reference_message_id is not None:
                target_event.data.extend['qq_reference_message_id'] = str(reference_message_id)
            passive_origin = _register_qq_passive_origin(
                plugin_event_bot_hash, 'qq_group', group_openid, event_data, author, member_openid, tmp_self_ids
            )
            if passive_origin is not None:
                target_event._qq_passive_source = ((plugin_event_bot_hash, event_data['id']), passive_origin)
            _register_qq_rx_message(
                plugin_event_bot_hash,
                'qq_group',
                group_openid,
                event_data.get('id', None),
                message_obj=message_obj,
                raw_content=event_data.get('content', None),
                sender_id=member_openid,
                sender_name=target_event.data.sender['nickname'],
                timestamp=event_data.get('timestamp', None),
                msg_idx=_parse_qq_message_scene_ext(
                    event_data.get('message_scene', None)
                ).get('msg_idx', None),
                passive_origin=passive_origin
            )
    elif target_event.sdk_event.payload.data.t == 'C2C_MESSAGE_CREATE':
        author = event_data.get('author', {})
        message_obj, face_data = _build_incoming_message_obj(
            target_event,
            event_data,
            plugin_event_bot_hash,
            'qqGuildv2_string'
        )
        if message_obj.active:
            tmp_self_ids = {str(target_event.sdk_event.base_info['self_id'])}
            if plugin_event_bot_hash in sdkSubSelfInfo:
                tmp_self_ids.add(str(sdkSubSelfInfo[plugin_event_bot_hash]))
            # C2C 新版事件的用户标识为 author.user_openid。
            user_openid = author.get(
                'user_openid',
                author.get('id', None)
            )
            _register_qq_user_info(
                plugin_event_bot_hash,
                author,
                chat_type='qq_private',
                chat_id=user_openid
            )
            _register_qq_user_info_from_mentions(
                plugin_event_bot_hash,
                event_data.get('mentions', None),
                chat_type='qq_private',
                chat_id=user_openid
            )
            _apply_qq_message_mentions(
                message_obj,
                event_data.get('mentions', None),
                self_ids=tmp_self_ids,
                flag_backfill=True,
                bot_hash=plugin_event_bot_hash
            )
            reference_message_id = _get_qq_reference_message_id(
                plugin_event_bot_hash,
                'qq_private',
                user_openid,
                event_data
            )
            _apply_qq_message_reference(message_obj, reference_message_id)
            target_event.active = True
            target_event.plugin_info['func_type'] = 'private_message'
            target_event.data = target_event.private_message(
                str(user_openid),
                message_obj,
                'friend'
            )
            _apply_incoming_message_payload(target_event, message_obj, event_data)
            _apply_incoming_sender(
                target_event,
                user_openid,
                _get_qq_author_name_cached(
                    plugin_event_bot_hash, author, user_openid
                )
            )
            target_event.data.extend['flag_from_direct'] = True
            target_event.data.extend['flag_from_qq'] = True
            target_event.data.extend['reply_msg_id'] = event_data.get('id', None)
            target_event.data.extend.update(
                _get_qq_message_event_extend(event_type, event_data, face_data)
            )
            _attach_qq_user_event_fields(
                target_event, author, user_openid, event_data, flag_group=False
            )
            if plugin_event_bot_hash in sdkSubSelfInfo:
                target_event.data.extend['sub_self_id'] = str(sdkSubSelfInfo[plugin_event_bot_hash])
            if reference_message_id is not None:
                target_event.data.extend['qq_reference_message_id'] = str(reference_message_id)
            passive_origin = _register_qq_passive_origin(
                plugin_event_bot_hash, 'qq_private', user_openid, event_data, author, user_openid, tmp_self_ids
            )
            if passive_origin is not None:
                target_event._qq_passive_source = ((plugin_event_bot_hash, event_data['id']), passive_origin)
            _register_qq_rx_message(
                plugin_event_bot_hash,
                'qq_private',
                user_openid,
                event_data.get('id', None),
                message_obj=message_obj,
                raw_content=event_data.get('content', None),
                sender_id=user_openid,
                sender_name=target_event.data.sender['nickname'],
                timestamp=event_data.get('timestamp', None),
                msg_idx=_parse_qq_message_scene_ext(
                    event_data.get('message_scene', None)
                ).get('msg_idx', None),
                passive_origin=passive_origin
            )
    elif target_event.sdk_event.payload.data.t in [
        'MESSAGE_CREATE',
        'AT_MESSAGE_CREATE'
    ]:
        author = event_data.get('author', {})
        message_obj, face_data = _build_incoming_message_obj(
            target_event,
            event_data,
            plugin_event_bot_hash,
            'qqGuild_string',
            strip_leading=True
        )
        if message_obj.active:
            author_id = author.get('id', None)
            tmp_member_obj = event_data.get('member', None)
            tmp_author_role = None
            if isinstance(tmp_member_obj, dict) and isinstance(tmp_member_obj.get('roles', None), list):
                tmp_author_role = _get_qq_guild_sender_role(tmp_member_obj)
            _register_qq_user_info(
                plugin_event_bot_hash,
                author,
                role=tmp_author_role,
                chat_type='guild_channel',
                chat_id=event_data.get('channel_id', None)
            )
            _register_qq_user_info_from_mentions(
                plugin_event_bot_hash,
                event_data.get('mentions', None),
                chat_type='guild_channel',
                chat_id=event_data.get('channel_id', None)
            )
            _apply_qq_message_mentions(
                message_obj,
                event_data.get('mentions', None),
                bot_hash=plugin_event_bot_hash
            )
            # 频道消息直接携带 message_reference.message_id,与 OneBot reply 段对齐。
            reference_message_id = _get_qq_reference_message_id(
                plugin_event_bot_hash,
                'guild_channel',
                event_data.get('channel_id', None),
                event_data
            )
            _apply_qq_message_reference(message_obj, reference_message_id)
            target_event.active = True
            target_event.plugin_info['func_type'] = 'group_message'
            target_event.data = target_event.group_message(
                str(event_data.get('channel_id', '')),
                str(author_id),
                message_obj,
                'group'
            )
            _apply_incoming_message_payload(target_event, message_obj, event_data)
            _apply_incoming_sender(
                target_event,
                author_id,
                _get_qq_author_name(author),
                _get_qq_guild_sender_role(event_data.get('member', None))
            )
            target_event.data.host_id = event_data.get('guild_id', None)
            target_event.data.extend['group_id'] = str(event_data.get('channel_id', ''))
            target_event.data.extend['host_group_id'] = str(event_data.get('guild_id', ''))
            target_event.data.extend['flag_from_direct'] = False
            target_event.data.extend['flag_from_qq'] = False
            target_event.data.extend['reply_msg_id'] = event_data.get('id', None)
            target_event.data.extend.update(
                _get_qq_message_event_extend(event_type, event_data, face_data)
            )
            if plugin_event_bot_hash in sdkSubSelfInfo:
                target_event.data.extend['sub_self_id'] = str(sdkSubSelfInfo[plugin_event_bot_hash])
            if reference_message_id is not None:
                target_event.data.extend['qq_reference_message_id'] = str(reference_message_id)
            _register_qq_rx_message(
                plugin_event_bot_hash,
                'guild_channel',
                event_data.get('channel_id', None),
                event_data.get('id', None),
                message_obj=message_obj,
                raw_content=event_data.get('content', None),
                sender_id=author_id,
                sender_name=target_event.data.sender['nickname'],
                timestamp=event_data.get('timestamp', None),
                channel_id=event_data.get('channel_id', None)
            )
    elif target_event.sdk_event.payload.data.t == 'DIRECT_MESSAGE_CREATE':
        author = event_data.get('author', {})
        message_obj, face_data = _build_incoming_message_obj(
            target_event,
            event_data,
            plugin_event_bot_hash,
            'qqGuild_string',
            strip_leading=True
        )
        if message_obj.active:
            author_id = author.get('id', None)
            _register_qq_user_info(
                plugin_event_bot_hash,
                author,
                chat_type='guild_private',
                chat_id=event_data.get('channel_id', None)
            )
            _register_qq_user_info_from_mentions(
                plugin_event_bot_hash,
                event_data.get('mentions', None),
                chat_type='guild_private',
                chat_id=event_data.get('channel_id', None)
            )
            _apply_qq_message_mentions(
                message_obj,
                event_data.get('mentions', None),
                bot_hash=plugin_event_bot_hash
            )
            reference_message_id = _get_qq_reference_message_id(
                plugin_event_bot_hash,
                'guild_private',
                event_data.get('channel_id', None),
                event_data
            )
            _apply_qq_message_reference(message_obj, reference_message_id)
            target_event.active = True
            target_event.plugin_info['func_type'] = 'private_message'
            target_event.data = target_event.private_message(
                str(author_id),
                message_obj,
                'friend'
            )
            _apply_incoming_message_payload(target_event, message_obj, event_data)
            _apply_incoming_sender(
                target_event,
                author_id,
                _get_qq_author_name(author)
            )
            target_event.data.extend['group_id'] = str(event_data.get('channel_id', ''))
            target_event.data.extend['host_group_id'] = str(event_data.get('guild_id', ''))
            target_event.data.extend['flag_from_direct'] = True
            target_event.data.extend['flag_from_qq'] = False
            target_event.data.extend['reply_msg_id'] = event_data.get('id', None)
            target_event.data.extend.update(
                _get_qq_message_event_extend(event_type, event_data, face_data)
            )
            if plugin_event_bot_hash in sdkSubSelfInfo:
                target_event.data.extend['sub_self_id'] = str(sdkSubSelfInfo[plugin_event_bot_hash])
            if reference_message_id is not None:
                target_event.data.extend['qq_reference_message_id'] = str(reference_message_id)
            _register_qq_rx_message(
                plugin_event_bot_hash,
                'guild_private',
                event_data.get('channel_id', None),
                event_data.get('id', None),
                message_obj=message_obj,
                raw_content=event_data.get('content', None),
                sender_id=author_id,
                sender_name=target_event.data.sender['nickname'],
                timestamp=event_data.get('timestamp', None),
                channel_id=event_data.get('channel_id', None)
            )
    elif target_event.sdk_event.payload.data.t in [
        'GUILD_MEMBER_ADD',
        'GUILD_MEMBER_REMOVE'
    ]:
        # 频道成员进出 -> OlivOS group_member_increase/decrease(group/host 维度均取 guild_id)
        if not isinstance(event_data, dict):
            event_data = {}
        member_user = event_data.get('user', {})
        if not isinstance(member_user, dict):
            member_user = {}
        member_user_id = str(member_user.get('id', ''))
        member_guild_id = str(event_data.get('guild_id', ''))
        member_operator_id = str(event_data.get('op_user_id', '') or member_user_id)
        _register_qq_user_info(
            plugin_event_bot_hash,
            member_user,
            chat_type='guild',
            chat_id=member_guild_id
        )
        flag_increase = target_event.sdk_event.payload.data.t == 'GUILD_MEMBER_ADD'
        target_event.active = True
        if flag_increase:
            target_event.plugin_info['func_type'] = 'group_member_increase'
            target_event.data = target_event.group_member_increase(
                member_guild_id,
                member_operator_id,
                member_user_id,
                host_id=member_guild_id,
                action='approve'
            )
        else:
            target_event.plugin_info['func_type'] = 'group_member_decrease'
            target_event.data = target_event.group_member_decrease(
                member_guild_id,
                member_operator_id,
                member_user_id,
                host_id=member_guild_id,
                action='leave' if member_operator_id == member_user_id else 'kick'
            )
        target_event.data.extend = {
            'flag_from_qq': False,
            'host_group_id': member_guild_id,
            'qq_username': member_user.get('username', None),
            'qq_nick': event_data.get('nick', None),
            'qq_roles': copy.deepcopy(event_data.get('roles', None)),
            'qq_joined_at': event_data.get('joined_at', None)
        }
    elif target_event.sdk_event.payload.data.t in [
        'MESSAGE_DELETE',
        'PUBLIC_MESSAGE_DELETE'
    ]:
        # 频道消息撤回 -> OlivOS group_message_recall(group 维度取 channel_id)
        if not isinstance(event_data, dict):
            event_data = {}
        deleted_message = event_data.get('message', {})
        if not isinstance(deleted_message, dict):
            deleted_message = {}
        deleted_author = deleted_message.get('author', {})
        if not isinstance(deleted_author, dict):
            deleted_author = {}
        recall_op_user = event_data.get('op_user', {})
        if not isinstance(recall_op_user, dict):
            recall_op_user = {}
        recall_author_id = str(deleted_author.get('id', ''))
        recall_operator_id = str(recall_op_user.get('id', '') or recall_author_id)
        target_event.active = True
        target_event.plugin_info['func_type'] = 'group_message_recall'
        target_event.data = target_event.group_message_recall(
            str(deleted_message.get('channel_id', '')),
            recall_operator_id,
            recall_author_id,
            str(deleted_message.get('id', ''))
        )
        target_event.data.extend = {
            'flag_from_qq': False,
            'flag_from_direct': False,
            'host_group_id': str(deleted_message.get('guild_id', ''))
        }
    elif target_event.sdk_event.payload.data.t == 'DIRECT_MESSAGE_DELETE':
        # 频道私信撤回 -> OlivOS private_message_recall
        if not isinstance(event_data, dict):
            event_data = {}
        deleted_message = event_data.get('message', {})
        if not isinstance(deleted_message, dict):
            deleted_message = {}
        deleted_author = deleted_message.get('author', {})
        if not isinstance(deleted_author, dict):
            deleted_author = {}
        target_event.active = True
        target_event.plugin_info['func_type'] = 'private_message_recall'
        target_event.data = target_event.private_message_recall(
            str(deleted_author.get('id', '')),
            str(deleted_message.get('id', ''))
        )
        target_event.data.extend = {
            'flag_from_qq': False,
            'flag_from_direct': True,
            'host_group_id': str(deleted_message.get('guild_id', ''))
        }
    elif target_event.sdk_event.payload.data.t == 'INTERACTION_CREATE':
        target_event.active = False
        if valid_button:
            # 回调按钮走独立通知,不把 button_data 当成普通消息或指令解析。
            scene = event_data.get('scene', None)
            if scene not in ['group', 'c2c', 'guild']:
                chat_type = event_data.get('chat_type', None)
                if chat_type == 1:
                    scene = 'group'
                elif chat_type == 2:
                    scene = 'c2c'
                elif chat_type == 0 or event_data.get('channel_id', None):
                    scene = 'guild'
                elif event_data.get('group_openid', None):
                    scene = 'group'
                elif event_data.get('user_openid', None):
                    scene = 'c2c'
            user_id, group_id, host_id, chat_type, chat_id = None, None, None, None, None
            if scene == 'group':
                user_id = event_data.get('group_member_openid', None)
                group_id = event_data.get('group_openid', None)
                chat_type, chat_id = 'qq_group', group_id
            elif scene == 'c2c':
                user_id = event_data.get('user_openid', None)
                chat_type, chat_id = 'qq_private', user_id
            elif scene == 'guild':
                user_id = resolved.get('user_id', None)
                group_id = event_data.get('channel_id', None)
                host_id = event_data.get('guild_id', None)
                chat_type, chat_id = 'guild_channel', group_id
            target_event.active = True
            target_event.plugin_info['func_type'] = 'button_click'
            target_event.data = target_event.button_click(
                user_id,
                button_id=resolved.get('button_id', None),
                button_data=resolved.get('button_data', None),
                group_id=group_id,
                host_id=host_id,
                message_id=resolved.get('message_id', None)
            )
            payload_id = target_event.sdk_event.payload.data.id
            target_event.data.extend = {
                'flag_from_qq': scene in ['group', 'c2c'],
                'flag_from_direct': scene == 'c2c',
                'chat_type': chat_type,
                'chat_id': chat_id,
                'interaction_id': interaction_id,
                # 应答使用 d.id；群聊、单聊被动发信使用平台下发的完整外层 id。
                'event_id': (payload_id or None) if scene in ('group', 'c2c') else interaction_id,
                'qq_auto_ack': ack_scheduled,
                'qq_interaction_observation': observation
            }
        else:
            _record_unhandled_qq_event(
                plugin_event_bot_hash,
                'INTERACTION_CREATE',
                target_event.sdk_event.payload.data.id,
                event_data
            )
    elif target_event.sdk_event.payload.data.t in qqInternalEventTypes:
        # 其余对不上 OlivOS 标准事件的平台事件:解析后留在 SDK 层环形缓存
        target_event.active = False
        _record_unhandled_qq_event(
            plugin_event_bot_hash,
            target_event.sdk_event.payload.data.t,
            target_event.sdk_event.payload.data.id,
            event_data
        )

    event_id = target_event.sdk_event.payload.data.id
    if (
        target_event.active
        and hasattr(target_event.data, 'extend')
        and type(target_event.data.extend) is dict
    ):
        if event_type not in qqMessageEventTypes:
            target_event.data.extend.update(
                _get_qq_event_extend(event_type, event_data)
            )
        payload_data = target_event.sdk_event.payload.data
        target_event.data.extend.setdefault('qq_event_type', str(event_type))
        if payload_data.op is not None:
            target_event.data.extend['qq_payload_op'] = payload_data.op
        if payload_data.s is not None:
            target_event.data.extend['qq_payload_seq'] = payload_data.s
        if event_id is not None:
            target_event.data.extend.setdefault('event_id', str(event_id))
            target_event.data.extend['qq_payload_id'] = str(event_id)


def _qq_nickname_usable(value):
    return isinstance(value, str) and value.strip() not in ['', '用户', 'Nobody']


def _qq_user_avatar_url(appid, openid):
    # 官方返回的头像地址不入库。对外一律按 appid + openid 自己拼。
    if appid is None or openid is None:
        return None
    appid_text = str(appid).strip()
    openid_text = str(openid).strip()
    if appid_text in ['', '-1'] or openid_text in ['', '-1']:
        return None
    return 'https://q.qlogo.cn/qqapp/%s/%s/0' % (appid_text, openid_text)


def _get_qq_group_member_card(bot_hash, author, group_openid=None, fallback_user_id=None):
    # 只取群名片，不回落到 QQ 昵称：全局昵称由 _get_qq_author_name_cached 单独给。
    if isinstance(author, dict) and _qq_nickname_usable(author.get('member_nickname', None)):
        return author.get('member_nickname').strip()
    member_openid = None
    if isinstance(author, dict):
        member_openid = author.get('member_openid', author.get('id', None))
    if member_openid is None:
        member_openid = fallback_user_id
    if group_openid is None or member_openid is None:
        return None
    row = qqStore.get_member(bot_hash, group_openid, member_openid)
    if isinstance(row, dict) and _qq_nickname_usable(row.get('member_nickname', None)):
        return row.get('member_nickname').strip()
    return None


def _attach_qq_user_event_fields(target_event, author, openid, event_data=None, flag_group=False):
    extend = getattr(getattr(target_event, 'data', None), 'extend', None)
    if not isinstance(extend, dict):
        return
    appid = None
    base_info = getattr(target_event, 'base_info', None)
    if isinstance(base_info, dict):
        appid = base_info.get('self_id', None)
    if appid is None:
        appid = getattr(getattr(target_event, 'bot_info', None), 'id', None)
    avatar = _qq_user_avatar_url(appid, openid)
    if avatar is not None:
        extend['avatar'] = avatar
    if isinstance(author, dict) and isinstance(author.get('allow_proactive_msg', None), bool):
        extend['allow_proactive_msg'] = author['allow_proactive_msg']
    if flag_group and isinstance(event_data, dict):
        union_group = event_data.get('union_group_openid', None)
        if isinstance(union_group, str) and union_group.strip() != '':
            extend['union_group_openid'] = union_group.strip()


def _acquire_qq_user_info_rate():
    now = time.monotonic()
    with sdkQQUserInfoRateLock:
        history = sdkQQUserInfoRateHistory
        while history and now - history[0] >= _policy.qqUserInfoRateWindow:
            history.popleft()
        if len(history) >= _policy.qqUserInfoRateLimit:
            return False
        history.append(now)
        return True


def _log_qq_user_info_minor_mode(openid):
    # 同一个账号每日只提示一次,避免未成年模式的用户把日志刷满。
    now = time.monotonic()
    key = str(openid)
    with sdkQQUserInfoMinorLogLock:
        # 缺记录不能当 0：monotonic 从开机算起，新机器前 24 小时会被误判成「刚记过」。
        last = sdkQQUserInfoMinorLogged.get(key)
        if last is not None and now - last < _policy.USER_INFO_MINOR_LOG_INTERVAL:
            return
        sdkQQUserInfoMinorLogged[key] = now
    proc = getattr(OlivOS.pluginAPI, 'gProc', None)
    log_func = getattr(proc, 'log', None)
    if callable(log_func):
        log_func(1, OlivOS.L10NAPI.t('Get user basic info returned 40011033 (minor mode); treated as missing data'),
                 [(modelName, 'default')])


def _qq_user_info_code(raw_obj):
    api_code, _ = _extract_qq_api_codes(raw_obj)
    return api_code


def _fetch_qq_user_basic_info(target_event, openid):
    # GET /v2/users/{openid}/info。失败、非好友、被限流都当 miss，不编数据。
    # 响应里的 avatar 故意不读。
    if openid is None or str(openid).strip() in ['', '-1'] or API is None:
        return None
    if not _acquire_qq_user_info_rate():
        return None
    try:
        bot_info = get_SDK_bot_info_from_Event(target_event)
        api_obj = API.getQQUserInfo(bot_info)
        api_obj.metadata.openid = str(openid)
        api_obj.do_api('GET')
    except Exception:
        return None
    raw_obj = None
    if api_obj.res is not None:
        try:
            raw_obj = json.loads(api_obj.res)
        except (TypeError, ValueError):
            raw_obj = None
    if not isinstance(raw_obj, dict):
        return None
    _, api_codes = _extract_qq_api_codes(raw_obj)
    flag_success = (
        api_obj.res_code is not None
        and 200 <= api_obj.res_code < 300
        and all(code_val == 0 for code_val in api_codes)
    )
    if not flag_success or qqUserInfoNoFriendCode in api_codes:
        if bool(api_codes & qqUserInfoMinorModeCodes):
            # 未成年人模式下平台不返回用户资料。这是账号自身状态,换接口也没用,
            # 只按 miss 处理:不进缓存、不编数据,调用方回落到事件里的昵称。
            _log_qq_user_info_minor_mode(openid)
        return None
    body = raw_obj
    if not _qq_nickname_usable(body.get('username', None)) and isinstance(body.get('data', None), dict):
        body = body['data']
    result = {}
    if _qq_nickname_usable(body.get('username', None)):
        result['username'] = body.get('username').strip()
    union_openid = body.get('union_openid', None)
    if isinstance(union_openid, str) and union_openid.strip() != '':
        result['union_openid'] = union_openid.strip()
    if isinstance(body.get('allow_proactive_msg', None), bool):
        result['allow_proactive_msg'] = body['allow_proactive_msg']
    return result


def _apply_qq_user_basic_info(bot_hash, user_id, fetched):
    if not isinstance(fetched, dict) or len(fetched) == 0:
        return None
    payload = {'id': str(user_id)}
    if _qq_nickname_usable(fetched.get('username', None)):
        payload['username'] = fetched['username']
    if fetched.get('union_openid', None):
        payload['union_openid'] = fetched['union_openid']
    if isinstance(fetched.get('allow_proactive_msg', None), bool):
        payload['allow_proactive_msg'] = fetched['allow_proactive_msg']
    return _register_qq_user_info(bot_hash, payload)


def _take_qq_group_member_profile(target_event, group_id, user_id):
    # 群成员详情未开放时，请求入口会把 11253 记在当前 bot 内存里，这里直接跳过。
    # 其它失败不当成永久禁用，交给调用方改打获取用户基本信息。
    if group_id is None or str(group_id) == '' or user_id is None or str(user_id) == '':
        return None
    if _check_qq_group_api_denied(target_event.bot_info.hash, 'group_member_info') or event_action is None:
        return None
    raw_result = event_action._request_qq_group_member_info(
        target_event, group_id, user_id
    )
    if not isinstance(raw_result, dict) or not raw_result.get('active', False):
        return None
    response = event_action._raw_response(raw_result)
    if not isinstance(response, dict) or not _qq_nickname_usable(response.get('username', None)):
        return None
    member_role = response.get('member_role', None)
    if member_role not in ['member', 'admin', 'owner']:
        member_role = None
    username = response.get('username').strip()
    _register_qq_user_info(
        target_event.bot_info.hash,
        {
            'member_openid': response.get('member_openid', user_id),
            'username': username,
            'bot': response.get('bot', None),
            'joined_at': response.get('joined_at', None),
            'union_openid': response.get('union_openid', None),
            'member_nickname': response.get('member_nickname', None)
        },
        role=member_role,
        chat_type='qq_group',
        chat_id=str(group_id),
        source='api'
    )
    return {
        'name': username,
        'member_openid': str(response.get('member_openid', user_id)),
        'union_openid': response.get('union_openid', None),
        'role': member_role
    }


def _ensure_qq_user_basic_info(target_event, user_id, no_cache=False):
    # 只有无缓存、缓存没有昵称、或调用方强制不走缓存时才打接口。缺头像不因此打。
    bot_hash = target_event.bot_info.hash
    record = None if no_cache else _get_qq_user_info(bot_hash, user_id)
    need_fetch = (
        no_cache
        or record is None
        or not _qq_nickname_usable(record.get('name', None))
    )
    fetched = None
    if need_fetch:
        fetched = _fetch_qq_user_basic_info(target_event, user_id)
        if isinstance(fetched, dict) and len(fetched) > 0:
            _apply_qq_user_basic_info(bot_hash, user_id, fetched)
            if not no_cache:
                record = _get_qq_user_info(bot_hash, user_id)
    return record, fetched


def _fill_qq_stranger_result(res_data, target_event, user_id, record, fetched, no_cache):
    appid = getattr(getattr(target_event, 'bot_info', None), 'id', None)
    avatar = _qq_user_avatar_url(appid, user_id)
    if user_id is not None and str(user_id) != '':
        res_data['data']['id'] = str(user_id)
    if avatar is not None:
        res_data['data']['avatar'] = avatar
        res_data['active'] = True
    source = fetched if no_cache else record
    name = None
    if no_cache:
        if isinstance(fetched, dict) and _qq_nickname_usable(fetched.get('username', None)):
            name = fetched['username']
    elif record is not None and _qq_nickname_usable(record.get('name', None)):
        name = record.get('name')
    if name is not None:
        res_data['active'] = True
        res_data['data']['name'] = name
    if not no_cache and record is not None:
        for extra_key in [
            'member_openid', 'user_openid', 'union_openid',
            'union_user_account', 'role', 'chat_type', 'chat_id', 'time'
        ]:
            res_data['data'][extra_key] = record.get(extra_key, None)
        allow_flag = record.get('allow_proactive_msg', None)
    elif isinstance(fetched, dict):
        allow_flag = fetched.get('allow_proactive_msg', None)
        if fetched.get('union_openid', None):
            res_data['data']['union_openid'] = fetched['union_openid']
    else:
        allow_flag = None
    if isinstance(allow_flag, bool):
        res_data['data']['allow_proactive_msg'] = allow_flag
    return source


def _get_qq_passive_scope(target_event, chat_type, chat_id, msg_id):
    """确定 msg_id 被动回复的计数会话。

    平台 2026-11-17 起允许把群消息的 msg_id 传给发单聊消息接口，私聊回复该消息的
    发送者，且与群内回复共用同一个 msg_id 的次数上限。所以计数范围要跟着 msg_id
    的来处走，不能跟着本次发送的目标会话走。
    """
    bot_hash = str(getattr(getattr(target_event, 'bot_info', None), 'hash', ''))
    passive_origin = _get_qq_passive_origin(bot_hash, msg_id, target_event)
    if passive_origin is not None:
        return passive_origin[:2]
    origin = _get_qq_rx_message(bot_hash, msg_id)
    if isinstance(origin, dict):
        origin_chat_type = origin.get('chat_type', None)
        origin_chat_id = origin.get('chat_id', None)
        if (
            origin_chat_type in ['qq_group', 'qq_private']
            and origin_chat_id is not None
            and str(origin_chat_id) != ''
        ):
            return str(origin_chat_type), str(origin_chat_id)
    return str(chat_type), str(chat_id)


def _get_qq_passive_max_seq(scope_chat_type):
    """msg_seq 的基础上限：单聊 4 次，群聊按普通成员的 5 次起步。"""
    if scope_chat_type == 'qq_private':
        return _policy.qqPrivatePassiveLimit
    return _policy.qqGroupPassiveLimitStandard


class _QQPassiveRoute:
    """一次逻辑发送共用候选快照、当前凭据与主动切换状态。"""

    def __init__(self, event, chat_type, chat_id, msg_id):
        self.event = event
        self.bot_hash = str(event.bot_info.hash)
        self.chat_type = chat_type
        self.chat_id = chat_id
        self.initial_id = self.msg_id = None if msg_id is None else str(msg_id)
        self.candidates = None
        self.deadline = None
        self.is_active = False
        self.first_failure = None
        origin = (_get_qq_passive_origin(self.bot_hash, self.initial_id, event)
                  if self.initial_id is not None else None)
        # 仅有仍有效、可归属的直接回复才不要求主动推送授权。
        self.allow_ungranted_pool = origin is not None and origin[3] > time.monotonic() and (
            origin[:2] == (chat_type, chat_id)
            or (origin[0] == 'qq_group' and chat_type == 'qq_private' and origin[2] == chat_id)
        )

    def _get_candidates(self):
        if self.candidates is None:
            with sdkMsgidinfoLock:
                if self.chat_type == 'qq_private' and not _qq_friend_events.get(
                    (self.bot_hash, self.chat_id), (0, True)
                )[1]:
                    self.candidates = deque()
                    return self.candidates
                allowed = _qq_pool_permissions.get((self.bot_hash, self.chat_type, self.chat_id), (0, False))[1]
                ids = (_qq_passive_pool.candidates(self.bot_hash, self.chat_type, self.chat_id, time.monotonic())
                       if self.allow_ungranted_pool or allowed else ())
            self.candidates = deque(candidate for candidate in ids if candidate != self.initial_id)
        return self.candidates

    def has_alternatives(self):
        return bool(self._get_candidates())

    def send(self, api_obj):
        if self.deadline is None:
            self.deadline = time.monotonic() + _policy.QQ_PASSIVE_POOL_TIMEOUT
            self._get_candidates()
        while time.monotonic() < self.deadline:
            if self.msg_id is None and not self.is_active:
                candidates = self._get_candidates()
                self.msg_id = candidates.popleft() if candidates else None
                self.is_active = self.msg_id is None
            event_action._clear_qq_passive_message(api_obj)
            from_pool = self.msg_id is not None and self.msg_id != self.initial_id
            result = event_action._prepare_qq_passive_message(
                self.event, api_obj, self.chat_type, self.chat_id, self.msg_id, None,
                require_candidate=from_pool, require_permission=from_pool and not self.allow_ungranted_pool
            )
            if result is None:
                if time.monotonic() >= self.deadline:
                    break
                api_obj._qq_send_deadline = self.deadline
                api_obj.do_api()
                result = event_action._make_api_result(self.event, api_obj, self.chat_type, self.chat_id, 'send')
                if not event_action._should_fallback_qq_passive(result, self.msg_id, None):
                    result['data']['qq_delivery'] = 'active' if self.is_active else 'passive'
                    if self.first_failure is not None and self.is_active:
                        reply_id, failure, reason = self.first_failure
                        result['data']['passive_fallback'] = {
                            'attempted': True, 'reply_type': 'msg_id', 'reply_id': reply_id,
                            'reason': reason, 'passive_result': failure
                        }
                        self.first_failure = None
                    return result
                self._discard_rejected()
                reason = 'platform_rejected_passive_reply'
            elif result['data']['error'] in qqLocalPassiveFallbackErrors:
                reason = 'local_passive_reply_count_exceeded'
            else:
                return result
            if self.first_failure is None:
                self.first_failure = (self.msg_id, result, reason)
            self.msg_id = None
        return event_action._make_local_result(
            self.chat_type, self.chat_id, 'send', 'QQ message send deadline exceeded'
        )

    def _discard_rejected(self):
        key = (self.bot_hash, self.msg_id)
        with sdkMsgidinfoLock:
            # 迟到的来源登记能补充作用域，但不更换首次分配的计数键。
            record = sdkMsgidinfo.get(_qq_seq_origins.get(key))
            if record is not None:
                record['invalid'] = True
            _qq_passive_pool.discard(*key)


class event_action_common(object):
    def _normalize_outgoing_message(target_event, message):
        if isinstance(message, OlivOS.messageAPI.Message_templet):
            return message
        message_mode = target_event.plugin_info.get(
            'message_mode_tx',
            OlivOS.infoAPI.OlivOS_message_mode_tx_unity
        )
        if type(message) is list:
            if all(
                isinstance(message_item, OlivOS.messageAPI.PARA_templet)
                for message_item in message
            ):
                return OlivOS.messageAPI.Message_templet('olivos_para', message)
            return OlivOS.messageAPI.Message_templet('olivos_para', [])
        if type(message) not in [str, list]:
            message = str(message)
        return OlivOS.messageAPI.Message_templet(message_mode, message)

    def _get_message_reference_id(message):
        for message_this in message.data:
            if not isinstance(message_this, OlivOS.messageAPI.PARA.reply):
                continue
            message_id = message_this.data.get('id', None)
            if message_id is not None and str(message_id) != '':
                return str(message_id)
        return None

    def _get_reply_seq_key(target_event, chat_type, chat_id, msg_id):
        return '|'.join([
            str(target_event.bot_info.hash),
            str(chat_type),
            str(chat_id),
            str(msg_id)
        ])

    def _resolve_qq_passive_ids(
        target_event,
        chat_type,
        chat_id,
        msg_id=None,
        event_id=None
    ):
        """仅为同一 QQ 会话自动复用官方允许的被动回复标识。"""
        if msg_id is not None or event_id is not None:
            return msg_id, event_id
        target_data = getattr(target_event, 'data', None)
        extend_data = getattr(target_data, 'extend', None)
        if not isinstance(extend_data, dict) or not extend_data.get('flag_from_qq', False):
            return None, None

        passive_disabled = extend_data.get('qq_passive_reply_disabled', None)
        if passive_disabled is True:
            return None, None
        if (
            isinstance(passive_disabled, dict)
            and passive_disabled.get('chat_type', None) == str(chat_type)
            and passive_disabled.get('chat_id', None) == str(chat_id)
        ):
            return None, None

        flag_direct = extend_data.get('flag_from_direct', False)
        if chat_type == 'qq_private' and flag_direct:
            source_chat_id = getattr(target_data, 'user_id', None)
        elif chat_type == 'qq_group' and not flag_direct:
            source_chat_id = getattr(target_data, 'group_id', None)
        elif chat_type == 'qq_private' and not flag_direct:
            # 群消息私聊回复（2026-11-17 起）：群消息的 msg_id 也可以用于发单聊消息，
            # 私聊回复该群消息的发送者；要求目标就是这条消息的发送者本人。
            source_chat_id = getattr(target_data, 'user_id', None)
        else:
            return None, None
        if source_chat_id is None or str(source_chat_id) != str(chat_id):
            return None, None

        event_type = extend_data.get('qq_event_type', None)
        if event_type in qqEventReplyTypes.get(chat_type, set()):
            source_event_id = extend_data.get('event_id', None)
            if source_event_id is not None and str(source_event_id) != '':
                return None, str(source_event_id)
            return None, None

        # 兼容旧事件对象：未知事件类型时只沿用原有的 msg_id 被动回复。
        if event_type is None or event_type in qqMessageEventTypes:
            source_msg_id = extend_data.get('reply_msg_id', None)
            if source_msg_id is not None and str(source_msg_id) != '':
                return str(source_msg_id), None
        return None, None

    def _prepare_qq_passive_message(
        target_event,
        api_obj,
        chat_type,
        chat_id,
        msg_id,
        event_id,
        require_candidate=False,
        require_permission=False
    ):
        api_obj.data.msg_id = None if msg_id is None else str(msg_id)
        api_obj.data.event_id = None if event_id is None else str(event_id)
        if msg_id is not None and chat_type in ['qq_group', 'qq_private']:
            bot_hash = str(target_event.bot_info.hash)
            msg_id, chat_id = str(msg_id), str(chat_id)
            key = (bot_hash, msg_id)
            origin = _get_qq_passive_origin(*key, target_event=target_event)
            if origin is not None:
                scope_chat_type, scope_chat_id, sender_id, _ = origin
                if (origin[:2] != (chat_type, chat_id)
                        and not (scope_chat_type == 'qq_group' and chat_type == 'qq_private'
                                 and sender_id == chat_id)):
                    return event_action._make_local_result(
                        chat_type, chat_id, 'send', 'passive reply message belongs to another conversation'
                    )
            else:
                scope_chat_type, scope_chat_id = _get_qq_passive_scope(target_event, chat_type, chat_id, msg_id)
            reply_seq_key = event_action._get_reply_seq_key(target_event, scope_chat_type, scope_chat_id, msg_id)
            max_seq = _get_qq_passive_max_seq(scope_chat_type)

            def reserve(limit, confirmed):
                with sdkMsgidinfoLock:
                    now = time.monotonic()
                    if chat_type == 'qq_private' and not _qq_friend_events.get((bot_hash, chat_id), (0, True))[1]:
                        return -2
                    if require_permission and not _qq_pool_permissions.get(
                        (bot_hash, chat_type, chat_id), (0, False)
                    )[1]:
                        return -1
                    seq_key = _qq_seq_origins.get(key, reply_seq_key)
                    old = sdkMsgidinfo.get(seq_key, {})
                    if (old.get('invalid') or (origin is not None and origin[3] <= now)
                            or (require_candidate and _qq_passive_pool.origin(*key, now) is None)):
                        return -1
                    seq = get_msgid(seq_key, max_seq=limit, source=(key, origin))
                    if confirmed and (seq is None or seq == limit):
                        sdkMsgidinfo[seq_key]['exhausted'] = True
                        _qq_passive_pool.discard(*key)
                    return seq

            msg_seq = reserve(max_seq, scope_chat_type == 'qq_private')
            if scope_chat_type == 'qq_group' and msg_seq in (None, max_seq):
                if msg_seq is None:
                    limit = _get_qq_group_passive_limit(
                        bot_hash, scope_chat_id, get_SDK_bot_info_from_Event(target_event)
                    )
                    with sdkGroupPassiveLimitLock:
                        cached = sdkGroupPassiveLimitInfo.get((bot_hash, scope_chat_id), {})
                    known_member = (cached.get('member_role') == 'member'
                                    and time.monotonic() - cached['cached_at'] < _policy.sdkGroupPassiveLimitTTL)
                    msg_seq = reserve(limit, limit > max_seq or known_member)
                else:
                    with sdkGroupPassiveLimitLock:
                        cached = sdkGroupPassiveLimitInfo.get((bot_hash, scope_chat_id), {})
                    if (cached.get('member_role') == 'member'
                            and time.monotonic() - cached['cached_at'] < _policy.sdkGroupPassiveLimitTTL):
                        with sdkMsgidinfoLock:
                            seq_key = _qq_seq_origins.get(key, reply_seq_key)
                            if seq_key in sdkMsgidinfo:
                                sdkMsgidinfo[seq_key]['exhausted'] = True
                            _qq_passive_pool.discard(*key)
            if msg_seq == -2:
                error = 'passive reply requires the QQ friendship to be active'
            elif msg_seq == -1:
                error = 'passive reply no longer available'
            elif msg_seq == 0:
                error = 'passive reply sequence cache is full'
            elif msg_seq is None:
                error = 'passive reply count exceeded'
            else:
                api_obj.data.msg_seq = msg_seq
                return None
            res_data = event_action._make_local_result(chat_type, chat_id, 'send', error)
            res_data['data']['reply_msg_id'] = str(msg_id)
            return res_data
        if event_id is not None and chat_type in ['qq_group', 'qq_private']:
            reply_count = use_eventid(
                event_action._get_reply_seq_key(target_event, chat_type, chat_id, event_id),
                max_count=_policy.QQ_EVENT_REPLY_LIMITS[chat_type],
                ttl=_policy.sdkEventidinfoTTL
            )
            if reply_count == 0:
                error = 'passive event reply cache is full'
            elif reply_count is None:
                error = 'passive event reply count exceeded'
            else:
                return None
            res_data = event_action._make_local_result(chat_type, chat_id, 'send', error)
            res_data['data']['reply_event_id'] = str(event_id)
            return res_data
        return None

    def _make_local_result(chat_type, chat_id, operation, error, message_id=None):
        res_data = OlivOS.contentAPI.api_result_data_template.universal_result()
        res_data['data'].update({
            'chat_type': str(chat_type),
            'chat_id': None if chat_id is None else str(chat_id),
            'operation': str(operation),
            'message_id': None if message_id is None else str(message_id),
            'http_status': None,
            'error_code': None,
            'code': None,
            'error': str(error),
            'response': None
        })
        return res_data

    def _get_api_error_code(raw_obj):
        if type(raw_obj) is not dict:
            return None
        api_code = raw_obj.get('err_code', None)
        if api_code is None:
            api_code = raw_obj.get('code', None)
        if isinstance(api_code, str):
            try:
                api_code = int(api_code.strip())
            except (TypeError, ValueError):
                pass
        return api_code

    def _is_api_async_accepted(operation, http_status, api_code):
        return (
            operation == 'send'
            and http_status in [201, 202]
            and api_code in qqAsyncAcceptedCodes
        )

    def _make_api_result(
        target_event,
        api_obj,
        chat_type,
        chat_id,
        operation,
        fallback_message_id=None
    ):
        res_data = OlivOS.contentAPI.api_result_data_template.universal_result()
        raw_obj = init_api_json(api_obj.res)
        api_code = event_action._get_api_error_code(raw_obj)
        # code 保留平台原始短码(如 11255)，与 error_code(优先 8 位 err_code)并存，
        # 两者在部分场景一致(40064010)、部分场景不同(11255 / 40011028)。
        api_short_code = (
            _parse_qq_api_code_value(raw_obj.get('code', None))
            if type(raw_obj) is dict else None
        )
        if operation == 'delete' and chat_type in ['qq_group', 'qq_private']:
            # QQ 群/C2C 撤回文档明确以 HTTP 200 表示成功，响应体可为空。
            flag_http_success = api_obj.res_code == 200
        else:
            flag_http_success = (
                api_obj.res_code is not None
                and 200 <= api_obj.res_code < 300
            )
        flag_async_accepted = event_action._is_api_async_accepted(
            operation,
            api_obj.res_code,
            api_code
        )
        flag_success = flag_http_success and (
            api_code in [None, 0]
            or flag_async_accepted
        )
        message_id = fallback_message_id
        timestamp = None
        error_message = None
        message_ref_idx = None
        if type(raw_obj) is dict:
            message_id = raw_obj.get('id', message_id)
            timestamp = raw_obj.get('timestamp', None)
            error_message = raw_obj.get('message', raw_obj.get('msg', None))
            if type(raw_obj.get('ext_info', None)) is dict:
                message_ref_idx = raw_obj['ext_info'].get('ref_idx', None)
            if type(raw_obj.get('data', None)) is dict:
                message_id = raw_obj['data'].get('id', message_id)
                timestamp = raw_obj['data'].get('timestamp', timestamp)
                if type(raw_obj['data'].get('ext_info', None)) is dict:
                    message_ref_idx = raw_obj['data']['ext_info'].get(
                        'ref_idx',
                        message_ref_idx
                    )
        # 错误或异步审核响应中的 id 可能是请求/追踪标识，不得冒充消息 ID。
        if flag_async_accepted:
            message_id = None
        elif not flag_success:
            if operation == 'send':
                message_id = None
            elif fallback_message_id is not None:
                message_id = fallback_message_id
        res_data['active'] = flag_success
        res_data['data'].update({
            'chat_type': str(chat_type),
            'chat_id': None if chat_id is None else str(chat_id),
            'operation': str(operation),
            'message_id': None if message_id is None else str(message_id),
            'timestamp': timestamp,
            'http_status': api_obj.res_code,
            'error_code': api_code,
            'code': api_short_code,
            'error': None if flag_success else error_message,
            'pending_review': flag_async_accepted,
            'response': raw_obj if raw_obj is not None else api_obj.res
        })
        if operation == 'send' and chat_type in ('qq_group', 'qq_private'):
            blocked = getattr(api_obj, '_qq_proactive_blocked', None)
            if blocked is not None:
                scope, retry_after = blocked
                res_data['data'].update({
                    'error': OlivOS.L10NAPI.t('QQ active message reached local send limit'),
                    'rate_limited': True,
                    'rate_limit_scope': scope,
                    'retry_after': retry_after,
                })
            elif api_code == _policy.QQ_PROACTIVE_RATE_ERROR:
                res_data['data']['rate_limited'] = True
            extend = getattr(getattr(target_event, 'data', None), 'extend', {})
            observation = extend.get('qq_interaction_observation') if isinstance(extend, dict) else None
            event_id = getattr(getattr(api_obj, 'data', None), 'event_id', None)
            if observation is not None and event_id is not None:
                payload_id = extend.get('qq_payload_id')
                ack = observation.get('ack_result')
                diagnostic = {
                    'event_id_matches_body': event_id == extend.get('interaction_id'),
                    'event_id_matches_envelope': payload_id is not None and event_id == payload_id,
                    'envelope_prefixed': isinstance(payload_id, str) and payload_id.startswith('INTERACTION_CREATE:'),
                    'ack_queued': extend.get('qq_auto_ack'),
                    'ack_queue_expired': observation.get('ack_queue_expired', False),
                    'ack_http_status': None if ack is None or ack[1] is None else ack[1][0],
                    'ack_error_code': ack[1][1] if ack and ack[1] and type(ack[1][1]) is int else None,
                    'ack_finished_ms': None if ack is None else round((ack[0] - observation['received_at']) * 1000),
                    'send_elapsed_ms': round((time.monotonic() - observation['received_at']) * 1000)
                }
                res_data['data']['interaction_delivery'] = diagnostic
                event_action._log_qq_send_retry(
                    target_event, chat_type, chat_id,
                    OlivOS.L10NAPI.t('Button passive send HTTP=%s code=%s %s') % (
                        api_obj.res_code, api_code if type(api_code) is int else None, diagnostic
                    ),
                    level=2 if flag_success else 3
                )
        if flag_success and operation == 'send' and message_id is not None:
            # 机器人自己发出的消息也进内容缓存:
            # 频道内用户引用机器人消息时,get_msg 凭该缓存取回内容。
            sent_sender_name = None
            sent_self_info = sdkSelfInfo.get(target_event.bot_info.hash, None)
            if isinstance(sent_self_info, dict):
                sent_sender_name = sent_self_info.get('username', None)
            _register_qq_rx_message(
                target_event.bot_info.hash,
                chat_type,
                chat_id,
                message_id,
                content=getattr(api_obj.data, 'content', None),
                raw_content=getattr(api_obj.data, 'content', None),
                sender_id=str(target_event.bot_info.id),
                sender_name=sent_sender_name,
                timestamp=timestamp,
                channel_id=str(chat_id) if chat_type == 'guild_channel' else None,
                msg_idx=message_ref_idx
            )
        return res_data

    def _get_qq_passive_reply_info(msg_id, event_id):
        if event_id is not None:
            return 'event_id', str(event_id)
        if msg_id is not None:
            return 'msg_id', str(msg_id)
        return None, None

    def _clear_qq_passive_message(api_obj):
        for data_key in ['msg_id', 'event_id', 'msg_seq']:
            if hasattr(api_obj.data, data_key):
                setattr(api_obj.data, data_key, None)

    def _disable_qq_passive_reply(target_event, chat_type, chat_id):
        target_data = getattr(target_event, 'data', None)
        extend_data = getattr(target_data, 'extend', None)
        if isinstance(extend_data, dict):
            extend_data['qq_passive_reply_disabled'] = {
                'chat_type': str(chat_type),
                'chat_id': str(chat_id)
            }

    def _should_fallback_qq_passive(passive_result, msg_id, event_id):
        if passive_result.get('active', False):
            return False
        http_status = passive_result.get('data', {}).get('http_status', None)
        if (
            type(http_status) is not int
            or http_status < 400
            or http_status >= 500
            or http_status in (408, 429)
        ):
            return False
        reply_type, _ = event_action._get_qq_passive_reply_info(msg_id, event_id)
        if reply_type is None:
            return False
        error_code = passive_result.get('data', {}).get('error_code', None)
        return error_code in qqPassiveFallbackErrorCodes[reply_type]

    def _retry_qq_message_as_active(
        target_event,
        api_obj,
        chat_type,
        chat_id,
        msg_id,
        event_id,
        passive_result,
        reason
    ):
        reply_type, reply_id = event_action._get_qq_passive_reply_info(
            msg_id,
            event_id
        )
        event_action._clear_qq_passive_message(api_obj)
        event_action._disable_qq_passive_reply(target_event, chat_type, chat_id)
        api_obj.do_api()
        active_result = event_action._make_api_result(
            target_event,
            api_obj,
            chat_type,
            chat_id,
            'send'
        )
        active_result['data']['passive_fallback'] = {
            'attempted': True,
            'reply_type': reply_type,
            'reply_id': reply_id,
            'reason': str(reason),
            'passive_result': copy.deepcopy(passive_result)
        }
        return active_result

    def _qq_send_error_code(result):
        return result.get('data', {}).get('error_code', None)

    def _should_retry_qq_send(result):
        """只对平台明确「没有发出去」的失败重试；结果不确定的一律不重试。"""
        if result.get('active', False):
            return False
        if result.get('data', {}).get('passive_fallback', None) is not None:
            return False
        http_status = result.get('data', {}).get('http_status', None)
        # 超时（没有状态码）、5xx、429 都可能其实已经发出去了，重发就是重复刷屏。
        if (
            type(http_status) is not int
            or http_status < 400
            or http_status >= 500
            or http_status in (408, 429)
        ):
            return False
        return event_action._qq_send_error_code(result) in _policy.qqSendRetryErrorCodes

    def _log_qq_send_retry(target_event, chat_type, chat_id, text, level=3):
        if getattr(target_event, 'log_func', None) is None:
            return
        try:
            target_event.log_func(
                level,
                'OlivOS qqGuildv2SDK %s：%s' % (
                    OlivOS.L10NAPI.t('private chat') if chat_type == 'qq_private' else OlivOS.L10NAPI.t('group chat'),
                    text
                ),
                [
                    (target_event.getBotIDStr(), 'default'),
                    ('qqGuildv2SDK', 'default'),
                    ('send_retry', 'callback')
                ]
            )
        except Exception:
            traceback.print_exc()

    def _reserve_qq_passive_slot(target_event, api_obj, chat_type, chat_id, msg_id, event_id):
        """重试与拆段每发一条都要占用一次被动回复额度；额度用尽时返回本地错误结果。

        msg_id 与 event_id 两条被动回复通道都要占用额度：msg_id 走 msg_seq 计数，
        event_id 走 use_eventid 计数，漏掉任何一条都会让后面的分段被平台拒掉。
        """
        if chat_type not in ['qq_group', 'qq_private']:
            return None
        if msg_id is None and event_id is None:
            return None
        return event_action._prepare_qq_passive_message(
            target_event,
            api_obj,
            chat_type,
            chat_id,
            msg_id,
            event_id
        )

    def _retry_qq_send(target_event, api_obj, chat_type, chat_id, msg_id, event_id, result, *, passive_route=None):
        """发送明确未成功的失败，最多追加三次请求；不确定结果绝不重发。"""
        if not event_action._should_retry_qq_send(result):
            return result
        first_code = event_action._qq_send_error_code(result)
        first_result = copy.deepcopy(result)
        current = result
        for attempt, delay in enumerate(_policy.qqSendRetryDelays, 1):
            if not event_action._should_retry_qq_send(current):
                break
            time.sleep(delay)
            if passive_route is not None:
                current = passive_route.send(api_obj)
            else:
                reserve_error = event_action._reserve_qq_passive_slot(
                    target_event, api_obj, chat_type, chat_id, msg_id, event_id
                )
                if reserve_error is not None:
                    event_action._log_qq_send_retry(
                        target_event, chat_type, chat_id,
                        OlivOS.L10NAPI.t(
                            'Message send failed (error code %s); passive reply quota exhausted, stop retrying'
                        ) % first_code
                    )
                    return current
                api_obj.do_api()
                current = event_action._make_api_result(target_event, api_obj, chat_type, chat_id, 'send')
            current['data']['send_retry'] = {
                'attempted': True,
                'attempts': attempt,
                'first_error_code': first_code,
                'first_result': copy.deepcopy(first_result)
            }
            if current.get('active', False):
                event_action._log_qq_send_retry(
                    target_event, chat_type, chat_id,
                    OlivOS.L10NAPI.t(
                        'Message send failed (error code %s), retry succeeded on attempt %d'
                    ) % (first_code, attempt),
                    level=2
                )
                return current
        return current

    def _qq_markdown_to_plain_text(content):
        """把 markdown 卡片降级成普通文本：去图片、去链接语法与表格分隔行。"""
        lines = []
        for raw_line in str(content).replace('\r\n', '\n').replace('\r', '\n').split('\n'):
            line = raw_line
            line = re.sub(r'!\[[^\]]*\]\([^)]*\)', '', line)
            line = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', line)
            line = re.sub(r'^\s{0,3}#{1,6}\s*', '', line)
            line = line.replace('**', '').replace('__', '').replace('`', '')
            if '|' in line:
                if re.fullmatch(r'\s*\|?[\s:|-]+\|?\s*', line):
                    continue
                line = re.sub(r'\s*\|\s*', ' ', line).strip()
            if line.startswith('> '):
                line = line[2:]
            lines.append(line.rstrip())
        text = '\n'.join(lines)
        text = re.sub(r'\n{3,}', '\n\n', text)
        return text.strip()

    def _qq_text_tokens(text):
        """把文本切成最小不可分单元：内联标签整体保留，其余按字符。"""
        tokens = []
        index = 0
        length = len(text)
        while index < length:
            if text[index] == '<':
                close = text.find('>', index)
                # QQ 的内联标签（<qqbot-at-user .../> 等）不允许从中间切开。
                if close != -1 and close - index <= _policy.MESSAGE_INLINE_TAG_MAX_LENGTH:
                    tokens.append(text[index:close + 1])
                    index = close + 1
                    continue
            tokens.append(text[index])
            index += 1
        return tokens

    def _split_qq_text_by_bytes(
        text,
        max_bytes=_policy.qqSendLengthFallbackMaxBytes,
        max_parts=_policy.qqSendLengthFallbackMaxParts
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
        for token in event_action._qq_text_tokens(text):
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

    def _qq_send_max_fallback_parts(chat_type, msg_id, event_id):
        """拆段数按剩余被动回复额度封顶。"""
        if msg_id is None and event_id is None:
            return _policy.qqSendLengthFallbackMaxParts
        return _policy.QQ_PASSIVE_LENGTH_MAX_PARTS[chat_type]

    def _fallback_qq_length_send(
        target_event,
        api_obj,
        chat_type,
        chat_id,
        msg_id,
        event_id,
        result,
        *,
        passive_route=None
    ):
        """长度类错误重试仍失败时的降级：markdown 转纯文本，再按字节拆段重发。

        只处理群聊/单聊的文本与 markdown；带本地图片的 markdown 不在这里降级，
        交给图文回退保留图片。带键盘按钮的 markdown 会降级但丢掉按钮——按钮没了
        仍然比整条回复发不出去好，丢弃情况记在 keyboard_dropped 里。
        """
        if chat_type not in ['qq_group', 'qq_private']:
            return result
        if result.get('active', False):
            return result
        http_status = result['data'].get('http_status')
        if (type(http_status) is not int or not 400 <= http_status < 500 or http_status in (408, 429)
                or event_action._qq_send_error_code(result) not in _policy.qqSendLengthErrorCodes):
            return result
        msg_type = getattr(api_obj.data, 'msg_type', None)
        if msg_type == 2:
            markdown = getattr(api_obj.data, 'markdown', None)
            content = ''
            if isinstance(markdown, dict):
                content = markdown.get('content', '') or ''
            text = event_action._qq_markdown_to_plain_text(content)
            if text == '':
                return result
            keyboard_dropped = getattr(api_obj.data, 'keyboard', None) is not None
            # 纯文本 markdown 没有图文回退分支，被拒就是静默丢回复；
            # 这里降级成普通消息，宁可排版难看、按钮丢掉，也不能什么都不发。
            api_obj.data.msg_type = 0
            api_obj.data.markdown = None
            api_obj.data.keyboard = None
            api_obj.data.content = text
            degrade_reason = 'markdown_to_text'
        elif msg_type == 0:
            content = getattr(api_obj.data, 'content', None)
            if not isinstance(content, str) or content == '':
                return result
            text = content
            degrade_reason = 'split_text'
            keyboard_dropped = False
        else:
            return result
        max_parts = event_action._qq_send_max_fallback_parts(chat_type, msg_id, event_id)
        if passive_route is not None and (passive_route.is_active or passive_route.has_alternatives()):
            max_parts = _policy.qqSendLengthFallbackMaxParts
        parts = event_action._split_qq_text_by_bytes(text, max_parts=max_parts)
        if len(parts) == 0:
            return result
        total_bytes = len(text.encode('utf-8'))
        sent_bytes = sum(len(part.encode('utf-8')) for part in parts)
        dropped_bytes = total_bytes - sent_bytes
        passive_mode = msg_id is not None or event_id is not None
        active_mode = False
        active_parts = 0
        results = []
        for part in parts:
            api_obj.data.content = part
            if passive_route is not None:
                part_result = passive_route.send(api_obj)
                active = part_result['data'].get('qq_delivery') == 'active'
                part_result['data']['send_length_fallback'] = {
                    'reason': degrade_reason, 'part': len(results) + 1,
                    'parts': len(parts), 'bytes': len(part.encode('utf-8')), 'active': active
                }
                active_parts += active
                results.append(part_result)
                if not part_result.get('active', False):
                    break
                continue
            if passive_mode:
                # 每一段（包括第一段）都要拿新的 msg_seq / 新的 event 计数，
                # 复用上一次失败的凭据会被平台按去重拒掉。
                reserve_error = event_action._reserve_qq_passive_slot(
                    target_event,
                    api_obj,
                    chat_type,
                    chat_id,
                    msg_id,
                    event_id
                )
                if reserve_error is not None:
                    # 被动回复额度用尽：这一段和它后面的全部改发主动消息。
                    # 复用既有的主动回退（清被动凭据 + 关掉本会话被动回复 + 记录原因），
                    # 不另写一套「清字段再发」。
                    active_result = event_action._retry_qq_message_as_active(
                        target_event,
                        api_obj,
                        chat_type,
                        chat_id,
                        msg_id,
                        event_id,
                        reserve_error,
                        'length_fallback_quota_exhausted'
                    )
                    active_result['data']['send_length_fallback'] = {
                        'reason': degrade_reason,
                        'part': len(results) + 1,
                        'parts': len(parts),
                        'bytes': len(part.encode('utf-8')),
                        'active': True
                    }
                    results.append(active_result)
                    active_parts += 1
                    passive_mode = False
                    active_mode = True
                    if not active_result.get('active', False):
                        break
                    continue
            api_obj.do_api()
            part_result = event_action._make_api_result(
                target_event,
                api_obj,
                chat_type,
                chat_id,
                'send'
            )
            part_result['data']['send_length_fallback'] = {
                'reason': degrade_reason,
                'part': len(results) + 1,
                'parts': len(parts),
                'bytes': len(part.encode('utf-8')),
                'active': active_mode
            }
            results.append(part_result)
            if active_mode:
                active_parts += 1
            if not part_result.get('active', False):
                break
        if len(results) == 0:
            return result
        fallback_result = event_action._merge_send_results(chat_type, chat_id, results)
        failed = [
            item for item in results
            if not item.get('active', False)
        ]
        if len(failed) > 0:
            # 降级本身是明确失败时要把状态码带上去，否则带图 markdown 的调用方
            # 会把「确定没发出」当成「结果不确定」，一直留着已上传的临时素材。
            fallback_result['data']['http_status'] = failed[0].get('data', {}).get(
                'http_status',
                None
            )
        elif fallback_result.get('active', False):
            fallback_result['data']['http_status'] = 200
        fallback_result['data']['send_length_fallback'] = {
            'reason': degrade_reason,
            'parts': len(parts),
            'sent_parts': len(results),
            'active_parts': active_parts,
            'keyboard_dropped': keyboard_dropped,
            'dropped_bytes': dropped_bytes,
            'first_result': {
                'http_status': result.get('data', {}).get('http_status', None),
                'error_code': result.get('data', {}).get('error_code', None)
            }
        }
        detail = (
            OlivOS.L10NAPI.t('success') if fallback_result.get('active', False)
            else OlivOS.L10NAPI.t('still failing')
        )
        if active_parts > 0:
            detail += OlivOS.L10NAPI.t(
                '; %d parts were sent as active messages because the passive quota was exhausted'
            ) % active_parts
        if keyboard_dropped:
            detail += OlivOS.L10NAPI.t('; keyboard buttons were dropped')
        if dropped_bytes > 0:
            detail += OlivOS.L10NAPI.t('; %d bytes exceeded the send limit and were not sent') % dropped_bytes
        event_action._log_qq_send_retry(
            target_event,
            chat_type,
            chat_id,
            OlivOS.L10NAPI.t('Message length exceeded; retry still failed; %s resent %d parts (%s)') % (
                OlivOS.L10NAPI.t('converted to plain text')
                if degrade_reason == 'markdown_to_text' else OlivOS.L10NAPI.t('split'),
                len(parts),
                detail
            ),
            level=2 if fallback_result.get('active', False) else 3
        )
        return fallback_result

    def _mark_qq_group_suspect_from_event(target_event, chat_id, op_key):
        if target_event is None or chat_id is None or str(chat_id) == '':
            return
        bot_info = getattr(target_event, 'bot_info', None)
        if bot_info is None:
            return
        bot_hash = getattr(bot_info, 'hash', None)
        if bot_hash is None or str(bot_hash) == '':
            return
        try:
            sdk_bot_info = get_SDK_bot_info_from_Event(target_event)
        except Exception:
            sdk_bot_info = None
        _mark_qq_group_suspect(bot_hash, sdk_bot_info, str(chat_id), op_key)

    def _check_qq_group_send_result_suspect(target_event, chat_type, chat_id, result):
        if chat_type != 'qq_group' or not isinstance(result, dict):
            return
        if _qq_api_result_has_code(result.get('data', None), {11255}):
            event_action._mark_qq_group_suspect_from_event(
                target_event, chat_id, 'send_message'
            )

    def _check_qq_group_api_obj_suspect(target_event, type_chat, chat_id, api_obj, op_key):
        if type_chat != 'qq_groups' or api_obj is None:
            return
        raw_obj = init_api_json(getattr(api_obj, 'res', None))
        _, all_codes = _extract_qq_api_codes(raw_obj)
        if 11255 in all_codes:
            event_action._mark_qq_group_suspect_from_event(
                target_event, chat_id, op_key
            )

    def _make_qq_passive_route(target_event, chat_type, chat_id, msg_id, event_id, enabled, ignore_event=False):
        if not enabled or event_id is not None or chat_type not in ('qq_group', 'qq_private'):
            return None
        extend = getattr(getattr(target_event, 'data', None), 'extend', None)
        if (not ignore_event and isinstance(extend, dict) and msg_id is None
                and (extend.get('qq_event_type') == 'INTERACTION_CREATE'
                     or extend.get('qq_event_type') in qqEventReplyTypes[chat_type])):
            return None
        return _QQPassiveRoute(target_event, chat_type, str(chat_id), msg_id)

    def _send_qq_api(
        target_event,
        api_obj,
        chat_type,
        chat_id,
        msg_id,
        event_id,
        allow_active_fallback=False,
        allow_length_fallback=True,
        passive_route=None,
        use_passive_pool=False
    ):
        message_reference = getattr(api_obj.data, 'message_reference', None)
        if chat_type in ['qq_group', 'qq_private'] and isinstance(message_reference, dict):
            reference_message_id = message_reference.get('message_id', None)
            if (
                reference_message_id is not None
                and not str(reference_message_id).startswith('REFIDX_')
            ):
                reference_msg_idx = _resolve_qq_reference_msg_idx(
                    target_event,
                    chat_type,
                    chat_id,
                    reference_message_id
                )
                if reference_msg_idx is not None:
                    message_reference['message_id'] = reference_msg_idx
                else:
                    # 普通 message_id 无法映射为 REFIDX 时只取消可见引用，
                    # 不影响独立的 msg_id 被动回复凭据。
                    api_obj.data.message_reference = None
        if passive_route is None and use_passive_pool:
            passive_route = event_action._make_qq_passive_route(
                target_event, chat_type, chat_id, msg_id, event_id, enabled=True
            )
        if passive_route is not None:
            result = passive_route.send(api_obj)
            result = event_action._retry_qq_send(
                target_event, api_obj, chat_type, chat_id, msg_id, event_id, result, passive_route=passive_route
            )
            if allow_length_fallback:
                result = event_action._fallback_qq_length_send(
                    target_event, api_obj, chat_type, chat_id, msg_id, event_id, result, passive_route=passive_route
                )
            event_action._check_qq_group_send_result_suspect(target_event, chat_type, chat_id, result)
            return result
        passive_error = event_action._prepare_qq_passive_message(
            target_event,
            api_obj,
            chat_type,
            chat_id,
            msg_id,
            event_id
        )
        if passive_error is not None:
            local_error = passive_error.get('data', {}).get('error', None)
            if (
                allow_active_fallback
                and local_error in qqLocalPassiveFallbackErrors
            ):
                active_result = event_action._retry_qq_message_as_active(
                    target_event,
                    api_obj,
                    chat_type,
                    chat_id,
                    msg_id,
                    event_id,
                    passive_error,
                    'local_passive_reply_count_exceeded'
                )
                # 主动发送同样可能撞上长度限制或服务端抖动，这里一并兜住。
                active_result = event_action._retry_qq_send(
                    target_event,
                    api_obj,
                    chat_type,
                    chat_id,
                    None,
                    None,
                    active_result
                )
                if allow_length_fallback:
                    active_result = event_action._fallback_qq_length_send(
                        target_event,
                        api_obj,
                        chat_type,
                        chat_id,
                        None,
                        None,
                        active_result
                    )
                event_action._check_qq_group_send_result_suspect(
                    target_event, chat_type, chat_id, active_result
                )
                return active_result
            return passive_error

        api_obj.do_api()
        passive_result = event_action._make_api_result(
            target_event,
            api_obj,
            chat_type,
            chat_id,
            'send'
        )
        # 平台明确没发出去的失败最多重试三次；不确定的（超时/5xx/429）保持原样。
        passive_result = event_action._retry_qq_send(
            target_event,
            api_obj,
            chat_type,
            chat_id,
            msg_id,
            event_id,
            passive_result
        )
        if (
            allow_active_fallback
            and event_action._should_fallback_qq_passive(
                passive_result,
                msg_id,
                event_id
            )
        ):
            active_result = event_action._retry_qq_message_as_active(
                target_event,
                api_obj,
                chat_type,
                chat_id,
                msg_id,
                event_id,
                passive_result,
                'platform_rejected_passive_reply'
            )
            # 改发主动消息之后同样跑一遍重试与长度降级。
            active_result = event_action._retry_qq_send(
                target_event,
                api_obj,
                chat_type,
                chat_id,
                None,
                None,
                active_result
            )
            if allow_length_fallback:
                active_result = event_action._fallback_qq_length_send(
                    target_event,
                    api_obj,
                    chat_type,
                    chat_id,
                    None,
                    None,
                    active_result
                )
            event_action._check_qq_group_send_result_suspect(
                target_event, chat_type, chat_id, active_result
            )
            return active_result
        # 长度类错误重试仍失败时降级发送，避免整条回复静默消失。
        if not allow_length_fallback:
            final_result = passive_result
        else:
            final_result = event_action._fallback_qq_length_send(
                target_event,
                api_obj,
                chat_type,
                chat_id,
                msg_id,
                event_id,
                passive_result
            )
        event_action._check_qq_group_send_result_suspect(
            target_event, chat_type, chat_id, final_result
        )
        return final_result

    def _merge_send_results(chat_type, chat_id, results):
        if len(results) == 0:
            return event_action._make_local_result(
                chat_type,
                chat_id,
                'send',
                'message contains no supported content'
            )
        res_data = OlivOS.contentAPI.api_result_data_template.universal_result()
        res_data['active'] = all(result.get('active', False) for result in results)
        message_ids = [
            result['data']['message_id']
            for result in results
            if (
                result.get('active', False)
                and result.get('data', {}).get('operation', None) == 'send'
                and result.get('data', {}).get('message_id', None) is not None
            )
        ]
        errors = [
            result.get('data', {}).get('error')
            for result in results
            if (
                not result.get('active', False)
                and result.get('data', {}).get('error') is not None
            )
        ]
        passive_fallbacks = [
            result.get('data', {}).get('passive_fallback')
            for result in results
            if result.get('data', {}).get('passive_fallback') is not None
        ]
        res_data['data'].update({
            'chat_type': str(chat_type),
            'chat_id': None if chat_id is None else str(chat_id),
            'operation': 'send',
            'message_id': message_ids[0] if len(message_ids) == 1 else None,
            'message_ids': message_ids,
            'partial': any(result.get('active', False) for result in results) and not res_data['active'],
            'error': errors[0] if len(errors) > 0 else None,
            'errors': errors,
            'passive_fallbacks': passive_fallbacks,
            'results': results
        })
        if any(result['data'].get('rate_limited') for result in results):
            res_data['data']['rate_limited'] = True
        return res_data

    def _validate_keyboard_permissions(keyboard, chat_type):
        if keyboard is None:
            return None
        if type(keyboard) is not dict:
            return 'keyboard must be a dict'
        keyboard_content = keyboard.get('content', None)
        if keyboard_content is None:
            return None
        if type(keyboard_content) is not dict:
            return 'keyboard content must be a dict'
        rows = keyboard_content.get('rows', [])
        if type(rows) is not list:
            return 'keyboard rows must be a list'
        for row in rows:
            if type(row) is not dict or type(row.get('buttons', [])) is not list:
                return 'keyboard row buttons must be a list'
            for button in row.get('buttons', []):
                if type(button) is not dict:
                    return 'keyboard button must be a dict'
                action = button.get('action', None)
                if action is None:
                    continue
                if type(action) is not dict:
                    return 'keyboard action must be a dict'
                permission = action.get('permission', None)
                if permission is None:
                    continue
                if type(permission) is not dict:
                    return 'keyboard permission must be a dict'
                permission_type = permission.get('type', None)
                if (
                    permission_type is not None
                    and (
                        type(permission_type) is not int
                        or permission_type not in [0, 1, 2]
                    )
                ):
                    return 'keyboard permission type must be 0, 1 or 2'
                for data_key in ['specify_user_ids', 'specify_role_ids']:
                    data_value = permission.get(data_key, None)
                    if data_value is not None and type(data_value) is not list:
                        return 'keyboard permission %s must be a list' % data_key
                if (
                    chat_type in ['qq_group', 'qq_private']
                    and permission.get('specify_role_ids', None)
                ):
                    return 'specify_role_ids is only available for guild channels'
        return None

    # 按首个有效消息段确定图文方向，并将每个富媒体与相邻文字分组
    def _get_message_send_chunks(
        message,
        media_types,
        allow_at_all=True,
        flag_qq=True
    ):
        media_types = tuple(media_types)
        message_items = []
        for message_this in message.data:
            if isinstance(message_this, OlivOS.messageAPI.PARA.text):
                text_content = message_this.OP()
                # 空文字段不应改变整条消息按图片开头还是按文字开头分组。
                if text_content != '':
                    message_items.append(('text', text_content))
            elif isinstance(message_this, OlivOS.messageAPI.PARA.at):
                at_content = markdown_tag.at_para(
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

    def _log_markdown_image(target_event, message):
        try:
            if target_event.log_func is not None:
                target_event.log_func(
                    3,
                    OlivOS.L10NAPI.t('OlivOS qqGuildv2SDK Markdown image: %s') % message,
                    [
                        (target_event.getBotIDStr(), 'default'),
                        (modelName, 'default'),
                        # 段类型必须是 diagnoseAPI.segment_type 里注册过的键（default/callback），
                        # 之前用 'fallback' 会触发 KeyError 打死日志线程。
                        ('markdown_image', 'callback')
                    ]
                )
        except Exception:
            traceback.print_exc()

    def _log_markdown_quote_warning(target_event):
        try:
            if target_event.log_func is not None:
                target_event.log_func(
                    3,
                    OlivOS.L10NAPI.t(
                        'A quoted Markdown message: on older QQ clients, all Markdown formatting and images '
                        'may be lost and the quoted content may appear again; consider building a quote '
                        'block with lines starting with > instead.'
                    ),
                    [
                        (target_event.getBotIDStr(), 'default'),
                        (modelName, 'default'),
                        ('markdown_image', 'callback')
                    ]
                )
        except Exception:
            traceback.print_exc()

    def _resolve_public_image_addresses(url):
        """
        解析并校验远程图片域名，返回全部公网 IP（升序）。
        校验不通过时抛 ValueError，由调用方转成下载失败。
        """
        parsed = parse.urlparse(url)
        if parsed.scheme not in ['http', 'https'] or not parsed.hostname:
            raise ValueError(OlivOS.L10NAPI.t('Image URL must be an HTTP(S) URL with a hostname'))
        try:
            addresses = {
                item[4][0]
                for item in socket.getaddrinfo(
                    parsed.hostname, parsed.port, type=socket.SOCK_STREAM
                )
            }
        except OSError as exc:
            raise ValueError(OlivOS.L10NAPI.t('Image URL domain cannot be resolved')) from exc
        for address in addresses:
            ip = ipaddress.ip_address(address)
            if (
                ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
                or ip.is_multicast or ip.is_unspecified
            ):
                raise ValueError(OlivOS.L10NAPI.t('Image URL must resolve to a public address'))
        return sorted(addresses)

    def _validate_public_image_url(url):
        event_action._resolve_public_image_addresses(url)

    # 远程图片下载极少并发；用全局锁串行化"钉住 DNS 解析"的窗口，避免影响
    # 其他线程的解析行为。窗口内只有目标域名被钉到已校验的 IP，其余域名照常解析。
    def _fetch_markdown_image_with_addresses(url, addresses):
        hostname = parse.urlparse(url).hostname
        original_getaddrinfo = socket.getaddrinfo

        def pinned_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
            # 参数名必须与标准库一致（urllib3 以 type= 关键字传参），否则会 TypeError。
            if host == hostname:
                # 数值 IP 直接给出 sockaddr，不再走系统解析，彻底钉死连接目标；
                # 端口为 0 时由底层按默认端口处理， family/type/proto 原样透传。
                pinned = []
                for address in addresses:
                    try:
                        addr_info = ipaddress.ip_address(address)
                    except ValueError:
                        continue
                    sockaddr = (
                        (str(addr_info), port)
                        if addr_info.version == 4
                        else (str(addr_info), port, 0, 0)
                    )
                    pinned.append((
                        socket.AF_INET if addr_info.version == 4 else socket.AF_INET6,
                        socket.SOCK_STREAM,
                        6,  # IPPROTO_TCP
                        '',
                        sockaddr
                    ))
                if pinned:
                    return pinned
            return original_getaddrinfo(host, port, family, type, proto, flags)

        with qqMarkdownImageFetchLock:
            socket.getaddrinfo = pinned_getaddrinfo
            try:
                return req.get(
                    url,
                    timeout=OlivOS.webTool.OlivOS_http_timeout_transfer,
                    allow_redirects=False,
                    stream=True
                )
            finally:
                socket.getaddrinfo = original_getaddrinfo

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

    def _read_markdown_image(target_event, resource):
        resource = str(resource)
        parsed = parse.urlparse(resource)
        if parsed.scheme in ['http', 'https']:
            try:
                max_size = _policy.MARKDOWN_IMAGE_MAX_BYTES
                request_url = resource
                response = None
                for _ in range(_policy.MARKDOWN_IMAGE_DOWNLOAD_ATTEMPTS):
                    # 校验与请求必须基于同一次解析结果，否则 DNS 重绑定可以在
                    # "解析校验通过 → 实际连接"之间把域名换到内网地址。
                    addresses = event_action._resolve_public_image_addresses(request_url)
                    if not addresses:
                        raise ValueError(OlivOS.L10NAPI.t('Image URL must resolve to a public address'))
                    response = event_action._fetch_markdown_image_with_addresses(
                        request_url, addresses
                    )
                    if response.status_code not in [301, 302, 303, 307, 308]:
                        break
                    request_url = parse.urljoin(request_url, response.headers.get('Location', ''))
                    response.close()
                if response is None or response.status_code < 200 or response.status_code >= 300:
                    status = None if response is None else response.status_code
                    if response is not None:
                        response.close()
                    return None, None, OlivOS.L10NAPI.t('Image download failed: HTTP %s') % status
                content_length = response.headers.get('Content-Length')
                if content_length is not None and int(content_length) > max_size:
                    response.close()
                    return None, None, _policy.markdown_image_oversize_error()
                chunks = []
                total_size = 0
                for chunk in response.iter_content(_policy.MARKDOWN_IMAGE_READ_CHUNK_BYTES):
                    total_size += len(chunk)
                    if total_size > max_size:
                        response.close()
                        return None, None, _policy.markdown_image_oversize_error()
                    chunks.append(chunk)
                file_data = b''.join(chunks)
                file_name = os.path.basename(parse.unquote(parse.urlparse(request_url).path))
                response.close()
            except Exception as exc:
                return None, None, OlivOS.L10NAPI.t('Image download failed: %s') % exc
        else:
            try:
                file_data = event_action._read_markdown_resource_data(resource, _policy.MARKDOWN_IMAGE_MAX_BYTES)
                file_name = os.path.basename(parse.unquote(parsed.path or resource))
            except Exception as exc:
                return None, None, OlivOS.L10NAPI.t('Image read failed: %s') % exc
        if len(file_data) > _policy.MARKDOWN_IMAGE_MAX_BYTES:
            return None, None, _policy.markdown_image_oversize_error()
        try:
            with Image.open(io.BytesIO(file_data)) as image:
                width, height = image.size
                image_format = image.format
            if image_format is None:
                return None, None, OlivOS.L10NAPI.t('Image format is not supported')
        except Exception as exc:
            return None, None, OlivOS.L10NAPI.t('Image decode failed: %s') % exc
        extension = os.path.splitext(file_name)[1].lower()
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
            return None, None, OlivOS.L10NAPI.t('Image format must be png/jpeg/gif/webp')
        expected_format, content_type = extension_mime[extension]
        if image_format != expected_format:
            return None, None, OlivOS.L10NAPI.t('Image extension does not match content format')
        if file_name == '' or os.path.splitext(file_name)[1].lower() != extension:
            file_name = 'image' + extension
        return {
            'bytes': file_data,
            'file_name': file_name,
            'content_type': content_type,
            'width': width,
            'height': height,
            'alt': os.path.splitext(file_name)[0] or 'image',
            'md5': hashlib.md5(file_data).hexdigest(),
            'sha1': hashlib.sha1(file_data).hexdigest(),
            'sha256': hashlib.sha256(file_data).hexdigest()
        }, None, None

    def _read_markdown_resource_data(resource, max_size):
        if resource.startswith('base64://'):
            encoded = resource[9:]
            if len(encoded) > max_size * 2:
                raise ValueError(_policy.markdown_image_oversize_error())
            data = base64.b64decode(encoded.encode('utf-8'))
            if len(data) > max_size:
                raise ValueError(_policy.markdown_image_oversize_error())
            return data
        if resource.startswith('data:') and ',' in resource:
            data_meta, data_raw = resource.split(',', 1)
            if data_meta.endswith(';base64'):
                if len(data_raw) > max_size * 2:
                    raise ValueError(_policy.markdown_image_oversize_error())
                data = base64.b64decode(data_raw.encode('utf-8'))
            else:
                data = parse.unquote_to_bytes(data_raw)
            if len(data) > max_size:
                raise ValueError(_policy.markdown_image_oversize_error())
            return data
        parsed = parse.urlparse(resource)
        if parsed.scheme == 'file':
            file_path = parse.unquote(parsed.path)
            if parsed.netloc != '':
                file_path = '//' + parsed.netloc + file_path
            if re.match(r'^/[a-zA-Z]:/', file_path):
                file_path = file_path[1:]
        else:
            file_path = resource
        file_path = OlivOS.contentAPI.resourcePathTransform('images', file_path)
        chunks = []
        total_size = 0
        with open(file_path, 'rb') as file_obj:
            while True:
                chunk = file_obj.read(_policy.MARKDOWN_IMAGE_READ_CHUNK_BYTES)
                if not chunk:
                    break
                total_size += len(chunk)
                if total_size > max_size:
                    raise ValueError(_policy.markdown_image_oversize_error())
                chunks.append(chunk)
        return b''.join(chunks)

    def _api_response_data(api_obj):
        raw_obj = init_api_json(api_obj.res)
        if not isinstance(raw_obj, dict):
            return None
        data = raw_obj.get('data', raw_obj)
        return data if isinstance(data, dict) else None

    def _markdown_image_api_http_ok(api_obj):
        return (
            api_obj is not None
            and api_obj.res_code is not None
            and 200 <= api_obj.res_code < 300
        )

    def _should_retry_markdown_image_api(api_obj):
        if api_obj is None or api_obj.res_code is None:
            return True
        if api_obj.res_code >= 500 or api_obj.res_code == 429:
            return True
        return event_action._get_api_error_code(
            init_api_json(api_obj.res)
        ) in _policy.qqMediaImageRetryErrorCodes

    def _retry_markdown_image_api(do_call, is_success, should_retry=None):
        # 按总时长预算重试（指数退避），而不是固定次数：素材接口的临时故障
        # （40035006/5xx/429）恢复时间不定，预算兜底避免打穿后直接失败。
        # should_retry 可按阶段覆盖默认判定（如 complete 的 md5 不符不重试）。
        api_obj = None
        extra = None
        deadline = time.monotonic() + _policy.qqMediaImageApiRetryBudget
        attempt = 0
        while True:
            api_obj = do_call()
            attempt += 1
            succeeded, extra = is_success(api_obj)
            if succeeded:
                return api_obj, extra
            delay = _policy.qqMediaImageApiRetryBaseDelay * (2 ** (attempt - 1))
            retryable = (
                event_action._should_retry_markdown_image_api(api_obj)
                if should_retry is None
                else should_retry(api_obj)
            )
            if (
                time.monotonic() + delay > deadline
                or not retryable
            ):
                break
            time.sleep(delay)
        return api_obj, extra

    def _complete_stage_retryable(api_obj):
        # 40035003 是 md5 与 COS ETag 不一致：同 md5 重试永远得到同样结果，
        # 重试无意义，交给外层整段重启换新上传与 ETag；其余可重试错误照常。
        if api_obj is None or api_obj.res_code is None:
            return True
        if api_obj.res_code >= 500 or api_obj.res_code == 429:
            return True
        return event_action._get_api_error_code(
            init_api_json(api_obj.res)
        ) == 40035006

    def _format_markdown_image_api_failure(stage, api_obj):
        status = 'n/a' if api_obj is None or api_obj.res_code is None else str(api_obj.res_code)
        response = OlivOS.L10NAPI.t('No response')
        if api_obj is not None and api_obj.res is not None:
            response = str(api_obj.res)
        if len(response) > _policy.API_ERROR_PREVIEW_LENGTH:
            response = response[:_policy.API_ERROR_PREVIEW_LENGTH] + '...'
        raw_obj = init_api_json(None if api_obj is None else api_obj.res)
        if isinstance(raw_obj, dict):
            error_code = event_action._get_api_error_code(raw_obj)
            error_message = raw_obj.get('message', raw_obj.get('msg'))
            if error_code is not None:
                response = '%s (error_code=%s)' % (response, error_code)
            if error_message is not None:
                response = '%s (message=%s)' % (response, str(error_message)[:_policy.API_ERROR_MESSAGE_LENGTH])
        return OlivOS.L10NAPI.t('Image {0} failed: HTTP {1} response: {2}').format(
            OlivOS.L10NAPI.t(qqMarkdownImageStageNames.get(stage, stage)),
            status,
            response,
        )

    def _extract_markdown_image_api_meta(api_obj):
        http_status = None if api_obj is None else api_obj.res_code
        raw_obj = init_api_json(None if api_obj is None else api_obj.res)
        error_code = event_action._get_api_error_code(raw_obj)
        return http_status, error_code, raw_obj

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

    def _upload_markdown_image_pipeline(target_event, image_data):
        bot_info = get_SDK_bot_info_from_Event(target_event)

        # complete 的 md5 依赖直传阶段的 ETag；一旦 prepare 的 upload_id 被消耗，
        # 后续阶段失败时只能整段重来（重新 prepare 换新 upload_id），不能只重发单步。
        def upload_pipeline():
            def prepare_once():
                prepare = API.prepareMediaImage(bot_info)
                prepare.data.file_name = image_data['file_name']
                prepare.data.file_size = len(image_data['bytes'])
                prepare.data.content_type = image_data['content_type']
                prepare.data.md5 = image_data['md5']
                prepare.data.sha1 = image_data['sha1']
                prepare.do_api('POST')
                return prepare

            def prepare_ok(api_obj):
                data = event_action._api_response_data(api_obj)
                ok = (
                    event_action._markdown_image_api_http_ok(api_obj)
                    and data is not None
                    and data.get('upload_id')
                    and data.get('presigned_url')
                )
                return ok, data if ok else None

            prepare, prepared = event_action._retry_markdown_image_api(prepare_once, prepare_ok)
            if prepared is None:
                return None, None, event_action._format_markdown_image_api_failure('prepare', prepare), prepare

            def upload_once():
                upload = API.uploadMediaImage(
                    prepared['presigned_url'],
                    image_data['content_type'],
                    image_data['bytes']
                )
                upload.do_api('PUT')
                return upload

            def upload_ok(api_obj):
                if not event_action._markdown_image_api_http_ok(api_obj):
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

            upload, etag = event_action._retry_markdown_image_api(
                upload_once,
                upload_ok,
                # 预签名 URL 一经 PUT 就算被使用，COS 侧对已用 URL 重传行为不可靠：
                # 5xx 时直接失败，交给外层整段重启（重新 prepare 换新 URL）。
                should_retry=lambda api_obj: False
            )
            if etag is None:
                return None, None, event_action._format_markdown_image_api_failure('upload', upload), upload

            def complete_once():
                complete = API.completeMediaImage(bot_info)
                complete.data.upload_id = prepared['upload_id']
                complete.data.md5 = etag
                complete.do_api('POST')
                return complete

            def complete_ok(api_obj):
                data = event_action._api_response_data(api_obj)
                ok = (
                    event_action._markdown_image_api_http_ok(api_obj)
                    and data is not None
                    and data.get('url')
                    and data.get('image_id')
                )
                return ok, data if ok else None

            complete, completed = event_action._retry_markdown_image_api(
                complete_once,
                complete_ok,
                should_retry=event_action._complete_stage_retryable
            )
            if completed is None:
                return (
                    None,
                    None,
                    event_action._format_markdown_image_api_failure('complete', complete),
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
        for _ in range(1, _policy.MARKDOWN_IMAGE_UPLOAD_ATTEMPTS):
            if error is None or not event_action._should_retry_markdown_image_api(last_api):
                break
            event_action._log_markdown_image(
                target_event,
                OlivOS.L10NAPI.t('{0}; retrying the whole segment after requesting upload again', error),
            )
            uploaded, _, error, last_api = upload_pipeline()
        return uploaded, error, last_api

    def _upload_markdown_image(target_event, image_data):
        uploaded, error, _ = event_action._upload_markdown_image_pipeline(target_event, image_data)
        return uploaded, error

    def upload_markdown_image(target_event, resource):
        res_data = OlivOS.contentAPI.api_result_data_template.universal_result()
        res_data['data'].update({
            'image_id': None,
            'url': None,
            'width': None,
            'height': None,
            'http_status': None,
            'error_code': None,
            'error': None
        })
        if isinstance(resource, os.PathLike):
            resource = os.fspath(resource)
        if not isinstance(resource, str) or resource.strip() == '':
            res_data['data']['error'] = 'resource must be a non-empty string'
            return res_data
        if target_event is None or getattr(target_event, 'bot_info', None) is None:
            res_data['data']['error'] = 'bot_info is required'
            return res_data
        image_data, _, read_error = event_action._read_markdown_image(target_event, resource)
        if read_error is not None:
            res_data['data']['error'] = read_error
            return res_data
        uploaded_image, upload_error, last_api = event_action._upload_markdown_image_pipeline(
            target_event,
            image_data
        )
        http_status, error_code, _ = event_action._extract_markdown_image_api_meta(last_api)
        if upload_error is not None or uploaded_image is None:
            res_data['data'].update({
                'http_status': http_status,
                'error_code': error_code,
                'error': upload_error or OlivOS.L10NAPI.t('Image upload failed')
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

    def delete_markdown_image(target_event, image_id):
        res_data = OlivOS.contentAPI.api_result_data_template.universal_result()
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

        bot_info = get_SDK_bot_info_from_Event(target_event)

        def delete_once():
            delete = API.deleteMediaImage(bot_info)
            delete.metadata.image_id = image_id_str
            delete.do_api('DELETE')
            return delete

        def delete_ok(api_obj):
            if not event_action._markdown_image_api_http_ok(api_obj):
                return False, None
            raw_obj = init_api_json(api_obj.res)
            api_code = event_action._get_api_error_code(raw_obj)
            return api_code in [None, 0], None

        delete, _ = event_action._retry_markdown_image_api(delete_once, delete_ok)
        http_status, error_code, parsed_raw = event_action._extract_markdown_image_api_meta(delete)
        ok = (
            event_action._markdown_image_api_http_ok(delete)
            and error_code in [None, 0]
        )
        res_data['active'] = ok
        res_data['data'].update({
            'http_status': http_status,
            'error_code': None if ok else error_code,
            'error': None if ok else event_action._format_markdown_image_api_failure('delete', delete),
            'response': (
                parsed_raw if parsed_raw is not None
                else (None if delete is None else delete.res)
            )
        })
        return res_data

    def get_markdown_images(target_event, cursor=None):
        res_data = OlivOS.contentAPI.api_result_data_template.universal_result()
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

        bot_info = get_SDK_bot_info_from_Event(target_event)
        query_cursor = cursor if (cursor is not None and cursor != '') else None

        def list_once():
            listing = API.getMediaImages(bot_info)
            if query_cursor is not None:
                listing.query = {'cursor': query_cursor}
            listing.do_api('GET')
            return listing

        def list_ok(api_obj):
            if not event_action._markdown_image_api_http_ok(api_obj):
                return False, None
            raw_obj = init_api_json(api_obj.res)
            if not isinstance(raw_obj, dict):
                return False, None
            api_code = event_action._get_api_error_code(raw_obj)
            if api_code not in [None, 0]:
                return False, None
            data = raw_obj.get('data', raw_obj)
            if not isinstance(data, dict):
                return False, None
            raw_images = data.get('images', None)
            if raw_images is not None and not isinstance(raw_images, list):
                return False, None
            return True, (raw_obj, data)

        listing, payload = event_action._retry_markdown_image_api(list_once, list_ok)
        http_status, error_code, parsed_raw = event_action._extract_markdown_image_api_meta(listing)
        if payload is None:
            res_data['data'].update({
                'http_status': http_status,
                'error_code': error_code,
                'error': event_action._format_markdown_image_api_failure('list', listing),
                'response': (
                    parsed_raw if parsed_raw is not None
                    else (None if listing is None else listing.res)
                )
            })
            return res_data
        raw_obj, data = payload
        raw_images = data.get('images', None)
        images = copy.deepcopy(raw_images) if isinstance(raw_images, list) else []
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

    def _delete_markdown_images(target_event, image_records):
        for image in image_records:
            try:
                result = event_action.delete_markdown_image(target_event, image['image_id'])
                if not result.get('active', False):
                    event_action._log_markdown_image(
                        target_event,
                        OlivOS.L10NAPI.t(
                            'Temporary image cleanup failed: image_id=%s, '
                            'still failed after retry (HTTP %s)'
                        ) % (
                            image['image_id'], result.get('data', {}).get('http_status')
                        )
                    )
            except Exception as exc:
                event_action._log_markdown_image(
                    target_event,
                    OlivOS.L10NAPI.t('Temporary image cleanup failed: %s') % exc
                )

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

    def _resolve_markdown_image_size(width, height, req_width=None, req_height=None):
        if req_width is not None and req_height is not None:
            return req_width, req_height
        if req_width is not None:
            return req_width, max(1, round(Fraction(height * req_width, width)))
        if req_height is not None:
            return max(1, round(Fraction(width * req_height, height))), req_height
        return width, height

    def _get_message_image_size(target_event, segment):
        raw_width = segment.data.get('width')
        raw_height = segment.data.get('height')
        width = event_action._parse_markdown_image_edge(raw_width)
        height = event_action._parse_markdown_image_edge(raw_height)
        if (raw_width is not None and width is None) or (raw_height is not None and height is None):
            event_action._log_markdown_image(
                target_event,
                OlivOS.L10NAPI.t(
                    'Invalid Markdown image width/height ignored; valid edges or original pixels are used'
                )
            )
        return None if width is None and height is None else (width, height)

    def _upload_markdown_images(target_event, local_images, image_sizes=None):
        uploaded = {}
        replacements = {}
        for name, resource in local_images.items():
            if not isinstance(name, str) or name == '':
                return None, None, OlivOS.L10NAPI.t('Local image name cannot be empty')
            image_data, _, error = event_action._read_markdown_image(target_event, resource)
            if error is not None:
                return None, list(uploaded.values()), '%s: %s' % (name, error)
            digest = image_data['sha256']
            if digest not in uploaded:
                uploaded_image, error = event_action._upload_markdown_image(target_event, image_data)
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
                    req_width, req_height = event_action._resolve_markdown_image_size(
                        image['width'], image['height'], override_size[0], override_size[1]
                    )
                    # 不设像素上限，但超出解释器整数转字符串位数限制的值无法写进 Markdown。
                    width, height = str(req_width), str(req_height)
                except (ValueError, OverflowError):
                    event_action._log_markdown_image(
                        target_event,
                        OlivOS.L10NAPI.t(
                            'Invalid Markdown image width/height ignored; valid edges or original pixels are used'
                        )
                    )
            replacements[name] = '![%s #%spx #%spx](%s)' % (
                name,
                width, height, image['url']
            )
        return replacements, list(uploaded.values()), None

    def _markdown_image_fallback_message(content, local_images):
        if not isinstance(content, str) or not isinstance(local_images, dict):
            return None
        names = sorted(local_images, key=len, reverse=True)
        if any(not isinstance(name, str) or name == '' for name in names):
            return None
        pattern = re.compile(r'\{\{(' + '|'.join(re.escape(name) for name in names) + r')\}\}')
        segments = []
        cursor = 0
        for match in pattern.finditer(content):
            if match.start() > cursor:
                segments.append(OlivOS.messageAPI.PARA.text(content[cursor:match.start()]))
            name = match.group(1)
            segments.append(OlivOS.messageAPI.PARA.image(local_images[name]))
            cursor = match.end()
        if cursor < len(content):
            segments.append(OlivOS.messageAPI.PARA.text(content[cursor:]))
        return OlivOS.messageAPI.Message_templet('olivos_para', segments)

    def _replace_markdown_image_markers(content, replacements):
        if not replacements:
            return content
        pattern = re.compile(
            r'\{\{(' + '|'.join(re.escape(name) for name in sorted(replacements, key=len, reverse=True)) + r')\}\}'
        )
        return pattern.sub(lambda match: replacements[match.group(1)], content)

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
            quote_msg_id = event_action._get_message_reference_id(message)
        for segment in message.data:
            if isinstance(segment, OlivOS.messageAPI.PARA.reply):
                continue
            elif isinstance(segment, OlivOS.messageAPI.PARA.text):
                text_content = segment.OP()
                content_parts.append(('text', text_content))
                has_text_content = has_text_content or text_content.strip() != ''
            elif isinstance(segment, OlivOS.messageAPI.PARA.at):
                content_parts.append(('text', markdown_tag.at_para(segment, flag_qq=True)))
                has_text_content = True
            elif isinstance(segment, OlivOS.messageAPI.PARA.image):
                resource = event_action._get_message_resource(segment)
                if resource is None:
                    return None, OlivOS.L10NAPI.t('Image resource is empty')
                name = 'image_%s' % len(image_segments)
                image_sources[name] = resource
                image_size = event_action._get_message_image_size(target_event, segment)
                if image_size is not None:
                    image_sizes[name] = image_size
                image_segments.append(name)
                content_parts.append(('image', name))
            else:
                return None, OlivOS.L10NAPI.t('Mixed Markdown contains unsupported media segments: %s') % (
                    type(segment).__name__
                )
        if not image_segments or not has_text_content:
            return None, OlivOS.L10NAPI.t('Message is not mixed text and images')
        if image_sizes:
            replacements, uploaded, error = event_action._upload_markdown_images(
                target_event,
                image_sources,
                image_sizes=image_sizes
            )
        else:
            replacements, uploaded, error = event_action._upload_markdown_images(
                target_event,
                image_sources
            )
        if error is not None:
            event_action._delete_markdown_images(target_event, uploaded or [])
            return None, error
        content = ''.join(
            replacements[value] if part_type == 'image' else value
            for part_type, value in content_parts
        )
        result = event_action.create_markdown_message(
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
        status = result.get('data', {}).get('http_status')
        if result.get('active', False):
            event_action._delete_markdown_images(target_event, uploaded)
        elif result['data'].get('rate_limited') and not result['data'].get('partial'):
            event_action._delete_markdown_images(target_event, uploaded)
            return result, None
        elif status in (None, 408) or status >= 500 or result['data'].get('partial'):
            # 结果不确定时保留素材，避免"其实发出去了又删掉"；
            # 素材会占用 100 张配额，需人工确认后用查询/删除接口清理。
            event_action._log_markdown_image(
                target_event,
                OlivOS.L10NAPI.t(
                    'Markdown send result uncertain (HTTP %s); temporary image retained; '
                    'if not sent, release image_id via the media query/delete API: %s'
                ) % (
                    'n/a' if status is None else status,
                    ', '.join(str(image.get('image_id', '?')) for image in (uploaded or [])) or OlivOS.L10NAPI.t('None')
                )
            )
        elif 400 <= status < 500:
            event_action._delete_markdown_images(target_event, uploaded)
            if status == 429:
                return result, None
            event_action._log_markdown_image(
                target_event,
                OlivOS.L10NAPI.t(
                    'Markdown send rejected (HTTP %s); falling back to the original text/image flow'
                ) % status
            )
            if event_id is not None and result['data'].get('passive_fallback'):
                event_id, force_active = None, True
            fallback_result = event_action.send_qq_msg(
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
                OlivOS.L10NAPI.t('Markdown send rejected (HTTP %s)') % status
            )
            return fallback_result, None
        return result, None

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
        res_data = OlivOS.contentAPI.api_result_data_template.universal_result()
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
        normalized_image_sizes, image_sizes_error = event_action._validate_markdown_image_sizes(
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
        keyboard_error = event_action._validate_keyboard_permissions(keyboard, chat_type)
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
        markdown = copy.deepcopy(markdown)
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
                replacements, uploaded, upload_error = event_action._upload_markdown_images(
                    target_event,
                    local_images,
                    image_sizes=normalized_image_sizes
                )
            else:
                replacements, uploaded, upload_error = event_action._upload_markdown_images(
                    target_event,
                    local_images
                )
            if upload_error is not None:
                event_action._delete_markdown_images(target_event, uploaded or [])
                event_action._log_markdown_image(
                    target_event,
                    OlivOS.L10NAPI.t('{0}; falling back to the original text/image send flow', upload_error)
                )
                fallback_message = event_action._markdown_image_fallback_message(
                    markdown_content,
                    local_images
                )
                if fallback_message is None:
                    res_data['data']['error'] = upload_error
                    return res_data
                fallback_result = event_action.send_qq_msg(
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
            markdown_content = event_action._replace_markdown_image_markers(
                markdown_content,
                replacements
            )
            markdown['content'] = markdown_content
        else:
            uploaded = []
        if force_verify_image_resource is not None:
            markdown['force_verify_image_resource'] = force_verify_image_resource
        if chat_type in ['guild_channel', 'guild_private']:
            markdown = event_action._normalize_guild_markdown(
                markdown,
                allow_at_all=chat_type == 'guild_channel'
            )

        if chat_type in ['qq_group', 'qq_private']:
            if force_active:
                msg_id = event_id = passive_route = None
            elif not ignore_event_passive and passive_route is None:
                msg_id, event_id = event_action._resolve_qq_passive_ids(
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
                passive_route = event_action._make_qq_passive_route(
                    target_event, chat_type, chat_id, msg_id, event_id, enabled=not force_active
                )
        else:
            allow_active_fallback = False

        this_msg = None
        if chat_type == 'qq_group':
            this_msg = API.sendQQMessage(get_SDK_bot_info_from_Event(target_event))
            this_msg.metadata.group_openid = str(chat_id)
            this_msg.data.msg_type = 2
        elif chat_type == 'qq_private':
            this_msg = API.sendQQDirectMessage(get_SDK_bot_info_from_Event(target_event))
            this_msg.metadata.openid = str(chat_id)
            this_msg.data.msg_type = 2
        elif chat_type == 'guild_channel':
            this_msg = API.sendMessage(get_SDK_bot_info_from_Event(target_event))
            this_msg.metadata.channel_id = str(chat_id)
        elif chat_type == 'guild_private':
            this_msg = API.sendDirectMessage(get_SDK_bot_info_from_Event(target_event))
            this_msg.metadata.guild_id = str(chat_id)

        this_msg.data.markdown = markdown
        tmp_markdown_content = markdown.get('content', None)
        if type(tmp_markdown_content) is str and tmp_markdown_content != '':
            tmp_log_content = event_action._get_qq_log_text_preview(tmp_markdown_content)
        else:
            tmp_log_content = event_action._get_qq_log_text_preview(
                'template=%s params=%s' % (
                    str(markdown.get('custom_template_id', '')),
                    str(markdown.get('params', []))
                )
            )
        this_msg.data.keyboard = keyboard
        if quote_msg_id is not None and str(quote_msg_id) != '':
            this_msg.data.message_reference = {'message_id': str(quote_msg_id)}
            if chat_type in ['qq_group', 'qq_private']:
                event_action._log_markdown_quote_warning(target_event)
        res_data = event_action._send_qq_api(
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
        event_action._attach_qq_log_content(res_data, tmp_log_content)

        if local_images is not None:
            result_status = res_data.get('data', {}).get('http_status')
            if res_data.get('active', False):
                event_action._delete_markdown_images(target_event, uploaded)
            elif res_data['data'].get('rate_limited') and not res_data['data'].get('partial'):
                event_action._delete_markdown_images(target_event, uploaded)
                return res_data
            elif result_status in (None, 408) or result_status >= 500 or res_data['data'].get('partial'):
                # 结果不确定时保留素材，避免"其实发出去了又删掉"；
                # 素材会占用 100 张配额，需人工确认后用查询/删除接口清理。
                event_action._log_markdown_image(
                    target_event,
                    OlivOS.L10NAPI.t(
                        'Markdown send result uncertain (HTTP %s); temporary image retained; '
                        'if not sent, release image_id via the media query/delete API: %s'
                    ) % (
                        'n/a' if result_status is None else result_status,
                        ', '.join(str(image.get('image_id', '?')) for image in (uploaded or []))
                        or OlivOS.L10NAPI.t('None')
                    )
                )
            elif 400 <= result_status < 500:
                event_action._delete_markdown_images(target_event, uploaded)
                if result_status == 429:
                    return res_data
                event_action._log_markdown_image(
                    target_event,
                    OlivOS.L10NAPI.t('Markdown send rejected (HTTP %s); falling back to the original text/image flow')
                    % result_status
                )
                fallback_message = event_action._markdown_image_fallback_message(
                    fallback_markdown_content,
                    local_images
                )
                if fallback_message is not None:
                    if event_id is not None and res_data['data'].get('passive_fallback'):
                        event_id, force_active = None, True
                    fallback_result = event_action.send_qq_msg(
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
                        OlivOS.L10NAPI.t('Markdown send rejected (HTTP %s)') % result_status
                    )
                    return fallback_result

        if not res_data['active'] and target_event.log_func is not None:
            response_text = str(this_msg.res) if this_msg.res is not None else 'no response'
            if len(response_text) > _policy.API_ERROR_PREVIEW_LENGTH:
                response_text = response_text[:_policy.API_ERROR_PREVIEW_LENGTH] + '...'
            response_code = 'n/a' if this_msg.res_code is None else str(this_msg.res_code)
            try:
                target_event.log_func(
                    3,
                    OlivOS.L10NAPI.t('OlivOS qqGuildv2SDK Markdown message response: HTTP ') + (
                        f'{response_code} {response_text}'
                    ),
                    [
                        (target_event.getBotIDStr(), 'default'),
                        (modelName, 'default'),
                        ('create_markdown_message', 'callback')
                    ]
                )
            except Exception:
                traceback.print_exc()
        return res_data

    def _is_https_url(value):
        if type(value) is not str or value == '':
            return False
        parsed = parse.urlparse(value)
        return parsed.scheme.lower() == 'https' and parsed.netloc != ''

    def _validate_card_message(card):
        if type(card) is not dict or len(card) == 0:
            return 'card must be a non-empty dict', None
        card = copy.deepcopy(card)
        card_type = card.get('type', None)
        if card_type is None or card_type == '':
            card_type = 'tuwen'
            card['type'] = card_type
        if type(card_type) is not str:
            return 'card type must be a string', None
        if card_type not in _policy.qqCardMessageTypes:
            return 'unsupported card type: %s' % card_type, None
        content = card.get('content', None)
        if type(content) is not dict:
            return 'card content must be a dict', None
        rules = _policy.qqCardMessageTypes[card_type]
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
            if not event_action._is_https_url(value):
                return 'card content.%s must be an https URL' % field, None
        return None, card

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
        res_data = OlivOS.contentAPI.api_result_data_template.universal_result()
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
        card_error, card = event_action._validate_card_message(card)
        if card_error is not None:
            res_data['data']['error'] = card_error
            return res_data
        keyboard_error = event_action._validate_keyboard_permissions(keyboard, chat_type)
        if keyboard_error is not None:
            res_data['data']['error'] = keyboard_error
            return res_data
        if msg_id is not None and event_id is not None:
            res_data['data']['error'] = 'msg_id and event_id are mutually exclusive'
            return res_data

        if force_active:
            msg_id, event_id = None, None
        else:
            msg_id, event_id = event_action._resolve_qq_passive_ids(
                target_event,
                chat_type,
                chat_id,
                msg_id=msg_id,
                event_id=event_id
            )
        allow_active_fallback = msg_id is not None or event_id is not None

        if chat_type == 'qq_group':
            this_msg = API.sendQQMessage(get_SDK_bot_info_from_Event(target_event))
            this_msg.metadata.group_openid = str(chat_id)
        else:
            this_msg = API.sendQQDirectMessage(get_SDK_bot_info_from_Event(target_event))
            this_msg.metadata.openid = str(chat_id)
        this_msg.data.msg_type = 8
        this_msg.data.card = card
        this_msg.data.keyboard = keyboard
        if quote_msg_id is not None and str(quote_msg_id) != '':
            this_msg.data.message_reference = {'message_id': str(quote_msg_id)}

        card_content = card.get('content', {})
        tmp_log_content = event_action._get_qq_log_text_preview(
            '%s\n%s' % (
                card_content.get('title', ''),
                card_content.get('description', '')
            )
        )
        res_data = event_action._send_qq_api(
            target_event,
            this_msg,
            chat_type,
            chat_id,
            msg_id,
            event_id,
            allow_active_fallback=allow_active_fallback,
            use_passive_pool=not force_active
        )
        event_action._attach_qq_log_content(res_data, tmp_log_content)

        if not res_data['active'] and target_event.log_func is not None:
            response_text = str(this_msg.res) if this_msg.res is not None else 'no response'
            if len(response_text) > _policy.API_ERROR_PREVIEW_LENGTH:
                response_text = response_text[:_policy.API_ERROR_PREVIEW_LENGTH] + '...'
            response_code = 'n/a' if this_msg.res_code is None else str(this_msg.res_code)
            try:
                target_event.log_func(
                    3,
                    OlivOS.L10NAPI.t('OlivOS qqGuildv2SDK card message response: HTTP ') + (
                        f'{response_code} {response_text}'
                    ),
                    [
                        (target_event.getBotIDStr(), 'default'),
                        (modelName, 'default'),
                        ('create_card_message', 'callback')
                    ]
                )
            except Exception:
                traceback.print_exc()
        return res_data

    def get_login_info(target_event):
        res_data = OlivOS.contentAPI.api_result_data_template.get_login_info()
        raw_obj = None
        if (
            target_event.bot_info.hash in sdkSelfInfo
            and type(sdkSelfInfo[target_event.bot_info.hash]) is dict
            and 'id' in sdkSelfInfo[target_event.bot_info.hash]
            and 'username' in sdkSelfInfo[target_event.bot_info.hash]
        ):
            res_data['active'] = True
            res_data['data']['name'] = str(sdkSelfInfo[target_event.bot_info.hash]['username'])
            res_data['data']['id'] = str(sdkSelfInfo[target_event.bot_info.hash]['id'])
        else:
            try:
                this_msg = API.getMe(get_SDK_bot_info_from_Event(target_event))
                this_msg.do_api('GET')
                if this_msg.res is not None:
                    raw_obj = init_api_json(this_msg.res)
                if raw_obj is not None:
                    if (
                        type(raw_obj) is dict
                        and init_api_do_mapping_for_dict(raw_obj, ['id'], str) is not None
                        and init_api_do_mapping_for_dict(raw_obj, ['username'], str) is not None
                    ):
                        res_data['active'] = True
                        res_data['data']['name'] = init_api_do_mapping_for_dict(raw_obj, ['username'], str)
                        res_data['data']['id'] = str(init_api_do_mapping_for_dict(raw_obj, ['id'], str))
            except Exception:
                res_data['active'] = False
        return res_data

    def delete_message(target_event, chat_type, chat_id, message_id):
        if chat_type not in ['qq_group', 'qq_private', 'guild_channel', 'guild_private']:
            return event_action._make_local_result(
                chat_type,
                chat_id,
                'delete',
                'unsupported chat_type',
                message_id=message_id
            )
        if chat_id is None or str(chat_id) == '':
            return event_action._make_local_result(
                chat_type,
                chat_id,
                'delete',
                'chat_id is required',
                message_id=message_id
            )
        if message_id is None or str(message_id) == '':
            return event_action._make_local_result(
                chat_type,
                chat_id,
                'delete',
                'message_id is required'
            )

        if chat_type in ['qq_group', 'qq_private']:
            if not _acquire_delete_rate(target_event.bot_info.hash):
                return event_action._make_local_result(
                    chat_type,
                    chat_id,
                    'delete',
                    'message recall rate limit exceeded',
                    message_id=message_id
                )

        this_msg = None
        if chat_type == 'qq_private':
            this_msg = API.deleteQQDirectMessage(get_SDK_bot_info_from_Event(target_event))
            this_msg.metadata.openid = str(chat_id)
        elif chat_type == 'qq_group':
            this_msg = API.deleteQQMessage(get_SDK_bot_info_from_Event(target_event))
            this_msg.metadata.group_openid = str(chat_id)
        elif chat_type == 'guild_private':
            this_msg = API.deleteDirectMessage(get_SDK_bot_info_from_Event(target_event))
            this_msg.metadata.guild_id = str(chat_id)
        else:
            this_msg = API.deleteMessage(get_SDK_bot_info_from_Event(target_event))
            this_msg.metadata.channel_id = str(chat_id)
        this_msg.metadata.message_id = str(message_id)
        this_msg.do_api('DELETE')
        res_data = event_action._make_api_result(
            target_event,
            this_msg,
            chat_type,
            chat_id,
            'delete',
            fallback_message_id=message_id
        )
        if not res_data['active'] and target_event.log_func is not None:
            try:
                target_event.log_func(
                    3,
                    'OlivOS qqGuildv2SDK delete message response: HTTP %s %s' % (
                        str(this_msg.res_code),
                        str(this_msg.res)
                    ),
                    [
                        (target_event.getBotIDStr(), 'default'),
                        (modelName, 'default'),
                        ('delete_msg', 'callback')
                    ]
                )
            except Exception:
                traceback.print_exc()
        return res_data

    # 通过 OlivOS 既有 delete_msg 接口自动选择 QQ/频道撤回路由
    def delete_msg(target_event, message_id):
        target_data = target_event.data
        if target_data is None or not hasattr(target_data, 'extend'):
            return event_action._make_local_result(
                'unknown',
                None,
                'delete',
                'current event has no chat context',
                message_id=message_id
            )
        extend_data = target_data.extend
        flag_from_qq = extend_data.get('flag_from_qq', False)
        flag_from_direct = extend_data.get('flag_from_direct', False)
        if flag_from_qq and flag_from_direct:
            chat_type = 'qq_private'
            chat_id = target_data.user_id
        elif flag_from_qq:
            chat_type = 'qq_group'
            chat_id = target_data.group_id
        elif flag_from_direct:
            chat_type = 'guild_private'
            chat_id = extend_data.get('host_group_id', None)
            if chat_id is None:
                chat_id = getattr(target_data, 'group_id', None)
        else:
            chat_type = 'guild_channel'
            chat_id = getattr(target_data, 'group_id', None)
        return event_action.delete_message(
            target_event,
            chat_type,
            chat_id,
            message_id
        )

    def get_msg(target_event, message_id):
        """获取指定消息,返回结构与 OneBot get_msg 对齐。

        优先读消息内容缓存(收到的消息与机器人自己发出的消息都会登记);
        缓存未命中且处于频道上下文时,回源官方"获取指定消息"接口。
        QQ 群/C2C 没有对应官方接口,只能依赖缓存命中。
        """
        res_data = OlivOS.contentAPI.api_result_data_template.get_msg()
        if message_id is None or str(message_id) == '':
            return res_data
        message_id = str(message_id)

        def fill_from_record(record):
            res_data['active'] = True
            res_data['data']['message_id'] = record.get('message_id', message_id)
            res_data['data']['id'] = record.get('message_id', message_id)
            sender_id = record.get('sender_id', None)
            sender_name = record.get('sender_name', None)
            if sender_id is not None:
                res_data['data']['sender']['id'] = str(sender_id)
                res_data['data']['sender']['user_id'] = str(sender_id)
            res_data['data']['sender']['name'] = sender_name
            res_data['data']['sender']['nickname'] = sender_name
            res_data['data']['time'] = record.get('time', -1)
            res_data['data']['message'] = record.get('message', None)
            res_data['data']['raw_message'] = record.get('raw_message', None)

        cached_record = _get_qq_rx_message(target_event.bot_info.hash, message_id)
        if cached_record is not None:
            fill_from_record(cached_record)
            return res_data

        # 缓存未命中:仅频道消息可通过官方接口回源,channel_id 取当前事件上下文。
        target_data = getattr(target_event, 'data', None)
        extend_data = getattr(target_data, 'extend', None)
        if not isinstance(extend_data, dict) or extend_data.get('flag_from_qq', False):
            return res_data
        channel_id = extend_data.get('group_id', None)
        if channel_id is None or str(channel_id) in ['', 'None']:
            channel_id = getattr(target_data, 'group_id', None)
        if channel_id is None or str(channel_id) in ['', 'None']:
            return res_data
        try:
            this_msg = API.getMessage(get_SDK_bot_info_from_Event(target_event))
            this_msg.metadata.channel_id = str(channel_id)
            this_msg.metadata.message_id = message_id
            this_msg.do_api('GET')
            if (
                this_msg.res_code is None
                or not (200 <= this_msg.res_code < 300)
            ):
                return res_data
            raw_obj = init_api_json(this_msg.res)
            if type(raw_obj) is not dict:
                return res_data
            # 响应为 {"message": {...}} 包装结构,兼容直接返回消息对象的情况。
            msg_data = raw_obj.get('message', raw_obj)
            if type(msg_data) is not dict or msg_data.get('id', None) is None:
                return res_data
            tmp_message_obj = OlivOS.messageAPI.Message_templet(
                'qqGuild_string',
                str(msg_data.get('content', ''))
            )
            tmp_message_obj.mode_rx = 'olivos_para'
            tmp_message_obj.data_raw = tmp_message_obj.data.copy()
            tmp_message_obj.data_raw.extend(
                _get_message_attachments(msg_data.get('attachments', None))
            )
            try:
                tmp_message_obj.init_data()
            except Exception:
                tmp_message_obj.active = False
            tmp_reference = msg_data.get('message_reference', None)
            if isinstance(tmp_reference, dict):
                _apply_qq_message_reference(
                    tmp_message_obj,
                    tmp_reference.get('message_id', None)
                )
            author = msg_data.get('author', {})
            if not isinstance(author, dict):
                author = {}
            # 回源结果登记进缓存,后续同一消息的 get_msg 免请求。
            _register_qq_rx_message(
                target_event.bot_info.hash,
                'guild_channel',
                msg_data.get('channel_id', channel_id),
                msg_data.get('id', None),
                message_obj=tmp_message_obj if tmp_message_obj.active else None,
                content=None if tmp_message_obj.active else str(msg_data.get('content', '')),
                raw_content=msg_data.get('content', None),
                sender_id=author.get('id', None),
                sender_name=_get_qq_author_name(author),
                timestamp=msg_data.get('timestamp', None),
                channel_id=msg_data.get('channel_id', channel_id)
            )
            fetched_record = _get_qq_rx_message(
                target_event.bot_info.hash,
                str(msg_data.get('id', message_id))
            )
            if fetched_record is not None:
                fill_from_record(fetched_record)
        except Exception:
            traceback.print_exc()
        return res_data

    def get_forward_msg(target_event, message_id):
        """获取收到的 QQ 合并转发节点,返回与 OneBot 对齐的结果。"""
        res_data = OlivOS.contentAPI.api_result_data_template.get_forward_msg()
        messages = _get_qq_forward_message(
            target_event.bot_info.hash,
            message_id
        )
        if messages is not None:
            res_data['active'] = True
            res_data['data']['messages'] = messages
        return res_data

    # ============ QQ 文件上传 ============
    def _make_resource_upload_result(chat_type, chat_id, file_info, operation):
        res_data = OlivOS.contentAPI.api_result_data_template.universal_result()
        res_data['active'] = file_info is not None
        res_data['data'].update({
            'operation': operation,
            'chat_type': chat_type,
            'chat_id': None if chat_id is None else str(chat_id),
            'file_info': file_info
        })
        return res_data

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

    # ============ 通用原始接口调用结果包装 ============
    # 平台接口返回体差异较大(对象/数组/空体),统一包装为 universal_result,
    # 原始响应放在 data.response,由调用方按文档自行取字段。
    def _make_raw_api_result(api_obj, operation):
        res_data = OlivOS.contentAPI.api_result_data_template.universal_result()
        raw_obj = None
        if api_obj.res is not None:
            try:
                raw_obj = json.loads(api_obj.res)
            except Exception:
                raw_obj = None
        api_code = None
        api_short_code = None
        error_message = None
        if type(raw_obj) is dict:
            api_code = event_action._get_api_error_code(raw_obj)
            api_short_code = _parse_qq_api_code_value(raw_obj.get('code', None))
            error_message = raw_obj.get('message', raw_obj.get('msg', None))
        flag_success = (
            api_obj.res_code is not None
            and 200 <= api_obj.res_code < 300
            and api_code in [None, 0]
        )
        res_data['active'] = flag_success
        res_data['data'].update({
            'operation': str(operation),
            'http_status': api_obj.res_code,
            'error_code': api_code,
            'code': api_short_code,
            'error': None if flag_success else error_message,
            'response': raw_obj if raw_obj is not None else api_obj.res
        })
        return res_data

    def _run_raw_api(api_obj, operation, req_type='GET'):
        api_obj.do_api(req_type)
        return event_action._make_raw_api_result(api_obj, operation)

    def _raw_response(raw_result):
        if not isinstance(raw_result, dict):
            return None
        response = raw_result.get('data', {}).get('response', None)
        return response

    def _standard_group_info(raw_result, fallback_id=None):
        res_data = OlivOS.contentAPI.api_result_data_template.get_group_info()
        response = event_action._raw_response(raw_result)
        if not isinstance(raw_result, dict) or not raw_result.get('active', False) or not isinstance(response, dict):
            return res_data
        group_id = response.get('id', fallback_id)
        res_data['active'] = group_id is not None
        res_data['data']['id'] = None if group_id is None else str(group_id)
        res_data['data']['name'] = response.get('name', response.get('title', None))
        res_data['data']['memo'] = response.get('topic', response.get('description', None))
        res_data['data']['max_member_count'] = response.get(
            'max_member_count', response.get('max_members_count', 0)
        )
        res_data['data']['extra'] = copy.deepcopy(response)
        return res_data

    def _standard_group_list(raw_result):
        res_data = OlivOS.contentAPI.api_result_data_template.get_group_list()
        response = event_action._raw_response(raw_result)
        if not isinstance(raw_result, dict) or not raw_result.get('active', False):
            return res_data
        if isinstance(response, dict):
            response_items = response.get('data', response.get('items', response.get('channels', None)))
            if isinstance(response_items, dict):
                response_items = response_items.get('items', response_items.get('channels', None))
        else:
            response_items = response
        if not isinstance(response_items, list):
            return res_data
        res_data['active'] = True
        for item in response_items:
            if not isinstance(item, dict):
                continue
            item_id = item.get('id', None)
            if item_id is None:
                continue
            res_data['data'].append({
                'id': str(item_id),
                'name': item.get('name', item.get('title', None)),
                'memo': item.get('topic', item.get('description', None)),
                'max_member_count': item.get('max_member_count', item.get('max_members_count', 0)),
                'extra': copy.deepcopy(item)
            })
        return res_data

    def _standard_group_member_list(raw_result, fallback_group_id=None):
        res_data = OlivOS.contentAPI.api_result_data_template.get_group_member_list()
        response = event_action._raw_response(raw_result)
        if not isinstance(raw_result, dict) or not raw_result.get('active', False):
            return res_data
        if isinstance(response, dict):
            response_items = response.get('data', response.get('members', response.get('items', None)))
            if isinstance(response_items, dict):
                response_items = response_items.get(
                    'members',
                    response_items.get('items', response_items.get('data', None))
                )
        else:
            response_items = response
        if not isinstance(response_items, list):
            return res_data
        res_data['active'] = True
        for item in response_items:
            if not isinstance(item, dict):
                continue
            user_info = item.get('user', None)
            if not isinstance(user_info, dict):
                user_info = {}
            user_id = item.get(
                'user_id',
                item.get('member_openid', item.get('id', user_info.get('id', None)))
            )
            if user_id is None:
                continue
            member = OlivOS.contentAPI.api_result_data_template.get_group_member_info_strip()
            member['id'] = str(user_id)
            member['user_id'] = str(user_id)
            member['group_id'] = None if fallback_group_id is None else str(fallback_group_id)
            member['name'] = item.get(
                'username',
                item.get(
                    'nickname',
                    item.get('name', user_info.get('username', user_info.get('nickname', None)))
                )
            )
            member['card'] = item.get('nick', item.get('card', member['name']))
            member['role'] = item.get('role', None)
            member['extra'] = copy.deepcopy(item)
            res_data['data'].append(member)
        return res_data

    # ============ 互动回调应答 ============
    def _ack_interaction_plant(bot_info, interaction_id, code=0):
        # 供事件层后台线程直接调用(此时 target_event.bot_info 尚未挂载)
        try:
            this_msg = API.putInteraction(bot_info)
            this_msg.metadata.interaction_id = str(interaction_id)
            this_msg.data.code = int(code)
            this_msg.do_api('PUT')
            return this_msg.res_code, event_action._get_api_error_code(init_api_json(this_msg.res))
        except Exception:
            traceback.print_exc()

    def set_interaction_callback(target_event, interaction_id, code=0):
        # code: 0成功 1操作失败 2操作频繁 3重复操作 4没有权限 5仅管理员操作
        this_msg = API.putInteraction(get_SDK_bot_info_from_Event(target_event))
        this_msg.metadata.interaction_id = str(interaction_id)
        this_msg.data.code = int(code)
        return event_action._run_raw_api(this_msg, 'set_interaction_callback', 'PUT')

    # ============ 用户信息(缓存优先，缺昵称再打获取用户基本信息) ============
    def get_stranger_info(target_event, user_id, no_cache=False):
        # 私聊/通用查询:缓存优先。没有缓存、没有昵称、或 no_cache 时打
        # GET /v2/users/{openid}/info。群场景走 get_group_member_info，先群后个人。
        res_data = OlivOS.contentAPI.api_result_data_template.get_stranger_info()
        record, fetched = _ensure_qq_user_basic_info(target_event, user_id, no_cache)
        _fill_qq_stranger_result(res_data, target_event, user_id, record, fetched, no_cache)
        return res_data

    def get_group_member_info(target_event, group_id, user_id, no_cache=False):
        res_data = OlivOS.contentAPI.api_result_data_template.get_group_member_info()
        bot_hash = target_event.bot_info.hash
        # 缓存够用就不打。不够时先打群成员详情；11253 记在本进程内存，之后跳过。
        # 群接口无效或已跳过，再打获取用户基本信息。
        record = None if no_cache else _get_qq_user_info(bot_hash, user_id)
        need_name = (
            no_cache
            or record is None
            or not _qq_nickname_usable(record.get('name', None))
        )
        fetched = None
        group_profile = None
        if need_name and group_id is not None and str(group_id) != '':
            group_profile = _take_qq_group_member_profile(
                target_event, group_id, user_id
            )
        if group_profile is not None:
            record = group_profile if no_cache else (
                _get_qq_user_info(bot_hash, user_id) or group_profile
            )
        elif need_name:
            record, fetched = _ensure_qq_user_basic_info(
                target_event, user_id, no_cache
            )
            if no_cache:
                record = None
                if isinstance(fetched, dict) and _qq_nickname_usable(fetched.get('username', None)):
                    record = {
                        'name': fetched['username'],
                        'union_openid': fetched.get('union_openid', None),
                        'allow_proactive_msg': fetched.get('allow_proactive_msg', None)
                    }
        if record is not None:
            res_data['active'] = True
            res_data['data']['name'] = record.get('name', None)
            res_data['data']['card'] = record.get('name', None)
            res_data['data']['id'] = str(user_id)
            if isinstance(record.get('allow_proactive_msg', None), bool) and not no_cache:
                res_data['data']['allow_proactive_msg'] = record['allow_proactive_msg']
            elif no_cache and isinstance(fetched, dict) and isinstance(fetched.get('allow_proactive_msg', None), bool):
                res_data['data']['allow_proactive_msg'] = fetched['allow_proactive_msg']
            res_data['data']['user_id'] = str(user_id)
            res_data['data']['group_id'] = None if group_id is None else str(group_id)
            res_data['data']['role'] = record.get('role', None)
            res_data['data']['times']['last_sent_time'] = record.get('time', 0)
            for extra_key in ['member_openid', 'user_openid', 'union_openid']:
                res_data['data'][extra_key] = record.get(extra_key, None)
        target_data = getattr(target_event, 'data', None)
        extend_data = getattr(target_data, 'extend', None)
        if (
            isinstance(extend_data, dict)
            and extend_data.get('flag_from_qq', False)
            and not extend_data.get('flag_from_direct', False)
            and group_id is not None
        ):
            mute_result = (
                event_action._get_qq_group_restrict_chat_setting_cached(
                    target_event,
                    group_id,
                    no_cache=no_cache
                )
            )
            mute_response = event_action._raw_response(mute_result)
            mute_state = event_action._get_qq_group_member_mute_state(
                mute_result,
                user_id
            )
            if isinstance(mute_response, dict):
                res_data['data']['qq_restrict_chat_setting'] = mute_response
                res_data['data']['times']['shut_up_timestamp'] = 0
            if mute_state is not None:
                res_data['active'] = True
                res_data['data']['name'] = mute_state.get(
                    'username',
                    res_data['data'].get('name', None)
                )
                res_data['data']['card'] = res_data['data']['name']
                res_data['data']['id'] = str(user_id)
                res_data['data']['user_id'] = str(user_id)
                res_data['data']['group_id'] = str(group_id)
                res_data['data']['times']['shut_up_timestamp'] = (
                    _parse_qq_message_timestamp(
                        mute_state.get('mute_expire_at', None),
                        default=0
                    )
                )
                res_data['data']['qq_mute_state'] = copy.deepcopy(mute_state)
        card = None
        if not no_cache and group_id is not None and str(group_id) != '':
            member_row = qqStore.get_member(bot_hash, group_id, user_id)
            if isinstance(member_row, dict) and _qq_nickname_usable(member_row.get('member_nickname', None)):
                card = member_row.get('member_nickname').strip()
        if not _qq_nickname_usable(card):
            card = res_data['data'].get('name', None)
        if _qq_nickname_usable(card):
            res_data['active'] = True
            res_data['data']['card'] = card
            if res_data['data'].get('name', None) is None:
                res_data['data']['name'] = card
        avatar = _qq_user_avatar_url(getattr(target_event.bot_info, 'id', None), user_id)
        if avatar is not None:
            res_data['active'] = True
            res_data['data']['id'] = str(user_id)
            res_data['data']['user_id'] = str(user_id)
            res_data['data']['avatar'] = avatar
        if not no_cache and group_id is not None and str(group_id) != '':
            group_row = qqStore.get_group(bot_hash, group_id)
            union_group = None if group_row is None else group_row.get('union_group_openid', None)
            if isinstance(union_group, str) and union_group.strip() != '':
                res_data['data']['union_group_openid'] = union_group
        if no_cache and isinstance(fetched, dict) and isinstance(fetched.get('allow_proactive_msg', None), bool):
            res_data['data']['allow_proactive_msg'] = fetched['allow_proactive_msg']
        return res_data

    def get_user_info(target_event, user_id):
        # SDK 级完整记录。缺昵称时与 get_stranger_info 一样补一次基本信息。
        # avatar 只挂在返回副本上，不写进缓存。
        res_data = OlivOS.contentAPI.api_result_data_template.universal_result()
        _ensure_qq_user_basic_info(target_event, user_id, no_cache=False)
        record = _get_qq_user_info(target_event.bot_info.hash, user_id)
        avatar = _qq_user_avatar_url(getattr(target_event.bot_info, 'id', None), user_id)
        if record is not None:
            record.pop('time_monotonic', None)
            if avatar is not None:
                record['avatar'] = avatar
            res_data['active'] = True
            res_data['data']['user_info'] = record
        elif avatar is not None:
            res_data['active'] = True
            res_data['data']['user_info'] = {
                'id': str(user_id),
                'avatar': avatar
            }
        return res_data

    # ============ 未映射平台事件查询 ============
    def get_unhandled_events(target_event, limit=_policy.UNHANDLED_EVENT_QUERY_LIMIT, flag_clear=False):
        # 取本 bot 未映射到 OlivOS 标准事件的平台事件(非按钮 INTERACTION_CREATE、
        # MESSAGE_AUDIT_*、REACTION、FORUM、GUILD/CHANNEL 变更等),按时间正序。
        res_data = OlivOS.contentAPI.api_result_data_template.universal_result()
        bot_hash = str(target_event.bot_info.hash)
        with sdkUnhandledEventLock:
            event_deque = sdkUnhandledEventInfo.get(bot_hash, None)
            if event_deque is None:
                event_list = []
            else:
                event_list = list(event_deque)[-int(limit):]
                if flag_clear:
                    event_deque.clear()
        res_data['active'] = True
        res_data['data']['events'] = copy.deepcopy(event_list)
        return res_data

    def _make_menu_panel_local_error(operation, error):
        res_data = OlivOS.contentAPI.api_result_data_template.universal_result()
        res_data['data'].update({
            'operation': str(operation),
            'http_status': None,
            'error_code': None,
            'error': str(error),
            'response': None
        })
        return res_data

    def generate_url_link(target_event, callback_data=None):
        """生成添加机器人好友的分享链接，官方响应保留在 data.response（链接为 data.url）。"""
        # https://bot.q.qq.com/wiki/develop/api-v2/autogen/api/v2_generate_url_link.post.html
        max_chars = _policy.SHARE_LINK_CALLBACK_MAX_CHARS
        if callback_data is not None and (not isinstance(callback_data, str) or len(callback_data) > max_chars):
            return event_action._make_menu_panel_local_error(
                'generate_url_link',
                'callback_data must be a string of at most %d characters' % max_chars
            )
        this_msg = API.generateUrlLink(get_SDK_bot_info_from_Event(target_event))
        this_msg.data.callback_data = callback_data
        return event_action._run_raw_api(this_msg, 'generate_url_link', 'POST')

    # ============ 自定义菜单 / 指令面板 ============
    # 官方文档: https://bot.q.qq.com/wiki/develop/api-v2/server-inter/menu-panel/
    def get_qq_global_menu(target_event):
        this_msg = API.getGlobalMenu(get_SDK_bot_info_from_Event(target_event))
        return event_action._run_raw_api(this_msg, 'get_qq_global_menu', 'GET')

    def set_qq_global_menu(target_event, menu=None):
        this_msg = API.setGlobalMenu(get_SDK_bot_info_from_Event(target_event))
        this_msg.data.menu = menu
        return event_action._run_raw_api(this_msg, 'set_qq_global_menu', 'PUT')

    def get_qq_command_panel_list(target_event, scope, cursor=None, limit=None):
        if scope not in ['c2c', 'group', 'channel', 'dm']:
            return event_action._make_menu_panel_local_error(
                'get_qq_command_panel_list',
                'scope must be c2c/group/channel/dm'
            )
        this_msg = API.getCommandPanels(get_SDK_bot_info_from_Event(target_event))
        this_msg.query = {
            'scope': str(scope),
            'cursor': cursor,
            'limit': limit
        }
        return event_action._run_raw_api(
            this_msg,
            'get_qq_command_panel_list',
            'GET'
        )

    def create_qq_command_panel(
        target_event,
        scope,
        panel,
        target_type=None,
        user_openids=None,
        group_openids=None
    ):
        if scope not in ['c2c', 'group', 'channel', 'dm']:
            return event_action._make_menu_panel_local_error(
                'create_qq_command_panel',
                'scope must be c2c/group/channel/dm'
            )
        if type(panel) is not dict:
            return event_action._make_menu_panel_local_error(
                'create_qq_command_panel',
                'panel must be a dict'
            )
        this_msg = API.createCommandPanel(get_SDK_bot_info_from_Event(target_event))
        this_msg.data.scope = str(scope)
        this_msg.data.target_type = target_type
        this_msg.data.user_openids = user_openids
        this_msg.data.group_openids = group_openids
        this_msg.data.panel = panel
        return event_action._run_raw_api(
            this_msg,
            'create_qq_command_panel',
            'POST'
        )

    def get_qq_command_panel(target_event, panel_id):
        if panel_id is None or str(panel_id) == '':
            return event_action._make_menu_panel_local_error(
                'get_qq_command_panel',
                'panel_id is required'
            )
        this_msg = API.getCommandPanel(get_SDK_bot_info_from_Event(target_event))
        this_msg.metadata.panel_id = str(panel_id)
        return event_action._run_raw_api(this_msg, 'get_qq_command_panel', 'GET')

    def set_qq_command_panel(target_event, panel_id, panel):
        if panel_id is None or str(panel_id) == '':
            return event_action._make_menu_panel_local_error(
                'set_qq_command_panel',
                'panel_id is required'
            )
        if type(panel) is not dict:
            return event_action._make_menu_panel_local_error(
                'set_qq_command_panel',
                'panel must be a dict'
            )
        this_msg = API.setCommandPanel(get_SDK_bot_info_from_Event(target_event))
        this_msg.metadata.panel_id = str(panel_id)
        this_msg.data.panel = panel
        return event_action._run_raw_api(this_msg, 'set_qq_command_panel', 'PUT')

    def delete_qq_command_panel(target_event, panel_id):
        if panel_id is None or str(panel_id) == '':
            return event_action._make_menu_panel_local_error(
                'delete_qq_command_panel',
                'panel_id is required'
            )
        this_msg = API.deleteCommandPanel(get_SDK_bot_info_from_Event(target_event))
        this_msg.metadata.panel_id = str(panel_id)
        return event_action._run_raw_api(
            this_msg,
            'delete_qq_command_panel',
            'DELETE'
        )

    def set_qq_command_panel_target(
        target_event,
        panel_id,
        op,
        user_openids=None,
        group_openids=None
    ):
        if panel_id is None or str(panel_id) == '':
            return event_action._make_menu_panel_local_error(
                'set_qq_command_panel_target',
                'panel_id is required'
            )
        if op not in ['add', 'del']:
            return event_action._make_menu_panel_local_error(
                'set_qq_command_panel_target',
                'op must be add/del'
            )
        this_msg = API.setCommandPanelTarget(
            get_SDK_bot_info_from_Event(target_event)
        )
        this_msg.metadata.panel_id = str(panel_id)
        this_msg.data.op = str(op)
        this_msg.data.user_openids = user_openids
        this_msg.data.group_openids = group_openids
        return event_action._run_raw_api(
            this_msg,
            'set_qq_command_panel_target',
            'PUT'
        )

    # 富媒体优先使用 URL；自定义音乐使用 audio 字段中的实际音频资源。
    def _get_message_resource(message_para):
        if message_para.data is None:
            return None
        if isinstance(message_para, OlivOS.messageAPI.PARA.music):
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
    def _get_local_resource_data(url: str, type_path: str = 'images'):
        if url.startswith('base64://'):
            return base64.b64decode(url[9:].encode('utf-8'))
        if url.startswith('data:') and ',' in url:
            data_meta, data_raw = url.split(',', 1)
            if data_meta.endswith(';base64'):
                return base64.b64decode(data_raw.encode('utf-8'))
            return parse.unquote_to_bytes(data_raw)

        url_parsed = parse.urlparse(url)
        if url_parsed.scheme == 'file':
            file_path = parse.unquote(url_parsed.path)
            if url_parsed.netloc != '':
                file_path = '//' + url_parsed.netloc + file_path
            if re.match(r'^/[a-zA-Z]:/', file_path):
                file_path = file_path[1:]
        else:
            file_path = url
        file_path = OlivOS.contentAPI.resourcePathTransform(type_path, file_path)
        with open(file_path, 'rb') as file_obj:
            return file_obj.read()

    # 频道远程图片走 image，本地/二进制图片走 file_image 表单字段
    def _get_channel_image_data(url: str):
        url_parsed = parse.urlparse(url)
        if url_parsed.scheme in ['http', 'https']:
            return {'image': url}
        try:
            file_data = event_action._get_local_resource_data(url, 'images')
            file_name = os.path.basename(parse.unquote(url_parsed.path))
            if file_name == '' or '.' not in file_name:
                file_name = str(uuid.uuid4()) + '.png'
            file_mime = mimetypes.guess_type(file_name)[0]
            if file_mime is None or not file_mime.startswith('image/'):
                file_mime = 'image/png'
            return {'file_image': (file_name, file_data, file_mime)}
        except Exception:
            traceback.print_exc()
            return None

    # QQ 富媒体必须先上传获取 file_info，再由 send_qq_msg 调用消息发送接口。
    # 远程资源交平台拉取；本地小文件 base64 直传，直传失败或超限时走文档的分片上传；
    # 成功结果按平台返回的 ttl 缓存，同一资源有效期内重发免重复上传。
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
            url_parsed = parse.urlparse(url)
            flag_remote = url_parsed.scheme in ['http', 'https']
            file_data = None
            if flag_remote:
                if type_path == 'files':
                    file_name = event_action._get_resource_file_name(
                        url,
                        type_path=type_path,
                        file_name=file_name
                    )
                resource_key = 'url:%s' % url
            else:
                file_data = event_action._get_local_resource_data(url, type_path)
                file_name = event_action._get_resource_file_name(
                    url,
                    type_path=type_path,
                    file_name=file_name
                )
                resource_key = 'md5:%s:%d' % (
                    hashlib.md5(file_data).hexdigest(),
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
                file_info = _get_cached_resource_upload(cache_key)
                if file_info is not None:
                    return file_info

            ttl = None
            if flag_remote:
                # 远程资源直接交给 QQ 平台拉取，避免 OlivOS 额外下载和重复编码。
                file_info, ttl, _ = event_action._upload_resource_direct(
                    target_event,
                    chat_id,
                    type_chat,
                    file_type,
                    url=url,
                    file_name=file_name,
                    flag_send_msg=flag_send_msg
                )
            else:
                if len(file_data) <= _policy.sdkResourceUploadDirectMaxSize:
                    file_info, ttl, rate_limited = event_action._upload_resource_direct(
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
                        file_info, ttl = event_action._upload_resource_chunked(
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
                    file_info, ttl = event_action._upload_resource_chunked(
                        target_event,
                        chat_id,
                        type_chat,
                        file_type,
                        file_data,
                        file_name,
                        flag_send_msg=flag_send_msg
                    )
            if file_info is not None and not flag_send_msg:
                _cache_resource_upload(cache_key, file_info, ttl)
            return file_info
        except Exception:
            traceback.print_exc()
            return None

    # 富媒体直传：远程资源传 url，本地资源传 base64 file_data；
    # 普通消息传输不直接发消息，upload_*_file 调用则将 flag_send_msg 设为 True。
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
        msg_upload_api = API.setResourcePictureUpload(get_SDK_bot_info_from_Event(target_event))
        msg_upload_api.resource_type = type_chat
        msg_upload_api.metadata.openid = str(chat_id)
        msg_upload_api.data.file_type = file_type
        msg_upload_api.data.file_name = file_name
        msg_upload_api.data.srv_send_msg = flag_send_msg
        if url is not None:
            msg_upload_api.data.url = url
        elif file_data is not None:
            msg_upload_api.data.file_data = base64.b64encode(file_data).decode('ascii')
        msg_upload_api.do_api('POST')
        file_info, ttl = event_action._parse_resource_upload_result(msg_upload_api)
        if file_info is None:
            event_action._check_qq_group_api_obj_suspect(
                target_event, type_chat, chat_id, msg_upload_api, 'resource_upload'
            )
        event_action._log_qq_upload(
            target_event,
            'direct',
            api_obj=msg_upload_api,
            flag_success=file_info is not None
        )
        return file_info, ttl, flag_send_msg and file_info is None and (
            getattr(msg_upload_api, '_qq_proactive_blocked', None) is not None
            or msg_upload_api.res_code == 429
            or event_action._get_api_error_code(init_api_json(msg_upload_api.res)) == _policy.QQ_PROACTIVE_RATE_ERROR
        )

    # 按文档的分片上传流程处理本地文件：预上传换取 upload_id 与分片预签名 URL，
    # 逐片 PUT 并确认，最后携带 upload_id 调用上传接口合并取 file_info。
    def _upload_resource_chunked(
        target_event,
        chat_id,
        type_chat,
        file_type,
        file_data,
        file_name,
        flag_send_msg=False
    ):
        sdk_bot_info = get_SDK_bot_info_from_Event(target_event)
        prepare_api = API.uploadPrepare(sdk_bot_info)
        prepare_api.resource_type = type_chat
        prepare_api.metadata.openid = str(chat_id)
        prepare_api.data.file_type = file_type
        prepare_api.data.file_size = str(len(file_data))
        prepare_api.data.file_name = file_name
        prepare_api.data.md5 = hashlib.md5(file_data).hexdigest()
        prepare_api.data.sha1 = hashlib.sha1(file_data).hexdigest()
        prepare_api.data.md5_10m = hashlib.md5(
            file_data[:_policy.sdkResourceUploadMd5_10mSize]
        ).hexdigest()
        prepare_api.do_api('POST')
        prepare_obj = init_api_json(prepare_api.res)
        flag_prepare_ok = (
            prepare_api.res_code is not None
            and 200 <= prepare_api.res_code < 300
            and type(prepare_obj) is dict
            and event_action._get_api_error_code(prepare_obj) in [None, 0]
        )
        upload_id = None
        if flag_prepare_ok:
            upload_id = prepare_obj.get('upload_id', None)
        else:
            event_action._check_qq_group_api_obj_suspect(
                target_event, type_chat, chat_id, prepare_api, 'resource_upload'
            )
        event_action._log_qq_upload(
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

        upload_parts = event_action._get_resource_upload_parts(prepare_obj, len(file_data))
        if upload_parts is None:
            event_action._log_qq_upload(
                target_event,
                'upload_prepare',
                detail='invalid parts in response'
            )
            return None, None

        upload_config = prepare_obj.get('upload_config', None)
        if type(upload_config) is not dict:
            upload_config = {}
        concurrency = event_action._get_upload_int(
            upload_config.get('concurrency', None), _policy.MEDIA_PART_DEFAULT_CONCURRENCY
        )
        concurrency = max(1, min(
            concurrency,
            _policy.sdkResourceUploadPartMaxConcurrency,
            len(upload_parts)
        ))
        retry_timeout = event_action._get_upload_float(
            upload_config.get('retry_timeout', None), _policy.MEDIA_PART_DEFAULT_RETRY_TIMEOUT
        )
        retry_delay = event_action._get_upload_float(
            upload_config.get('retry_delay', None), _policy.MEDIA_PART_DEFAULT_RETRY_DELAY
        )

        def upload_part_this(upload_part):
            return event_action._upload_resource_part(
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
            with ThreadPoolExecutor(max_workers=concurrency) as executor:
                part_results = list(executor.map(upload_part_this, upload_parts))
        else:
            part_results = []
            for upload_part in upload_parts:
                part_result = upload_part_this(upload_part)
                part_results.append(part_result)
                if not part_result:
                    break
        if len(part_results) != len(upload_parts) or not all(part_results):
            event_action._log_qq_upload(
                target_event,
                'upload_part',
                detail='chunk upload failed (%d/%d parts done)' % (
                    sum(1 for part_result in part_results if part_result),
                    len(upload_parts)
                )
            )
            return None, None
        event_action._log_qq_upload(
            target_event,
            'upload_part',
            detail='chunk upload completed (%d/%d parts)' % (
                len(part_results),
                len(upload_parts)
            ),
            flag_success=True
        )

        merge_api = API.setResourcePictureUpload(sdk_bot_info)
        merge_api.resource_type = type_chat
        merge_api.metadata.openid = str(chat_id)
        merge_api.data.file_type = file_type
        merge_api.data.file_name = file_name
        merge_api.data.upload_id = upload_id
        merge_api.data.srv_send_msg = flag_send_msg
        merge_api.do_api('POST')
        file_info, ttl = event_action._parse_resource_upload_result(merge_api)
        if file_info is None:
            event_action._check_qq_group_api_obj_suspect(
                target_event, type_chat, chat_id, merge_api, 'resource_upload'
            )
        event_action._log_qq_upload(
            target_event,
            'chunk_merge',
            api_obj=merge_api,
            flag_success=file_info is not None
        )
        return file_info, ttl

    # 上传单个分片：PUT 预签名 URL 成功后调用 upload_part_finish 确认，
    # 失败时按平台下发的 retry_delay/retry_timeout 重试。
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
        part_md5 = hashlib.md5(part_data).hexdigest()
        retry_deadline = time.monotonic() + retry_timeout
        attempt_count = 0
        while True:
            attempt_count += 1
            flag_put_ok = False
            try:
                # 预签名 URL 已含鉴权，不能附加额外头部，避免破坏签名校验。
                put_res = req.request(
                    'PUT',
                    upload_part['presigned_url'],
                    data=part_data,
                    timeout=_policy.sdkResourceUploadPartTimeout
                )
                flag_put_ok = 200 <= put_res.status_code < 300
                if target_event is not None:
                    put_text = getattr(put_res, 'text', None)
                    if put_text is None:
                        put_text = str(put_res)
                    event_action._log_qq_upload(
                        target_event,
                        'upload_part_put',
                        detail='part=%d attempt=%d HTTP %s response: %s' % (
                            upload_part['index'],
                            attempt_count,
                            str(put_res.status_code),
                            str(put_text)
                        ),
                        flag_success=flag_put_ok
                    )
            except Exception as exc:
                traceback.print_exc()
                if target_event is not None:
                    event_action._log_qq_upload(
                        target_event,
                        'upload_part_put',
                        detail='part=%d attempt=%d request exception: %s' % (
                            upload_part['index'],
                            attempt_count,
                            str(exc)
                        )
                    )
            if flag_put_ok:
                finish_api = API.uploadPartFinish(sdk_bot_info)
                finish_api.resource_type = type_chat
                finish_api.metadata.openid = str(chat_id)
                finish_api.data.upload_id = upload_id
                finish_api.data.part_index = upload_part['index']
                finish_api.data.block_size = str(upload_part['size'])
                finish_api.data.md5 = part_md5
                finish_api.do_api('POST')
                finish_obj = init_api_json(finish_api.res)
                flag_finish_ok = (
                    finish_api.res_code is not None
                    and 200 <= finish_api.res_code < 300
                    and (
                        type(finish_obj) is not dict
                        or event_action._get_api_error_code(finish_obj) in [None, 0]
                    )
                )
                event_action._log_qq_upload(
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
                event_action._check_qq_group_api_obj_suspect(
                    target_event, type_chat, chat_id, finish_api, 'resource_upload'
                )
            if (
                attempt_count >= _policy.sdkResourceUploadPartRetryMax
                or time.monotonic() + retry_delay >= retry_deadline
            ):
                return False
            time.sleep(retry_delay)

    # 解析预上传返回的分片列表并换算每片的数据范围；结构非法时返回 None。
    def _get_resource_upload_parts(prepare_obj, file_size):
        parts_raw = prepare_obj.get('parts', None)
        if type(parts_raw) is not list or len(parts_raw) == 0:
            return None
        block_size_default = event_action._get_upload_int(
            prepare_obj.get('block_size', None),
            _policy.sdkResourceUploadBlockSize
        )
        if block_size_default <= 0:
            block_size_default = _policy.sdkResourceUploadBlockSize
        parts_sorted = []
        for part_this in parts_raw:
            if type(part_this) is not dict:
                return None
            part_index = event_action._get_upload_int(part_this.get('index', None), -1)
            presigned_url = part_this.get('presigned_url', None)
            if (
                part_index < 0
                or type(presigned_url) is not str
                or presigned_url == ''
            ):
                return None
            part_block_size = event_action._get_upload_int(
                part_this.get('block_size', None),
                block_size_default
            )
            if part_block_size <= 0:
                part_block_size = block_size_default
            parts_sorted.append((part_index, presigned_url, part_block_size))
        parts_sorted.sort(key=lambda part_this: part_this[0])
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
    def _parse_resource_upload_result(api_obj):
        raw_obj = init_api_json(api_obj.res)
        if type(raw_obj) is not dict:
            return None, None
        if event_action._get_api_error_code(raw_obj) not in [None, 0]:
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
    def _get_resource_file_name(url, type_path='files', file_name=None):
        if type(file_name) is str and file_name.strip() != '':
            return file_name.strip()
        try:
            url_path = parse.urlparse(url).path
            base_name = os.path.basename(parse.unquote(url_path)).strip()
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
        return '%s.%s' % (str(uuid.uuid4()), ext_map.get(type_path, 'dat'))

    def _get_upload_int(value, default):
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    def _get_upload_float(value, default):
        try:
            value = float(value)
        except (TypeError, ValueError):
            return default
        if value <= 0:
            return default
        return value

    def _log_qq_upload(
        target_event,
        stage,
        api_obj=None,
        detail=None,
        flag_success=None
    ):
        if target_event is None or target_event.log_func is None:
            return
        if flag_success is True:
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
            detail_parts.append('no response detail')
        try:
            target_event.log_func(
                3,
                OlivOS.L10NAPI.t('OlivOS qqGuildv2SDK rich media upload [%s] failed: %s') % (
                    OlivOS.L10NAPI.t(qqUploadStageNames.get(str(stage), str(stage))),
                    ' | '.join(detail_parts)
                ),
                [
                    (target_event.getBotIDStr(), 'default'),
                    (modelName, 'default'),
                    ('setResourceUploadFast', 'callback')
                ]
            )
        except Exception:
            traceback.print_exc()


class inde_interface(OlivOS.API.inde_interface_T):
    @OlivOS.API.Event.callbackLogger(
        'qqGuildv2:send_message',
        ['chat_type', 'chat_id', 'message_ids', 'content']
    )
    def __send_message(
        target_event,
        chat_type,
        chat_id,
        message,
        reply_msg_id=None,
        quote_msg_id=None,
        flag_log=True,
        event_id=None
    ):
        if chat_type not in [
            'qq_group',
            'qq_private',
            'guild_channel',
            'guild_private'
        ]:
            return OlivOS.qqGuildv2SDK.event_action._make_local_result(
                chat_type,
                chat_id,
                'send',
                'unsupported chat_type'
            )
        message_obj = OlivOS.qqGuildv2SDK.event_action._normalize_outgoing_message(
            target_event,
            message
        )
        if not message_obj.active:
            return OlivOS.qqGuildv2SDK.event_action._make_local_result(
                chat_type,
                chat_id,
                'send',
                'message parse failed'
            )
        if chat_type in ['qq_group', 'qq_private']:
            return OlivOS.qqGuildv2SDK.event_action.send_qq_msg(
                target_event,
                chat_id,
                message_obj,
                reply_msg_id=reply_msg_id,
                flag_direct=chat_type == 'qq_private',
                quote_msg_id=quote_msg_id,
                event_id=event_id
            )
        return OlivOS.qqGuildv2SDK.event_action.send_msg(
            target_event,
            chat_id,
            message_obj,
            reply_msg_id=reply_msg_id,
            flag_direct=chat_type == 'guild_private',
            quote_msg_id=quote_msg_id
        )

    def send_message(
        self,
        chat_type,
        chat_id,
        message,
        reply_msg_id=None,
        quote_msg_id=None,
        flag_log=True,
        remote=False,
        event_id=None
    ):
        if remote:
            return None
        return inde_interface.__send_message(
            self.event,
            chat_type,
            chat_id,
            message,
            reply_msg_id=reply_msg_id,
            quote_msg_id=quote_msg_id,
            flag_log=flag_log,
            event_id=event_id
        )

    @OlivOS.API.Event.callbackLogger(
        'qqGuildv2:send_qq_message',
        ['chat_type', 'chat_id', 'message_ids', 'content']
    )
    def __send_qq_message(
        target_event,
        chat_type,
        chat_id,
        message,
        reply_msg_id=None,
        quote_msg_id=None,
        flag_log=True,
        event_id=None
    ):
        if chat_type not in ['qq_group', 'qq_private']:
            return OlivOS.qqGuildv2SDK.event_action._make_local_result(
                chat_type,
                chat_id,
                'send',
                'send_qq_message only supports qq_group and qq_private'
            )
        message_obj = OlivOS.qqGuildv2SDK.event_action._normalize_outgoing_message(
            target_event,
            message
        )
        if not message_obj.active:
            return OlivOS.qqGuildv2SDK.event_action._make_local_result(
                chat_type,
                chat_id,
                'send',
                'message parse failed'
            )
        return OlivOS.qqGuildv2SDK.event_action.send_qq_msg(
            target_event,
            chat_id,
            message_obj,
            reply_msg_id=reply_msg_id,
            flag_direct=chat_type == 'qq_private',
            quote_msg_id=quote_msg_id,
            event_id=event_id
        )

    def send_qq_message(
        self,
        chat_type,
        chat_id,
        message,
        reply_msg_id=None,
        quote_msg_id=None,
        flag_log=True,
        remote=False,
        event_id=None
    ):
        if remote:
            return None
        return inde_interface.__send_qq_message(
            self.event,
            chat_type,
            chat_id,
            message,
            reply_msg_id=reply_msg_id,
            quote_msg_id=quote_msg_id,
            flag_log=flag_log,
            event_id=event_id
        )

    @OlivOS.API.Event.callbackLogger(
        'qqGuildv2:delete_message',
        ['chat_type', 'chat_id', 'message_id', 'http_status']
    )
    def __delete_message(
        target_event,
        chat_type,
        chat_id,
        message_id,
        flag_log=True
    ):
        return OlivOS.qqGuildv2SDK.event_action.delete_message(
            target_event,
            chat_type,
            chat_id,
            message_id
        )

    def delete_message(
        self,
        chat_type,
        chat_id,
        message_id,
        flag_log=True,
        remote=False
    ):
        if remote:
            return None
        return inde_interface.__delete_message(
            self.event,
            chat_type,
            chat_id,
            message_id,
            flag_log=flag_log
        )

    @OlivOS.API.Event.callbackLogger(
        'qqGuildv2:create_markdown_message',
        ['chat_type', 'chat_id', 'message_id', 'content']
    )
    def __create_markdown_message(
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
        flag_log=True
    ):
        return OlivOS.qqGuildv2SDK.event_action.create_markdown_message(
            target_event=target_event,
            chat_type=chat_type,
            chat_id=chat_id,
            markdown=markdown,
            msg_id=msg_id,
            event_id=event_id,
            keyboard=keyboard,
            quote_msg_id=quote_msg_id,
            force_verify_image_resource=force_verify_image_resource,
            local_images=local_images,
            force_active=force_active,
            image_sizes=image_sizes
        )

    def create_markdown_message(
        self,
        chat_type,
        chat_id,
        markdown,
        msg_id=None,
        event_id=None,
        keyboard=None,
        quote_msg_id=None,
        flag_log=True,
        remote=False,
        force_verify_image_resource=None,
        local_images=None,
        force_active=False,
        image_sizes=None
    ):
        res_data = None
        if remote:
            pass
        else:
            res_data = inde_interface.__create_markdown_message(
                self.event,
                chat_type,
                chat_id,
                markdown,
                msg_id=msg_id,
                event_id=event_id,
                keyboard=keyboard,
                quote_msg_id=quote_msg_id,
                force_verify_image_resource=force_verify_image_resource,
                local_images=local_images,
                force_active=force_active,
                image_sizes=image_sizes,
                flag_log=flag_log
            )
        return res_data

    @OlivOS.API.Event.callbackLogger(
        'qqGuildv2:upload_markdown_image',
        ['image_id', 'width', 'height', 'http_status']
    )
    def __upload_markdown_image(
        target_event,
        resource,
        flag_log=True
    ):
        return OlivOS.qqGuildv2SDK.event_action.upload_markdown_image(
            target_event=target_event,
            resource=resource
        )

    def upload_markdown_image(
        self,
        resource,
        flag_log=True,
        remote=False
    ):
        if remote:
            return None
        return inde_interface.__upload_markdown_image(
            self.event,
            resource,
            flag_log=flag_log
        )

    @OlivOS.API.Event.callbackLogger(
        'qqGuildv2:delete_markdown_image',
        ['image_id', 'http_status']
    )
    def __delete_markdown_image(
        target_event,
        image_id,
        flag_log=True
    ):
        return OlivOS.qqGuildv2SDK.event_action.delete_markdown_image(
            target_event=target_event,
            image_id=image_id
        )

    def delete_markdown_image(
        self,
        image_id,
        flag_log=True,
        remote=False
    ):
        if remote:
            return None
        return inde_interface.__delete_markdown_image(
            self.event,
            image_id,
            flag_log=flag_log
        )

    @OlivOS.API.Event.callbackLogger(
        'qqGuildv2:get_markdown_images',
        ['total', 'http_status']
    )
    def __get_markdown_images(
        target_event,
        cursor=None,
        flag_log=True
    ):
        return OlivOS.qqGuildv2SDK.event_action.get_markdown_images(
            target_event=target_event,
            cursor=cursor
        )

    def get_markdown_images(
        self,
        cursor=None,
        flag_log=True,
        remote=False
    ):
        if remote:
            return None
        return inde_interface.__get_markdown_images(
            self.event,
            cursor=cursor,
            flag_log=flag_log
        )

    @OlivOS.API.Event.callbackLogger(
        'qqGuildv2:create_card_message',
        ['chat_type', 'chat_id', 'message_id', 'content']
    )
    def __create_card_message(
        target_event,
        chat_type,
        chat_id,
        card,
        msg_id=None,
        event_id=None,
        keyboard=None,
        quote_msg_id=None,
        force_active=False,
        flag_log=True
    ):
        return OlivOS.qqGuildv2SDK.event_action.create_card_message(
            target_event=target_event,
            chat_type=chat_type,
            chat_id=chat_id,
            card=card,
            msg_id=msg_id,
            event_id=event_id,
            keyboard=keyboard,
            quote_msg_id=quote_msg_id,
            force_active=force_active
        )

    def create_card_message(
        self,
        chat_type,
        chat_id,
        card,
        msg_id=None,
        event_id=None,
        keyboard=None,
        quote_msg_id=None,
        flag_log=True,
        remote=False,
        force_active=False
    ):
        res_data = None
        if remote:
            pass
        else:
            res_data = inde_interface.__create_card_message(
                self.event,
                chat_type,
                chat_id,
                card,
                msg_id=msg_id,
                event_id=event_id,
                keyboard=keyboard,
                quote_msg_id=quote_msg_id,
                force_active=force_active,
                flag_log=flag_log
            )
        return res_data

    @OlivOS.API.Event.callbackLogger(
        'qqGuildv2:group_management_api',
        ['operation', 'http_status']
    )
    def __call_qq_group_api(
        target_event,
        action_name,
        action_args=(),
        action_kwargs=None,
        flag_log=True
    ):
        if action_kwargs is None:
            action_kwargs = {}
        action_func = getattr(OlivOS.qqGuildv2SDK.event_action, action_name)
        return action_func(target_event, *action_args, **action_kwargs)

    def _call_qq_group_api(
        self,
        action_name,
        action_args=(),
        action_kwargs=None,
        flag_log=True,
        remote=False
    ):
        if remote:
            return None
        return inde_interface.__call_qq_group_api(
            self.event,
            action_name,
            action_args=action_args,
            action_kwargs=action_kwargs,
            flag_log=flag_log
        )

    def get_qq_group_restrict_chat_setting(
        self,
        group_openid,
        flag_log=True,
        remote=False
    ):
        return self._call_qq_group_api(
            'get_qq_group_restrict_chat_setting',
            (group_openid,),
            flag_log=flag_log,
            remote=remote
        )

    def set_qq_group_restrict_chat_setting(
        self,
        group_openid,
        members,
        flag_log=True,
        remote=False
    ):
        return self._call_qq_group_api(
            'set_qq_group_restrict_chat_setting',
            (group_openid, members),
            flag_log=flag_log,
            remote=remote
        )

    @OlivOS.API.Event.callbackLogger(
        'qqGuildv2:get_qq_group_member_cache'
    )
    def __get_qq_group_member_cache(target_event, group_openid, flag_log=False):
        bot_info = getattr(target_event, 'bot_info', None)
        bot_hash = getattr(bot_info, 'hash', None)
        if bot_hash is None or str(bot_hash) == '':
            res_data = OlivOS.contentAPI.api_result_data_template.get_group_member_list()
            res_data['extra'] = {
                'source': 'cache',
                'members_state': 'active',
                'verified_at': None,
                'complete': False,
                'partial': True,
                'api_denied': False,
                'stale_count': 0,
                'placeholder_count': 0
            }
            return res_data
        return _build_qq_group_member_list_result(str(bot_hash), group_openid)

    def get_qq_group_member_cache(
        self,
        group_openid,
        flag_log=False,
        remote=False
    ):
        """只读本地成员缓存(不发网络请求)，返回 {active, data, extra} 结构。

        返回结构与统一层 get_group_member_list 一致，方便插件复用同一套解析代码；
        不会发起网络请求，也不会触发后台续翻；默认关闭 2 级回调日志（可传 flag_log=True 开启）。
        """
        if remote:
            return None
        return inde_interface.__get_qq_group_member_cache(
            self.event,
            group_openid,
            flag_log=flag_log
        )

    @OlivOS.API.Event.callbackLogger(
        'qqGuildv2:refresh_qq_group_member_list',
        ['operation', 'pages', 'member_count']
    )
    def __refresh_qq_group_member_list(target_event, group_openid, flag_log=True):
        bot_info = getattr(target_event, 'bot_info', None)
        bot_hash = getattr(bot_info, 'hash', None)
        if bot_hash is None or str(bot_hash) == '':
            return OlivOS.qqGuildv2SDK.event_action._make_local_result(
                'qq_group',
                group_openid,
                'refresh_qq_group_member_list',
                'bot_info is required'
            )
        bot_hash = str(bot_hash)
        gid = None if group_openid is None else str(group_openid)
        if gid is None or gid == '':
            return OlivOS.qqGuildv2SDK.event_action._make_local_result(
                'qq_group',
                group_openid,
                'refresh_qq_group_member_list',
                'group_openid is required'
            )
        remaining_pages = _get_qq_group_warm_daily_remaining(bot_hash)
        if remaining_pages <= 0:
            return OlivOS.qqGuildv2SDK.event_action._make_local_result(
                'qq_group',
                gid,
                'refresh_qq_group_member_list',
                'daily page budget exhausted'
            )
        cooldown_key = (bot_hash, gid)
        now = time.monotonic()
        with sdkQQGroupRefreshCooldownLock:
            until = sdkQQGroupRefreshCooldown.get(cooldown_key, 0.0)
            if until > now:
                return OlivOS.qqGuildv2SDK.event_action._make_local_result(
                    'qq_group',
                    gid,
                    'refresh_qq_group_member_list',
                    'refresh cooldown'
                )
            expired = [k for k, v in sdkQQGroupRefreshCooldown.items() if v <= now]
            for expired_key in expired:
                sdkQQGroupRefreshCooldown.pop(expired_key, None)
            sdkQQGroupRefreshCooldown[cooldown_key] = (
                now + _policy.sdkQQGroupRefreshCooldownSeconds
            )
        res_data = OlivOS.qqGuildv2SDK.event_action.refresh_qq_group_member_list(
            target_event,
            gid,
            max_pages=min(_policy.GROUP_MEMBER_REFRESH_MAX_PAGES, remaining_pages)
        )
        pages = res_data.get('data', {}).get('pages', 0) if isinstance(res_data, dict) else 0
        if pages > 0:
            _add_qq_group_warm_daily_pages(bot_hash, pages)
        return res_data

    def refresh_qq_group_member_list(
        self,
        group_openid,
        flag_log=True,
        remote=False
    ):
        """显式触发一次全量刷新(走限流与预算)，返回 universal_result。

        本方法为同步全量翻页，会阻塞当前调用线程，不要在消息回调里直接调；
        仅适合在定时任务或后台线程中按需触发，同一群 60 秒内冷却防重入。
        """
        if remote:
            return None
        return inde_interface.__refresh_qq_group_member_list(
            self.event,
            group_openid,
            flag_log=flag_log
        )

    def get_qq_group_join_request_list(
        self,
        group_openid,
        cursor=None,
        limit=None,
        flag_log=True,
        remote=False
    ):
        return self._call_qq_group_api(
            'get_qq_group_join_request_list',
            (group_openid,),
            {'cursor': cursor, 'limit': limit},
            flag_log=flag_log,
            remote=remote
        )

    def approve_qq_group_join_request(
        self,
        group_openid,
        member_openid,
        op,
        join_request_id=None,
        reject_reason=None,
        add_to_member_blacklist=None,
        flag_log=True,
        remote=False
    ):
        return self._call_qq_group_api(
            'approve_qq_group_join_request',
            (group_openid, member_openid, op),
            {
                'join_request_id': join_request_id,
                'reject_reason': reject_reason,
                'add_to_member_blacklist': add_to_member_blacklist
            },
            flag_log=flag_log,
            remote=remote
        )

    def get_qq_join_approval_strategy_list(
        self,
        cursor=None,
        limit=None,
        flag_log=True,
        remote=False
    ):
        return self._call_qq_group_api(
            'get_qq_join_approval_strategy_list',
            action_kwargs={'cursor': cursor, 'limit': limit},
            flag_log=flag_log,
            remote=remote
        )

    def create_qq_join_approval_strategy(
        self,
        group_openids=None,
        group_ids=None,
        is_enable=None,
        expire_at=None,
        remark=None,
        flag_log=True,
        remote=False
    ):
        return self._call_qq_group_api(
            'create_qq_join_approval_strategy',
            action_kwargs={
                'group_openids': group_openids,
                'group_ids': group_ids,
                'is_enable': is_enable,
                'expire_at': expire_at,
                'remark': remark
            },
            flag_log=flag_log,
            remote=remote
        )

    def patch_qq_join_approval_strategy(
        self,
        strategy_id,
        is_enable=None,
        expire_at=None,
        group_action=None,
        remark=None,
        flag_log=True,
        remote=False
    ):
        return self._call_qq_group_api(
            'patch_qq_join_approval_strategy',
            (strategy_id,),
            {
                'is_enable': is_enable,
                'expire_at': expire_at,
                'group_action': group_action,
                'remark': remark
            },
            flag_log=flag_log,
            remote=remote
        )

    def delete_qq_join_approval_strategy(
        self,
        strategy_id,
        flag_log=True,
        remote=False
    ):
        return self._call_qq_group_api(
            'delete_qq_join_approval_strategy',
            (strategy_id,),
            flag_log=flag_log,
            remote=remote
        )

    def execute_qq_join_approval_strategy(
        self,
        strategy_id,
        flag_log=True,
        remote=False
    ):
        return self._call_qq_group_api(
            'execute_qq_join_approval_strategy',
            (strategy_id,),
            flag_log=flag_log,
            remote=remote
        )

    def update_qq_join_approval_strategy_whitelist(
        self,
        strategy_id,
        op,
        whitelist_users,
        flag_log=True,
        remote=False
    ):
        return self._call_qq_group_api(
            'update_qq_join_approval_strategy_whitelist',
            (strategy_id, op, whitelist_users),
            flag_log=flag_log,
            remote=remote
        )

    def generate_url_link(self, callback_data=None, flag_log=True, remote=False):
        """callback_data 可省略，最长 32 字符；链接位于返回值 ['data']['response']['data']['url']。"""
        return self._call_qq_group_api(
            'generate_url_link',
            action_kwargs={'callback_data': callback_data},
            flag_log=flag_log,
            remote=remote
        )

    def get_qq_global_menu(self, flag_log=True, remote=False):
        return self._call_qq_group_api(
            'get_qq_global_menu',
            flag_log=flag_log,
            remote=remote
        )

    def set_qq_global_menu(self, menu=None, flag_log=True, remote=False):
        return self._call_qq_group_api(
            'set_qq_global_menu',
            action_kwargs={'menu': menu},
            flag_log=flag_log,
            remote=remote
        )

    def get_qq_command_panel_list(
        self,
        scope,
        cursor=None,
        limit=None,
        flag_log=True,
        remote=False
    ):
        return self._call_qq_group_api(
            'get_qq_command_panel_list',
            (scope,),
            {'cursor': cursor, 'limit': limit},
            flag_log=flag_log,
            remote=remote
        )

    def create_qq_command_panel(
        self,
        scope,
        panel,
        target_type=None,
        user_openids=None,
        group_openids=None,
        flag_log=True,
        remote=False
    ):
        return self._call_qq_group_api(
            'create_qq_command_panel',
            (scope, panel),
            {
                'target_type': target_type,
                'user_openids': user_openids,
                'group_openids': group_openids
            },
            flag_log=flag_log,
            remote=remote
        )

    def get_qq_command_panel(self, panel_id, flag_log=True, remote=False):
        return self._call_qq_group_api(
            'get_qq_command_panel',
            (panel_id,),
            flag_log=flag_log,
            remote=remote
        )

    def set_qq_command_panel(
        self,
        panel_id,
        panel,
        flag_log=True,
        remote=False
    ):
        return self._call_qq_group_api(
            'set_qq_command_panel',
            (panel_id, panel),
            flag_log=flag_log,
            remote=remote
        )

    def delete_qq_command_panel(self, panel_id, flag_log=True, remote=False):
        return self._call_qq_group_api(
            'delete_qq_command_panel',
            (panel_id,),
            flag_log=flag_log,
            remote=remote
        )

    def set_qq_command_panel_target(
        self,
        panel_id,
        op,
        user_openids=None,
        group_openids=None,
        flag_log=True,
        remote=False
    ):
        return self._call_qq_group_api(
            'set_qq_command_panel_target',
            (panel_id, op),
            {
                'user_openids': user_openids,
                'group_openids': group_openids
            },
            flag_log=flag_log,
            remote=remote
        )


class markdown_tag:
    qqAtUserReg = re.compile(
        r'<qqbot-at-user\s+id=(["\'])([^"\']+)\1\s*/>'
    )
    qqAtEveryoneReg = re.compile(r'<qqbot-at-everyone\s*/>')

    def at_para(message_para, allow_at_all=True, flag_qq=True):
        if not isinstance(message_para, OlivOS.messageAPI.PARA.at):
            return ''
        user_id = str(message_para.data.get('id', ''))
        if user_id == 'all':
            if allow_at_all:
                return '<qqbot-at-everyone />' if flag_qq else '@everyone'
            return ''
        if user_id == '':
            return ''
        return markdown_tag.at_user(user_id, flag_qq=flag_qq)

    def at_user(user_id, flag_qq=True):
        if flag_qq:
            return '<qqbot-at-user id="%s" />' % str(user_id)
        return '<@!%s>' % str(user_id)

    def normalize_guild_text(text, allow_at_all=True):
        text = markdown_tag.qqAtUserReg.sub(
            lambda match: markdown_tag.at_user(match.group(2), flag_qq=False),
            str(text)
        )
        return markdown_tag.qqAtEveryoneReg.sub(
            '@everyone' if allow_at_all else '',
            text
        )

    def cmd_enter(text):
        return '<qqbot-cmd-enter text="%s" />' % parse.quote(str(text), safe='')

    def cmd_input(text, show=None, reference=False):
        res = '<qqbot-cmd-input text="%s"' % parse.quote(str(text), safe='')
        if show is not None:
            res += ' show="%s"' % parse.quote(str(show), safe='')
        res += ' reference="%s" />' % ('true' if reference else 'false')
        return res


def _remove_qq_seq(key, record):
    sdkMsgidinfo.pop(key)
    if 'source_key' in record:
        _qq_seq_origins.pop(record['source_key'], None)


def _remember_qq_seq_source(key, record, source):
    source_key, origin = source
    if 'source_key' not in record:
        record['source_key'] = source_key
        _qq_seq_origins[source_key] = key
    if origin is not None and 'origin' not in record:
        record['origin'] = origin
        heappush(_qq_seq_deadlines, (origin[3], key))


def _prune_qq_msgidinfo(now):
    while _qq_seq_deadlines and _qq_seq_deadlines[0][0] <= now:
        expires_at, key = heappop(_qq_seq_deadlines)
        record = sdkMsgidinfo.get(key)
        if record is not None and 'origin' in record and record['origin'][3] == expires_at:
            _remove_qq_seq(key, record)
    # 顺序按第一次分配保存；未过期的序号不能因容量被逐出。
    while sdkMsgidinfo:
        oldest_key = next(iter(sdkMsgidinfo))
        oldest = sdkMsgidinfo[oldest_key]
        if now - oldest['created_at'] < _policy.sdkMsgidinfoTTL:
            break
        _remove_qq_seq(oldest_key, oldest)


def get_msgid(key: str, max_seq=None, *, source=None):
    """线程安全地分配被动回复序号；0 表示缓存已满，None 表示次数超限。"""
    key = str(key)
    now = time.monotonic()
    with sdkMsgidinfoLock:
        _prune_qq_msgidinfo(now)
        cache_data = sdkMsgidinfo.get(key)
        # 不逐出仍有效的旧 key，避免同一 msg_id 从 seq=1 重新开始而绕过上限。
        if cache_data is None and len(sdkMsgidinfo) >= _policy.sdkMsgidinfoMaxSize:
            return 0
        next_seq = 1 if cache_data is None else cache_data['seq'] + 1
        if max_seq is not None and next_seq > max_seq:
            return None
        if cache_data is None:
            cache_data = {'created_at': now}
            sdkMsgidinfo[key] = cache_data
        cache_data['seq'] = next_seq
        cache_data['updated_at'] = now
        if source is not None:
            _remember_qq_seq_source(key, cache_data, source)
        return next_seq


def use_eventid(key: str, max_count: int, ttl: float):
    """登记 event_id 被动回复次数；event_id 不发送 msg_seq。"""
    key = str(key)
    now = time.monotonic()
    with sdkEventidinfoLock:
        expired_keys = [
            cache_key
            for cache_key, cache_data in sdkEventidinfo.items()
            if now - cache_data['created_at'] >= cache_data['ttl']
        ]
        for cache_key in expired_keys:
            sdkEventidinfo.pop(cache_key, None)

        cache_data = sdkEventidinfo.get(key)
        if cache_data is None and len(sdkEventidinfo) >= _policy.sdkEventidinfoMaxSize:
            return 0
        next_count = 1 if cache_data is None else cache_data['count'] + 1
        if next_count > max_count:
            return None
        sdkEventidinfo[key] = {
            'count': next_count,
            'created_at': now if cache_data is None else cache_data['created_at'],
            'updated_at': now,
            'ttl': float(ttl)
        }
        return next_count


def _acquire_delete_rate(bot_hash):
    """遵循 QQ 撤回接口每个机器人 10 QPS 的限制。"""
    bot_hash = str(bot_hash)
    now = time.monotonic()
    with sdkDeleteRateInfoLock:
        history = sdkDeleteRateInfo.setdefault(bot_hash, deque())
        while history and now - history[0] >= _policy.QQ_DELETE_RATE_WINDOW:
            history.popleft()
        if _qq_rate_retry_after(history, now, _policy.QQ_DELETE_RATE_WINDOW, _policy.QQ_DELETE_RATE_LIMIT):
            return False
        history.append(now)
        return True


def _register_qq_forward_message(bot_hash, forward_id, messages):
    global sdkForwardMessageInfoLastCleanup
    if forward_id is None:
        return
    bot_hash = str(bot_hash)
    forward_id = str(forward_id)
    now = time.monotonic()
    with sdkForwardMessageInfoLock:
        if now - sdkForwardMessageInfoLastCleanup >= _policy.MESSAGE_CACHE_SWEEP_INTERVAL:
            expired_keys = [
                key_this
                for key_this, data_this in sdkForwardMessageInfo.items()
                if data_this['expires_at'] <= now
            ]
            for key_this in expired_keys:
                sdkForwardMessageInfo.pop(key_this, None)
            sdkForwardMessageInfoLastCleanup = now
        cache_key = (bot_hash, forward_id)
        if (
            cache_key not in sdkForwardMessageInfo
            and len(sdkForwardMessageInfo) >= _policy.sdkForwardMessageInfoMaxSize
        ):
            oldest_key = min(
                sdkForwardMessageInfo,
                key=lambda key_this: sdkForwardMessageInfo[key_this]['expires_at']
            )
            sdkForwardMessageInfo.pop(oldest_key, None)
        sdkForwardMessageInfo[cache_key] = {
            'messages': copy.deepcopy(messages),
            'expires_at': now + _policy.sdkForwardMessageInfoTTL
        }


def _get_qq_forward_message(bot_hash, forward_id):
    if forward_id is None:
        return None
    cache_key = (str(bot_hash), str(forward_id))
    now = time.monotonic()
    with sdkForwardMessageInfoLock:
        cache_data = sdkForwardMessageInfo.get(cache_key, None)
        if cache_data is None:
            return None
        if cache_data['expires_at'] <= now:
            sdkForwardMessageInfo.pop(cache_key, None)
            return None
        return copy.deepcopy(cache_data['messages'])


def _get_cached_resource_upload(cache_key):
    """命中未过期的 file_info 缓存时直接复用，避免重复上传同一富媒体资源。"""
    now = time.monotonic()
    with sdkResourceUploadInfoLock:
        cache_data = sdkResourceUploadInfo.get(cache_key, None)
        if cache_data is None:
            return None
        if cache_data['expires_at'] <= now:
            sdkResourceUploadInfo.pop(cache_key, None)
            return None
        return cache_data['file_info']


def _cache_resource_upload(cache_key, file_info, ttl):
    """按平台返回的 ttl 缓存 file_info；0 表示长期有效，其余留出安全余量。"""
    try:
        ttl_value = float(ttl)
    except (TypeError, ValueError):
        return
    if ttl_value < 0:
        return
    now = time.monotonic()
    if ttl_value == 0:
        expires_at = now + _policy.sdkResourceUploadTTLLongTerm
    else:
        ttl_value -= _policy.sdkResourceUploadTTLMargin
        if ttl_value <= 0:
            return
        expires_at = now + ttl_value
    with sdkResourceUploadInfoLock:
        if (
            cache_key not in sdkResourceUploadInfo
            and len(sdkResourceUploadInfo) >= _policy.sdkResourceUploadInfoMaxSize
        ):
            expired_keys = [
                key_this
                for key_this, data_this in sdkResourceUploadInfo.items()
                if data_this['expires_at'] <= now
            ]
            for key_this in expired_keys:
                sdkResourceUploadInfo.pop(key_this, None)
            if len(sdkResourceUploadInfo) >= _policy.sdkResourceUploadInfoMaxSize:
                oldest_key = min(
                    sdkResourceUploadInfo,
                    key=lambda key_this: sdkResourceUploadInfo[key_this]['expires_at']
                )
                sdkResourceUploadInfo.pop(oldest_key, None)
        sdkResourceUploadInfo[cache_key] = {
            'file_info': file_info,
            'expires_at': expires_at
        }


def init_api_json(raw_str):
    res_data = None
    tmp_obj = None
    flag_is_active = False
    try:
        tmp_obj = json.loads(raw_str)
    except Exception:
        tmp_obj = None
    if type(tmp_obj) is dict:
        flag_is_active = True
    if flag_is_active:
        if type(tmp_obj) is dict:
            res_data = tmp_obj.copy()
        elif type(tmp_obj) is list:
            res_data = tmp_obj.copy()
    return res_data


def init_api_do_mapping(src_type, src_data):
    if type(src_data) is src_type:
        return src_data


def init_api_do_mapping_for_dict(src_data, path_list, src_type):
    res_data = None
    tmp_src_data = src_data
    for path_list_this in path_list:
        if type(tmp_src_data) is dict:
            if path_list_this in tmp_src_data:
                tmp_src_data = tmp_src_data[path_list_this]
            else:
                return None
        else:
            return None
    res_data = init_api_do_mapping(src_type, tmp_src_data)
    return res_data


class API_common(object):
    class getAppAccessToken(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = self.data_T()
            self.metadata = None
            self.host = sdkAPIHost['bots']
            self.route = sdkAPIRoute['getAppAccessToken']

        class data_T(object):
            def __init__(self):
                self.appId = None
                self.clientSecret = None

    class getGateway(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = None
            self.metadata = None
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['gateway']

    class getMe(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = None
            self.metadata = None
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['users'] + '/@me'

    # GET /v2/users/{openid}/info 获取用户基本信息（10 QPM）。非好友 40184001。
    class getQQUserInfo(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = None
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['qq_users'] + '/{openid}/info'

        class metadata_T(object):
            def __init__(self):
                self.openid = '-1'

    # POST /v2/generate_url_link (50 QPS)，响应为 {"data": {"url": "..."}}。
    class generateUrlLink(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = self.data_T()
            self.metadata = None
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['generate_url_link']

        class data_T(object):
            def __init__(self):
                self.callback_data = None  # 可选，最长 32 字符，添加好友时透传。

    # ============ 互动回调应答 ============
    # PUT /interactions/{interaction_id} 对 INTERACTION_CREATE 的应答(code: 0成功 1操作失败 2操作频繁 3重复操作 4没有权限 5仅管理员操作)
    class putInteraction(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = self.data_T()
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['interactions'] + '/{interaction_id}'

        class metadata_T(object):
            def __init__(self):
                self.interaction_id = '-1'

        class data_T(object):
            def __init__(self):
                self.code = None  # int

    # ============ 自定义菜单 / 指令面板 ============
    # GET /v2/menu 查询全局自定义菜单(仅 C2C,30 QPM)
    class getGlobalMenu(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = None
            self.metadata = None
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['menu']

    # PUT /v2/menu 修改全局自定义菜单(仅 C2C,5 QPM,覆盖完整菜单)
    class setGlobalMenu(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = self.data_T()
            self.metadata = None
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['menu']

        class data_T(object):
            def __init__(self):
                self.menu = None  # Menu {items:[MenuItem]}

    # GET /v2/panels 查询指令面板列表(query: scope/cursor/limit,30 QPM)
    class getCommandPanels(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = None
            self.metadata = None
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['panels']

    # POST /v2/panels 创建指令面板(10 QPM,每机器人最多 20 个)
    class createCommandPanel(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = self.data_T()
            self.metadata = None
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['panels']

        class data_T(object):
            def __init__(self):
                self.scope = None          # c2c/group/channel/dm
                self.target_type = None    # all/specific
                self.user_openids = None   # list[str], 仅 c2c+specific
                self.group_openids = None  # list[str], 仅 group+specific
                self.panel = None          # Panel {items, remark, version}

    # GET /v2/panels/{panel_id} 查询指令面板详情(30 QPM)
    class getCommandPanel(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = None
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['panels'] + '/{panel_id}'

        class metadata_T(object):
            def __init__(self):
                self.panel_id = '-1'

    # PUT /v2/panels/{panel_id} 修改指令面板(10 QPM,不影响关联对象)
    class setCommandPanel(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = self.data_T()
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['panels'] + '/{panel_id}'

        class metadata_T(object):
            def __init__(self):
                self.panel_id = '-1'

        class data_T(object):
            def __init__(self):
                self.panel = None  # Panel {items, remark, version}

    # DELETE /v2/panels/{panel_id} 删除指令面板(10 QPM)
    class deleteCommandPanel(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = None
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['panels'] + '/{panel_id}'

        class metadata_T(object):
            def __init__(self):
                self.panel_id = '-1'

    # PUT /v2/panels/{panel_id}/target 修改指令面板关联对象(60 QPM)
    class setCommandPanelTarget(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = self.data_T()
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['panels'] + '/{panel_id}/target'

        class metadata_T(object):
            def __init__(self):
                self.panel_id = '-1'

        class data_T(object):
            def __init__(self):
                self.op = None             # add/del
                self.user_openids = None   # list[str], 仅 c2c
                self.group_openids = None  # list[str], 仅 group

    # ============ QQ 图片素材管理 ============
    class prepareMediaImage(api_templet):
        """POST /v2/media-images/prepare：申请图片直传任务。"""
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = self.data_T()
            self.metadata = None
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['media_images'] + '/prepare'

        class data_T(object):
            def __init__(self):
                self.file_name = None
                self.file_size = None
                self.content_type = None
                self.md5 = None
                self.sha1 = None

    class completeMediaImage(api_templet):
        """POST /v2/media-images/complete：完成图片上传。"""
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = self.data_T()
            self.metadata = None
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['media_images'] + '/complete'

        class data_T(object):
            def __init__(self):
                self.upload_id = None
                self.md5 = None

    class getMediaImages(api_templet):
        """GET /v2/media-images：分页查询有效图片。"""
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = None
            self.metadata = None
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['media_images']

    class deleteMediaImage(api_templet):
        """DELETE /v2/media-images/{image_id}/delete：删除图片素材。"""
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = None
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['media_images'] + '/{image_id}/delete'

        class metadata_T(object):
            def __init__(self):
                self.image_id = '-1'

    class uploadMediaImage(api_templet):
        """使用 prepare 返回的预签名 URL 以 PUT 直传图片二进制。"""
        def __init__(self, upload_url=None, content_type=None, file_data=None):
            api_templet.__init__(self)
            self.upload_url = upload_url
            self.content_type = content_type
            self.file_data = file_data
            self.res_headers = None

        def do_api(self, req_type='PUT'):
            self.res = None
            self.res_code = None
            try:
                response = req.request(
                    'PUT', self.upload_url,
                    headers={'Content-Type': self.content_type},
                    data=self.file_data,
                    timeout=_policy.qqMediaImagePutTimeout
                )
                self.res = response.text
                self.res_code = response.status_code
                self.res_headers = response.headers
                return response.text
            except Exception:
                return None

    # ============ QQ 富媒体上传 ============
    # 名称保留以兼容已有内部引用，实际支持图片、视频、语音和文件。
    # 直传时携带 url 或 file_data；分片上传完成后携带 upload_id 请求合并，两者均返回 file_info。
    class setResourcePictureUpload(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = self.data_T()
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['qq_groups'] + '/{openid}/files'
            self.resource_type = 'qq_groups'

        class data_T(object):
            def __init__(self):
                self.file_type = None  # 1 图片、2 视频、3 语音、4 文件
                self.url = None        # 远程资源 URL
                self.srv_send_msg = None  # bool，False 时仅返回 file_info，不由平台直接发消息
                self.file_name = None  # 文件名
                self.upload_id = None  # 分片上传任务 ID，合并分片时携带
                self.file_data = None  # 本地资源的 base64 数据

        class metadata_T(object):
            def __init__(self):
                self.openid = '-1'

        def do_api(self, req_type='POST'):
            # 官方富媒体接口使用 JSON：远程资源传 url，本地资源传 base64 file_data。
            self.route = sdkAPIRoute[self.resource_type] + '/{openid}/files'
            return api_templet.do_api(self, req_type)

    # QQ 单聊/群聊富媒体预上传：按文件校验值换取 upload_id 与各分片的预签名 URL。
    class uploadPrepare(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = self.data_T()
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['qq_groups'] + '/{openid}/upload_prepare'
            self.resource_type = 'qq_groups'

        class data_T(object):
            def __init__(self):
                self.file_type = None  # 1 图片、2 视频、3 语音、4 文件
                self.file_size = None  # str，文件总字节数
                self.file_name = None  # 文件名
                self.md5 = None        # 整个文件的 MD5
                self.sha1 = None       # 整个文件的 SHA1
                self.md5_10m = None    # 文件前 10002432 字节的 MD5

        class metadata_T(object):
            def __init__(self):
                self.openid = '-1'

        def do_api(self, req_type='POST'):
            self.route = sdkAPIRoute[self.resource_type] + '/{openid}/upload_prepare'
            return api_templet.do_api(self, req_type)

    # QQ 单聊/群聊分片上传完成确认：每个分片 PUT 成功后通知平台。
    class uploadPartFinish(api_templet):
        def __init__(self, bot_info=None):
            api_templet.__init__(self)
            self.bot_info = bot_info
            self.data = self.data_T()
            self.metadata = self.metadata_T()
            self.host = sdkAPIHost['default']
            self.route = sdkAPIRoute['qq_groups'] + '/{openid}/upload_part_finish'
            self.resource_type = 'qq_groups'

        class data_T(object):
            def __init__(self):
                self.upload_id = None   # 分片上传任务 ID
                self.part_index = None  # int，分片序号，从 0 开始
                self.block_size = None  # str，该分片的字节数
                self.md5 = None         # 该分片数据的 MD5

        class metadata_T(object):
            def __init__(self):
                self.openid = '-1'

        def do_api(self, req_type='POST'):
            self.route = sdkAPIRoute[self.resource_type] + '/{openid}/upload_part_finish'
            return api_templet.do_api(self, req_type)
