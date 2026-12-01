from functools import partial
from threading import RLock

from OlivOS.adapter.qqGuild import qqGuildv2SDKCommon as common
from OlivOS.adapter.qqGuild import qqGuildv2Policy as _policy


PassivePool = partial(
    common.PassivePool, max_size=_policy.QQ_PASSIVE_POOL_SIZE,
    per_chat=_policy.QQ_PASSIVE_POOL_PER_CHAT, protected_depth=_policy.QQ_PASSIVE_POOL_PROTECTED_DEPTH
)


def add(pool, msg_id, expires_at, *, bot='bot', kind='qq_group', chat='chat', sender='sender', now=0):
    pool.add(bot, kind, chat, msg_id, sender, expires_at, now)


def test_candidates_are_ordered_and_isolated_by_bot_and_conversation():
    pool = PassivePool(RLock())
    add(pool, 'later', 50)
    add(pool, 'first', 10)
    add(pool, 'other-group', 11, chat='other')
    add(pool, 'private', 12, kind='qq_private')
    add(pool, 'first', 13, bot='other-bot', kind='qq_private', sender='other-sender')

    assert pool.candidates('bot', 'qq_group', 'chat', 0) == ('first', 'later')
    assert pool.candidates('bot', 'qq_group', 'other', 0) == ('other-group',)
    assert pool.candidates('bot', 'qq_private', 'chat', 0) == ('private',)
    assert pool.candidates('other-bot', 'qq_group', 'chat', 0) == ()
    assert pool.origin('bot', 'first', 0) == ('qq_group', 'chat', 'sender', 10)
    assert pool.origin('other-bot', 'first', 0) == ('qq_private', 'chat', 'other-sender', 13)


def test_duplicate_keeps_original_origin_and_deadline_and_expired_entries_are_pruned():
    pool = PassivePool(RLock())
    add(pool, 'original', 10)
    add(pool, 'original', 100, chat='other', kind='qq_private', sender='other', now=1)
    add(pool, 'expired-on-arrival', 1, now=1)
    add(pool, 'live', 30, chat='other', kind='qq_private', now=1)

    assert pool.origin('bot', 'original', 9) == ('qq_group', 'chat', 'sender', 10)
    assert pool.origin('bot', 'original', 10) is None
    assert pool.origin('bot', 'expired-on-arrival', 1) is None
    assert pool.candidates('bot', 'qq_group', 'chat', 10) == ()
    assert pool.candidates('bot', 'qq_private', 'other', 10) == ('live',)

    pool.prune(10)
    assert ('bot', 'qq_group', 'chat') not in pool._chats
    assert ('bot', 'original') not in pool._all.entries
    assert pool.origin('bot', 'live', 10) == ('qq_private', 'other', 'sender', 30)
    pool.prune(30)
    assert not pool._chats
    assert not pool._all._heap
    assert not pool._deep._heap


def test_candidate_discard_uses_shared_reentrant_lock_without_writing_a_tombstone():
    lock = RLock()
    pool = PassivePool(lock)
    assert pool._lock is lock
    with lock:
        add(pool, 'same-id', 100)
        add(pool, 'same-id', 50, bot='other-bot')
        pool.discard('bot', 'same-id')
        pool.discard('bot', 'same-id')
        assert pool.origin('bot', 'same-id', 0) is None
        assert pool.candidates('bot', 'qq_group', 'chat', 0) == ()
        assert pool.origin('other-bot', 'same-id', 0) == ('qq_group', 'chat', 'sender', 50)

        # 是否允许同一 ID 重新入池，由共享计数器的持有方判断。
        add(pool, 'same-id', 100)
        assert pool.candidates('bot', 'qq_group', 'chat', 0) == ('same-id',)


def test_default_per_chat_capacity_keeps_latest_deadlines_not_latest_arrivals():
    pool = PassivePool(RLock())
    for expires_at in range(40, 0, -1):
        add(pool, str(expires_at), expires_at)
    assert pool.candidates('bot', 'qq_group', 'chat', 0) == tuple(map(str, range(9, 41)))
    assert pool.origin('bot', '8', 0) is None


def test_global_capacity_evicts_earliest_from_deep_chats_before_shallow_chats():
    pool = PassivePool(RLock(), max_size=11)
    add(pool, 'shallow', 1, chat='shallow')
    for i in range(5):
        add(pool, f'a{i}', 30 + i, chat='deep-a')
        add(pool, f'b{i}', 20 + i, chat='deep-b')

    add(pool, 'new', 50, chat='new')
    assert pool.candidates('bot', 'qq_group', 'deep-b', 0) == ('b1', 'b2', 'b3', 'b4')
    add(pool, 'newer', 51, chat='new')
    assert pool.candidates('bot', 'qq_group', 'deep-a', 0) == ('a1', 'a2', 'a3', 'a4')
    assert pool.candidates('bot', 'qq_group', 'shallow', 0) == ('shallow',)

    add(pool, 'newest', 52, chat='new')
    assert pool.candidates('bot', 'qq_group', 'shallow', 0) == ()
    assert pool.candidates('bot', 'qq_group', 'new', 0) == ('new', 'newer', 'newest')


def test_incoming_fifth_candidate_makes_its_conversation_deep():
    pool = PassivePool(RLock(), max_size=5)
    add(pool, 'shallow', 1, chat='shallow')
    for expires_at in range(2, 7):
        add(pool, str(expires_at), expires_at)

    assert pool.candidates('bot', 'qq_group', 'shallow', 0) == ('shallow',)
    assert pool.candidates('bot', 'qq_group', 'chat', 0) == ('3', '4', '5', '6')


def test_expiry_removes_old_entries_before_capacity_pressure_is_resolved():
    pool = PassivePool(RLock(), max_size=6)
    add(pool, 'expired', 5, chat='shallow')
    for expires_at in range(6, 11):
        add(pool, str(expires_at), expires_at)

    add(pool, 'new', 11, chat='other', now=5)
    assert pool.candidates('bot', 'qq_group', 'chat', 5) == ('6', '7', '8', '9', '10')
    assert pool.candidates('bot', 'qq_group', 'other', 5) == ('new',)
    assert ('bot', 'qq_group', 'shallow') not in pool._chats


def test_stale_heap_entries_are_bounded_during_discard_and_reinsert_churn():
    pool = PassivePool(RLock(), max_size=80)
    for expires_at in range(1, 6):
        add(pool, str(expires_at), expires_at, chat='stable')
    for expires_at in range(7, 11):
        add(pool, str(expires_at), expires_at, chat='churn')

    for _ in range(150):
        # 两个堆各有一个存活的堆顶，旧项不能靠弹出堆顶顺便清理。
        add(pool, 'reused', 6, chat='churn')
        pool.discard('bot', 'reused')
        for index in (pool._all, pool._deep):
            size = len(index.entries)
            assert len(index._heap) <= size + max(32, size // 4)

    add(pool, 'reused', 6, chat='churn')
    pool.prune(6)
    assert pool.candidates('bot', 'qq_group', 'churn', 6) == ('7', '8', '9', '10')
    assert not pool._deep.entries
    assert not pool._deep._heap
