"""Create test WebUI instances and reusable browser sessions."""

import base64
import json
import os
import secrets
import subprocess
import time
import warnings
from pathlib import Path
from urllib.parse import urlsplit

import requests
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from frontend_coverage_support import (
    coverage_directory,
    coverage_enabled,
    filter_coverage_scripts,
    write_coverage_payload,
)
from OlivOS.webUI import authAPI, serverAPI


FIXTURE_PASSWORD = 'webui-fixture-password'


class QQBindRemote:
    """只替换 QQ HTTP 端点；会话、AES 解密、PNG、账号保存仍走生产路径。"""

    def __init__(self, monkeypatch):
        self.status = 1
        self.app_id = '12345678'
        self.app_secret = secrets.token_urlsafe(24)
        self.credentials = None
        self.keys = {}
        monkeypatch.setattr(requests, 'post', self.post)

    def post(self, url, *, json, **kwargs):
        if url == 'https://q.qq.com/lite/create_bind_task':
            task_id = secrets.token_hex(16)
            self.keys[task_id] = base64.b64decode(json['key'], validate=True)
            data = {'task_id': task_id}
        elif url == 'https://q.qq.com/lite/poll_bind_result':
            key = self.keys[json['task_id']]
            data = {'status': self.status}
            if self.status == 2:
                if self.credentials is not None:
                    entries = []
                    for item_id, item_secret in self.credentials:
                        iv = os.urandom(12)
                        sealed = iv + AESGCM(key).encrypt(iv, item_secret.encode(), None)
                        entries.append({
                            'bot_appid': item_id,
                            'user_openid': 'fixture-openid',
                            'bot_encrypt_secret': base64.b64encode(sealed).decode('ascii'),
                        })
                    data.update(user_openid='fixture-openid', credentials=entries)
                else:
                    iv = os.urandom(12)
                    sealed = iv + AESGCM(key).encrypt(iv, self.app_secret.encode(), None)
                    data.update(bot_appid=self.app_id, user_openid='fixture-openid',
                                bot_encrypt_secret=base64.b64encode(sealed).decode('ascii'))
        else:
            raise AssertionError('unexpected outbound HTTP request')
        return self.response({'retcode': 0, 'data': data})

    @staticmethod
    def response(body):
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps(body).encode()
        return response


COVERAGE_COMMAND_TIMEOUT = 30
WINDOW_PROBE_TIMEOUT = 10
QUIT_TIMEOUT = 10
COMMAND_TIMEOUT = 120
SESSION_START_ATTEMPTS = 3
SESSION_START_RETRY_DELAY = 1.0


def stop_process_tree(process, *, terminate_timeout=3, kill_timeout=2):
    """终止进程及其子进程树；对已退出进程保持幂等，避免孤儿进程残留。"""
    import psutil

    if process.poll() is not None:
        return
    try:
        owner = psutil.Process(process.pid)
        owned = owner.children(recursive=True) + [owner]
    except psutil.NoSuchProcess:
        return
    for child in owned:
        try:
            child.terminate()
        except psutil.NoSuchProcess:
            pass
    _, alive = psutil.wait_procs(owned, timeout=terminate_timeout)
    for child in alive:
        try:
            child.kill()
        except psutil.NoSuchProcess:
            pass
    if alive:
        psutil.wait_procs(alive, timeout=kill_timeout)


def _stop_driver_service(service):
    """强停真实 ChromeDriver 进程树，绕过 Selenium 无超时的 /shutdown HTTP 请求。"""
    process = getattr(service, 'process', None)
    if process is None or not hasattr(process, 'pid'):
        service.stop()
        return
    log_output = getattr(service, 'log_output', None)
    if log_output not in {subprocess.PIPE, subprocess.DEVNULL, None}:
        try:
            if hasattr(log_output, 'close'):
                log_output.close()
            elif isinstance(log_output, int):
                os.close(log_output)
        except OSError:
            pass
    for stream_name in ('stdin', 'stdout', 'stderr'):
        stream = getattr(process, stream_name, None)
        if stream is not None:
            try:
                stream.close()
            except OSError:
                pass
    stop_process_tree(process)


