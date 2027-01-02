"""真实浏览器验证 WebUI 设置中心、Raw JSON 编辑器、重启恢复与内置主题布局。"""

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
    'golden-strawberry',
    'delicious-fruit',
    'lanota',
    'arcaea',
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
    expected_public = browser.driver.execute_script(
        'return state.settings.data.network?.public_addresses || []')
    expected_lan = browser.driver.execute_script(
        'return state.settings.data.network?.lan_addresses || state.settings.data.network?.addresses || []')
    port = browser.driver.execute_script("return state.settings.data.items['webui.port'].effective")
    assert browser.driver.execute_script(
        "return [...document.querySelectorAll('#settings-lan-urls code')].map(el => el.textContent)") == []
    assert browser.find('#settings-lan-urls p').is_displayed()
    browser.set_value('#settings-webui-port', str(port))
    rendered_urls = browser.driver.execute_script(
        "return [...document.querySelectorAll('#settings-lan-urls code')].map(el => el.textContent)")
    expected_public_urls = (
        [f'http://[{addr}]:{port}' if ':' in addr else f'http://{addr}:{port}' for addr in expected_public]
        if expected_public
        else [f'http://你的公网IP:{port}']
    )
    expected_lan_urls = [
        f'http://[{addr}]:{port}' if ':' in addr else f'http://{addr}:{port}'
        for addr in expected_lan
    ]
    assert rendered_urls == expected_public_urls + [u for u in expected_lan_urls if u not in expected_public_urls]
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
            const proxyNotice = document.querySelector('.settings-proxy-notice');
            let proxyNoticeNoLeftBar = true;
            if (proxyNotice) {
              const style = getComputedStyle(proxyNotice);
              const rect = proxyNotice.getBoundingClientRect();
              if (style.display !== 'none' && style.visibility !== 'hidden' && rect.height > 0) {
                const lw = parseFloat(style.borderLeftWidth) || 0;
                const tw = parseFloat(style.borderTopWidth) || 0;
                const rw = parseFloat(style.borderRightWidth) || 0;
                const bw = parseFloat(style.borderBottomWidth) || 0;
                proxyNoticeNoLeftBar = lw === tw && lw === rw && lw === bw
                  && style.borderLeftColor === style.borderTopColor
                  && style.borderLeftStyle === style.borderTopStyle;
              }
            }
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
              proxyNoticeNoLeftBar,
            };
        ''')
        assert metrics['allCardsOk'], (theme_id, viewport_label, metrics)
        assert metrics['allControlsOk'], (theme_id, viewport_label, metrics)
        assert metrics['proxyNoticeNoLeftBar'], (theme_id, viewport_label, metrics)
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


LOCK_MATRIX_RELOAD_IDS = (
    'dashboard-reload-plugins',
    'reload-plugins',
    'reload-plugin-files',
    'plugin-files-reload',
    'market-reload-plugins',
)

LOCK_MATRIX_RELOAD_NORMAL_LABELS = {
    'dashboard-reload-plugins': '重载插件',
    'reload-plugins': '重载插件',
    'reload-plugin-files': '立即重载插件',
    'plugin-files-reload': '重载插件',
    'market-reload-plugins': '立即重载插件',
}

LOCK_MATRIX_ALL_IDS = LOCK_MATRIX_RELOAD_IDS + (
    'dashboard-restart',
    'settings-restart-btn',
    'exit',
)


def _install_lock_matrix_env(browser):
    """暴露 5 个重载按钮、2 个重启按钮与停止按钮，并拦截动作接口以便断言锁定矩阵。"""
    open_settings(browser)
    browser.driver.execute_script('''
        const prev = {
          api: window.api,
          confirm: window.confirm,
          instance: state.instance,
          inventory: state.opk?.inventory,
          restart: state.settings.data.restart,
          portPending: state.settings.data.items['webui.port'].pending_restart,
        };
        const makeDeferred = () => {
          let resolve;
          let reject;
          const promise = new Promise((res, rej) => {
            resolve = res;
            reject = rej;
          });
          return { promise, resolve, reject };
        };
        const ctrl = {
          prev,
          confirmResult: true,
          settingsRedirect: { mode: 'same', host: '127.0.0.1', port: 0 },
          pending: { reload: [], restart: [], exit: [] },
          exitRejectError: null,
          exitSettled: 0,
        };
        window.__lockMatrix = ctrl;
        window.confirm = () => ctrl.confirmResult;
        window.api = async (path, options) => {
          if (path === '/api/status' || path === '/api/status?windows=1') {
            const payload = await prev.api(path, options);
            return {
              ...payload,
              instance: {
                ...(payload.instance || {}),
                instance_id: 'live',
                restart_supported: true,
                ready: true,
              },
            };
          }
          if (path === '/api/settings' && (!options || !options.method || options.method === 'GET')) {
            const payload = JSON.parse(JSON.stringify(state.settings.data));
            payload.restart = { supported: true, ready: true };
            payload.items['webui.port'].pending_restart = true;
            payload.restart_redirect = { ...ctrl.settingsRedirect };
            return payload;
          }
          if (path === '/api/plugins/reload' && options?.method === 'POST') {
            const deferred = makeDeferred();
            ctrl.pending.reload.push(deferred);
            return deferred.promise;
          }
          if (path === '/api/restart' && options?.method === 'POST') {
            const deferred = makeDeferred();
            ctrl.pending.restart.push(deferred);
            return deferred.promise;
          }
          if (path === '/api/exit' && options?.method === 'POST') {
            if (ctrl.exitRejectError !== null) {
              const message = ctrl.exitRejectError;
              ctrl.exitRejectError = null;
              ctrl.exitSettled += 1;
              throw new Error(message);
            }
            const deferred = makeDeferred();
            ctrl.pending.exit.push(deferred);
            return deferred.promise;
          }
          return prev.api(path, options);
        };
        if (state.opk) {
          state.opk.inventory = { ...(state.opk.inventory || {}), reload_required: true };
          renderMarketAlertBanner();
        }
        state.instance = { instance_id: 'live', restart_supported: true, ready: true };
        state.settings.data.restart = { supported: true, ready: true };
        state.settings.data.items['webui.port'].pending_restart = true;
        syncRestartButton();
    ''')


def _restore_lock_matrix_env(browser):
    browser.driver.execute_script('''
        const ctrl = window.__lockMatrix;
        if (!ctrl) return;
        state.settings.restarting = false;
        clearAction('reload');
        clearAction('restart');
        clearAction('exit');
        closeDialogSmooth(document.getElementById('settings-restart-dialog'), { immediate: true });
        window.api = ctrl.prev.api;
        window.confirm = ctrl.prev.confirm;
        state.instance = ctrl.prev.instance;
        if (state.opk) {
          state.opk.inventory = ctrl.prev.inventory;
          renderMarketAlertBanner();
        }
        if (state.settings?.data) {
          state.settings.data.restart = ctrl.prev.restart;
          if (state.settings.data.items?.['webui.port']) {
            state.settings.data.items['webui.port'].pending_restart = ctrl.prev.portPending;
          }
        }
        syncRestartButton();
        delete window.__lockMatrix;
    ''')


def _read_lock_matrix(browser):
    return browser.driver.execute_script('''
        const ids = arguments[0];
        const result = {};
        for (const id of ids) {
          const node = document.getElementById(id);
          result[id] = node ? {
            disabled: Boolean(node.disabled),
            ariaBusy: node.getAttribute('aria-busy'),
            text: node.textContent.trim(),
            hidden: Boolean(node.hidden),
          } : null;
        }
        return result;
    ''', list(LOCK_MATRIX_ALL_IDS))


@pytest.mark.browser
def test_plugin_restart_gate_zero_allowed_and_persists(browser):
    open_settings(browser)
    browser.click('#settings-advanced > summary')
    browser.wait.until(lambda _: browser.driver.execute_script(
        "return document.getElementById('settings-advanced').open"))

    browser.set_value('#settings-plugin-restart-gate', '0')
    browser.driver.execute_script(
        "document.getElementById('settings-plugin-restart-gate').dispatchEvent(new Event('blur'))")
    assert browser.attribute('#settings-plugin-restart-gate', 'aria-invalid') == 'false'
    assert not browser.find('#settings-plugin-restart-gate-error').is_displayed()

    browser.click('#settings-save-bar')
    wait_settings_idle(browser)
    browser.wait.until(lambda _: patch_file(browser).exists())
    saved = json.loads(patch_file(browser).read_text(encoding='utf-8'))
    assert saved['models']['OlivOS_plugin']['restart_gate'] == 0


@pytest.mark.browser
def test_plugin_restart_gate_negative_rejected_and_blocks_save(browser):
    open_settings(browser)
    browser.click('#settings-advanced > summary')
    browser.wait.until(lambda _: browser.driver.execute_script(
        "return document.getElementById('settings-advanced').open"))

    browser.set_value('#settings-plugin-restart-gate', '-1')
    browser.driver.execute_script(
        "document.getElementById('settings-plugin-restart-gate').dispatchEvent(new Event('blur'))")
    assert browser.find('#settings-plugin-restart-gate-error').is_displayed()
    assert browser.attribute('#settings-plugin-restart-gate', 'aria-invalid') == 'true'

    browser.click('#settings-save-bar')
    assert browser.find('#settings-plugin-restart-gate-error').is_displayed()
    assert browser.attribute('#settings-plugin-restart-gate', 'aria-invalid') == 'true'
    assert not patch_file(browser).exists()


@pytest.mark.browser
def test_reverse_proxy_banner_badge_http_lan_urls_and_friendly_restart_key(browser):
    open_settings(browser)
    driver = browser.driver
    driver.execute_script('''
        window.__origApi = window.api;
        window.api = async (path, options) => {
          if (path === '/api/settings' && (!options || !options.method || options.method === 'GET')) {
            const payload = JSON.parse(JSON.stringify(state.settings.data));
            payload.viewer = {
              loopback: false,
              proxied: true,
              peer_loopback: true,
              peer_host: '127.0.0.1',
            };
            payload.network = {
              addresses: ['192.168.1.50'],
              public_addresses: [],
              lan_addresses: ['192.168.1.50'],
            };
            payload.items['webui.host'].effective = '127.0.0.1';
            payload.items['webui.host'].configured = '127.0.0.1';
            payload.items['webui.host'].pending_restart = true;
            payload.items['webui.port'].effective = 20480;
            payload.items['webui.port'].configured = 20480;
            return payload;
          }
          return window.__origApi(path, options);
        };
    ''')
    try:
        browser.click('#settings-refresh-btn')
        browser.wait.until(lambda _: browser.driver.execute_script(
            'return !state.settings.loading && !document.getElementById("settings-proxy-banner").hidden'))
        assert browser.find('#settings-webui-proxy-badge').is_displayed()
        assert browser.text('#settings-webui-proxy-badge') == '反代访问'
        assert browser.find('#settings-proxy-banner').is_displayed()
        origin = driver.execute_script('return location.origin')
        assert origin in browser.text('#settings-proxy-title')
        assert '127.0.0.1' in browser.text('#settings-proxy-desc')
        assert browser.find('#settings-restart-banner').is_displayed()
        assert 'WebUI 监听地址 (webui.host)' in browser.text('#settings-restart-keys')

        browser.click('input[name="settings-webui-host-mode"][value="all"]')
        browser.wait.until(lambda _: browser.find('#settings-non-loopback-wizard').is_displayed())
        rendered_urls = driver.execute_script(
            "return [...document.querySelectorAll('#settings-lan-urls code')].map(el => el.textContent)")
        assert rendered_urls == ['http://你的公网IP:20480', 'http://192.168.1.50:20480']
        assert all(url.startswith('http://') and not url.startswith('https://') for url in rendered_urls)
    finally:
        driver.execute_script('''
            if (window.__origApi) { window.api = window.__origApi; delete window.__origApi; }
        ''')


@pytest.mark.browser
def test_local_reverse_proxy_switch_to_loopback_skips_lockout_confirm(browser):
    patch_path = patch_file(browser)
    patch_path.parent.mkdir(parents=True, exist_ok=True)
    patch_path.write_text(json.dumps({
        'system': {'name': 'OlivOS'},
        'models': {'OlivOS_webUI': {'server': {'host': '0.0.0.0'}}},
    }), encoding='utf-8')

    open_settings(browser)
    driver = browser.driver
    driver.execute_script('''
        const origApi = window.api;
        const origShowModal = HTMLDialogElement.prototype.showModal;
        window.__proxyLockoutTest = { origApi, origShowModal, puts: [], confirmOpened: false };
        HTMLDialogElement.prototype.showModal = function(...args) {
          if (this.id === 'settings-confirm-dialog') window.__proxyLockoutTest.confirmOpened = true;
          return origShowModal.apply(this, args);
        };
        window.api = async (path, options) => {
          if (path === '/api/settings' && (!options || !options.method || options.method === 'GET')) {
            const payload = await origApi(path, options);
            payload.viewer = {
              loopback: false,
              proxied: true,
              peer_loopback: true,
              peer_host: '127.0.0.1',
            };
            return payload;
          }
          if (path === '/api/settings' && options?.method === 'PUT') {
            window.__proxyLockoutTest.puts.push(options.body);
          }
          return origApi(path, options);
        };
    ''')
    try:
        browser.click('#settings-refresh-btn')
        browser.wait.until(lambda _: driver.execute_script(
            'return !state.settings.loading && !document.getElementById("settings-webui-proxy-badge").hidden'))
        assert browser.find('input[name="settings-webui-host-mode"][value="all"]').is_selected()

        browser.click('input[name="settings-webui-host-mode"][value="loopback"]')
        browser.click('#settings-save-bar')
        browser.wait.until(lambda _: driver.execute_script('return window.__proxyLockoutTest.puts.length === 1'))
        wait_settings_idle(browser)
        result = driver.execute_script('''
            return {
              confirmOpened: window.__proxyLockoutTest.confirmOpened,
              dialogOpen: Boolean(document.getElementById('settings-confirm-dialog')?.open),
              puts: window.__proxyLockoutTest.puts,
            };
        ''')
        assert result['confirmOpened'] is False
        assert result['dialogOpen'] is False
        assert result['puts'][0]['changes'] == {'webui.host': '127.0.0.1'}
        saved = json.loads(patch_path.read_text(encoding='utf-8'))
        assert saved['models']['OlivOS_webUI']['server']['host'] == '127.0.0.1'
    finally:
        driver.execute_script('''
            if (window.__proxyLockoutTest) {
              window.api = window.__proxyLockoutTest.origApi;
              HTMLDialogElement.prototype.showModal = window.__proxyLockoutTest.origShowModal;
              delete window.__proxyLockoutTest;
            }
        ''')


@pytest.mark.browser
def test_settings_layout_geometry_desktop(browser):
    open_settings(browser)
    try:
        set_viewport(browser, 1280, 860)
        geo = browser.driver.execute_script('''
            const rect = (selector) => {
              const el = document.querySelector(selector);
              if (!el) return null;
              const r = el.getBoundingClientRect();
              return { left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width, height: r.height };
            };
            const subcards = [...document.querySelectorAll('.settings-ingress-grid > *')]
              .map(el => {
                const r = el.getBoundingClientRect();
                return { left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width, height: r.height };
              });
            return {
              formWidth: document.getElementById('settings-pane-form').getBoundingClientRect().width,
              webui: rect('[data-settings-card="webui"]'),
              ingress: rect('[data-settings-card="ingress"]'),
              hostFieldset: rect('.settings-webui-row > fieldset'),
              portField: rect('.settings-webui-port-field'),
              subcards,
              language: rect('[data-settings-card="language"]'),
              plugin: rect('[data-settings-card="plugin"]'),
              scrollWidth: document.documentElement.scrollWidth,
              clientWidth: document.documentElement.clientWidth,
            };
        ''')
        assert abs(geo['webui']['width'] - geo['ingress']['width']) <= 2, geo
        assert geo['webui']['width'] > geo['formWidth'] * 0.75, geo
        assert geo['ingress']['width'] > geo['formWidth'] * 0.75, geo
        assert geo['portField']['left'] >= geo['hostFieldset']['right'] - 2, geo
        assert abs(geo['portField']['top'] - geo['hostFieldset']['top']) <= 4, geo
        assert geo['portField']['width'] <= 290, geo
        assert len(geo['subcards']) == 2, geo
        r1, r2 = geo['subcards']
        assert abs(r1['top'] - r2['top']) <= 2, geo
        assert r2['left'] >= r1['right'] - 2, geo
        assert abs(r1['height'] - r2['height']) <= 2, geo
        assert abs(geo['language']['top'] - geo['plugin']['top']) <= 2, geo
        assert abs(geo['language']['height'] - geo['plugin']['height']) <= 2, geo
        assert geo['scrollWidth'] <= geo['clientWidth'] + 1, geo

        # 宽屏桌面下设置页铺满内容区，右侧不留大片空柱，且上报左右两列等高均衡
        set_viewport(browser, 1920, 1080)
        wide = browser.driver.execute_script('''
            const page = document.getElementById('settings').getBoundingClientRect().width;
            const host = document.getElementById('page-scroll').clientWidth;
            const whHost = document.getElementById('settings-webhook-host').getBoundingClientRect();
            const whXpath = document.getElementById('settings-webhook-xpath').getBoundingClientRect();
            const cols = [...document.querySelectorAll('.settings-ingress-grid > *')]
              .map(el => el.getBoundingClientRect().height);
            return { page, host, whHostTop: whHost.top, whXpathTop: whXpath.top, cols };
        ''')
        assert wide['page'] >= wide['host'] * 0.9, wide
        assert abs(wide['whHostTop'] - wide['whXpathTop']) <= 2, wide
        assert abs(wide['cols'][0] - wide['cols'][1]) <= 2, wide
    finally:
        set_viewport(browser, 1440, 900)


@pytest.mark.browser
def test_settings_layout_geometry_mobile(browser):
    open_settings(browser)
    try:
        set_viewport(browser, 390, 844, mobile_device=True)
        geo = browser.driver.execute_script('''
            const subcards = [...document.querySelectorAll('.settings-ingress-grid > *')]
              .map(el => {
                const r = el.getBoundingClientRect();
                return { left: r.left, right: r.right, top: r.top, bottom: r.bottom };
              });
            return {
              subcards,
              scrollWidth: document.documentElement.scrollWidth,
              clientWidth: document.documentElement.clientWidth,
            };
        ''')
        assert len(geo['subcards']) == 2, geo
        r1, r2 = geo['subcards']
        assert r2['top'] >= r1['bottom'] - 2, geo
        assert geo['scrollWidth'] <= geo['clientWidth'] + 1, geo
    finally:
        set_viewport(browser, 1440, 900)


@pytest.mark.browser
def test_reload_plugins_locks_all_reload_buttons_without_locking_restart_or_stop(browser):
    _install_lock_matrix_env(browser)
    try:
        initial = _read_lock_matrix(browser)
        for btn_id in LOCK_MATRIX_ALL_IDS:
            assert initial[btn_id] is not None and initial[btn_id]['disabled'] is False, (btn_id, initial)
        assert initial['settings-restart-btn']['hidden'] is False

        browser.driver.execute_script("document.getElementById('dashboard-reload-plugins').click()")
        browser.wait.until(lambda _: browser.driver.execute_script(
            'return window.__lockMatrix.pending.reload.length === 1'))
        locked = _read_lock_matrix(browser)
        for btn_id in LOCK_MATRIX_RELOAD_IDS:
            assert locked[btn_id]['disabled'] is True, (btn_id, locked)
            assert locked[btn_id]['ariaBusy'] == 'true', (btn_id, locked)
            assert locked[btn_id]['text'] == '正在重载插件…', (btn_id, locked)
        for btn_id in ('dashboard-restart', 'settings-restart-btn', 'exit'):
            assert locked[btn_id]['disabled'] is False, (btn_id, locked)

        browser.driver.execute_script("clearAction('reload')")
        restored = _read_lock_matrix(browser)
        for btn_id in LOCK_MATRIX_ALL_IDS:
            assert restored[btn_id]['disabled'] is False, (btn_id, restored)
        for btn_id in LOCK_MATRIX_RELOAD_IDS:
            assert restored[btn_id]['ariaBusy'] == 'false', (btn_id, restored)
            assert restored[btn_id]['text'] == LOCK_MATRIX_RELOAD_NORMAL_LABELS[btn_id], (btn_id, restored)
    finally:
        _restore_lock_matrix_env(browser)


@pytest.mark.browser
def test_restart_olivos_locks_all_reload_restart_and_stop_buttons(browser):
    _install_lock_matrix_env(browser)
    try:
        # 仪表盘重启路径
        browser.driver.execute_script("document.getElementById('dashboard-restart').click()")
        browser.wait.until(lambda _: browser.driver.execute_script(
            'return window.__lockMatrix.pending.restart.length === 1'))
        locked = _read_lock_matrix(browser)
        for btn_id in LOCK_MATRIX_ALL_IDS:
            assert locked[btn_id]['disabled'] is True, (btn_id, locked)
        for btn_id in LOCK_MATRIX_RELOAD_IDS:
            assert locked[btn_id]['ariaBusy'] == 'false', (btn_id, locked)
            assert locked[btn_id]['text'] == LOCK_MATRIX_RELOAD_NORMAL_LABELS[btn_id], (btn_id, locked)

        browser.driver.execute_script("clearAction('restart')")
        restored = _read_lock_matrix(browser)
        for btn_id in LOCK_MATRIX_ALL_IDS:
            assert restored[btn_id]['disabled'] is False, (btn_id, restored)

        # 设置页非 same 跳转（auto_port）重启路径
        browser.driver.execute_script('''
            window.__lockMatrix.settingsRedirect = { mode: 'auto_port', host: '127.0.0.1', port: 0 };
            document.getElementById('settings-restart-btn').click();
        ''')
        browser.wait.until(lambda _: browser.driver.execute_script(
            'return state.settings.restarting && window.__lockMatrix.pending.restart.length === 2'))
        locked_settings = _read_lock_matrix(browser)
        for btn_id in LOCK_MATRIX_ALL_IDS:
            assert locked_settings[btn_id]['disabled'] is True, (btn_id, locked_settings)
        for btn_id in LOCK_MATRIX_RELOAD_IDS:
            assert locked_settings[btn_id]['ariaBusy'] == 'false', (btn_id, locked_settings)
            assert locked_settings[btn_id]['text'] == LOCK_MATRIX_RELOAD_NORMAL_LABELS[btn_id], (
                btn_id, locked_settings,
            )

        browser.driver.execute_script(
            "window.__lockMatrix.pending.restart[1].reject(new Error('cancelled'))")
        browser.wait.until(lambda _: browser.driver.execute_script('return !state.settings.restarting'))
        recovered = _read_lock_matrix(browser)
        for btn_id in LOCK_MATRIX_ALL_IDS:
            assert recovered[btn_id]['disabled'] is False, (btn_id, recovered)
    finally:
        _restore_lock_matrix_env(browser)


@pytest.mark.browser
def test_stop_olivos_locks_all_buttons_and_recovers_on_cancel_or_error(browser):
    _install_lock_matrix_env(browser)
    try:
        # 取消确认框：全部保持可点
        browser.driver.execute_script('''
            window.__lockMatrix.confirmResult = false;
            document.getElementById('exit').click();
        ''')
        cancelled = _read_lock_matrix(browser)
        for btn_id in LOCK_MATRIX_ALL_IDS:
            assert cancelled[btn_id]['disabled'] is False, (btn_id, cancelled)
        assert browser.driver.execute_script('return window.__lockMatrix.pending.exit.length') == 0

        # 确认停止且 /api/exit 挂起：全部锁定
        browser.driver.execute_script('''
            window.__lockMatrix.confirmResult = true;
            document.getElementById('exit').click();
        ''')
        browser.wait.until(lambda _: browser.driver.execute_script(
            'return window.__lockMatrix.pending.exit.length === 1'))
        locked = _read_lock_matrix(browser)
        for btn_id in LOCK_MATRIX_ALL_IDS:
            assert locked[btn_id]['disabled'] is True, (btn_id, locked)
        for btn_id in LOCK_MATRIX_RELOAD_IDS:
            assert locked[btn_id]['ariaBusy'] == 'false', (btn_id, locked)
            assert locked[btn_id]['text'] == LOCK_MATRIX_RELOAD_NORMAL_LABELS[btn_id], (btn_id, locked)

        # /api/exit 返回 { ok: true } 后仍保持锁定（实例正在停止）
        browser.driver.execute_script('''
            window.__lockMatrix.exitAfterResolve = false;
            const deferred = window.__lockMatrix.pending.exit[0];
            deferred.promise.then(() => setTimeout(() => { window.__lockMatrix.exitAfterResolve = true; }, 0));
            deferred.resolve({ ok: true });
        ''')
        browser.wait.until(lambda _: browser.driver.execute_script('return window.__lockMatrix.exitAfterResolve'))
        still_locked = _read_lock_matrix(browser)
        for btn_id in LOCK_MATRIX_ALL_IDS:
            assert still_locked[btn_id]['disabled'] is True, (btn_id, still_locked)

        # 通过 clearAction('exit') 复位后恢复可点，再验证 /api/exit 抛错后全部恢复可点
        browser.driver.execute_script("clearAction('exit')")
        reset_after_clear = _read_lock_matrix(browser)
        for btn_id in LOCK_MATRIX_ALL_IDS:
            assert reset_after_clear[btn_id]['disabled'] is False, (btn_id, reset_after_clear)

        browser.driver.execute_script('''
            window.__lockMatrix.exitRejectError = 'stop failed';
            document.getElementById('exit').click();
        ''')
        browser.wait.until(lambda _: browser.driver.execute_script(
            'return window.__lockMatrix.exitSettled === 1 && !state.actions.exit'))
        recovered = _read_lock_matrix(browser)
        for btn_id in LOCK_MATRIX_ALL_IDS:
            assert recovered[btn_id]['disabled'] is False, (btn_id, recovered)
    finally:
        _restore_lock_matrix_env(browser)


@pytest.mark.browser
def test_settings_restart_double_click_during_prefetch_fires_once(browser):
    open_settings(browser)
    result = browser.driver.execute_async_script('''
        const done = arguments[arguments.length - 1];
        const origApi = window.api;
        const origInstance = state.instance;
        const origData = state.settings.data;
        let settingsCalls = 0;
        let restartCalls = 0;
        let resolveSettings = null;
        let rejectRestart = null;
        state.instance = { instance_id: 'live', restart_supported: true, ready: true };
        state.settings.data = structuredClone(origData);
        state.settings.data.restart = { supported: true, ready: true };
        state.settings.data.items['webui.port'].pending_restart = true;
        syncRestartButton();
        window.api = (path, options) => {
          if (path === '/api/settings') {
            settingsCalls++;
            return new Promise((resolve) => { resolveSettings = resolve; });
          }
          if (path === '/api/restart' && options?.method === 'POST') {
            restartCalls++;
            return new Promise((_resolve, reject) => { rejectRestart = reject; });
          }
          return origApi(path, options);
        };
        const first = triggerSettingsRestart().catch(() => {});
        const lockedDuringPrefetch = {
          restarting: state.settings.restarting,
          settingsBtn: document.getElementById('settings-restart-btn').disabled,
          dashboardBtn: document.getElementById('dashboard-restart').disabled,
          exitBtn: document.getElementById('exit').disabled,
          reloadBtn: document.getElementById('dashboard-reload-plugins').disabled,
        };
        // 在 /api/settings 尚在飞行中时第二次触发，必须被立即拦截。
        const second = triggerSettingsRestart().catch(() => {});
        const payload = structuredClone(state.settings.data);
        payload.restart_redirect = { mode: 'auto_port', host: '127.0.0.1', port: 0 };
        resolveSettings(payload);
        setTimeout(() => {
          const snapshot = {
            settingsCalls,
            restartCalls,
            lockedDuringPrefetch,
            dialogOpen: document.getElementById('settings-restart-dialog').open,
          };
          rejectRestart?.(new Error('abort fixture'));
          Promise.allSettled([first, second]).then(() => {
            window.api = origApi;
            state.instance = origInstance;
            state.settings.data = origData;
            state.settings.restarting = false;
            closeDialogSmooth(document.getElementById('settings-restart-dialog'), { immediate: true });
            syncRestartButton();
            done(snapshot);
          });
        }, 60);
    ''')
    assert result['settingsCalls'] == 1, result
    assert result['restartCalls'] == 1, result
    assert result['dialogOpen'] is True, result
    assert result['lockedDuringPrefetch'] == {
        'restarting': True,
        'settingsBtn': True,
        'dashboardBtn': True,
        'exitBtn': True,
        'reloadBtn': True,
    }, result


@pytest.mark.browser
def test_settings_edge_cases_mapped_ipv6_null_port_and_null_base_reset(browser):
    open_settings(browser)
    result = browser.driver.execute_script('''
        const baseData = structuredClone(state.settings.data);
        // 1. effective port 为 null / 0 / "" 时不得误判为反代
        const zeroPort = structuredClone(baseData);
        zeroPort.viewer = { loopback: true, proxied: false, peer_loopback: true, peer_host: '127.0.0.1' };
        zeroPort.items['webui.port'].effective = 0;
        const nullPort = structuredClone(zeroPort);
        nullPort.items['webui.port'].effective = null;
        const emptyPort = structuredClone(zeroPort);
        emptyPort.items['webui.port'].effective = '';

        // 2. IPv4-mapped IPv6 与尾点 localhost 的回环及失联判定
        const mappedLoopback = settingsIsLoopbackHost('::ffff:127.0.0.1');
        const fqdnLoopback = settingsIsLoopbackHost('localhost.');
        const mappedNoLockout = settingsWouldLoseCurrentAccess('::ffff:127.0.0.1', '::', '127.0.0.1');
        const mappedRealLockout = settingsWouldLoseCurrentAccess('::ffff:127.0.0.1', '127.0.0.1', '192.168.1.50');

        // 3. basic.json 显式配置 nullable 字段为 null 时，点击重置应预览 null 而非 default
        const origData = state.settings.data;
        const origReset = new Set(state.settings.resetKeys);
        const origDraft = structuredClone(state.settings.draft);
        state.settings.data = structuredClone(baseData);
        state.settings.data.items['qqguild_webhook.cert'].base = null;
        state.settings.data.items['qqguild_webhook.cert'].base_is_custom = true;
        state.settings.data.items['qqguild_webhook.cert'].default = './conf/ssl/cert.pem';
        state.settings.resetKeys.add('qqguild_webhook.cert');
        const resetPreviewVal = settingsCurrentItemValue('qqguild_webhook.cert');
        state.settings.data = origData;
        state.settings.resetKeys = origReset;
        state.settings.draft = origDraft;

        return {
          zeroPortProxied: settingsDetectViewerContext(zeroPort).proxied,
          nullPortProxied: settingsDetectViewerContext(nullPort).proxied,
          emptyPortProxied: settingsDetectViewerContext(emptyPort).proxied,
          mappedLoopback,
          fqdnLoopback,
          mappedNoLockout,
          mappedRealLockout,
          resetPreviewVal,
        };
    ''')
    assert result == {
        'zeroPortProxied': False,
        'nullPortProxied': False,
        'emptyPortProxied': False,
        'mappedLoopback': True,
        'fqdnLoopback': True,
        'mappedNoLockout': False,
        'mappedRealLockout': True,
        'resetPreviewVal': None,
    }, result


@pytest.mark.browser
def test_onebot_auto_managed_hides_false_restart_banner_and_shows_calm_note(browser):
    open_settings(browser)
    driver = browser.driver
    try:
        driver.execute_script('''
            window.__autoNoteOrig = state.settings.data;
            const copy = structuredClone(state.settings.data);
            copy.items['onebot_post.host'].effective = '0.0.0.0';
            copy.items['onebot_post.host'].configured = '127.0.0.1';
            copy.items['onebot_post.host'].pending_restart = false;
            copy.items['onebot_post.host'].auto_managed = true;
            copy.items['onebot_post.port'].effective = 55001;
            copy.items['onebot_post.port'].configured = 55001;
            copy.items['onebot_post.port'].pending_restart = false;
            copy.items['onebot_post.port'].auto_managed = true;
            state.settings.data = copy;
            initSettingsDraftFromData(copy);
            renderSettingsForm();
        ''')
        assert not browser.find('#settings-restart-banner').is_displayed()
        assert browser.text('#settings-meta-onebot-host') == ''
        assert browser.find('#settings-onebot-auto-note').is_displayed()
        assert '0.0.0.0:55001' in browser.text('#settings-onebot-auto-note')
    finally:
        driver.execute_script('''
            if (window.__autoNoteOrig) {
              state.settings.data = window.__autoNoteOrig;
              initSettingsDraftFromData(window.__autoNoteOrig);
              renderSettingsForm();
              delete window.__autoNoteOrig;
            }
        ''')


@pytest.mark.browser
def test_wizard_shows_custom_ip_public_placeholder_and_updated_firewall_copy(browser):
    open_settings(browser)
    driver = browser.driver
    try:
        driver.execute_script('''
            window.__wizardIpOrigData = state.settings.data;
            const copy = structuredClone(state.settings.data);
            copy.items['webui.port'].effective = 20480;
            copy.items['webui.port'].configured = 20480;
            copy.network = {
              addresses: ['10.2.8.16'],
              public_addresses: [],
              lan_addresses: ['10.2.8.16'],
            };
            state.settings.data = copy;
            initSettingsDraftFromData(copy);
            renderSettingsForm();
        ''')
        assert driver.execute_script("return document.getElementById('settings-detect-public-ip-btn') === null")
        # 选择自定义地址并输入指定 IP，向导中应出现自定义地址、公网 IP 占位与局域网可复制项
        browser.click('input[name="settings-webui-host-mode"][value="custom"]')
        browser.replace_keys('#settings-webui-custom-host', '192.168.1.88')
        assert browser.find('#settings-non-loopback-wizard').is_displayed()
        firewall_zh = browser.text('[data-i18n="settings_wizard_firewall"]')
        assert '放行对应端口' in firewall_zh and '公网 IP' in firewall_zh and '安全组' in firewall_zh

        rows_zh = driver.execute_script('''
            return [...document.querySelectorAll('#settings-lan-urls .settings-url-row')].map(row => ({
              tag: row.querySelector('.settings-status-badge')?.textContent || '',
              url: row.querySelector('.settings-url-code')?.textContent || '',
            }));
        ''')
        assert rows_zh == [
            {'tag': '自定义', 'url': 'http://192.168.1.88:20480'},
            {'tag': '公网 IP', 'url': 'http://你的公网IP:20480'},
            {'tag': '局域网', 'url': 'http://10.2.8.16:20480'},
        ], rows_zh

        # 切换英文确认公网 IP 占位与防火墙文案均双语补全
        driver.execute_script("OlivOSI18N.setLanguage('en-US')")
        firewall_en = browser.text('[data-i18n="settings_wizard_firewall"]')
        assert 'firewall' in firewall_en.lower() and 'public ip' in firewall_en.lower()
        rows_en = driver.execute_script('''
            return [...document.querySelectorAll('#settings-lan-urls .settings-url-row')].map(row => ({
              tag: row.querySelector('.settings-status-badge')?.textContent || '',
              url: row.querySelector('.settings-url-code')?.textContent || '',
            }));
        ''')
        assert rows_en == [
            {'tag': 'Custom', 'url': 'http://192.168.1.88:20480'},
            {'tag': 'Public IP', 'url': 'http://YOUR_PUBLIC_IP:20480'},
            {'tag': 'LAN', 'url': 'http://10.2.8.16:20480'},
        ], rows_en
    finally:
        driver.execute_script('''
            OlivOSI18N.setLanguage('zh-CN');
            if (window.__wizardIpOrigData) {
              state.settings.data = window.__wizardIpOrigData;
              initSettingsDraftFromData(window.__wizardIpOrigData);
              renderSettingsForm();
              delete window.__wizardIpOrigData;
            }
        ''')


@pytest.mark.browser
def test_settings_header_alignment_advanced_grid_and_wizard_urls(browser):
    open_settings(browser)
    driver = browser.driver
    try:
        set_viewport(browser, 1920, 1080)
        # 文件路径与刷新按钮、子卡片标题与右侧等宽标识均应垂直居中平齐
        align = driver.execute_script('''
            const cy = (el) => {
              const r = el.getBoundingClientRect();
              return r.top + r.height / 2;
            };
            const fileCy = cy(document.getElementById('settings-file-path'));
            const refreshCy = cy(document.getElementById('settings-refresh-btn'));
            const heads = [...document.querySelectorAll('.settings-subcard-head')]
              .filter(h => h.querySelector('h3') && h.querySelector('.hint.mono')
                && h.getBoundingClientRect().width > 0)
              .map(h => ({
                title: h.querySelector('h3').textContent.trim(),
                titleCy: cy(h.querySelector('h3')),
                metaCy: cy(h.querySelector('.hint.mono')),
                metaMarginBottom: parseFloat(getComputedStyle(h.querySelector('.hint.mono')).marginBottom) || 0,
              }));
            return {
              fileDiff: Math.abs(fileCy - refreshCy),
              fileMarginBottom: parseFloat(
                getComputedStyle(document.getElementById('settings-file-path')).marginBottom
              ) || 0,
              heads,
            };
        ''')
        assert align['fileMarginBottom'] == 0, align
        assert align['fileDiff'] <= 2, align
        assert len(align['heads']) >= 3, align
        for h in align['heads']:
            assert h['metaMarginBottom'] == 0, h
            assert abs(h['titleCy'] - h['metaCy']) <= 2, h

        # 展开高级设置：三张分组卡片等高并排，日志级别/通道勾选项为横向行内排布
        driver.execute_script('''
            const details = document.querySelector('details.settings-advanced');
            if (details) details.open = true;
        ''')
        adv = driver.execute_script('''
            const cards = [...document.querySelectorAll('.settings-advanced-top-grid > .settings-advanced-subcard')]
              .map(el => {
                const r = el.getBoundingClientRect();
                return { top: r.top, height: r.height, left: r.left, right: r.right };
              });
            const chips = [...document.querySelectorAll('.settings-check-item')].map(el => {
              const input = el.querySelector('input').getBoundingClientRect();
              const text = el.querySelector('span').getBoundingClientRect();
              return {
                text: el.textContent.trim(),
                sideBySide: text.left >= input.right - 1,
                dy: Math.abs((text.top + text.height / 2) - (input.top + input.height / 2)),
              };
            });
            return {
              cards,
              chips,
              scrollWidth: document.documentElement.scrollWidth,
              clientWidth: document.documentElement.clientWidth,
            };
        ''')
        assert len(adv['cards']) == 3, adv
        assert abs(adv['cards'][0]['top'] - adv['cards'][1]['top']) <= 2, adv
        assert abs(adv['cards'][1]['top'] - adv['cards'][2]['top']) <= 2, adv
        assert abs(adv['cards'][0]['height'] - adv['cards'][1]['height']) <= 2, adv
        assert abs(adv['cards'][1]['height'] - adv['cards'][2]['height']) <= 2, adv
        assert len(adv['chips']) >= 10, adv
        assert all(c['sideBySide'] and c['dy'] <= 3 for c in adv['chips']), adv
        assert adv['scrollWidth'] <= adv['clientWidth'] + 1, adv

        # 宽屏局域网/公网访问向导：3 条地址自适应排成多列网格，不再拉长右侧空白
        driver.execute_script('''
            window.__wizardGridOrigData = state.settings.data;
            const copy = structuredClone(state.settings.data);
            copy.items['webui.port'].effective = 20480;
            copy.items['webui.port'].configured = 20480;
            copy.network = {
              addresses: ['10.2.8.16', '172.19.0.1'],
              public_addresses: [],
              lan_addresses: ['10.2.8.16', '172.19.0.1'],
            };
            state.settings.data = copy;
            initSettingsDraftFromData(copy);
            renderSettingsForm();
        ''')
        browser.click('input[name="settings-webui-host-mode"][value="all"]')
        browser.wait.until(lambda _: browser.find('#settings-wizard-collapse').get_attribute('data-open') == 'true')
        wizard_geo = driver.execute_script('''
            const rows = [...document.querySelectorAll('#settings-lan-urls .settings-url-row')]
              .map(el => {
                const r = el.getBoundingClientRect();
                return { top: r.top, left: r.left, right: r.right, height: r.height };
              });
            return { rows };
        ''')
        assert len(wizard_geo['rows']) == 3, wizard_geo
        assert abs(wizard_geo['rows'][0]['top'] - wizard_geo['rows'][1]['top']) <= 2, wizard_geo
        assert wizard_geo['rows'][1]['left'] >= wizard_geo['rows'][0]['right'] - 2, wizard_geo
    finally:
        driver.execute_script('''
            const details = document.querySelector('details.settings-advanced');
            if (details) details.open = false;
            if (window.__wizardGridOrigData) {
              state.settings.data = window.__wizardGridOrigData;
              initSettingsDraftFromData(window.__wizardGridOrigData);
              renderSettingsForm();
              delete window.__wizardGridOrigData;
            }
        ''')
        set_viewport(browser, 1440, 900)


@pytest.mark.browser
def test_raw_json_live_preview_diagnostics_and_collapse_animation(browser):
    driver = browser.driver
    driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
        'features': [{'name': 'prefers-reduced-motion', 'value': 'no-preference'}],
    })
    try:
        open_raw_mode(browser)
        # 切换展开改动预览：应启用平滑 grid-template-rows 过渡动画
        browser.click('#settings-raw-diff-toggle')
        browser.wait.until(lambda _: browser.find('#settings-raw-diff-collapse').get_attribute('data-open') == 'true')
        anim = driver.execute_script('''
            const el = document.getElementById('settings-raw-diff-collapse');
            const cs = getComputedStyle(el);
            return {
              display: cs.display,
              transitionProperty: cs.transitionProperty,
              transitionDuration: cs.transitionDuration,
            };
        ''')
        assert anim['display'] == 'grid', anim
        assert 'grid-template-rows' in anim['transitionProperty'], anim
        assert any(
            float(part.rstrip('s')) > 0
            for part in anim['transitionDuration'].split(',')
            if part.strip().endswith('s')
        ), anim

        # 不点击“校验配置”，直接编辑文本：应自动触发实时校验并刷新改动预览与诊断状态
        doc = {'system': {'name': 'LivePreviewBot'}}
        set_raw_text(browser, json.dumps(doc, indent=4))
        browser.wait.until(
            lambda _: 'LivePreviewBot' in browser.text('#settings-raw-diff-list')
            and '校验通过' in browser.text('#settings-raw-diag-status')
        )
        assert browser.find('#settings-raw-save-btn').is_enabled()

        # 输入语法错误：实时诊断出现错误条目并禁用保存
        set_raw_text(browser, '{\n  "system": }\n')
        browser.wait.until(
            lambda _: browser.driver.execute_script(
                "return document.querySelectorAll('#settings-raw-errors-list .settings-diag-error').length > 0"
            )
        )
        assert not browser.find('#settings-raw-save-btn').is_enabled()

        # 修正后自动恢复校验通过并启用保存
        set_raw_text(browser, json.dumps({'system': {'name': 'RecoveredBot'}}, indent=4))
        browser.wait.until(
            lambda _: browser.driver.execute_script(
                "return document.querySelectorAll('#settings-raw-errors-list .settings-diag-error').length === 0"
            )
            and 'RecoveredBot' in browser.text('#settings-raw-diff-list')
            and browser.find('#settings-raw-save-btn').is_enabled()
        )

        # 收起改动预览：过渡期间保持挂载直至动画完成再隐藏
        browser.click('#settings-raw-diff-toggle')
        assert browser.find('#settings-raw-diff-collapse').get_attribute('data-open') == 'false'
        browser.wait.until(lambda _: browser.find('#settings-raw-diff-collapse').get_attribute('hidden') is not None)
    finally:
        driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
            'features': [{'name': 'prefers-reduced-motion', 'value': 'reduce'}],
        })
