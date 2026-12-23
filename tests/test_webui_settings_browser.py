"""真实浏览器验证 WebUI 设置中心、Raw JSON 编辑器、重启恢复与 12 套主题布局。"""

import copy
import json
import queue
import re
import threading
from types import SimpleNamespace

import pytest

from OlivOS.core.boot import bootDataAPI
from webui_test_support import login_ui, make_host

EXPECTED_IDS = (
    'classic',
    'olivos-avant-garde',
    'fluent',
    'olivos-tech',
    'olivos-neo-brutalism',
    'dashboard',
    'console',
    'dense-ai',
    'dense-ai-plus',
    'tactical-terminal',
    'prts',
    'metro',
)


@pytest.fixture
def settings_host(tmp_path):
    host = make_host(
        root_path=tmp_path,
        rx_queue=queue.Queue(),
        control_queue=queue.Queue(),
        boot_config=copy.deepcopy(bootDataAPI._DEFAULT_CONF_SNAPSHOT),
        server_conf={'host': '127.0.0.1', 'port': 0},
    )
    stopped = threading.Event()

    def bus():
        while not stopped.is_set():
            try:
                packet = host.Proc_info.control_queue.get(timeout=0.1)
            except queue.Empty:
                continue
            if packet.action == 'webui_accounts':
                host.commit_accounts(packet.key['request_id'], {})

    workers = [threading.Thread(target=target, daemon=True) for target in (host.run, bus)]
    for worker in workers:
        worker.start()
    try:
        assert host.ready.wait(5) and host.error is None
        basic_conf = copy.deepcopy(bootDataAPI._DEFAULT_CONF_SNAPSHOT)
        basic_conf['models']['OlivOS_webUI']['server']['port'] = 0
        basic_path = tmp_path / 'conf/basic.json'
        basic_path.parent.mkdir(parents=True, exist_ok=True)
        basic_path.write_text(json.dumps(basic_conf), encoding='utf-8')
        host.boot_config['models']['OlivOS_webUI']['server']['port'] = 0
        yield host
    finally:
        stopped.set()
        host.on_terminate()
        for worker in workers:
            worker.join(timeout=5)


@pytest.fixture
def browser(settings_host, chrome_session):
    from selenium.common.exceptions import StaleElementReferenceException
    from selenium.webdriver.common.action_chains import ActionChains
    from selenium.webdriver.common.by import By
    from selenium.webdriver.common.keys import Keys
    from selenium.webdriver.support.ui import Select, WebDriverWait

    url = f"http://127.0.0.1:{settings_host.config['port']}"
    driver = chrome_session.prepare(url)
    wait = WebDriverWait(driver, 10)

    def locate(selector):
        return driver.find_element(By.CSS_SELECTOR, selector)

    def plain_text_keys(keys):
        return all(
            isinstance(key, str) and all(
                not ('\ue000' <= char <= '\ue05f') for char in key)
            for key in keys
        )

    def restore_field_value(selector, value):
        driver.execute_script('''
            const node = document.querySelector(arguments[0]);
            const proto = node.tagName === 'TEXTAREA'
              ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
            const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
            setter.call(node, arguments[1]);
            node.dispatchEvent(new Event('input', {bubbles: true}));
            node.dispatchEvent(new Event('change', {bubbles: true}));
        ''', selector, value)

    class Element:
        """按选择器重新定位的元素包装，避免轮询刷新后句柄失效。"""

        def __init__(self, selector):
            self.selector = selector

        def raw(self):
            return locate(self.selector)

        def _retry(self, action):
            def attempt(_):
                try:
                    return True, action(self.raw())
                except StaleElementReferenceException:
                    return False
            return wait.until(attempt, '元素在刷新中持续失效：' + self.selector)[1]

        @property
        def text(self):
            return self._retry(lambda element: element.text)

        def get_attribute(self, name):
            return self._retry(lambda element: element.get_attribute(name))

        def is_displayed(self):
            return self._retry(lambda element: element.is_displayed())

        def is_enabled(self):
            return self._retry(lambda element: element.is_enabled())

        def is_selected(self):
            return self._retry(lambda element: element.is_selected())

        def click(self):
            click(self.selector)

        def send_keys(self, *keys):
            text_only = plain_text_keys(keys)
            initial_value = None
            attempted = False

            def attempt(_):
                nonlocal initial_value, attempted
                try:
                    field = self.raw()
                    tag = field.tag_name.lower()
                    if text_only and tag in ('input', 'textarea'):
                        if initial_value is None:
                            initial_value = field.get_attribute('value') or ''
                        elif attempted:
                            restore_field_value(self.selector, initial_value)
                    attempted = True
                    field.send_keys(*keys)
                    return True
                except StaleElementReferenceException:
                    return False
            wait.until(attempt)

        def __repr__(self):
            return f'Element({self.selector!r})'

    def find(selector):
        return Element(selector)

    def click(selector):
        def click_when_ready(_):
            try:
                element = locate(selector)
                if not (element.is_displayed() and element.is_enabled()):
                    return False
                element.click()
            except StaleElementReferenceException:
                return False
            return True
        wait.until(click_when_ready)

    def hover(selector):
        def hover_when_ready(_):
            try:
                element = locate(selector)
                if not element.is_displayed():
                    return False
                driver.execute_script(
                    'document.querySelector(arguments[0]).scrollIntoView({block: "center"});',
                    selector,
                )
                ActionChains(driver).move_to_element(element).perform()
            except StaleElementReferenceException:
                return False
            return True
        wait.until(hover_when_ready)

    def press(selector):
        def press_when_ready(_):
            try:
                element = locate(selector)
                if not element.is_displayed():
                    return False
                ActionChains(driver).click_and_hold(element).perform()
            except StaleElementReferenceException:
                return False
            return True
        wait.until(press_when_ready)

    def release():
        ActionChains(driver).release().perform()

    def text(selector):
        return find(selector).text

    def attribute(selector, name):
        return find(selector).get_attribute(name)

    def select_value(selector, value):
        def attempt(_):
            try:
                element = locate(selector)
                if not (element.is_displayed() and element.is_enabled()):
                    return False
                Select(element).select_by_value(value)
            except StaleElementReferenceException:
                return False
            return True
        wait.until(attempt)

    def set_value(selector, value):
        def attempt(_):
            try:
                element = locate(selector)
                if not (element.is_displayed() and element.is_enabled()):
                    return False
                restore_field_value(selector, value)
            except StaleElementReferenceException:
                return False
            return True
        wait.until(attempt)

    def replace_keys(selector, value):
        find(selector).click()
        find(selector).send_keys(Keys.CONTROL, 'a', Keys.NULL, value)

    def open_sidebar():
        if not driver.execute_script(
                'return matchMedia("(max-width: 800px), (orientation: portrait)").matches'):
            return
        if driver.execute_script(
                "return document.getElementById('shell').dataset.sidebarOpen === 'true'"):
            return
        click('#sidebar-toggle')
        wait.until(lambda _: driver.execute_script('''
            const sidebar = document.getElementById('sidebar');
            return document.getElementById('shell').dataset.sidebarOpen === 'true' &&
              sidebar.getBoundingClientRect().left >= -1 &&
              sidebar.getAnimations().every(animation => animation.playState === 'finished');
        '''))

    driver.get(url)
    login_ui(driver, settings_host.test_password)
    yield SimpleNamespace(
        driver=driver,
        wait=wait,
        find=find,
        click=click,
        hover=hover,
        press=press,
        release=release,
        text=text,
        attribute=attribute,
        select_value=select_value,
        set_value=set_value,
        replace_keys=replace_keys,
        open_sidebar=open_sidebar,
        host=settings_host,
    )


