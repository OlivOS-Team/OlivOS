"""In-memory QQ passive candidates; the shared counter owns replay and invalidation records."""

from bisect import bisect_left, insort
from collections import namedtuple
from heapq import heapify, heappop, heappush
from operator import attrgetter


_Entry = namedtuple('_Entry', 'expires_at key chat sender_id')
_PROTECTED_DEPTH = 4


class _DeadlineIndex:
    """Min-heap of live entries plus a bounded number of stale entries."""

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
            # A reinserted message can have the same ID and deadline as a stale entry.
            if self.entries.get(self._key(entry)) is entry:
                return entry
            heappop(self._heap)
        return None

    def _compact(self):
        size = len(self.entries)
        if not size:
            self._heap.clear()
            self.entries.clear()
        elif len(self._heap) > size + max(32, size // 4):
            # Rebuild only after enough removals/replacements, never by scanning all chats.
            self._heap = list(self.entries.values())
            heapify(self._heap)


class PassivePool:
    """Index same-chat candidates by deadline, using the counter's reentrant lock.

    Clock values are supplied by the caller on the same monotonic clock; the
    deadline must come from the original platform message time. The caller must
    reject replays of consumed/invalidated IDs using the shared counter before
    inserting. No message bodies, reply counts or tombstones are stored here.
    """

    def __init__(self, lock, *, max_size=128000, per_chat=32):
        self._lock = lock
        self._max_size = max_size
        self._per_chat = per_chat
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
                chat_key = chat[0].chat  # Share the session key between all of its entries.
            entry = _Entry(expires_at, key, chat_key, sender_id)
            insort(chat, entry)
            self._all.put(entry)

            if len(chat) > self._per_chat:
                self._remove(chat[0])
            else:
                self._update_deep_head(chat_key, chat)
            if len(self._all.entries) > self._max_size:
                # Count the incoming candidate when deciding which chats are above four.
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
        if len(chat) > _PROTECTED_DEPTH:
            self._deep.put(chat[0])
        else:
            self._deep.discard(chat_key)
