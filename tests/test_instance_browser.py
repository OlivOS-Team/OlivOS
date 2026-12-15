import copy
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest
import requests

import OlivOS
from OlivOS.webUI import authAPI
from webui_test_support import FIXTURE_PASSWORD, login_ui


pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(not os.environ.get('OLIVOS_WEBUI_BROWSER'), reason='Set OLIVOS_WEBUI_BROWSER=1 to run Chrome'),
]
ROOT = Path(__file__).resolve().parents[1]


def _wait_instance_ready(url, log_path, timeout=None):
    '''health 只代表 HTTP 服务可用；等 core 完成初始化，避免浏览器先于实例就绪操作。'''
    if timeout is None:
        timeout = OlivOS.bootAPI.bootLifecycleAPI.booter._READY_TIMEOUT
    try:
        session = requests.post(url + '/api/login', json={'password': FIXTURE_PASSWORD}, timeout=3).json()
    except (requests.RequestException, ValueError) as error:
        pytest.fail('实例登录失败：%r' % (error,))
    token = session.get('browser_token') if isinstance(session, dict) else None
    if not token:
        pytest.fail('实例登录响应缺少 browser_token：%r' % (session,))
    deadline = time.monotonic() + timeout
    status = None
    while True:
        try:
            status = requests.get(url + '/api/status', headers={'X-Auth-Token': token}, timeout=3).json()
            if (status.get('instance') or {}).get('ready'):
                return
        except (requests.RequestException, ValueError):
            pass
        if time.monotonic() >= deadline:
            detail = json.dumps(status, ensure_ascii=False) if status else '<无状态响应>'
            tail = log_path.read_text(encoding='utf-8', errors='replace')[-2000:] if log_path.exists() else ''
            pytest.fail('实例未在 %.0f 秒内就绪：%s\n--- instance.log ---\n%s' % (timeout, detail, tail))
        time.sleep(0.1)


@pytest.fixture(params=['threading', 'processing'])
def live_instance(tmp_path, request):
    config = copy.deepcopy(OlivOS.bootDataAPI.default_Conf)
    config['system'].update(init=['OlivOS_logger', 'OlivOS_account_config', 'OlivOS_plugin', 'OlivOS_webUI'],
                            proc_mode=request.param, event={}, type_event={}, interval=0.01)
    config['system']['save_timeout'] = 300
    config['models']['OlivOS_plugin']['enable_auto_restart'] = False
    config['models']['OlivOS_logger']['mode'] = ['console']
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
    config['models']['OlivOS_webUI']['server'].update(host='127.0.0.1', port=port, auto=False)
    conf = tmp_path / 'conf'
    conf.mkdir()
    (conf / 'basic.json').write_text(json.dumps(config), encoding='utf-8')
    (conf / 'account.json').write_text('{"account": []}', encoding='utf-8')
    authAPI.write_record(conf / 'webui_auth.json', authAPI.password_record(FIXTURE_PASSWORD))
    plugin = tmp_path / 'plugin' / 'app' / 'save_probe'
    plugin.mkdir(parents=True)
    (plugin / 'app.json').write_text(json.dumps({
        'name': 'save_probe', 'namespace': 'save_probe', 'priority': 30000,
        'support': [{'sdk': 'all', 'platform': 'all', 'model': 'all'}],
    }), encoding='utf-8')
    (plugin / '__init__.py').write_text('from . import main\n', encoding='utf-8')
    (plugin / 'main.py').write_text(
        'import time\nfrom pathlib import Path\n'
        'class Event:\n'
        '    @staticmethod\n'
        '    def save(plugin_event, Proc):\n'
        '        time.sleep(2)\n'
        '        Path("save-complete").write_text("saved", encoding="utf-8")\n', encoding='utf-8',
    )
    log = (tmp_path / 'instance.log').open('wb')
    process = subprocess.Popen(
        [sys.executable, str(ROOT / 'main.py'), '--booter', '--no-gui'], cwd=tmp_path,
        env=dict(os.environ, PYTHONIOENCODING='utf-8'), stdout=log, stderr=subprocess.STDOUT,
    )
    url = 'http://127.0.0.1:%d' % port
    deadline = time.monotonic() + 30
    while True:
        if process.poll() is not None:
            log.close()
            pytest.fail((tmp_path / 'instance.log').read_text(encoding='utf-8', errors='replace'))
        try:
            health = requests.get(url + '/api/health', timeout=1)
            if health.ok:
                break
        except requests.RequestException:
            pass
        if time.monotonic() >= deadline:
            process.terminate()
            log.close()
            pytest.fail('Isolated WebUI did not start')
        time.sleep(0.1)
    try:
        _wait_instance_ready(url, tmp_path / 'instance.log')
        yield process, url, tmp_path
    finally:
        try:
            token = requests.post(url + '/api/login', json={'password': FIXTURE_PASSWORD}, timeout=3).json()
            requests.post(url + '/api/exit', headers={'X-Auth-Token': token['browser_token']}, timeout=3)
            process.wait(timeout=10)
        except (requests.RequestException, ValueError, KeyError, subprocess.TimeoutExpired):
            if process.poll() is None:
                owner = psutil.Process(process.pid)
                owned = owner.children(recursive=True) + [owner]
                for child in owned:
                    try:
                        child.terminate()
                    except psutil.NoSuchProcess:
                        pass
                _, alive = psutil.wait_procs(owned, timeout=3)
                for child in alive:
                    child.kill()
        log.close()