def set_viewport(browser, width, height, *, mobile_device=False):
    """切换视口，并等侧边栏完成移动端/桌面端模式同步。"""
    driver = browser.driver
    mobile = width <= 800 or height > width
    driver.execute_cdp_cmd('Emulation.setDeviceMetricsOverride', {
        'width': width, 'height': height, 'deviceScaleFactor': 1, 'mobile': mobile_device,
    })
    browser.wait.until(lambda _: driver.execute_script('''
        const mobile = matchMedia('(max-width: 800px), (orientation: portrait)').matches;
        const sidebar = document.getElementById('sidebar');
        const synced = mobile
            ? sidebar.getAttribute('aria-hidden') === 'true'
            : !sidebar.hasAttribute('aria-hidden');
        return mobile === arguments[0] && synced &&
            sidebar.getAnimations().every(animation => animation.playState === 'finished');
    ''', mobile))


def open_settings(browser):
    browser.open_sidebar()
    browser.click('[data-page="settings"]')
    browser.wait.until(lambda _: browser.driver.execute_script(
        "return state.page === 'settings' && Boolean(state.settings.data) && !state.settings.loading"))
    browser.wait.until(lambda _: browser.driver.execute_script(
        "return document.getElementById('settings-mode-switch').classList.contains('has-seg-indicator')"))


def open_raw_mode(browser):
    open_settings(browser)
    browser.click('#settings-tab-raw')
    browser.wait.until(lambda _: browser.driver.execute_script(
        "return state.settings.mode === 'raw' && state.settings.raw.loaded && !state.settings.raw.loading"))


def set_raw_text(browser, raw_text):
    browser.driver.execute_script('''
        const area = document.getElementById('settings-raw-textarea');
        const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
        setter.call(area, arguments[0]);
        area.dispatchEvent(new Event('input', {bubbles: true}));
    ''', raw_text)


def patch_file(browser):
    return browser.host.root / 'conf/config.json'


def backup_file(browser):
    return browser.host.root / 'conf/config.json.webui-backup'


def wait_dialog_open(browser, dialog_id):
    browser.wait.until(lambda _: browser.driver.execute_script(
        'return Boolean(document.getElementById(arguments[0])?.open)', dialog_id))


def wait_dialog_closed(browser, dialog_id):
    browser.wait.until(lambda _: browser.driver.execute_script(
        'return !document.getElementById(arguments[0])?.open', dialog_id))


def wait_settings_idle(browser):
    browser.wait.until(lambda _: browser.driver.execute_script(
        'return !state.settings.saving && !state.settings.loading'))


