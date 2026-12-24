# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   olivos_booter.py
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   独立于 OlivOS 包的启动、主动重启及单文件更新事务
'''

import hmac
import json
import math
import os
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager

RESTART_EXIT = 75
UPDATE_EXIT = 76
_CORE = '--olivos-booter-core='
_TEMP = '--olivos-booter-update='
_TAKEOVER = '--olivos-booter-takeover='
_SESSION_ENV = 'OLIVOS_BOOTER_SESSION'
_NONCE_ENV = 'OLIVOS_BOOTER_NONCE'
_SPLASH_ENV = 'OLIVOS_BOOTER_ORIGINAL_SPLASH'
_POLL = 0.05
_PREPARE_TIMEOUT = 120.0
_RELEASE_TIMEOUT = 120.0
_READY_TIMEOUT = 120.0
_STOP_TIMEOUT = 30.0
_CONTEXT = None
_API_LOCK = threading.RLock()


class BooterError(RuntimeError):
    """可向用户显示的事务错误；不包含环境、凭据或完整启动命令。"""


class UpdatePermissionError(BooterError):
    """安装位置不允许当前用户完成替换，旧核心应继续运行。"""


class UpdateCancelled(BooterError):
    """用户主动停止更新或取消 Windows 授权，不进入停机流程。"""


def _packager(compiled=False):
    if compiled or '__compiled__' in globals():
        return 'nuitka'
    return 'pyinstaller' if getattr(sys, 'frozen', False) else None


def is_source():
    return _packager() is None


def release_identity():
    """返回正式发行物内嵌的 tag、SVN 和目标键；未标记构建返回 None。"""
    if _packager() != 'pyinstaller':
        return None
    try:
        from _olivos_release_identity import IDENTITY
    except ModuleNotFoundError:
        return None
    return IDENTITY.copy() if IDENTITY is not None else None


def release_channel():
    """返回打包时确定的 latest、beta 或 ci。"""
    if _packager() != 'pyinstaller':
        return None
    try:
        from _olivos_release_identity import CHANNEL
    except ImportError:
        return None
    return CHANNEL


def _psutil():
    try:
        import psutil
        return psutil
    except ImportError:
        raise BooterError('Process identity verification requires psutil') from None


def _identity(pid=None):
    psutil = _psutil()
    try:
        process = psutil.Process(os.getpid() if pid is None else pid)
        return {'pid': process.pid, 'create_time': process.create_time()}
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        raise BooterError('The launched process exited or its identity could not be verified') from None


def _valid_identity(identity):
    return (isinstance(identity, dict) and type(identity.get('pid')) is int and identity['pid'] > 0
            and type(identity.get('create_time')) in (int, float)
            and math.isfinite(identity['create_time']) and identity['create_time'] > 0)


def _alive(identity):
    if not _valid_identity(identity):
        raise BooterError('Invalid process identity')
    psutil = _psutil()
    try:
        process = psutil.Process(identity['pid'])
        return (abs(process.create_time() - identity['create_time']) < 0.001
                and process.is_running() and process.status() != psutil.STATUS_ZOMBIE)
    except psutil.NoSuchProcess:
        return False
    except psutil.AccessDenied:
        raise BooterError('Cannot verify process identity safely') from None


def _signal_verified(identity, signum):
    if not _valid_identity(identity):
        raise BooterError('Invalid process identity')
    psutil = _psutil()
    try:
        process = psutil.Process(identity['pid'])
        observed = {'pid': process.pid, 'create_time': process.create_time()}
        if not _same_identity(identity, observed):
            return False
        # psutil 在 send_signal 前再次检查 PID 重用；不直接对记录中的任意 PID 调用 kill。
        process.send_signal(signum)
        return True
    except psutil.NoSuchProcess:
        return False
    except psutil.AccessDenied:
        raise BooterError('Cannot send a control signal to the verified core') from None


def _same_identity(first, second):
    return (_valid_identity(first) and _valid_identity(second) and first['pid'] == second['pid']
            and abs(first['create_time'] - second['create_time']) < 0.001)


def _path(path):
    return os.path.normcase(os.path.abspath(os.fspath(path)))


def _no_links(path):
    if os.name == 'nt':
        # CPython 3.7-3.12 的 lstat 慢路径以 share=0 打开文件，也会阻塞并发 replace。
        # GetFileAttributesW 不打开句柄，足以拒绝任意 reparse point（包括 junction）。
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.GetFileAttributesW.argtypes = [wintypes.LPCWSTR]
        kernel.GetFileAttributesW.restype = wintypes.DWORD
        attributes = kernel.GetFileAttributesW(os.fspath(path))
        if attributes == 0xFFFFFFFF:
            code = ctypes.get_last_error()
            if code in (2, 3):
                raise FileNotFoundError(path)
            raise ctypes.WinError(code)
        if attributes & 0x400:
            raise BooterError('Links and reparse points are not allowed in control paths')
        mode = stat.S_IFDIR if attributes & 0x10 else stat.S_IFREG
        return os.stat_result((mode, 0, 0, 0, 0, 0, 0, 0, 0, 0))
    info = os.lstat(path)
    if stat.S_ISLNK(info.st_mode):
        raise BooterError('Links and reparse points are not allowed in control paths')
    return info


def _inside(root, path):
    root, path = _path(root), _path(path)
    try:
        if os.path.commonpath([root, path]) != root or path == root:
            raise BooterError('Path is outside the controlled directory')
    except ValueError:
        raise BooterError('Path is outside the controlled directory') from None
    cursor = path
    while cursor != root:
        try:
            _no_links(cursor)
        except FileNotFoundError:
            pass
        cursor = os.path.dirname(cursor)
    _no_links(root)
    return path


def _windows_security(path, tighten=False):
    """stdlib Win32 DACL：仅当前 token 用户、禁止继承公共 ACL，并验证所有 ACE。"""
    import ctypes
    from ctypes import wintypes

    advapi = ctypes.WinDLL('advapi32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    pointer = ctypes.c_void_p
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.LocalFree.argtypes = [pointer]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, pointer,
                                   wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    advapi.GetSecurityInfo.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, pointer, pointer, pointer, pointer, ctypes.POINTER(pointer)]
    advapi.GetSecurityInfo.restype = wintypes.DWORD
    advapi.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi.GetTokenInformation.argtypes = [
        wintypes.HANDLE, ctypes.c_int, pointer, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    advapi.ConvertSidToStringSidW.argtypes = [pointer, ctypes.POINTER(wintypes.LPWSTR)]
    advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(pointer), pointer]
    advapi.SetFileSecurityW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, pointer]
    advapi.GetSecurityDescriptorOwner.argtypes = [pointer, ctypes.POINTER(pointer), ctypes.POINTER(wintypes.BOOL)]
    advapi.GetSecurityDescriptorDacl.argtypes = [
        pointer, ctypes.POINTER(wintypes.BOOL), ctypes.POINTER(pointer), ctypes.POINTER(wintypes.BOOL)]
    advapi.GetSecurityDescriptorControl.argtypes = [
        pointer, ctypes.POINTER(wintypes.WORD), ctypes.POINTER(wintypes.DWORD)]
    advapi.GetAce.argtypes = [pointer, wintypes.DWORD, ctypes.POINTER(pointer)]
    advapi.EqualSid.argtypes = [pointer, pointer]
    token = wintypes.HANDLE()
    descriptor, security = pointer(), pointer()
    file_handle = None
    sid_text = wintypes.LPWSTR()

    def read_owner():
        result = advapi.GetSecurityInfo(file_handle, 1, 1 | 4, None, None, None, None, ctypes.byref(security))
        if result:
            raise BooterError('GetSecurityInfo failed (WinError %d)' % result)
        owner = pointer()
        if not advapi.GetSecurityDescriptorOwner(security, ctypes.byref(owner), ctypes.byref(wintypes.BOOL())):
            raise OSError()
        return advapi.EqualSid(owner, sid)

    try:
        if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 8, ctypes.byref(token)):
            raise OSError()
        size = wintypes.DWORD()
        advapi.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))
        user = ctypes.create_string_buffer(size.value)
        if not advapi.GetTokenInformation(token, 1, user, size, ctypes.byref(size)):
            raise OSError()
        sid = pointer.from_buffer(user).value
        # 共享删除，避免阻塞并发 JSON replace；设置后用同一句柄复核所有者和 DACL。
        file_handle = kernel.CreateFileW(path, 0x00020000, 7, None, 3, 0x02200000, None)
        if file_handle == pointer(-1).value:
            file_handle = None
            raise BooterError('Cannot read Windows file security (WinError %d)' % ctypes.get_last_error())
        owned = read_owner()
        if tighten:
            kernel.LocalFree(security)
            security = pointer()
            if not advapi.ConvertSidToStringSidW(sid, ctypes.byref(sid_text)):
                raise OSError()
            # Modify 目录中新文件通常已属于当前用户，但没有 WRITE_OWNER。
            # 只有提权创建等导致默认所有者不同的情况才同时更正所有者。
            flags = 4 | 0x80000000
            sddl = 'D:P(A;OICI;FA;;;%s)' % sid_text.value
            if not owned:
                flags |= 1
                sddl = 'O:%s%s' % (sid_text.value, sddl)
            if not advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1,
                                                                               ctypes.byref(descriptor), None):
                raise OSError()
            if not advapi.SetFileSecurityW(path, flags, descriptor):
                raise BooterError('SetFileSecurityW failed (WinError %d)' % ctypes.get_last_error())
            owned = read_owner()
        if not owned:
            raise BooterError('Control path is not owned by the current user')
        data = security
        dacl = pointer()
        defaulted, present = wintypes.BOOL(), wintypes.BOOL()
        control, revision = wintypes.WORD(), wintypes.DWORD()
        if not advapi.GetSecurityDescriptorControl(data, ctypes.byref(control), ctypes.byref(revision)):
            raise OSError()
        # 子文件可继承已收紧目录；根目录必须是受保护 DACL。
        if tighten and not control.value & 0x1000:
            raise OSError()
        if not advapi.GetSecurityDescriptorDacl(data, ctypes.byref(present), ctypes.byref(dacl),
                                                ctypes.byref(defaulted)) or not present.value or not dacl.value:
            raise OSError()
        ace_count = ctypes.c_ushort.from_address(dacl.value + 4).value
        if ace_count == 0:
            raise OSError()
        for index in range(ace_count):
            ace = pointer()
            if not advapi.GetAce(dacl, index, ctypes.byref(ace)):
                raise OSError()
            # ACCESS_ALLOWED_ACE: header(4), mask(4), SidStart。
            if ctypes.c_ubyte.from_address(ace.value).value != 0 or not advapi.EqualSid(ace.value + 8, sid):
                raise OSError()
    except OSError:
        raise BooterError('Unable to secure the session for the current user') from None
    finally:
        if descriptor.value:
            kernel.LocalFree(descriptor)
        if security.value:
            kernel.LocalFree(security)
        if file_handle is not None:
            kernel.CloseHandle(file_handle)
        if sid_text:
            kernel.LocalFree(ctypes.cast(sid_text, pointer))
        if token:
            kernel.CloseHandle(token)


def _private(path):
    _no_links(path)
    if os.name == 'nt':
        _windows_security(path, tighten=True)
    else:
        os.chmod(path, 0o700 if os.path.isdir(path) else 0o600)


def _check_private(path):
    info = _no_links(path)
    if os.name == 'nt':
        _windows_security(path)
    elif info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise BooterError('Control path is not private to the current user')


def _session_path(root):
    root = _path(root)
    if not os.path.basename(root).startswith('olivos-booter-'):
        raise BooterError('Invalid booter session directory')
    _no_links(root)
    # Windows TEMP 常含 ADMINI~1 这类 8.3 别名；规范化别名不是允许符号链接。
    root = _path(os.path.realpath(root))
    if os.path.dirname(root) != _path(os.path.realpath(tempfile.gettempdir())):
        raise BooterError('Invalid booter session directory')
    _check_private(root)
    return root


@contextmanager
def _record_lock(root):
    if os.name != 'nt':
        yield
        return
    # Windows MoveFileEx 不能可靠替换仍被读取的文件；私有会话中的短时文件锁
    # 保证所有读者关闭句柄后再原子 replace，不做盲目重试，也不覆盖父子各自的记录。
    import msvcrt
    _check_private(root)
    path = _inside(root, os.path.join(root, 'io.lock'))
    try:
        stream = open(path, 'x+b')
        created = True
    except FileExistsError:
        stream = open(path, 'a+b')
        created = False
    with stream:
        if created:
            _private(path)
        _check_private(path)
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
        except OSError:
            raise BooterError('Session record operation is busy or unavailable') from None
        try:
            yield
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def _write(root, name, nonce, values):
    with _record_lock(root):
        return _write_record(root, name, nonce, values)


def _write_record(root, name, nonce, values):
    path = _inside(root, os.path.join(root, name))
    parent = os.path.dirname(path)
    _check_private(root)
    _check_private(parent)
    data = dict(values, nonce=nonce)
    fd, temporary = tempfile.mkstemp(prefix='.record-', dir=parent)
    try:
        _private(temporary)
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            fd = None
            json.dump(data, stream, ensure_ascii=True, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if fd is not None:
            os.close(fd)
        if os.path.exists(temporary):
            os.unlink(temporary)


def _open_record(path):
    if os.name != 'nt':
        return open(path, 'r', encoding='utf-8')
    # Python 的默认 Windows 文件共享模式不允许 delete，会让并发原子 replace 偶发失败。
    import ctypes
    import msvcrt
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                   wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateFileW(path, 0x80000000, 7, None, 3, 0x00200000, None)
    if handle == ctypes.c_void_p(-1).value:
        code = ctypes.get_last_error()
        if code in (2, 3):
            raise FileNotFoundError(path)
        raise BooterError('Unable to read the session record safely')
    try:
        descriptor = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except Exception:
        kernel.CloseHandle(handle)
        raise
    return os.fdopen(descriptor, 'r', encoding='utf-8')


def _read(root, name, nonce, optional=False):
    with _record_lock(root):
        return _read_record(root, name, nonce, optional)


def _read_record(root, name, nonce, optional=False):
    path = _inside(root, os.path.join(root, name))
    try:
        _check_private(path)
        with _open_record(path) as stream:
            data = json.load(stream)
        if not isinstance(data, dict) or not isinstance(data.get('nonce'), str):
            raise BooterError('Invalid session record')
        if not hmac.compare_digest(data['nonce'], nonce):
            raise BooterError('Session nonce does not match')
        return data
    except FileNotFoundError:
        if optional:
            return None
        raise BooterError('Session record is missing') from None
    except (ValueError, UnicodeError):
        raise BooterError('Session record is unreadable') from None


def _belongs_to_launch(identity, launcher):
    if not _alive(identity) or not _alive(launcher):
        return False
    psutil = _psutil()
    try:
        current = psutil.Process(identity['pid'])
        return any(_same_identity(launcher, {'pid': process.pid, 'create_time': process.create_time()})
                   for process in [current] + current.parents())
    except psutil.NoSuchProcess:
        return False
    except psutil.AccessDenied:
        raise BooterError('Cannot verify launch ancestry safely') from None


def _ancestor_of_current(identity):
    return _belongs_to_launch(_identity(), identity)


def _executable_path(executable):
    # 进程 API 返回长路径；调用者可能通过 Windows 8.3 别名启动发行物。
    return _path(os.path.realpath(executable))


def _outer_processes(executable):
    result = []
    for process in _psutil().Process().parents():
        try:
            if _executable_path(process.exe()) != _executable_path(executable):
                break
            result.append({'pid': process.pid, 'create_time': process.create_time()})
        except _psutil().NoSuchProcess:
            break
        except _psutil().AccessDenied:
            raise BooterError('Cannot verify the outer bootloader') from None
    return result


def _container():
    if os.path.exists('/.dockerenv') or os.path.exists('/run/.containerenv'):
        return True
    if sys.platform.startswith('linux'):
        try:
            with open('/proc/1/cgroup', 'r', encoding='utf-8') as stream:
                return any(word in stream.read() for word in ('docker', 'kubepods', 'containerd', 'podman'))
        except OSError:
            pass
    return False


def _entry(entry, compiled):
    if entry is not None:
        command = list(entry)
        if not command or not all(isinstance(item, str) for item in command) or not os.path.isabs(command[0]):
            raise BooterError('entry must be an explicit argv list with an absolute executable')
        return command
    if compiled or getattr(sys, 'frozen', False):
        # Nuitka onefile 的 sys.argv[0] 是发行物；sys.executable 可能指向解包内部程序。
        executable = sys.argv[0] if compiled else sys.executable
        executable = os.path.abspath(executable)
        if not os.path.isfile(executable):
            raise BooterError('Cannot locate the original distribution executable; supply entry explicitly')
        return [executable]
    # CPython 3.10+ 可直接恢复解释器参数；3.7-3.9 用 stdlib 的相同 flags helper。
    original = getattr(sys, 'orig_argv', None)
    if original:
        prefix = []
        index = 1
        while index < len(original):
            item = original[index]
            if item == '-m':
                return [sys.executable] + prefix + original[index:index + 2]
            if item == '-c':
                raise BooterError('Source -c launches require an explicit entry')
            if not item.startswith('-') or item == '-':
                return [sys.executable] + prefix + [os.path.abspath(item)]
            prefix.append(item)
            if item in ('-W', '-X', '--check-hash-based-pycs') and index + 1 < len(original):
                index += 1
                prefix.append(original[index])
            index += 1
    return [sys.executable] + subprocess._args_from_interpreter_flags() + [os.path.abspath(sys.argv[0])]


def _launch_env(env, temporary=False, independent=False, packager=None):
    result = dict(env)
    packager = _packager() if packager is None else packager
    if packager in ('pyinstaller', 'nuitka'):
        # 公共 PyInstaller 6 开关；5.x bootloader 在运行 Python 前已自行清除 _MEIPASS2。
        # 不读写任何私有 _PYI_*：pyinstaller.org/en/stable/advanced-topics.html
        if independent:
            result['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
        if temporary:
            result.setdefault(_SPLASH_ENV, json.dumps(result.get('PYINSTALLER_SUPPRESS_SPLASH_SCREEN')))
            result['PYINSTALLER_SUPPRESS_SPLASH_SCREEN'] = '1'
        elif _SPLASH_ENV in result:
            original = json.loads(result.pop(_SPLASH_ENV))
            if original is None:
                result.pop('PYINSTALLER_SUPPRESS_SPLASH_SCREEN', None)
            else:
                result['PYINSTALLER_SUPPRESS_SPLASH_SCREEN'] = original
        if packager == 'pyinstaller' and independent and os.name != 'nt':
            for name in ('LD_LIBRARY_PATH', 'LIBPATH'):
                if name + '_ORIG' in result:
                    result[name] = result[name + '_ORIG']
                else:
                    result.pop(name, None)
    if packager == 'nuitka' or independent:
        # 2.8.10 OnefileBootstrap.c 的 DLL mode 按此值识别复用旧 parent；独立实例必须清除。
        for name in ('NUITKA_ONEFILE_PARENT', 'NUITKA_ONEFILE_START', 'NUITKA_ONEFILE_DIRECTORY',
                     'NUITKA_ORIGINAL_ARGV0'):
            result.pop(name, None)
    return result


def _has_windows_console():
    import ctypes
    return bool(ctypes.windll.kernel32.GetConsoleCP())


def _popen(command, cwd, env, temporary=False, detach_stdio=False):
    options = {'cwd': cwd, 'env': env, 'shell': False}
    if os.name == 'nt':
        options['creationflags'] = subprocess.CREATE_NEW_PROCESS_GROUP
        # 临时更新器还要拉起新宿主。已有控制台时直接继承，否则新 CLI 也会变成无窗口进程。
        if sys.stdout is None or (temporary and not _has_windows_console()):
            options['creationflags'] |= subprocess.CREATE_NO_WINDOW
    else:
        options['start_new_session'] = True
        if detach_stdio:
            # POSIX 更新交接链路的新会话进程不再归旧终端管理，脱离旧 pty 避免其关闭后触发 EIO。
            # 有意取舍：重定向到 DEVNULL 会丢弃外部 stdout/stderr 重定向（如文件或 journal），
            # 换取不再依赖可能消失的终端；OlivOS 自身写入 logfile 的日志不受影响。
            options['stdin'] = subprocess.DEVNULL
            options['stdout'] = subprocess.DEVNULL
            options['stderr'] = subprocess.DEVNULL
    return subprocess.Popen(command, **options)


def _args(argv, restart=False):
    result = [item for item in argv if item != '--booter' and not item.startswith((_CORE, _TEMP, _TAKEOVER))]
    if restart and '--noblock' not in result:
        result.append('--noblock')
    return result


def _join_core(generation):
    global _CONTEXT
    root = _session_path(os.environ.get(_SESSION_ENV, ''))
    nonce = os.environ.get(_NONCE_ENV, '')
    manifest = _read(root, 'session.json', nonce)
    if not _alive(manifest.get('parent')):
        raise BooterError('The booter session has no live parent')
    deadline = time.monotonic() + _PREPARE_TIMEOUT
    while True:
        launch = _read(root, 'core-launch.json', nonce, optional=True)
        if launch and launch.get('generation') == generation:
            break
        if time.monotonic() >= deadline:
            raise BooterError('The core launch was not authorized by its booter')
        time.sleep(_POLL)
    if not _ancestor_of_current(launch.get('launcher')) or not _ancestor_of_current(manifest['parent']):
        raise BooterError('The core does not belong to this booter launch')
    current = _identity()
    status = _read(root, 'core-status.json', nonce, optional=True)
    if status and status.get('generation') == generation and not _same_identity(status.get('process'), current):
        raise BooterError('This core launch has already been claimed')
    _CONTEXT = {'root': root, 'nonce': nonce, 'generation': generation, 'process': current,
                'manifest': manifest, 'pending': None}
    _write(root, 'core-status.json', nonce, {'generation': generation, 'process': current, 'ready': False})


def _core_context(required=False):
    context = _CONTEXT
    if context is None or not _same_identity(context['process'], _identity()):
        if required:
            raise BooterError('This process is not a managed core')
        return None
    try:
        root, nonce = _session_path(context['root']), context['nonce']
        manifest = _read(root, 'session.json', nonce)
        launch = _read(root, 'core-launch.json', nonce)
        status = _read(root, 'core-status.json', nonce)
        if (not _alive(manifest['parent']) or launch.get('generation') != context['generation']
                or status.get('generation') != context['generation']
                or not _same_identity(status.get('process'), context['process'])
                or not _ancestor_of_current(launch['launcher'])):
            raise BooterError('The core session is no longer valid')
        context['ready'] = bool(status.get('ready'))
        return context
    except (BooterError, OSError, KeyError):
        if required:
            raise BooterError('The core session is no longer valid') from None
        return None


def runtime_info():
    """公开能力；仅当前 core 的已验证 session 可获得管理能力，不返回 nonce/控制路径。"""
    context = _core_context()
    info = {'managed': bool(context), 'ready': bool(context and context.get('ready')),
            'restart_supported': bool(context),
            'update_supported': bool(context and context['manifest']['update_supported']),
            'instance_id': context['manifest']['id'] if context else None,
            'recovery_timeout': _READY_TIMEOUT}
    if context and 'update_request_id' in context['manifest']:
        info['update_request_id'] = context['manifest']['update_request_id']
    return info


def update_recovery_timeout():
    # 旧程序退场、接管回执、临时更新器退场，再等新核心就绪。
    return 2 * (_RELEASE_TIMEOUT + _READY_TIMEOUT)


def mark_ready():
    """核心完成初始化后调用；未受管理时返回 False。"""
    context = _core_context()
    if not context:
        return False
    with _API_LOCK:
        status = _read(context['root'], 'core-status.json', context['nonce'])
        status['ready'] = True
        _write(context['root'], 'core-status.json', context['nonce'], status)
    return True


def stop_requested():
    """Windows GUI 无安全的 SIGTERM；核心控制循环需轮询此函数并执行正常停止清理。"""
    context = _core_context()
    if not context:
        return False
    record = _read(context['root'], 'core-control.json', context['nonce'], optional=True)
    return bool(record and record.get('generation') == context['generation'] and record.get('action') == 'stop')


def _windows_update_access(path, access):
    """用当前进程的实际权限打开现有对象；不创建、删除或独占正在运行的 EXE。"""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                   wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    # 共享读、写、删除；OPEN_EXISTING，允许目录句柄且不跟随重解析点。
    handle = kernel.CreateFileW(path, access, 7, None, 3, 0x02200000, None)
    if handle == ctypes.c_void_p(-1).value:
        code = ctypes.get_last_error()
        if code == 5:  # ERROR_ACCESS_DENIED
            return False
        raise ctypes.WinError(code)
    kernel.CloseHandle(handle)
    return True


def _check_install_access(target):
    parent = os.path.dirname(target)
    _no_links(target)
    _no_links(parent)
    if not os.access(target, os.W_OK) or not os.access(parent, os.W_OK):
        raise BooterError('The installed executable directory is not writable')
    if os.name != 'nt':
        return
    # Windows 的 os.access 只检查只读属性。替换还需创建文件，并能删除旧目录项。
    if not _windows_update_access(parent, 0x0002):  # FILE_ADD_FILE
        raise UpdatePermissionError('Cannot create files in the installation directory')
    delete_child = _windows_update_access(parent, 0x0040)  # FILE_DELETE_CHILD
    for path in (target, target + '.bak'):
        if path != target:
            try:
                backup = _no_links(path)
            except FileNotFoundError:
                continue
            if not stat.S_ISREG(backup.st_mode):
                raise BooterError('The sole backup is not a regular file')
            if not os.access(path, os.W_OK):
                raise BooterError('The backup is read-only')
        if not delete_child and not _windows_update_access(path, 0x00010000):  # DELETE
            raise UpdatePermissionError('Cannot replace the installed executable or its backup')


def _can_request_elevation():
    if os.name != 'nt' or not release_identity():
        return False
    import ctypes
    return not ctypes.windll.shell32.IsUserAnAdmin()


def _requires_elevation(target):
    try:
        _check_install_access(target)
    except UpdatePermissionError:
        if not _can_request_elevation():
            raise
        return True
    return False


def _updater_path(host):
    # Windows 的预检和安装始终由当前版本执行。候选只在替换后接管实例。
    if os.name == 'nt':
        return os.path.join(os.path.dirname(host['candidate']), 'OlivOS.Coordinator.exe')
    return host['candidate']


def _stage_coordinator(host):
    import ctypes
    from ctypes import wintypes

    directory = host['stage']
    if _path(host['candidate']) != _path(os.path.join(directory, 'OlivOS.exe')):
        raise BooterError('Invalid Windows update staging path')
    # 协调器代替候选运行时，仍须在停机前拒绝无法识别的 Windows 程序。
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.GetBinaryTypeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    binary_type = wintypes.DWORD()
    if not kernel.GetBinaryTypeW(host['candidate'], ctypes.byref(binary_type)) or binary_type.value not in (0, 6):
        raise BooterError('Invalid Windows update executable')
    coordinator = _updater_path(host)
    with open(host['target'], 'rb') as incoming, open(coordinator, 'xb') as outgoing:
        shutil.copyfileobj(incoming, outgoing, 1024 * 1024)
    if not host.get('elevate'):
        return

    # 只有提权助手需要管理员读取三个程序文件；普通协调器沿用私有暂存目录的权限。
    import win32security as security
    import pywintypes
    helper = os.path.join(directory, 'OlivOS.Update.exe')
    bundled = os.path.join(sys._MEIPASS, 'OlivOS.Update.exe')
    with open(bundled, 'rb') as incoming, open(helper, 'xb') as outgoing:
        shutil.copyfileobj(incoming, outgoing, 1024 * 1024)
    try:
        admins = security.CreateWellKnownSid(security.WinBuiltinAdministratorsSid)
        for path in (helper, coordinator, host['candidate']):
            descriptor = security.GetFileSecurity(path, security.DACL_SECURITY_INFORMATION)
            acl = descriptor.GetSecurityDescriptorDacl()
            acl.AddAccessAllowedAce(security.ACL_REVISION, 0x1200a9, admins)  # FILE_GENERIC_READ | EXECUTE
            descriptor.SetSecurityDescriptorDacl(True, acl, False)
            security.SetFileSecurity(path, security.DACL_SECURITY_INFORMATION, descriptor)
    except pywintypes.error as error:
        raise UpdatePermissionError('Cannot prepare the Windows installer') from error


def _request_consent(helper, parameters):
    import pywintypes
    import win32api
    from win32com.shell import shell, shellcon
    try:
        result = shell.ShellExecuteEx(lpVerb='runas', lpFile=helper, lpParameters=parameters,
                                      lpDirectory=win32api.GetSystemDirectory(),
                                      fMask=shellcon.SEE_MASK_NOCLOSEPROCESS | shellcon.SEE_MASK_FLAG_NO_UI,
                                      nShow=1)
        return result['hProcess']
    except (pywintypes.error, pywintypes.com_error) as error:
        if error.args[0] & 0xffff == 1223:  # ERROR_CANCELLED 或对应的 HRESULT
            raise UpdateCancelled('Windows update authorization was cancelled') from None
        raise UpdatePermissionError('Could not request Windows update authorization') from error


class _WindowsInstaller:
    """原用户的协调器保留会话；UAC 助手只等待一次提交，不启动新核心。"""

    def __init__(self, host):
        import pywintypes
        import win32api
        import win32con
        import win32event
        import win32security as security
        prefix = 'Local\\OlivOS.Update.' + host['transaction_id']
        try:
            attributes = pywintypes.SECURITY_ATTRIBUTES()
            token = security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
            user = security.GetTokenInformation(token, security.TokenUser)[0]
            sid = security.ConvertSidToStringSid(user)
            attributes.SECURITY_DESCRIPTOR = security.ConvertStringSecurityDescriptorToSecurityDescriptor(
                'D:P(A;;GA;;;%s)(A;;GA;;;BA)' % sid, security.SDDL_REVISION_1)
            ready = win32event.CreateEvent(attributes, True, False, prefix + '.ready')
            if win32api.GetLastError() == 183:
                raise BooterError('Windows update event already exists')
            self.commit = win32event.CreateEvent(attributes, True, False, prefix + '.commit')
            if win32api.GetLastError() == 183:
                raise BooterError('Windows update event already exists')
            helper = os.path.join(host['stage'], 'OlivOS.Update.exe')
            parameters = '%s %d %d' % (host['transaction_id'], host['old_parent']['pid'], os.getpid())
            self.process = _request_consent(helper, parameters)
            if win32event.WaitForMultipleObjects([self.process, ready], False, int(_PREPARE_TIMEOUT * 1000)) != 1:
                raise UpdatePermissionError('The Windows installer could not prepare the replacement')
        except pywintypes.error as error:
            raise UpdatePermissionError('Windows update authorization failed') from error

    def check(self):
        import win32event
        if win32event.WaitForSingleObject(self.process, 0) != win32event.WAIT_TIMEOUT:
            raise UpdatePermissionError('The Windows installer exited before handoff')

    def install(self):
        import win32event
        import win32process
        win32event.SetEvent(self.commit)
        if (win32event.WaitForSingleObject(self.process, int(_RELEASE_TIMEOUT * 1000)) != win32event.WAIT_OBJECT_0
                or win32process.GetExitCodeProcess(self.process) != 0):
            raise BooterError('Windows could not replace OlivOS; check file permissions and locks')


def new_update_directory():
    """返回本 session 的专属下载目录；候选必须放在此目录中，不接受共享 tmp/resource。"""
    context = _core_context(required=True)
    if not context['manifest']['update_supported']:
        raise BooterError('Self-update is not supported by this distribution or container')
    _requires_elevation(context['manifest']['target'])
    directory = tempfile.mkdtemp(prefix='stage-', dir=context['root'])
    _private(directory)
    _write(context['root'], os.path.join(os.path.basename(directory), 'stage.json'), context['nonce'],
           {'owner': context['process'], 'session_id': context['manifest']['id']})
    return directory


def _stage(root, candidate, nonce, owner):
    candidate = _inside(root, candidate)
    relative = os.path.relpath(candidate, root)
    stage = relative.split(os.sep)[0]
    if not stage.startswith('stage-') or os.sep not in relative:
        raise BooterError('Candidate is not in a registered update directory')
    directory = _inside(root, os.path.join(root, stage))
    _check_private(directory)
    marker = _read(root, os.path.join(stage, 'stage.json'), nonce)
    if not _same_identity(marker.get('owner'), owner):
        raise BooterError('Update directory belongs to a different core')
    return directory


def _check_candidate(root, nonce, manifest, request):
    if not manifest['update_supported']:
        raise BooterError('Self-update is not supported by this distribution or container')
    candidate = _inside(root, request['candidate'])
    directory = _stage(root, candidate, nonce, request['core'])
    if _path(candidate) == _path(manifest['target']) or not stat.S_ISREG(_no_links(candidate).st_mode):
        raise BooterError('The candidate must be a separate regular file')
    target = manifest['target']
    if not request.get('elevate'):
        _check_install_access(target)
    if os.path.lexists(target + '.olivos-update-lock'):
        raise BooterError('An update lock already exists; check the previous update before retrying')
    return directory


def prepare_update(candidate, request_id=None, on_elevation=None, cancelled=None):
    """预检及临时 updater 就绪后返回事务；预检失败时旧核心继续运行。"""
    context = _core_context(required=True)
    root, nonce = context['root'], context['nonce']
    with _API_LOCK:
        if context['pending']:
            raise BooterError('An update transaction is already pending')
        directory = _stage(root, candidate, nonce, context['process'])
        marker_name = os.path.join(os.path.basename(directory), 'stage.json')
        marker = _read(root, marker_name, nonce)
        if marker.get('transaction_id') is not None:
            raise BooterError('Update directory has already been assigned to a transaction')
        transaction = secrets.token_hex(16)
        request = {'action': 'prepare', 'transaction_id': transaction, 'generation': context['generation'],
                   'candidate': os.path.abspath(os.fspath(candidate)), 'core': context['process'],
                   'request_id': request_id}
        try:
            status = _read(root, 'core-status.json', nonce)
            if not status.get('ready'):
                raise BooterError('The core must report ready before preparing an update')
            if cancelled is not None and cancelled.is_set():
                raise UpdateCancelled('Update stopped before preflight')
            target = context['manifest']['target']
            if _requires_elevation(target):
                request['elevate'] = True
                if on_elevation:
                    on_elevation()
            _check_candidate(root, nonce, context['manifest'], request)
            _write(root, marker_name, nonce, dict(marker, transaction_id=transaction))
            _write(root, 'core-request.json', nonce, request)
        except (BooterError, OSError):
            _discard_preflight(root, nonce, directory)
            raise
        context['pending'] = transaction
    deadline = time.monotonic() + _PREPARE_TIMEOUT
    while time.monotonic() < deadline:
        _core_context(required=True)
        with _API_LOCK:
            if context['pending'] != transaction:
                raise BooterError('Update preparation was cancelled')
            if cancelled is not None and cancelled.is_set():
                # 只撤销当前事务；宿主负责让已启动的安装助手退出并回收暂存文件。
                cancel_update()
                raise UpdateCancelled('Update stopped during preflight')
        response = _read(root, 'core-response.json', nonce, optional=True)
        if response and response.get('transaction_id') == transaction:
            if response.get('state') == 'ready' and context['pending'] == transaction:
                return {'transaction_id': transaction, 'ready': True}
            with _API_LOCK:
                if context['pending'] == transaction:
                    context['pending'] = None
            if response.get('reason') == 'uac_cancelled':
                raise UpdateCancelled(response['error'])
            if response.get('reason') == 'permission_denied':
                raise UpdatePermissionError(response['error'])
            raise BooterError(response.get('error', 'Update preparation was cancelled'))
        time.sleep(_POLL)
    with _API_LOCK:
        if context['pending'] == transaction:
            cancel_update()
    raise BooterError('Timed out waiting for candidate preflight; the core remains running')


def update_ready():
    context = _core_context()
    if not context or not context['pending']:
        return False
    root, nonce, transaction = context['root'], context['nonce'], context['pending']
    try:
        response = _read(root, 'core-response.json', nonce, optional=True)
        status = _tx_read(root, nonce, transaction, 'temp-status.json', optional=True)
        launch = _tx_read(root, nonce, transaction, 'temp-launch.json', optional=True)
        return bool(response and response.get('transaction_id') == transaction and response.get('state') == 'ready'
                    and status and status.get('state') == 'ready' and launch
                    and _belongs_to_launch(status.get('process'), launch.get('launcher')))
    except (BooterError, OSError):
        return False


def cancel_update():
    """取消尚未交接的事务；不会替换文件或结束核心。"""
    context = _core_context()
    if not context:
        return False
    with _API_LOCK:
        transaction = context['pending']
        if not transaction:
            return False
        cancellation = {'action': 'cancel', 'transaction_id': transaction, 'generation': context['generation'],
                        'core': context['process']}
        previous = _read(context['root'], 'core-request.json', context['nonce'], optional=True)
        if previous and previous.get('transaction_id') == transaction and previous.get('candidate'):
            cancellation['candidate'] = previous['candidate']
        _write(context['root'], 'cancel-' + transaction + '.json', context['nonce'], cancellation)
        _write(context['root'], 'core-request.json', context['nonce'], cancellation)
        context['pending'] = None
    return True


def exit_reason(reason):
    """核心完成受控清理后调用；SystemExit 必须由主线程传播，线程清理由核心负责。"""
    if reason in ('stop', 'exit', 0):
        raise SystemExit(0)
    if reason not in ('restart', 'update', RESTART_EXIT, UPDATE_EXIT):
        raise BooterError('Unknown booter exit reason')
    context = _core_context(required=True)
    code = UPDATE_EXIT if reason in ('update', UPDATE_EXIT) else RESTART_EXIT
    with _API_LOCK:
        status = _read(context['root'], 'core-status.json', context['nonce'])
        if code == UPDATE_EXIT:
            transaction = context['pending']
            response = _read(context['root'], 'core-response.json', context['nonce'], optional=True)
            if (not transaction or not response or response.get('transaction_id') != transaction
                    or response.get('state') != 'ready'):
                raise BooterError('No ready update transaction; refusing to exit for update')
            status['transaction_id'] = transaction
        status['exit_reason'] = code
        _write(context['root'], 'core-status.json', context['nonce'], status)
    error = SystemExit(code)
    error.olivos_cli = True
    raise error


def _new_session(entry, argv, compiled, instance_id=None, update_request_id=None):
    root = os.path.realpath(tempfile.mkdtemp(prefix='olivos-booter-'))
    _private(root)
    nonce = secrets.token_hex(32)
    frozen = compiled or getattr(sys, 'frozen', False)
    manifest = {'id': instance_id or secrets.token_hex(16), 'parent': _identity(), 'entry': entry,
                'argv': _args(argv), 'cwd': os.getcwd(), 'target': entry[0], 'packager': _packager(compiled),
                'outer': _outer_processes(entry[0]) if frozen else [],
                'update_supported': bool(frozen and len(entry) == 1 and not _container())}
    if update_request_id is not None:
        manifest['update_request_id'] = update_request_id
    _write(root, 'session.json', nonce, manifest)
    return root, nonce, manifest


def _tx_name(transaction, name):
    if (not isinstance(transaction, str) or len(transaction) != 32
            or any(char not in '0123456789abcdef' for char in transaction)):
        raise BooterError('Invalid update transaction identifier')
    return os.path.join('txn-' + transaction, name)


def _tx_write(root, nonce, transaction, name, values):
    _write(root, _tx_name(transaction, name), nonce, dict(values, transaction_id=transaction))


def _tx_read(root, nonce, transaction, name, optional=False):
    data = _read(root, _tx_name(transaction, name), nonce, optional=optional)
    if data and data.get('transaction_id') != transaction:
        raise BooterError('Update transaction does not match')
    return data


def _report(root, nonce, message):
    # 只输出固定的可读事务错误，不输出异常 traceback/环境/argv。
    try:
        _write(root, 'booter-error.json', nonce, {'error': message, 'time': time.time()})
    except (OSError, BooterError):
        pass
    try:
        directory = os.path.abspath('logfile')
        if not os.path.exists(directory):
            os.mkdir(directory)
        _no_links(directory)
        path = os.path.join(directory, 'booter-error.log')
        if os.path.lexists(path):
            _no_links(path)
        with open(path, 'a', encoding='utf-8') as stream:
            stream.write(time.strftime('%Y-%m-%d %H:%M:%S ') + message + '\n')
    except (OSError, BooterError):
        pass
    try:
        if sys.stderr is not None:
            sys.stderr.write('OlivOS booter: ' + message + '\n')
    except (OSError, ValueError):
        pass


def _discard_preflight(root, nonce, stage, tx_dir=None):
    """只清理已验证、且再无 updater 持有的暂存目录。"""
    try:
        if stage is not None:
            _safe_remove_tree(root, stage)
        if tx_dir is not None:
            _safe_remove_tree(root, tx_dir)
    except (BooterError, OSError):
        _report(root, nonce, 'Aborted candidate could not be removed from private staging')


def _cancel_preflight(root, nonce, pending):
    _tx_write(root, nonce, pending['transaction_id'], 'command.json', {'decision': 'cancel'})
    status = _tx_read(root, nonce, pending['transaction_id'], 'temp-status.json', optional=True)
    identities = [pending['launcher']]
    if status and status.get('process'):
        identities += [status['process']] + status.get('outer', [])
    try:
        pending['process'].wait(timeout=3)
    except subprocess.TimeoutExpired:
        psutil = _psutil()
        try:
            parent = psutil.Process(pending['launcher']['pid'])
            if not _same_identity(pending['launcher'], {'pid': parent.pid, 'create_time': parent.create_time()}):
                raise BooterError('Candidate preflight launcher identity changed')
            descendants = [{'pid': child.pid, 'create_time': child.create_time()}
                           for child in parent.children(recursive=True)]
            identities += descendants
            for identity in descendants + [pending['launcher']]:
                _signal_verified(identity, signal.SIGTERM)
        except psutil.NoSuchProcess:
            pass
        except psutil.AccessDenied:
            raise BooterError('Cannot stop the verified candidate preflight') from None
        try:
            pending['process'].wait(timeout=3)
        except subprocess.TimeoutExpired:
            raise BooterError('Cancelled candidate preflight is still running') from None
    # 正常 onefile bootloader 等待其子进程退出；强制退出时也须核对已知子进程，
    # 不因父进程已退出就删除子进程仍使用的候选。
    status = _tx_read(root, nonce, pending['transaction_id'], 'temp-status.json', optional=True)
    if status and status.get('process'):
        identities += [status['process']] + status.get('outer', [])
    _wait_release(identities, target=pending['candidate'], timeout=3)
    _discard_preflight(root, nonce, pending['stage'], os.path.join(root, 'txn-' + pending['transaction_id']))


def _discard_unstarted_cancellation(root, nonce, cancellation):
    """只有宿主尚未创建事务，才可直接清理未启动的候选。"""
    transaction = cancellation['transaction_id']
    _tx_name(transaction, 'host.json')
    if not cancellation.get('candidate') or os.path.lexists(os.path.join(root, 'txn-' + transaction)):
        return
    try:
        stage = _stage(root, cancellation['candidate'], nonce, cancellation['core'])
        marker = _read(root, os.path.join(os.path.basename(stage), 'stage.json'), nonce)
        if marker.get('transaction_id') == transaction:
            _discard_preflight(root, nonce, stage)
    except (BooterError, OSError):
        # 已清理（或不再能验证）不触碰其他目录。
        return


def _serve_request(root, nonce, manifest, generation, pending, env, stopping=False):
    request = _read(root, 'core-request.json', nonce, optional=True)
    if not request or request.get('generation') != generation:
        return pending
    status = _read(root, 'core-status.json', nonce)
    if not _same_identity(request.get('core'), status.get('process')):
        raise BooterError('Update request has the wrong core identity')
    transaction = request.get('transaction_id')
    _tx_name(transaction, 'host.json')
    if pending and _read(root, 'cancel-' + pending['transaction_id'] + '.json', nonce, optional=True):
        _cancel_preflight(root, nonce, pending)
        pending = None
    cancellation = _read(root, 'cancel-' + transaction + '.json', nonce, optional=True)
    if request.get('action') == 'cancel' or cancellation:
        if pending and pending['transaction_id'] == transaction:
            _cancel_preflight(root, nonce, pending)
            pending = None
        response = _read(root, 'core-response.json', nonce, optional=True)
        if response and response.get('transaction_id') == transaction and response.get('state') == 'cancelled':
            return pending
        _discard_unstarted_cancellation(root, nonce, cancellation or request)
        _write(root, 'core-response.json', nonce, {'transaction_id': transaction, 'state': 'cancelled'})
        return pending
    if request.get('action') != 'prepare' or stopping:
        return pending
    response = _read(root, 'core-response.json', nonce, optional=True)
    if response and response.get('transaction_id') == transaction:
        return pending
    if pending:
        if pending['transaction_id'] == transaction:
            return pending
        _write(root, 'core-response.json', nonce,
               {'transaction_id': transaction, 'state': 'error', 'error': 'Another update is already pending'})
        return pending
    # 重试可能在宿主读到取消请求之前就提交；清理这些从未启动的已取消事务。
    for name in os.listdir(root):
        if name.startswith('cancel-') and name.endswith('.json'):
            cancellation = _read(root, name, nonce, optional=True)
            if cancellation:
                _discard_unstarted_cancellation(root, nonce, cancellation)
    directory = None
    tx_dir = None
    process = None
    launcher = None
    try:
        directory = _stage(root, request['candidate'], nonce, request['core'])
        if not status.get('ready') or not _alive(status['process']):
            raise BooterError('Core is not ready for update')
        _check_candidate(root, nonce, manifest, request)
        transaction_path = os.path.join(root, 'txn-' + transaction)
        os.mkdir(transaction_path, 0o700)
        tx_dir = transaction_path
        _private(tx_dir)
        host = dict(request, stage=directory, target=manifest['target'],
                    old_parent=manifest['parent'], old_outer=manifest['outer'],
                    core_launcher=_read(root, 'core-launch.json', nonce)['launcher'],
                    entry=manifest['entry'], argv=_args(manifest['argv'], restart=True), cwd=manifest['cwd'])
        if os.name == 'nt':
            if host.get('elevate') and not _requires_elevation(host['target']):
                host.pop('elevate')
            _stage_coordinator(host)
        _tx_write(root, nonce, transaction, 'host.json', host)
        updater_env = _launch_env(env, temporary=True, independent=True, packager=manifest['packager'])
        updater = _updater_path(host)
        process = _popen(
            [updater, _TEMP + transaction],
            manifest['cwd'],
            updater_env,
            temporary=True,
            detach_stdio=True,
        )
        launcher = _identity(process.pid)
        _tx_write(root, nonce, transaction, 'temp-launch.json', {'launcher': launcher})
        return {'transaction_id': transaction, 'process': process, 'launcher': launcher, 'ready': False,
                'stage': directory, 'candidate': updater,
                'deadline': time.monotonic() + _PREPARE_TIMEOUT}
    except (BooterError, OSError):
        if process is None:
            _discard_preflight(root, nonce, directory, tx_dir)
        else:
            try:
                if launcher is not None:
                    _cancel_preflight(root, nonce, {'transaction_id': transaction, 'process': process,
                                      'launcher': launcher, 'candidate': updater, 'stage': directory})
                else:
                    # 启动者已退出且无法取得身份时，仅等待已有进程句柄和文件释放，不发信号。
                    process.wait(timeout=3)
                    _wait_release([], target=updater, timeout=3)
                    _discard_preflight(root, nonce, directory, tx_dir)
            except (BooterError, OSError, subprocess.TimeoutExpired):
                _report(root, nonce, 'Candidate launch authorization failed; private staging was retained')
        _write(root, 'core-response.json', nonce,
               {'transaction_id': transaction, 'state': 'error', 'error': 'Candidate preflight could not be started'})
        return None


def _poll_update(root, nonce, pending):
    if not pending:
        return pending
    transaction = pending['transaction_id']
    # 先查询是否已退出，再读取状态，避免漏掉刚写入的预检失败原因。
    exited = pending['process'].poll() is not None
    status = _tx_read(root, nonce, transaction, 'temp-status.json', optional=True)
    if status and status.get('state') == 'ready':
        if not _belongs_to_launch(status.get('process'), pending['launcher']):
            status = {'state': 'error', 'error': 'Candidate preflight process exited'}
        else:
            if not pending['ready']:
                _write(root, 'core-response.json', nonce, {'transaction_id': transaction, 'state': 'ready'})
            pending['ready'] = True
            return pending
    if (status and status.get('state') == 'error') or exited:
        error = status.get('error', 'Candidate preflight process exited') if status else 'Candidate preflight exited'
    elif time.monotonic() >= pending['deadline']:
        error = 'Timed out waiting for candidate preflight'
    else:
        return pending
    response = {'transaction_id': transaction, 'state': 'error', 'error': error,
                'reason': (status or {}).get('reason')}
    try:
        _cancel_preflight(root, nonce, pending)
    finally:
        _write(root, 'core-response.json', nonce, response)
    return None


def _target_occupants(target):
    result = []
    psutil = _psutil()
    for process in psutil.process_iter(['pid', 'exe', 'create_time']):
        try:
            if process.info.get('exe') and _executable_path(process.info['exe']) == _executable_path(target):
                result.append({'pid': process.pid, 'create_time': process.info['create_time']})
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return result


def _wait_release(identities, target=None, timeout=None):
    deadline = time.monotonic() + (_RELEASE_TIMEOUT if timeout is None else timeout)
    while True:
        busy = any(_alive(identity) for identity in identities)
        if target is not None:
            busy = bool(_target_occupants(target)) or busy
        if not busy:
            return
        if time.monotonic() >= deadline:
            raise BooterError('Timed out waiting for core or outer bootloader release; no process was killed')
        time.sleep(_POLL)


def _copy_permissions(source, destination):
    shutil.copystat(source, destination, follow_symlinks=False)
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        advapi = ctypes.WinDLL('advapi32', use_last_error=True)
        advapi.GetFileSecurityW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
        advapi.SetFileSecurityW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p]
        size = wintypes.DWORD()
        advapi.GetFileSecurityW(source, 4, None, 0, ctypes.byref(size))
        data = ctypes.create_string_buffer(size.value)
        if (not advapi.GetFileSecurityW(source, 4, data, size, ctypes.byref(size))
                or not advapi.SetFileSecurityW(destination, 4 | 0x80000000, data)):
            raise BooterError('Cannot preserve installed executable permissions')
    else:
        info = os.stat(source)
        if (os.stat(destination).st_uid, os.stat(destination).st_gid) != (info.st_uid, info.st_gid):
            os.chown(destination, info.st_uid, info.st_gid)


def _copy_exclusive(source, destination):
    created = None
    try:
        with open(source, 'rb') as incoming, open(destination, 'xb') as outgoing:
            info = os.fstat(outgoing.fileno())
            created = (info.st_dev, info.st_ino)
            shutil.copyfileobj(incoming, outgoing, 1024 * 1024)
            outgoing.flush()
            os.fsync(outgoing.fileno())
        _copy_permissions(source, destination)
    except Exception:
        if created is not None and os.path.lexists(destination):
            _no_links(destination)
            info = os.stat(destination, follow_symlinks=False)
            if (info.st_dev, info.st_ino) == created:
                os.unlink(destination)
        raise


def _install(host):
    """只保留一份就绪旧版本的 .bak，替换失败不回退或重试。"""
    target, candidate = host['target'], host['candidate']
    _no_links(target)
    if not stat.S_ISREG(_no_links(candidate).st_mode):
        raise BooterError('The candidate must be a regular file')
    temporary = os.path.join(os.path.dirname(target), '.olivos-candidate-' + host['transaction_id'])
    lock = target + '.olivos-update-lock'
    lock_value = secrets.token_hex(32)
    created_candidate = False
    installed = False
    cleanup_error = None
    with open(lock, 'x', encoding='ascii') as stream:
        stream.write(lock_value)
    try:
        _private(lock)
        _copy_exclusive(candidate, temporary)
        created_candidate = True
        _copy_permissions(target, temporary)
        # copystat 也复制了旧程序的时间戳；新文件保留候选文件的时间，备份沿用旧时间。
        info = os.stat(candidate, follow_symlinks=False)
        os.utime(temporary, ns=(info.st_atime_ns, info.st_mtime_ns))
        backup = target + '.bak'
        if os.path.lexists(backup) and not stat.S_ISREG(_no_links(backup).st_mode):
            raise BooterError('The sole backup is not a regular file')
        backup_candidate = target + '.bak-' + host['transaction_id']
        _copy_exclusive(target, backup_candidate)
        try:
            os.replace(backup_candidate, backup)
        finally:
            if os.path.exists(backup_candidate):
                _no_links(backup_candidate)
                os.unlink(backup_candidate)
        os.replace(temporary, target)
        created_candidate = False
        installed = True
    finally:
        try:
            if created_candidate and os.path.exists(temporary):
                _no_links(temporary)
                os.unlink(temporary)
            _no_links(lock)
            with open(lock, 'r', encoding='ascii') as stream:
                if stream.read() != lock_value:
                    raise BooterError('Update lock ownership changed; refusing to remove it')
            os.unlink(lock)
        except (BooterError, OSError):
            if not installed:
                raise
            cleanup_error = 'Update installed, but lock cleanup failed; check the installation directory'
    return cleanup_error


def _authenticate_transaction(transaction, launch_name, executable):
    root = _session_path(os.environ.get(_SESSION_ENV, ''))
    nonce = os.environ.get(_NONCE_ENV, '')
    host = _tx_read(root, nonce, transaction, 'host.json')
    manifest = _read(root, 'session.json', nonce)
    if not _same_identity(host.get('old_parent'), manifest.get('parent')):
        raise BooterError('Transaction was not created by this session host')
    core_launch = _read(root, 'core-launch.json', nonce)
    core_status = _read(root, 'core-status.json', nonce)
    if (host.get('target') != manifest.get('target') or host.get('entry') != manifest.get('entry')
            or host.get('cwd') != manifest.get('cwd') or host.get('old_outer') != manifest.get('outer')
            or host.get('generation') != core_launch.get('generation')
            or not _same_identity(host.get('core_launcher'), core_launch.get('launcher'))
            or not _same_identity(host.get('core'), core_status.get('process'))):
        raise BooterError('Transaction paths or process identities do not belong to this session')
    _stage(root, host['candidate'], nonce, host['core'])
    if not all(_valid_identity(identity) for identity in host['old_outer']):
        raise BooterError('Invalid outer bootloader identity')
    expected = _updater_path(host) if launch_name == 'temp-launch.json' else host['target']
    if _path(executable) != _path(expected):
        raise BooterError('Transaction executable path does not match')
    deadline = time.monotonic() + _PREPARE_TIMEOUT
    while True:
        launch = _tx_read(root, nonce, transaction, launch_name, optional=True)
        if launch:
            break
        if time.monotonic() >= deadline:
            raise BooterError('Transaction launch authorization timed out')
        time.sleep(_POLL)
    if not _ancestor_of_current(launch.get('launcher')):
        raise BooterError('Transaction process is not the authorized launch')
    return root, nonce, host, launch


def _temporary_update(transaction, executable):
    root, nonce, host, launch = _authenticate_transaction(transaction, 'temp-launch.json', executable)
    ownership = {}
    try:
        ownership = {'process': _identity(), 'outer': _outer_processes(executable)}
        manifest = _read(root, 'session.json', nonce)
        if not _alive(host['old_parent']) or not _alive(host['core']):
            raise BooterError('Old core exited before candidate preflight')
        _check_candidate(root, nonce, manifest, host)
        installer = None
        if host.get('elevate'):
            installer = _WindowsInstaller(host)
        else:
            # 真正尝试同目录创建，不能只依赖 os.access 的提示。
            fd, probe = tempfile.mkstemp(prefix='.olivos-write-probe-', dir=os.path.dirname(host['target']))
            os.close(fd)
            try:
                if os.name == 'nt':
                    # 先以新建文件的原始继承权限模拟安装锁，再检查替换文件的权限复制。
                    try:
                        _private(probe)
                    except BooterError as error:
                        raise BooterError('Cannot secure the Windows update lock: %s' % error) from None
                _copy_permissions(host['target'], probe)
            finally:
                os.unlink(probe)
        _tx_write(root, nonce, transaction, 'temp-status.json', dict(ownership, state='ready'))
        while True:
            if installer:
                installer.check()
            command = _tx_read(root, nonce, transaction, 'command.json', optional=True)
            if command and command.get('decision') == 'cancel':
                _tx_write(root, nonce, transaction, 'temp-status.json', dict(ownership, state='cancelled'))
                return 0
            if command and command.get('decision') == 'commit':
                break
            if not _alive(host['old_parent']):
                command = _tx_read(root, nonce, transaction, 'command.json', optional=True)
                if command and command.get('decision') == 'commit':
                    break
                if command and command.get('decision') == 'cancel':
                    _tx_write(root, nonce, transaction, 'temp-status.json', dict(ownership, state='cancelled'))
                    return 0
                raise BooterError('No explicit update handoff received; candidate was not installed')
            time.sleep(_POLL)
        final_core = _read(root, 'core-status.json', nonce)
        if (final_core.get('exit_reason') != UPDATE_EXIT
                or final_core.get('transaction_id') != transaction):
            raise BooterError('Core did not record an explicit update exit; candidate was not installed')
        identities = [host['core'], host['core_launcher'], host['old_parent']] + host['old_outer']
        _wait_release(identities, target=host['target'])
        if installer:
            installer.install()
        else:
            cleanup_error = _install(host)
            if cleanup_error:
                _report(root, nonce, cleanup_error)
        _tx_write(root, nonce, transaction, 'temp-status.json', dict(ownership, state='installed'))
        env = _launch_env(os.environ, temporary=True, independent=True)
        process = _popen(
            host['entry'] + host['argv'] + [_TAKEOVER + transaction],
            host['cwd'],
            env,
            detach_stdio=True,
        )
        new_launcher = _identity(process.pid)
        _tx_write(root, nonce, transaction, 'takeover-launch.json', {'launcher': new_launcher})
        deadline = time.monotonic() + _READY_TIMEOUT
        while time.monotonic() < deadline:
            accepted = _tx_read(root, nonce, transaction, 'takeover-status.json', optional=True)
            if (accepted and accepted.get('state') == 'accepted'
                    and _belongs_to_launch(accepted.get('process'), new_launcher)):
                # 不等待新 core 就绪；新宿主先回执，然后等本 updater/bootloader 退出，避免互等。
                return 0
            if process.poll() is not None:
                break
            time.sleep(_POLL)
        raise BooterError('New booter did not acknowledge takeover; no rollback or retry was attempted')
    except (BooterError, OSError) as error:
        message = str(error) if isinstance(error, BooterError) else 'Update filesystem or process operation failed'
        if isinstance(error, UpdateCancelled):
            ownership['reason'] = 'uac_cancelled'
        elif isinstance(error, UpdatePermissionError):
            ownership['reason'] = 'permission_denied'
        _tx_write(root, nonce, transaction, 'temp-status.json', dict(ownership, state='error', error=message))
        if not isinstance(error, UpdateCancelled):
            _report(root, nonce, message)
        return 1


def _safe_remove_tree(root, path):
    path = _inside(root, path)
    for directory, directories, files in os.walk(path, followlinks=False):
        _check_private(directory)
        for name in directories + files:
            _no_links(os.path.join(directory, name))
    shutil.rmtree(path)


def _cleanup_transaction(root, nonce, host):
    root = _session_path(root)
    stage = _stage(root, host['candidate'], nonce, host['core'])
    if _path(stage) != _path(host['stage']):
        raise BooterError('Transaction staging directory does not match')
    owners = [host['old_parent'], host['core']] + host.get('old_outer', [])
    if host.get('core_launcher'):
        owners.append(host['core_launcher'])
    temporary = _tx_read(root, nonce, host['transaction_id'], 'temp-status.json', optional=True)
    temporary_launch = _tx_read(root, nonce, host['transaction_id'], 'temp-launch.json', optional=True)
    if temporary and temporary.get('process'):
        owners += [temporary['process']] + temporary.get('outer', [])
    if temporary_launch:
        owners.append(temporary_launch['launcher'])
    if any(_alive(identity) for identity in owners):
        raise BooterError('Cannot clean a transaction still owned by the old core or temporary bootloader')
    _safe_remove_tree(root, stage)
    _safe_remove_tree(root, os.path.join(root, 'txn-' + host['transaction_id']))


def _takeover(transaction, executable, entry, compiled):
    root, nonce, host, launch = _authenticate_transaction(transaction, 'takeover-launch.json', executable)
    status = _tx_read(root, nonce, transaction, 'temp-status.json')
    if status.get('state') != 'installed':
        raise BooterError('The new executable has not been installed by this transaction')
    temporary_launch = _tx_read(root, nonce, transaction, 'temp-launch.json')
    _tx_write(root, nonce, transaction, 'takeover-status.json', {'state': 'accepted', 'process': _identity()})
    try:
        _wait_release([status['process'], temporary_launch['launcher']] + status.get('outer', []))
        _cleanup_transaction(root, nonce, host)
    except (BooterError, OSError):
        _report(root, nonce, 'Temporary cleanup is incomplete; starting the installed core without rollback')
    return _supervise(entry, host['argv'], compiled, instance_id=_read(root, 'session.json', nonce)['id'],
                      check_ready=True, update_request_id=host.get('request_id'))


def _supervise(entry, argv, compiled, instance_id=None, check_ready=False, update_request_id=None):
    root, nonce, manifest = _new_session(entry, argv, compiled, instance_id, update_request_id)
    env = dict(os.environ, **{_SESSION_ENV: root, _NONCE_ENV: nonce})
    stopping = [None]
    handlers = {}
    pending = None
    handed_off = False
    control_failed = False
    process = None

    def on_signal(signum, frame):
        stopping[0] = signum

    for signum in (signal.SIGINT, signal.SIGTERM):
        try:
            handlers[signum] = signal.signal(signum, on_signal)
        except ValueError:  # 测试 helper 可在非主线程运行；生产入口始终在主线程。
            pass
    try:
        restart = False
        while True:
            generation = secrets.token_hex(16)
            command = entry + _args(argv, restart=restart) + [_CORE + generation]
            process = _popen(command, manifest['cwd'],
                             _launch_env(env, independent=True, packager=manifest['packager']))
            _write(root, 'core-launch.json', nonce, {'generation': generation, 'launcher': _identity(process.pid)})
            stop_sent = False
            stop_deadline = None
            stop_warned = False
            ready_failed = False
            ready_deadline = time.monotonic() + _READY_TIMEOUT
            while process.poll() is None:
                status = _read(root, 'core-status.json', nonce, optional=True)
                current = bool(status and status.get('generation') == generation)
                if stopping[0] and not stop_sent and current:
                    _write(root, 'core-control.json', nonce,
                           {'generation': generation, 'action': 'stop', 'signal': stopping[0]})
                    if os.name != 'nt' and _alive(status['process']):
                        _signal_verified(status['process'], stopping[0])
                    if pending:
                        _cancel_preflight(root, nonce, pending)
                        pending = None
                    stop_sent = True
                    stop_deadline = time.monotonic() + _STOP_TIMEOUT
                if stop_deadline and not stop_warned and time.monotonic() >= stop_deadline:
                    stop_warned = True
                    _report(root, nonce, 'Core is still saving or stopping; waiting without forced kill or restart')
                if current:
                    pending = _serve_request(root, nonce, manifest, generation, pending, env, bool(stopping[0]))
                    pending = _poll_update(root, nonce, pending)
                if check_ready and current and status.get('ready'):
                    check_ready = False
                if check_ready and not ready_failed and time.monotonic() >= ready_deadline:
                    ready_failed = True
                    _report(root, nonce,
                            'Updated core did not report ready; no rollback, retry or forced kill attempted')
                time.sleep(_POLL)
            code = process.wait()
            status = _read(root, 'core-status.json', nonce, optional=True)
            current = bool(status and status.get('generation') == generation)
            if check_ready and (not current or not status.get('ready')):
                ready_failed = True
                _report(root, nonce, 'Updated core exited before readiness; no rollback or retry was attempted')
            if stopping[0] or ready_failed:
                return 1 if ready_failed else 128 + stopping[0]
            if code == UPDATE_EXIT:
                if (pending and pending['ready'] and current and status.get('exit_reason') == UPDATE_EXIT
                        and status.get('transaction_id') == pending['transaction_id']
                        and not _read(root, 'cancel-' + pending['transaction_id'] + '.json', nonce, optional=True)
                        and _alive(pending['launcher'])):
                    temporary = _tx_read(root, nonce, pending['transaction_id'], 'temp-status.json')
                    if temporary.get('state') == 'ready' and _alive(temporary.get('process')):
                        _tx_write(root, nonce, pending['transaction_id'], 'command.json', {'decision': 'commit'})
                        handed_off = True
                        return 0
                _report(root, nonce, 'Core requested update without a ready transaction; no update was applied')
                return UPDATE_EXIT
            if pending:
                _cancel_preflight(root, nonce, pending)
                pending = None
            if code != RESTART_EXIT or not current or status.get('exit_reason') != RESTART_EXIT:
                return code
            restart = True
    except (BooterError, OSError):
        control_failed = True
        _report(root, nonce, 'Launcher control channel failed; waiting for the core without forced kill or restart')
        if process is not None:
            process.wait()
        return 1
    finally:
        for signum, handler in handlers.items():
            signal.signal(signum, handler)
        if not handed_off and not control_failed and pending:
            try:
                _cancel_preflight(root, nonce, pending)
            except (BooterError, OSError):
                control_failed = True
                _report(root, nonce, 'Cancelled candidate release could not be confirmed; private staging was retained')
        # 会话是本宿主新建的私有目录。错误/仍活着的 updater 保留供诊断，绝不删共享解包目录。
        if not handed_off and not control_failed and not os.path.exists(os.path.join(root, 'booter-error.json')):
            live_updater = False
            for name in os.listdir(root):
                if name.startswith('txn-'):
                    launch = _read(root, os.path.join(name, 'temp-launch.json'), nonce, optional=True)
                    if launch and _alive(launch['launcher']):
                        live_updater = True
            if not live_updater and _same_identity(manifest['parent'], _identity()):
                for name in os.listdir(root):
                    path = _inside(root, os.path.join(root, name))
                    if os.path.isdir(path):
                        _safe_remove_tree(root, path)
                    else:
                        _no_links(path)
                        os.unlink(path)
                os.rmdir(root)


def _close_host_splash():
    if '_PYI_SPLASH_IPC' in os.environ or '_PYIBoot_SPLASH' in os.environ:
        try:
            import pyi_splash
            if pyi_splash.is_alive():
                pyi_splash.close()
        except ImportError:
            pass


_CONFIG_CLI_FLAGS = (
    '--config-list',
    '--config-get',
    '--config-set',
    '--config-reset',
    '--config-validate',
    '--config-import',
)


def _has_config_cli_flag(argv):
    return any(
        item in _CONFIG_CLI_FLAGS or any(item.startswith(flag + '=') for flag in _CONFIG_CLI_FLAGS)
        for item in argv
    )


def bootstrap(argv, entry=None, compiled=False):
    """main 最前 freeze_support 之后调用。argv 为不含程序名的列表；core 分派会原地移除内部参数。"""
    import multiprocessing
    if multiprocessing.current_process().name != 'MainProcess' or any(
            item == '--multiprocessing-fork' or item in ('-c', '-m') for item in argv):
        return None
    if any(item.startswith('--olivos-booter-') and not item.startswith((_CORE, _TEMP, _TAKEOVER)) for item in argv):
        raise BooterError('Invalid internal booter dispatch marker')
    internal = [(prefix, item[len(prefix):]) for item in argv for prefix in (_CORE, _TEMP, _TAKEOVER)
                if item.startswith(prefix)]
    if len(internal) > 1:
        raise BooterError('Multiple internal booter dispatch markers are not allowed')
    if internal:
        prefix, value = internal[0]
        if prefix == _CORE:
            _join_core(value)
            argv[:] = _args(argv)
            return None
        try:
            _close_host_splash()
            command = _entry(entry, compiled)
            if prefix == _TEMP:
                return _temporary_update(value, command[0])
            return _takeover(value, command[0], command, compiled)
        except (BooterError, OSError) as error:
            try:
                root = _session_path(os.environ.get(_SESSION_ENV, ''))
                nonce = os.environ.get(_NONCE_ENV, '')
                _read(root, 'session.json', nonce)
                _tx_write(root, nonce, value,
                          'temp-status.json' if prefix == _TEMP else 'takeover-status.json',
                          {'state': 'error', 'error': str(error)})
                _report(root, nonce, str(error))
            except (BooterError, OSError, KeyError):
                pass
            return 1
    if _core_context() or any(item in ('--help', '-h', '--version', '--reset-webui-password') for item in argv):
        argv[:] = _args(argv)
        return None
    if _has_config_cli_flag(argv):
        # 保留 --booter，交由 bootCLIAPI 拒绝离线配置命令与运行参数混用。
        return None
    if '--booter' not in argv and not (compiled or getattr(sys, 'frozen', False)):
        return None
    _close_host_splash()
    return _supervise(_entry(entry, compiled), _args(argv), compiled)