@pytest.fixture
def browser(live_instance, chrome_session):
    driver = chrome_session.prepare(live_instance[1])
    driver.get(live_instance[1])
    login_ui(driver, FIXTURE_PASSWORD)
    yield driver


def test_restart_confirmation_cancel_and_actual_recovery(browser, live_instance):
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support import expected_conditions as ec
    from selenium.webdriver.support.ui import WebDriverWait

    process, url, root = live_instance
    wait = WebDriverWait(browser, 30, ignored_exceptions=(requests.Timeout, requests.ConnectionError))

    def instance_id(_):
        response = requests.get(url + '/api/health', timeout=3)
        response.raise_for_status()
        identity = response.json()['instance_id']
        assert identity
        return identity

    status = browser.execute_script('return state.instance')
    assert status['save_timeout'] == 300
    assert status['recovery_timeout'] == OlivOS.bootAPI.bootLifecycleAPI.booter._READY_TIMEOUT
    first = wait.until(instance_id)
    button = wait.until(ec.element_to_be_clickable((By.ID, 'dashboard-restart')))
    button.click()
    prompt = wait.until(ec.alert_is_present())
    assert '所有账号和插件将短暂停止' in prompt.text
    prompt.dismiss()
    # 只重试短暂的网络故障，取消后的首个有效响应必须仍是原实例。
    assert wait.until(instance_id) == first
    assert not (root / 'save-complete').exists()
    browser.find_element(By.ID, 'dashboard-restart').click()
    wait.until(ec.alert_is_present()).accept()
    # 停机期间先退回登录页并禁用表单，等新实例就绪后切换为绿色恢复提示并重新启用表单。
    wait.until(lambda driver: driver.execute_script(
        'return !document.getElementById("login").hidden && '
        'document.getElementById("login-error").dataset.kind === "success" && '
        '!document.getElementById("token").disabled'
    ))
    assert browser.execute_script('return document.getElementById("login-error").getAttribute("role")') == 'status'
    wait.until(lambda driver: instance_id(driver) != first)
    assert process.poll() is None
    assert (root / 'save-complete').read_text(encoding='utf-8') == 'saved'
    login_ui(browser, FIXTURE_PASSWORD)
    wait.until(ec.element_to_be_clickable((By.ID, 'dashboard-restart')))
    cores = [child for child in psutil.Process(process.pid).children()
             if str(ROOT / 'main.py') in child.cmdline()]
    assert len(cores) == 1
    assert cores[0].cmdline().count('--noblock') == 1
    browser.save_screenshot(str(root / 'restart-recovered.png'))


@pytest.mark.parametrize('health_id,kind', [('new', 'success'), ('old', 'error')])
def test_auth_expiry_distinguishes_restart_recovery_from_other_warnings(browser, health_id, kind):
    result = browser.execute_async_script('''
        const healthId = arguments[0], done = arguments[arguments.length - 1];
        const realFetch = window.fetch;
        state.actions.restart = {cancelled: false, instanceId: 'old', authGeneration: state.authGeneration,
          timer: null, page: state.page};
        window.fetch = async path => path === '/api/health'
          ? {ok: true, json: async () => ({instance_id: healthId})}
          : {ok: false, status: 401, json: async () => ({error: 'fixture expired'})};
        (async () => {
          try {
            await api('/api/status');
          } catch (error) {
            done({handled: error.authHandled, kind: document.getElementById('login-error').dataset.kind,
              text: document.getElementById('login-error').textContent,
              loginVisible: !document.getElementById('login').hidden});
          } finally {
            window.fetch = realFetch;
            clearAction('restart');
          }
        })();
    ''', health_id)
    assert result == {
        'handled': True, 'kind': kind, 'text': 'OlivOS 已恢复，请重新登录。' if kind == 'success' else '',
        'loginVisible': True,
    }