@pytest.mark.browser
def test_settings_mode_switch_indicator_slides_and_supports_keyboard(browser):
    from selenium.webdriver.common.keys import Keys

    driver = browser.driver
    driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
        'features': [{'name': 'prefers-reduced-motion', 'value': 'no-preference'}],
    })
    open_settings(browser)

    def indicator():
        return driver.execute_script('''
            const group = document.getElementById('settings-mode-switch');
            const matrix = new DOMMatrixReadOnly(getComputedStyle(group, '::before').transform);
            return { x: matrix.m41, styleX: parseFloat(group.style.getPropertyValue('--seg-x')) };
        ''')

    def tab_left(tab_id):
        return driver.execute_script('return document.getElementById(arguments[0]).offsetLeft', tab_id)

    assert browser.attribute('#settings-tab-form', 'aria-selected') == 'true'
    assert browser.attribute('#settings-tab-raw', 'aria-selected') == 'false'
    initial_target = tab_left('settings-tab-form')
    browser.wait.until(lambda _: abs(indicator()['x'] - initial_target) < 1)

    for tab_id, expected_mode in (('settings-tab-raw', 'raw'), ('settings-tab-form', 'form')):
        start = indicator()['x']
        driver.execute_script('''
            const group = document.getElementById('settings-mode-switch');
            const probeState = { runs: 0, starts: 0, cancels: 0, ends: 0, snapped: false };
            const onEvent = (kind) => (event) => {
              if (event.target === group && event.pseudoElement === '::before'
                  && event.propertyName === 'transform') probeState[kind] += 1;
            };
            const listeners = [
              ['transitionrun', onEvent('runs')],
              ['transitionstart', onEvent('starts')],
              ['transitioncancel', onEvent('cancels')],
              ['transitionend', onEvent('ends')],
            ];
            for (const [name, handler] of listeners) group.addEventListener(name, handler);
            const origAdd = group.classList.add;
            group.classList.add = function(...tokens) {
              if (tokens.includes('seg-no-anim')) probeState.snapped = true;
              return origAdd.apply(this, tokens);
            };
            window.__settingsSlideProbe = {
              state: probeState,
              cleanup() {
                for (const [name, handler] of listeners) group.removeEventListener(name, handler);
                delete group.classList.add;
                delete window.__settingsSlideProbe;
              },
            };
        ''')
        try:
            browser.click('#' + tab_id)
            target = tab_left(tab_id)
            browser.wait.until(lambda _, mode=expected_mode: driver.execute_script(
                'return state.settings.mode === arguments[0] && '
                '(arguments[0] === "raw" ? state.settings.raw.loaded && !state.settings.raw.loading '
                ': !state.settings.loading)', mode))
            browser.wait.until(lambda _, tgt=target: abs(indicator()['x'] - tgt) < 1)
            end = indicator()
            probe = driver.execute_script('return window.__settingsSlideProbe.state')
        finally:
            driver.execute_script(
                'if (window.__settingsSlideProbe) window.__settingsSlideProbe.cleanup()')
        assert abs(end['styleX'] - target) < 1 and abs(end['x'] - target) < 1, (tab_id, end, target)
        if abs(target - start) > 4:
            # 改用 transition 事件与 seg-no-anim 拦截，避免固定短 sleep 在慢速 CI 下采样失真。
            assert not probe['snapped'], (tab_id, start, target, probe)
            assert probe['cancels'] == 0, (tab_id, start, target, probe)
            assert probe['runs'] > 0 or probe['starts'] > 0 or probe['ends'] > 0, (
                tab_id, start, target, probe,
            )

    browser.find('#settings-tab-form').send_keys(Keys.ARROW_RIGHT)
    browser.wait.until(lambda _: driver.execute_script(
        'return state.settings.mode === "raw" && state.settings.raw.loaded && !state.settings.raw.loading'))
    assert browser.attribute('#settings-tab-raw', 'aria-selected') == 'true'
    assert browser.attribute('#settings-tab-form', 'aria-selected') == 'false'
    assert driver.execute_script('return document.activeElement?.id') == 'settings-tab-raw'
    assert browser.find('#settings-pane-raw').is_displayed()

    browser.find('#settings-tab-raw').send_keys(Keys.ARROW_LEFT)
    browser.wait.until(lambda _: driver.execute_script(
        'return state.settings.mode === "form" && !state.settings.loading'))
    assert browser.attribute('#settings-tab-form', 'aria-selected') == 'true'
    assert browser.attribute('#settings-tab-raw', 'aria-selected') == 'false'
    assert driver.execute_script('return document.activeElement?.id') == 'settings-tab-form'
    assert browser.find('#settings-pane-form').is_displayed()


@pytest.mark.browser
def test_public_access_wizard_requires_ack_then_persists_with_restart_banner(browser):
    open_settings(browser)
    radios = browser.driver.execute_script(
        "return [...document.querySelectorAll('input[name=\"settings-webui-host-mode\"]')].map(el => el.value)")
    assert radios == ['loopback', 'all', 'custom']
    assert not browser.find('#settings-non-loopback-wizard').is_displayed()

    browser.click('input[name="settings-webui-host-mode"][value="all"]')
    browser.wait.until(lambda _: browser.find('#settings-non-loopback-wizard').is_displayed())
    expected_addrs = browser.driver.execute_script(
        'return state.settings.data.network?.addresses || []')
    port = browser.driver.execute_script("return state.settings.data.items['webui.port'].effective")
    assert browser.driver.execute_script(
        "return [...document.querySelectorAll('#settings-lan-urls code')].map(el => el.textContent)") == []
    assert browser.find('#settings-lan-urls p').is_displayed()
    browser.set_value('#settings-webui-port', str(port))
    rendered_urls = browser.driver.execute_script(
        "return [...document.querySelectorAll('#settings-lan-urls code')].map(el => el.textContent)")
    assert rendered_urls == [
        f'http://[{addr}]:{port}' if ':' in addr else f'http://{addr}:{port}'
        for addr in expected_addrs
    ]
    if not expected_addrs:
        assert browser.find('#settings-lan-urls p').is_displayed()
    browser.set_value('#settings-webui-port', '0')

    # 未勾选风险确认时必须弹窗拦截，取消后不写入 conf/config.json
    browser.click('#settings-save-bar')
    wait_dialog_open(browser, 'settings-confirm-dialog')
    assert browser.find('#settings-confirm-checks input[data-confirm-flag="confirm_non_loopback"]').is_displayed()
    assert not browser.find('#settings-confirm-submit').is_enabled()
    browser.click('#settings-confirm-cancel')
    wait_dialog_closed(browser, 'settings-confirm-dialog')
    assert not patch_file(browser).exists()

    # 勾选向导风险确认后保存；后端仍要求 confirm_warnings，确认后落盘并展示待重启横幅
    browser.click('#settings-non-loopback-ack')
    browser.click('#settings-save-bar')
    wait_dialog_open(browser, 'settings-confirm-dialog')
    warning_check = '#settings-confirm-checks input[data-confirm-flag="confirm_warnings"]'
    assert browser.find(warning_check).is_displayed()
    assert not browser.find('#settings-confirm-submit').is_enabled()
    browser.click(warning_check)
    assert browser.find('#settings-confirm-submit').is_enabled()
    browser.click('#settings-confirm-submit')
    wait_dialog_closed(browser, 'settings-confirm-dialog')
    wait_settings_idle(browser)
    browser.wait.until(lambda _: browser.find('#settings-restart-banner').is_displayed())

    saved = json.loads(patch_file(browser).read_text(encoding='utf-8'))
    assert saved['models']['OlivOS_webUI']['server']['host'] == '0.0.0.0'
    assert 'webui.host' in browser.text('#settings-restart-keys')
    assert browser.find('#settings-webui-card-badge').is_displayed()
    assert browser.text('#settings-webui-card-badge') == '需重启生效'


