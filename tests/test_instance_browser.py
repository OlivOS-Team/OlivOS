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
from webui_test_support import ChromeSession, FIXTURE_PASSWORD, login_ui


pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(not os.environ.get('OLIVOS_WEBUI_BROWSER'), reason='Set OLIVOS_WEBUI_BROWSER=1 to run Chrome'),
]
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(params=['threading', 'processing'])
def live_instance(tmp_path, request):
    config = copy.deepcopy(OlivOS.bootDataAPI.default_Conf)
    config['system'].update(init=['OlivOS_logger', 'OlivOS_account_config', 'OlivOS_plugin', 'OlivOS_webUI'],
                            proc_mode=request.param, event={}, type_event={}, interval=0.01)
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
def browser(tmp_path, live_instance):
    session = ChromeSession(tmp_path / 'chrome')
    driver = session.open()
    driver.get(live_instance[1])
    login_ui(driver, FIXTURE_PASSWORD)
    yield driver
    session.close()


def test_restart_confirmation_cancel_and_actual_recovery(browser, live_instance):
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support import expected_conditions as ec
    from selenium.webdriver.support.ui import WebDriverWait

    process, url, root = live_instance
    wait = WebDriverWait(browser, 30)
    first = requests.get(url + '/api/health', timeout=3).json()['instance_id']
    button = wait.until(ec.element_to_be_clickable((By.ID, 'dashboard-restart')))
    button.click()
    prompt = wait.until(ec.alert_is_present())
    assert '所有账号和插件将短暂停止' in prompt.text
    prompt.dismiss()
    assert requests.get(url + '/api/health', timeout=3).json()['instance_id'] == first
    assert not (root / 'save-complete').exists()
    browser.find_element(By.ID, 'dashboard-restart').click()
    wait.until(ec.alert_is_present()).accept()
    wait.until(lambda driver: driver.execute_script('return !document.getElementById("login").hidden'))
    assert browser.execute_script('return document.getElementById("login-error").dataset.kind') == 'success'
    assert browser.execute_script('return document.getElementById("login-error").getAttribute("role")') == 'status'
    wait.until(lambda _: requests.get(url + '/api/health', timeout=3).json()['instance_id'] != first)
    assert process.poll() is None
    assert (root / 'save-complete').read_text(encoding='utf-8') == 'saved'
    login_ui(browser, FIXTURE_PASSWORD)
    wait.until(ec.element_to_be_clickable((By.ID, 'dashboard-restart')))
    cores = [child for child in psutil.Process(process.pid).children()
             if str(ROOT / 'main.py') in child.cmdline()]
    assert len(cores) == 1
    assert cores[0].cmdline().count('--noblock') == 1
    browser.save_screenshot(str(root / 'restart-recovered.png'))


def test_old_restart_watch_cannot_log_out_a_new_login(browser):
    result = browser.execute_async_script('''
        const done = arguments[arguments.length - 1];
        const old = {cancelled: false, instanceId: 'old', authGeneration: state.authGeneration, timer: null};
        state.actions.restart = old;
        const realFetch = window.fetch;
        let answer;
        window.fetch = () => new Promise(resolve => { answer = resolve; });
        const watching = watchInstanceRestart(old);
        setTimeout(() => {
          clearAction('restart');
          state.authGeneration += 1;
          if (answer) answer({ok: true, json: async () => ({instance_id: 'new'})});
          watching.then(() => {
            window.fetch = realFetch;
            done({cancelled: old.cancelled, loginVisible: !document.getElementById('login').hidden});
          });
        }, 1300);
    ''')
    assert result == {'cancelled': True, 'loginVisible': False}
