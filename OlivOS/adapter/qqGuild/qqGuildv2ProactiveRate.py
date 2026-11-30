# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/adapter/qqGuild/qqGuildv2ProactiveRate.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   QQ 群聊与单聊主动发送限流
'''

from collections import OrderedDict, deque
from threading import Lock
from time import monotonic


_DAY_SECONDS = 86400


class ProactiveRateLimiter:
    def __init__(self, clock=monotonic):
        self._clock = clock
        self._lock = Lock()
        self._scopes = {}

    def reserve(self, app_id, scene, recipient, certified):
        """每次实际发信原子检查 Bot 和接收方额度；超额立即返回限制维度和剩余秒数。"""
        scope = (str(app_id), scene)
        with self._lock:
            now = self._clock()
            state = self._scopes.get(scope)
            if state is None:
                state = self._scopes[scope] = (deque(), OrderedDict())
            bot, recipients = state
            while bot and now - bot[0] >= 60:
                bot.popleft()
            if scene == 'qq_private':
                reason = self._blocked(bot, now, 1, 10 if certified else 5, 'bot_second')
                if reason:
                    return reason
            if scene == 'qq_group' or not certified:
                reason = self._blocked(bot, now, 60, 60 if certified else 30, 'bot_minute')
                if reason:
                    return reason

            # 最近发信时间有序，与日窗口一起回收过期接收方，不扫描整个成员表。
            while recipients:
                oldest = next(iter(recipients.values()))
                if now - oldest[-1] < _DAY_SECONDS:
                    break
                recipients.popitem(last=False)
            history = recipients.get(recipient)
            if history is None:
                history = recipients[recipient] = deque()
            else:
                while history and now - history[0] >= _DAY_SECONDS:
                    history.popleft()
                reason = self._blocked(history, now, 60, 20, 'recipient_minute')
                if reason:
                    return reason
                reason = self._blocked(history, now, _DAY_SECONDS, 1000, 'recipient_day')
                if reason:
                    return reason
                recipients.move_to_end(recipient)
            bot.append(now)
            history.append(now)
            return None

    @staticmethod
    def _blocked(history, now, window, limit, scope):
        # 只需要检查窗口内第 limit 条，不为不同窗口复制计数队列。
        if len(history) >= limit:
            remaining = window - (now - history[-limit])
            if remaining > 0:
                return scope, remaining
        return None
