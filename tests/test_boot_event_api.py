"""阶段 B3：bootEventAPI 的包序列与账号更新基线。"""

from types import SimpleNamespace

import OlivOS
from OlivOS.core.boot import bootRuntimeAPI
from boot_runtime_support import Packet


class RecordingQueue(object):
    def __init__(self):
        self.items = []

    def put(self, item, block=None):
        self.items.append(item)


def _context(event=None, type_event=None):
    system = {}
    if event is not None:
        system['event'] = event
    if type_event is not None:
        system['type_event'] = type_event
    queue_obj = RecordingQueue()
    control = SimpleNamespace(packet=Packet, control_queue=queue_obj)
    ctx = bootRuntimeAPI.BootContext(
        config={'system': system, 'models': {}},
        control=control,
        queues={},
    )
    return ctx, queue_obj


def test_emit_init_event_preserves_event_and_model_order():
    ctx, queue_obj = _context(event={'ready': ['a', 'b']})

    OlivOS.bootEventAPI.emit_init_event(ctx, ['ready'])

    assert [(packet.action, packet.key) for packet in queue_obj.items] == [
        ('init', 'a'),
        ('init', 'b'),
    ]


def test_emit_init_event_ignores_unknown_event():
    ctx, queue_obj = _context(event={'ready': ['a']})

    OlivOS.bootEventAPI.emit_init_event(ctx, ['missing'])

    assert queue_obj.items == []


def test_emit_stop_type_event_uses_type_event_table():
    ctx, queue_obj = _context(type_event={'shutdown': ['x', 'y']})

    OlivOS.bootEventAPI.emit_stop_type_event(ctx, ['shutdown'])

    assert [(packet.action, packet.key) for packet in queue_obj.items] == [
        ('stop_type', 'x'),
        ('stop_type', 'y'),
    ]


def test_apply_account_update_replaces_dicts_and_broadcasts(monkeypatch):
    ctx, queue_obj = _context()
    accounts = {'a': object()}
    enabled = {'a': accounts['a']}
    monkeypatch.setattr(
        OlivOS.accountAPI.Account,
        'getEnabledAccountData',
        lambda data: enabled,
    )

    OlivOS.bootEventAPI.apply_account_update(ctx, accounts)

    assert ctx.account_bot_info_dict is accounts
    assert ctx.plugin_bot_info_dict is enabled
    assert len(queue_obj.items) == 1
    packet = queue_obj.items[0]
    assert packet.action == 'send'
    assert packet.key['target'] == {'type': 'all', 'fliter': 'control_only'}
    assert packet.key['data'] == {'action': 'account_update', 'data': accounts}