def _disable_executor_read_retries(executor):
    """关闭 urllib3 对 GET/DELETE ReadTimeoutError 的默认重试，避免超时被放大 4 倍。"""
    client_config = getattr(executor, '_client_config', None)
    builder = getattr(executor, '_get_connection_manager', None)
    if client_config is None or not callable(builder):
        return
    try:
        from urllib3.util.retry import Retry
    except ImportError:
        return
    init_args = dict(getattr(client_config, 'init_args_for_pool_manager', None) or {})
    pool_args = dict(init_args.get('init_args_for_pool_manager') or {})
    pool_args['retries'] = Retry(total=0, read=False, redirect=5)
    init_args['init_args_for_pool_manager'] = pool_args
    client_config.init_args_for_pool_manager = init_args
    if getattr(client_config, 'keep_alive', False):
        old_conn = getattr(executor, '_conn', None)
        executor._conn = builder()
        if old_conn is not None and hasattr(old_conn, 'clear'):
            try:
                old_conn.clear()
            except Exception:
                pass


class ChromeSession:
    """每个测试模块复用一个 Chrome，避免 CI 连续启动浏览器产生随机初始化失败。"""

    def __init__(self, profile, *, app_url=None):
        self.profile = Path(profile)
        self.app_url = app_url
        self.driver = None
        self.coverage_enabled = coverage_enabled()
        self.coverage_directory = coverage_directory()
        self.coverage_open = False
        self.coverage_nodeid = None
        self.coverage_outcome = 'unknown'
        self.coverage_start_error = None
        self.coverage_errors = []
        self.coverage_incomplete = None
        self.coverage_pending = None

    def set_coverage_context(self, nodeid, outcome='unknown'):
        self.coverage_nodeid = nodeid
        self.coverage_outcome = outcome

    def start_coverage(self):
        if not self.coverage_enabled or self.driver is None or self.coverage_open:
            return False
        try:
            self.driver.execute_cdp_cmd('Profiler.enable', {})
            self.driver.execute_cdp_cmd('Profiler.startPreciseCoverage', {
                'callCount': True,
                'detailed': True,
            })
        except Exception as exc:
            self.coverage_start_error = f'Profiler 启动失败：{exc}'
            self.coverage_errors.append(f'start: {exc}')
            return False
        self.coverage_start_error = None
        self.coverage_open = True
        return True

    @staticmethod
    def _get_driver_timeout(driver):
        executor = getattr(driver, 'command_executor', None)
        client_config = getattr(executor, '_client_config', None)
        if client_config is not None and hasattr(client_config, 'timeout'):
            return client_config.timeout
        return COMMAND_TIMEOUT

    @staticmethod
    def _set_driver_timeout(driver, timeout):
        executor = getattr(driver, 'command_executor', None)
        # Selenium 4 的 RemoteConnection.set_timeout 是 classmethod，会改写最近一次
        # 创建的驱动的 _client_config；多 ChromeSession 并存时必须直接改当前实例。
        client_config = getattr(executor, '_client_config', None)
        if client_config is not None and hasattr(client_config, 'timeout'):
            try:
                client_config.timeout = timeout
            except Exception:
                return False
            return True
        setter = getattr(executor, 'set_timeout', None)
        if not callable(setter):
            return None
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', DeprecationWarning)
            try:
                setter(timeout)
            except Exception:
                return False
        return True

    def _set_command_timeout(self, timeout):
        return self._set_driver_timeout(self.driver, timeout)

    def _quit_driver(self, driver):
        self._set_driver_timeout(driver, QUIT_TIMEOUT)
        try:
            driver.quit()
        except Exception as exc:
            service = getattr(driver, 'service', None)
            if service is not None:
                try:
                    _stop_driver_service(service)
                    return
                except Exception:
                    pass
            self.coverage_errors.append(f'quit: {exc}')

    def _select_primary_window(self, bounded=False):
        if self.driver is None:
            return False
        restore = False
        previous_timeout = COMMAND_TIMEOUT
        if bounded:
            previous_timeout = self._get_driver_timeout(self.driver)
            applied = self._set_command_timeout(WINDOW_PROBE_TIMEOUT)
            if applied is False:
                return False
            restore = applied is True
        try:
            handles = self.driver.window_handles
            if handles:
                self.driver.switch_to.window(handles[0])
                return True
        except Exception:
            return False
        finally:
            if restore:
                self._set_command_timeout(previous_timeout)
        return False

    def _take_cdp_coverage(self):
        if not self.coverage_open:
            return [], 0, self.coverage_start_error or 'Chrome DevTools 覆盖率未启动'
        previous_timeout = self._get_driver_timeout(self.driver)
        applied = self._set_command_timeout(COVERAGE_COMMAND_TIMEOUT)
        if applied is False:
            self.coverage_errors.append('take: unable to bound coverage command')
            return [], 0, 'take: unable to bound coverage command'
        try:
            data = self.driver.execute_cdp_cmd('Profiler.takePreciseCoverage', {})
        except Exception as exc:
            self.coverage_open = False
            self.coverage_errors.append(f'take: {exc}')
            return [], 0, str(exc)
        finally:
            if applied:
                self._set_command_timeout(previous_timeout)
        if not isinstance(data, dict):
            self.coverage_errors.append('take: malformed coverage response')
            return [], 0, 'take: malformed coverage response'
        try:
            scripts, ignored = filter_coverage_scripts(data.get('result', []))
        except Exception as exc:
            self.coverage_errors.append(f'take: {exc}')
            return [], 0, str(exc)
        return scripts, ignored, None

    def _write_incomplete_coverage(self, nodeid, error, ignored_script_count=0):
        """记录没有有效脚本的采集，避免报告把缺失数据当成完整覆盖。"""
        self.coverage_errors.append(f'incomplete: {error}')
        try:
            return write_coverage_payload(
                self.coverage_directory,
                nodeid=nodeid,
                outcome=self.coverage_outcome,
                scripts=[],
                ignored_script_count=ignored_script_count,
                error=error,
            )
        except OSError as write_exc:
            self.coverage_errors.append(f'write: {write_exc}')
            return None

    def _flush_pending_coverage(self):
        if self.coverage_pending is None:
            return True
        nodeid, outcome, reason, scripts, ignored = self.coverage_pending
        current = self.coverage_outcome
        self.coverage_outcome = outcome
        try:
            if scripts:
                marker = self._write_incomplete_coverage(nodeid, reason)
                if marker is None:
                    return False
                try:
                    write_coverage_payload(
                        self.coverage_directory,
                        nodeid=nodeid,
                        outcome=outcome,
                        scripts=scripts,
                        ignored_script_count=ignored,
                    )
                except OSError as exc:
                    self.coverage_errors.append(f'write: {exc}')
                    return False
            else:
                path = self._write_incomplete_coverage(
                    nodeid, reason, ignored_script_count=ignored)
                if path is None:
                    return False
        finally:
            self.coverage_outcome = current
        self.coverage_pending = None
        return True

    def take_coverage(self):
        if not self.coverage_enabled:
            self.coverage_incomplete = None
            self.coverage_pending = None
            return None
        if not self._flush_pending_coverage():
            return None
        nodeid = self.coverage_nodeid
        if not nodeid:
            self.coverage_incomplete = None
            return None
        reason = self.coverage_incomplete
        if self.driver is None:
            self.coverage_incomplete = None
            if reason:
                path = self._write_incomplete_coverage(nodeid, reason)
                if path is None:
                    self.coverage_pending = (nodeid, self.coverage_outcome, reason, [], 0)
                return path
            return None
        if self._select_primary_window(bounded=True):
            scripts, ignored, error = self._take_cdp_coverage()
        else:
            scripts, ignored, error = [], 0, 'take: no active browser window'
            self.coverage_errors.append(error)
        reason = '; '.join(part for part in (reason, error) if part) or None
        self.coverage_incomplete = None
        if scripts:
            if reason:
                marker = self._write_incomplete_coverage(nodeid, reason)
                if marker is None:
                    self.coverage_pending = (nodeid, self.coverage_outcome, reason, scripts, ignored)
                    return None
            try:
                return write_coverage_payload(
                    self.coverage_directory,
                    nodeid=nodeid,
                    outcome=self.coverage_outcome,
                    scripts=scripts,
                    ignored_script_count=ignored,
                )
            except OSError as exc:
                self.coverage_errors.append(f'write: {exc}')
                if reason:
                    self.coverage_pending = (nodeid, self.coverage_outcome, reason, scripts, ignored)
                return None
        message = reason or '未采集到 WebUI 脚本；请确认 Profiler 已在首次导航前启动'
        path = self._write_incomplete_coverage(
            nodeid,
            message,
            ignored_script_count=ignored,
        )
        if path is None:
            self.coverage_pending = (nodeid, self.coverage_outcome, message, [], ignored)
        return path

    @staticmethod
    def _is_transient_session_start_error(exc):
        """只重试 renderer 断连类的会话启动瞬态错误，配置类错误仍立即失败。"""
        message = (getattr(exc, 'msg', None) or str(exc) or '').lower()
        return 'unable to connect to renderer' in message or 'from disconnected' in message

    def open(self):
        from selenium import webdriver
        from selenium.common.exceptions import WebDriverException
        from selenium.webdriver.chrome.service import Service

        if self.driver is not None:
            self.close()
        options = webdriver.ChromeOptions()
        if os.environ.get('OLIVOS_CHROME_NO_SANDBOX') == '1':
            options.add_argument('--no-sandbox')
        for argument in ('--headless=new', '--no-first-run', '--disable-background-networking',
                         '--lang=zh-CN', '--window-size=1440,1000', f'--user-data-dir={self.profile}'):
            options.add_argument(argument)
        options.add_experimental_option('prefs', {'intl.accept_languages': 'zh-CN,zh'})
        if self.app_url:
            options.add_argument(f'--app={self.app_url}')
        if os.environ.get('OLIVOS_CHROME_BINARY'):
            options.binary_location = os.environ['OLIVOS_CHROME_BINARY']
        path = os.environ.get('OLIVOS_CHROMEDRIVER')
        # Windows CI 重开浏览器时偶发 renderer 尚未就绪（session not created ...
        # unable to connect to renderer）；短暂等待后重试启动，避免单次偶发拖垮整个 job。
        for attempt in range(SESSION_START_ATTEMPTS):
            try:
                self.driver = webdriver.Chrome(
                    service=Service(executable_path=path) if path else None,
                    options=options,
                )
                break
            except WebDriverException as exc:
                if attempt + 1 >= SESSION_START_ATTEMPTS or not self._is_transient_session_start_error(exc):
                    raise
                time.sleep(SESSION_START_RETRY_DELAY * (attempt + 1))
        # ChromeDriver 在 Windows 偶发在导航/CDP/触控命令上无响应；给命令加超时并禁用
        # urllib3 默认读超时重试，让测试快速失败而不是把整个 CI job 挂到超时。
        try:
            self._set_command_timeout(COMMAND_TIMEOUT)
            executor = getattr(self.driver, 'command_executor', None)
            if executor is not None:
                _disable_executor_read_retries(executor)
            for name in ('set_page_load_timeout', 'set_script_timeout'):
                setter = getattr(self.driver, name, None)
                if callable(setter):
                    setter(COMMAND_TIMEOUT)
        except Exception:
            self.close(take_coverage=False)
            raise
        self.start_coverage()
        return self.driver

    def ensure_window(self):
        """只保留首个标签页，确保上一个用例打开的插件外链不会影响后续用例。"""
        from selenium.common.exceptions import WebDriverException

        if self.driver is None:
            return self.open()
        try:
            handles = self.driver.window_handles
        except WebDriverException:
            self.close(take_coverage=False)
            return self.open()
        if not handles:
            self.close(take_coverage=False)
            return self.open()
        primary = handles[0]
        for handle in handles[1:]:
            try:
                self.driver.switch_to.window(handle)
                self.driver.close()
            except WebDriverException:
                continue
        try:
            self.driver.switch_to.window(primary)
        except WebDriverException:
            self.close(take_coverage=False)
            return self.open()
        self.start_coverage()
        return self.driver

    def prepare(self, url):
        """清除上一个用例留下的浏览器级状态，再把驱动交给新 origin 的页面。"""
        driver = self.ensure_window()
        driver.execute_cdp_cmd('Emulation.clearDeviceMetricsOverride', {})
        # 默认按“减少动态效果”运行，动效用例会显式切到 no-preference；否则 CI 与
        # 本机系统设置不同，入场动画期间元素透明会让文本/布局断言随机落空。
        driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
            'media': '',
            'features': [{'name': 'prefers-reduced-motion', 'value': 'reduce'}],
        })
        driver.execute_cdp_cmd('Network.emulateNetworkConditions', {
            'offline': False, 'latency': 0, 'downloadThroughput': -1, 'uploadThroughput': -1,
        })
        driver.execute_cdp_cmd('Network.clearBrowserCache', {})
        driver.execute_cdp_cmd('Network.clearBrowserCookies', {})
        parts = urlsplit(url)
        driver.execute_cdp_cmd('Storage.clearDataForOrigin', {
            'origin': f'{parts.scheme}://{parts.netloc}', 'storageTypes': 'all',
        })
        return driver

    def close(self, *, take_coverage=True):
        driver = self.driver
        if driver is None:
            return
        try:
            if take_coverage and self.coverage_enabled:
                self.take_coverage()
        except Exception as exc:
            self.coverage_errors.append(f'close: {exc}')
        finally:
            self.coverage_open = False
            self.driver = None
            self._quit_driver(driver)