@pytest.mark.browser
def test_ingress_url_previews_and_cert_details_disclosure(browser):
    open_settings(browser)
    browser.set_value('#settings-onebot-host', '0.0.0.0')
    browser.set_value('#settings-onebot-port', '56789')
    assert browser.text('#settings-preview-onebot-url') == 'http://0.0.0.0:56789/OlivOSMsgApi'

    browser.set_value('#settings-webhook-host', '127.0.0.1')
    browser.set_value('#settings-webhook-port', '9090')
    browser.set_value('#settings-webhook-xpath', '/customHook/')
    assert browser.text('#settings-preview-webhook-url') == 'http://127.0.0.1:9090/customHook/{AppID}'

    assert browser.driver.execute_script(
        "return document.querySelector('.settings-cert-details').open") is False
    browser.driver.execute_script(
        "document.querySelector('.settings-cert-details > summary').scrollIntoView({block: 'center'})")
    browser.click('.settings-cert-details > summary')
    browser.wait.until(lambda _: browser.driver.execute_script(
        "return document.querySelector('.settings-cert-details').open"))
    for field_id in ('#settings-webhook-certdir', '#settings-webhook-cert', '#settings-webhook-key'):
        assert browser.find(field_id).is_displayed()
        rect = browser.driver.execute_script(
            'const r = document.querySelector(arguments[0]).getBoundingClientRect(); '
            'return {w: r.width, h: r.height};', field_id)
        assert rect['w'] > 0 and rect['h'] > 0


@pytest.mark.browser
def test_browser_language_switch_does_not_modify_config_file(browser):
    open_settings(browser)
    browser.select_value('#settings-browser-language', 'en-US')
    browser.wait.until(lambda _: browser.driver.execute_script(
        "return document.documentElement.lang === 'en-US'"))
    assert browser.driver.execute_script(
        "return localStorage.getItem('olivos.webui.language')") == 'en-US'
    assert browser.text('#settings-tab-form') == 'Common settings'
    assert not patch_file(browser).exists()

    browser.select_value('#settings-browser-language', 'zh-CN')
    browser.wait.until(lambda _: browser.driver.execute_script(
        "return document.documentElement.lang === 'zh-CN'"))
    assert browser.text('#settings-tab-form') == '常用设置'
    assert not patch_file(browser).exists()


@pytest.mark.browser
def test_system_language_persists_with_pending_restart_badge(browser):
    open_settings(browser)
    browser.select_value('#settings-system-language', 'en-US')
    browser.click('#settings-save-bar')
    wait_settings_idle(browser)
    browser.wait.until(lambda _: browser.find('#settings-restart-banner').is_displayed())

    saved = json.loads(patch_file(browser).read_text(encoding='utf-8'))
    assert saved['system']['language'] == 'en-US'
    assert browser.text('#settings-meta-system-language .settings-status-pending') == '需重启生效'
    assert 'system.language' in browser.text('#settings-restart-keys')


@pytest.mark.browser
def test_env_override_system_language_disables_control_and_shows_badge(browser, monkeypatch):
    monkeypatch.setenv('OLIVOS_LANGUAGE', 'en-US')
    open_settings(browser)
    assert not browser.find('#settings-system-language').is_enabled()
    assert browser.text('#settings-meta-system-language .settings-status-env') == '已被 OLIVOS_LANGUAGE 覆盖'
    assert not browser.find('#settings-restart-banner').is_displayed()


@pytest.mark.browser
@pytest.mark.parametrize('env_name,env_val,persisted_key,persisted_val,control_selectors,meta_selector', [
    (
        'OLIVOS_WEBUI_HOST',
        '127.0.0.1',
        'host',
        '0.0.0.0',
        (
            'input[name="settings-webui-host-mode"][value="loopback"]',
            'input[name="settings-webui-host-mode"][value="all"]',
            'input[name="settings-webui-host-mode"][value="custom"]',
            '#settings-webui-custom-host',
        ),
        '#settings-meta-webui-host',
    ),
    (
        'OLIVOS_WEBUI_PORT',
        '25555',
        'port',
        26666,
        ('#settings-webui-port',),
        '#settings-meta-webui-port',
    ),
])
def test_env_override_disables_webui_inputs_without_pending_restart(
    browser, monkeypatch, env_name, env_val, persisted_key, persisted_val, control_selectors, meta_selector,
):
    patch_path = patch_file(browser)
    patch_path.parent.mkdir(parents=True, exist_ok=True)
    server_patch = {'host': '127.0.0.1', 'port': browser.host.configured_port}
    server_patch[persisted_key] = persisted_val
    patch_path.write_text(json.dumps({
        'system': {'name': 'OlivOS'},
        'models': {'OlivOS_webUI': {'server': server_patch}},
    }), encoding='utf-8')
    monkeypatch.setenv(env_name, env_val)

    open_settings(browser)
    for selector in control_selectors:
        disabled = browser.driver.execute_script(
            'return document.querySelector(arguments[0]).disabled', selector)
        assert disabled is True, (env_name, selector)
    assert browser.text(f'{meta_selector} .settings-status-env') == f'已被 {env_name} 覆盖'
    assert not browser.find('#settings-restart-banner').is_displayed()
    assert not browser.find('#settings-webui-card-badge').is_displayed()


@pytest.mark.browser
def test_plugin_auto_restart_master_switch_disables_dependent_controls(browser):
    open_settings(browser)
    browser.click('#settings-advanced > summary')
    browser.wait.until(lambda _: browser.driver.execute_script(
        "return document.getElementById('settings-advanced').open"))

    dependent = (
        '#settings-restart-at-input',
        '#settings-restart-at-add',
        '#settings-restart-interval',
        '#settings-plugin-restart-gate',
    )
    assert browser.find('#settings-plugin-auto-restart').is_selected()
    for selector in dependent:
        assert browser.find(selector).is_enabled(), selector
    assert not browser.find('#settings-plugin-disabled-note').is_displayed()

    browser.click('#settings-plugin-auto-restart')
    assert browser.find('#settings-plugin-disabled-note').is_displayed()
    assert browser.driver.execute_script(
        "return document.getElementById('settings-plugin-dependent').classList.contains('is-disabled')")
    for selector in dependent:
        assert not browser.find(selector).is_enabled(), selector


