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
@Desc      :   qqGuildv2 协议基础、共享状态与旧入口兼容
'''

import base64  # noqa: F401 - legacy namespace export
import copy  # noqa: F401 - legacy namespace export
import hashlib
import io  # noqa: F401 - legacy namespace export
import ipaddress  # noqa: F401 - legacy namespace export
import json
import mimetypes  # noqa: F401 - legacy namespace export
import os
import re
import socket  # noqa: F401 - legacy namespace export
import threading
import time
import traceback
import uuid  # noqa: F401 - legacy namespace export
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor  # noqa: F401 - legacy namespace export
from datetime import datetime, timezone
from enum import IntEnum
from fractions import Fraction  # noqa: F401 - legacy namespace export
from heapq import heappop, heappush  # noqa: F401 - legacy namespace export
from urllib import parse

import requests as req
from PIL import Image  # noqa: F401 - legacy namespace export
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from requests_toolbelt import MultipartEncoder

import OlivOS

from . import qqGuildv2Store as qqStore  # noqa: F401 - legacy namespace export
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
# 对不上 OlivOS 标准事件的平台事件:在 SDK 层记录环形缓存
# (event_action.get_unhandled_events 可查)，同时推送为 platform_event 供插件获取；
# INTERACTION_CREATE 的按钮另行投递为 button_click。
qqInternalEventTypes = {
    'GUILD_CREATE', 'GUILD_UPDATE', 'GUILD_DELETE',
    'CHANNEL_CREATE', 'CHANNEL_UPDATE', 'CHANNEL_DELETE',
    'GUILD_MEMBER_UPDATE',
    'MESSAGE_REACTION_ADD', 'MESSAGE_REACTION_REMOVE',
    'MESSAGE_AUDIT_PASS', 'MESSAGE_AUDIT_REJECT',
    'INTERACTION_CREATE',
    'FRIEND_DEL', 'C2C_MSG_REJECT', 'C2C_MSG_RECEIVE',
    'GROUP_MSG_REJECT', 'GROUP_MSG_RECEIVE',
    'GROUP_BOT_PROACTIVE_MSG_CHANGE',
    'GROUP_BOT_RECV_SCOPE_CHANGE',
    'GROUP_BOT_PERMISSION_CHANGE',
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
        'GROUP_MEMBER_ROLE_CHANGE',
        'GROUP_JOIN_REQUEST',
        'READY',
        'RESUMED'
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
# 群状态/资料/成员顺序的原子写锁与退群代数表，防止乱序事件和在途请求回写陈旧状态。
sdkQQGroupStateLock = threading.RLock()
sdkQQGroupRemovalGeneration = OrderedDict()
sdkQQGroupRemovedAt = OrderedDict()
sdkQQMemberEventOrder = OrderedDict()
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
        msg_this = None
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
            if tmp_new_token is None:
                _log_qq_api_failure(
                    msg_this,
                    operation='get_access_token',
                    flag_success=False
                )
        except Exception:
            traceback.print_exc()
            tmp_new_token = None
            if msg_this is not None:
                _log_qq_api_failure(
                    msg_this,
                    operation='get_access_token',
                    flag_success=False
                )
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


def _restore_qqguildv2_metadata(value):
    """保留旧模块归属，使反射和序列化继续解析旧入口。"""
    value.__module__ = __name__
    return value


# QQ 消息会把表情编码成正文前缀,正文不应把该平台标记原样暴露给插件。
qqFaceTagPattern = re.compile(
    r'<faceType\s*=\s*(?P<face_type>[^,>]+)'
    r'(?P<extra>(?:,[^>]*)?)\s*/?>'
)
qqFaceAttributePattern = re.compile(
    r'(?:^|,)\s*(?P<key>[A-Za-z_][\w-]*)\s*=\s*'
    r'(?P<value>"[^"]*"|\'[^\']*\'|[^,>]*)'
)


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


# 类定义留在原模块，兼容 inspect.getsource 和原有方法描述符。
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
            if not self.allow_ungranted_pool:
                _hydrate_qq_pool_permission(self.bot_hash, self.chat_type, self.chat_id)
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

    def get_qq_group_info(
        self,
        group_openid,
        flag_log=True,
        remote=False
    ):
        return self._call_qq_group_api(
            'get_qq_group_info',
            (group_openid,),
            flag_log=flag_log,
            remote=remote
        )

    def get_qq_group_announces(
        self,
        group_openid,
        cursor=None,
        limit=None,
        flag_log=True,
        remote=False
    ):
        return self._call_qq_group_api(
            'get_qq_group_announces',
            (group_openid,),
            {'cursor': cursor, 'limit': limit},
            flag_log=flag_log,
            remote=remote
        )

    def get_qq_group_bot_state(
        self,
        group_openid,
        flag_log=True,
        remote=False
    ):
        return self._call_qq_group_api(
            'get_qq_group_bot_state',
            (group_openid,),
            flag_log=flag_log,
            remote=remote
        )

    def get_qq_group_bot_state_cache(
        self,
        group_openid,
        flag_log=False,
        remote=False
    ):
        """只读本地群机器人状态缓存（角色、主动推送开关、接收范围、管理员权限项），不发起网络请求。"""
        return self._call_qq_group_api(
            'get_qq_group_bot_state_cache',
            (group_openid,),
            flag_log=flag_log,
            remote=remote
        )

    def has_qq_group_admin_permission(
        self,
        group_openid,
        permission,
        remote=False
    ):
        """从本地缓存检查指定管理员权限是否已获群主授权；未知返回 None，不发起网络请求。"""
        if remote:
            return None
        return OlivOS.qqGuildv2SDK.event_action.has_qq_group_admin_permission(
            self.event,
            group_openid,
            permission
        )

    def get_unhandled_events(
        self,
        limit=_policy.UNHANDLED_EVENT_QUERY_LIMIT,
        flag_clear=False,
        flag_log=False,
        remote=False
    ):
        """查询当前 Bot 的未映射平台事件环形缓存（与 platform_event 推送并存）。"""
        return self._call_qq_group_api(
            'get_unhandled_events',
            action_kwargs={'limit': limit, 'flag_clear': flag_clear},
            flag_log=flag_log,
            remote=remote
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


# Explicit legacy exports; domain modules never own compatibility state.

from . import qqGuildv2SDKMessage as _message  # noqa: E402
_unquote_qq_face_value = _message._unquote_qq_face_value
_strip_qq_face_tags = _message._strip_qq_face_tags
_get_qq_message_content = _message._get_qq_message_content
_get_qq_mface_data = _message._get_qq_mface_data
_get_qq_face_fallback_data = _message._get_qq_face_fallback_data
_get_attachment_url = _message._get_attachment_url
_get_message_attachments = _message._get_message_attachments
_append_qq_message_attachments = _message._append_qq_message_attachments
_get_qq_message_type = _message._get_qq_message_type
_get_qq_attachment_message_segment = _message._get_qq_attachment_message_segment
_get_qq_forward_segment = _message._get_qq_forward_segment
_get_qq_forward_element_content = _message._get_qq_forward_element_content
_get_qq_forward_node = _message._get_qq_forward_node
_get_qq_forward_nodes_from_elements = _message._get_qq_forward_nodes_from_elements
_split_qq_forward_text_blocks = _message._split_qq_forward_text_blocks
_get_qq_forward_text_field = _message._get_qq_forward_text_field
_get_qq_forward_text_attachment = _message._get_qq_forward_text_attachment
_get_qq_forward_text_node = _message._get_qq_forward_text_node
_get_qq_forward_text_block_nodes = _message._get_qq_forward_text_block_nodes
_get_qq_forward_text_nodes = _message._get_qq_forward_text_nodes
_get_qq_forward_messages = _message._get_qq_forward_messages
_get_qq_message_para = _message._get_qq_message_para
_get_qq_structured_message_para = _message._get_qq_structured_message_para
_get_qq_author_name = _message._get_qq_author_name
_get_qq_sender_role = _message._get_qq_sender_role
_get_qq_guild_sender_role = _message._get_qq_guild_sender_role
_parse_qq_message_scene_ext = _message._parse_qq_message_scene_ext
_get_qq_event_extend = _message._get_qq_event_extend
_get_qq_message_event_extend = _message._get_qq_message_event_extend
_get_qq_mention_map = _message._get_qq_mention_map
_parse_qq_message_timestamp = _message._parse_qq_message_timestamp
_register_qq_msg_idx = _message._register_qq_msg_idx
_get_qq_message_id_by_idx = _message._get_qq_message_id_by_idx
_register_qq_rx_message = _message._register_qq_rx_message
_get_qq_rx_message = _message._get_qq_rx_message
_get_qq_msg_idx_by_message_id = _message._get_qq_msg_idx_by_message_id
_resolve_qq_reference_msg_idx = _message._resolve_qq_reference_msg_idx
_get_qq_reference_message_id = _message._get_qq_reference_message_id
_apply_qq_message_reference = _message._apply_qq_message_reference
_get_qq_ordered_mention_ids = _message._get_qq_ordered_mention_ids
_apply_qq_message_mentions = _message._apply_qq_message_mentions
_build_incoming_message_obj = _message._build_incoming_message_obj
_apply_incoming_message_payload = _message._apply_incoming_message_payload
_qq_user_fallback_name = _message._qq_user_fallback_name
_apply_incoming_sender = _message._apply_incoming_sender
_register_qq_forward_message = _message._register_qq_forward_message
_get_qq_forward_message = _message._get_qq_forward_message

from . import qqGuildv2SDKUser as _user  # noqa: E402
_register_qq_user_info = _user._register_qq_user_info
_clear_qq_user_role_in_cache = _user._clear_qq_user_role_in_cache
_register_qq_user_info_from_mentions = _user._register_qq_user_info_from_mentions
_get_qq_user_info = _user._get_qq_user_info
_get_qq_user_name_from_cache = _user._get_qq_user_name_from_cache
_get_qq_author_name_cached = _user._get_qq_author_name_cached
_read_qq_bot_self = _user._read_qq_bot_self
_write_qq_bot_self = _user._write_qq_bot_self
_set_qq_bot_self_open_id = _user._set_qq_bot_self_open_id
_record_qq_bot_self_open_id = _user._record_qq_bot_self_open_id
_get_qq_group_self_open_id = _user._get_qq_group_self_open_id
init_qq_bot_self = _user.init_qq_bot_self
_qq_nickname_usable = _user._qq_nickname_usable
_qq_user_avatar_url = _user._qq_user_avatar_url
_get_qq_group_member_card = _user._get_qq_group_member_card
_attach_qq_user_event_fields = _user._attach_qq_user_event_fields
_acquire_qq_user_info_rate = _user._acquire_qq_user_info_rate
_log_qq_user_info_minor_mode = _user._log_qq_user_info_minor_mode
_qq_user_info_code = _user._qq_user_info_code
_fetch_qq_user_basic_info = _user._fetch_qq_user_basic_info
_apply_qq_user_basic_info = _user._apply_qq_user_basic_info
_take_qq_group_member_profile = _user._take_qq_group_member_profile
_ensure_qq_user_basic_info = _user._ensure_qq_user_basic_info
_fill_qq_stranger_result = _user._fill_qq_stranger_result

from . import qqGuildv2SDKGroupSync as _groupsync  # noqa: E402
_finish_qq_group_warm_failure = _groupsync._finish_qq_group_warm_failure
_qq_group_member_cache_record = _groupsync._qq_group_member_cache_record
_qq_group_member_cache_record_members = _groupsync._qq_group_member_cache_record_members
_qq_group_member_cache_remove_member = _groupsync._qq_group_member_cache_remove_member
_qq_group_member_cache_clear_group = _groupsync._qq_group_member_cache_clear_group
_validate_qq_group_openid = _groupsync._validate_qq_group_openid
_get_qq_group_removal_generation = _groupsync._get_qq_group_removal_generation
_record_qq_group_removed = _groupsync._record_qq_group_removed
_clear_qq_group_removed_state = _groupsync._clear_qq_group_removed_state
_is_qq_group_sync_superseded = _groupsync._is_qq_group_sync_superseded
_record_qq_member_event_order = _groupsync._record_qq_member_event_order
_apply_qq_member_role_cache_update = _groupsync._apply_qq_member_role_cache_update
_invalidate_qq_group_bot_state = _groupsync._invalidate_qq_group_bot_state
_normalize_qq_admin_permissions = _groupsync._normalize_qq_admin_permissions
_sync_qq_group_bot_state = _groupsync._sync_qq_group_bot_state
_sync_qq_group_info = _groupsync._sync_qq_group_info
_get_qq_group_member_cache_members = _groupsync._get_qq_group_member_cache_members
_build_qq_group_member_list_result = _groupsync._build_qq_group_member_list_result
_acquire_qq_group_api_rate = _groupsync._acquire_qq_group_api_rate
_mark_qq_group_api_denied = _groupsync._mark_qq_group_api_denied
_check_qq_group_api_denied = _groupsync._check_qq_group_api_denied
_set_qq_group_api_backoff = _groupsync._set_qq_group_api_backoff
_clear_qq_group_backoff_for_group = _groupsync._clear_qq_group_backoff_for_group
_clear_qq_group_suspect_state = _groupsync._clear_qq_group_suspect_state
_mark_qq_group_suspect = _groupsync._mark_qq_group_suspect
_schedule_qq_group_suspect_verify = _groupsync._schedule_qq_group_suspect_verify
_cleanup_expired_suspect_state_locked = _groupsync._cleanup_expired_suspect_state_locked
_qq_group_suspect_step = _groupsync._qq_group_suspect_step
_qq_group_suspect_worker = _groupsync._qq_group_suspect_worker
_ensure_qq_group_suspect_thread = _groupsync._ensure_qq_group_suspect_thread
_verify_qq_group_suspect = _groupsync._verify_qq_group_suspect
_parse_qq_api_code_value = _groupsync._parse_qq_api_code_value
_extract_qq_api_codes = _groupsync._extract_qq_api_codes
_qq_api_result_has_code = _groupsync._qq_api_result_has_code
_do_qq_group_api_request = _groupsync._do_qq_group_api_request
_get_qq_group_passive_limit = _groupsync._get_qq_group_passive_limit
get_qq_group_passive_limit = _groupsync.get_qq_group_passive_limit
_register_qq_group_bot_for_calibration = _groupsync._register_qq_group_bot_for_calibration
_register_qq_group_calibration_bot = _groupsync._register_qq_group_calibration_bot
_register_qq_group_for_calibration = _groupsync._register_qq_group_for_calibration
_qq_group_fetch_member_pages = _groupsync._qq_group_fetch_member_pages
_qq_group_calibration_tick = _groupsync._qq_group_calibration_tick
_qq_group_calibration_loop = _groupsync._qq_group_calibration_loop
_ensure_qq_group_calibration_thread = _groupsync._ensure_qq_group_calibration_thread
_reset_qq_group_warming_state = _groupsync._reset_qq_group_warming_state
_reset_dropped_warm_groups = _groupsync._reset_dropped_warm_groups
_evict_warm_queue_for_slot_locked = _groupsync._evict_warm_queue_for_slot_locked
_finalize_dropped_warm_groups = _groupsync._finalize_dropped_warm_groups
_clear_qq_group_warm_for_group = _groupsync._clear_qq_group_warm_for_group
_clear_qq_group_warm_for_bot = _groupsync._clear_qq_group_warm_for_bot
_get_qq_group_warm_daily_key = _groupsync._get_qq_group_warm_daily_key
_get_qq_group_warm_daily_remaining = _groupsync._get_qq_group_warm_daily_remaining
_is_qq_group_warm_daily_budget_exhausted = _groupsync._is_qq_group_warm_daily_budget_exhausted
_add_qq_group_warm_daily_pages = _groupsync._add_qq_group_warm_daily_pages
_pop_warm_queue_victim_locked = _groupsync._pop_warm_queue_victim_locked
_set_qq_group_warm_fail_cooldown_locked = _groupsync._set_qq_group_warm_fail_cooldown_locked
_enqueue_qq_group_warm = _groupsync._enqueue_qq_group_warm
_qq_group_warm_step_with_wait = _groupsync._qq_group_warm_step_with_wait
_qq_group_warm_step = _groupsync._qq_group_warm_step
_qq_group_warm_worker = _groupsync._qq_group_warm_worker
_ensure_qq_group_warm_thread = _groupsync._ensure_qq_group_warm_thread
_clear_qq_group_tier1_for_bot = _groupsync._clear_qq_group_tier1_for_bot
_enqueue_qq_group_tier1 = _groupsync._enqueue_qq_group_tier1
_qq_group_member_tier1_complete = _groupsync._qq_group_member_tier1_complete
_qq_group_tier1_step = _groupsync._qq_group_tier1_step
_qq_group_tier1_worker = _groupsync._qq_group_tier1_worker
_ensure_qq_group_tier1_thread = _groupsync._ensure_qq_group_tier1_thread

from . import qqGuildv2SDKEvents as _events  # noqa: E402
_handle_qq_bot_membership = _events._handle_qq_bot_membership
_handle_qq_member_change = _events._handle_qq_member_change
_handle_qq_member_role_change = _events._handle_qq_member_role_change
_resolve_qq_interaction_scene = _events._resolve_qq_interaction_scene
_set_qq_platform_event = _events._set_qq_platform_event
_handle_qq_bot_state_change_event = _events._handle_qq_bot_state_change_event
_handle_qq_join_request = _events._handle_qq_join_request
_handle_qq_friend_add = _events._handle_qq_friend_add
_handle_qq_group_message = _events._handle_qq_group_message
_handle_qq_private_message = _events._handle_qq_private_message
_handle_guild_channel_message = _events._handle_guild_channel_message
_handle_guild_private_message = _events._handle_guild_private_message
_handle_guild_member_change = _events._handle_guild_member_change
_handle_guild_channel_recall = _events._handle_guild_channel_recall
_handle_guild_private_recall = _events._handle_guild_private_recall
_handle_interaction_button = _events._handle_interaction_button
_record_unhandled_qq_event = _events._record_unhandled_qq_event
_get_qq_interaction_info = _events._get_qq_interaction_info
_get_qq_message_dedupe_scope = _events._get_qq_message_dedupe_scope
_get_qq_event_dedupe_keys = _events._get_qq_event_dedupe_keys
_get_qq_event_dedupe_key = _events._get_qq_event_dedupe_key
_normalize_qq_dedupe_keys = _events._normalize_qq_dedupe_keys
_check_and_record_qq_event_dedupe = _events._check_and_record_qq_event_dedupe
_is_qq_event_duplicate = _events._is_qq_event_duplicate
_set_qq_group_member_event = _events._set_qq_group_member_event
_get_qq_join_request_comment = _events._get_qq_join_request_comment
_make_qq_join_request_flag = _events._make_qq_join_request_flag
_parse_qq_join_request_flag = _events._parse_qq_join_request_flag
get_Event_from_SDK = _events.get_Event_from_SDK
_interaction_ack_pool = _InteractionAckPool()

from . import qqGuildv2SDKSend as _send  # noqa: E402
_finish_qq_active_result = _send._finish_qq_active_result
_qq_standard_group_fields = _send._qq_standard_group_fields
_log_qq_api_failure = _send._log_qq_api_failure
_record_qq_pool_permission = _send._record_qq_pool_permission
_hydrate_qq_pool_permission = _send._hydrate_qq_pool_permission
_track_qq_pool_permission_event = _send._track_qq_pool_permission_event
_classify_qq_recall_result = _send._classify_qq_recall_result
_mark_qq_message_recalled = _send._mark_qq_message_recalled
_register_qq_passive_origin = _send._register_qq_passive_origin
_get_qq_passive_origin = _send._get_qq_passive_origin
prune_qq_passive_pool = _send.prune_qq_passive_pool
_get_qq_passive_scope = _send._get_qq_passive_scope
_get_qq_passive_max_seq = _send._get_qq_passive_max_seq
_remove_qq_seq = _send._remove_qq_seq
_remember_qq_seq_source = _send._remember_qq_seq_source
_prune_qq_msgidinfo = _send._prune_qq_msgidinfo
get_msgid = _send.get_msgid
use_eventid = _send.use_eventid
_acquire_delete_rate = _send._acquire_delete_rate

from . import qqGuildv2SDKMarkdown as _markdown  # noqa: E402
_dispose_qq_markdown_send_images = _markdown._dispose_qq_markdown_send_images
_log_qq_rich_message_failure = _markdown._log_qq_rich_message_failure

from . import qqGuildv2SDKResource as _resource  # noqa: E402
_get_cached_resource_upload = _resource._get_cached_resource_upload
_cache_resource_upload = _resource._cache_resource_upload

from . import qqGuildv2SDKMenu as _menu  # noqa: E402


# Domain method holders keep the lexical qualname; only this class enters the SDK MRO.
# Plain function aliases preserve the descriptor shape and class-level patch points.
class event_action_common(object):
    _normalize_outgoing_message = _message.event_action_common._normalize_outgoing_message
    _get_message_reference_id = _message.event_action_common._get_message_reference_id
    _get_reply_seq_key = _send.event_action_common._get_reply_seq_key
    _resolve_qq_passive_ids = _send.event_action_common._resolve_qq_passive_ids
    _prepare_qq_passive_message = _send.event_action_common._prepare_qq_passive_message
    _make_local_result = _send.event_action_common._make_local_result
    _get_api_error_code = _send.event_action_common._get_api_error_code
    _log_qq_api_failure = _send._log_qq_api_failure
    _is_api_async_accepted = _send.event_action_common._is_api_async_accepted
    _make_api_result = _send.event_action_common._make_api_result
    _get_qq_passive_reply_info = _send.event_action_common._get_qq_passive_reply_info
    _clear_qq_passive_message = _send.event_action_common._clear_qq_passive_message
    _disable_qq_passive_reply = _send.event_action_common._disable_qq_passive_reply
    _should_fallback_qq_passive = _send.event_action_common._should_fallback_qq_passive
    _retry_qq_message_as_active = _send.event_action_common._retry_qq_message_as_active
    _qq_send_error_code = _send.event_action_common._qq_send_error_code
    _should_retry_qq_send = _send.event_action_common._should_retry_qq_send
    _log_qq_send_retry = _send.event_action_common._log_qq_send_retry
    _reserve_qq_passive_slot = _send.event_action_common._reserve_qq_passive_slot
    _retry_qq_send = _send.event_action_common._retry_qq_send
    _qq_markdown_to_plain_text = _message.event_action_common._qq_markdown_to_plain_text
    _qq_text_tokens = _message.event_action_common._qq_text_tokens
    _split_qq_text_by_bytes = _message.event_action_common._split_qq_text_by_bytes
    _qq_send_max_fallback_parts = _send.event_action_common._qq_send_max_fallback_parts
    _fallback_qq_length_send = _send.event_action_common._fallback_qq_length_send
    _mark_qq_group_suspect_from_event = _groupsync.event_action_common._mark_qq_group_suspect_from_event
    _check_qq_group_send_result_suspect = _groupsync.event_action_common._check_qq_group_send_result_suspect
    _check_qq_group_api_obj_suspect = _groupsync.event_action_common._check_qq_group_api_obj_suspect
    _make_qq_passive_route = _send.event_action_common._make_qq_passive_route
    _send_qq_api = _send.event_action_common._send_qq_api
    _merge_send_results = _send.event_action_common._merge_send_results
    _validate_keyboard_permissions = _send.event_action_common._validate_keyboard_permissions
    _get_message_send_chunks = _message.event_action_common._get_message_send_chunks
    _log_markdown_image = _markdown.event_action_common._log_markdown_image
    _log_markdown_quote_warning = _markdown.event_action_common._log_markdown_quote_warning
    _resolve_public_image_addresses = _markdown.event_action_common._resolve_public_image_addresses
    _validate_public_image_url = _markdown.event_action_common._validate_public_image_url
    _fetch_markdown_image_with_addresses = _markdown.event_action_common._fetch_markdown_image_with_addresses
    _get_qq_log_text_preview = _message.event_action_common._get_qq_log_text_preview
    _attach_qq_log_content = _message.event_action_common._attach_qq_log_content
    _read_markdown_image = _markdown.event_action_common._read_markdown_image
    _read_markdown_resource_data = _markdown.event_action_common._read_markdown_resource_data
    _api_response_data = _markdown.event_action_common._api_response_data
    _markdown_image_api_http_ok = _markdown.event_action_common._markdown_image_api_http_ok
    _should_retry_markdown_image_api = _markdown.event_action_common._should_retry_markdown_image_api
    _retry_markdown_image_api = _markdown.event_action_common._retry_markdown_image_api
    _complete_stage_retryable = _markdown.event_action_common._complete_stage_retryable
    _format_markdown_image_api_failure = _markdown.event_action_common._format_markdown_image_api_failure
    _extract_markdown_image_api_meta = _markdown.event_action_common._extract_markdown_image_api_meta
    _validate_markdown_image_sizes = _markdown.event_action_common._validate_markdown_image_sizes
    _upload_markdown_image_pipeline = _markdown.event_action_common._upload_markdown_image_pipeline
    _upload_markdown_image = _markdown.event_action_common._upload_markdown_image
    upload_markdown_image = _markdown.event_action_common.upload_markdown_image
    delete_markdown_image = _markdown.event_action_common.delete_markdown_image
    get_markdown_images = _markdown.event_action_common.get_markdown_images
    _delete_markdown_images = _markdown.event_action_common._delete_markdown_images
    _parse_markdown_image_edge = _markdown.event_action_common._parse_markdown_image_edge
    _resolve_markdown_image_size = _markdown.event_action_common._resolve_markdown_image_size
    _get_message_image_size = _markdown.event_action_common._get_message_image_size
    _upload_markdown_images = _markdown.event_action_common._upload_markdown_images
    _markdown_image_fallback_message = _markdown.event_action_common._markdown_image_fallback_message
    _replace_markdown_image_markers = _markdown.event_action_common._replace_markdown_image_markers
    _send_markdown_mixed_message = _markdown.event_action_common._send_markdown_mixed_message
    create_markdown_message = _markdown.event_action_common.create_markdown_message
    _is_https_url = _markdown.event_action_common._is_https_url
    _validate_card_message = _markdown.event_action_common._validate_card_message
    create_card_message = _markdown.event_action_common.create_card_message
    get_login_info = _user.event_action_common.get_login_info
    delete_message = _send.event_action_common.delete_message
    delete_msg = _send.event_action_common.delete_msg
    get_msg = _send.event_action_common.get_msg
    get_forward_msg = _send.event_action_common.get_forward_msg
    _make_resource_upload_result = _resource.event_action_common._make_resource_upload_result
    _get_qq_upload_context_error = _resource.event_action_common._get_qq_upload_context_error
    _make_raw_api_result = _send.event_action_common._make_raw_api_result
    _run_raw_api = _send.event_action_common._run_raw_api
    _raw_response = _send.event_action_common._raw_response
    _standard_group_info = _send.event_action_common._standard_group_info
    _standard_group_list = _send.event_action_common._standard_group_list
    _standard_group_member_list = _send.event_action_common._standard_group_member_list
    _ack_interaction_plant = _events.event_action_common._ack_interaction_plant
    set_interaction_callback = _events.event_action_common.set_interaction_callback
    get_stranger_info = _user.event_action_common.get_stranger_info
    get_group_member_info = _user.event_action_common.get_group_member_info
    get_user_info = _user.event_action_common.get_user_info
    get_unhandled_events = _events.event_action_common.get_unhandled_events
    _make_menu_panel_local_error = _menu.event_action_common._make_menu_panel_local_error
    generate_url_link = _menu.event_action_common.generate_url_link
    get_qq_global_menu = _menu.event_action_common.get_qq_global_menu
    set_qq_global_menu = _menu.event_action_common.set_qq_global_menu
    get_qq_command_panel_list = _menu.event_action_common.get_qq_command_panel_list
    create_qq_command_panel = _menu.event_action_common.create_qq_command_panel
    get_qq_command_panel = _menu.event_action_common.get_qq_command_panel
    set_qq_command_panel = _menu.event_action_common.set_qq_command_panel
    delete_qq_command_panel = _menu.event_action_common.delete_qq_command_panel
    set_qq_command_panel_target = _menu.event_action_common.set_qq_command_panel_target
    _get_message_resource = _resource.event_action_common._get_message_resource
    _get_local_resource_data = _resource.event_action_common._get_local_resource_data
    _get_channel_image_data = _resource.event_action_common._get_channel_image_data
    setResourceUploadFast = _resource.event_action_common.setResourceUploadFast
    _upload_resource_direct = _resource.event_action_common._upload_resource_direct
    _upload_resource_chunked = _resource.event_action_common._upload_resource_chunked
    _upload_resource_part = _resource.event_action_common._upload_resource_part
    _get_resource_upload_parts = _resource.event_action_common._get_resource_upload_parts
    _parse_resource_upload_result = _resource.event_action_common._parse_resource_upload_result
    _get_resource_file_name = _resource.event_action_common._get_resource_file_name
    _get_upload_int = _resource.event_action_common._get_upload_int
    _get_upload_float = _resource.event_action_common._get_upload_float
    _log_qq_upload = _resource.event_action_common._log_qq_upload
