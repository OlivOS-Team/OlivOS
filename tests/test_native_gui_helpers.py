"""不创建可见应用窗口的原生界面辅助测试。"""

import base64
import hashlib
import os
import queue
import subprocess
import sys
import textwrap
from types import SimpleNamespace

import pytest

import OlivOS
from OlivOS.nativeGUI import multiLoginUIAPI, nativeWinUIAPI


pytestmark = [pytest.mark.native_gui, pytest.mark.skipif(os.name != 'nt', reason='Windows native GUI helpers')]


def _bot(model='napcat_show_new', bot_hash='hash1', enable=True, name='10001'):
    """构造原生界面辅助函数需要的最小账号结构。"""

    return SimpleNamespace(
        id=name,
        hash=bot_hash,
        enable=enable,
        platform={'platform': 'qq', 'sdk': 'onebot', 'model': model},
        post_info=SimpleNamespace(auto='True', type='post', port=5700, access_token='token'),
    )


def test_multi_login_scalar_helpers():
    """布尔、空列表和哈希辅助函数应保持历史语义。"""

    assert multiLoginUIAPI.str2bool('TRUE') is True
    assert multiLoginUIAPI.str2bool('false') is False
    assert multiLoginUIAPI.checkByListEmptyOr(['x', '', 'y']) is True
    assert multiLoginUIAPI.checkByListEmptyOr(['x', 'y']) is False
    assert multiLoginUIAPI.getHash('abc') == hashlib.md5(b'abc').hexdigest()


def test_release_base64_and_remove_directory(tmp_path):
    """Base64 资源应安全落盘，目录删除失败时可静默容忍。"""

    payload = base64.b64encode(b'payload')
    multiLoginUIAPI.releaseBase64Data(str(tmp_path / 'nested'), 'asset.bin', payload)
    assert (tmp_path / 'nested/asset.bin').read_bytes() == b'payload'
    multiLoginUIAPI.removeDir(str(tmp_path / 'nested'))
    assert not (tmp_path / 'nested').exists()
    multiLoginUIAPI.removeDir(str(tmp_path / 'missing'))


def test_send_account_update_publishes_reload_sequence():
    """账号编辑应按顺序通知系统事件并重新加载账号模型。"""

    control_queue = queue.Queue()
    multiLoginUIAPI.sendAccountUpdate(None, control_queue, {'accounts': ['new']})
    packets = [control_queue.get_nowait() for _ in range(4)]
    assert [packet.action for packet in packets] == [
        'call_system_event', 'call_account_update', 'call_system_stop_type_event', 'call_system_event',
    ]
    assert packets[1].key['data'] == {'accounts': ['new']}


def test_run_host_ui_asayc_tolerates_host_failures(monkeypatch):
    """asayc 启动器在宿主 UI 成功或异常退出后都应静默返回。"""

    class FakeHostUI:
        calls = []

        def __init__(self, **kwargs):
            self.UIData = {'flag_commit': False}
            self.start_result = kwargs['callbackData']['res'] is False
            FakeHostUI.calls.append(kwargs)

        def start(self):
            return self.start_result

    monkeypatch.setattr(multiLoginUIAPI.platform, 'system', lambda: 'Windows')
    monkeypatch.setattr(OlivOS.multiLoginUIAPI, 'HostUI', FakeHostUI)
    multiLoginUIAPI.run_HostUI_asayc({'account': object()}, queue.Queue())
    assert FakeHostUI.calls

    class BrokenHostUI:
        def __init__(self, **kwargs):
            raise RuntimeError('host unavailable')

    monkeypatch.setattr(OlivOS.multiLoginUIAPI, 'HostUI', BrokenHostUI)
    multiLoginUIAPI.run_HostUI_asayc({}, queue.Queue())


class FakeTree:
    """原生辅助测试使用的最小 Treeview 数据契约。"""

    def __init__(self, children):
        self.children = list(children)
        self.deleted = []
        self.focused = self.children[0] if self.children else None

    def get_children(self):
        return list(self.children)

    def delete(self, item):
        self.deleted.append(item)
        self.children.remove(item)

    def focus(self):
        return self.focused

    def item(self, item):
        return {'item': item}


def test_native_tree_helpers():
    """树查找应返回焦点行，裁剪时应保留最新记录。"""

    tree = FakeTree(['a', 'b', 'c', 'd'])
    assert nativeWinUIAPI.get_tree_force(tree) == {'item': 'a'}
    nativeWinUIAPI.keep_tree_thin(tree, max_num=3, step_num=2)
    assert tree.deleted == ['a', 'b']
    assert tree.children == ['c', 'd']


