# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/qqGuildv2PassivePool.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   QQ 群聊与单聊的被动回复候选索引
'''

from bisect import bisect_left, insort
from collections import namedtuple
from heapq import heapify, heappop, heappush
from operator import attrgetter

from . import qqGuildv2Policy as _policy


_Entry = namedtuple('_Entry', 'expires_at key chat sender_id')


class _DeadlineIndex:
    """按到期时间维护最小堆；惰性删除产生的旧项数量有上限。"""

    def __init__(self, key):
        self.entries = {}
        self._heap = []
        self._key = key

    def put(self, entry):
        key = self._key(entry)
        old = self.entries.get(key)
        if old is not entry:
            self.entries[key] = entry
            heappush(self._heap, entry)
            if old is not None:
                self._compact()

    def discard(self, key):
        if self.entries.pop(key, None) is not None:
            self._compact()

    def first(self):
        while self._heap:
            entry = self._heap[0]
            # 同一消息重新入池时，ID 和到期时间可能与已淘汰的项相同。
            if self.entries.get(self._key(entry)) is entry:
                return entry
            heappop(self._heap)
        return None

    def _compact(self):
        size = len(self.entries)
        if not size:
            self._heap.clear()
            self.entries.clear()
        elif len(self._heap) > size + max(_policy.PASSIVE_HEAP_STALE_MIN, size // _policy.PASSIVE_HEAP_STALE_DIVISOR):
            # 旧项积累到阈值才重建索引，避免每次移除都扫描全部会话。
            self._heap = list(self.entries.values())
            heapify(self._heap)


class PassivePool:
    """按会话和到期时间索引候选，与序号分配共用可重入锁。

    调用方用原消息时间计算单调时钟截止点，并负责识别已失效凭据的重放。
    池内不保存消息正文、回复次数或永久失效标记。
    """

    def __init__(self, lock, *, max_size, per_chat, protected_depth):
        self._lock = lock
        self._max_size = max_size
        self._per_chat = per_chat
        self._protected_depth = protected_depth
        self._all = _DeadlineIndex(attrgetter('key'))
        self._deep = _DeadlineIndex(attrgetter('chat'))
        self._chats = {}

    def add(self, bot_hash, chat_type, chat_id, msg_id, sender_id, expires_at, now):
        if expires_at <= now:
            return
        with self._lock:
            self._prune(now)
            key = (bot_hash, msg_id)
            if key in self._all.entries:
                return

            chat_key = (bot_hash, chat_type, chat_id)
            chat = self._chats.get(chat_key)
            if chat is None:
                chat = self._chats[chat_key] = []
            else:
                chat_key = chat[0].chat  # 同一会话的候选共用键对象。
            entry = _Entry(expires_at, key, chat_key, sender_id)
            insort(chat, entry)
            self._all.put(entry)

            if len(chat) > self._per_chat:
                self._remove(chat[0])
            else:
                self._update_deep_head(chat_key, chat)
            if len(self._all.entries) > self._max_size:
                # 先把新项算入会话深度，再选取可以淘汰的最早到期项。
                self._remove(self._deep.first() or self._all.first())

    def origin(self, bot_hash, msg_id, now):
        with self._lock:
            entry = self._all.entries.get((bot_hash, msg_id))
            if entry is None or entry.expires_at <= now:
                return None
            _, chat_type, chat_id = entry.chat
            return chat_type, chat_id, entry.sender_id, entry.expires_at

    def candidates(self, bot_hash, chat_type, chat_id, now):
        with self._lock:
            chat = self._chats.get((bot_hash, chat_type, chat_id), ())
            return tuple(entry.key[1] for entry in chat if entry.expires_at > now)

    def discard(self, bot_hash, msg_id):
        with self._lock:
            entry = self._all.entries.get((bot_hash, msg_id))
            if entry is not None:
                self._remove(entry)

    def discard_chat(self, bot_hash, chat_type, chat_id):
        with self._lock:
            for entry in tuple(self._chats.get((bot_hash, chat_type, chat_id), ())):
                self._remove(entry)

    def prune(self, now):
        with self._lock:
            self._prune(now)

    def _prune(self, now):
        while True:
            entry = self._all.first()
            if entry is None or entry.expires_at > now:
                return
            self._remove(entry)

    def _remove(self, entry):
        self._all.discard(entry.key)
        chat = self._chats[entry.chat]
        chat.pop(bisect_left(chat, entry))
        self._update_deep_head(entry.chat, chat)
        if not chat:
            del self._chats[entry.chat]
            if not self._chats:
                self._chats.clear()

    def _update_deep_head(self, chat_key, chat):
        if len(chat) > self._protected_depth:
            self._deep.put(chat[0])
        else:
            self._deep.discard(chat_key)