def make_host(*args, password=FIXTURE_PASSWORD, **kwargs):
    root = Path(kwargs.get('root_path', Path.cwd()))
    config = dict(serverAPI.DEFAULT_SERVER, **kwargs.get('server_conf', {}))
    path = authAPI.auth_path(root, config)
    if not path.exists():
        authAPI.write_record(path, authAPI.password_record(password))
    host = serverAPI.server(*args, **kwargs)
    assert host.error is None
    host.test_password = password
    response = host.app.test_client().post('/api/login', json={'password': password})
    assert response.status_code == 200
    host.test_token = response.json['browser_token']
    return host


def login_ui(driver, password, timeout=30, attempts=2):
    """在已打开的登录页完成登录，初始化卡住时刷新重试。

    Windows CI 的首个浏览器用例曾出现点击登录后 30 秒仍未进入主界面；
    重试前采集登录页状态，最终失败时能把错误提示和按钮状态带进断言。
    """
    from selenium.common.exceptions import TimeoutException
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait

    wait = WebDriverWait(driver, timeout)

    def snapshot():
        return driver.execute_script('''
            const shell = document.getElementById('shell');
            const login = document.getElementById('login');
            const error = document.getElementById('login-error');
            const submit = document.querySelector('#login-form button[type=submit]');
            return {
              href: location.href,
              readyState: document.readyState,
              loggedIn: Boolean(shell && !shell.hidden),
              loginVisible: Boolean(login && !login.hidden),
              error: error ? error.textContent : '',
              submitDisabled: submit ? submit.disabled : null,
            };
        ''')

    def ready(_):
        token = driver.find_element(By.ID, 'token')
        return token if token.is_displayed() and token.is_enabled() else False

    def settled(_):
        state = snapshot()
        return state if state['loggedIn'] or state['error'] else False

    last = None
    for attempt in range(attempts):
        if attempt:
            # 请求未返回时登录按钮会持续禁用，只有刷新页面才能重新发起。
            driver.refresh()
        try:
            token = wait.until(ready, '登录页输入框未出现')
            token.clear()
            token.send_keys(password)
            driver.find_element(By.CSS_SELECTOR, '#login-form button[type=submit]').click()
            last = wait.until(settled, '登录后主界面未出现')
        except TimeoutException as error:
            last = dict(snapshot(), wait_error=error.msg)
            continue
        if last['loggedIn']:
            return
        # 登录页给出了错误提示：刷新后仍按同一凭据重试，最终失败会保留该提示。
    raise AssertionError(f'登录后主界面未出现：{last}')