def test_native_release_base64_creates_directory(tmp_path):
    """WinUI 辅助方法应能把 Base64 资源写入不存在的目录。"""

    nativeWinUIAPI.releaseBase64Data(str(tmp_path / 'assets'), 'a.bin', base64.b64encode(b'a'))
    assert (tmp_path / 'assets/a.bin').read_bytes() == b'a'


def test_fix_treeview_color_filters_legacy_state_entries():
    """兼容修复只转发未禁用且未选中状态的样式映射。"""

    class FakeStyle:
        def __init__(self):
            self.calls = []

        def map(self, widget, **kwargs):
            self.calls.append((widget, kwargs))
            return [('!disabled', '!selected', 'ignored'), ('normal', 'kept')]

    style = FakeStyle()
    nativeWinUIAPI.fix_Treeview_color(style)
    assert style.calls[-1][0] == 'Treeview'
    assert style.calls[-1][1] == {
        'foreground': [('normal', 'kept')],
        'background': [('normal', 'kept')],
    }


def test_dock_account_display_and_filtering():
    """账号标签应使用元数据映射，禁用账号应从列表中隐藏。"""

    from OlivOS.core.core import accountMetadataAPI

    mapping_key = accountMetadataAPI.accountTypeList[0]
    mapping = accountMetadataAPI.accountTypeMappingList[mapping_key]
    enabled = _bot(mapping[2], bot_hash='enabled')
    disabled = _bot(mapping[2], bot_hash='disabled', enable=False, name='20002')
    dock = nativeWinUIAPI.dock(control_queue=queue.Queue(), rx_queue=queue.Queue(),
                               bot_info_dict={'enabled': enabled, 'disabled': disabled})

    assert dock.getPlatformDisplayName(enabled) == mapping_key
    assert dock.getPlatformDisplayName(SimpleNamespace(platform={'platform': 'unknown'}))
    assert dock.getAccountDisplayInfo('enabled', enabled, flagInit=True) == ('10001', mapping_key)
    assert dock.isAccountEnabled('enabled') is True
    assert dock.isAccountEnabled('disabled') is False
    assert dock.isAccountEnabled('missing') is False

    dock.updateAccountList(flagInit=True)
    assert dock.UIData['shallow_account_list_new'] == [('enabled', '10001', mapping_key)]
    assert dock.mergeAccountList() is True
    assert dock.UIData['shallow_account_list_initialized'] is True
    assert dock.UIData['shallow_menu_list']


def test_dock_falls_back_to_protocol_without_post_info():
    """缺少 post_info 时，已知平台仍应通过前三元组回退识别。"""

    from OlivOS.core.core import accountMetadataAPI

    mapping_key = accountMetadataAPI.accountTypeList[0]
    mapping = accountMetadataAPI.accountTypeMappingList[mapping_key]
    bot = SimpleNamespace(id='1', hash='h', enable=True,
                          platform={'platform': mapping[0], 'sdk': mapping[1], 'model': mapping[2]})
    assert nativeWinUIAPI.dock(bot_info_dict={'h': bot}).getPlatformDisplayName(bot) == mapping_key


def test_dock_account_list_send_and_control_event():
    """dock 应提供账号列表广播回调并转发账号更新控制包。"""

    rx_queue = queue.Queue()
    control_queue = queue.Queue()
    dock = nativeWinUIAPI.dock(control_queue=control_queue, rx_queue=rx_queue, bot_info_dict={})
    dock.updateShallowMenuAccountListSendFunc()()
    packet = rx_queue.get_nowait()
    assert packet.action == 'send'
    assert packet.key['data'] == {'action': 'update_account_list'}

    dock.on_control_rx(object())
    dock.on_control_rx(OlivOS.API.Control.packet('send', {'data': {'action': 'account_update'}, 'x': 1}))
    forwarded = rx_queue.get_nowait()
    assert forwarded.action == 'send'
    assert forwarded.key['data']['action'] == 'account_update'


