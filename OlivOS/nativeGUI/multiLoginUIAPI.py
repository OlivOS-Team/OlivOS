# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/multiLoginUIAPI.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   None
'''

import base64
import copy
import hashlib
import io
import os
import platform
import queue
import shutil
import threading
import tkinter
import traceback
import webbrowser
from tkinter import messagebox, ttk

from PIL import Image, ImageTk

import OlivOS
from OlivOS.core.L10N import L10NAPI

t = L10NAPI.t

dictColorContext = {
    'color_001': '#00A0EA',
    'color_002': '#BBE9FF',
    'color_003': '#40C3FF',
    'color_004': '#FFFFFF',
    'color_005': '#000000',
    'color_006': '#80D7FF'
}

# 登录窗口的 Tk 根在主线程创建，销毁后仍可能留在引用环里；若被其它线程的
# 循环 GC 回收，Tcl 解释器会在错误线程析构并触发 Tcl_AsyncDelete。保留根对象，
# 让析构只发生在进程退出时的主线程。每个进程最多一个登录窗口。
gHostUIRootKeepAlive = []


def _account_snapshot(account_data):
    snapshot = {}
    for key, bot in (account_data or {}).items():
        post = getattr(bot, 'post_info', None)
        snapshot[key] = (
            str(getattr(bot, 'id', '')),
            bool(getattr(bot, 'enable', True)),
            str(getattr(bot, 'password', '')),
            tuple(sorted((getattr(bot, 'platform', None) or {}).items())),
            bool(getattr(post, 'auto', False)),
            str(getattr(post, 'type', '')),
            str(getattr(post, 'host', '')),
            getattr(post, 'port', 0),
            str(getattr(post, 'access_token', '')),
            repr(getattr(bot, 'extends', None)),
            bool(getattr(bot, 'debug_mode', False)),
        )
    return snapshot


def run_HostUI_asayc(plugin_bot_info_dict, control_queue):
    if platform.system() == 'Windows':
        try:
            # 托盘已有 Tk 循环，同一个管理窗承载尚未提交的账号草稿。
            owner = tkinter._default_root
            existing = owner.children.get('account_manager') if owner is not None else None
            if existing is not None:
                host_ui = getattr(existing, '_olivos_host_ui', None)
                if host_ui is not None:
                    host_ui.sync_external_accounts(plugin_bot_info_dict)
                existing.deiconify()
                (existing.grab_current() or existing).lift()
                return
            tmp_callbackData = {'res': False}
            tmp_t = OlivOS.multiLoginUIAPI.HostUI(
                Model_name='OlivOS_multiLoginUI_asayc',
                Account_data=plugin_bot_info_dict,
                logger_proc=None,
                callbackData=tmp_callbackData,
                asaycMode=True,
                rootMode=owner is None,
                control_queue=control_queue
            )
            tmp_t.start()
        except Exception:
            traceback.print_exc()


def sendAccountUpdate(obj, control_queue, account_data):
    if control_queue is not None:
        control_queue.put(
            OlivOS.API.Control.packet(
                'call_system_event',
                {
                    'action': [
                        'account_edit_asayc_end'
                    ]
                }
            ),
            block=False
        )
        control_queue.put(
            OlivOS.API.Control.packet(
                'call_account_update',
                {
                    'data': account_data
                }
            ),
            block=False
        )
        control_queue.put(
            OlivOS.API.Control.packet(
                'call_system_stop_type_event',
                {
                    'action': [
                        'account_update'
                    ]
                }
            ),
            block=False
        )
        control_queue.put(
            OlivOS.API.Control.packet(
                'call_system_event',
                {
                    'action': [
                        'account_update'
                    ]
                }
            ),
            block=False
        )


def _run_qr_bind(manager, stopped, events):
    # 工作线程只持有协议对象，不引用任何 Tk 控件或 Tk 变量。
    bind_id = None
    try:
        session = manager.create_session()
        bind_id = session['bind_id']
        if stopped.is_set():
            return
        png = manager.get_qr_png(bind_id)
        events.put(('ready', (bind_id, session['qr_url'], png)))
        while not stopped.wait(session['poll_interval']):
            result = manager.poll_session(bind_id)
            if stopped.is_set():
                return
            events.put(('status', result))
            if result['status'] in (2, 3):
                return
    except OlivOS.qqGuildv2QrBindAPI.QrBindError as error:
        events.put(('error', str(error)))
    except KeyError:
        events.put(('error', t('The QR code has expired; close and scan again.')))
    finally:
        if bind_id is not None:
            manager.cancel_session(bind_id)


class QrBindDialog(tkinter.Toplevel):
    def __init__(self, parent, on_complete):
        super().__init__(parent)
        self.transient(parent)
        self.title(t('QQ Official QR binding'))
        self.resizable(False, False)
        self.on_complete = on_complete
        self.manager = OlivOS.qqGuildv2QrBindAPI.QrBindManager()
        self.events = queue.Queue()
        self.stopped = threading.Event()
        self.bind_id = None
        self.qr_url = None
        self.photo = None
        self.after_id = None

        body = ttk.Frame(self, padding=16)
        body.pack()
        panel = tkinter.Frame(body, width=264, height=264, bg='white')
        panel.pack()
        panel.pack_propagate(False)
        self.image_label = tkinter.Label(panel, bg='white', borderwidth=0)
        self.image_label.pack(expand=True, fill='both')
        self.status_label = ttk.Label(body, text=t('Getting QR code…'), anchor='center', wraplength=264)
        self.status_label.pack(fill='x', pady=(10, 12))
        actions = ttk.Frame(body)
        actions.pack()
        self.copy_button = ttk.Button(actions, text=t('Copy link'), command=self._copy_link, state='disabled')
        self.copy_button.pack(side='left')
        self.open_button = ttk.Button(actions, text=t('Open in browser'), command=self._open_link, state='disabled')
        self.open_button.pack(side='left', padx=6)
        ttk.Button(actions, text=t('Close'), command=self.destroy).pack(side='left')

        self.protocol('WM_DELETE_WINDOW', self.destroy)
        self.bind('<Escape>', lambda _event: self.destroy())
        self.bind('<Destroy>', self._on_destroy)
        try:
            if not os.path.exists('./resource/tmp_favoricon.ico'):
                releaseBase64Data('./resource', 'tmp_favoricon.ico', OlivOS.data.favoricon)
            self.iconbitmap('./resource/tmp_favoricon.ico')
        except (tkinter.TclError, OSError):
            pass
        self.grab_set()
        self.after_id = self.after(200, self._update_status)
        self.worker = threading.Thread(target=_run_qr_bind, args=(self.manager, self.stopped, self.events), daemon=True)
        self.worker.start()

    def _copy_link(self):
        if not self.qr_url:
            return
        self.clipboard_clear()
        self.clipboard_append(self.qr_url)
        self.status_label.configure(text=t('Link copied; open it in QQ.'))

    def _open_link(self):
        if not self.qr_url:
            return
        if not webbrowser.open(self.qr_url):
            self.status_label.configure(text=t('Unable to open the browser; copy the link.'))

    def _update_status(self):
        self.after_id = None
        while True:
            try:
                kind, data = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == 'ready':
                self.bind_id, self.qr_url, png = data
                resample = getattr(Image, 'Resampling', Image).NEAREST
                with Image.open(io.BytesIO(png)) as image:
                    image.thumbnail((264, 264), resample)
                    self.photo = ImageTk.PhotoImage(image, master=self)
                self.image_label.configure(image=self.photo)
                self.copy_button.state(['!disabled'])
                self.open_button.state(['!disabled'])
                self.status_label.configure(text=t('Scan with mobile QQ and confirm the binding.'))
            elif kind == 'error' or data['status'] == 3:
                self.status_label.configure(
                    text=data if kind == 'error' else t('The QR code has expired; close and scan again.')
                )
                self.image_label.configure(image='')
                self.photo = None
                self.copy_button.state(['disabled'])
                self.open_button.state(['disabled'])
                return
            elif data['status'] == 2:
                credentials = data['credentials']
                callback = self.on_complete
                self.destroy()
                callback(credentials)
                return
            else:
                self.status_label.configure(text=t('Waiting for mobile QQ confirmation…'))
        self.after_id = self.after(200, self._update_status)

    def _on_destroy(self, event):
        if event.widget is self:
            self._stop()

    def _stop(self):
        if self.stopped.is_set():
            return
        self.stopped.set()
        if self.after_id is not None:
            self.after_cancel(self.after_id)
            self.after_id = None
        if self.bind_id is not None:
            self.manager.cancel_session(self.bind_id)
        self.manager.close()
        self.events = None
        self.photo = None
        self.qr_url = None
        self.on_complete = None

    def destroy(self):
        self.grab_release()
        self._stop()
        super().destroy()


class HostUI(object):
    def __init__(
        self,
        Model_name,
        Account_data,
        logger_proc=None,
        callbackData=None,
        asaycMode=False,
        rootMode=True,
        control_queue=None
    ):
        self.Model_name = Model_name
        self.UIObject = {}
        self.UIData = {}
        self.UIConfig = {}
        self.logger_proc = logger_proc
        self.callbackData = callbackData
        self.asaycMode = asaycMode
        self.rootMode = rootMode
        self.control_queue = control_queue
        self.res = False
        # 运行中的编辑使用独立草稿，取消窗口时不能修改宿主账号对象。
        self.UIData['Account_data'] = copy.deepcopy(Account_data) if asaycMode else Account_data
        self.UIData['base_snapshot'] = _account_snapshot(self.UIData['Account_data'])
        self.UIData['external_updated'] = False
        self.UIData['flag_commit'] = False
        self.UIData['account_dirty'] = False
        self.UIConfig.update(dictColorContext)
        releaseBase64Data('./resource', 'tmp_favoricon.ico', OlivOS.data.favoricon)

    def sync_external_accounts(self, latest_account_data):
        latest_snapshot = _account_snapshot(latest_account_data)
        if latest_snapshot == self.UIData['base_snapshot']:
            return
        if not self.UIData['account_dirty']:
            self.UIData['Account_data'] = copy.deepcopy(latest_account_data) if self.asaycMode else latest_account_data
            self.UIData['base_snapshot'] = latest_snapshot
            self.UIData['external_updated'] = False
            self.tree_load()
        else:
            self.UIData['external_updated'] = True

    def log(self, log_level, log_message):
        if self.logger_proc is not None:
            self.logger_proc.log(log_level, log_message)

    def start(self):
        if self.rootMode:
            self.UIObject['root'] = tkinter.Tk()
            # 根对象必须跨线程 GC 存活，否则解释器可能在托盘线程里被析构。
            gHostUIRootKeepAlive.append(self.UIObject['root'])
        else:
            self.UIObject['root'] = tkinter.Toplevel(name='account_manager')
        self.UIObject['root']._olivos_host_ui = self
        self.UIObject['root'].title(t('OlivOS Login Manager - {0}', OlivOS.infoAPI.OlivOS_Version_Title))
        self.UIObject['root'].geometry('518x400')
        self.UIObject['root'].resizable(
            width=False,
            height=False
        )
        self.UIObject['root'].configure(bg=self.UIConfig['color_001'])

        self.UIObject['tree_style'] = ttk.Style(self.UIObject['root'])
        self.UIObject['tree_style_name'] = 'OlivOSAccount.Treeview'
        self.UIObject['tree_style'].configure(
            self.UIObject['tree_style_name'],
            rowheight=21
        )
        self.UIObject['tree_style'].map(
            self.UIObject['tree_style_name'],
            foreground=[('selected', '#FFFFFF')]
        )
        self.UIObject['tree'] = ttk.Treeview(
            self.UIObject['root'],
            style=self.UIObject['tree_style_name']
        )
        self.UIObject['tree_switch_dict'] = {}
        self.UIObject['tree']['show'] = 'headings'
        # self.UIObject['tree']['columns'] = ('ID', 'PLATFORM', 'SDK', 'MODEL')
        self.UIObject['tree']['columns'] = ('ENABLE', 'ID', 'TYPE')
        self.UIObject['tree'].column(
            'ENABLE',
            width=69,
            minwidth=69,
            stretch=False,
            anchor='center'
        )
        self.UIObject['tree'].column('ID', width=180)
        self.UIObject['tree'].column('TYPE', width=230)
        # self.UIObject['tree'].column('PLATFORM', width=100)
        # self.UIObject['tree'].column('SDK', width=100)
        # self.UIObject['tree'].column('MODEL', width=100)
        self.UIObject['tree'].heading('ENABLE', text=t('Enabled'))
        self.UIObject['tree'].heading('ID', text='ID')
        self.UIObject['tree'].heading('TYPE', text=t('Account type'))
        self.UIObject['tree'].tag_configure('account_disabled', foreground='#888888')
        self.UIObject['tree'].bind('<<TreeviewSelect>>', self.tree_update_selected_color)
        self.UIObject['tree'].bind('<Configure>', self.tree_switch_scroll, add='+')
        # 固定启用列宽度，保留其他列的手动调整能力
        self.UIObject['tree'].bind('<ButtonPress-1>', self.tree_block_enable_resize, add='+')
        # self.UIObject['tree'].heading('PLATFORM', text='PLATFORM')
        # self.UIObject['tree'].heading('SDK', text='SDK')
        # self.UIObject['tree'].heading('MODEL', text='MODEL')
        self.UIObject['tree']['selectmode'] = 'browse'
        # 这个加载流程现在需要后置
        # 因为它现在需要同时控制 self.UIObject['root_frame_first_root'] 这个遮罩层是否显示
        # self.tree_load()
        self.UIObject['tree'].place(x=0, y=0, width=500, height=350)
        self.UIObject['tree_rightkey_menu'] = tkinter.Menu(self.UIObject['root'], tearoff=False)
        self.UIObject['root'].bind('<Button-3>', lambda x: self.tree_rightKey(x))

        self.UIObject['tree_yscroll'] = ttk.Scrollbar(
            self.UIObject['root'],
            orient="vertical",
            command=self.tree_yview
        )
        self.UIObject['tree_yscroll'].place(
            x=500,
            y=0,
            width=18,
            height=350
        )
        self.UIObject['tree'].configure(
            yscrollcommand=self.tree_yscroll_set
        )

        self.tree_UI_Button_init(
            name='root_Button_NEW',
            text=t('New account'),
            command=lambda: self.tree_edit('create'),
            x=10,
            y=358,
            width=87,
            height=34
        )
        self.tree_UI_Button_init(
            name='root_Button_NEW_MENU', text='▾', command=self._show_new_menu,
            x=98, y=358, width=29, height=34
        )
        menu = tkinter.Menu(self.UIObject['root'], tearoff=False)
        menu.add_command(label=t('New account (general)'), command=lambda: self.tree_edit('create'))
        menu.add_command(label=t('QQ Official QR creation'), command=self._quick_qr_create)
        self.UIObject['root_new_menu'] = menu

        self.tree_UI_Button_init(
            name='root_Button_EDIT',
            text=t('Edit'),
            command=lambda: self.tree_edit('update'),
            x=137,
            y=358,
            width=117,
            height=34
        )

        self.tree_UI_Button_init(
            name='root_Button_DEL',
            text=t('Delete'),
            command=lambda: self.tree_edit('delete'),
            x=264,
            y=358,
            width=117,
            height=34
        )

        self.tree_UI_Button_init(
            name='root_Button_COMMIT',
            text=t('Start OlivOS'),
            command=lambda: self.account_data_commit(),
            x=391,
            y=358,
            width=117,
            height=34
        )

        # 无账号时的引导遮罩层
        self.UIObject['root_frame_first_root'] = tkinter.Frame(self.UIObject['root'])
        self.UIObject['root_frame_first_root'].configure(relief=tkinter.FLAT)
        self.UIObject['root_frame_first_root'].configure(bg=self.UIConfig['color_001'], borderwidth=0)
        # 这个组件使用这两个方法进行显示和隐藏
        # 位置信息依赖此处的数据
        # 是否显示通常受到数据控制其是否显示
        # self.frame_show('root_frame_first_root')
        # self.frame_hide('root_frame_first_root')
        self.UIConfig['root_frame_first_root_place'] = {
            'x': 0,
            'y': 0,
            'width': 518,
            'height': 400
        }

        self.UIObject['root_frame_first_root_label_note_new'] = tkinter.Label(
            self.UIObject['root_frame_first_root'],
            text='\n'.join(
                [
                    t('Welcome to OlivOS'),
                    '',
                    t('You can create your first account here')
                ]
            )
        )
        self.UIObject['root_frame_first_root_label_note_new'].configure(
            bg=self.UIConfig['color_001'],
            fg=self.UIConfig['color_004'],
            font=('等线', 16, 'bold')
        )
        self.UIObject['root_frame_first_root_label_note_new'].place(
            x=int(518 / 2 - 518 / 2),
            y=int(400 / 2 / 2 + 20 - 200 / 2),
            width=518,
            height=200
        )

        self.tree_UI_Button_init(
            name='root_frame_first_root_Button_FIRST_NEW',
            text=t('Create an account'),
            command=lambda: self.tree_edit('create'),
            x=int(518 / 2 - 250 / 2),
            y=int(400 / 2 + 20 - 48 / 2),
            width=250,
            height=48,
            root='root_frame_first_root'
        )
        self.UIObject['root_frame_first_root_Button_FIRST_NEW'].configure(font='等线 16 bold')
        self.tree_UI_Button_init(
            name='root_frame_first_root_Button_QR_NEW', text=t('QQ Official QR creation'),
            command=self._quick_qr_create,
            x=134, y=258, width=250, height=48, root='root_frame_first_root'
        )
        self.UIObject['root_frame_first_root_Button_QR_NEW'].configure(font='等线 16 bold')

        self.UIObject['root_frame_first_root_label_note_commit'] = tkinter.Label(
            self.UIObject['root_frame_first_root'],
            text='\n'.join(
                [
                    t('Or you can')
                ]
            )
        )
        self.UIObject['root_frame_first_root_label_note_commit'].configure(
            bg=self.UIConfig['color_001'],
            fg=self.UIConfig['color_004'],
            font=('等线', 12, 'bold')
        )
        self.UIObject['root_frame_first_root_label_note_commit'].place(
            x=391 - 16 * 6 - 8,
            y=358,
            width=16 * 6,
            height=34
        )

        self.tree_UI_Button_init(
            name='root_frame_first_root_Button_FIRST_COMMIT',
            text=t('Launch directly'),
            command=lambda: self.frame_show('root_frame_skip_root'),
            x=391,
            y=358,
            width=117,
            height=34,
            root='root_frame_first_root'
        )

        # 确认真的要无账号启动时的引导遮罩层
        self.UIObject['root_frame_skip_root'] = tkinter.Frame(self.UIObject['root'])
        self.UIObject['root_frame_skip_root'].configure(relief=tkinter.FLAT)
        self.UIObject['root_frame_skip_root'].configure(bg=self.UIConfig['color_001'], borderwidth=0)
        # 这个组件使用这两个方法进行显示和隐藏
        # 位置信息依赖此处的数据
        # 需要按钮流程控制其是否显示
        # self.frame_show('root_frame_skip_root')
        # self.frame_hide('root_frame_skip_root')
        self.UIConfig['root_frame_skip_root_place'] = {
            'x': 0,
            'y': 0,
            'width': 518,
            'height': 400
        }

        self.UIObject['root_frame_skip_root_label_note_commit'] = tkinter.Label(
            self.UIObject['root_frame_skip_root'],
            text='\n'.join(
                [
                    t('Most OlivOS features are based on accounts'),
                    '',
                    t('OlivOS can run without any account'),
                    t('But make sure you really know what you are doing'),
                    '',
                    t('Do you really want to do this?')
                ]
            )
        )
        self.UIObject['root_frame_skip_root_label_note_commit'].configure(
            bg=self.UIConfig['color_001'],
            fg=self.UIConfig['color_004'],
            font=('等线', 16, 'bold')
        )
        self.UIObject['root_frame_skip_root_label_note_commit'].place(
            x=int(518 / 2 - 518 / 2),
            y=int(400 / 2 / 2 - 200 / 2),
            width=518,
            height=200
        )

        self.tree_UI_Button_init(
            name='root_frame_skip_root_Button_FIRST_COMMIT',
            text=t('Yes, launch directly'),
            command=lambda: self.account_data_commit(),
            x=int(518 / 2 - 250 / 2),
            y=int(400 / 2 + 20 - 48 / 2),
            width=250,
            height=48,
            root='root_frame_skip_root'
        )
        self.UIObject['root_frame_skip_root_Button_FIRST_COMMIT'].configure(font='等线 16 bold')

        self.tree_UI_Button_init(
            name='root_frame_skip_root_Button_FIRST_COMMIT_BACK',
            text=t('I clicked wrong, take me back'),
            command=lambda: self.frame_hide('root_frame_skip_root'),
            x=int(518 / 2 - 250 / 2),
            y=int(400 / 2 + 20 + 48 * 1 + 15 - 48 / 2),
            width=250,
            height=48,
            root='root_frame_skip_root'
        )
        self.UIObject['root_frame_skip_root_Button_FIRST_COMMIT_BACK'].configure(font='等线 16 bold')

        # 这个数据加载过程会在后续多次反复执行
        self.tree_load()

        self.UIObject['root'].iconbitmap('./resource/tmp_favoricon.ico')

        if self.rootMode:
            self.UIObject['root'].mainloop()

        return self.res

    def frame_show(self, name):
        if name in ['root_frame_first_root', 'root_frame_skip_root']:
            self.UIObject[name].place(**self.UIConfig[f'{name}_place'])

    def frame_hide(self, name):
        if name in ['root_frame_first_root', 'root_frame_skip_root']:
            self.UIObject[name].place_forget()

    def buttom_action(self, name, action):
        if name in self.UIObject:
            if action == '<Enter>':
                self.UIObject[name].configure(bg=self.UIConfig['color_006'])
            if action == '<Leave>':
                self.UIObject[name].configure(bg=self.UIConfig['color_003'])

    def tree_UI_Button_init(self, name, text, command, x, y, width, height, root='root'):
        self.UIObject[name] = tkinter.Button(
            self.UIObject[root],
            text=text,
            command=command,
            bd=0,
            activebackground=self.UIConfig['color_002'],
            activeforeground=self.UIConfig['color_001'],
            bg=self.UIConfig['color_003'],
            fg=self.UIConfig['color_004'],
            relief='groove',
            font='等线 12 bold'
        )
        self.UIObject[name].bind('<Enter>', lambda x: self.buttom_action(name, '<Enter>'))
        self.UIObject[name].bind('<Leave>', lambda x: self.buttom_action(name, '<Leave>'))
        self.UIObject[name].place(
            x=x,
            y=y,
            width=width,
            height=height
        )

    def _show_new_menu(self):
        button = self.UIObject['root_Button_NEW_MENU']
        self.UIObject['root_new_menu'].tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())

    def _quick_qr_create(self):
        root = self.UIObject['root']
        if self.UIData['account_dirty'] and not messagebox.askyesno(
            t('Save account changes'),
            t('Current unsubmitted account changes will also be saved and applied by QR creation. Continue?'),
            parent=root
        ):
            return
        QrBindDialog(root, self._commit_qr_account)

    def _commit_qr_account(self, credentials, app_secret=None):
        items = (
            [{'app_id': credentials, 'app_secret': app_secret}]
            if not isinstance(credentials, list) else credentials
        )
        accounts = self.UIData['Account_data']
        changed = False
        for item in items:
            row = OlivOS.qqGuildv2QrBindAPI.build_qqguild_v2_ws_account(item['app_id'], item['app_secret'])
            server = row['server']
            bot = OlivOS.API.bot_info_T(
                id=row['id'], password=row['password'], server_auto=server['auto'], server_type=server['type'],
                host=server['host'], port=server['port'], access_token=server['access_token'],
                platform_sdk=row['sdk_type'], platform_platform=row['platform_type'], platform_model=row['model_type']
            )
            # bot.hash 的身份键是 ID + SDK + 平台，不含模型或连接类型。
            if bot.hash in accounts:
                if not messagebox.askyesno(
                    t('Update existing account'),
                    t('Account {0} already exists. Update only AppSecret and save?', bot.id),
                    parent=self.UIObject['root'],
                ):
                    continue
                accounts[bot.hash].post_info.access_token = server['access_token']
            else:
                accounts[bot.hash] = bot
            changed = True
        if changed:
            self.account_data_commit()

    def tree_rightKey(self, event):
        self.UIObject['tree_rightkey_menu'].delete(0, tkinter.END)
        self.UIObject['tree_rightkey_menu'].add_command(label=t('New'), command=lambda: self.tree_edit('create'))
        self.UIObject['tree_rightkey_menu'].add_command(label=t('Edit'), command=lambda: self.tree_edit('update'))
        self.UIObject['tree_rightkey_menu'].add_command(label=t('Delete'), command=lambda: self.tree_edit('delete'))
        self.UIObject['tree_rightkey_menu'].add_command(label=t('Confirm'), command=lambda: self.account_data_commit())
        self.UIObject['tree_rightkey_menu'].post(event.x_root, event.y_root)

    def tree_load(self):
        self.tree_switch_clear()
        tmp_tree_item_children = self.UIObject['tree'].get_children()
        for tmp_tree_item_this in tmp_tree_item_children:
            self.UIObject['tree'].delete(tmp_tree_item_this)
        for Account_hash_this in self.UIData['Account_data']:
            item_id = self.UIObject['tree'].insert(
                '',
                tkinter.END,
                text=Account_hash_this,
                values=(
                    '',
                    self.UIData['Account_data'][Account_hash_this].id,
                    self.get_account_data_type_name(Account_hash_this)
                    # self.UIData['Account_data'][Account_hash_this].platform['platform'],
                    # self.UIData['Account_data'][Account_hash_this].platform['sdk'],
                    # self.UIData['Account_data'][Account_hash_this].platform['model']
                ),
                tags=(
                    ()
                    if getattr(self.UIData['Account_data'][Account_hash_this], 'enable', True) is True
                    else ('account_disabled',)
                )
            )
            self.tree_switch_add(item_id, Account_hash_this)
        self.UIObject['root'].update_idletasks()
        self.tree_switch_refresh()
        if len(self.UIData['Account_data']) <= 0:
            self.frame_show('root_frame_first_root')
        else:
            self.frame_hide('root_frame_first_root')

    def tree_switch_add(self, item_id, account_hash):
        account = self.UIData['Account_data'][account_hash]
        variable = tkinter.BooleanVar(
            master=self.UIObject['root'],
            value=getattr(account, 'enable', True) is True
        )
        switch = tkinter.Canvas(
            self.UIObject['tree'],
            highlightthickness=0,
            borderwidth=0,
            takefocus=False,
            background='#FFFFFF',
            cursor='arrow'
        )
        switch.bind(
            '<Button-1>',
            lambda event: self.tree_switch_click(event, account_hash)
        )
        switch.bind(
            '<Motion>',
            lambda event: self.tree_switch_motion(event, account_hash)
        )
        switch.bind('<Leave>', lambda event: switch.configure(cursor='arrow'))
        self.UIObject['tree_switch_dict'][account_hash] = {
            'item_id': item_id,
            'variable': variable,
            'widget': switch
        }

    def tree_switch_clear(self):
        for switch_data in self.UIObject.get('tree_switch_dict', {}).values():
            try:
                switch_data['widget'].destroy()
            except Exception:
                pass
        self.UIObject['tree_switch_dict'] = {}

    def tree_switch_toggle(self, account_hash):
        if (
            account_hash not in self.UIData['Account_data']
            or account_hash not in self.UIObject['tree_switch_dict']
        ):
            return
        switch_data = self.UIObject['tree_switch_dict'][account_hash]
        account = self.UIData['Account_data'][account_hash]
        account.enable = switch_data['variable'].get() is True
        self.UIData['account_dirty'] = True
        self.UIObject['tree'].item(
            switch_data['item_id'],
            tags=(() if account.enable is True else ('account_disabled',))
        )
        self.UIObject['tree'].selection_set(switch_data['item_id'])
        self.UIObject['tree'].focus(switch_data['item_id'])
        self.tree_update_selected_color()

    def tree_switch_click(self, event, account_hash):
        switch_data = self.UIObject.get('tree_switch_dict', {}).get(account_hash)
        if switch_data is None:
            return 'break'
        box_bounds = switch_data.get('box_bounds')
        if box_bounds is not None and (
            box_bounds[0] <= event.x <= box_bounds[2]
            and box_bounds[1] <= event.y <= box_bounds[3]
        ):
            switch_data['variable'].set(not switch_data['variable'].get())
            self.tree_switch_toggle(account_hash)
        return 'break'

    def tree_switch_motion(self, event, account_hash):
        switch_data = self.UIObject.get('tree_switch_dict', {}).get(account_hash)
        if switch_data is None:
            return
        box_bounds = switch_data.get('box_bounds')
        cursor = 'hand2'
        if box_bounds is None or not (
            box_bounds[0] <= event.x <= box_bounds[2]
            and box_bounds[1] <= event.y <= box_bounds[3]
        ):
            cursor = 'arrow'
        switch_data['widget'].configure(cursor=cursor)

    def tree_switch_refresh(self):
        for switch_data in self.UIObject.get('tree_switch_dict', {}).values():
            cell_bbox = self.UIObject['tree'].bbox(switch_data['item_id'], '#1')
            if cell_bbox:
                switch_width = min(25, cell_bbox[2])
                switch_height = min(13, cell_bbox[3])
                switch_data['widget'].place(
                    x=cell_bbox[0] + (cell_bbox[2] - switch_width) // 2,
                    y=cell_bbox[1] + (cell_bbox[3] - switch_height) // 2,
                    width=switch_width,
                    height=switch_height
                )
                switch_data['width'] = switch_width
                switch_data['height'] = switch_height
            else:
                switch_data['widget'].place_forget()
        self.tree_switch_update_appearance()

    def tree_switch_update_appearance(self):
        switch_dict = self.UIObject.get('tree_switch_dict', {})
        if not switch_dict:
            return
        for switch_data in switch_dict.values():
            self.tree_switch_draw(switch_data)

    def tree_switch_draw(self, switch_data):
        canvas = switch_data['widget']
        canvas.delete('all')
        width = switch_data.get('width', 25)
        height = switch_data.get('height', 13)
        item_id = switch_data['item_id']
        canvas_background = '#FFFFFF'
        selected = item_id in self.UIObject['tree'].selection()
        if selected:
            canvas_background = self.UIObject['tree_style'].lookup(
                self.UIObject['tree_style_name'],
                'background',
                ('selected',)
            ) or '#0078D7'
        canvas.configure(background=canvas_background)

        enabled = switch_data['variable'].get() is True
        track_color = '#00A0EA' if enabled else '#A9AEB3'
        if selected:
            track_outline_color = '#FFFFFF'
        else:
            track_outline_color = '#005B86' if enabled else '#555C62'
        track_pixel_runs = (
            (4, 20),
            (2, 22),
            (1, 23),
            (0, 24),
            (0, 24),
            (0, 24),
            (0, 24),
            (0, 24),
            (0, 24),
            (0, 24),
            (1, 23),
            (2, 22),
            (4, 20)
        )
        for pixel_top, (pixel_left, pixel_right) in enumerate(track_pixel_runs):
            canvas.create_rectangle(
                pixel_left,
                pixel_top,
                pixel_right + 1,
                pixel_top + 1,
                fill=track_outline_color,
                outline=''
            )
        track_fill_pixel_runs = (
            None,
            (4, 20),
            (3, 21),
            (2, 22),
            (1, 23),
            (1, 23),
            (1, 23),
            (1, 23),
            (1, 23),
            (2, 22),
            (3, 21),
            (4, 20),
            None
        )
        for pixel_top, pixel_run in enumerate(track_fill_pixel_runs):
            if pixel_run is None:
                continue
            pixel_left, pixel_right = pixel_run
            canvas.create_rectangle(
                pixel_left,
                pixel_top,
                pixel_right + 1,
                pixel_top + 1,
                fill=track_color,
                outline=''
            )
        knob_size = height - 4
        knob_left = width - knob_size - 2 if enabled else 2
        canvas.create_oval(
            knob_left,
            2,
            knob_left + knob_size - 1,
            knob_size + 1,
            fill='#FFFFFF',
            outline=''
        )
        switch_data['box_bounds'] = (0, 0, width - 1, height - 1)

    def tree_switch_scroll(self, event=None):
        self.UIObject['root'].after_idle(self.tree_switch_refresh)

    def tree_block_enable_resize(self, event):
        tree = self.UIObject['tree']
        if (
            tree.identify_region(event.x, event.y) == 'separator'
            and tree.identify_column(event.x) == '#1'
        ):
            return 'break'

    def tree_yview(self, *args):
        self.UIObject['tree'].yview(*args)
        self.tree_switch_refresh()

    def tree_yscroll_set(self, first, last):
        self.UIObject['tree_yscroll'].set(first, last)
        self.UIObject['root'].after_idle(self.tree_switch_refresh)

    def tree_update_selected_color(self, event=None):
        selected_item_list = self.UIObject['tree'].selection()
        selected_foreground = '#FFFFFF'
        if selected_item_list:
            account_hash = self.UIObject['tree'].item(selected_item_list[0], 'text')
            account = self.UIData['Account_data'].get(account_hash)
            if account is not None and getattr(account, 'enable', True) is not True:
                selected_foreground = '#888888'
        self.UIObject['tree_style'].map(
            self.UIObject['tree_style_name'],
            foreground=[('selected', selected_foreground)]
        )
        self.tree_switch_update_appearance()

    def tree_edit(self, action):
        hash_key_how = None
        if action == 'update' or action == 'delete':
            hash_key_how = get_tree_force(self.UIObject['tree'])['text']
            if hash_key_how == '':
                action = 'create'
        edit_action = TreeEditUI(
            action=action,
            Account_data=self.UIData['Account_data'],
            hash_key=hash_key_how,
            edit_commit_callback=self.tree_edit_commit,
            parent=self.UIObject['root']
        )
        edit_action.start()

    def tree_edit_commit(self, Edit_res):
        [
            Edit_action,
            Edit_old_hash,
            Edit_new_info
        ] = Edit_res
        if Edit_action == 'update' or Edit_action == 'delete':
            if Edit_old_hash in self.UIData['Account_data']:
                self.UIData['Account_data'].pop(Edit_old_hash)
        if Edit_action == 'create' or Edit_action == 'update':
            self.UIData['Account_data'][Edit_new_info.hash] = Edit_new_info
        if Edit_action in ('create', 'update', 'delete'):
            self.UIData['account_dirty'] = True
        self.tree_load()

    def account_data_commit(self):
        if self.UIData.get('external_updated') and not messagebox.askyesno(
            t('Account changed by another window'),
            t('The account list was updated externally while open. Overwrite it with the current draft anyway?'),
            parent=self.UIObject['root']
        ):
            return
        self.UIData['flag_commit'] = True
        self.res = True
        if type(self.callbackData) is dict:
            self.callbackData['res'] = self.res
        try:
            OlivOS.qqGuildv2WebhookServerAPI.ensure_qqGuildv2_webhook_ssl_dirs(
                self.UIData['Account_data']
            )
        except Exception:
            pass
        sendAccountUpdate(self, self.control_queue, self.UIData['Account_data'])
        self.UIObject['root'].destroy()

    def get_account_data_type_name(self, hash_key):
        res = '自定义'
        list_data_check = [
            str(self.UIData['Account_data'][hash_key].platform['platform']),
            str(self.UIData['Account_data'][hash_key].platform['sdk']),
            str(self.UIData['Account_data'][hash_key].platform['model']),
            str(self.UIData['Account_data'][hash_key].post_info.auto),
            str(self.UIData['Account_data'][hash_key].post_info.type)
        ]
        for type_this in OlivOS.accountMetadataAPI.accountTypeList:
            flag_hit = True
            for list_data_check_i in range(len(list_data_check)):
                if (
                    list_data_check[list_data_check_i]
                    != OlivOS.accountMetadataAPI.accountTypeMappingList[type_this][list_data_check_i]
                ):
                    flag_hit = False
                    break
            if flag_hit:
                break
        if flag_hit:
            res = type_this
        return OlivOS.accountMetadataAPI.getAccountLabel(res)


class TreeEditUI(object):
    def __init__(self, action, Account_data, hash_key=None, edit_commit_callback=None, parent=None):
        self.parent = parent
        self.hash_key = hash_key
        self.action = action
        self.edit_commit_callback = edit_commit_callback
        self.UIObject = {}
        self.UIConfig = {}
        self.UIConfig.update(dictColorContext)
        self.UIData = {
            'Account_data': Account_data,
            'Edit_res': ['none', 'OLDHASH', None],
            'edit_root_Combobox_platform_StringVar': tkinter.StringVar(parent),
            'edit_root_Combobox_sdk_StringVar': tkinter.StringVar(parent),
            'edit_root_Combobox_model_StringVar': tkinter.StringVar(parent),
            'edit_root_Entry_ID_StringVar': tkinter.StringVar(parent),
            'edit_root_Entry_Password_StringVar': tkinter.StringVar(parent),
            'edit_root_Combobox_Server_auto_StringVar': tkinter.StringVar(parent),
            'edit_root_Combobox_Server_type_StringVar': tkinter.StringVar(parent),
            'edit_root_Entry_Server_host_StringVar': tkinter.StringVar(parent),
            'edit_root_Entry_Server_port_StringVar': tkinter.StringVar(parent),
            'edit_root_Entry_Server_access_token_StringVar': tkinter.StringVar(parent),
            'edit_root_Entry_Webhook_callback_StringVar': tkinter.StringVar(parent),
            'edit_root_Combobox_Account_type_StringVar': tkinter.StringVar(parent),
            'edit_root_Entry_Extend_StringVar': tkinter.StringVar(parent),
            'edit_root_Entry_Extend2_StringVar': tkinter.StringVar(parent),
            'edit_root_Combobox_qsign_protocal_StringVar': tkinter.StringVar(parent),
            'edit_root_Combobox_qsign_protocal_list': [
                'AstralQsign',
                '手动',
                '9.0.95',
                '9.0.56',
                '8.9.85',
                '8.9.83',
                '8.9.80',
                '8.9.73',
                '8.9.71',
                '8.9.70',
                '8.9.68',
                '8.9.63',
                '8.9.58',
            ],
            'edit_root_Combobox_qsign_protocal_list_exemod': [
                'AstralQsign'
            ],
            'edit_root_Entry_Extend_list': [
                'edit_root_Entry_Extend',
                'edit_root_Entry_Extend2'
            ],
            'edit_root_Entry_qsign_list': [],
            'edit_root_Entry_qsign_num': 1,
            'edit_root_Combobox_dict': OlivOS.accountMetadataAPI.getAccountEditorMetadata(),
            'edit_root_Combobox_Server_auto_list': OlivOS.accountMetadataAPI.accountTypeDataList_server_auto,
            'edit_root_Combobox_Server_type_list': OlivOS.accountMetadataAPI.accountTypeDataList_server_type
        }
        # 下拉框显示本地化标签，提交时仍使用稳定的账号类型 ID。
        tmp_labels = self.UIData['edit_root_Combobox_dict']['type_label_list']
        tmp_type_list = self.UIData['edit_root_Combobox_dict']['type_list']
        tmp_display_list = [tmp_labels.get(item, item) for item in tmp_type_list]
        self.UIData['edit_root_Combobox_dict']['type_display_list'] = tmp_display_list
        self.UIData['edit_root_Combobox_dict']['type_display_to_id'] = dict(zip(tmp_display_list, tmp_type_list))
        # 此处进行type_mapping_list的拼合
        tmp_type_mapping_list = {}
        for key_this in OlivOS.accountMetadataAPI.accountTypeMappingList:
            tmp_mapping_slot = copy.deepcopy(OlivOS.accountMetadataAPI.accountTypeMappingList[key_this])
            tmp_Entry_slot = None
            if key_this in self.UIData['edit_root_Combobox_dict']['type_mapping_list_Entry_slot']:
                tmp_Entry_slot = self.UIData['edit_root_Combobox_dict']['type_mapping_list_Entry_slot'][key_this]
            else:
                tmp_Entry_slot = {}
            tmp_mapping_slot.append(copy.deepcopy(tmp_Entry_slot))
            tmp_type_mapping_list[key_this] = tmp_mapping_slot
        self.UIData['edit_root_Combobox_dict']['type_mapping_list'] = tmp_type_mapping_list

    def tree_edit_commit(self):
        miss_key_list = None
        if self.action == 'create' or self.action == 'update':
            if self.action == 'create':
                tmp_action = 'create'
            elif self.action == 'update':
                tmp_action = 'update'
            tmp_id = self.UIData['edit_root_Entry_ID_StringVar'].get()
            tmp_password = self.UIData['edit_root_Entry_Password_StringVar'].get()
            tmp_server_auto = self.UIData['edit_root_Combobox_Server_auto_StringVar'].get()
            tmp_server_type = self.UIData['edit_root_Combobox_Server_type_StringVar'].get()
            tmp_host = self.UIData['edit_root_Entry_Server_host_StringVar'].get()
            tmp_port = self.UIData['edit_root_Entry_Server_port_StringVar'].get()
            tmp_access_token = self.UIData['edit_root_Entry_Server_access_token_StringVar'].get()
            tmp_platform_sdk = self.UIData['edit_root_Combobox_sdk_StringVar'].get()
            tmp_platform_platform = self.UIData['edit_root_Combobox_platform_StringVar'].get()
            tmp_platform_model = self.UIData['edit_root_Combobox_model_StringVar'].get()
            tmp_extend = self.UIData['edit_root_Entry_Extend_StringVar'].get()  # noqa: F841
            tmp_extends = [
                self.UIData[edit_root_Entry_Extend_this + '_StringVar'].get()
                for edit_root_Entry_Extend_this in self.UIData['edit_root_Entry_Extend_list']
            ]
            tmp_fields = OlivOS.accountAPI.normalizeAccountFields({
                'id': tmp_id,
                'password': tmp_password,
                'server_auto': tmp_server_auto,
                'server_type': tmp_server_type,
                'host': tmp_host,
                'port': tmp_port,
                'access_token': tmp_access_token,
                'platform_sdk': tmp_platform_sdk,
                'platform_platform': tmp_platform_platform,
                'platform_model': tmp_platform_model,
            })
            tmp_id = tmp_fields['id']
            tmp_password = tmp_fields['password']
            tmp_server_auto = tmp_fields['server_auto']
            tmp_server_type = tmp_fields['server_type']
            tmp_host = tmp_fields['host']
            tmp_port = tmp_fields['port']
            tmp_access_token = tmp_fields['access_token']
            tmp_platform_sdk = tmp_fields['platform_sdk']
            tmp_platform_platform = tmp_fields['platform_platform']
            tmp_platform_model = tmp_fields['platform_model']
            if not checkByListEmptyOr([
                tmp_id,
                tmp_server_auto,
                tmp_server_type,
                tmp_host,
                tmp_port,
                tmp_access_token,
                tmp_platform_sdk,
                tmp_platform_platform,
                tmp_platform_model
            ]):
                tmp_id_last = str(tmp_id)
                try:
                    tmp_id_last = int(tmp_id)
                except Exception:
                    pass
                try:
                    port = int(tmp_port)
                except ValueError:
                    messagebox.showwarning(
                        t('Warning'), t('Port or Intents must be integers.'),
                        parent=self.UIObject['edit_root'],
                    )
                    return
                tmp_res_bot_info = OlivOS.API.bot_info_T(
                    id=tmp_id_last,
                    password=tmp_password,
                    server_auto=str2bool(tmp_server_auto),
                    server_type=tmp_server_type,
                    host=tmp_host,
                    port=port,
                    access_token=tmp_access_token,
                    platform_sdk=tmp_platform_sdk,
                    platform_platform=tmp_platform_platform,
                    platform_model=tmp_platform_model
                )
                if (
                    tmp_action == 'update'
                    and self.hash_key in self.UIData['Account_data']
                ):
                    tmp_res_bot_info.enable = getattr(
                        self.UIData['Account_data'][self.hash_key],
                        'enable',
                        True
                    )
                type_this = self.get_type_name(
                    tmp_platform_platform,
                    tmp_platform_sdk,
                    tmp_platform_model,
                    tmp_server_auto,
                    tmp_server_type
                )
                if (
                    type_this is not None
                    and type_this in self.UIData['edit_root_Combobox_dict']['type_extends_note_list']
                    and type_this in self.UIData['edit_root_Combobox_dict']['type_extends_name_note_list']
                    and dict is type(self.UIData['edit_root_Combobox_dict']['type_extends_note_list'][type_this])
                    and list is type(self.UIData['edit_root_Combobox_dict']['type_extends_name_note_list'][type_this])
                ):
                    tmp_offset = 0
                    for tmp_Entry_this in (
                        self.UIData['edit_root_Combobox_dict']['type_extends_name_note_list'][type_this]
                    ):
                        if tmp_offset >= len(tmp_extends):
                            break
                        tmp_res_bot_info.extends[
                            self.UIData['edit_root_Combobox_dict']['type_extends_note_list'][type_this][tmp_Entry_this]
                        ] = tmp_extends[tmp_offset]
                        tmp_offset += 1
                if (
                    type_this is not None
                    and type_this in self.UIData['edit_root_Combobox_dict']['type_qsign_array_note_list']
                ):
                    tmp_res_bot_info.extends['qsign-server-protocal'] = (
                        self.UIData['edit_root_Combobox_qsign_protocal_StringVar'].get()
                    )
                    tmp_res_bot_info.extends['qsign-server'] = []
                    for tmp_i in range(self.UIData['edit_root_Entry_qsign_num']):
                        key_pare = [
                            'edit_root_Entry_qsign_addr_%d' % tmp_i,
                            'edit_root_Entry_qsign_key_%d' % tmp_i
                        ]
                        tmp_data = {}
                        tmp_data['addr'] = ''
                        tmp_data['key'] = ''
                        if key_pare[0] + '_StringVar' in self.UIData:
                            tmp_data['addr'] = self.UIData[key_pare[0] + '_StringVar'].get()
                        if key_pare[1] + '_StringVar' in self.UIData:
                            tmp_data['key'] = self.UIData[key_pare[1] + '_StringVar'].get()
                        if (
                            len(tmp_data['addr']) > 0
                            or len(tmp_data['key']) > 0
                        ):
                            tmp_res_bot_info.extends['qsign-server'].append(tmp_data)
                self.UIData['Edit_res'] = [
                    tmp_action,
                    self.hash_key,
                    tmp_res_bot_info
                ]
                if OlivOS.qqGuildv2SDK.is_qqGuildv2_webhook_account(tmp_res_bot_info):
                    OlivOS.qqGuildv2WebhookServerAPI.ensure_qqGuildv2_webhook_ssl_dir(
                        tmp_res_bot_info.id
                    )
            else:
                miss_key_list = []
                tmp_check_list = [
                    ['ID', tmp_id],
                    ['SDK', tmp_platform_sdk],
                    ['PLATFORM', tmp_platform_platform],
                    ['MODEL', tmp_platform_model],
                    ['AUTO', tmp_server_auto],
                    ['TYPE', tmp_server_type],
                    ['HOST', tmp_host],
                    ['PORT', tmp_port],
                    ['TOKEN', tmp_access_token]
                ]
                for tmp_check_list_this in tmp_check_list:
                    if tmp_check_list_this[1] == '':
                        miss_key_list.append(tmp_check_list_this[0])
        elif self.action == 'delete':
            self.UIData['Edit_res'] = [
                'delete',
                self.hash_key,
                None
            ]
        self.edit_commit_callback(self.UIData['Edit_res'])
        if self.action == 'create' or self.action == 'update':
            if miss_key_list is not None:
                if type(miss_key_list) is list:
                    tmp_messagebox_str = t('Incomplete fields found! Complete them before continuing.')
                    messagebox.showwarning(t('Warning'), tmp_messagebox_str)
            else:
                self.UIObject['edit_root'].destroy()

    def start(self):
        if self.action == 'create' or self.action == 'update':
            self.tree_edit_UI()
        elif self.action == 'delete':
            self.tree_edit_commit()

    def tree_edit_UI(self):
        self.UIObject['edit_root'] = tkinter.Toplevel(self.parent)
        self._webhook_id_trace = None
        self.UIObject['edit_root'].title(t('OlivOS Account Editor'))
        self.UIObject['edit_root'].geometry('400x370')
        self.UIObject['edit_root'].resizable(
            width=False,
            height=False
        )
        self.UIObject['edit_root'].configure(bg=self.UIConfig['color_001'])

        self.tree_UI_Button_init(
            name='edit_root_Button_commit',
            text=t('Save'),
            command=self.tree_edit_commit,
            x=310,
            y=40,
            width=70,
            height=54
        )
        self.tree_UI_Button_init(
            name='edit_root_Button_qqguild_qr_bind', text=t('Fill from QR'),
            command=lambda: QrBindDialog(self.UIObject['edit_root'], self._fill_qr_credentials),
            x=310, y=100, width=70, height=24
        )
        self.UIObject['edit_root_qr_hint'] = tkinter.Label(
            self.UIObject['edit_root'], anchor='w', fg=self.UIConfig['color_004'], bg=self.UIConfig['color_001']
        )

        self.tree_edit_UI_Combobox_init(
            obj_root='edit_root',
            obj_name='edit_root_Combobox_Account_type',
            str_name='edit_root_Combobox_Account_type_StringVar',
            x=100,
            y=40,
            width=200,
            height=24,
            action=self.action,
            title=t('Account type')
        )

        self.tree_edit_UI_Entry_update(self.action, 'init')
        self.tree_edit_UI_Combobox_update(self.action, 'init')

        self.UIObject['edit_root'].iconbitmap('./resource/tmp_favoricon.ico')

    def _fill_qr_credentials(self, credentials, app_secret=None):
        items = (
            [{'app_id': credentials, 'app_secret': app_secret}]
            if not isinstance(credentials, list) else credentials
        )
        app_id = items[0]['app_id']
        secret = items[0]['app_secret']
        extra_ids = [str(item['app_id']) for item in items[1:]]
        self.UIData['edit_root_Entry_ID_StringVar'].set(app_id)
        self.UIData['edit_root_Entry_Server_access_token_StringVar'].set(secret)
        server_type = self.UIData['edit_root_Combobox_Server_type_StringVar'].get()
        sdk = self.UIData['edit_root_Combobox_sdk_StringVar'].get()
        platform_name = self.UIData['edit_root_Combobox_platform_StringVar'].get()
        model = self.UIData['edit_root_Combobox_model_StringVar'].get()
        port_text = self.UIData['edit_root_Entry_Server_port_StringVar'].get().strip()
        is_intents = model.endswith('_intents')
        target_id = int(app_id) if str(app_id).isdigit() else str(app_id)
        target_hash = OlivOS.API.bot_info_T(
            id=target_id, platform_sdk=sdk, platform_platform=platform_name, platform_model=model
        ).hash
        has_collision = (
            target_hash in self.UIData['Account_data']
            and (self.action == 'create' or target_hash != self.hash_key)
        )
        if server_type == 'post':
            # Webhook 预设已在 ID 变量上绑定刷新；自定义组合使用同一刷新流程。
            if self._webhook_id_trace is None:
                self.tree_edit_UI_webhook_callback_refresh()
            hint = t('Credentials filled; verify the callback URL and click Save.')
        elif server_type != 'websocket':
            hint = t('Credentials filled; verify the connection type and click Save.')
        elif is_intents and (not port_text or not port_text.isdigit()):
            hint = t('Credentials filled; enter valid Intents and click Save.')
        elif port_text and (not port_text.isdigit() or (not is_intents and int(port_text) > 65535)):
            hint = t('Credentials filled; verify the port and click Save.')
        elif has_collision:
            hint = t('Credentials filled, but account {0} already exists; verify and click Save.', app_id)
        elif extra_ids:
            hint = t(
                'Filled {0}; for the other accounts ({1}), use quick QR creation.',
                app_id,
                t('、').join(extra_ids),
            )
        else:
            self.tree_edit_commit()
            return
        self.UIObject['edit_root_qr_hint'].configure(text=hint)
        self.UIObject['edit_root_qr_hint'].place(x=15, y=8, width=370, height=24)

    def _remove_webhook_trace(self, event):
        if event.widget is self.UIObject['edit_root']:
            self.UIData['edit_root_Entry_ID_StringVar'].trace_remove('write', self._webhook_id_trace)
            self._webhook_id_trace = None

    def buttom_action(self, name, action):
        if name in self.UIObject:
            if action == '<Enter>':
                self.UIObject[name].configure(bg=self.UIConfig['color_006'])
            if action == '<Leave>':
                self.UIObject[name].configure(bg=self.UIConfig['color_003'])

    def tree_UI_Button_init(self, name, text, command, x, y, width, height):
        self.UIObject[name] = tkinter.Button(
            self.UIObject['edit_root'],
            text=text,
            command=command,
            bd=0,
            activebackground=self.UIConfig['color_002'],
            activeforeground=self.UIConfig['color_001'],
            bg=self.UIConfig['color_003'],
            fg=self.UIConfig['color_004'],
            relief='groove'
        )
        self.UIObject[name].bind('<Enter>', lambda x: self.buttom_action(name, '<Enter>'))
        self.UIObject[name].bind('<Leave>', lambda x: self.buttom_action(name, '<Leave>'))
        self.UIObject[name].place(
            x=x,
            y=y,
            width=width,
            height=height
        )

    def tree_edit_UI_Label_init(self, obj_root, obj_name, x, y, width, height, title=''):
        self.UIObject[obj_name] = tkinter.Label(
            self.UIObject[obj_root],
            text=title
        )
        self.UIObject[obj_name].configure(
            bg=self.UIConfig['color_001'],
            fg=self.UIConfig['color_004']
        )
        self.UIObject[obj_name].place(
            x=x,
            y=y,
            width=width,
            height=height
        )

    def tree_edit_UI_Entry_init(self, obj_root, obj_name, str_name, x, y, width, height, action, title='', mode='NONE'):
        self.UIObject[obj_name + '=Label'] = tkinter.Label(
            self.UIObject[obj_root],
            text=title
        )
        self.UIObject[obj_name + '=Label'].configure(
            bg=self.UIConfig['color_001'],
            fg=self.UIConfig['color_004']
        )
        self.UIObject[obj_name + '=Label'].place(
            x=x - 100,
            y=y,
            width=100,
            height=height
        )
        self.UIObject[obj_name] = tkinter.Entry(
            self.UIObject[obj_root],
            textvariable=self.UIData[str_name]
        )
        self.UIObject[obj_name].configure(
            bg=self.UIConfig['color_004'],
            fg=self.UIConfig['color_005'],
            bd=0
        )
        if mode == 'SAFE':
            self.UIObject[obj_name].configure(
                show='●'
            )
        if mode == 'READONLY':
            self.UIObject[obj_name].configure(
                state='readonly'
            )
        self.UIObject[obj_name].place(
            x=x,
            y=y,
            width=width,
            height=height
        )

    def tree_edit_UI_Combobox_init(self, obj_root, obj_name, str_name, x, y, width, height, action, title=''):
        self.UIObject[obj_name + '=Label'] = tkinter.Label(
            self.UIObject[obj_root],
            text=title
        )
        self.UIObject[obj_name + '=Label'].configure(
            bg=self.UIConfig['color_001'],
            fg=self.UIConfig['color_004']
        )
        self.UIObject[obj_name + '=Label'].place(
            x=x - 100,
            y=y,
            width=100,
            height=height
        )
        self.UIObject[obj_name] = ttk.Combobox(
            self.UIObject[obj_root],
            textvariable=self.UIData[str_name]
        )
        self.UIObject[obj_name].place(
            x=x,
            y=y,
            width=width,
            height=height
        )
        self.UIObject[obj_name].configure(state='readonly')
        self.UIObject[obj_name].bind(
            '<<ComboboxSelected>>',
            lambda x: self.tree_edit_UI_Combobox_ComboboxSelected(x, action, obj_name)
        )

    def tree_edit_UI_Combobox_ComboboxSelected(self, event, action, target):
        if target == 'edit_root_Combobox_Account_type':
            self.tree_edit_UI_Combobox_update(action, 'type')
        elif target == 'edit_root_Combobox_platform':
            self.tree_edit_UI_Combobox_update(action, 'platform')
        elif target == 'edit_root_Combobox_sdk':
            self.tree_edit_UI_Combobox_update(action, 'sdk')
        elif target == 'edit_root_Combobox_model':
            self.tree_edit_UI_Combobox_update(action, 'model')
        elif target == 'edit_root_Combobox_qsign_protocal':
            self.tree_edit_UI_Combobox_update(action, 'qsign_protocal')

    def tree_edit_UI_webhook_callback_refresh(self, event=None):
        try:
            tmp_appid = self.UIData['edit_root_Entry_ID_StringVar'].get()
            self.UIData['edit_root_Entry_Webhook_callback_StringVar'].set(
                OlivOS.qqGuildv2WebhookServerAPI.get_qqGuildv2_webhook_listen_url(tmp_appid)
            )
        except Exception:
            pass
        try:
            tmp_certdir = './conf/ssl'
            tmp_conf = OlivOS.qqGuildv2WebhookServerAPI.get_qqGuildv2_webhook_server_conf()
            if tmp_conf.get('certdir', None) not in [None, '']:
                tmp_certdir = str(tmp_conf.get('certdir'))
            tmp_appid = self.UIData['edit_root_Entry_ID_StringVar'].get()
            tmp_show_appid = '{AppID}'
            if tmp_appid is not None and str(tmp_appid).strip() != '':
                tmp_show_appid = str(tmp_appid).strip()
            if 'edit_root_Label_type_note_3' in self.UIObject:
                self.UIObject['edit_root_Label_type_note_3'].configure(
                    text=t('Place the certificate in {0}/{1}/', str(tmp_certdir), tmp_show_appid)
                )
        except Exception:
            pass

    def tree_edit_UI_webhook_copy(self):
        try:
            self.tree_edit_UI_webhook_callback_refresh()
            tmp_url = self.UIData['edit_root_Entry_Webhook_callback_StringVar'].get()
            self.UIObject['edit_root'].clipboard_clear()
            self.UIObject['edit_root'].clipboard_append(tmp_url)
            self.UIObject['edit_root'].update()
        except Exception:
            pass

    def tree_edit_UI_type_clear_note_GEN(self, tmp_type: str):
        def tree_edit_UI_type_clear_note():
            if tmp_type in self.UIData['edit_root_Combobox_dict']['type_clear_note_list']:
                valDict = {
                    'bothash': self.hash_key
                }
                dirPath = self.UIData['edit_root_Combobox_dict']['type_clear_note_list'][tmp_type].format(**valDict)
                removeDir(dirPath)
        return tree_edit_UI_type_clear_note

    def tree_edit_UI_qsign_list_set_GEN(self, tmp_type: str):
        def tree_edit_UI_qsign_list_set():
            if '+' == tmp_type:
                self.UIData['edit_root_Entry_qsign_num'] += 1
            elif '-' == tmp_type:
                self.UIData['edit_root_Entry_qsign_num'] -= 1
            if self.UIData['edit_root_Entry_qsign_num'] <= 0:
                self.UIData['edit_root_Entry_qsign_num'] = 1
            if self.UIData['edit_root_Entry_qsign_num'] > 10:
                self.UIData['edit_root_Entry_qsign_num'] = 10
            self.tree_edit_UI_Combobox_update(self.action, 'qsign_protocal')
        return tree_edit_UI_qsign_list_set

    def tree_edit_UI_Combobox_update(self, action, con_action):
        for item_this in [
            'edit_root_Entry_ID',
            'edit_root_Entry_Password',
            'edit_root_Entry_Server_host',
            'edit_root_Entry_Server_port',
            'edit_root_Entry_Server_access_token',
            'edit_root_Button_qqguild_qr_bind',
            'edit_root_qr_hint',
            'edit_root_Entry_Webhook_callback',
            'edit_root_Button_Webhook_copy',
            'edit_root_Label_type_note_2',
            'edit_root_Label_type_note_3',
            'edit_root_Label_type_note_4',
            'edit_root_Combobox_platform',
            'edit_root_Combobox_sdk',
            'edit_root_Combobox_model',
            'edit_root_Combobox_Server_auto',
            'edit_root_Combobox_Server_type',
            'edit_root_Label_type_note',
            'edit_root_Button_type_clear_note',
            'edit_root_Entry_Extend',
            'edit_root_Entry_Extend2',
            'edit_root_Combobox_qsign_protocal',
            'edit_root_Label_qsign_note',
            'edit_root_Button_qsign_list_set_+',
            'edit_root_Button_qsign_list_set_-'
        ] + self.UIData['edit_root_Entry_qsign_list']:
            try:
                self.UIObject[item_this].place_forget()
            except Exception:
                pass
            try:
                self.UIObject[item_this + '=Label'].place_forget()
            except Exception:
                pass
        if con_action == 'init':
            self.UIObject['edit_root_Combobox_Account_type']['value'] = tuple(
                self.UIData['edit_root_Combobox_dict']['type_display_list']
            )
            if action == 'create':
                self.UIObject['edit_root_Combobox_Account_type'].current(0)
            if action == 'update':
                if self.hash_key in self.UIData['Account_data']:
                    Account_data_this: OlivOS.API.bot_info_T = self.UIData['Account_data'][self.hash_key]
                tmp_list_match_old = self.UIData['edit_root_Combobox_dict']['type_mapping_list']
                tmp_list_match = {}
                tmp_list_data = [
                    Account_data_this.platform['platform'],
                    Account_data_this.platform['sdk'],
                    Account_data_this.platform['model'],
                    Account_data_this.post_info.auto,
                    Account_data_this.post_info.type
                ]
                for index in [0, 1, 2, 3, 4]:
                    tmp_list_match = {}
                    for tmp_list_match_old_this in tmp_list_match_old:
                        if (
                            tmp_list_match_old_this != '自定义'
                            and str(tmp_list_data[index]) == str(tmp_list_match_old[tmp_list_match_old_this][index])
                        ):
                            tmp_list_match[tmp_list_match_old_this] = tmp_list_match_old[tmp_list_match_old_this]
                    tmp_list_match_old = tmp_list_match
                if len(tmp_list_match) > 0:
                    tmp_data_match = None
                    for tmp_list_match_this in tmp_list_match:
                        tmp_data_match = tmp_list_match_this
                        break
                    self.UIObject['edit_root_Combobox_Account_type'].current(
                        self.UIData['edit_root_Combobox_dict']['type_list'].index(tmp_data_match)
                    )
                else:
                    self.UIObject['edit_root_Combobox_Account_type'].current(
                        self.UIData['edit_root_Combobox_dict']['type_list'].index('自定义')
                    )
        tmp_type = self.UIObject['edit_root_Combobox_Account_type'].get()
        tmp_type = self.UIData['edit_root_Combobox_dict']['type_display_to_id'].get(tmp_type, tmp_type)
        if con_action in ['init', 'type', 'platform', 'sdk', 'model', 'qsign_protocal']:
            if tmp_type in self.UIData['edit_root_Combobox_dict']['type_mapping_list']:
                count = 1
                if tmp_type != '自定义':
                    self.UIData['edit_root_Combobox_platform_StringVar'].set(
                        self.UIData['edit_root_Combobox_dict']['type_mapping_list'][tmp_type][0])
                    self.UIData['edit_root_Combobox_sdk_StringVar'].set(
                        self.UIData['edit_root_Combobox_dict']['type_mapping_list'][tmp_type][1])
                    self.UIData['edit_root_Combobox_model_StringVar'].set(
                        self.UIData['edit_root_Combobox_dict']['type_mapping_list'][tmp_type][2])
                    self.UIData['edit_root_Combobox_Server_auto_StringVar'].set(
                        self.UIData['edit_root_Combobox_dict']['type_mapping_list'][tmp_type][3])
                    self.UIData['edit_root_Combobox_Server_type_StringVar'].set(
                        self.UIData['edit_root_Combobox_dict']['type_mapping_list'][tmp_type][4])
                else:
                    for entry_this in [
                        ['PLATFORM', 'edit_root_Combobox_platform'],
                        ['SDK', 'edit_root_Combobox_sdk'],
                        ['MODEL', 'edit_root_Combobox_model'],
                        ['AUTO', 'edit_root_Combobox_Server_auto'],
                        ['TYPE', 'edit_root_Combobox_Server_type']
                    ]:
                        self.tree_edit_UI_Combobox_init(
                            obj_root='edit_root',
                            obj_name=entry_this[1],
                            str_name=entry_this[1] + '_StringVar',
                            x=100,
                            y=40 + count * (24 + 6),
                            width=200,
                            height=24,
                            action=self.action,
                            title=entry_this[0]
                        )
                        count += 1
                for entry_this in self.UIData['edit_root_Combobox_dict']['type_mapping_list'][tmp_type][5]:
                    tmp_mode = 'NONE'
                    if (
                        self.UIData['edit_root_Combobox_dict']['type_mapping_list'][tmp_type][5][entry_this]
                    ) == 'edit_root_Entry_Password':
                        tmp_mode = 'SAFE'
                    self.tree_edit_UI_Entry_init(
                        obj_root='edit_root',
                        obj_name=self.UIData['edit_root_Combobox_dict']['type_mapping_list'][tmp_type][5][entry_this],
                        str_name=self.UIData['edit_root_Combobox_dict']['type_mapping_list'][tmp_type][5][
                            entry_this] + '_StringVar',
                        x=100,
                        y=40 + count * (24 + 6),
                        width=200,
                        height=24,
                        action=self.action,
                        title=entry_this,
                        mode=tmp_mode
                    )
                    self.UIObject['edit_root'].geometry('400x%s' % (count * (24 + 6) + 100 + 10))
                    count += 1
                if tmp_type.startswith('QQ官方/') and tmp_type.endswith('/Webhook'):
                    tmp_webhook_y = 40 + count * (24 + 6)
                    self.tree_edit_UI_webhook_callback_refresh()
                    self.tree_edit_UI_Entry_init(
                        obj_root='edit_root',
                        obj_name='edit_root_Entry_Webhook_callback',
                        str_name='edit_root_Entry_Webhook_callback_StringVar',
                        x=100,
                        y=tmp_webhook_y,
                        width=200,
                        height=24,
                        action=self.action,
                        title=t('Callback'),
                        mode='READONLY'
                    )
                    self.tree_UI_Button_init(
                        name='edit_root_Button_Webhook_copy',
                        text=t('Copy'),
                        command=self.tree_edit_UI_webhook_copy,
                        x=310,
                        y=tmp_webhook_y,
                        width=70,
                        height=24
                    )
                    if 'edit_root_Entry_ID' in self.UIObject:
                        self.UIObject['edit_root_Entry_ID'].bind(
                            '<KeyRelease>',
                            self.tree_edit_UI_webhook_callback_refresh
                        )
                        self.UIObject['edit_root_Entry_ID'].bind(
                            '<FocusOut>',
                            self.tree_edit_UI_webhook_callback_refresh
                        )
                    if self._webhook_id_trace is None:
                        self._webhook_id_trace = self.UIData['edit_root_Entry_ID_StringVar'].trace_add(
                            'write', lambda *_: self.tree_edit_UI_webhook_callback_refresh()
                        )
                        self.UIObject['edit_root'].bind('<Destroy>', self._remove_webhook_trace, add='+')
                    self.UIObject['edit_root'].geometry('400x%s' % (count * (24 + 6) + 100 + 10))
                    count += 1
                if (
                    tmp_type in self.UIData['edit_root_Combobox_dict']['type_extends_note_list']
                    and tmp_type in self.UIData['edit_root_Combobox_dict']['type_extends_name_note_list']
                    and dict is type(self.UIData['edit_root_Combobox_dict']['type_extends_note_list'][tmp_type])
                    and list is type(self.UIData['edit_root_Combobox_dict']['type_extends_name_note_list'][tmp_type])
                ):
                    tmp_offset = 0
                    self.UIData['edit_root_Combobox_dict']['type_extends_note_list'][tmp_type]
                    for Entry_Extend_this in (
                        self.UIData['edit_root_Combobox_dict']['type_extends_name_note_list'][tmp_type]
                    ):
                        if Entry_Extend_this in (
                            self.UIData['edit_root_Combobox_dict']['type_extends_note_list'][tmp_type]
                        ):
                            if tmp_offset >= len(self.UIData['edit_root_Entry_Extend_list']):
                                break
                            self.tree_edit_UI_Entry_init(
                                obj_root='edit_root',
                                obj_name=self.UIData['edit_root_Entry_Extend_list'][tmp_offset],
                                str_name=self.UIData['edit_root_Entry_Extend_list'][tmp_offset] + '_StringVar',
                                x=100,
                                y=40 + count * (24 + 6),
                                width=200,
                                height=24,
                                action=self.action,
                                title=Entry_Extend_this,
                                mode='NONE'
                            )
                            self.UIObject['edit_root'].geometry('400x%s' % (count * (24 + 6) + 100 + 10))
                            count += 1
                            tmp_offset += 1
                if tmp_type in self.UIData['edit_root_Combobox_dict']['type_note_list']:
                    self.tree_edit_UI_Label_init(
                        obj_root='edit_root',
                        obj_name='edit_root_Label_type_note',
                        x=15,
                        y=40 + count * (24 + 6),
                        width=400 - 15 * 2,
                        height=24,
                        title=self.UIData['edit_root_Combobox_dict']['type_note_list'][tmp_type]
                    )
                    self.UIObject['edit_root'].geometry('400x%s' % (count * (24 + 6) + 100 + 10))
                    count += 1
                if tmp_type.startswith('QQ官方/') and tmp_type.endswith('/Webhook'):
                    tmp_certdir = './conf/ssl'
                    try:
                        tmp_certdir = OlivOS.qqGuildv2WebhookServerAPI.get_qqGuildv2_webhook_server_conf().get(
                            'certdir',
                            tmp_certdir
                        )
                    except Exception:
                        pass
                    self.tree_edit_UI_Label_init(
                        obj_root='edit_root',
                        obj_name='edit_root_Label_type_note_2',
                        x=15,
                        y=40 + count * (24 + 6),
                        width=400 - 15 * 2,
                        height=24,
                        title=t('Replace 0.0.0.0 with the public server address')
                    )
                    self.UIObject['edit_root'].geometry('400x%s' % (count * (24 + 6) + 100 + 10))
                    count += 1
                    self.tree_edit_UI_Label_init(
                        obj_root='edit_root',
                        obj_name='edit_root_Label_type_note_3',
                        x=15,
                        y=40 + count * (24 + 6),
                        width=400 - 15 * 2,
                        height=24,
                        title=t('Place the certificate in {0}/{{AppID}}/', str(tmp_certdir))
                    )
                    self.UIObject['edit_root'].geometry('400x%s' % (count * (24 + 6) + 100 + 10))
                    count += 1
                    self.tree_edit_UI_Label_init(
                        obj_root='edit_root',
                        obj_name='edit_root_Label_type_note_4',
                        x=15,
                        y=40 + count * (24 + 6),
                        width=400 - 15 * 2,
                        height=24,
                        title=t('Use a domain name and automatic renewal')
                    )
                    self.UIObject['edit_root'].geometry('400x%s' % (count * (24 + 6) + 100 + 10))
                    count += 1
                    self.tree_edit_UI_webhook_callback_refresh()
                if tmp_type in self.UIData['edit_root_Combobox_dict']['type_clear_note_list']:
                    self.tree_UI_Button_init(
                        name='edit_root_Button_type_clear_note',
                        text=t('Reset data'),
                        command=self.tree_edit_UI_type_clear_note_GEN(tmp_type),
                        x=310,
                        y=40 + 2 * (24 + 6),
                        width=70,
                        height=24
                    )
                    if count < 1:
                        count = 1
                        self.UIObject['edit_root'].geometry('400x%s' % (count * (24 + 6) + 100 + 10))
                        count += 1
                if tmp_type in self.UIData['edit_root_Combobox_dict']['type_qsign_array_note_list']:
                    self.tree_edit_UI_Label_init(
                        obj_root='edit_root',
                        obj_name='edit_root_Label_qsign_note',
                        x=100,
                        y=40 + count * (24 + 6),
                        width=200,
                        height=24,
                        title=t('Qsign server settings')
                    )
                    count += 1
                    self.tree_edit_UI_Combobox_init(
                        obj_root='edit_root',
                        obj_name='edit_root_Combobox_qsign_protocal',
                        str_name='edit_root_Combobox_qsign_protocal_StringVar',
                        x=100,
                        y=40 + count * (24 + 6),
                        width=200,
                        height=24,
                        action=self.action,
                        title=t('Protocol version')
                    )
                    self.UIObject['edit_root_Combobox_qsign_protocal']['value'] = tuple(
                        self.UIData['edit_root_Combobox_qsign_protocal_list']
                    )
                    tmp_qsign_protocal = self.UIData['edit_root_Combobox_qsign_protocal_StringVar'].get()
                    self.UIObject['edit_root_Combobox_qsign_protocal'].current(0)
                    if con_action == 'init':
                        if action == 'update':
                            if self.hash_key in self.UIData['Account_data']:
                                Account_data_this = self.UIData['Account_data'][self.hash_key]
                                if (
                                    'qsign-server-protocal' in Account_data_this.extends
                                    and type(Account_data_this.extends['qsign-server-protocal']) is str
                                    and (
                                        Account_data_this.extends['qsign-server-protocal']
                                        in self.UIData['edit_root_Combobox_qsign_protocal_list']
                                    )
                                ):
                                    self.UIObject['edit_root_Combobox_qsign_protocal'].current(
                                        self.UIData['edit_root_Combobox_qsign_protocal_list'].index(
                                            Account_data_this.extends['qsign-server-protocal']
                                        )
                                    )
                    if con_action == 'qsign_protocal':
                        if action == 'update':
                            if tmp_qsign_protocal in self.UIData['edit_root_Combobox_qsign_protocal_list']:
                                self.UIObject['edit_root_Combobox_qsign_protocal'].current(
                                    self.UIData['edit_root_Combobox_qsign_protocal_list'].index(
                                        tmp_qsign_protocal
                                    )
                                )
                    tmp_qsign_protocal = self.UIData['edit_root_Combobox_qsign_protocal_StringVar'].get()
                    count += 1
                    if tmp_qsign_protocal in self.UIData['edit_root_Combobox_qsign_protocal_list_exemod']:
                        tmp_note_name = 'edit_root_Label_qsign_note_astalqsign_will_set'
                        if tmp_note_name not in self.UIData['edit_root_Entry_qsign_list']:
                            self.UIData['edit_root_Entry_qsign_list'].append(tmp_note_name)
                        self.tree_edit_UI_Label_init(
                            obj_root='edit_root',
                            obj_name=tmp_note_name,
                            x=15,
                            y=40 + count * (24 + 6),
                            width=400 - 15 * 2,
                            height=24,
                            title=t('OlivOS will automatically configure a local AstralQsign service for you')
                        )
                        count += 1
                    else:
                        self.tree_UI_Button_init(
                            name='edit_root_Button_qsign_list_set_+',
                            text=t('Add a row'),
                            command=self.tree_edit_UI_qsign_list_set_GEN('+'),
                            x=310,
                            y=40 + 5 * (24 + 6),
                            width=70,
                            height=24
                        )
                        self.tree_UI_Button_init(
                            name='edit_root_Button_qsign_list_set_-',
                            text=t('Remove a row'),
                            command=self.tree_edit_UI_qsign_list_set_GEN('-'),
                            x=310,
                            y=40 + 6 * (24 + 6),
                            width=70,
                            height=24
                        )
                        array_num = self.UIData['edit_root_Entry_qsign_num']
                        for tmp_i in range(array_num):
                            key_pare = [
                                'edit_root_Entry_qsign_addr_%d' % tmp_i,
                                'edit_root_Entry_qsign_key_%d' % tmp_i
                            ]
                            if key_pare[0] not in self.UIData['edit_root_Entry_qsign_list']:
                                self.UIData['edit_root_Entry_qsign_list'].append(key_pare[0])
                            if key_pare[1] not in self.UIData['edit_root_Entry_qsign_list']:
                                self.UIData['edit_root_Entry_qsign_list'].append(key_pare[1])
                            if key_pare[0] + '_StringVar' not in self.UIData:
                                self.UIData[key_pare[0] + '_StringVar'] = tkinter.StringVar(self.parent)
                            self.tree_edit_UI_Entry_init(
                                obj_root='edit_root',
                                obj_name=key_pare[0],
                                str_name=key_pare[0] + '_StringVar',
                                x=100,
                                y=40 + count * (24 + 6),
                                width=200,
                                height=24,
                                action=self.action,
                                title=t('Address'),
                                mode='NONE'
                            )
                            count += 1
                            if key_pare[1] + '_StringVar' not in self.UIData:
                                self.UIData[key_pare[1] + '_StringVar'] = tkinter.StringVar(self.parent)
                            self.tree_edit_UI_Entry_init(
                                obj_root='edit_root',
                                obj_name=key_pare[1],
                                str_name=key_pare[1] + '_StringVar',
                                x=100,
                                y=40 + count * (24 + 6),
                                width=200,
                                height=24,
                                action=self.action,
                                title='KEY',
                                mode='NONE'
                            )
                            count += 1
                    count -= 1
                    self.UIObject['edit_root'].geometry('400x%s' % (count * (24 + 6) + 100 + 10))
                    count += 1
        if tmp_type == '自定义':
            if action == 'update':
                if self.hash_key in self.UIData['Account_data']:
                    Account_data_this = self.UIData['Account_data'][self.hash_key]
            tmp_list_platform = self.UIData['edit_root_Combobox_dict']['platform_list']
            self.UIObject['edit_root_Combobox_platform']['value'] = tuple(tmp_list_platform)
            if con_action == 'init':
                self.UIObject['edit_root_Combobox_platform'].current(0)
                if action == 'update':
                    account_this_platform = Account_data_this.platform['platform']
                    if account_this_platform in tmp_list_platform:
                        self.UIData['edit_root_Combobox_platform_StringVar'].set(account_this_platform)

            tmp_list_sdk = self.UIData['edit_root_Combobox_dict']['platform_sdk_list'][
                self.UIData['edit_root_Combobox_platform_StringVar'].get()
            ]
            self.UIObject['edit_root_Combobox_sdk']['value'] = tuple(tmp_list_sdk)
            if con_action == 'init':
                self.UIObject['edit_root_Combobox_sdk'].current(0)
                if action == 'update':
                    account_this_sdk = Account_data_this.platform['sdk']
                    if account_this_sdk in tmp_list_sdk:
                        self.UIData['edit_root_Combobox_sdk_StringVar'].set(account_this_sdk)
            elif con_action == 'platform':
                self.UIObject['edit_root_Combobox_sdk'].current(0)

            tmp_list_model = self.UIData['edit_root_Combobox_dict']['platform_sdk_model_list'][
                self.UIData['edit_root_Combobox_platform_StringVar'].get()
            ][
                self.UIData['edit_root_Combobox_sdk_StringVar'].get()
            ]
            self.UIObject['edit_root_Combobox_model']['value'] = tuple(tmp_list_model)
            if con_action == 'init':
                self.UIObject['edit_root_Combobox_model'].current(0)
                if action == 'update':
                    account_this_model = Account_data_this.platform['model']
                    if account_this_model in tmp_list_model:
                        self.UIData['edit_root_Combobox_model_StringVar'].set(account_this_model)
            elif con_action == 'platform':
                self.UIObject['edit_root_Combobox_model'].current(0)
            elif con_action == 'sdk':
                self.UIObject['edit_root_Combobox_model'].current(0)
            tmp_list_server_auto = self.UIData['edit_root_Combobox_Server_auto_list']
            self.UIObject['edit_root_Combobox_Server_auto']['value'] = tuple(tmp_list_server_auto)
            tmp_list_server_type = self.UIData['edit_root_Combobox_Server_type_list']
            self.UIObject['edit_root_Combobox_Server_type']['value'] = tuple(tmp_list_server_type)
            if con_action == 'init':
                self.UIObject['edit_root_Combobox_Server_auto'].current(0)
                self.UIObject['edit_root_Combobox_Server_type'].current(0)
                if action == 'update':
                    account_this_server_auto = str(Account_data_this.post_info.auto)
                    account_this_server_type = Account_data_this.post_info.type
                    if account_this_server_auto in tmp_list_server_auto:
                        self.UIData['edit_root_Combobox_Server_auto_StringVar'].set(account_this_server_auto)
                    if account_this_server_type in tmp_list_server_type:
                        self.UIData['edit_root_Combobox_Server_type_StringVar'].set(account_this_server_type)
        if OlivOS.qqGuildv2QrBindAPI.is_qr_bind_supported(
            self.UIData['edit_root_Combobox_sdk_StringVar'].get(),
            self.UIData['edit_root_Combobox_platform_StringVar'].get()
        ):
            token = self.UIObject['edit_root_Entry_Server_access_token']
            token.configure(show='*')
            self.UIObject['edit_root_Button_qqguild_qr_bind'].place(
                x=310, y=int(token.place_info()['y']), width=70, height=24
            )

    def tree_edit_UI_Entry_update(self, action, con_action):
        if con_action == 'init':
            if action == 'update':
                if self.hash_key in self.UIData['Account_data']:
                    self.UIData['edit_root_Entry_ID_StringVar'].set(str(self.UIData['Account_data'][self.hash_key].id))
                    self.UIData['edit_root_Entry_Password_StringVar'].set(
                        self.UIData['Account_data'][self.hash_key].password)
                    self.UIData['edit_root_Entry_Server_host_StringVar'].set(
                        self.UIData['Account_data'][self.hash_key].post_info.host)
                    self.UIData['edit_root_Entry_Server_port_StringVar'].set(
                        str(self.UIData['Account_data'][self.hash_key].post_info.port))
                    self.UIData['edit_root_Entry_Server_access_token_StringVar'].set(
                        self.UIData['Account_data'][self.hash_key].post_info.access_token)
                    type_this = self.get_type_name(
                        str(self.UIData['Account_data'][self.hash_key].platform['platform']),
                        str(self.UIData['Account_data'][self.hash_key].platform['sdk']),
                        str(self.UIData['Account_data'][self.hash_key].platform['model']),
                        str(self.UIData['Account_data'][self.hash_key].post_info.auto),
                        str(self.UIData['Account_data'][self.hash_key].post_info.type)
                    )
                    if (
                        type_this is not None
                        and type_this in self.UIData['edit_root_Combobox_dict']['type_extends_note_list']
                        and type_this in self.UIData['edit_root_Combobox_dict']['type_extends_name_note_list']
                        and dict is type(self.UIData['edit_root_Combobox_dict']['type_extends_note_list'][type_this])
                        and list is type(
                            self.UIData['edit_root_Combobox_dict']['type_extends_name_note_list'][type_this]
                        )
                    ):
                        tmp_offset = 0
                        for tmp_Entry_this in (
                            self.UIData['edit_root_Combobox_dict']['type_extends_name_note_list'][type_this]
                        ):
                            if tmp_offset >= len(self.UIData['edit_root_Entry_Extend_list']):
                                break
                            if (
                                self.UIData
                                ['edit_root_Combobox_dict']
                                ['type_extends_note_list']
                                [type_this]
                                [tmp_Entry_this]
                                in self.UIData['Account_data'][self.hash_key].extends
                            ):
                                self.UIData[self.UIData['edit_root_Entry_Extend_list'][tmp_offset] + '_StringVar'].set(
                                    self.UIData['Account_data'][self.hash_key].extends[
                                        (
                                            self.UIData
                                            ['edit_root_Combobox_dict']
                                            ['type_extends_note_list']
                                            [type_this]
                                            [tmp_Entry_this]
                                        )
                                    ]
                                )
                            else:
                                self.UIData[
                                    self.UIData['edit_root_Entry_Extend_list'][tmp_offset] + '_StringVar'
                                ].set('')
                            tmp_offset += 1
                    if (
                        type_this is not None
                        and type_this in self.UIData['edit_root_Combobox_dict']['type_qsign_array_note_list']
                    ):
                        if (
                            'qsign-server' in self.UIData['Account_data'][self.hash_key].extends
                            and type(self.UIData['Account_data'][self.hash_key].extends['qsign-server']) is list
                        ):
                            tmp_i = 0
                            for tmp_data_this in self.UIData['Account_data'][self.hash_key].extends['qsign-server']:
                                key_pare = [
                                    'edit_root_Entry_qsign_addr_%d' % tmp_i,
                                    'edit_root_Entry_qsign_key_%d' % tmp_i
                                ]
                                if (
                                    type(tmp_data_this) is dict
                                    and 'addr' in tmp_data_this
                                    and type(tmp_data_this['addr']) is str
                                    and 'key' in tmp_data_this
                                    and type(tmp_data_this['key']) is str
                                ):
                                    self.UIData[key_pare[0] + '_StringVar'] = tkinter.StringVar(self.parent)
                                    self.UIData[key_pare[0] + '_StringVar'].set(tmp_data_this['addr'])
                                    self.UIData[key_pare[1] + '_StringVar'] = tkinter.StringVar(self.parent)
                                    self.UIData[key_pare[1] + '_StringVar'].set(tmp_data_this['key'])
                                    tmp_i += 1
                                else:
                                    break
                            if tmp_i <= 0:
                                tmp_i = 1
                            if tmp_i > 10:
                                tmp_i = 10
                            self.UIData['edit_root_Entry_qsign_num'] = tmp_i

    def get_type_name(
        self,
        platform_platform,
        platform_sdk,
        platform_model,
        server_auto,
        server_type
    ):
        res = None
        list_data_check = [
            platform_platform,
            platform_sdk,
            platform_model,
            server_auto,
            server_type
        ]
        for type_this in self.UIData['edit_root_Combobox_dict']['type_list']:
            flag_hit = True
            for list_data_check_i in range(len(list_data_check)):
                if (
                    list_data_check[list_data_check_i]
                    != self.UIData['edit_root_Combobox_dict']['type_mapping_list'][type_this][list_data_check_i]
                ):
                    flag_hit = False
                    break
            if flag_hit:
                break
        if flag_hit:
            res = type_this
        return OlivOS.accountMetadataAPI.getAccountLabel(res)


def get_tree_force(tree_obj):
    return tree_obj.item(tree_obj.focus())


def str2bool(str):
    return True if str.lower() == 'true' else False


def checkByListEmptyOr(check_list):
    flag_res = False
    for check_list_this in check_list:
        if check_list_this == '':
            flag_res = True
            return flag_res
    return flag_res


def releaseBase64Data(dir_path, file_name, base64_data):
    if not os.path.exists(dir_path):
        os.makedirs(dir_path)
    with open(dir_path + '/' + file_name, 'wb+') as tmp:
        tmp.write(base64.b64decode(base64_data))


def getHash(key):
    hash_tmp = hashlib.new('md5')
    hash_tmp.update(str(key).encode(encoding='UTF-8'))
    return hash_tmp.hexdigest()


def removeDir(dir_path):
    try:
        if os.path.exists(dir_path):
            shutil.rmtree(dir_path)
    except Exception:
        pass
