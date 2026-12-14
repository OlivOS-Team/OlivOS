# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/adapter/qqGuild/qqGuildv2Policy.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   QQGuildv2 运行策略和平台配额的集中定义
'''

from OlivOS.core.L10N import L10NAPI

# 此处只定义 QQGuildv2 专用策略；时间默认为秒，条数与字节数在各组注明。
# 协议字段、通用 HTTP 超时及用户账号/启动配置不在这里改；各进程在导入时读取默认值。

# ============ 消息、会话配额与缓存 ============
# 主动消息：本地按认证档计算，只统计实际尝试发出的主动请求，不与被动额度合计。
# 每条限额依次为（窗口秒数、最多尝试条数、返回给调用方的限制维度）。
QQ_ACTIVE_BOT_RATES = {
    'qq_group': (60.0, 60, 'bot_minute'),  # 同一 Bot 的所有群聊：60 条/分钟。
    'qq_private': (1.0, 10, 'bot_second'),  # 同一 Bot 的所有单聊：10 条/秒。
}
QQ_ACTIVE_RECIPIENT_RATES = (
    (60.0, 20, 'recipient_minute'),  # 同一 Bot 的同一群或好友：20 条/分钟。
    (86400.0, 1000, 'recipient_day'),  # 同一接收方：滚动 24 小时 1000 条。
)
QQ_PROACTIVE_RATE_ERROR = 40034100  # 平台主动限频错误码，不因换格式重发。

# 被动消息：候选池与回复计数各自限容，容量相同不代表是同一份状态。
sdkMsgidinfoTTL = 3600.0  # 群聊与单聊 msg_id 的有效期；未知来源按本地首次登记计时。
sdkMsgidinfoMaxSize = 128000  # 进程内 msg_seq 计数记录上限，不驱逐仍有效的记录。
sdkEventidinfoTTL = 3600.0  # event_id 回复次数的本地记录保留时长，不代表平台保证有效。
sdkEventidinfoMaxSize = 10000  # 进程内 event_id 计数记录上限。
qqGroupPassiveLimitStandard = 5  # 群聊每个 msg_id 的基础回复次数。
qqGroupPassiveLimitManager = 50  # 群聊每个 msg_id 的管理员／群主档回复次数。
qqGroupPassiveLimitRelation = {'owner', 'admin'}
qqPrivatePassiveLimit = 4  # 单聊每个 msg_id 的回复次数。
QQ_EVENT_REPLY_LIMITS = {'qq_group': 5, 'qq_private': 4}  # 每个 event_id 的回复次数，不用管理员档。
sdkGroupPassiveLimitTTL = 21600.0  # 判定群聊 msg_id 档位的角色缓存时长（6 小时）。
QQ_PASSIVE_POOL_SIZE = 128000  # 进程内候选池的总条数上限。
QQ_PASSIVE_POOL_PER_CHAT = 32  # 单个 Bot 的单个会话最多保留的候选条数。
QQ_PASSIVE_POOL_PROTECTED_DEPTH = 4  # 池满时先从超过此深度的会话淘汰，不是固定保留名额。
QQ_PASSIVE_POOL_TIMEOUT = 20.0  # 一次发送选择凭据并尝试发送的总时间预算。
QQ_PASSIVE_LENGTH_MAX_PARTS = {'qq_group': 3, 'qq_private': 2}  # 长度降级的被动拆段软上限。

# 相关 API 的独立窗口，不计入主动或被动消息额度。
QQ_DELETE_RATE_WINDOW = 1.0
QQ_DELETE_RATE_LIMIT = 10  # 每个 Bot 每秒最多尝试撤回 10 条。
# 2026-11-27 群消息撤回错误码语义分类。
QQ_RECALL_INVALID_PARAM_CODES = {40061001}
QQ_RECALL_NO_PERMISSION_CODES = {40062003}
QQ_RECALL_EXPIRED_CODES = {40064004}
QQ_RECALL_BY_OTHER_CODES = {40064009}
QQ_RECALL_BY_SELF_CODES = {40064010}
QQ_RECALL_ALREADY_RECALLED_CODES = QQ_RECALL_BY_OTHER_CODES | QQ_RECALL_BY_SELF_CODES
QQ_RECALL_RETRYABLE_CODES = {50065001}
QQ_GROUP_REMOVE_NO_ADMIN_CODE = 40103011  # 批量移除成员：机器人非群管理员。
QQ_GROUP_REMOVE_NO_AUTH_CODE = 40103012  # 批量移除成员：未获群主授权 remove_member。
QQ_GROUP_ADMIN_PERMISSIONS = (
    'remove_member',
    'recall_others_message',
    'at_all_members',
)
qqGroupApiRateWindow = 60.0  # 同一 Bot 的每种群管理 API 默认滑动窗口。
qqGroupApiRateDefault = 30  # 未单列的群管理 API 默认每窗口最多 30 次。
qqGroupApiRateWindowMap = {
    'group_info': 1.0,  # 2026-12-11 起获取群基本信息调整为 30 次/秒。
    'group_announces': 1.0,  # 2026-12-11 新增群公告列表查询：30 次/秒。
}
qqGroupApiRateLimitMap = {
    'group_member_list': 60,
    'group_member_info': 30,
    'group_batch_remove_members': 30,
    'group_member_blacklist_get': 30,
    'group_member_blacklist_set': 60,
    'group_bot_state': 30,  # 群角色与管理员权限查询，供被动回复档位与状态缓存。
    'group_info': 30,  # 群基本信息查询（30 QPS，窗口见 qqGroupApiRateWindowMap）。
    'group_announces': 30,  # 群公告列表查询（30 QPS，窗口见 qqGroupApiRateWindowMap）。
}
qqUserInfoRateWindow = 60.0
qqUserInfoRateLimit = 10  # 本进程的用户基本信息查询：10 次/分钟。
sdkSubSelfOpenInfoRateWindow = 60.0
sdkSubSelfOpenInfoRateLimit = 30  # 每个 Bot 的自身群 openid 查询：30 次/分钟。

# 回复失败后的重试与长度降级。
# 只重试明确未发送的失败；超时、HTTP 429 和 5xx 不在这里重试。
qqSendLengthErrorCodes = {40054007, 40054018}
qqSendRetryErrorCodes = qqSendLengthErrorCodes | {50055001, 50055006}
qqSendRetryDelays = (0.3, 0.6, 1.2)  # 各次重试前的等待时间。
qqSendLengthFallbackMaxBytes = 900  # 长度降级拆分后每段的 UTF-8 字节上限。
qqSendLengthFallbackMaxParts = 4  # 长度降级后每条逻辑消息的拆段上限。

# 消息缓存和互动应答：以下为本地资源上限，不是 QQ 发信配额。
qqEventDedupeTTL = 120.0  # 入站推送的去重记录保留时长。
qqEventDedupeMaxSize = 10000
sdkRxMessageInfoTTL = 7200.0  # 用于查询或引用的消息正文缓存。
sdkRxMessageInfoMaxSize = 20000
sdkRxMessageContentMaxLen = 4096  # 缓存单条消息正文的字符上限。
sdkForwardMessageInfoTTL = 7200.0  # 合并转发节点缓存。
sdkForwardMessageInfoMaxSize = 5000
sdkMsgIdxInfoTTL = 7200.0  # 群聊与单聊的引用索引缓存。
sdkMsgIdxInfoMaxSize = 20000
sdkInteractionAckMaxConcurrency = 8  # 同时在途的按钮应答请求数。
sdkInteractionAckMaxPending = 32  # 等待发出应答的任务条数。
sdkInteractionAckMaxQueueAge = 3.0  # 应答任务允许在队列中等待的最长时间。
qqPassivePoolCleanupInterval = 60  # 插件进程定期回收被动候选及计数的间隔。
MESSAGE_CACHE_SWEEP_INTERVAL = 60  # 正文、引用索引及合并转发缓存的清理间隔。
MESSAGE_CACHE_EVICT_BATCH = 100  # 正文和引用索引超限后每次清理的批量。
MESSAGE_INLINE_TAG_MAX_LENGTH = 200  # 文本拆段时视作不可分割的内联标签长度（字符）。
API_ERROR_PREVIEW_LENGTH = 1000  # 日志中 API 错误响应的字符上限。
API_ERROR_MESSAGE_LENGTH = 500  # 素材错误另附 message 字段时的字符上限。
PASSIVE_HEAP_STALE_MIN = 32  # 堆中惰性删除项的最低容忍量（条）。
PASSIVE_HEAP_STALE_DIVISOR = 4  # 大堆允许额外保留至多约四分之一的旧项。

# 平台入参约束，不是 OlivOS 的限流额度。
SHARE_LINK_CALLBACK_MAX_CHARS = 32  # 好友分享链接回传参数最多字符数。
qqCardMessageTypes = {
    'tuwen': {  # 图文卡片目前仅开放 tuwen；下列长度均为字符数。
        'title': (1, 50),
        'description': (1, 200),
        'url': 1024,
        'pic_url': 1024
    }
}

# ============ 访问令牌与自身群 openid ============
sdkSubSelfOpenInfoRetryCooldown = 60.0  # 自身群 openid 查询失败后的同群冷却。
sdkTokenRefreshAhead = 60.0  # token 提前刷新窗口(秒),文档:过期前 60s 内可换新,旧 token 仍有效
TOKEN_DEFAULT_TTL = 7200  # 令牌接口没有返回有效期时的本地默认值。
SELF_OPENID_SEED_LIMIT = 3  # 每次查询最多尝试的种子群数（包括候选当前群）。
SELF_OPENID_THROTTLE_COOLDOWN = 3600.0  # 种子群查询被平台限频后的单群冷却。

# ============ 富媒体上传与 Markdown 图片 ============
sdkResourceUploadInfoMaxSize = 2000  # 富媒体 file_info 缓存条数。
sdkResourceUploadTTLMargin = 30.0  # 缓存留出的安全余量,避免拿到临期 file_info
sdkResourceUploadTTLLongTerm = 6 * 86400.0  # 平台 ttl 为 0(长期有效)时的本地缓存时长
sdkResourceUploadDirectMaxSize = 4 * 1024 * 1024  # 本地文件 base64 直传上限,超过走文档的分片上传
sdkResourceUploadMd5_10mSize = 10002432  # 文档规定 md5_10m 校验的字节数(约 10MB)
sdkResourceUploadBlockSize = 5 * 1024 * 1024  # 预上传未返回分块大小时的默认值(文档默认 5MB)
sdkResourceUploadPartTimeout = 120.0  # 单个分片 PUT 的请求超时
sdkResourceUploadPartRetryMax = 3  # 单个分片的最大尝试次数
sdkResourceUploadPartMaxConcurrency = 8  # 分片并发上限,防御平台下发异常并发数
# 40035006：素材接口服务端内部错误（COS 处理、链接生成等失败），官方文档写可稍后重试。
# 40035003：complete 阶段 md5 与 COS ETag 比对失败，多块对象或 ETag 缺失回退可能触发。
qqMediaImageRetryErrorCodes = {40035003, 40035006}
# 素材接口重试按总时长预算而非固定次数：官方只说"可稍后重试"，
# COS 内部错误通常亚秒恢复，固定 1 次 0.2 秒经常不够；预算兜底防止无限等待。
qqMediaImageApiRetryBudget = 2.5  # 单阶段（prepare/直传/complete）重试总时长预算（秒）
qqMediaImageApiRetryBaseDelay = 0.2  # 首次重试间隔（秒），之后指数退避（0.2/0.4/0.8…）
qqMediaImagePutTimeout = 120.0  # 素材直传 PUT 的请求超时；10MB 大图在慢网下 20 秒全局超时不够
MEDIA_PART_DEFAULT_CONCURRENCY = 1  # 预上传未提供并发数时默认顺序上传。
MEDIA_PART_DEFAULT_RETRY_TIMEOUT = 300.0  # 未提供重试时间预算时的单分片默认值。
MEDIA_PART_DEFAULT_RETRY_DELAY = 1.0  # 未提供重试间隔时的单分片默认值。
MARKDOWN_IMAGE_MAX_BYTES = 10 * 1024 * 1024  # 平台 Markdown 素材上限；本地和远程图片均检查。


def markdown_image_oversize_error():
    return L10NAPI.t('Image exceeds the {0} MB media limit', '%g' % (MARKDOWN_IMAGE_MAX_BYTES / (1024 * 1024)))


MARKDOWN_IMAGE_DOWNLOAD_ATTEMPTS = 3  # 远程图片最多请求次数（包含重定向）。
MARKDOWN_IMAGE_READ_CHUNK_BYTES = 64 * 1024  # 图片流式读取的单块字节数。
MARKDOWN_IMAGE_UPLOAD_ATTEMPTS = 2  # 素材阶段遇到可重试错误时整套上传的总尝试数。

# ============ 群管理、成员缓存与后台任务 ============
sdkGroupRestrictChatInfoTTL = 30.0  # 群禁言设置缓存保留时长。
sdkGroupRestrictChatInfoMaxSize = 100  # 群禁言设置缓存条数。
sdkQQGroupApiBackoffMaxSize = 2000  # 群 API 退避记录容量。
sdkQQGroupSuspectVerifyDelay = 600.0  # 疑似失效群的初次复核延迟。
sdkQQGroupSuspectQueueMaxSize = 2000  # 待复核群的队列容量。
sdkQQGroupSuspectMaxReschedules = 3  # 疑似失效群最多改期次数。
sdkQQGroupSuspectStateTTL = 86400.0  # 疑似失效群的本地复核记录保留时长。
sdkQQGroupCalibrationCheckInterval = 1800.0  # 后台校准扫描间隔。
sdkQQGroupCalibrationPerTick = 50  # 每轮每个 Bot 最多补全的群数。
sdkQQGroupCalibrationActiveWindow = 14 * 86400  # 后台校准只考虑这个窗口内仍活跃的群。
sdkQQGroupCalibrationStaleAge = 7 * 86400  # 缓存超过这个时长才重新进入后台校准。
sdkQQGroupWarmFailCooldownSeconds = 300.0  # 后台续翻失败后的同群冷却。
sdkQQGroupWarmSpacing = 3.0  # 后台续翻任务间隔。
sdkQQGroupWarmRateLimitWait = 30.0  # 后台续翻遇到限流后的等待时长。
sdkQQGroupWarmMaxRateWaits = 10  # 单项续翻任务限流等待次数上限。
sdkQQGroupWarmPageBatch = 10  # 一次后台续翻最多拉取的页数。
sdkQQGroupWarmMaxRounds = 20  # 单群续翻最多轮次。
sdkQQGroupWarmQueueMaxSize = 500  # 后台续翻队列容量。
sdkQQGroupRefreshCooldownSeconds = 60.0  # 同一 Bot 的同一群手动刷新冷却。
sdkQQGroupWarmDailyPageLimit = 3000  # 每个 Bot 的当地自然日后台翻页预算。
sdkQQGroupWarmDailyWaitTimeout = 60.0  # 每日翻页预算用完后重新检查的等待时长。
sdkQQGroupTier1MaxSize = 2000  # 单成员补全的排队与延迟任务总容量。
sdkQQGroupTier1RetryDelays = (65.0, 300.0, 1800.0)  # 单成员补全各次失败重试的等待时间。
sdkQQGroupTier1Spacing = 2.0  # 单成员补全任务间隔。
GROUP_API_WAIT_TIMEOUT = 90.0  # 允许等待的群管理请求，最多等待额度的时间。
GROUP_API_WAIT_MIN_SLEEP = 0.05  # 等待额度时的最短休眠，避免空转。
GROUP_API_WAIT_MAX_SLEEP = 1.0  # 等待额度时的最长单次休眠。
GROUP_API_THROTTLE_BACKOFF = 3600.0  # 平台返回限频后，同一 Bot、接口和群的退避时间。
GROUP_API_SUSPECT_BACKOFF = 86400.0  # 未确认群状态期间，同一 Bot、接口和群的退避时间。
GROUP_BACKGROUND_CHECK_INTERVAL = 1.0  # 后台线程无可运行任务时的检查间隔。
GROUP_SUSPECT_GENERATION_COMPACT_FACTOR = 2  # 复核代数表相对队列容量的压缩触发倍率。
GROUP_CALIBRATION_QUEUE_PER_BOT = 2000  # 每个 Bot 待校准群数上限。
GROUP_MEMBER_REFRESH_MAX_PAGES = 500  # 一次手动成员刷新默认最多拉取页数。
GROUP_WARM_COOLDOWN_SWEEP_THRESHOLD = 1000  # 续翻冷却记录达到此数量才清理过期项。
GROUP_BLACKLIST_PAGE_DEFAULT = 20  # 群黑名单查询默认每页条数。
GROUP_BLACKLIST_PAGE_MAX = 100  # 平台群黑名单查询每页条数上限。
GROUP_BLACKLIST_MAX_PAGES = 500  # 单次群黑名单查询自动翻页上限。
GROUP_BLACKLIST_BATCH_SIZE = 20  # 平台每次修改黑名单允许的用户数。
GROUP_REMOVE_MEMBER_BATCH_SIZE = 20  # 平台每次批量移除允许的成员数。
GROUP_MUTE_DEFAULT_DURATION = 1800  # 未指定禁言时长时的默认值。
GROUP_JOIN_REQUEST_DEFAULT_COUNT = 50  # 通用入群申请查询默认返回条数。
GROUP_JOIN_REQUEST_MAX_COUNT = 100  # 平台单次入群申请查询条数上限。
GROUP_INFO_CACHE_TTL = 300.0  # 群基本信息本地缓存时长（5 分钟，no_cache=False 时复用）。
GROUP_ANNOUNCES_PAGE_DEFAULT = 10  # 平台群公告查询默认每页条数。
GROUP_ANNOUNCES_PAGE_MAX = 50  # 平台群公告查询单页条数上限。
GROUP_ANNOUNCES_MAX_PAGES = 500  # 群公告全量翻页时的最大页数护栏。

# ============ 入站事件与用户资料缓存 ============
sdkUnhandledEventMaxSize = 200  # 每个 Bot 未映射事件的缓存条数。
sdkUserInfoTTL = 7 * 86400.0  # 用户资料缓存保留时长。
sdkUserInfoMaxSize = 50000  # 进程内用户资料缓存条数。
UNHANDLED_EVENT_QUERY_LIMIT = 50  # 查询未映射事件时默认返回条数。
USER_INFO_CACHE_SWEEP_INTERVAL = 300  # 用户资料缓存清理间隔。
USER_INFO_CACHE_EVICT_MIN = 100  # 用户资料达到上限时一次至少回收的条数。
USER_INFO_MINOR_LOG_INTERVAL = 86400  # 对同一未成年账号再次提示的最短间隔。

# ============ WebSocket 与 Webhook ============
LINK_SCAN_INTERVAL = 0.001  # 直接创建网关进程时的循环间隔；启动配置可覆盖。
LINK_DEAD_INTERVAL = 1  # 直接创建网关进程时的停止等待；启动配置可覆盖。
LINK_SHORT_CONNECTION_SECONDS = 5  # 存活更短的连接累计一次重连失败。
LINK_RECONNECT_BACKOFF_BASE = 2  # 失败次数为指数，首次等待 2 秒。
LINK_RECONNECT_BACKOFF_MAX_EXPONENT = 6  # 在计算幂之前封顶，避免长期断线时数值增长。
LINK_RECONNECT_BACKOFF_MAX = 60  # 重连退避的秒数上限。
LINK_HEARTBEAT_SEND_AHEAD = 1  # 平台下发的周期足够长时，提前这一时间发心跳。
LINK_HEARTBEAT_MISSED_INTERVALS = 2  # 按多少个本地心跳周期判定长时间没收到网关帧。
LINK_HEARTBEAT_GRACE = 15  # 判定长时间没收到网关帧时额外允许的延迟。
WEBHOOK_SCAN_INTERVAL = 0.001  # 直接创建 Webhook 进程时的循环间隔；启动配置可覆盖。
WEBHOOK_DEAD_INTERVAL = 16  # 直接创建 Webhook 进程时的停止等待；启动配置可覆盖。
qqGuildv2WebhookHeartbeatInterval = 300.0  # Webhook 存活日志及自探活间隔。
qqGuildv2WebhookSelfProbeTimeout = 5.0  # 单次 HTTP(S) 自探活请求超时。
WEBHOOK_ONLINE_GRACE = 5  # 探活间隔与请求超时以外的在线判定余量。

# ============ 扫码绑定 ============
QR_BIND_HTTP_TIMEOUT = 10  # 请求 QQ 扫码绑定服务的 HTTP 超时。
QR_BIND_SESSION_TTL = 300  # 本地会话有效期，过期销毁临时密钥。
QR_BIND_MAX_SESSIONS = 16  # 单个扫码管理器同时存在或正在创建的会话数。
QR_BIND_POLL_INTERVAL = 2  # 建议客户端轮询扫码状态的间隔。

# ============ SQLite 群与成员缓存 ============
STORE_SQLITE_BUSY_TIMEOUT = 5  # SQLite 遇到锁时的等待时间，由连接入口设置。
STORE_WRITE_INTERVAL = 5  # 后台合并提交写入的间隔。
STORE_SWEEP_INTERVAL = 3600  # 定期清理长时间不活跃的数据。
STORE_SWEEP_BATCH_SIZE = 1000  # 每类定期清理单次最多处理的记录数。
STORE_MEMBER_STALE_AGE = 60 * 86400  # 昵称等成员资料达到这个时长时标记为陈旧。
STORE_DORMANT_MEMBER_AGE = 120 * 86400  # 群长期不活跃时回收其成员，但保留群记录。
STORE_DORMANT_GROUP_AGE = 365 * 86400  # 群更长时间不活跃时才删除群记录。
STORE_SUSPECT_GROUP_AGE = 30 * 86400  # 疑似失效群超过这个时长才降为休眠。
STORE_MEMBER_PLACEHOLDER_AGE = 60 * 86400  # 无昵称和群名片的成员占位行保留时间。
STORE_MEMBER_RECONCILE_BATCH_SIZE = 490  # 成员校准单次 SQL 参数量，给其他占位符留余量。
STORE_LEGACY_BACKGROUND_THRESHOLD = 5000  # 旧群缓存超过这个文件数时改为后台导入。
STORE_LEGACY_BATCH_SIZE = 5000  # 旧缓存导入每次独立提交的记录数。
