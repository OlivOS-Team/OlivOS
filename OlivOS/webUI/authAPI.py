# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/webUI/authAPI.py
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   WebUI 本机密码存储与迁移
'''

import getpass
import hashlib
import hmac
import json
import os
import secrets
import stat
import sys
import tempfile
import time
import traceback
from contextlib import contextmanager
from pathlib import Path
import errno
import socket
import threading as _threading
from OlivOS.core.L10N import L10NAPI

PASSWORD_MIN_LENGTH = 8
INITIAL_PASSWORD_ENV = 'OLIVOS_WEBUI_INITIAL_PASSWORD'
INITIAL_PASSWORD_FILE_ENV = 'OLIVOS_WEBUI_INITIAL_PASSWORD_FILE'
_INITIAL_PASSWORD_FILE_MAX_BYTES = 4096
_INSTANCE_LOCKS_GUARD = _threading.Lock()
_ACTIVE_INSTANCE_LOCKS = set()
_LOCK_BUSY_MESSAGE = L10NAPI.t('WebUI is busy with another local operation or the instance is still running; try again later')  # noqa: E501
_LINK_FALLBACK_ERRNOS = {
    getattr(errno, name, None)
    for name in ('EPERM', 'EXDEV', 'ENOTSUP', 'EOPNOTSUPP', 'ENOSYS', 'EACCES')
} - {None}


def private_path(path):
    """POSIX 文件权限；Windows 使用仅当前用户可访问的受保护 DACL。"""
    if os.name != 'nt':
        os.chmod(path, 0o600)
        return
    import win32api
    import win32con
    import win32security
    import pywintypes

    try:
        token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
        try:
            sid = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
        finally:
            token.Close()
        acl = win32security.ACL()
        acl.AddAccessAllowedAce(win32security.ACL_REVISION, win32con.GENERIC_ALL, sid)
        win32security.SetNamedSecurityInfo(
            str(path), win32security.SE_FILE_OBJECT,
            win32security.DACL_SECURITY_INFORMATION | win32security.PROTECTED_DACL_SECURITY_INFORMATION,
            None, None, acl, None,
        )
    except pywintypes.error:
        raise OSError(L10NAPI.t('Unable to restrict the WebUI auth file to the current user')) from None


def _instance_lock_identity(root):
    normalized = os.path.normcase(str(Path(root).resolve()))
    digest = hashlib.sha256(normalized.encode('utf-8')).hexdigest()[:24]
    if os.name == 'nt':
        import win32security
        from . import localAPI

        user_sid = win32security.ConvertSidToStringSid(localAPI.current_sid())
        user = hashlib.sha256(user_sid.encode('utf-8')).hexdigest()[:16]
        return user, digest
    return str(os.getuid()), digest


@contextmanager
def _windows_kernel_lock(scope, user, digest, timeout=5.0):
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.ReleaseMutex.argtypes = [wintypes.HANDLE]
    kernel32.ReleaseMutex.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    name = 'Local\\OlivOS-WebUI-%s-%s-%s' % (scope, user, digest)
    handle = kernel32.CreateMutexW(None, False, name)
    if not handle:
        raise OSError(_LOCK_BUSY_MESSAGE) from None
    acquired = False
    try:
        deadline = time.monotonic() + timeout
        while not acquired:
            with _INSTANCE_LOCKS_GUARD:
                if name not in _ACTIVE_INSTANCE_LOCKS:
                    result = kernel32.WaitForSingleObject(handle, 0)
                    if result in (0, 0x00000080):  # WAIT_OBJECT_0 / WAIT_ABANDONED
                        _ACTIVE_INSTANCE_LOCKS.add(name)
                        acquired = True
                        break
                    if result != 0x00000102:  # WAIT_TIMEOUT
                        raise OSError(_LOCK_BUSY_MESSAGE) from None
            if time.monotonic() >= deadline:
                raise OSError(_LOCK_BUSY_MESSAGE) from None
            time.sleep(0.05)
        yield
    finally:
        if acquired:
            try:
                kernel32.ReleaseMutex(handle)
            finally:
                with _INSTANCE_LOCKS_GUARD:
                    _ACTIVE_INSTANCE_LOCKS.discard(name)
        kernel32.CloseHandle(handle)


@contextmanager
def _posix_temp_kernel_lock(scope, user, digest, timeout=5.0):
    import fcntl

    lock_dir = Path(tempfile.gettempdir()) / ('olivos-webui-%s-%s' % (user, digest))
    try:
        lock_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    except FileExistsError:
        pass
    os.chmod(lock_dir, 0o700)
    lock_path = lock_dir / ('%s.lock' % scope)
    descriptor = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o600)
    locked = False
    try:
        private_path(str(lock_path))
        deadline = time.monotonic() + timeout
        while not locked:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
            except OSError:
                if time.monotonic() >= deadline:
                    raise OSError(_LOCK_BUSY_MESSAGE) from None
                time.sleep(0.05)
        yield
    finally:
        if locked:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


@contextmanager
def _linux_kernel_lock(scope, user, digest, timeout=5.0):
    address = '\0olivos-webui-%s-%s-%s' % (scope, user, digest)
    deadline = time.monotonic() + timeout
    sock = None
    fallback = False
    try:
        while sock is None:
            candidate = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                candidate.bind(address)
                sock = candidate
            except OSError as error:
                candidate.close()
                if error.errno == errno.EADDRINUSE:
                    if time.monotonic() >= deadline:
                        raise OSError(_LOCK_BUSY_MESSAGE) from None
                    time.sleep(0.05)
                    continue
                if error.errno in (errno.EPERM, errno.EACCES, errno.EAFNOSUPPORT, errno.EINVAL):
                    fallback = True
                    break
                raise OSError(_LOCK_BUSY_MESSAGE) from None
        if fallback:
            remaining = max(0.0, deadline - time.monotonic())
            with _posix_temp_kernel_lock(scope, user, digest, timeout=remaining):
                yield
        else:
            yield
    finally:
        if sock is not None:
            sock.close()


@contextmanager
def _kernel_lock(scope, target, timeout=5.0):
    user, digest = _instance_lock_identity(target)
    if os.name == 'nt':
        with _windows_kernel_lock(scope, user, digest, timeout=timeout):
            yield
    elif sys.platform.startswith('linux'):
        with _linux_kernel_lock(scope, user, digest, timeout=timeout):
            yield
    else:
        with _posix_temp_kernel_lock(scope, user, digest, timeout=timeout):
            yield


@contextmanager
def instance_lock(root, timeout=5.0):
    """运行期实例互斥，不向实例目录写入任何 .lock 文件。"""
    with _kernel_lock('manager', root, timeout=timeout):
        yield


@contextmanager
def credential_lock(path, timeout=5.0):
    """凭据读写互斥，使用内核级锁，不向实例目录写入任何 .lock 文件。"""
    with _kernel_lock('credential', path, timeout=timeout):
        yield


def password_validation_error(password, confirmation):
    """返回新密码输入的校验提示；None 表示可以提交。"""
    if len(password) < PASSWORD_MIN_LENGTH:
        return L10NAPI.t('The password must be at least %d characters.') % PASSWORD_MIN_LENGTH
    if password != confirmation:
        return L10NAPI.t('The passwords do not match.')
    return None


def password_record(password, enforce_strength=True):
    if not isinstance(password, str) or not password or len(password.encode('utf-8')) > 1024:
        raise ValueError(L10NAPI.t('The password must not be empty and must not exceed 1024 UTF-8 bytes'))
    if enforce_strength and len(password) < PASSWORD_MIN_LENGTH:
        # 登录限流是每来源每分钟 10 次，过短的密码在这道限流面前等于没有强度。
        raise ValueError(L10NAPI.t('The password must be at least %d characters') % PASSWORD_MIN_LENGTH)
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode('utf-8'), salt=salt, n=16384, r=8, p=1, dklen=32)
    return {'version': 1, 'algorithm': 'scrypt', 'n': 16384, 'r': 8, 'p': 1,
            'salt': salt.hex(), 'hash': digest.hex(), 'revision': secrets.token_hex(16)}


def validate_record(record):
    try:
        if (not isinstance(record, dict) or record.get('version') != 1 or record.get('algorithm') != 'scrypt'
                or any(type(record.get(key)) is not int or record[key] != value
                       for key, value in (('n', 16384), ('r', 8), ('p', 1)))
                or any(not isinstance(record.get(key), str) or len(bytes.fromhex(record[key])) != length
                       for key, length in (('salt', 16), ('hash', 32), ('revision', 16)))):
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError(L10NAPI.t('The WebUI auth file format is invalid; reset the password locally')) from None
    return record


def verify(password, record):
    validate_record(record)
    if not isinstance(password, str) or not password or len(password.encode('utf-8')) > 1024:
        return False
    digest = hashlib.scrypt(password.encode('utf-8'), salt=bytes.fromhex(record['salt']),
                            n=record['n'], r=record['r'], p=record['p'], dklen=32)
    return hmac.compare_digest(digest, bytes.fromhex(record['hash']))


def auth_path(root, config):
    return Path(root) / config.get('auth_path', './conf/webui_auth.json')


def secure_path(path):
    """读取前把认证文件权限收回当前用户；无法收紧时拒绝使用该文件。"""
    if os.name != 'nt':
        if stat.S_IMODE(os.stat(path).st_mode) & 0o077:
            os.chmod(path, 0o600)
            if stat.S_IMODE(os.stat(path).st_mode) & 0o077:
                raise OSError(L10NAPI.t('The WebUI auth file permissions are too broad and cannot be tightened; reset the password locally'))  # noqa: E501
        return
    # Windows 上受保护 DACL 是幂等的；继承来的宽松 ACL 会在这一步被覆盖。
    private_path(path)


def read_record(path):
    try:
        secure_path(path)
        with Path(path).open('r', encoding='utf-8') as source:
            return validate_record(json.loads(source.read(8193)))
    except (ValueError, UnicodeError):
        raise ValueError(L10NAPI.t('The WebUI auth file is corrupted; reset the password locally')) from None


def _publish_record(temporary, path, overwrite=True):
    if overwrite:
        os.replace(temporary, path)
        return
    if os.name == 'nt':
        # Windows 上 os.rename 不覆盖已存在目标，遇并发落盘由内核原子拒绝并抛 FileExistsError。
        os.rename(temporary, path)
        return
    try:
        os.link(temporary, path)
    except OSError as error:
        if error.errno == errno.EEXIST:
            raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), str(path)) from None
        if error.errno not in _LINK_FALLBACK_ERRNOS:
            raise
        if path.exists():
            raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), str(path)) from None
        os.replace(temporary, path)
    else:
        os.unlink(temporary)


def write_record(path, record, overwrite=True):
    validate_record(record)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix='.webui-auth-', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as output:
            private_path(temporary)
            json.dump(record, output, ensure_ascii=False, indent=2)
            output.write('\n')
            output.flush()
            os.fsync(output.fileno())
        if read_record(temporary) != record:
            raise OSError(L10NAPI.t('WebUI auth file write verification failed'))
        _publish_record(temporary, path, overwrite=overwrite)
        if os.name != 'nt':
            directory = os.open(str(path.parent), os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def interactive_output():
    return bool(sys.stdin and sys.stdout and sys.stdin.isatty() and sys.stdout.isatty())


def report_runtime_failure(source='webUI.auth'):
    '''认证/密码显示失败写入 logfile；不记录密码内容。'''
    details = traceback.format_exc()
    try:
        log_dir = Path('logfile').resolve()
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / time.strftime('runtime-error-%Y%m%d-%H%M%S.log')
        log_path.write_text('[%s]\n%s' % (source, details), encoding='utf-8')
    except OSError:
        pass


def display_password(password, migrated=False, password_display=None):
    # 只显示在本机交互界面，不进入日志队列、文件或重定向的 stdout。
    message = (L10NAPI.t('The legacy WebUI token was migrated.') if migrated else L10NAPI.t('The initial WebUI password was generated.')) + L10NAPI.t('\nCurrent WebUI password: ') + password  # noqa: E501
    if password_display is not None:
        try:
            return password_display(password, migrated=migrated)
        except OSError:
            # 原生窗口不可用时退回交互式终端，保持原有行为。
            if not interactive_output():
                raise
    if interactive_output():
        print(message, flush=True)
        return True
    return False


def display_once(password, migrated=False, password_display=None):
    """展示失败只返回 False，调用方据此决定旧令牌与本次生成的凭据能否删除。"""
    try:
        if password_display is None:
            return display_password(password, migrated=migrated)
        return display_password(password, migrated=migrated, password_display=password_display)
    except OSError:
        report_runtime_failure('webUI.password')
        return False


def _read_initial_password_from_env(root=None):
    '''读取首次初始化密码（仅在尚无认证文件时调用）；优先 Secret 文件，不回显密码内容。'''
    file_raw = os.environ.get(INITIAL_PASSWORD_FILE_ENV)
    if file_raw is not None and file_raw.strip():
        secret_path = Path(file_raw.strip())
        if not secret_path.is_absolute() and root is not None:
            secret_path = Path(root) / secret_path
        try:
            with secret_path.open('rb') as source:
                raw_bytes = source.read(_INITIAL_PASSWORD_FILE_MAX_BYTES + 1)
            if len(raw_bytes) > _INITIAL_PASSWORD_FILE_MAX_BYTES:
                raise ValueError(L10NAPI.t('The password must not be empty and must not exceed 1024 UTF-8 bytes'))
            text = raw_bytes.decode('utf-8-sig')
        except (OSError, UnicodeError):
            raise ValueError(
                L10NAPI.t('Unable to read OLIVOS_WEBUI_INITIAL_PASSWORD_FILE; check the file path and permissions')
            ) from None
        # 兼容 Docker Secrets / 文件末尾换行，保留密码自身首尾空格。
        return text.rstrip('\r\n')
    env_raw = os.environ.get(INITIAL_PASSWORD_ENV)
    if env_raw is not None and env_raw != '':
        return env_raw
    return None


def initialize(root, config, password_display=None):
    path = auth_path(root, config)
    legacy = Path(root) / config.get('token_path', './conf/webui_token.txt')
    if path.resolve() == legacy.resolve():
        raise ValueError(L10NAPI.t('The new WebUI auth file and the legacy token file must not use the same path'))
    with credential_lock(path):
        if path.exists():
            record = read_record(path)
            # 恢复「新文件已落盘、旧文件尚未删除」之间被中断的迁移；新文件始终是认证真源。
            if legacy.exists():
                password = legacy.read_text(encoding='utf-8').strip()
                if verify(password, record) and display_once(
                        password, migrated=True, password_display=password_display) is not False:
                    legacy.unlink()
            return record
        if legacy.exists():
            password = legacy.read_text(encoding='utf-8').strip()
            # 历史令牌可能很短，迁移必须原样接受，强度只约束新设置的密码。
            record = password_record(password, enforce_strength=False)
            write_record(path, record)
            if not verify(password, read_record(path)):
                raise OSError(L10NAPI.t('WebUI password migration verification failed'))
            # 迁移后密码与原令牌一致：展示失败时保留旧令牌，它是该密码唯一可读的副本。
            if display_once(password, migrated=True, password_display=password_display) is not False:
                legacy.unlink()
            return record
        initial_password = _read_initial_password_from_env(root)
        if initial_password is not None:
            record = password_record(initial_password, enforce_strength=True)
            write_record(path, record)
            if not verify(initial_password, read_record(path)):
                raise OSError(L10NAPI.t('WebUI auth file write verification failed'))
            return record
        # 后台实例不能把新生成的密码写进服务日志。
        can_display = interactive_output() or password_display is not None
        if not can_display:
            raise ValueError(L10NAPI.t(
                'WebUI password is not set; in non-interactive environments (such as Docker), '
                'set OLIVOS_WEBUI_INITIAL_PASSWORD_FILE or OLIVOS_WEBUI_INITIAL_PASSWORD '
                'for first-time initialization, '
                'or run --reset-webui-password in the instance directory'
            ))
        password = secrets.token_urlsafe(24)
        record = password_record(password)
        write_record(path, record)
        if display_once(password, password_display=password_display) is False:
            # 没人看到的密码等于不可登录，撤销本次生成，下次启动重新生成。
            path.unlink(missing_ok=True)
            raise OSError(L10NAPI.t('Unable to display the initial WebUI password; the generated password was revoked. Restart or reset it locally'))  # noqa: E501
        return record


def reset_offline(root, config, record):
    path = auth_path(root, config)
    legacy = Path(root) / config.get('token_path', './conf/webui_token.txt')
    if path.resolve() == legacy.resolve():
        raise ValueError(L10NAPI.t('The new WebUI auth file and the legacy token file must not use the same path'))
    with credential_lock(path):
        write_record(path, record)
        if legacy.exists():
            try:
                legacy.unlink()
            except OSError:
                # 旧令牌此时只是残留文件：认证以新文件为准，删除失败不影响本次重置。
                pass


def set_local_password(root, record):
    from . import localAPI, serverAPI

    root = Path(root).resolve()
    config, _ = serverAPI.load_local_config(root, strict=True)
    try:
        localAPI.request(root, {'action': 'reset', 'record': record})
    except FileNotFoundError:
        # 运行期互斥覆盖整个服务生命周期，不能因管理入口/监听元数据缺失而误判为离线。
        with instance_lock(root):
            if serverAPI.active_listener(root) is not None:
                raise OSError(L10NAPI.t('WebUI is running but the local management endpoint is unreachable; the password was not changed')) from None  # noqa: E501
            reset_offline(root, config, record)
        return False
    return True


def reset_command(root=None):
    """本机交互命令；在线走权限受限的 IPC，离线仅更新当前实例文件。"""
    root = Path(root or os.getcwd()).resolve()
    if not sys.stdin or not sys.stdin.isatty():
        raise ValueError(L10NAPI.t('Run the password reset command in a local interactive terminal'))
    password = getpass.getpass(L10NAPI.t('Enter the new WebUI password: '))
    if password != getpass.getpass(L10NAPI.t('Enter it again: ')):
        raise ValueError(L10NAPI.t('The passwords do not match; the password was not changed'))
    record = password_record(password)
    del password
    online = set_local_password(root, record)
    print(L10NAPI.t('The WebUI password was updated; existing logins are invalid and OlivOS does not need a restart.') if online else L10NAPI.t('The WebUI password was updated and will take effect on the next start.'))  # noqa: E501