@pytest.mark.browser
def test_plugin_restart_at_chips_add_dedup_invalid_and_remove(browser):
    open_settings(browser)

    def chips():
        return browser.driver.execute_script(
            "return [...document.querySelectorAll('#settings-restart-at-chips .settings-chip > span:first-child')]"
            ".map(node => node.textContent)")

    browser.replace_keys('#settings-restart-at-input', '25:99')
    browser.click('#settings-restart-at-add')
    assert browser.find('#settings-restart-at-error').is_displayed()
    assert browser.attribute('#settings-restart-at-input', 'aria-invalid') == 'true'
    assert chips() == []

    browser.replace_keys('#settings-restart-at-input', '04:30')
    browser.click('#settings-restart-at-add')
    assert not browser.find('#settings-restart-at-error').is_displayed()
    assert chips() == ['04:30']

    browser.replace_keys('#settings-restart-at-input', '02:15')
    browser.click('#settings-restart-at-add')
    assert chips() == ['02:15', '04:30']

    browser.replace_keys('#settings-restart-at-input', '04:30')
    browser.click('#settings-restart-at-add')
    assert browser.find('#settings-restart-at-error').is_displayed()
    assert chips() == ['02:15', '04:30']

    browser.click('#settings-restart-at-chips .settings-chip:first-child .settings-chip-remove')
    assert chips() == ['04:30']


@pytest.mark.browser
def test_lockout_confirm_dialog_autofocuses_cancel_and_gates_submit(browser):
    open_settings(browser)
    browser.click('input[name="settings-webui-host-mode"][value="custom"]')
    browser.set_value('#settings-webui-custom-host', '::1')
    browser.click('#settings-save-bar')
    wait_dialog_open(browser, 'settings-confirm-dialog')

    assert browser.driver.execute_script('return document.activeElement?.id') == 'settings-confirm-cancel'
    lockout_check = '#settings-confirm-checks input[data-confirm-flag="confirm_remote_lockout"]'
    assert browser.find(lockout_check).is_displayed()
    assert not browser.find('#settings-confirm-submit').is_enabled()

    browser.click(lockout_check)
    assert browser.find('#settings-confirm-submit').is_enabled()
    browser.click('#settings-confirm-cancel')
    wait_dialog_closed(browser, 'settings-confirm-dialog')
    assert not patch_file(browser).exists()


@pytest.mark.browser
def test_raw_json_syntax_error_disables_save_and_jumps_to_line(browser):
    open_raw_mode(browser)
    invalid_text = '{\n  "system": }\n'
    set_raw_text(browser, invalid_text)
    browser.click('#settings-raw-validate-btn')

    error_btn = '#settings-raw-errors-list button.settings-diag-error'
    browser.wait.until(lambda _: browser.find(error_btn).is_displayed())
    assert not browser.find('#settings-raw-save-btn').is_enabled()
    assert browser.attribute('#settings-raw-textarea', 'aria-invalid') == 'true'
    assert '第 2 行，第 ' in browser.text(error_btn)

    browser.click(error_btn)
    cursor = browser.driver.execute_script('''
        const area = document.getElementById('settings-raw-textarea');
        return { activeId: document.activeElement?.id, start: area.selectionStart, text: area.value };
    ''')
    assert cursor['activeId'] == 'settings-raw-textarea'
    line_number = cursor['text'][:cursor['start']].count('\n') + 1
    assert line_number == 2


@pytest.mark.browser
def test_raw_json_fill_partial_completes_missing_subkeys(browser):
    open_raw_mode(browser)
    partial_doc = {
        'system': {'name': 'OlivOS'},
        'models': {'OlivOS_flask_post_rx': {'server': {'host': '0.0.0.0'}}},
    }
    set_raw_text(browser, json.dumps(partial_doc, indent=4))
    browser.click('#settings-raw-validate-btn')
    browser.wait.until(lambda _: browser.find('#settings-raw-fill-btn').is_enabled())
    assert not browser.find('#settings-raw-save-btn').is_enabled()

    browser.click('#settings-raw-fill-btn')
    filled_text = browser.driver.execute_script('return document.getElementById("settings-raw-textarea").value')
    filled_doc = json.loads(filled_text)
    assert filled_doc['models']['OlivOS_flask_post_rx']['server']['host'] == '0.0.0.0'
    assert filled_doc['models']['OlivOS_flask_post_rx']['server']['port'] == 55001

    browser.click('#settings-raw-validate-btn')
    browser.wait.until(lambda _: browser.find('#settings-raw-save-btn').is_enabled())


@pytest.mark.browser
def test_raw_json_warning_requires_confirm_then_saves(browser):
    open_raw_mode(browser)
    doc = {'system': {'name': 'OlivOS', 'unknown_extra_key': 'fixture'}}
    set_raw_text(browser, json.dumps(doc, indent=4))
    browser.click('#settings-raw-save-btn')
    wait_dialog_open(browser, 'settings-confirm-dialog')

    warning_check = '#settings-confirm-checks input[data-confirm-flag="confirm_warnings"]'
    assert browser.find(warning_check).is_displayed()
    assert not browser.find('#settings-confirm-submit').is_enabled()
    browser.click(warning_check)
    assert browser.find('#settings-confirm-submit').is_enabled()
    browser.click('#settings-confirm-submit')
    wait_dialog_closed(browser, 'settings-confirm-dialog')
    browser.wait.until(lambda _: patch_file(browser).exists())

    saved = json.loads(patch_file(browser).read_text(encoding='utf-8'))
    assert saved['system']['unknown_extra_key'] == 'fixture'