def test_old_auth_failure_health_check_cannot_reset_a_new_login(browser):
    result = browser.execute_async_script('''
        const done = arguments[arguments.length - 1], realFetch = window.fetch;
        let answer;
        state.actions.restart = {cancelled: false, instanceId: 'old', authGeneration: state.authGeneration,
          timer: null, page: state.page};
        window.fetch = path => path === '/api/health' ? new Promise(resolve => {answer = resolve;})
          : Promise.resolve({ok: false, status: 401, json: async () => ({error: 'fixture expired'})});
        const checking = api('/api/status').catch(error => error);
        setTimeout(() => {
          clearAction('restart');
          state.authGeneration++;
          answer({ok: true, json: async () => ({instance_id: 'new'})});
          checking.then(error => {
            window.fetch = realFetch;
            done({obsolete: error.authObsolete, loginVisible: !document.getElementById('login').hidden});
          });
        }, 0);
    ''')
    assert result == {'obsolete': True, 'loginVisible': False}


def test_restart_wait_survives_saves_longer_than_ninety_seconds(browser):
    result = browser.execute_async_script('''
        const done = arguments[arguments.length - 1];
        const realApi = api, realFetch = window.fetch, realTimer = window.setTimeout;
        const clockDescriptor = Object.getOwnPropertyDescriptor(performance, 'now');
        const timers = [];
        let clock = 0, checks = 0;
        Object.defineProperty(performance, 'now', {configurable: true, value: () => clock});
        api = async () => ({started_at: 123, save_timeout: 300, recovery_timeout: 150});
        window.fetch = async () => ({ok: true, json: async () => ({instance_id: ++checks < 2 ? 'old' : 'new'})});
        window.setTimeout = (callback, delay, ...args) => {
          if (delay === 90000) {timers.push(callback); return null;}
          if (delay === 1000) return realTimer(() => {clock += 100000; callback();}, 0);
          return realTimer(callback, delay, ...args);
        };
        state.instance = {instance_id: 'old', restart_supported: true, ready: true};
        (async () => {
          try {
            await runAction('restart', '/api/restart', 'restart fixture');
            for (const callback of timers) callback();
            await new Promise(resolve => realTimer(resolve, 100));
            done({timers: timers.length, checks, loginVisible: !document.getElementById('login').hidden,
              kind: document.getElementById('login-error').dataset.kind});
          } finally {
            clearAction('restart');
            api = realApi;
            window.fetch = realFetch;
            window.setTimeout = realTimer;
            if (clockDescriptor) Object.defineProperty(performance, 'now', clockDescriptor);
            else delete performance.now;
          }
        })();
    ''')
    assert result == {'timers': 0, 'checks': 2, 'loginVisible': True, 'kind': 'success'}


@pytest.mark.parametrize('recovery_seconds', [2, 5])
def test_restart_wait_times_out_after_instance_stays_unavailable(browser, recovery_seconds):
    result = browser.execute_async_script('''
        const recoverySeconds = arguments[0], done = arguments[arguments.length - 1];
        const realFetch = window.fetch, realTimer = window.setTimeout;
        const clockDescriptor = Object.getOwnPropertyDescriptor(performance, 'now');
        let clock = 0, checks = 0;
        Object.defineProperty(performance, 'now', {configurable: true, value: () => clock});
        window.fetch = async () => {
          checks++;
          if (checks > 1) throw new Error('fixture offline');
          return {ok: true, json: async () => ({instance_id: 'old'})};
        };
        window.setTimeout = (callback, delay, ...args) => delay === 1000
          ? realTimer(() => {clock += 1000; callback();}, 0) : realTimer(callback, delay, ...args);
        const pending = {cancelled: false, instanceId: 'old', authGeneration: state.authGeneration,
          timer: null, page: state.page, saveTimeout: 300000, recoveryTimeout: recoverySeconds * 1000};
        state.actions.restart = pending;
        (async () => {
          try {
            await watchInstanceRestart(pending);
            done({checks, cleared: state.actions.restart === null, cancelled: pending.cancelled,
              loginVisible: !document.getElementById('login').hidden,
              tokenDisabled: document.getElementById('token').disabled,
              kind: document.getElementById('login-error').dataset.kind});
          } finally {
            clearAction('restart');
            window.fetch = realFetch;
            window.setTimeout = realTimer;
            if (clockDescriptor) Object.defineProperty(performance, 'now', clockDescriptor);
            else delete performance.now;
          }
        })();
    ''', recovery_seconds)
    assert result == {
        'checks': recovery_seconds + 1, 'cleared': True, 'cancelled': True,
        'loginVisible': True, 'tokenDisabled': False, 'kind': 'error',
    }