def test_login_window_root_survives_gc_from_other_threads(tmp_path):
    """登录窗口根必须保留引用，否则其它线程的 GC 会跨线程析构 Tcl 解释器。"""

    script = textwrap.dedent('''
        import gc
        import queue
        import threading
        import tkinter

        from OlivOS.nativeGUI import multiLoginUIAPI

        original_init = tkinter.Tk.__init__

        def hidden_init(window, *args, **kwargs):
            original_init(window, *args, **kwargs)
            window.withdraw()

        tkinter.Tk.__init__ = hidden_init
        tkinter.Misc.mainloop = lambda window, n=0: None

        host = multiLoginUIAPI.HostUI('test', {}, rootMode=True, control_queue=queue.Queue())
        assert host.start() is False
        root = host.UIObject['root']
        assert any(item is root for item in multiLoginUIAPI.gHostUIRootKeepAlive)
        root.destroy()
        del root
        del host

        def pressure():
            gc.collect(2)

        worker = threading.Thread(target=pressure)
        worker.start()
        worker.join()
        print('survived')
    ''')
    result = subprocess.run(
        [sys.executable, '-c', script], cwd=tmp_path, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert 'survived' in result.stdout


def test_webui_password_request_is_a_native_control_event(monkeypatch):
    """WebUI 密码展示必须通过 nativeGUI 的控制事件投递，而不是另起进程。"""

    monkeypatch.setattr(nativeWinUIAPI, 'windows_desktop_available', lambda: True)
    rx_queue = queue.Queue()
    dock = nativeWinUIAPI.dock(rx_queue=rx_queue)
    assert dock.request_webui_password('event-fixture', migrated=True) is True
    packet = rx_queue.get_nowait()
    assert packet.action == 'send'
    assert packet.key['data'] == {
        'action': 'webui_password', 'password': 'event-fixture', 'migrated': True,
    }


def test_webui_password_event_dispatches_to_native_window(monkeypatch):
    """控制事件应在本组件的 Tk 主循环里交给密码窗口实现。"""

    calls = []
    monkeypatch.setattr(nativeWinUIAPI, 'show_password_dialog',
                        lambda master, password, migrated=False: calls.append((password, migrated)))
    dock = nativeWinUIAPI.dock(rx_queue=queue.Queue())
    dock.UIObject['main_tk'] = object()
    packet = OlivOS.API.Control.packet('send', {
        'data': {'action': 'webui_password', 'password': 'event-fixture', 'migrated': False},
    })
    dock.Proc_info.rx_queue.put(packet)
    dock.mainrun()
    assert calls == [('event-fixture', False)]


def test_tray_open_forum_skips_webui_sandbox_forwarding(monkeypatch):
    """托盘点击社区论坛不应向 WebUI 沙箱转发 open_page 事件。"""

    control_queue = queue.Queue()
    dock = nativeWinUIAPI.dock(control_queue=control_queue)
    monkeypatch.setattr(nativeWinUIAPI.platform, 'system', lambda: 'Windows')
    dock.sendOpenForum()
    packet = control_queue.get_nowait()
    assert packet.action == 'init_type_open_webview_page'
    assert packet.key['target'] == {'action': 'init', 'name': 'forum_page'}
    assert packet.key['data']['url'] == 'https://forum.olivos.run/'
    assert packet.key['data']['forward_webui'] is False

    opened = []
    errors = []
    monkeypatch.setattr(nativeWinUIAPI.platform, 'system', lambda: 'Linux')
    monkeypatch.setattr(nativeWinUIAPI.webbrowser, 'open', lambda url: (opened.append(url), True)[1])
    monkeypatch.setattr(nativeWinUIAPI.tkinter.messagebox, 'showerror',
                        lambda title, msg: errors.append((title, str(msg))))
    dock.sendOpenForum()
    assert opened == ['https://forum.olivos.run/']
    assert errors == []
    assert control_queue.empty()

    monkeypatch.setattr(nativeWinUIAPI.webbrowser, 'open', lambda url: False)
    dock.sendOpenForum()
    assert errors == [('webbrowser.Error', 'https://forum.olivos.run/')]
    assert control_queue.empty()


@pytest.mark.parametrize('language,authorization', [('en-US', 'Windows prompt'), ('zh-CN', 'Windows 授权')])
def test_tray_shows_shared_update_without_repeated_notifications(language, authorization):
    dock = nativeWinUIAPI.dock(rx_queue=queue.Queue())
    messages = []
    icon = SimpleNamespace(title='OlivOS', notify=messages.append)
    dock.UIObject['root_shallow'] = SimpleNamespace(UIObject={'shallow_root': icon})

    def event(action, **fields):
        dock.Proc_info.rx_queue.put(OlivOS.API.Control.packet('send', {'data': dict(action=action, **fields)}))
        dock.mainrun()

    token = OlivOS.L10NAPI.use_request_language(language)
    try:
        lifecycle = dict(operation='update', phase='preparing', request_id='web')
        event('instance_lifecycle', data=lifecycle)
        event('update_progress', request_id='web', status='downloading', downloaded=32, total=128)
        assert '25%' in icon.title
        event('update_progress', request_id='other', status='downloading', downloaded=96, total=128)
        assert '25%' in icon.title and len(messages) == 1
        event('update_progress', request_id='web', status='authorizing')
        assert authorization in icon.title and messages[-1] == icon.title
        event('instance_lifecycle', data=dict(lifecycle, phase='cancelled'))
        assert icon.title == 'OlivOS'
    finally:
        OlivOS.L10NAPI.reset_request_language(token)


@pytest.mark.parametrize('language,stopping,stopped', [
    ('en-US', 'Stopping', 'OlivOS update stopped.'), ('zh-CN', '正在停止', '已停止 OlivOS 更新。'),
])
def test_tray_user_stop_ignores_late_authorization_and_notifies_once(language, stopping, stopped):
    dock = nativeWinUIAPI.dock(rx_queue=queue.Queue())
    messages = []
    icon = SimpleNamespace(title='OlivOS', notify=messages.append)
    dock.UIObject['root_shallow'] = SimpleNamespace(UIObject={'shallow_root': icon})
    key = {'request_id': 'tray', 'started_at': 4}

    def event(action, **fields):
        dock.Proc_info.rx_queue.put(OlivOS.API.Control.packet('send', {'data': dict(action=action, **fields)}))
        dock.mainrun()

    token = OlivOS.L10NAPI.use_request_language(language)
    try:
        event('instance_lifecycle', data=dict(key, operation='update', phase='preparing'))
        messages.clear()
        event('update_progress', **dict(key, started_at=3), status='authorizing')
        event('instance_lifecycle', data=dict(key, operation='update', phase='cancelling'))
        event('update_progress', **key, status='authorizing')
        assert stopping in icon.title and not messages
        event('instance_lifecycle', data=dict(key, operation='update', phase='cancelled', reason='user_cancelled'))
        assert icon.title == 'OlivOS' and messages == [stopped]
    finally:
        OlivOS.L10NAPI.reset_request_language(token)


@pytest.mark.parametrize('status,language,expected', [
    ('permission_denied', 'en-US', 'permissions'), ('permission_denied', 'zh-CN', '权限'),
    ('uac_cancelled', 'en-US', 'still running'), ('uac_cancelled', 'zh-CN', '仍在运行'),
])
def test_tray_reports_update_permission_denial(monkeypatch, status, language, expected):
    dock = nativeWinUIAPI.dock(rx_queue=queue.Queue())
    notices = []
    monkeypatch.setattr(dock, 'notifyUpdate', notices.append)
    dock.Proc_info.rx_queue.put(OlivOS.API.Control.packet('send', {'data': {
        'action': 'update_install_result', 'interactive_tray': True, 'status': status,
    }}))
    token = OlivOS.L10NAPI.use_request_language(language)
    try:
        dock.mainrun()
    finally:
        OlivOS.L10NAPI.reset_request_language(token)
    assert expected in notices[0]


@pytest.mark.parametrize('accept,language,channel_label', [(False, 'en-US', 'Beta channel'), (True, 'zh-CN', '测试版')])
def test_tray_update_needs_confirmation_on_selected_channel(monkeypatch, accept, language, channel_label):
    control = queue.Queue()
    dock = nativeWinUIAPI.dock(control_queue=control)
    dock.UIObject['main_tk'] = None
    monkeypatch.setattr(dock, 'updateShallowMenuList', lambda: None)
    prompts = []
    monkeypatch.setattr(nativeWinUIAPI.tkinter.messagebox, 'askyesno',
                        lambda title, message, **kwargs: prompts.append(message) or accept)
    dock.sendOlivOSUpdateGet()
    start = control.get_nowait()
    assert start.action == 'update_check'
    assert 'channel' not in start.key  # uses the instance's saved channel
    offer = {'status': 'available', 'channel': 'beta', 'current_tag': '1.0.8-beta.1',
             'install_tag': '1.0.8-beta.2', 'candidate_id': 'offer'}
    dock.handleUpdateCheckResult(dict(offer, interactive_tray=False))
    assert dock.UIObject['flag_have_update'] and not prompts and control.empty()
    language_token = OlivOS.L10NAPI.use_request_language(language)
    try:
        dock.handleUpdateCheckResult(dict(offer, interactive_tray=True))
    finally:
        OlivOS.L10NAPI.reset_request_language(language_token)
    assert channel_label in prompts[0] and '1.0.8-beta.2' in prompts[0]
    if accept:
        install = control.get_nowait()
        assert install.action == 'update_install' and install.key['candidate_id'] == 'offer'
    assert control.empty()