@pytest.mark.browser
def test_raw_json_dangerous_disable_webui_shows_recovery_command(browser):
    open_raw_mode(browser)
    doc = {
        'system': {'name': 'OlivOS'},
        'models': {'OlivOS_webUI': {'enable': False}},
    }
    set_raw_text(browser, json.dumps(doc, indent=4))
    browser.click('#settings-raw-save-btn')
    wait_dialog_open(browser, 'settings-confirm-dialog')

    expected_cmd = 'python main.py --config-set models.OlivOS_webUI.enable=true'
    assert expected_cmd in browser.text('#settings-confirm-body')
    assert browser.driver.execute_script('return document.activeElement?.id') == 'settings-confirm-cancel'
    danger_check = '#settings-confirm-checks input[data-confirm-flag="confirm_dangerous"]'
    lockout_check = '#settings-confirm-checks input[data-confirm-flag="confirm_remote_lockout"]'
    assert browser.find(danger_check).is_displayed()
    assert browser.find(lockout_check).is_displayed()
    assert not browser.find('#settings-confirm-submit').is_enabled()

    browser.click(danger_check)
    assert not browser.find('#settings-confirm-submit').is_enabled()
    browser.click(lockout_check)
    assert browser.find('#settings-confirm-submit').is_enabled()
    browser.click('#settings-confirm-submit')
    wait_dialog_closed(browser, 'settings-confirm-dialog')
    browser.wait.until(lambda _: patch_file(browser).exists())

    saved = json.loads(patch_file(browser).read_text(encoding='utf-8'))
    assert saved['models']['OlivOS_webUI']['enable'] is False


@pytest.mark.browser
def test_raw_json_sensitive_token_warns_without_redacting(browser):
    fixture_token = 'fixture-secret-token-value'
    patch_path = patch_file(browser)
    patch_path.parent.mkdir(parents=True, exist_ok=True)
    patch_path.write_text(json.dumps({
        'system': {'name': 'OlivOS'},
        'models': {
            'OlivOS_astralqsign_lib_exe_model': {
                'server': {'token': fixture_token},
            },
        },
    }, indent=4), encoding='utf-8')

    open_raw_mode(browser)
    assert browser.find('#settings-raw-sensitive-banner').is_displayed()
    loaded_text = browser.driver.execute_script('return document.getElementById("settings-raw-textarea").value')
    assert fixture_token in loaded_text
    assert json.loads(loaded_text)['models']['OlivOS_astralqsign_lib_exe_model']['server']['token'] == fixture_token

    updated = json.loads(loaded_text)
    updated['system']['name'] = 'OlivOS-Updated'
    set_raw_text(browser, json.dumps(updated, indent=4))
    browser.click('#settings-raw-save-btn')
    wait_dialog_open(browser, 'settings-confirm-dialog')
    browser.click('#settings-confirm-checks input[data-confirm-flag="confirm_warnings"]')
    browser.click('#settings-confirm-submit')
    wait_dialog_closed(browser, 'settings-confirm-dialog')
    browser.wait.until(
        lambda _: json.loads(patch_path.read_text(encoding='utf-8'))['system']['name'] == 'OlivOS-Updated')

    saved = json.loads(patch_path.read_text(encoding='utf-8'))
    assert saved['models']['OlivOS_astralqsign_lib_exe_model']['server']['token'] == fixture_token


@pytest.mark.browser
def test_corrupt_config_locks_form_and_repairs_via_raw_with_backup(browser):
    corrupt_raw = '{"system": {"name": "broken",}'
    patch_path = patch_file(browser)
    patch_path.parent.mkdir(parents=True, exist_ok=True)
    patch_path.write_text(corrupt_raw, encoding='utf-8')

    open_settings(browser)
    assert browser.find('#settings-corrupt-banner').is_displayed()
    assert not browser.find('#settings-webui-port').is_enabled()
    assert not browser.find('#settings-system-name').is_enabled()
    assert browser.driver.execute_script(
        "return [...document.querySelectorAll('input[name=\"settings-webui-host-mode\"]')].every(el => el.disabled)")

    browser.click('#settings-goto-raw-repair')
    browser.wait.until(lambda _: browser.driver.execute_script(
        'return state.settings.mode === "raw" && state.settings.raw.loaded && !state.settings.raw.loading'))
    assert browser.find('#settings-raw-repair-banner').is_displayed()

    repaired_doc = {'system': {'name': 'Repaired'}}
    set_raw_text(browser, json.dumps(repaired_doc, indent=4))
    browser.click('#settings-raw-save-btn')
    browser.wait.until(lambda _: not browser.driver.execute_script(
        'return state.settings.raw.saving') and backup_file(browser).exists())
    browser.wait.until(lambda _: not browser.find('#settings-raw-repair-banner').is_displayed())

    assert json.loads(patch_path.read_text(encoding='utf-8')) == repaired_doc
    assert backup_file(browser).read_text(encoding='utf-8') == corrupt_raw

    browser.click('#settings-tab-form')
    browser.wait.until(lambda _: browser.driver.execute_script(
        'return state.settings.mode === "form" && !state.settings.loading'))
    assert not browser.find('#settings-corrupt-banner').is_displayed()
    assert browser.find('#settings-webui-port').is_enabled()