@pytest.mark.parametrize('save_seconds,recovery_seconds', [(3, 2), (7, 3)])
def test_restart_wait_uses_save_and_recovery_budgets_before_first_health_reply(
    browser, save_seconds, recovery_seconds
):
    result = browser.execute_async_script('''
        const saveSeconds = arguments[0], recoverySeconds = arguments[1], done = arguments[arguments.length - 1];
        const realApi = api, realFetch = window.fetch, realTimer = window.setTimeout;
        const clockDescriptor = Object.getOwnPropertyDescriptor(performance, 'now');
        let clock = 0, checks = 0;
        Object.defineProperty(performance, 'now', {configurable: true, value: () => clock});
        api = async () => ({started_at: 123, save_timeout: saveSeconds, recovery_timeout: recoverySeconds});
        window.fetch = async () => {checks++; throw new Error('fixture offline');};
        window.setTimeout = (callback, delay, ...args) => delay === 1000
          ? realTimer(() => {clock += 1000; callback();}, 0) : realTimer(callback, delay, ...args);
        state.instance = {instance_id: 'old', restart_supported: true, ready: true};
        (async () => {
          try {
            await runAction('restart', '/api/restart', 'restart fixture');
            const pending = state.actions.restart;
            for (let i = 0; i < 200 && state.actions.restart; i++) {
              await new Promise(resolve => realTimer(resolve, 5));
            }
            done({checks, cancelled: pending.cancelled, cleared: state.actions.restart === null,
              saveTimeout: pending.saveTimeout, recoveryTimeout: pending.recoveryTimeout});
          } finally {
            clearAction('restart');
            api = realApi;
            window.fetch = realFetch;
            window.setTimeout = realTimer;
            if (clockDescriptor) Object.defineProperty(performance, 'now', clockDescriptor);
            else delete performance.now;
          }
        })();
    ''', save_seconds, recovery_seconds)
    assert result == {'checks': save_seconds + recovery_seconds, 'cancelled': True, 'cleared': True,
                      'saveTimeout': save_seconds * 1000, 'recoveryTimeout': recovery_seconds * 1000}


def test_old_restart_watch_cannot_log_out_a_new_login(browser):
    result = browser.execute_async_script('''
        const done = arguments[arguments.length - 1], realFetch = window.fetch;
        const old = {cancelled: false, instanceId: 'old', authGeneration: state.authGeneration, timer: null,
          saveTimeout: 300000, recoveryTimeout: 7000};
        state.actions.restart = old;
        let onHealthRequest;
        const healthRequest = new Promise(resolve => { onHealthRequest = resolve; });
        window.fetch = (path, options) => path === '/api/health'
          ? new Promise(resolve => onHealthRequest(resolve))
          : realFetch(path, options);
        (async () => {
          try {
            const watching = watchInstanceRestart(old);
            // 等旧监视请求真正发出，再切换会话并返回迟到的响应。
            const answer = await Promise.race([healthRequest, watching.then(() => {
              throw new Error('Restart watcher ended before sending its health request');
            })]);
            clearAction('restart');
            state.authGeneration += 1;
            answer({ok: true, json: async () => ({instance_id: 'new'})});
            await watching;
            return {cancelled: old.cancelled, loginVisible: !document.getElementById('login').hidden};
          } finally {
            window.fetch = realFetch;
          }
        })().then(done, error => done({error: String(error)}));
    ''')
    assert result == {'cancelled': True, 'loginVisible': False}