@pytest.mark.browser
def test_settings_island_cards_navigate_and_open_market_dialog(browser):
    open_settings(browser)
    files = browser.driver.execute_script(
        "return [...document.querySelectorAll('#settings-islands-grid .settings-island-card .mono')]"
        ".map(node => node.textContent)")
    assert files == [
        'conf/update.json',
        'conf/log_display.json',
        'conf/plugin_schedule.json',
        'conf/plugin_market.json',
        'conf/plugin_priority.json',
        'conf/plugin_accounts.json',
    ]

    def click_island(index):
        browser.click(f'#settings-islands-grid .settings-island-card:nth-child({index}) button')

    # 卡片 1：更新渠道 -> 仪表盘
    click_island(1)
    browser.wait.until(lambda _: browser.driver.execute_script(
        "return state.page === 'dashboard' && document.activeElement?.id === 'update-channel-toggle'"))

    # 卡片 2：日志显示格式 -> 日志页
    open_settings(browser)
    click_island(2)
    browser.wait.until(lambda _: browser.driver.execute_script(
        "return state.page === 'logs' && Boolean(document.activeElement?.closest('#log-message-mode'))"))

    # 卡片 3：定时任务时区 -> 插件页时区输入框
    open_settings(browser)
    click_island(3)
    browser.wait.until(lambda _: browser.driver.execute_script(
        "return state.page === 'plugins' && document.activeElement?.id === 'plugin-schedule-timezone'"))

    # 卡片 4：插件市场源与镜像 -> 打开设置弹窗
    open_settings(browser)
    click_island(4)
    wait_dialog_open(browser, 'plugin-market-settings-dialog')
    assert browser.find('#plugin-market-settings-dialog').is_displayed()
    browser.click('#plugin-market-settings-dialog [data-close="plugin-market-settings-dialog"]')
    wait_dialog_closed(browser, 'plugin-market-settings-dialog')


@pytest.mark.browser
@pytest.mark.parametrize('mode', ['redirect', 'auto_port', 'proxied', 'disabled'])
def test_restart_recovery_modal_modes(browser, mode):
    open_settings(browser)
    driver = browser.driver
    driver.execute_script('''
        const mode = arguments[0];
        const currentPort = Number(location.port || (location.protocol === 'https:' ? 443 : 80));
        const redirect = mode === 'redirect'
          ? { mode: 'redirect', host: location.hostname, port: 20499,
              url: `${location.protocol}//${location.hostname}:20499` }
          : mode === 'auto_port'
            ? { mode: 'auto_port', host: location.hostname, port: 0 }
            : mode === 'proxied'
              ? { mode: 'proxied', host: location.hostname, port: 20499 }
              : { mode: 'disabled', host: location.hostname, port: currentPort,
                  recovery_hint: 'python main.py --config-set models.OlivOS_webUI.enable=true' };
        window.__origApi = window.api;
        window.__origReadHealth = window.readInstanceHealth;
        window.__origInstance = state.instance;
        window.api = async (path, options) => {
          if (path === '/api/settings') {
            const payload = JSON.parse(JSON.stringify(state.settings.data));
            payload.restart = { supported: true, ready: true };
            payload.viewer = { loopback: mode !== 'proxied', proxied: mode === 'proxied' };
            payload.items['webui.port'].effective = currentPort;
            payload.restart_redirect = redirect;
            return payload;
          }
          if (path === '/api/restart' && options?.method === 'POST') {
            return { save_timeout: 5 };
          }
          return window.__origApi(path, options);
        };
        window.readInstanceHealth = async () => null;
        state.instance = { ...(state.instance || {}), ready: true };
        state.settings.data.restart = { supported: true, ready: true };
        state.settings.data.items['webui.port'].pending_restart = true;
        syncSettingsRestartBanner();
    ''', mode)
    try:
        browser.click('#settings-restart-btn')
        wait_dialog_open(browser, 'settings-restart-dialog')
        if mode == 'redirect':
            browser.wait.until(lambda _: browser.find('#settings-restart-countdown-wrap').is_displayed())
            assert browser.find('#settings-restart-url-wrap').is_displayed()
            expected_url = 'http://127.0.0.1:20499'
            assert browser.text('#settings-restart-url-link') == expected_url
            assert re.match(r'将在 \d+ 秒后自动跳转到新地址…', browser.text('#settings-restart-countdown-text'))
            assert browser.find('#settings-restart-hint').is_displayed()

            browser.click('#settings-restart-cancel-redirect')
            assert not browser.find('#settings-restart-countdown-wrap').is_displayed()
            assert browser.text('#settings-restart-hint') == '已取消自动跳转，请点击上方链接或手动访问新地址。'
            assert driver.execute_script('return !state.settings.redirecting')
        elif mode == 'auto_port':
            browser.wait.until(lambda _: 'listen.json' in browser.text('#settings-restart-desc'))
            assert not browser.find('#settings-restart-url-wrap').is_displayed()
            assert not browser.find('#settings-restart-countdown-wrap').is_displayed()
            assert not browser.find('#settings-restart-cmd-wrap').is_displayed()
        elif mode == 'proxied':
            browser.wait.until(lambda _: '20499' in browser.text('#settings-restart-desc'))
            assert '反向代理' in browser.text('#settings-restart-desc')
            assert not browser.find('#settings-restart-url-wrap').is_displayed()
            assert not browser.find('#settings-restart-countdown-wrap').is_displayed()
            assert not browser.find('#settings-restart-cmd-wrap').is_displayed()
        else:
            expected_cmd = 'python main.py --config-set models.OlivOS_webUI.enable=true'
            browser.wait.until(lambda _: browser.find('#settings-restart-cmd-wrap').is_displayed())
            assert browser.text('#settings-restart-cmd-text') == expected_cmd
            assert not browser.find('#settings-restart-countdown-wrap').is_displayed()
    finally:
        driver.execute_script('''
            if (typeof stopSettingsRedirectCountdown === 'function') stopSettingsRedirectCountdown();
            if (window.__origApi) { window.api = window.__origApi; delete window.__origApi; }
            if (window.__origReadHealth) {
              window.readInstanceHealth = window.__origReadHealth;
              delete window.__origReadHealth;
            }
            if ('__origInstance' in window) {
              state.instance = window.__origInstance;
              delete window.__origInstance;
            }
        ''')


@pytest.mark.browser
@pytest.mark.parametrize('theme_id', EXPECTED_IDS)
def test_settings_page_renders_without_overflow_across_themes(browser, theme_id):
    driver = browser.driver
    open_settings(browser)
    driver.execute_script('OlivOSThemes.apply(arguments[0])', theme_id)
    browser.wait.until(lambda _: driver.execute_script(
        'return document.documentElement.dataset.themeId === arguments[0]', theme_id))

    def check_layout(viewport_label):
        metrics = driver.execute_script('''
            const rectOk = (node) => {
              if (!node) return false;
              const style = getComputedStyle(node);
              const rect = node.getBoundingClientRect();
              return style.display !== 'none' && style.visibility !== 'hidden'
                && rect.width > 0 && rect.height > 0;
            };
            const cards = [...document.querySelectorAll('#settings .settings-card')];
            const controls = [
              document.getElementById('settings-mode-switch'),
              document.getElementById('settings-tab-form'),
              document.getElementById('settings-tab-raw'),
              document.getElementById('settings-refresh-btn'),
            ];
            return {
              scrollWidth: document.documentElement.scrollWidth,
              clientWidth: document.documentElement.clientWidth,
              cardCount: cards.length,
              allCardsOk: cards.length >= 4 && cards.every(rectOk),
              allControlsOk: controls.every(rectOk),
            };
        ''')
        assert metrics['allCardsOk'], (theme_id, viewport_label, metrics)
        assert metrics['allControlsOk'], (theme_id, viewport_label, metrics)
        assert metrics['scrollWidth'] <= metrics['clientWidth'] + 1, (theme_id, viewport_label, metrics)

    try:
        set_viewport(browser, 1440, 900)
        check_layout('desktop')
        if theme_id == 'dense-ai-plus':
            assert browser.find('#theme-intro-title').is_displayed()
            assert browser.text('#theme-intro-title') == '一切秩序，尽在掌握。'
            assert browser.text('#theme-intro-description') == '监听地址、上报入口、语言与运行参数，一站式精细配置。'
        elif theme_id == 'prts':
            assert browser.text('.prts-eyebrow') == 'PRTS / 09 // SETTINGS'
            assert 'SECTOR 09' in browser.text('.prts-footer-right')
        elif theme_id == 'tactical-terminal':
            assert browser.attribute('#page-title', 'data-tt-eyebrow') == 'OPS / SETTINGS / 09'
            assert browser.text('.tt-eyebrow') == 'OPS / SETTINGS / 09'

        set_viewport(browser, 390, 844, mobile_device=True)
        check_layout('mobile')
    finally:
        set_viewport(browser, 1440, 900)


@pytest.mark.browser
def test_raw_json_format_rejects_duplicate_keys_without_dropping(browser):
    open_raw_mode(browser)
    dup_text = '{\n  "system": {"name": "A"},\n  "system": {"name": "B"}\n}'
    set_raw_text(browser, dup_text)
    browser.click('#settings-raw-format-btn')
    error_el = '#settings-raw-errors-list .settings-diag-error'
    browser.wait.until(lambda _: browser.find(error_el).is_displayed())
    current_text = browser.driver.execute_script('return document.getElementById("settings-raw-textarea").value')
    assert current_text == dup_text
    assert current_text.count('"system"') == 2
    assert not browser.find('#settings-raw-save-btn').is_enabled()


@pytest.mark.browser
def test_raw_json_discard_unlocks_save_and_preserves_conflict(browser):
    open_raw_mode(browser)
    set_raw_text(browser, '{"system": }')
    browser.click('#settings-raw-validate-btn')
    browser.wait.until(lambda _: not browser.find('#settings-raw-save-btn').is_enabled())
    browser.driver.execute_script('''
        state.settings.raw.conflict = true;
        state.settings.raw.conflictMessage = 'stale revision';
        renderSettingsRaw();
    ''')
    assert browser.find('#settings-raw-conflict-banner').is_displayed()
    browser.click('#settings-raw-discard-btn')
    browser.wait.until(lambda _: browser.find('#settings-raw-save-btn').is_enabled())
    assert browser.find('#settings-raw-conflict-banner').is_displayed()


@pytest.mark.browser
def test_confirm_dialog_reopen_during_close_animation_esc_cancels(browser):
    from selenium.webdriver.common.keys import Keys

    open_settings(browser)
    browser.driver.execute_script('''
        const dialog = document.getElementById('settings-confirm-dialog');
        window.__confirmTest = { first: null, second: null };
        settingsShowConfirmDialog({ requires: ['confirm_warnings'] }).then(v => { window.__confirmTest.first = v; });
        const box = dialog.querySelector('input[data-confirm-flag="confirm_warnings"]');
        box.checked = true;
        box.dispatchEvent(new Event('change', { bubbles: true }));
        document.getElementById('settings-confirm-submit').click();
        settingsShowConfirmDialog({ requires: ['confirm_warnings'] }).then(v => { window.__confirmTest.second = v; });
        window.__confirmTest.returnValueAfterReopen = dialog.returnValue;
    ''')
    wait_dialog_open(browser, 'settings-confirm-dialog')
    browser.driver.switch_to.active_element.send_keys(Keys.ESCAPE)
    wait_dialog_closed(browser, 'settings-confirm-dialog')
    browser.wait.until(lambda _: browser.driver.execute_script(
        'return window.__confirmTest.first !== null && window.__confirmTest.second !== null'))
    result = browser.driver.execute_script('return window.__confirmTest')
    assert result['returnValueAfterReopen'] == ''
    assert result['first'] is False
    assert result['second'] is False


@pytest.mark.browser
def test_mode_tab_keyboard_cancel_keeps_focus_on_active_tab(browser):
    from selenium.webdriver.common.keys import Keys

    open_settings(browser)
    browser.set_value('#settings-webui-port', '20499')
    browser.driver.execute_script('''
        window.__origConfirm = window.confirm;
        window.confirm = () => false;
    ''')
    try:
        browser.find('#settings-tab-form').send_keys(Keys.ARROW_RIGHT)
        browser.wait.until(lambda _: browser.driver.execute_script(
            'return document.getElementById("settings-tab-form").getAttribute("aria-selected") === "true"'))
        assert browser.driver.execute_script('return state.settings.mode') == 'form'
        assert browser.driver.execute_script('return document.activeElement?.id') == 'settings-tab-form'
    finally:
        browser.driver.execute_script('window.confirm = window.__origConfirm; delete window.__origConfirm;')
