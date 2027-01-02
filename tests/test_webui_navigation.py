"""真实浏览器验证插件分组、独立功能页面、保活及响应式侧栏。"""

import asyncio
import base64
import json
import re
import queue
import threading
import time
from types import SimpleNamespace
from urllib.parse import unquote

import olivos_booter
import pytest

import OlivOS
from OlivOS.webUI import pageAPI, resourceAPI
from webui_test_support import ChromeSession, QQBindRemote, login_ui, make_host


PAGE = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<style>
:root { color-scheme: light dark; }
body { margin: 0; padding: 32px; font: 15px/1.7 system-ui; }
h1 { margin: 0 0 12px; font-size: 24px; }
p { color: #73808e; }
label { display: grid; gap: 8px; max-width: 480px; }
input, button { font: inherit; padding: 10px 14px; border: 1px solid #90b3c5; border-radius: 6px; }
button { margin: 20px 0; cursor: pointer; }
output { display: block; color: #1593bb; }
</style><h1>TITLE</h1><p>多页面插件 · 功能页面验证</p>
<label>页面内容<input id="draft" placeholder="输入后切换页面，内容会保留"></label>
<button id="request">验证消息回包</button><output id="reply">等待操作</output>
<script>
window.pageIdentity = Math.random();
document.getElementById('request').onclick = () => {
  const id = location.pathname + '-' + Date.now();
  window.pendingRequest = id;
  parent.postMessage({type: 'olivos:plugin_event', event: 'verify', request_id: id,
    payload: {page: location.pathname, value: document.getElementById('draft').value}}, '*');
};
window.addEventListener('message', event => {
  if (event.source !== parent || event.data?.type !== 'olivos:plugin_reply') return;
  if (event.data.request_id !== window.pendingRequest) return;
  document.getElementById('reply').textContent = event.data.payload.text;
});
</script></html>'''


@pytest.fixture
def navigation_host(tmp_path):
    host = make_host(root_path=tmp_path, rx_queue=queue.Queue(), control_queue=queue.Queue(),
                     server_conf={'host': '127.0.0.1', 'port': 0})
    for namespace, name, entries in [
        ('multi', '多页面插件', [('首页', 'webui/index.html'), ('配置管理', 'webui/settings/index.html'),
                            ('工具面板', 'webui/tools/index.html')]),
        ('single', '独立插件', [('功能首页', 'webui/index.html')]),
    ]:
        source = tmp_path / 'plugin/app' / namespace
        pages = []
        for title, path in entries:
            file = source / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(PAGE.replace('TITLE', title), encoding='utf-8')
            pages.append({'title': title, 'type': 'iframe', 'path': path})
        resources, pages = resourceAPI.declaration(source, {'webui_config': pages})
        host.plugin_roots[namespace] = str(source)
        host.plugin_webui_paths[namespace] = resources
        host.plugin_pages.extend(dict(page, namespace=namespace) for page in pages)
        host.plugins[namespace] = [name, '1.0', 'OlivOS', [], '分组导航测试', '', 1]
    stopped = threading.Event()
    host.test_update_requests = queue.Queue()

    def bus():
        while not stopped.is_set():
            try:
                packet = host.Proc_info.control_queue.get(timeout=0.1)
            except queue.Empty:
                continue
            if packet.action in ('update_check', 'update_channel', 'update_install', 'update_cancel', 'restart_total'):
                host.test_update_requests.put(packet)
            if packet.action == 'webui_accounts':
                host.commit_accounts(packet.key['request_id'], {})
            if packet.action != 'send':
                continue
            data = packet.key.get('data', {})
            if data.get('action') == 'plugin_menu' and data.get('webui'):
                event = OlivOS.API.Event(packet, Proc=OlivOS.pluginAPI.shallow(
                    control_queue=host.Proc_info.control_queue))
                event.plugin_info.update(namespace=data['namespace'], control_queue=host.Proc_info.control_queue)
                event.send('webui', event.data.webui['request_id'], {'text': '回包成功：' + event.data.payload['value']})
            elif data.get('action') == 'webui_reply':
                host.consume(packet)

    workers = [threading.Thread(target=target, daemon=True) for target in (host.run, bus)]
    for worker in workers:
        worker.start()
    try:
        assert host.ready.wait(5) and host.error is None
        host.plugin_pages.insert(1, {'namespace': 'multi', 'type': 'link', 'title': '使用说明',
                                     'url': f"http://127.0.0.1:{host.config['port']}/api/health"})
        yield host
    finally:
        stopped.set()
        host.on_terminate()
        for worker in workers:
            worker.join(timeout=5)


@pytest.fixture
def browser(navigation_host, chrome_session):
    from selenium.common.exceptions import StaleElementReferenceException
    from selenium.webdriver.common.action_chains import ActionChains
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait

    url = f"http://127.0.0.1:{navigation_host.config['port']}"
    driver = chrome_session.prepare(url)
    wait = WebDriverWait(driver, 10)

    def locate(selector):
        return driver.find_element(By.CSS_SELECTOR, selector)

    def plain_text_keys(keys):
        # WebDriver 的特殊键位于私有区，普通文本才需要做幂等重放。
        return all(
            isinstance(key, str) and all(
                not ('\ue000' <= char <= '\ue05f') for char in key)
            for key in keys
        )

    def restore_field_value(field, value):
        driver.execute_script('''
            const node = arguments[0];
            const proto = node.tagName === 'TEXTAREA'
              ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
            const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
            setter.call(node, arguments[1]);
            node.dispatchEvent(new Event('input', {bubbles: true}));
            node.dispatchEvent(new Event('change', {bubbles: true}));
        ''', field, value)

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

        @property
        def accessible_name(self):
            return self._retry(lambda element: element.accessible_name)

        def get_attribute(self, name):
            return self._retry(lambda element: element.get_attribute(name))

        def is_displayed(self):
            return self._retry(lambda element: element.is_displayed())

        def is_enabled(self):
            return self._retry(lambda element: element.is_enabled())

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
                            restore_field_value(field, initial_value)
                    attempted = True
                    field.send_keys(*keys)
                    return True
                except StaleElementReferenceException:
                    return False
            wait.until(attempt)

        def find_element(self, by, value):
            return self.raw().find_element(by, value)

        def find_elements(self, by, value):
            return self.raw().find_elements(by, value)

        def __eq__(self, other):
            other = other.raw() if isinstance(other, Element) else other
            return self.raw() == other

        def __repr__(self):
            return f'Element({self.selector!r})'

    def find(selector):
        return Element(selector)

    def click(selector):
        def click_when_ready(_):
            # 统计轮询会重建局部节点；点击前重新定位，stale 时交给 wait 重试。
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
            # 统计轮询会重建进程树等局部节点；悬停前重新定位，stale 时交给 wait 重试。
            try:
                element = locate(selector)
                if not element.is_displayed():
                    return False
                driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", element)
                ActionChains(driver).move_to_element(element).perform()
            except StaleElementReferenceException:
                return False
            return True
        wait.until(hover_when_ready)

    def type_text(selector, text):
        # Chrome 158 对 sandbox iframe 内输入框的可交互性判定更严格，
        # 先点击聚焦，避免直接 send_keys 被 ChromeDriver 拒绝。
        field = find(selector)
        field.click()
        field.send_keys(text)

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

    def open_sidebar():
        if not driver.execute_script(
                'return matchMedia("(max-width: 800px), (orientation: portrait)").matches'):
            return
        if driver.execute_script("return document.getElementById('shell').dataset.sidebarOpen === 'true'"):
            return
        click('#sidebar-toggle')
        wait.until(lambda _: driver.execute_script('''
            const sidebar = document.getElementById('sidebar');
            return document.getElementById('shell').dataset.sidebarOpen === 'true' &&
              sidebar.getBoundingClientRect().left >= -1 &&
              sidebar.getAnimations().every(animation => animation.playState === 'finished');
        '''))

    def select(path='webui/index.html', namespace='multi'):
        open_sidebar()
        selector = f'.plugin-link-entry[data-plugin-namespace="{namespace}"][data-plugin-path="{path}"]'
        driver.execute_script('document.querySelector(arguments[0]).scrollIntoView({block: "center"})', selector)
        click(selector)
        wait.until(lambda _: driver.execute_script('return !!state.frame && !state.frame.hidden'))
        driver.switch_to.frame(driver.execute_script('return state.frame'))
        wait.until(lambda _: driver.execute_script('return !!window.pageIdentity'))
        return driver.execute_script('return window.pageIdentity')

    def wait_plugin_events():
        wait.until(lambda _: driver.execute_script(
            'return state.seenEvents.has(arguments[0])', navigation_host.sequence))
        driver.execute_async_script(
            'const done = arguments[0];'
            'Promise.resolve(state.pluginEventChain).then(() => done(true), () => done(true));')

    driver.get(url)
    login_ui(driver, navigation_host.test_password)
    yield SimpleNamespace(driver=driver, wait=wait, find=find, click=click, hover=hover, press=press, release=release,
                          text=text, attribute=attribute, type_text=type_text,
                          select=select, open_sidebar=open_sidebar,
                          wait_plugin_events=wait_plugin_events, host=navigation_host)


def toast_text(browser):
    return browser.driver.execute_script(
        "return [...document.querySelectorAll('#toast-stack .toast-message')].at(-1)?.textContent || ''")


def wait_for_toast_kind(browser, message):
    # 正文写入 DOM 时入场动画可能仍完全透明。一次读取同一条可见通知，避免两次查询命中不同帧。
    return browser.wait.until(lambda driver: driver.execute_script('''
        const toast = document.querySelector('#toast-stack .toast:last-child');
        if (!toast || toast.querySelector('.toast-message').innerText !== arguments[0]) return null;
        const label = toast.querySelector('.toast-kind');
        return label.checkVisibility({opacityProperty: true, visibilityProperty: true}) ? label.innerText : null;
    ''', message))


def set_viewport(browser, width, height, *, mobile_device=False):
    """切换视口，并等侧边栏完成移动端/桌面端模式同步。

    matchMedia 命中是同步的，但它派发的 change 事件是异步的，aria-expanded /
    aria-hidden 要等监听器跑完才更新；只等 matchMedia 就断言会读到上一档视口的旧值。
    """
    driver = browser.driver
    # 侧边栏媒体查询还包含纵向视口，宽大于 800px 的竖屏同样属于移动侧栏模式。
    mobile = width <= 800 or height > width
    driver.execute_cdp_cmd('Emulation.setDeviceMetricsOverride', {
        'width': width, 'height': height, 'deviceScaleFactor': 1, 'mobile': mobile_device})
    browser.wait.until(lambda _: driver.execute_script(
        '''
        const mobile = matchMedia('(max-width: 800px), (orientation: portrait)').matches;
        const sidebar = document.getElementById('sidebar');
        const synced = mobile
            ? sidebar.getAttribute('aria-hidden') === 'true'
            : !sidebar.hasAttribute('aria-hidden');
        return mobile === arguments[0] && synced &&
            sidebar.getAnimations().every(animation => animation.playState === 'finished');
        ''', mobile))


@pytest.mark.browser
@pytest.mark.parametrize('field', ['password', 'server.access_token', 'appsecret', 'token', 'cookie', 'key'])
def test_secret_visibility_toggle_preserves_value_and_does_not_submit(browser, field):
    browser.driver.execute_script("""
        const field = arguments[0];
        state.draft = {password: 'fixture-secret', server: {access_token: 'fixture-secret'},
          extends: {[field]: 'fixture-secret'}};
        const attribute = ['password', 'server.access_token'].includes(field) ? 'data-field' : 'data-extend';
        $('account-fields').replaceChildren();
        fieldInput({name: field, title: 'Secret'}, $('account-fields'), attribute);
    """, field)
    result = browser.driver.execute_async_script("""
        const done = arguments[0];
        const input = document.querySelector('#account-fields input');
        const toggle = input.parentElement.querySelector('button');
        const initial = input.type;
        const closed = toggle.innerHTML;
        toggle.click();
        setTimeout(() => {
          const shown = input.type;
          const opened = toggle.innerHTML;
          toggle.click();
          setTimeout(() => done([initial, shown, input.type, input.value, toggle.type,
            closed !== opened && toggle.innerHTML === closed]), 0);
        }, 0);
    """)
    assert result == ['password', 'text', 'password', 'fixture-secret', 'button', True]


@pytest.mark.browser
@pytest.mark.parametrize('page', ['login', 'accounts'])
def test_password_eye_icon_matches_next_action(browser, page):
    if page == 'login':
        browser.click('#logout')
        field = '#token'
        form = '#login-form'
    else:
        browser.click('[data-page="accounts"]')
        browser.click('#add-account')
        field = '#account-form [data-field="password"]'
        form = '#account-dialog'
        if browser.driver.find_elements('css selector', '#account-extra-fields [data-field="password"]'):
            browser.click('#account-form details summary')

    browser.type_text(field, 'fixture-password')
    toggle = f'{field} + .secret-toggle'

    def check(input_type, action, svg_element):
        assert browser.find(form).is_displayed()
        secret = browser.find(field)
        assert secret.get_attribute('type') == input_type and secret.get_attribute('value') == 'fixture-password'
        assert browser.find(toggle).get_attribute('aria-label') == action
        assert browser.find(toggle).get_attribute('title') == action
        assert browser.find(f'{toggle} svg > {svg_element}:last-child').is_displayed()

    check('password', '显示内容', 'circle')
    browser.click(toggle)
    check('text', '隐藏内容', 'path')
    browser.click(toggle)
    check('password', '显示内容', 'circle')


@pytest.mark.browser
def test_plugin_navigation_groups_multiple_entries_and_directly_opens_single(browser):
    assert browser.find('.plugin-page-group[data-plugin-namespace="multi"] .plugin-group-count').text == '4'
    assert browser.find('.plugin-page-group[data-plugin-namespace="single"] .plugin-single-entry').is_displayed()
    browser.select(namespace='single')
    assert browser.find('h1').text == '功能首页'


@pytest.mark.browser
def test_plugin_navigation_always_shows_namespace_and_uses_page_title_for_single(browser):
    browser.driver.switch_to.default_content()
    multi = '.plugin-page-group[data-plugin-namespace="multi"]'
    single = '.plugin-page-group[data-plugin-namespace="single"]'
    assert browser.text(f'{multi} .plugin-group-namespace') == 'multi'
    assert browser.text(f'{single} .plugin-group-name') == '功能首页'
    assert browser.text(f'{single} .plugin-group-namespace') == 'single'
    assert browser.attribute(f'{single} .plugin-single-entry', 'title') == '独立插件'
    child = f'{multi} [data-plugin-path="webui/settings/index.html"]'
    assert browser.attribute(child, 'title') == '配置管理'
    assert browser.attribute(child, 'aria-label') == '配置管理（multi）'


@pytest.mark.browser
def test_plugin_menu_dialog_shows_namespace_priority_and_info(browser):
    browser.click('[data-page="plugins"]')
    browser.wait.until(lambda _: browser.driver.execute_script(
        'return document.querySelectorAll("#plugin-rows .plugin-card").length') == 2)
    browser.click('#plugin-rows .plugin-card[data-plugin-namespace="single"] .actions button:last-child')
    browser.wait.until(lambda _: browser.driver.execute_script(
        'return document.getElementById("menu-dialog").open'))
    assert browser.find('#menu-title').text == '独立插件'
    assert browser.text('#menu-version') == '1.0'
    labels = browser.driver.execute_script(
        'return [...document.querySelectorAll("#menu-meta dt")].map(item => item.textContent)')
    assert labels == ['命名空间', '优先级', '介绍']
    assert browser.find('#menu-namespace').text == 'single'
    assert browser.find('#menu-priority').text == '1（默认）'
    assert browser.find('#menu-info').text == '分组导航测试'


@pytest.mark.browser
def test_plugin_menu_priority_refreshes_while_dialog_open(browser):
    from selenium.webdriver.common.keys import Keys

    browser.click('[data-page="plugins"]')
    browser.wait.until(lambda _: browser.driver.execute_script(
        'return document.querySelectorAll("#plugin-rows .plugin-card").length') == 2)
    browser.click('#plugin-rows .plugin-card[data-plugin-namespace="single"] .actions button:last-child')
    browser.wait.until(lambda _: browser.driver.execute_script(
        'return document.getElementById("menu-dialog").open'))
    assert browser.find('#menu-priority').text == '1（默认）'
    field = '#menu-priority-input'
    browser.find(field).send_keys(Keys.CONTROL, 'a', Keys.NULL, '75', Keys.TAB)
    # 模拟另一个会话调整优先级：宿主只广播 priority_only，弹窗需要跟着刷新。
    with browser.host.lock:
        browser.host.plugin_priority['single'] = {
            'default': 1, 'user': 50, 'effective': 50, 'source': 'user'}
        browser.host.publish('events', {'type': 'plugins', 'ready': True, 'priority_only': True})
    browser.wait.until(
        lambda _: browser.find('#menu-priority').text == '50（默认 1）')
    assert browser.attribute(field, 'value') == '75'


def configure_backend_market(host, extra_sources=None):
    import copy
    from OlivOS.webUI import pluginMarketAPI

    sources = [copy.deepcopy(pluginMarketAPI.BUILTIN_OFFICIAL_SOURCE)]
    if extra_sources:
        sources.extend(copy.deepcopy(extra_sources))
    config = pluginMarketAPI.validate_and_normalize_market_config({
        'download_mode': 'backend',
        'sources': sources,
    })
    pluginMarketAPI.save_market_config_document(host.root, config)


@pytest.mark.browser
def test_market_title_and_settings_use_theme_and_valid_fractional_timeout(browser, monkeypatch):
    from test_plugin_market import OFFICIAL_URL, FakeResponse, entry_raw, index_raw, install_fake_network

    configure_backend_market(browser.host)
    install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, index_raw([entry_raw()])),
    })
    browser.click('[data-page="themes"]')
    browser.click('#theme-list .theme-card[data-theme-id="fluent"]')
    browser.click('#theme-mode-switch button:nth-child(2)')
    browser.click('[data-page="plugins"]')
    browser.click('#plugin-tab-market')
    title = '#market-featured-grid .market-card-title-btn'
    browser.wait.until(lambda _: browser.driver.find_elements('css selector', title))
    browser.hover(title)
    assert browser.driver.execute_script('''
        const button = document.querySelector(arguments[0]);
        return button.matches(':hover') && getComputedStyle(button).color !==
          getComputedStyle(button.closest('.plugin-card')).backgroundColor;
    ''', title)
    browser.click(title)
    assert browser.find('#market-detail-back.market-detail-back').is_displayed()
    browser.click('#market-detail-back')
    browser.click('#market-settings-btn')
    browser.click('#plugin-market-settings-dialog details:has(#market-cfg-timeout) > summary')
    timeout = browser.find('#market-cfg-timeout')
    timeout.raw().clear()
    timeout.send_keys('1.5')
    assert browser.driver.execute_script("return document.querySelector('#market-cfg-timeout').checkValidity()")


@pytest.mark.browser
def test_market_mobile_layout_across_themes(browser, monkeypatch):
    from test_plugin_market import OFFICIAL_URL, FakeResponse, entry_raw, index_raw, install_fake_network

    configure_backend_market(browser.host)
    install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, index_raw([entry_raw()])),
    })
    driver = browser.driver
    browser.click('[data-page="plugins"]')
    browser.click('#plugin-tab-market')
    browser.wait.until(lambda _: driver.find_elements('css selector', '#market-featured-grid .market-card-title-btn'))
    themes = [
        'classic', 'console', 'dashboard', 'dense-ai', 'dense-ai-plus', 'fluent',
        'metro', 'olivos-avant-garde', 'olivos-neo-brutalism', 'olivos-tech',
        'prts', 'tactical-terminal', 'golden-strawberry', 'delicious-fruit', 'lanota', 'arcaea',
    ]
    try:
        set_viewport(browser, 390, 844, mobile_device=True)
        for theme in themes:
            driver.execute_script('OlivOSThemes.apply(arguments[0])', theme)
            browser.wait.until(
                lambda _, target=theme: driver.execute_script(
                    'return document.documentElement.dataset.themeId === arguments[0]', target))
            metrics = driver.execute_script('''
                const form = document.querySelector('#market-hero-form');
                const input = document.querySelector('#market-hero-search');
                const button = form.querySelector('button[type="submit"]');
                const actions = document.querySelector('#market-view-home .market-section-actions');
                const stats = document.querySelector('#market-stats-grid');
                const fileReload = document.getElementById('plugin-files-pending');
                const marketBanner = document.getElementById('market-alert-banner');
                const fileHidden = fileReload.hidden;
                const bannerHidden = marketBanner.hidden;
                fileReload.hidden = false;
                marketBanner.hidden = false;
                marketBanner.classList.add('market-reload-callout');
                const reloadBox = (node) => {
                  const style = getComputedStyle(node);
                  const probe = document.createElement('span');
                  probe.style.backgroundColor = 'color-mix(in srgb, var(--toast-warning) 14%, var(--panel))';
                  probe.style.border = '1px solid color-mix(in srgb, var(--toast-warning) 55%, var(--line))';
                  node.append(probe);
                  const probeStyle = getComputedStyle(probe);
                  const expected = {
                    background: probeStyle.backgroundColor,
                    border: probeStyle.borderTopColor,
                  };
                  probe.remove();
                  return {
                    widths: [style.borderTopWidth, style.borderRightWidth,
                      style.borderBottomWidth, style.borderLeftWidth],
                    colors: [style.borderTopColor, style.borderRightColor,
                      style.borderBottomColor, style.borderLeftColor],
                    background: style.backgroundColor,
                    expected,
                  };
                };
                const fileReloadBox = reloadBox(fileReload);
                const marketReloadBox = reloadBox(marketBanner);
                const reloadClean = [fileReloadBox, marketReloadBox].every((box) => (
                  box.widths.every((width) => width === '1px')
                  && box.colors.every((color) => color === box.expected.border)
                  && box.background === box.expected.background
                ));
                fileReload.hidden = fileHidden;
                marketBanner.hidden = bannerHidden;
                marketBanner.classList.remove('market-reload-callout');
                const fr = form.getBoundingClientRect();
                const br = button.getBoundingClientRect();
                const ir = input.getBoundingClientRect();
                const ar = actions.getBoundingClientRect();
                const sectionHead = actions.closest('.market-section-head');
                const shr = sectionHead ? sectionHead.getBoundingClientRect() : ar;
                const top = document.getElementById('back-to-top');
                const tr = top && !top.hidden ? top.getBoundingClientRect() : null;
                const moreBtn = document.getElementById('market-more-actions-btn');
                const moreMenu = document.getElementById('market-more-actions-menu');
                const review = document.getElementById('market-review-draft');
                const mr = moreBtn ? moreBtn.getBoundingClientRect() : null;
                const rr = review ? review.getBoundingClientRect() : null;
                const mmStyle = moreMenu ? getComputedStyle(moreMenu) : null;
                return {
                  btnAtRight: fr.right - br.right <= 18,
                  btnInline: br.left >= ir.right - 1
                    && Math.abs((br.top + br.height / 2) - (ir.top + ir.height / 2)) <= 6,
                  moreBtnVisible: Boolean(mr && mr.width > 0 && mr.left >= -1 && mr.right <= innerWidth + 1),
                  moreMenuClosed: Boolean(mmStyle && (mmStyle.display === 'none' || mmStyle.visibility === 'hidden')),
                  reviewVisible: Boolean(rr && rr.width > 0 && rr.left >= -1 && rr.right <= innerWidth + 1),
                  reviewLeftOfMore: Boolean(rr && mr && rr.left < mr.left && rr.top < mr.bottom && rr.bottom > mr.top),
                  actionsPadding: getComputedStyle(actions).paddingRight,
                  actionsRightAligned: shr.right - ar.right <= 1,
                  statsMargin: getComputedStyle(stats).marginTop,
                  reloadClean,
                  reloadBoxes: [fileReloadBox, marketReloadBox],
                  overlapTop: Boolean(tr && !(ar.right < tr.left || ar.left > tr.right ||
                    ar.bottom < tr.top || ar.top > tr.bottom)),
                  overflow: document.documentElement.scrollWidth - window.innerWidth,
                };
            ''')
            assert metrics['btnAtRight'] and metrics['btnInline'], (theme, metrics)
            assert metrics['moreBtnVisible'] and metrics['moreMenuClosed'], (theme, metrics)
            assert metrics['reviewVisible'] and metrics['reviewLeftOfMore'], (theme, metrics)
            assert metrics['actionsPadding'] == '0px', (theme, metrics)
            assert metrics['actionsRightAligned'], (theme, metrics)
            assert metrics['statsMargin'] == '16px', (theme, metrics)
            assert metrics['reloadClean'], (theme, metrics)
            assert not metrics['overlapTop'], (theme, metrics)
            assert metrics['overflow'] <= 1, (theme, metrics)

        browser.click('#market-more-actions-btn')
        browser.wait.until(lambda _: driver.execute_script(
            "return document.querySelector('.market-top-actions').classList.contains('is-more-open')"))
        more_metrics = driver.execute_script('''
            const menu = document.getElementById('market-more-actions-menu');
            const review = document.getElementById('market-review-draft');
            const mr = menu.getBoundingClientRect();
            const rr = review.getBoundingClientRect();
            const style = getComputedStyle(menu);
            return {
              display: style.display,
              visibility: style.visibility,
              withinViewport: mr.left >= -1 && mr.right <= innerWidth + 1
                && mr.top >= -1 && mr.bottom <= innerHeight + 1,
              reviewVisible: rr.width > 0 && rr.left >= -1 && rr.right <= innerWidth + 1,
              controlCount: menu.querySelectorAll('button').length,
              toggleExpanded: document.getElementById('market-more-actions-btn').getAttribute('aria-expanded'),
              overflow: document.documentElement.scrollWidth - window.innerWidth,
            };
        ''')
        assert more_metrics['display'] == 'flex', more_metrics
        assert more_metrics['visibility'] == 'visible', more_metrics
        assert more_metrics['withinViewport'], more_metrics
        assert more_metrics['reviewVisible'], more_metrics
        assert more_metrics['controlCount'] >= 8, more_metrics
        assert more_metrics['toggleExpanded'] == 'true', more_metrics
        assert more_metrics['overflow'] <= 1, more_metrics
        browser.click('#market-more-actions-btn')
        browser.wait.until(lambda _: not driver.execute_script(
            "return document.querySelector('.market-top-actions').classList.contains('is-more-open')"))

        # 移动端筛选按钮打开筛选弹窗（不能被侧栏 aside 规则拦截/挪出视口）
        browser.click('#market-nav-browse')
        browser.wait.until(lambda _: driver.find_elements(
            'css selector', '#market-browse-layout .market-plugin-card'))
        browser.click('#market-mobile-filter-btn')
        browser.wait.until(lambda _: driver.execute_script('''
            const dialog = document.getElementById('market-filters-dialog');
            const panel = document.getElementById('market-filters-aside');
            const style = getComputedStyle(panel);
            return dialog.open && style.display !== 'none' && style.visibility !== 'hidden';
        '''))
        for theme in themes:
            driver.execute_script('OlivOSThemes.apply(arguments[0])', theme)
            browser.wait.until(
                lambda _, target=theme: driver.execute_script(
                    'return document.documentElement.dataset.themeId === arguments[0]', target))
            filter_metrics = driver.execute_script('''
                const dialog = document.getElementById('market-filters-dialog');
                const panel = document.getElementById('market-filters-aside');
                const button = document.getElementById('market-mobile-filter-btn');
                const sidebar = document.getElementById('sidebar');
                const style = getComputedStyle(panel);
                const rect = panel.getBoundingClientRect();
                const dr = dialog.getBoundingClientRect();
                const btnRect = button.getBoundingClientRect();
                const sidebarRect = sidebar.getBoundingClientRect();
                const sidebarVisible = getComputedStyle(sidebar).visibility !== 'hidden'
                  && sidebarRect.width > 0 && sidebarRect.right > 0;
                const overlapSidebar = sidebarVisible && !(
                  dr.right < sidebarRect.left || dr.left > sidebarRect.right
                  || dr.bottom < sidebarRect.top || dr.top > sidebarRect.bottom);
                return {
                  tag: panel.tagName,
                  dialogOpen: dialog.open,
                  dialogTag: dialog.tagName,
                  display: style.display,
                  visibility: style.visibility,
                  pointerEvents: style.pointerEvents,
                  withinViewport: rect.left >= -1 && rect.right <= innerWidth + 1
                    && rect.width > 80 && rect.height > 40,
                  dialogWithinViewport: dr.left >= -1 && dr.right <= innerWidth + 1
                    && dr.top >= -1 && dr.bottom <= innerHeight + 1,
                  btnVisible: btnRect.width > 0 && btnRect.left >= -1 && btnRect.right <= innerWidth + 1,
                  expanded: button.getAttribute('aria-expanded'),
                  overlapSidebar,
                  overflow: document.documentElement.scrollWidth - window.innerWidth,
                };
            ''')
            assert filter_metrics['tag'] == 'SECTION', (theme, filter_metrics)
            assert filter_metrics['dialogOpen'], (theme, filter_metrics)
            assert filter_metrics['dialogTag'] == 'DIALOG', (theme, filter_metrics)
            assert filter_metrics['display'] == 'flex', (theme, filter_metrics)
            assert filter_metrics['visibility'] == 'visible', (theme, filter_metrics)
            assert filter_metrics['pointerEvents'] != 'none', (theme, filter_metrics)
            assert filter_metrics['withinViewport'], (theme, filter_metrics)
            assert filter_metrics['dialogWithinViewport'], (theme, filter_metrics)
            assert filter_metrics['btnVisible'], (theme, filter_metrics)
            assert filter_metrics['expanded'] == 'true', (theme, filter_metrics)
            assert not filter_metrics['overlapSidebar'], (theme, filter_metrics)
            assert filter_metrics['overflow'] <= 1, (theme, filter_metrics)
        browser.click('#market-filters-close')
        browser.wait.until(lambda _: not driver.execute_script(
            "return document.getElementById('market-filters-dialog').open"))
    finally:
        set_viewport(browser, 1440, 900)


@pytest.mark.browser
def test_market_filter_active_hover_keeps_selected_colors_across_themes(browser):
    from selenium.webdriver.common.action_chains import ActionChains
    from selenium.webdriver.common.by import By

    driver = browser.driver
    driver.execute_script('''
        const page = document.querySelector('#page-scroll > .page:not([hidden])');
        const host = document.createElement('div');
        host.id = 'market-filter-hover-probes';
        // 留在主内容区，避免固定到视口左上角后被侧栏标题截获悬停。
        host.style.cssText = 'display:flex;flex-direction:column;gap:6px;padding:8px;width:180px;';
        for (const [id, cls, text] of [
          ['probe-filter-active', 'market-filter-row is-active', '可更新'],
          ['probe-filter-normal', 'market-filter-row', '已安装'],
        ]) {
          const button = document.createElement('button');
          button.type = 'button';
          button.id = id;
          button.className = cls;
          button.textContent = text;
          host.append(button);
        }
        const selectedProbe = document.createElement('span');
        selectedProbe.id = 'probe-filter-selected-color';
        selectedProbe.style.color = 'var(--selected-text)';
        selectedProbe.style.backgroundColor = 'var(--selected-bg)';
        const hoverProbe = document.createElement('span');
        hoverProbe.id = 'probe-filter-hover-color';
        hoverProbe.style.backgroundColor = 'var(--hover)';
        host.append(selectedProbe, hoverProbe);
        page.prepend(host);
    ''')
    themes = (
        'classic', 'console', 'dashboard', 'dense-ai', 'dense-ai-plus', 'fluent',
        'metro', 'olivos-avant-garde', 'olivos-neo-brutalism', 'olivos-tech',
        'prts', 'tactical-terminal', 'golden-strawberry', 'delicious-fruit', 'lanota', 'arcaea',
    )
    try:
        for theme_id in themes:
            driver.execute_script('OlivOSThemes.apply(arguments[0])', theme_id)
            browser.wait.until(lambda _, target=theme_id: driver.execute_script(
                "return document.documentElement.dataset.themeId === arguments[0]", target))
            active = driver.find_element(By.CSS_SELECTOR, '#probe-filter-active')
            ActionChains(driver).move_to_element(active).perform()
            hovered = driver.execute_script('''
                const active = document.getElementById('probe-filter-active');
                const activeStyle = getComputedStyle(active);
                const selected = getComputedStyle(
                  document.getElementById('probe-filter-selected-color'));
                return {
                  isHovered: active.matches(':hover'),
                  background: activeStyle.backgroundColor,
                  color: activeStyle.color,
                  expectedBackground: selected.backgroundColor,
                  expectedColor: selected.color,
                };
            ''')
            assert hovered['isHovered'], (theme_id, hovered)
            assert hovered['background'] == hovered['expectedBackground'], (theme_id, hovered)
            assert hovered['color'] == hovered['expectedColor'], (theme_id, hovered)
            if theme_id == 'olivos-avant-garde':
                assert hovered['background'] == 'rgb(0, 160, 234)', (theme_id, hovered)
            normal = driver.find_element(By.CSS_SELECTOR, '#probe-filter-normal')
            ActionChains(driver).move_to_element(normal).perform()
            normal_hovered = driver.execute_script('''
                const normal = document.getElementById('probe-filter-normal');
                const style = getComputedStyle(normal);
                const hover = getComputedStyle(document.getElementById('probe-filter-hover-color'));
                return {
                  isHovered: normal.matches(':hover'),
                  background: style.backgroundColor,
                  expectedBackground: hover.backgroundColor,
                };
            ''')
            assert normal_hovered['isHovered'], (theme_id, normal_hovered)
            assert normal_hovered['background'] == normal_hovered['expectedBackground'], (
                theme_id, normal_hovered)
    finally:
        driver.execute_script("document.getElementById('market-filter-hover-probes')?.remove()")


@pytest.mark.browser
def test_market_more_actions_menu_stays_open_for_inner_clicks(browser, monkeypatch):
    from test_plugin_market import OFFICIAL_URL, FakeResponse, entry_raw, index_raw, install_fake_network

    configure_backend_market(browser.host)
    install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, index_raw([entry_raw()])),
    })
    driver = browser.driver
    browser.click('[data-page="plugins"]')
    browser.click('#plugin-tab-market')
    browser.wait.until(lambda _: driver.find_elements(
        'css selector', '#market-featured-grid .market-card-title-btn'))
    try:
        set_viewport(browser, 390, 844, mobile_device=True)
        browser.click('#market-more-actions-btn')
        browser.wait.until(lambda _: driver.execute_script(
            "return document.querySelector('.market-top-actions').classList.contains('is-more-open')"))
        browser.click('#market-mode-frontend')
        assert driver.execute_script(
            "return document.querySelector('.market-top-actions').classList.contains('is-more-open')")
        browser.click('#market-nav-home')
        browser.wait.until(lambda _: not driver.execute_script(
            "return document.querySelector('.market-top-actions').classList.contains('is-more-open')"))
        assert driver.execute_script(
            "return document.getElementById('market-more-actions-btn').getAttribute('aria-expanded')"
        ) == 'false'
    finally:
        set_viewport(browser, 1440, 900)


@pytest.mark.browser
def test_market_desktop_hides_mobile_filter_button(browser, monkeypatch):
    from test_plugin_market import OFFICIAL_URL, FakeResponse, entry_raw, index_raw, install_fake_network

    configure_backend_market(browser.host)
    install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, index_raw([entry_raw()])),
    })
    driver = browser.driver
    set_viewport(browser, 1440, 900)
    browser.click('[data-page="plugins"]')
    browser.click('#plugin-tab-market')
    browser.wait.until(lambda _: driver.find_elements(
        'css selector', '#market-featured-grid .market-card-title-btn'))
    browser.click('#market-nav-browse')
    browser.wait.until(lambda _: driver.find_elements(
        'css selector', '#market-browse-layout .market-plugin-card'))
    metrics = driver.execute_script('''
        const button = document.getElementById('market-mobile-filter-btn');
        const aside = document.getElementById('market-filters-aside');
        const br = button.getBoundingClientRect();
        const ar = aside.getBoundingClientRect();
        return {
          buttonDisplay: getComputedStyle(button).display,
          buttonWidth: br.width,
          asideDisplay: getComputedStyle(aside).display,
          asideWidth: ar.width,
        };
    ''')
    assert metrics['buttonDisplay'] == 'none' and metrics['buttonWidth'] == 0, metrics
    assert metrics['asideDisplay'] != 'none' and metrics['asideWidth'] > 80, metrics


@pytest.mark.browser
def test_native_scrollbar_containers_skip_overlay_scrollbar(browser, monkeypatch):
    from test_plugin_market import NAMESPACE, OFFICIAL_URL, FakeResponse, entry_raw, index_raw, install_fake_network

    configure_backend_market(browser.host)
    tags = [f'tag-{index}' for index in range(12)]
    install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, index_raw([entry_raw(NAMESPACE, tags=tags)])),
    })
    driver = browser.driver
    set_viewport(browser, 1440, 900)
    browser.click('[data-page="plugins"]')
    browser.click('#plugin-tab-market')
    browser.wait.until(lambda _: driver.find_elements(
        'css selector', '#market-featured-grid .market-card-title-btn'))
    browser.click('#market-nav-browse')
    browser.wait.until(lambda _: driver.find_elements(
        'css selector', '#market-browse-layout .market-plugin-card'))
    driver.execute_script('''
        window.__nativeListScrollSeen = false;
        const list = document.querySelector('#market-filter-groups .market-filter-list.is-scrollable');
        const scroller = document.getElementById('page-scroll');
        list.addEventListener('scroll', () => { window.__nativeListScrollSeen = true; }, { once: true });
        scroller.scrollTop = list.getBoundingClientRect().top + scroller.scrollTop - 180;
        list.scrollTop = 80;
    ''')
    browser.wait.until(lambda _: driver.execute_script('return window.__nativeListScrollSeen === true'))
    browser.wait.until(lambda _: driver.execute_script(
        "return Boolean(document.querySelector("
        "'#overlay-scrollbars .overlay-scrollbar[data-axis=\"y\"][data-visible=\"true\"]'))"))
    market = driver.execute_script('''
        const list = document.querySelector('#market-filter-groups .market-filter-list.is-scrollable');
        const rect = list.getBoundingClientRect();
        const thumbs = [...document.querySelectorAll('#overlay-scrollbars .overlay-scrollbar')]
          .filter((node) => !node.hidden && node.dataset.visible === 'true')
          .map((node) => {
            const r = node.getBoundingClientRect();
            return { axis: node.dataset.axis, left: r.left, right: r.right, top: r.top, bottom: r.bottom };
          });
        return {
          scrollbarWidth: getComputedStyle(list).scrollbarWidth,
          scrolled: list.scrollTop > 0,
          overlapped: thumbs.some((thumb) => thumb.axis === 'y'
            && thumb.right > rect.left && thumb.left < rect.right
            && thumb.bottom > rect.top && thumb.top < rect.bottom),
          pageThumbVisible: thumbs.some((thumb) => thumb.axis === 'y'),
        };
    ''')
    assert market['scrollbarWidth'] == 'thin', market
    assert market['scrolled'], market
    assert not market['overlapped'], market
    assert market['pageThumbVisible'], market
    driver.execute_script('''
        window.__scrollModeProbeSeen = 0;
        const host = document.createElement('div');
        host.id = 'scrollbar-mode-probes';
        host.style.cssText = 'position:fixed;left:24px;top:120px;display:flex;gap:16px;';
        for (const [id, width] of [['native-scroll-probe', 'thin'], ['overlay-scroll-probe', 'none']]) {
          const box = document.createElement('div');
          box.id = id;
          box.style.cssText = 'width:120px;height:72px;overflow-y:auto;background:#222;color:#fff;'
            + `scrollbar-width:${width};`;
          const content = document.createElement('div');
          content.style.height = '400px';
          content.textContent = 'scroll';
          box.append(content);
          host.append(box);
        }
        document.body.append(host);
        const native = document.getElementById('native-scroll-probe');
        const overlay = document.getElementById('overlay-scroll-probe');
        native.addEventListener('scroll', () => { window.__scrollModeProbeSeen += 1; }, { once: true });
        overlay.addEventListener('scroll', () => { window.__scrollModeProbeSeen += 1; }, { once: true });
        native.scrollTop = 50;
        overlay.scrollTop = 50;
    ''')
    try:
        browser.wait.until(lambda _: driver.execute_script('return window.__scrollModeProbeSeen === 2'))
        probe = driver.execute_script('''
            const thumbOverlaps = (element) => {
              const rect = element.getBoundingClientRect();
              return [...document.querySelectorAll('#overlay-scrollbars .overlay-scrollbar')]
                .filter((node) => !node.hidden && node.dataset.visible === 'true')
                .some((node) => {
                  const r = node.getBoundingClientRect();
                  return node.dataset.axis === 'y'
                    && r.right > rect.left && r.left < rect.right
                    && r.bottom > rect.top && r.top < rect.bottom;
                });
            };
            const native = document.getElementById('native-scroll-probe');
            const overlay = document.getElementById('overlay-scroll-probe');
            return {
              nativeWidth: getComputedStyle(native).scrollbarWidth,
              overlayWidth: getComputedStyle(overlay).scrollbarWidth,
              nativeOverlapped: thumbOverlaps(native),
              overlayCovered: thumbOverlaps(overlay),
            };
        ''')
        assert probe['nativeWidth'] == 'thin', probe
        assert probe['overlayWidth'] == 'none', probe
        assert not probe['nativeOverlapped'], probe
        assert probe['overlayCovered'], probe
    finally:
        driver.execute_script("document.getElementById('scrollbar-mode-probes')?.remove()")


@pytest.mark.browser
def test_market_mobile_results_search_keeps_button_inline(browser, monkeypatch):
    from test_plugin_market import OFFICIAL_URL, FakeResponse, entry_raw, index_raw, install_fake_network

    configure_backend_market(browser.host)
    install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, index_raw([entry_raw()])),
    })
    driver = browser.driver
    browser.click('[data-page="plugins"]')
    browser.click('#plugin-tab-market')
    browser.wait.until(lambda _: driver.find_elements(
        'css selector', '#market-featured-grid .market-card-title-btn'))
    try:
        set_viewport(browser, 390, 844, mobile_device=True)
        browser.click('#market-nav-browse')
        browser.wait.until(lambda _: driver.find_elements(
            'css selector', '#market-browse-layout .market-plugin-card'))
        metrics = driver.execute_script('''
            const form = document.getElementById('market-browse-search-form');
            const input = document.getElementById('market-browse-search');
            const button = form.querySelector('button[type="submit"]');
            const fr = form.getBoundingClientRect();
            const ir = input.getBoundingClientRect();
            const br = button.getBoundingClientRect();
            return {
              inline: br.left >= ir.right - 1
                && Math.abs((br.top + br.height / 2) - (ir.top + ir.height / 2)) <= 6,
              withinViewport: fr.left >= -1 && fr.right <= innerWidth + 1,
              overflow: document.documentElement.scrollWidth - window.innerWidth,
            };
        ''')
        assert metrics['inline'], metrics
        assert metrics['withinViewport'], metrics
        assert metrics['overflow'] <= 1, metrics
    finally:
        set_viewport(browser, 1440, 900)


@pytest.mark.browser
def test_market_pagination_is_centered_and_supports_first_last_select(browser, monkeypatch):
    from test_plugin_market import OFFICIAL_URL, FakeResponse, entry_raw, index_raw, install_fake_network

    configure_backend_market(browser.host)
    entries = [entry_raw(f'Demo{i}', name=f'Demo {i}') for i in range(25)]
    install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, index_raw(entries)),
    })
    driver = browser.driver
    set_viewport(browser, 1440, 900)
    browser.click('[data-page="plugins"]')
    browser.click('#plugin-tab-market')
    browser.click('#market-nav-browse')
    browser.wait.until(lambda _: driver.find_elements('css selector', '#market-browse-layout .market-plugin-card'))
    metrics = driver.execute_script('''
        const pag = document.querySelector('#market-pagination');
        const input = pag.querySelector('.market-page-input');
        const total = pag.querySelector('.market-page-total');
        const center = pag.querySelector('.market-pagination-center');
        const pr = pag.getBoundingClientRect();
        const cr = center.getBoundingClientRect();
        const ir = input.getBoundingClientRect();
        const tr = total ? total.getBoundingClientRect() : ir;
        return {
          centered: Math.abs((cr.left + cr.width / 2) - (pr.left + pr.width / 2)) <= 2,
          pageAligned: Math.abs((ir.top + ir.height / 2) - (tr.top + tr.height / 2)) <= 3,
          buttons: [...pag.querySelectorAll('button')].map((b) => b.textContent.trim()),
          value: input.value,
          total: total ? total.textContent.trim() : '',
        };
    ''')
    assert metrics['centered'], metrics
    assert metrics['pageAligned'], metrics
    assert metrics['buttons'] == ['首页', '上一页', '下一页', '末页'], metrics
    assert metrics['value'] == '1', metrics
    assert metrics['total'] == '/ 2', metrics
    driver.execute_script('''
        const input = document.querySelector('#market-pagination .market-page-input');
        input.value = '2';
        input.dispatchEvent(new Event('change', { bubbles: true }));
    ''')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.querySelector('#market-pagination .market-page-input').value") == '2')
    driver.execute_script(
        'document.querySelector(arguments[0]).scrollIntoView({block: "center"})', '#market-pagination')
    browser.click('#market-pagination .market-pagination-side:first-child button:first-child')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.querySelector('#market-pagination .market-page-input').value") == '1')
    driver.execute_script(
        'document.querySelector(arguments[0]).scrollIntoView({block: "center"})', '#market-pagination')
    browser.click('#market-pagination .market-pagination-side:last-child button:last-child')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.querySelector('#market-pagination .market-page-input').value") == '2')


@pytest.mark.browser
def test_market_frontend_mode_fetches_from_browser_and_surfaces_errors(browser):
    from test_plugin_market import entry_raw, index_raw

    driver = browser.driver
    index_text = index_raw([
        entry_raw('FrontendDemo', name='Frontend Demo', detail_url=(
            'https://plugin.olivos.run/api/v1/feed/plugins/FrontendDemo.json'
        )),
    ]).decode('utf-8')
    browser.click('[data-page="plugins"]')
    driver.execute_script('''
        const originalFetch = window.fetch.bind(window);
        const indexBody = arguments[0];
        window.__marketSourceCalls = [];
        window.__marketSourceFail = false;
        window.fetch = async (url, opts) => {
            const target = typeof url === 'string' ? url : url.url;
            if (/^https:\\/\\//.test(target) && !target.startsWith(location.origin)) {
                window.__marketSourceCalls.push(target);
                if (window.__marketSourceFail) throw new TypeError('Failed to fetch');
                return new Response(indexBody, {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                });
            }
            return originalFetch(url, opts);
        };
    ''', index_text)
    browser.click('#plugin-tab-market')
    title = '#market-featured-grid .market-card-title-btn'
    browser.wait.until(lambda _: driver.find_elements('css selector', title))
    initial_calls = driver.execute_script('return window.__marketSourceCalls.slice()')
    assert any('plugin.olivos.run' in url for url in initial_calls), initial_calls

    driver.execute_script('window.__marketSourceCalls = [];')
    browser.click('#market-refresh-btn')
    browser.wait.until(lambda _: driver.execute_script('return window.__marketSourceCalls.length') > 0)
    assert any('plugin.olivos.run' in url for url in driver.execute_script(
        'return window.__marketSourceCalls.slice()'))

    with browser.host.plugin_market.lock:
        browser.host.plugin_market.source_caches.clear()
    driver.execute_script('''
        window.__marketSourceCalls = [];
        window.__marketSourceFail = true;
    ''')
    browser.click('#market-refresh-btn')
    browser.wait.until(lambda _: driver.execute_script(
        "return (state.market.errorDetails || []).some((item) => item.includes('后端下载'))"))
    error_payload = driver.execute_script('''return {
        summary: state.market.error || '',
        details: state.market.errorDetails || [],
        banner: document.getElementById('market-alert-banner').textContent,
    };''')
    error_text = ' '.join([error_payload['summary'], *error_payload['details']])
    assert '无法从浏览器获取市场源' in error_text
    assert '跨域' in error_text
    assert error_payload['banner'].strip()
    assert '后端下载' in error_payload['banner']


@pytest.mark.browser
def test_market_settings_dialog_close_hides_overlay_scrollbar(browser, monkeypatch):
    from test_plugin_market import OFFICIAL_URL, FakeResponse, entry_raw, index_raw, install_fake_network

    configure_backend_market(browser.host)
    install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, index_raw([entry_raw()])),
    })
    driver = browser.driver
    set_viewport(browser, 1280, 520)
    try:
        browser.click('[data-page="plugins"]')
        browser.click('#plugin-tab-market')
        browser.wait.until(lambda _: driver.find_elements(
            'css selector', '#market-featured-grid .market-card-title-btn'))
        browser.click('#market-settings-btn')
        browser.wait.until(lambda _: browser.find('#plugin-market-settings-dialog').is_displayed())
        driver.execute_script('''
            const dialog = document.getElementById('plugin-market-settings-dialog');
            dialog.scrollTop = dialog.scrollHeight;
            dialog.dispatchEvent(new Event('scroll'));
        ''')
        browser.wait.until(lambda _: driver.execute_script('''
            return [...document.querySelectorAll('#overlay-scrollbars .overlay-scrollbar')]
              .some((node) => !node.hidden && node.dataset.visible === 'true');
        '''))
        driver.execute_script('''
            window.__dialogScrollThumbs = [...document.querySelectorAll(
              '#overlay-scrollbars .overlay-scrollbar')]
              .filter((node) => !node.hidden && node.dataset.visible === 'true');
        ''')
        browser.click('#plugin-market-settings-dialog [data-close="plugin-market-settings-dialog"]')
        browser.wait.until(lambda _: not driver.execute_script(
            "return document.getElementById('plugin-market-settings-dialog').open"))
        browser.wait.until(lambda _: driver.execute_script('''
            return window.__dialogScrollThumbs.length > 0 &&
              window.__dialogScrollThumbs.every((node) => node.hidden || node.dataset.visible !== 'true');
        '''))
        browser.wait.until(lambda _: driver.execute_script('''
            return [...document.querySelectorAll('#overlay-scrollbars .overlay-scrollbar')]
              .every((node) => node.hidden || node.dataset.visible !== 'true');
        '''))
        driver.execute_script('delete window.__dialogScrollThumbs')
    finally:
        set_viewport(browser, 1440, 900)


@pytest.mark.browser
def test_market_bundles_and_batch_dialog_layout_across_themes(browser, navigation_host, monkeypatch):
    import copy
    from OlivOS.webUI import pluginMarketAPI
    from test_plugin_market import (
        OFFICIAL_URL,
        FakeResponse,
        bundle_raw,
        entry_raw,
        index_raw,
        install_fake_network,
        make_source,
        write_config,
    )

    bundle_url = 'https://plugin.olivos.run/api/v1/feed/bundles/olivadice-standard.json'
    mirror_feed_url = 'https://mirror.example/feed.json'
    mirror_bundle_url = 'https://mirror.example/bundles/olivadice-standard.json'
    mirror_source = make_source(
        'community-mirror', 'Community Mirror Long Source Name', mirror_feed_url, 20
    )
    write_config(
        navigation_host,
        [copy.deepcopy(pluginMarketAPI.BUILTIN_OFFICIAL_SOURCE), mirror_source],
        download_mode='backend',
    )

    members = [
        {'namespace': 'DiceCore', 'note': '核心模块', 'optional': False},
        {'namespace': 'DiceLog', 'note': '跑团日志', 'optional': False},
        {'namespace': 'DiceDeck', 'note': '牌堆扩展', 'optional': True},
        {'namespace': 'DiceHelp', 'note': '帮助文档', 'optional': True},
        {'namespace': 'MissingMember', 'note': '未收录占位', 'optional': True},
    ]
    plugins = [
        entry_raw('DiceCore', name='Dice Core'),
        entry_raw('DiceLog', name='Dice Log'),
        entry_raw('DiceDeck', name='Dice Deck'),
        entry_raw('DiceHelp', name='Dice Help'),
    ]
    mirror_plugins = [
        entry_raw(
            'DiceCore', name='Dice Core Mirror',
            detail_url='https://mirror.example/plugins/DiceCore.json',
        ),
    ]
    bundle = bundle_raw(
        bundle_id='olivadice-standard',
        name='OlivaDice 常规组件',
        summary='常用骰点与跑团基础组件集合',
        tags=['olivadice', 'dice'],
        plugins=members,
        detail_url=bundle_url,
    )
    mirror_bundle = bundle_raw(
        bundle_id='olivadice-standard',
        name='OlivaDice 社区镜像合集',
        summary='来自社区镜像的组合包变体',
        tags=['olivadice', 'dice'],
        plugins=members,
        detail_url=mirror_bundle_url,
    )
    bundle_detail = {
        'schema_version': 1,
        'bundle_id': 'olivadice-standard',
        'name': 'OlivaDice 常规组件',
        'summary': '常用骰点与跑团基础组件集合',
        'description': '包含核心模块、日志与常用扩展组件。',
        'tags': ['olivadice', 'dice'],
        'maintainers': [{'name': 'OlivOS-Team', 'github': 'OlivOS-Team'}],
        'links': {'repository': 'https://github.com/OlivOS-Team/OlivOSPluginHub'},
        'plugins': members,
        'generated_at': '2026-12-18T00:00:00Z',
    }
    mirror_bundle_detail = {
        **bundle_detail,
        'name': 'OlivaDice 社区镜像合集',
        'description': '来自社区镜像的组合包详情说明。',
    }
    routes = {
        OFFICIAL_URL: FakeResponse(200, index_raw(plugins, bundles=[bundle])),
        mirror_feed_url: FakeResponse(
            200, index_raw(mirror_plugins, source_id='community-mirror',
                           name='Community Mirror Long Source Name', bundles=[mirror_bundle])
        ),
        bundle_url: FakeResponse(200, bundle_detail),
        mirror_bundle_url: FakeResponse(200, mirror_bundle_detail),
        'https://plugin.olivos.run/api/v1/feed/plugins/DiceCore.json': FakeResponse(
            200, {'namespace': 'DiceCore', 'description': 'Core detail'}
        ),
        'https://mirror.example/plugins/DiceCore.json': FakeResponse(
            200, {'namespace': 'DiceCore', 'description': 'Mirror core detail'}
        ),
    }
    install_fake_network(monkeypatch, routes)

    driver = browser.driver
    themes = [
        'classic', 'console', 'dashboard', 'dense-ai', 'dense-ai-plus', 'fluent',
        'metro', 'olivos-avant-garde', 'olivos-neo-brutalism', 'olivos-tech',
        'prts', 'tactical-terminal', 'golden-strawberry', 'delicious-fruit', 'lanota', 'arcaea',
    ]

    def count_nodes(selector):
        return driver.execute_script('return document.querySelectorAll(arguments[0]).length', selector)

    try:
        set_viewport(browser, 1440, 900)
        browser.click('[data-page="plugins"]')
        browser.click('#plugin-tab-market')
        browser.wait.until(lambda _: count_nodes('#market-home-bundles-grid .market-bundle-card') >= 1)
        home_layout = driver.execute_script('''
            const featured = document.querySelector('#market-featured-heading').closest('.panel');
            const bundles = document.querySelector('#market-home-bundles-heading').closest('.panel');
            const first = featured.getBoundingClientRect();
            const second = bundles.getBoundingClientRect();
            const featuredCard = featured.querySelector('.market-plugin-card');
            const bundleCard = bundles.querySelector('.market-bundle-card');
            const firstCard = featuredCard.getBoundingClientRect();
            const secondCard = bundleCard.getBoundingClientRect();
            return {
              sameRow: Math.abs(first.top - second.top) <= 1,
              sideBySide: second.left >= first.right - 1,
              sameHeight: Math.abs(first.height - second.height) <= 1,
              sameCardHeight: Math.abs(firstCard.height - secondCard.height) <= 1,
              featuredCount: document.querySelectorAll('#market-featured-grid .market-card-title-btn').length,
              bundleCount: document.querySelectorAll('#market-home-bundles-grid .market-bundle-card').length,
            };
        ''')
        assert home_layout['sameRow'] and home_layout['sideBySide'], home_layout
        assert home_layout['sameHeight'] and home_layout['sameCardHeight'], home_layout
        assert home_layout['featuredCount'] == 1 and home_layout['bundleCount'] == 1, home_layout
        browser.click('#market-nav-bundles')
        card_title = '#market-bundles-grid .market-bundle-card .market-card-title-btn'
        browser.wait.until(lambda _: count_nodes(card_title) >= 1)
        preview_more = browser.text('#market-bundles-grid .market-bundle-preview-more')
        assert preview_more == '+1'

        # 多源组合包下拉框必须走 enhanceSelect 并能通过自定义菜单切源
        select_sel = (
            '#market-bundles-grid .market-bundle-card-source '
            '> .select-shell > select.market-bundle-source-select'
        )
        assert count_nodes(select_sel) == 1
        assert browser.attribute(select_sel, 'data-custom-select-ready') == '1'
        browser.click(select_sel)
        browser.wait.until(lambda _: browser.find('.select-menu').is_displayed())
        browser.click('.select-menu .select-menu-option:nth-of-type(2)')
        browser.wait.until(lambda _: browser.text(card_title) == 'OlivaDice 社区镜像合集')

        # 进入社区镜像源组合包详情，校验跨源回退徽标、同源成员跳转与返回
        browser.click(card_title)
        member_sel = '#market-bundle-content .market-bundle-member-row'
        browser.wait.until(lambda _: count_nodes(member_sel) == 5)
        assert count_nodes('#market-bundle-content [data-bundle-member="DiceLog"] .market-bundle-member-source') == 1
        assert count_nodes('#market-bundle-content [data-bundle-member="DiceCore"] .market-bundle-member-source') == 0
        browser.click('#market-bundle-content [data-bundle-member="DiceCore"] .market-bundle-member-link')
        browser.wait.until(lambda _: browser.find('#market-view-detail').is_displayed())
        assert driver.execute_script('return state.market.detailSourceId') == 'community-mirror'
        browser.click('#market-detail-back')
        browser.wait.until(lambda _: browser.find('#market-view-bundle').is_displayed())

        # 在 12 套主题 + 移动端 390×844 视口检查组合包详情、列表（含多源下拉框）与待执行变更弹窗
        set_viewport(browser, 390, 844, mobile_device=True)
        for theme in themes:
            driver.execute_script('OlivOSThemes.apply(arguments[0])', theme)
            browser.wait.until(
                lambda _, target=theme: driver.execute_script(
                    'return document.documentElement.dataset.themeId === arguments[0]', target))
            detail_check = driver.execute_script('''
                const rows = [...document.querySelectorAll(
                  '#market-bundle-content .market-bundle-member-row')];
                if (!rows.length) return { overflow: 999, bars: [] };
                const rowStyle = getComputedStyle(rows[0]);
                const rootStyle = getComputedStyle(document.documentElement);
                return {
                  overflow: document.documentElement.scrollWidth - window.innerWidth,
                  pill: rootStyle.getPropertyValue('--radius-pill').trim(),
                  cardRadius: parseFloat(
                    rowStyle.getPropertyValue('--notification-indicator-card-radius')),
                  maxRadius: parseFloat(rowStyle.getPropertyValue('--notification-indicator-max-radius')),
                  offsetWidth: parseFloat(rowStyle.getPropertyValue('--notification-indicator-width')),
                  insetBlock: parseFloat(
                    rowStyle.getPropertyValue('--notification-indicator-inset-block')),
                  bars: rows.map((row) => {
                    const style = getComputedStyle(row);
                    const bar = getComputedStyle(row, '::before');
                    return {
                      borderLeftWidth: style.borderLeftWidth,
                      width: parseFloat(bar.width),
                      left: parseFloat(bar.left),
                      top: parseFloat(bar.top),
                      bottom: parseFloat(bar.bottom),
                      radius: bar.borderTopLeftRadius,
                      background: bar.backgroundColor,
                      height: row.getBoundingClientRect().height,
                    };
                  }),
                };
            ''')
            assert detail_check['overflow'] <= 1, (theme, 'bundle-detail', detail_check)
            assert detail_check['bars'], (theme, 'bundle-detail', 'missing member rows')
            expected_width = (
                0 if detail_check['cardRadius'] >= detail_check['maxRadius']
                else detail_check['offsetWidth']
            )
            inset = 0 if detail_check['cardRadius'] == 0 else detail_check['insetBlock']
            for bar in detail_check['bars']:
                assert bar['borderLeftWidth'] == '1px', (theme, 'bundle-detail', detail_check)
                assert bar['width'] == expected_width and bar['left'] == 0, (
                    theme, 'bundle-detail', detail_check)
                assert bar['top'] == inset and bar['bottom'] == inset, (
                    theme, 'bundle-detail', detail_check)
                assert bar['radius'] == detail_check['pill'], (theme, 'bundle-detail', detail_check)
                assert 0 < bar['height'] - bar['top'] - bar['bottom'] <= bar['height'], (
                    theme, 'bundle-detail', detail_check)
                assert bar['background'] != 'rgba(0, 0, 0, 0)', (theme, 'bundle-detail', detail_check)

        browser.click('#market-bundle-back')
        browser.wait.until(lambda _: browser.find('#market-view-bundles').is_displayed())
        for theme in themes:
            driver.execute_script('OlivOSThemes.apply(arguments[0])', theme)
            browser.wait.until(
                lambda _, target=theme: driver.execute_script(
                    'return document.documentElement.dataset.themeId === arguments[0]', target))
            list_check = driver.execute_script('''
                const card = document.querySelector('#market-bundles-grid .market-bundle-card');
                const shell = card.querySelector('.market-bundle-card-source > .select-shell');
                const cardRect = card.getBoundingClientRect();
                const shellRect = shell.getBoundingClientRect();
                return {
                  overflow: document.documentElement.scrollWidth - window.innerWidth,
                  shellInsideCard: shellRect.right <= cardRect.right + 1 && shellRect.height <= 64,
                };
            ''')
            assert list_check['overflow'] <= 1 and list_check['shellInsideCard'], (theme, 'bundles-list', list_check)

        browser.click('#market-review-draft')
        browser.wait.until(lambda _: browser.find('#plugin-batch-dialog').is_displayed())
        driver.execute_script('''
            state.opk.uploads.set('demo-up', {
              target: '',
              summary: {
                upload_id: 'demo-up', filename: 'DiceCore.opk', name: 'Dice Core',
                namespace: 'DiceCore', version: '1.2', svn: 12, source: 'market',
                target_dir: '', warnings: [], validation_errors: [], binary_warnings: [],
                existing_opks: [],
              },
            });
            state.opk.deletes.add('OldPlugin.opk');
            renderOpkBatch();
        ''')
        assert count_nodes('#plugin-batch-dialog .opk-batch-card.is-upload') == 1
        assert count_nodes('#plugin-batch-dialog .opk-batch-card.is-delete') == 1
        for theme in themes:
            driver.execute_script('OlivOSThemes.apply(arguments[0])', theme)
            browser.wait.until(
                lambda _, target=theme: driver.execute_script(
                    'return document.documentElement.dataset.themeId === arguments[0]', target))
            dlg_check = driver.execute_script('''
                const dlg = document.getElementById('plugin-batch-dialog');
                const content = dlg.querySelector('.opk-batch-content');
                const dirField = dlg.querySelector('.opk-batch-dir-field');
                const dirShell = dlg.querySelector('.opk-batch-dir-field > .select-shell');
                const titleH3 = dlg.querySelector('.opk-batch-card-title h3');
                const delCard = dlg.querySelector('.opk-card.opk-batch-card.is-delete');
                const delStyle = getComputedStyle(delCard);
                return {
                  doc: document.documentElement.scrollWidth - window.innerWidth,
                  dlg: dlg.scrollWidth - dlg.clientWidth,
                  content: content.scrollWidth - content.clientWidth,
                  dirHeight: dirField ? dirField.getBoundingClientRect().height : 999,
                  hasDirShell: Boolean(dirShell),
                  titleMarginBottom: titleH3 ? parseFloat(getComputedStyle(titleH3).marginBottom) : -1,
                  delBorderLeftWidth: parseFloat(delStyle.borderLeftWidth),
                  delBorderRightWidth: parseFloat(delStyle.borderRightWidth),
                  delBorderMatchesRight: delStyle.borderLeftColor === delStyle.borderRightColor,
                };
            ''')
            assert (
                dlg_check['doc'] <= 1
                and dlg_check['dlg'] <= 2
                and dlg_check['content'] <= 2
                and dlg_check['dirHeight'] <= 64
                and dlg_check['hasDirShell'] is True
                and dlg_check['titleMarginBottom'] == 0
                and dlg_check['delBorderLeftWidth'] == 1
                and dlg_check['delBorderLeftWidth'] == dlg_check['delBorderRightWidth']
                and dlg_check['delBorderMatchesRight'] is True
            ), (theme, dlg_check)
    finally:
        driver.execute_script('''
            if (typeof state !== 'undefined' && state.opk) {
              state.opk.uploads.clear();
              state.opk.deletes.clear();
              if (typeof renderOpkBatch === 'function') renderOpkBatch();
            }
            const dlg = document.getElementById('plugin-batch-dialog');
            if (dlg && dlg.open) dlg.close();
        ''')
        set_viewport(browser, 1440, 900)


@pytest.mark.browser
def test_plugin_tabs_and_options_keep_actions_in_their_own_panels(browser, monkeypatch):
    from selenium.webdriver.common.keys import Keys
    from OlivOS.webUI import pluginMarketAPI

    configure_backend_market(browser.host)

    def offline(hostname, port):
        raise pluginMarketAPI.MarketUpstreamError('offline')

    monkeypatch.setattr(pluginMarketAPI, 'resolve_host_ips', offline)

    browser.click('[data-page="plugins"]')
    first_card = '#plugin-rows .plugin-card'
    browser.wait.until(lambda _: browser.find(first_card).is_displayed())
    browser.click('#plugin-options-toggle')
    assert browser.attribute('#plugin-options-toggle', 'aria-expanded') == 'true'
    browser.click('#toggle-path')
    assert browser.find(f'{first_card} .plugin-path-line').is_displayed()
    browser.find('#toggle-path').send_keys(Keys.ESCAPE)
    assert not browser.find('#plugin-options-popover').is_displayed()
    assert browser.driver.switch_to.active_element == browser.find('#plugin-options-toggle').raw()

    tabs = '#plugin-tab-loaded', '#manage-plugin-files', '#plugin-tab-market'

    def expect_tab(tab, pane):
        assert [browser.attribute(node, 'aria-selected') for node in tabs] == [
            str(node == tab).lower() for node in tabs]
        assert browser.find(pane).is_displayed()

    browser.find(tabs[0]).send_keys(Keys.ARROW_RIGHT)
    expect_tab(tabs[1], '#plugin-pane-files')
    assert browser.driver.switch_to.active_element == browser.find(tabs[1]).raw()
    browser.find(tabs[1]).send_keys(Keys.END)
    expect_tab(tabs[2], '#plugin-pane-market')
    assert not browser.find(first_card).is_displayed()
    browser.click('#market-upload-opk')
    assert browser.find('#plugin-batch-dialog').is_displayed()
    browser.click('#plugin-batch-dialog .dialog-title [data-close="plugin-batch-dialog"]')
    browser.click('#market-nav-about')
    forum_link = '#market-view-about .market-detail-actions a[href="https://forum.olivos.run/"]'
    assert browser.find(forum_link).is_displayed()
    assert browser.attribute(forum_link, 'href') == 'https://forum.olivos.run/'
    browser.click('#market-open-files')
    expect_tab(tabs[1], '#plugin-pane-files')
    browser.find(tabs[1]).send_keys(Keys.HOME)
    expect_tab(tabs[0], '#plugin-pane-loaded')
    assert browser.find(f'{first_card} .plugin-path-line').is_displayed()


@pytest.mark.browser
def test_plugin_page_switch_preserves_input_and_frame_identity(browser):
    driver = browser.driver
    identity = browser.select()
    browser.type_text('#draft', 'retained')
    driver.switch_to.default_content()
    page_title = driver.execute_script('return state.frame.title')
    assert driver.execute_script(
        "return document.getElementById('page-title').textContent") == page_title
    browser.select('webui/settings/index.html')
    driver.switch_to.default_content()
    assert browser.select() == identity
    assert browser.find('#draft').get_attribute('value') == 'retained'


@pytest.mark.browser
def test_plugin_restart_hides_pages_then_restores_the_open_page(browser):
    identity = browser.select()
    browser.type_text('#draft', 'before restart')
    browser.driver.switch_to.default_content()
    with browser.host.lock:
        plugins = browser.host.plugins
        pages = browser.host.plugin_pages
        browser.host.plugins = {}
        browser.host.plugin_pages = []
        browser.host.publish('events', {'type': 'plugins', 'ready': False})
    browser.wait_plugin_events()
    assert not browser.driver.execute_script(
        'return !!state.frame || !!document.querySelector("#plugin-links .plugin-link-entry")')
    assert browser.driver.execute_script('return !!state.pluginReload')
    with browser.host.lock:
        browser.host.plugins = plugins
        browser.host.plugin_pages = pages
        browser.host.publish('events', {'type': 'plugins', 'ready': True})
    browser.wait.until(lambda _: browser.driver.execute_script(
        'return state.frame?.isConnected && !state.frame.hidden && state.framePath === arguments[0]',
        'webui/index.html'))
    browser.driver.switch_to.frame(browser.driver.execute_script('return state.frame'))
    browser.wait.until(lambda _: browser.driver.execute_script('return !!window.pageIdentity'))
    assert browser.driver.execute_script('return window.pageIdentity') != identity
    assert browser.find('#draft').get_attribute('value') == ''


@pytest.mark.browser
def test_stale_plugin_not_ready_event_keeps_open_page(browser):
    identity = browser.select()
    browser.type_text('#draft', 'keep me')
    browser.driver.switch_to.default_content()
    with browser.host.lock:
        browser.host.publish('events', {'type': 'plugins', 'ready': False})
    browser.wait_plugin_events()
    assert browser.driver.execute_script('return state.frame?.isConnected && !state.frame.hidden')
    assert browser.find('.plugin-link-entry[data-plugin-namespace="multi"]').is_displayed()
    browser.driver.switch_to.frame(browser.driver.execute_script('return state.frame'))
    assert browser.driver.execute_script('return window.pageIdentity') == identity
    assert browser.find('#draft').get_attribute('value') == 'keep me'


@pytest.mark.browser
def test_reload_action_hides_open_page_before_ready(browser):
    identity = browser.select()
    browser.driver.switch_to.default_content()
    result = browser.driver.execute_async_script(
        'const done = arguments[0];'
        'runAction("reload", "/api/plugins/reload", "正在重载插件…")'
        '.then(() => done(true), (error) => done(String(error && error.message || error)));')
    assert result is True
    browser.wait.until(lambda _: browser.driver.execute_script(
        'return !!state.pluginReload && !state.frame && '
        '!document.querySelector("#plugin-links .plugin-link-entry")'))
    with browser.host.lock:
        browser.host.publish('events', {'type': 'plugins', 'ready': True})
    browser.wait.until(lambda _: browser.driver.execute_script(
        'return state.frame?.isConnected && !state.frame.hidden && state.framePath === arguments[0]',
        'webui/index.html'))
    browser.driver.switch_to.frame(browser.driver.execute_script('return state.frame'))
    browser.wait.until(lambda _: browser.driver.execute_script('return !!window.pageIdentity'))
    assert browser.driver.execute_script('return window.pageIdentity') != identity


@pytest.mark.browser
@pytest.mark.parametrize('phone_width', [None, 320, 390])
def test_schedule_timezone_browser_keeps_saved_and_active_separate(browser, phone_width):
    from selenium.webdriver.common.keys import Keys

    def report(zone):
        saved = OlivOS.scheduleAPI.read_settings(browser.host.root)
        packet = OlivOS.API.Control.packet('send', {
            'data': {'action': 'plugin_schedule_status', 'data': dict(saved, effective_timezone=zone)},
        })
        browser.host.Proc_info.rx_queue.put(packet)

    report('Asia/Shanghai')
    if phone_width:
        set_viewport(browser, phone_width, 640, mobile_device=True)
        browser.open_sidebar()
    browser.click('[data-page="plugins"]')
    assert not browser.find('#plugin-options-popover').is_displayed()
    browser.click('#plugin-options-toggle')
    browser.wait.until(lambda _: '当前生效：上海（Asia/Shanghai）' in browser.find('#plugin-schedule-status').text)
    # 入场动效会缩放控件，触控尺寸应在动效结束后量测。
    browser.wait.until(lambda _: browser.driver.execute_script('''
        return document.getElementById('plugin-options-popover').getAnimations()
          .every(animation => animation.playState === 'finished');
    '''))
    dropdown = '#plugin-schedule-timezone'
    assert browser.find(dropdown).get_attribute('value') == 'system'
    if phone_width:
        assert browser.driver.execute_script('''
            const zone = document.getElementById('plugin-schedule-timezone').getBoundingClientRect();
            const save = document.getElementById('plugin-schedule-save').getBoundingClientRect();
            return innerWidth === arguments[0] && document.documentElement.scrollWidth <= innerWidth &&
                zone.height >= 44 && save.height >= 44 && save.right <= innerWidth &&
                zone.right <= save.left && Math.abs(zone.top - save.top) < 4;
        ''', phone_width)
    else:
        assert browser.driver.execute_script('''
            const popover = document.getElementById('plugin-options-popover').getBoundingClientRect();
            const zone = document.getElementById('plugin-schedule-timezone').getBoundingClientRect();
            return zone.left >= popover.left && zone.right <= popover.right &&
                zone.top >= popover.top && zone.bottom <= popover.bottom;
        ''')
    browser.click(dropdown)
    search = browser.find('.select-menu input[type="search"]')
    assert search == browser.driver.switch_to.active_element
    browser.wait.until(lambda _: browser.driver.execute_script('''
        return document.querySelector('.select-menu').getAnimations()
          .every(animation => animation.playState === 'finished');
    '''))
    search.send_keys('上海')
    active = '.select-menu-option[data-active="true"]'
    assert browser.find(f'{active} .select-menu-option-detail').text == 'Asia/Shanghai'
    search.send_keys(Keys.CONTROL, 'a')
    search.send_keys('柏林')
    assert browser.find(f'{active} .select-menu-option-label').text == '柏林'
    assert browser.find(f'{active} .select-menu-option-detail').text == 'Europe/Berlin'
    if phone_width:
        assert browser.driver.execute_script('''
            const menu = document.querySelector('.select-menu').getBoundingClientRect();
            return menu.left >= 0 && menu.right <= innerWidth && menu.top >= 0 && menu.bottom <= innerHeight;
        ''')
    search.send_keys(Keys.CONTROL, 'a')
    search.send_keys('NoSuchCity')
    assert browser.find('.select-menu-empty').is_displayed()
    search.send_keys(Keys.CONTROL, 'a')
    search.send_keys('europe/berlin')
    if phone_width:
        browser.click(active)
    else:
        search.send_keys(Keys.ENTER)
    assert browser.find(dropdown).get_attribute('value') == 'Europe/Berlin'
    browser.click('#plugin-schedule-save')
    browser.wait.until(lambda _: '重载插件后生效' in browser.find('#plugin-schedule-status').text)
    assert '当前生效：上海（Asia/Shanghai）' in browser.find('#plugin-schedule-status').text
    assert OlivOS.scheduleAPI.read_settings(browser.host.root)['timezone'] == 'Europe/Berlin'
    report('Europe/Berlin')
    browser.wait.until(lambda _: browser.find('#plugin-schedule-status').text == '当前生效：柏林（Europe/Berlin）')


@pytest.mark.browser
@pytest.mark.parametrize('has_unavailable_panel', [False, True])
def test_plugins_show_only_empty_state_when_no_tk_panel_is_available(browser, has_unavailable_panel):
    if has_unavailable_panel:
        browser.host.tk_bridge.update({'generation': 'test-generation', 'tk_ready': False, 'panels': [
            {'namespace': 'multi', 'event': 'settings', 'title': '原有设置'},
        ]})
        set_viewport(browser, 320, 640, mobile_device=True)
        browser.open_sidebar()
    browser.click('[data-page="plugins"]')
    browser.wait.until(lambda _: browser.find('#tk-bridge-empty').is_displayed())
    assert browser.find('#tk-bridge-empty').text == '当前没有可转换成 WebUI 的 GUI 面板'
    assert not browser.find('#tk-bridge-panel').is_displayed()
    assert not browser.driver.find_elements('css selector', '#tk-bridge-panels input')


@pytest.mark.browser
@pytest.mark.parametrize('phone_width', [None, 320])
def test_tk_bridge_paginates_only_target_table_and_waits_for_release(browser, monkeypatch, phone_width):
    from OlivOS.webUI import tkBridgeAPI

    host = browser.host
    monkeypatch.setattr(tkBridgeAPI.platform, 'system', lambda: 'Windows')
    send = host.send_control
    revokes = queue.Queue()

    def reply(data, **fields):
        host.Proc_info.rx_queue.put(OlivOS.API.Control.packet('send', {
            'data': dict(data, action='tk_bridge_reply', code=None, **fields),
        }))

    def section(text, **fields):
        return dict(id='table', group='列表', type='table', columns=['条目'],
                    rows=[{'id': 'row', 'cells': [text]}], **fields)

    def control(action, key):
        data = key.get('data', {})
        if data.get('action') != 'tk_bridge_request':
            return send(action, key)
        match data['op']:
            case 'open':
                reply(data, snapshot={'revision': 'first', 'sections': [
                    {'id': 'summary', 'group': '<概况>', 'type': 'label', 'text': '原始概况'},
                    section('第一页', next_cursor='next'),
                ]})
            case 'read' if data.get('cursor') == 'next':
                assert data['section_id'] == 'table'
                reply(data, snapshot={'revision': 'second', 'sections': [section('第二页')]})
            case 'read':
                reply(data, unchanged=True)
            case 'revoke':
                revokes.put(data)
            case _:
                reply(data)

    monkeypatch.setattr(host, 'send_control', control)
    host.tk_bridge.update({'generation': 'test-generation', 'tk_ready': True, 'panels': [
        {'namespace': 'multi', 'event': 'read_only', 'title': '只读菜单'},
    ]})
    if phone_width:
        set_viewport(browser, phone_width, 640, mobile_device=True)
        browser.open_sidebar()
    browser.click('[data-page="plugins"]')
    browser.wait.until(lambda _: browser.find('#tk-bridge-panels input').is_enabled())
    assert browser.find('#tk-bridge-heading').text == '可转换为 WebUI 的 GUI 面板'
    assert not browser.find('#tk-bridge-empty').is_displayed()
    browser.click('#tk-bridge-panels input')
    browser.click('#tk-bridge-panels button')
    if phone_width:
        assert browser.driver.execute_script('''
            const dialog = document.getElementById('tk-bridge-dialog').getBoundingClientRect();
            return innerWidth === arguments[0] && dialog.left >= 0 && dialog.right <= innerWidth;
        ''', phone_width)
    browser.click('#tk-bridge-content section button')
    browser.wait.until(lambda _: '第二页' in browser.find('#tk-bridge-content').text)
    preview = browser.find('#tk-bridge-content').text
    assert '<概况>' in preview and '原始概况' in preview and '第一页' not in preview
    browser.click('[data-close="tk-bridge-dialog"]')
    revoke = revokes.get(timeout=2)
    browser.wait.until(lambda _: '正在撤销' in browser.find('#tk-bridge-panels').text)
    reply(revoke)
    browser.wait.until(lambda _: '只读菜单（Tk 兼容）' in browser.find('#tk-bridge-panels').text)


@pytest.mark.browser
def test_plugin_browser_message_bridge_roundtrip(browser):
    browser.select()
    browser.type_text('#draft', 'roundtrip')
    browser.click('#request')
    browser.wait.until(lambda _: browser.find('#reply').text == '回包成功：roundtrip')


@pytest.mark.browser
@pytest.mark.parametrize('failure', ['cookie', 'expired', 'evicted'])
def test_plugin_page_recovers_lost_session_before_open(browser, failure):
    if failure == 'cookie':
        browser.driver.execute_cdp_cmd('Network.clearBrowserCookies', {})
    else:
        session = browser.driver.execute_script('return state.session')
        with browser.host.lock:
            if failure == 'expired':
                browser.host.sessions[session] = 0
            else:
                browser.host.sessions.pop(session)
    browser.select()
    browser.type_text('#draft', 'recovered')
    browser.click('#request')
    browser.wait.until(lambda _: browser.find('#reply').text == '回包成功：recovered')


@pytest.mark.browser
def test_plugin_frame_reload_recovers_missing_cookie(browser):
    browser.select()
    browser.driver.execute_cdp_cmd('Network.clearBrowserCookies', {})
    browser.driver.execute_script('location.reload()')
    browser.driver.switch_to.default_content()
    browser.wait.until(lambda _: browser.driver.execute_script('return !!state.frame'))
    browser.driver.switch_to.frame(browser.driver.execute_script('return state.frame'))
    browser.wait.until(lambda _: browser.driver.execute_script('return !!window.pageIdentity'))
    browser.type_text('#draft', 'reloaded')
    browser.click('#request')
    browser.wait.until(lambda _: browser.find('#reply').text == '回包成功：reloaded')


@pytest.mark.browser
@pytest.mark.parametrize('evicted', [False, True])
def test_open_plugin_survives_session_expiry_without_losing_form(browser, evicted):
    identity = browser.select()
    browser.type_text('#draft', 'retained after expiry')
    browser.driver.switch_to.default_content()
    session = browser.driver.execute_script('state.sessionCheckedAt = 0; return state.session')
    with browser.host.lock:
        if evicted:
            browser.host.sessions.pop(session)
        else:
            browser.host.sessions[session] = 0
    browser.driver.execute_async_script('checkAuthentication().then(arguments[arguments.length - 1])')
    browser.driver.switch_to.frame(browser.driver.execute_script('return state.frame'))
    assert browser.driver.execute_script('return window.pageIdentity') == identity
    assert browser.find('#draft').get_attribute('value') == 'retained after expiry'
    browser.click('#request')
    browser.wait.until(lambda _: browser.find('#reply').text == '回包成功：retained after expiry')


@pytest.mark.browser
def test_slow_session_renewal_does_not_override_later_navigation(browser):
    browser.driver.execute_script('''
        window.originalFetch = window.fetch;
        window.pendingRenewal = null;
        window.fetch = (path, options) => path === '/api/session'
          ? new Promise(resolve => { pendingRenewal = () => resolve(originalFetch(path, options)); })
          : originalFetch(path, options);
    ''')
    browser.click('.plugin-link-entry[data-plugin-namespace="single"]')
    browser.wait.until(lambda _: browser.driver.execute_script('return !!pendingRenewal'))
    browser.click('[data-page="logs"]')
    browser.driver.execute_async_script('''
        const done = arguments[arguments.length - 1];
        window.fetch = originalFetch;
        pendingRenewal();
        state.sessionRefresh.then(() => setTimeout(done, 0));
    ''')
    assert browser.find('#page-title').text == '日志'
    assert browser.driver.execute_script('return state.frame === null && state.frames.size === 0')


@pytest.mark.browser
def test_collapsing_plugin_group_does_not_unload_frames(browser):
    identity = browser.select()
    browser.driver.switch_to.default_content()
    toggle = '.plugin-page-group[data-plugin-namespace="multi"] .plugin-group-toggle'
    browser.click(toggle)
    assert browser.find(toggle).get_attribute('aria-expanded') == 'false'
    assert browser.driver.execute_script('return state.frames.size') == 1
    browser.click(toggle)
    assert browser.select() == identity


@pytest.mark.browser
def test_plugin_navigation_matches_sidebar_selection_style(browser):
    browser.select()
    driver = browser.driver
    driver.switch_to.default_content()
    entry = '#plugin-links .plugin-link-entry.active'
    category = '[data-performance-category="overview"]'
    time.sleep(0.2)
    # 插件页面入口应对齐导航基准；性能分类复用导航样式，因此用作可见参照。
    active_styles = driver.execute_script("""
        return [arguments[0], arguments[1]].map((selector) => {
          const style = getComputedStyle(document.querySelector(selector));
          return [style.backgroundColor, style.borderColor, style.boxShadow];
        });
    """, entry, category)
    assert active_styles[0] == active_styles[1]

    # 插件入口按下态也应对齐导航基准；性能分类复用同一套按下效果。
    pressed_script = """
        const style = getComputedStyle(document.querySelector(arguments[0]));
        return {
          background: style.backgroundColor,
          border: style.borderColor,
          shadow: style.boxShadow,
          outline: style.outline,
        };
    """
    browser.press(entry)
    time.sleep(0.2)
    entry_pressed = driver.execute_script(pressed_script, entry)
    browser.release()
    time.sleep(0.05)

    browser.host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', snapshot=statistics_snapshot,
        process_tree_snapshot=process_tree_snapshot,
        process_detail_snapshot=process_detail_snapshot)
    browser.click('[data-page="performance"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return !document.getElementById('performance-content').hidden"))
    time.sleep(0.3)
    styles = driver.execute_script("""
        return [arguments[0], arguments[1]].map((selector) => {
          const node = document.querySelector(selector);
          const style = getComputedStyle(node);
          const indicator = getComputedStyle(node, '::before');
          return {
            background: style.backgroundColor,
            border: style.borderColor,
            shadow: style.boxShadow,
            indicatorWidth: indicator.width,
            indicatorRadius: indicator.borderRadius,
            indicatorColor: indicator.backgroundColor,
          };
        });
    """, category, '#navigation button.active')
    assert styles[0] == styles[1], styles
    backgrounds = driver.execute_script("""
        return [arguments[0], arguments[1]].map((selector) =>
          getComputedStyle(document.querySelector(selector)).backgroundColor);
    """, '.performance-categories', '#sidebar')
    assert backgrounds[0] == backgrounds[1], backgrounds
    browser.press(category)
    time.sleep(0.2)
    category_pressed = driver.execute_script(pressed_script, category)
    browser.release()
    assert entry_pressed == category_pressed


@pytest.mark.browser
def test_active_plugin_entry_secondary_text_matches_active_color(browser):
    driver = browser.driver
    browser.click('.plugin-link-entry[data-plugin-namespace="single"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return Boolean(document.querySelector('#plugin-links .plugin-link-entry.active'))"))
    time.sleep(0.2)
    styles = driver.execute_script("""
        const entry = document.querySelector('#plugin-links .plugin-link-entry.active');
        const sub = entry.querySelector('.plugin-group-namespace, .plugin-entry-path');
        const entryStyle = getComputedStyle(entry);
        const subStyle = getComputedStyle(sub);
        return {
          entry: entryStyle.color,
          sub: subStyle.color,
          subOpacity: subStyle.opacity,
        };
    """)
    assert styles['sub'] == styles['entry'], styles
    assert float(styles['subOpacity']) == 0.8, styles


@pytest.mark.browser
def test_duplicate_plugin_and_page_names_are_disambiguated(browser):
    with browser.host.lock:
        browser.host.plugins['single'][0] = browser.host.plugins['multi'][0]
        for page in browser.host.plugin_pages:
            if page.get('path') == 'webui/tools/index.html' or page['type'] == 'link':
                page['title'] = '配置管理'
    browser.click('[data-page="plugins"]')
    browser.wait.until(lambda _: browser.driver.execute_script(
        'return document.querySelectorAll(".plugin-group-namespace").length') == 2)
    browser.wait.until(lambda _: browser.driver.execute_script(
        'return document.querySelectorAll(".plugin-entry-path").length') == 3)
    group = '.plugin-page-group[data-plugin-namespace="multi"]'
    for path in ('webui/settings/index.html', 'webui/tools/index.html'):
        entry = browser.find(f'{group} [data-plugin-path="{path}"]')
        assert entry.accessible_name == f'配置管理（multi） / {path}'
    link = browser.find(f'{group} .plugin-link-external')
    assert link.accessible_name == f'配置管理（multi） / {link.get_attribute("href")}'
    browser.select('webui/tools/index.html')
    browser.driver.switch_to.default_content()
    close_title = browser.driver.execute_script("""
        const entry = document.querySelector('[data-plugin-path="webui/tools/index.html"]');
        return entry.parentElement.querySelector('.plugin-link-close').getAttribute('title');
    """)
    assert close_title == '关闭：多页面插件（multi） / 配置管理（webui/tools/index.html）'


@pytest.mark.browser
def test_closing_one_plugin_page_keeps_other_cached_pages(browser):
    browser.select()
    browser.driver.switch_to.default_content()
    browser.select('webui/settings/index.html')
    browser.driver.switch_to.default_content()
    browser.driver.execute_script("""
        const row = document.querySelector(
          '.plugin-link-entry[data-plugin-namespace="multi"][data-plugin-path="webui/index.html"]');
        row.parentElement.querySelector('.plugin-link-close').click();
    """)
    assert browser.driver.execute_script('return state.frames.size') == 1
    assert browser.find('#page-title').text == '配置管理'


@pytest.mark.browser
def test_close_all_reports_plugin_and_page_counts(browser):
    browser.select()
    browser.driver.switch_to.default_content()
    browser.select(namespace='single')
    browser.driver.switch_to.default_content()
    browser.click('#plugin-pages-close')
    browser.wait.until(lambda _: browser.driver.execute_script('return state.frames.size') == 0)
    assert toast_text(browser) == '已关闭全部插件页面（2 个插件，共 2 个页面）。'


@pytest.mark.browser
def test_toast_shows_message_and_supports_manual_close(browser):
    driver = browser.driver
    driver.execute_script("notify('已关闭插件页面：QQ 官方机器人控制台')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.querySelectorAll('#toast-stack .toast').length > 0"))
    toast = driver.execute_script("""
        const toast = [...document.querySelectorAll('#toast-stack .toast')].at(-1);
        return {
          message: toast.querySelector('.toast-message').textContent,
          closeLabel: toast.querySelector('.toast-close').getAttribute('aria-label'),
          role: toast.getAttribute('role'),
        };
    """)
    assert toast == {
        'message': '已关闭插件页面：QQ 官方机器人控制台',
        'closeLabel': '关闭通知',
        'role': 'status',
    }, toast
    browser.click('#toast-stack .toast:last-child .toast-close')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.querySelectorAll('#toast-stack .toast').length === 0"))


@pytest.mark.browser
def test_toast_stacks_limits_and_auto_dismisses(browser):
    driver = browser.driver
    driver.execute_script("localStorage.removeItem('olivos.webui.notifications')")
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    driver.execute_script("state.toastDurations = {info: 1000, error: 1000}")
    driver.execute_script("for (let index = 0; index < 5; index += 1) notify(`通知 ${index}`)")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.querySelectorAll('#toast-stack .toast').length === 4"))
    assert driver.execute_script('return state.notifications.length') == 5
    from selenium.webdriver.support.ui import WebDriverWait
    WebDriverWait(driver, 2).until(lambda _: driver.execute_script(
        "return document.querySelectorAll('#toast-stack .toast').length === 0"))


@pytest.mark.browser
def test_notification_page_records_history_and_supports_clear(browser):
    driver = browser.driver
    driver.execute_script("localStorage.removeItem('olivos.webui.notifications')")
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    driver.execute_script("notify('通知一')")
    driver.execute_script("notify('通知二', {kind: 'error'})")
    badge = driver.execute_script("""
        const badge = document.getElementById('notification-badge');
        return {hidden: badge.hidden, text: badge.textContent};
    """)
    assert badge == {'hidden': False, 'text': '2'}, badge

    browser.click('[data-page="notifications"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'notifications')
    items = driver.execute_script("""
        return [...document.querySelectorAll('#notification-list .notification-item')].map((item) => ({
          kind: item.dataset.kind,
          message: item.querySelector('.notification-message').textContent,
          time: item.querySelector('.notification-time')?.textContent || '',
          source: item.querySelector('.notification-source')?.textContent || '',
        }));
    """)
    assert [item['message'] for item in items] == ['通知二', '通知一'], items
    assert [item['kind'] for item in items] == ['error', 'info'], items
    assert all(item['time'] for item in items), items
    assert all(item['source'] == '仪表盘' for item in items), items
    assert driver.execute_script(
        "return document.getElementById('notification-badge').hidden") is True
    assert driver.execute_script(
        "return document.getElementById('notification-clear').disabled") is False

    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.click('[data-page="notifications"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'notifications')
    assert len(driver.find_elements(
        'css selector', '#notification-list .notification-item')) == 2

    driver.execute_script('window.confirm = () => true')
    browser.click('#notification-clear')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.querySelectorAll('#notification-list .notification-item').length === 0"))
    assert browser.find('#notification-empty').is_displayed()
    assert driver.execute_script(
        "return JSON.parse(localStorage.getItem('olivos.webui.notifications') || '[]').length") == 0


@pytest.mark.browser
def test_notification_badge_is_inline_when_expanded_and_compact_corner_when_collapsed(browser):
    driver = browser.driver
    set_viewport(browser, 1280, 820)
    driver.execute_script("localStorage.removeItem('olivos.webui.notifications')")
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    driver.execute_script("setSidebarCollapsed(false, false); notify('一'); notify('二')")

    expanded = driver.execute_script("""
        const btn = document.querySelector('#navigation [data-page="notifications"]');
        const icon = btn.querySelector('.nav-icon').getBoundingClientRect();
        const label = btn.querySelector('.nav-label').getBoundingClientRect();
        const badgeEl = document.getElementById('notification-badge');
        const badge = badgeEl.getBoundingClientRect();
        const style = getComputedStyle(badgeEl);
        return {
          position: style.position,
          display: style.display,
          iconMidY: (icon.top + icon.bottom) / 2,
          badgeMidY: (badge.top + badge.bottom) / 2,
          badgeLeft: badge.left,
          labelRight: label.right,
          height: badge.height,
          text: badgeEl.textContent,
        };
    """)
    assert expanded['text'] == '2', expanded
    assert expanded['position'] == 'static', expanded
    assert expanded['display'] in ('flex', 'inline-flex'), expanded
    assert expanded['height'] == pytest.approx(18, abs=0.5), expanded
    assert abs(expanded['badgeMidY'] - expanded['iconMidY']) <= 1.5, expanded
    assert expanded['badgeLeft'] >= expanded['labelRight'] - 0.5, expanded

    driver.execute_script("setSidebarCollapsed(true, false)")
    browser.wait.until(lambda _: driver.execute_script(
        "return getComputedStyle(document.getElementById('notification-badge')).position === 'absolute'"))

    def measure_collapsed():
        return driver.execute_script("""
            const btn = document.querySelector('#navigation [data-page="notifications"]');
            const btnRect = btn.getBoundingClientRect();
            const icon = btn.querySelector('.nav-icon').getBoundingClientRect();
            const badgeEl = document.getElementById('notification-badge');
            const badge = badgeEl.getBoundingClientRect();
            const style = getComputedStyle(badgeEl);
            const overlapW = Math.max(0, Math.min(icon.right, badge.right) - Math.max(icon.left, badge.left));
            const overlapH = Math.max(0, Math.min(icon.bottom, badge.bottom) - Math.max(icon.top, badge.top));
            const iconArea = icon.width * icon.height;
            return {
              text: badgeEl.textContent,
              display: style.display,
              inside: badge.left >= btnRect.left - 0.5 && badge.top >= btnRect.top - 0.5 &&
                badge.right <= btnRect.right + 0.5 && badge.bottom <= btnRect.bottom + 0.5,
              topGap: badge.top - btnRect.top,
              rightGap: btnRect.right - badge.right,
              inTopRightQuadrant:
                (badge.left + badge.right) / 2 > (btnRect.left + btnRect.right) / 2 &&
                (badge.top + badge.bottom) / 2 < (btnRect.top + btnRect.bottom) / 2,
              overlapRatio: iconArea > 0 ? (overlapW * overlapH) / iconArea : 1,
              width: badge.width,
              height: badge.height,
            };
        """)

    collapsed = measure_collapsed()
    assert collapsed['inside'], collapsed
    assert collapsed['display'] in ('flex', 'inline-flex'), collapsed
    assert collapsed['height'] == pytest.approx(16, abs=0.5), collapsed
    assert collapsed['height'] < expanded['height'], collapsed
    assert 3 <= collapsed['topGap'] <= 7 and 5 <= collapsed['rightGap'] <= 9, collapsed
    assert collapsed['inTopRightQuadrant'], collapsed
    assert collapsed['overlapRatio'] < 0.25, collapsed

    driver.execute_script("""
        for (let i = 0; i < 105; i++) recordNotification('n-' + i, 'info', 'dashboard');
    """)
    collapsed_99 = measure_collapsed()
    assert collapsed_99['text'] == '99+', collapsed_99
    assert collapsed_99['inside'], collapsed_99
    assert collapsed_99['height'] == pytest.approx(16, abs=0.5), collapsed_99
    assert collapsed_99['width'] > collapsed['width'], collapsed_99
    assert 3 <= collapsed_99['topGap'] <= 7 and 5 <= collapsed_99['rightGap'] <= 9, collapsed_99
    assert collapsed_99['inTopRightQuadrant'], collapsed_99

    driver.execute_script("markNotificationsRead()")
    assert driver.execute_script(
        "return getComputedStyle(document.getElementById('notification-badge')).display") == 'none'
    driver.execute_script("setSidebarCollapsed(false, false)")


@pytest.mark.browser
def test_notification_cards_and_toasts_use_inset_accent_bars(browser):
    driver = browser.driver
    driver.execute_script("localStorage.removeItem('olivos.webui.notifications')")
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    driver.execute_script("notify('侧条样式通知')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.querySelectorAll('#toast-stack .toast').length === 1"))
    browser.click('[data-page="notifications"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'notifications')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.querySelectorAll('#notification-list .notification-item').length === 1"))
    driver.execute_script("notify('侧条样式通知二')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.querySelectorAll('#toast-stack .toast').length > 0"))

    def read_bars():
        return driver.execute_script("""
            const read = (node) => {
              const rect = node.getBoundingClientRect();
              const style = getComputedStyle(node);
              const bar = getComputedStyle(node, '::before');
              return {
                borderLeft: style.borderLeftWidth,
                width: parseFloat(bar.width),
                left: parseFloat(bar.left),
                top: parseFloat(bar.top),
                bottom: parseFloat(bar.bottom),
                radius: bar.borderTopLeftRadius,
                height: rect.height,
                maxRadius: style.getPropertyValue('--notification-indicator-max-radius').trim(),
              };
            };
            const root = getComputedStyle(document.documentElement);
            return {
              toast: read(document.querySelector('#toast-stack .toast')),
              item: read(document.querySelector('#notification-list .notification-item')),
              pill: root.getPropertyValue('--radius-pill').trim(),
              cardRadius: root.getPropertyValue('--radius-surface').trim(),
            };
        """)

    for theme_id in (
        'classic', 'fluent', 'console', 'dashboard', 'olivos-tech',
        'olivos-neo-brutalism', 'olivos-avant-garde', 'dense-ai', 'dense-ai-plus',
        'prts', 'metro', 'tactical-terminal', 'golden-strawberry', 'delicious-fruit', 'lanota', 'arcaea',
    ):
        driver.execute_script(
            "OlivOSThemes.apply(arguments[0]); notify('侧条样式通知 ' + arguments[0])", theme_id)
        browser.wait.until(lambda _, target=theme_id: driver.execute_script(
            "return document.documentElement.dataset.themeId === arguments[0]", target))
        browser.wait.until(lambda _: driver.execute_script(
            "return document.querySelectorAll('#toast-stack .toast').length > 0"))
        values = read_bars()
        card_radius = float(values['cardRadius'].removesuffix('px'))
        max_radius = float(values['toast']['maxRadius'].removesuffix('px'))
        inset = 0 if card_radius == 0 else 5
        # 圆角达到阈值后强调条按设计收为 0；dense-ai / dense-ai-plus 属于这种情况。
        expected_width = 0 if card_radius >= max_radius else 3
        for key in ('toast', 'item'):
            bar = values[key]
            assert bar['borderLeft'] == '1px', (theme_id, key, values)
            assert bar['width'] == expected_width and bar['left'] == 0, (theme_id, key, values)
            assert bar['top'] == inset and bar['bottom'] == inset, (theme_id, key, values)
            assert 0 < bar['height'] - bar['top'] - bar['bottom'] <= bar['height'], (theme_id, key, values)
            assert bar['radius'] == values['pill'], (theme_id, key, values)

    driver.execute_script("document.documentElement.style.setProperty('--radius-surface', '16px')")
    hidden = read_bars()
    assert hidden['item']['width'] == 0, hidden
    assert hidden['toast']['width'] == 0, hidden
    driver.execute_script("document.documentElement.style.removeProperty('--radius-surface')")


@pytest.mark.browser
def test_notifications_and_toast_fit_mobile(browser):
    driver = browser.driver
    set_viewport(browser, 390, 844, mobile_device=True)
    driver.execute_script("localStorage.removeItem('olivos.webui.notifications')")
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    driver.execute_script("notify('移动端通知')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.querySelectorAll('#toast-stack .toast').length === 1"))
    geometry = driver.execute_script("""
        const toast = document.querySelector('#toast-stack .toast').getBoundingClientRect();
        return {left: toast.left, right: toast.right, width: toast.width};
    """)
    assert 0 <= geometry['left'] and geometry['right'] <= 390.5, geometry
    assert geometry['width'] > 0, geometry

    browser.open_sidebar()
    browser.click('[data-page="notifications"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'notifications')
    metrics = driver.execute_script("""
        const list = document.getElementById('notification-list').getBoundingClientRect();
        const item = document.querySelector('.notification-item').getBoundingClientRect();
        return {
          listLeft: list.left,
          itemRight: item.right,
          itemLeft: item.left,
          scrollWidth: document.documentElement.scrollWidth,
          innerWidth,
        };
    """)
    assert metrics['itemLeft'] >= metrics['listLeft'] - 0.5, metrics
    assert metrics['itemRight'] <= metrics['innerWidth'] + 0.5, metrics
    assert metrics['scrollWidth'] <= metrics['innerWidth'] + 1, metrics


@pytest.mark.browser
def test_notification_page_tolerates_unknown_source_page(browser):
    driver = browser.driver
    driver.execute_script("""
        localStorage.setItem('olivos.webui.notifications', JSON.stringify([{
          id: 1, time: Date.now(), kind: 'info', message: '坏来源通知', page: '__proto__', read: false,
        }]));
        localStorage.removeItem('olivos.webui.notifications.cleared');
    """)
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.click('[data-page="notifications"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'notifications')
    item = driver.execute_script("""
        const item = document.querySelector('#notification-list .notification-item');
        return item && {
          message: item.querySelector('.notification-message').textContent,
          source: item.querySelector('.notification-source')?.textContent || '',
        };
    """)
    assert item == {'message': '坏来源通知', 'source': '插件页面'}, item


@pytest.mark.browser
def test_notification_kind_and_source_can_be_overridden(browser):
    driver = browser.driver
    driver.execute_script("""
        state.notifications = [];
        state.notificationClearedAt = 0;
        localStorage.removeItem('olivos.webui.notifications');
        localStorage.removeItem('olivos.webui.notifications.cleared');
        updateNotificationBadge();
        notify('后台保存完成', {kind: 'success', page: 'accounts'});
        notify('后台保存失败', {kind: 'error', page: 'accounts'});
    """)
    browser.wait.until(lambda _: driver.execute_script(
        "return document.querySelectorAll('#toast-stack .toast').length === 2"))
    toasts = driver.execute_script("""
        return [...document.querySelectorAll('#toast-stack .toast')].map((toast) => ({
          kind: toast.dataset.kind,
          role: toast.getAttribute('role'),
        }));
    """)
    assert toasts == [
        {'kind': 'success', 'role': 'status'},
        {'kind': 'error', 'role': 'alert'},
    ], toasts
    items = driver.execute_script(
        "return state.notifications.map((item) => ({kind: item.kind, page: item.page}))")
    assert items == [
        {'kind': 'success', 'page': 'accounts'},
        {'kind': 'error', 'page': 'accounts'},
    ], items


@pytest.mark.browser
def test_toast_stays_visible_when_focus_leaves_while_hovered(browser):
    driver = browser.driver
    driver.execute_script("state.toastDurations = {info: 1000}")
    driver.execute_script("notify('对照通知')")
    from selenium.webdriver.support.ui import WebDriverWait
    WebDriverWait(driver, 2).until(lambda _: driver.execute_script(
        "return document.querySelectorAll('#toast-stack .toast').length === 0"))
    driver.execute_script("""
        notify('悬停中的通知');
        const toast = document.querySelector('#toast-stack .toast:last-child');
        toast.dispatchEvent(new MouseEvent('mouseenter'));
        toast.querySelector('.toast-close').focus();
        document.activeElement.blur();
    """)
    browser.wait.until(lambda _: driver.execute_script(
        "return document.querySelectorAll('#toast-stack .toast').length === 1"))
    time.sleep(1.2)
    assert driver.execute_script(
        "return document.querySelectorAll('#toast-stack .toast').length") == 1
    browser.click('#toast-stack .toast:last-child .toast-close')


@pytest.mark.browser
def test_logout_clears_active_toasts(browser):
    driver = browser.driver
    driver.execute_script("notify('旧会话提示')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.querySelectorAll('#toast-stack .toast').length === 1"))
    browser.click('#logout')
    browser.wait.until(lambda _: browser.find('#login').is_displayed())
    assert not driver.find_elements('css selector', '#toast-stack .toast')


@pytest.mark.browser
def test_notifications_sync_and_clear_across_tabs(browser):
    driver = browser.driver
    driver.execute_script("""
        state.notifications = [];
        state.notificationClearedAt = 0;
        localStorage.removeItem('olivos.webui.notifications');
        localStorage.removeItem('olivos.webui.notifications.cleared');
        updateNotificationBadge();
    """)
    first = driver.current_window_handle
    driver.execute_script("window.open(location.href, '_blank')")
    browser.wait.until(lambda _: len(driver.window_handles) == 2)
    second = next(handle for handle in driver.window_handles if handle != first)
    driver.switch_to.window(second)
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    driver.execute_script("notify('来自标签页 B')")
    driver.switch_to.window(first)
    browser.wait.until(lambda _: driver.execute_script(
        "return state.notifications.some((item) => item.message === '来自标签页 B')"))
    driver.execute_script("notify('来自标签页 A')")
    driver.switch_to.window(second)
    browser.wait.until(lambda _: driver.execute_script('return state.notifications.length === 2'))
    driver.execute_script("""
        window.confirm = () => true;
        clearNotifications();
    """)
    driver.switch_to.window(first)
    browser.wait.until(lambda _: driver.execute_script('return state.notifications.length === 0'))
    assert driver.execute_script(
        "return document.getElementById('notification-badge').hidden") is True
    driver.switch_to.window(second)
    driver.close()
    driver.switch_to.window(first)


@pytest.mark.browser
def test_theme_page_switches_builtin_themes_and_modes(browser):
    driver = browser.driver
    driver.execute_script("""
        localStorage.removeItem('olivos.webui.theme');
        localStorage.removeItem('olivos.webui.theme.id');
    """)
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.click('[data-page="themes"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'themes')
    cards = driver.execute_script("""
        return [...document.querySelectorAll('#theme-list .theme-card')].map((card) => ({
          id: card.dataset.themeId,
          name: card.querySelector('.theme-card-name').textContent,
          checked: card.getAttribute('aria-checked'),
          darkOnly: card.dataset.darkOnly,
        }));
    """)
    assert [card['id'] for card in cards] == [
        'classic', 'olivos-avant-garde', 'fluent', 'olivos-tech',
        'olivos-neo-brutalism', 'dashboard', 'console', 'dense-ai', 'dense-ai-plus',
        'tactical-terminal', 'prts', 'metro', 'golden-strawberry', 'delicious-fruit',
        'lanota', 'arcaea',
    ]
    assert [card['name'] for card in cards] == [
        '经典', '青果先锋', 'Fluent', '青果科技', '青果新粗野派', '仪表', '终端', '浓郁智能', '真·浓郁智能',
        '战术终端', 'PRTS 终端', 'Metro 磁贴', '金草莓', '美味水果', '调律诗篇', '韵律源点',
    ]
    assert cards[0]['checked'] == 'true'
    assert [card['darkOnly'] for card in cards] == [
        'false', 'false', 'false', 'false', 'false', 'true', 'true', 'true', 'false', 'true', 'true',
        'false', 'false', 'false', 'false', 'false',
    ]

    browser.click('#theme-list .theme-card[data-theme-id="console"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'console'"))
    styles = driver.execute_script("""
        const root = getComputedStyle(document.documentElement);
        const card = getComputedStyle(document.querySelector('#theme-list .theme-card'));
        const title = getComputedStyle(document.getElementById('page-title'));
        return {
          radius: root.getPropertyValue('--radius-panel').trim(),
          surface: root.getPropertyValue('--radius-surface').trim(),
          font: root.getPropertyValue('--font-display').trim(),
          cardRadius: card.borderRadius,
          titleFont: title.fontFamily,
          stored: localStorage.getItem('olivos.webui.theme.id'),
          checked: document.querySelector('#theme-list .theme-card[aria-checked="true"]').dataset.themeId,
          scheme: document.documentElement.dataset.theme,
          disabledModes: document.querySelectorAll('#theme-mode-switch button:disabled').length,
          toggleDisabled: document.querySelector('#sidebar [data-theme-toggle]').disabled,
          badge: (document.querySelector('#theme-list .theme-card[data-theme-id="console"]')
            ?.querySelector('.theme-card-badge')?.textContent) || '',
          current: document.getElementById('theme-current').textContent,
        };
    """)
    assert styles['radius'] == '0px', styles
    assert styles['surface'] == '0px', styles
    assert 'Cascadia Mono' in styles['font'], styles
    assert styles['cardRadius'] == '0px', styles
    assert 'Cascadia Mono' in styles['titleFont'], styles
    assert styles['stored'] == 'console' and styles['checked'] == 'console', styles
    assert styles['scheme'] == 'dark', styles
    assert styles['disabledModes'] == 3, styles
    assert styles['toggleDisabled'] is True, styles
    assert styles['badge'] == '', styles
    assert styles['current'] == '当前主题：终端', styles

    driver.execute_script("document.querySelector('#theme-mode-switch button:nth-child(2)').click()")
    assert driver.execute_script("return document.documentElement.dataset.theme") == 'dark'

    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'themes')
    assert driver.execute_script("""
        return [
          document.documentElement.dataset.themeId,
          document.documentElement.dataset.theme,
          document.querySelector('#sidebar [data-theme-toggle]').disabled,
        ];
    """) == ['console', 'dark', True]

    browser.click('#theme-list .theme-card[data-theme-id="fluent"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'fluent'"))
    driver.execute_script("OlivOSThemes.setMode('light')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.theme === 'light'"))
    assert driver.execute_script(
        "return [document.documentElement.dataset.themeId, "
        "document.querySelector('#sidebar [data-theme-toggle]').disabled]"
    ) == ['fluent', False]
    browser.click('#sidebar [data-theme-toggle]')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.theme === 'dark'"))
    assert driver.execute_script(
        "return [document.documentElement.dataset.themeId, localStorage.getItem('olivos.webui.theme')]"
    ) == ['fluent', 'dark']


@pytest.mark.browser
def test_theme_previews_are_not_repainted_by_active_theme(browser):
    driver = browser.driver
    driver.execute_script("""
        localStorage.removeItem('olivos.webui.theme');
        localStorage.removeItem('olivos.webui.theme.id');
    """)
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.click('[data-page="themes"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'themes')
    # 固定深色，避免切换深色专用主题时预览按 scheme 正常换色，干扰对比。
    driver.execute_script("OlivOSThemes.setMode('dark')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.theme === 'dark'"))

    def previews():
        return driver.execute_script("""
            const read = (node) => {
              const style = getComputedStyle(node);
              return [style.backgroundColor, style.backgroundImage];
            };
            return Object.fromEntries([...document.querySelectorAll('#theme-list .theme-preview')]
              .map((node) => [node.dataset.themePreview, read(node)]));
        """)

    baseline = previews()
    assert baseline['classic'][1] == 'none', baseline
    assert baseline['tactical-terminal'][1] != 'none', baseline
    assert baseline['prts'][1] != 'none', baseline

    for theme_id in ('tactical-terminal', 'prts', 'golden-strawberry', 'delicious-fruit', 'lanota', 'arcaea'):
        driver.execute_script("OlivOSThemes.apply(arguments[0])", theme_id)
        browser.wait.until(lambda _, target=theme_id: driver.execute_script(
            "return document.documentElement.dataset.themeId === arguments[0]", target))
        assert previews() == baseline, theme_id


@pytest.mark.browser
def test_theme_forced_card_has_no_badge_and_check_stays_right(browser):
    driver = browser.driver
    driver.execute_script("""
        localStorage.removeItem('olivos.webui.theme');
        localStorage.removeItem('olivos.webui.theme.id');
    """)
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.click('[data-page="themes"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'themes')
    browser.click('#theme-list .theme-card[data-theme-id="console"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'console'"))
    values = driver.execute_script("""
        const card = document.querySelector('#theme-list .theme-card[data-theme-id="console"]');
        const name = card.querySelector('.theme-card-name');
        const check = card.querySelector('.theme-card-check');
        const cardRect = card.getBoundingClientRect();
        const nameRect = name.getBoundingClientRect();
        const checkRect = check.getBoundingClientRect();
        return {
          justify: getComputedStyle(card.querySelector('.theme-card-head')).justifyContent,
          hasBadge: Boolean(card.querySelector('.theme-card-badge')),
          nameCheckGap: checkRect.left - nameRect.right,
          checkInset: cardRect.right - checkRect.right,
        };
    """)
    assert values['hasBadge'] is False, values
    assert values['justify'] != 'space-between', values
    assert values['nameCheckGap'] >= 0, values
    assert 0 <= values['checkInset'] <= 16, values


@pytest.mark.browser
def test_theme_descriptions_are_localized(browser):
    driver = browser.driver
    browser.click('[data-page="themes"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'themes')

    def descriptions():
        return driver.execute_script("""
            return [...document.querySelectorAll('#theme-list .theme-card-desc')]
              .map((node) => node.textContent);
        """)

    assert descriptions() == [
        'OlivOS 经典，梦开始的地方',
        '加入光荣的进化',
        'Fluent 原生，细腻，醒目',
        '只需将技术方法应用',
        '打破惯性，领先半步',
        '深夜，仪表盘与监控室老大爷',
        '直来直去，属于极客的终端',
        '我去，一眼AI！',
        '听说浓郁智能 AI 味不足？',
        '部署状态正常，等待下一步指令',
        '博士，系统已就绪。',
        '内容先于装饰，磁贴就是界面',
        '只需呼吸。',
        '哎，我真的是服了，大明星主题啊。',
        '人类在神圣的沉默当中学会历史',
        '两个少女前往探索一个支离破碎的世界。那里伴随着一个声音：一段尘封的过往即将被揭开……',
    ]
    driver.execute_script("document.querySelector('#sidebar [data-language-toggle]').click()")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.lang === 'en-US'"))
    browser.wait.until(lambda _: descriptions() == [
        'Classic OlivOS, where the dream began.',
        'Join the glorious evolution',
        'Native Fluent, refined and striking.',
        'Just apply the technical method',
        'Break the pattern. Stay a step ahead.',
        'Late at night, the dashboard and the old-timer in the control room.',
        'No-nonsense, a terminal for geeks.',
        'Yes, indeed. It is called AI.',
        'Think Dense AI was not AI enough?',
        'Deployment status nominal. Awaiting the next order.',
        'Doctor, the system is ready.',
        'Content before chrome. Tiles are the interface.',
        'Just breathe.',
        'Oh come on, seriously? A superstar theme?!',
        'History is learned through sacred silence.',
        'Two young girls explore a shattered world—filled with sound: a past to be uncovered',
    ])
    assert browser.text(
        '#theme-list .theme-card[data-theme-id="dense-ai-plus"] .theme-card-name') == 'Dense AI Plus'
    assert browser.text(
        '#theme-list .theme-card[data-theme-id="golden-strawberry"] .theme-card-name') == 'Golden Strawberry'
    assert browser.text(
        '#theme-list .theme-card[data-theme-id="delicious-fruit"] .theme-card-name') == 'Delicious Fruit'
    assert browser.text(
        '#theme-list .theme-card[data-theme-id="lanota"] .theme-card-name') == 'Lanota'
    assert browser.text(
        '#theme-list .theme-card[data-theme-id="arcaea"] .theme-card-name') == 'Arcaea'


@pytest.mark.browser
def test_external_theme_cards_show_origin_delete_and_reload_notice(browser, navigation_host):
    from pathlib import Path

    import OlivOS

    driver = browser.driver
    themes_dir = Path.cwd() / 'themes'
    plugin_manifest = {
        'id': 'demo-plugin-theme',
        'apiVersion': 1,
        'order': 210,
        'scheme': 'both',
        'name': {'zh-CN': 'ThemeBench 基准主题（琥珀）', 'en-US': 'ThemeBench Amber'},
        'description': {'zh-CN': '插件主题库基准测试主题 v1：琥珀配色与行为模块横幅。', 'en-US': 'Installed by a plugin'},
        'tokens': {
            'shared': {'--radius-panel': '3px'},
            'light': {'--bg': '#faf0e6'},
            'dark': {'--bg': '#201010'},
        },
        'preview': {
            'tokens': {'--preview-bg': '#faf0e6'},
            'dark': {'--preview-bg': '#201010'},
        },
    }
    behavior = (
        "window.OlivOSThemeBehaviors['demo-plugin-theme'] = {"
        " mount() { document.body.dataset.demoThemeMounted = 'true'; },"
        " unmount() { delete document.body.dataset.demoThemeMounted; } };"
    )
    OlivOS.themeAPI.install({
        'manifest': plugin_manifest,
        'css': ":root[data-theme-id='demo-plugin-theme'][data-theme='light'] { --bg: #faf0e6; }",
        'behavior': behavior,
    }, namespace='DemoPlugin')
    user_dir = themes_dir / 'demo-user-theme'
    user_dir.mkdir(parents=True)
    (user_dir / 'theme.json').write_text(json.dumps({
        'id': 'demo-user-theme',
        'apiVersion': 1,
        'order': 1,
        'scheme': 'light',
        'name': {'zh-CN': '用户演示主题', 'en-US': 'User Demo Theme'},
        'description': {'zh-CN': '用户手动添加的主题', 'en-US': 'Placed by the user'},
        'tokens': {'shared': {'--radius-panel': '5px'}},
    }, ensure_ascii=False), encoding='utf-8')
    (user_dir / 'theme.css').write_text(
        ":root[data-theme-id='demo-user-theme'] { --bg: #f0f8ff; }", encoding='utf-8')

    driver.execute_script("""
        localStorage.removeItem('olivos.webui.theme');
        localStorage.removeItem('olivos.webui.theme.id');
    """)
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.click('[data-page="themes"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'themes')
    cards = driver.execute_script("""
        return [...document.querySelectorAll('#theme-list .theme-card')].map((card) => ({
          id: card.dataset.themeId,
          tag: card.tagName,
          origin: card.dataset.themeOrigin,
          originLabel: card.querySelector('.theme-card-origin')?.textContent || '',
          hasDelete: Boolean(card.querySelector('.theme-card-delete')),
        }));
    """)
    assert [card['id'] for card in cards[:15]] == [
        'classic', 'olivos-avant-garde', 'fluent', 'olivos-tech',
        'olivos-neo-brutalism', 'dashboard', 'console', 'dense-ai', 'dense-ai-plus',
        'tactical-terminal', 'prts', 'metro', 'golden-strawberry', 'delicious-fruit',
        'lanota',
    ]
    assert [card['id'] for card in cards[15:]] == ['demo-user-theme', 'demo-plugin-theme']
    assert all(card['tag'] == 'DIV' for card in cards)
    assert all(card['origin'] == 'builtin' and not card['hasDelete']
               and card['originLabel'] == '' for card in cards[:15])
    assert cards[15]['origin'] == 'user' and cards[15]['originLabel'] == '用户添加'
    assert cards[15]['hasDelete'] is True
    assert cards[16]['origin'] == 'plugin' and cards[16]['originLabel'] == '来自插件：DemoPlugin'
    assert cards[16]['hasDelete'] is True
    overflow = driver.execute_script('''
        return [...document.querySelectorAll('#theme-list .theme-card')]
          .filter((card) => card.dataset.themeOrigin !== 'builtin')
          .map((card) => {
            const origin = card.querySelector('.theme-card-origin');
            const cardRect = card.getBoundingClientRect();
            const originRect = origin ? origin.getBoundingClientRect() : null;
            return {
              id: card.dataset.themeId,
              overflow: card.scrollWidth - card.clientWidth,
              originRight: originRect ? originRect.right : 0,
              cardRight: cardRect.right,
              cardLeft: cardRect.left,
            };
          });
    ''')
    assert all(item['overflow'] <= 1 and item['originRight'] <= item['cardRight'] and
               item['originRight'] >= item['cardLeft'] for item in overflow), overflow

    browser.click('#theme-list .theme-card[data-theme-id="demo-plugin-theme"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'demo-plugin-theme'"))
    state = driver.execute_script("""
        return {
          radius: getComputedStyle(document.documentElement).getPropertyValue('--radius-panel').trim(),
          mounted: document.body.dataset.demoThemeMounted || '',
          checked: document.querySelector('#theme-list .theme-card[aria-checked="true"]').dataset.themeId,
        };
    """)
    assert state == {'radius': '3px', 'mounted': 'true', 'checked': 'demo-plugin-theme'}
    browser.click('#theme-list .theme-card[data-theme-id="classic"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'classic'"))
    assert driver.execute_script("return document.body.dataset.demoThemeMounted || ''") == ''

    navigation_host.publish('events', {'type': 'themes', 'operation': 'install', 'theme_id': 'demo-plugin-theme'})
    browser.wait.until(lambda _: browser.find('#themes-reload-banner').is_displayed())
    assert '主题库已变更' in browser.text('#themes-reload-banner')
    driver.execute_script("window.__themeReloadMarker = 'before-reload'")
    browser.click('#themes-reload-button')
    browser.wait.until(lambda _: driver.execute_script(
        "return typeof window.__themeReloadMarker === 'undefined' && "
        "document.readyState === 'complete' && state.page === 'themes' && "
        "[...document.querySelectorAll('#theme-list .theme-card')].some("
        "(card) => card.dataset.themeId === 'demo-plugin-theme')"))
    assert driver.execute_script("return typeof window.__themeReloadMarker") == 'undefined'
    driver.execute_script('window.confirm = () => true')
    browser.click('#theme-list .theme-card[data-theme-id="demo-plugin-theme"] .theme-card-delete')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.readyState === 'complete' && state.page === 'themes' && "
        "document.querySelectorAll('#theme-list .theme-card').length === 16 && "
        "![...document.querySelectorAll('#theme-list .theme-card')].some("
        "(card) => card.dataset.themeId === 'demo-plugin-theme')"))
    assert not (themes_dir / 'demo-plugin-theme').exists()
    driver.execute_script('window.confirm = () => true')
    browser.click('#theme-list .theme-card[data-theme-id="demo-user-theme"] .theme-card-delete')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.readyState === 'complete' && state.page === 'themes' && "
        "document.querySelectorAll('#theme-list .theme-card').length === 15"))
    assert not user_dir.exists()


@pytest.mark.browser
def test_tactical_terminal_collapsed_plugin_rail_hover_stays_visible(browser):
    driver = browser.driver
    driver.execute_script("OlivOSThemes.apply('tactical-terminal')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'tactical-terminal'"))
    browser.click('#sidebar-toggle')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('shell').dataset.sidebarCollapsed === 'true' && "
        "document.getElementById('sidebar').getBoundingClientRect().width < 70"))
    rect = driver.execute_script("""
        const rect = document.getElementById('plugin-pages-rail').getBoundingClientRect();
        return {x: rect.x + rect.width / 2, y: rect.y + rect.height / 2};
    """)
    driver.execute_cdp_cmd('Input.dispatchMouseEvent', {
        'type': 'mouseMoved', 'x': rect['x'], 'y': rect['y']})
    browser.wait.until(lambda _: driver.execute_script(
        "return getComputedStyle(document.getElementById('plugin-pages-rail')).backgroundColor"
        " === 'rgba(255, 255, 255, 0.12)'"))
    values = driver.execute_script("""
        const rail = document.getElementById('plugin-pages-rail');
        const style = getComputedStyle(rail);
        return {
          background: style.backgroundColor,
          color: style.color,
          icon: getComputedStyle(rail.querySelector('svg')).stroke,
        };
    """)
    assert values['background'] == 'rgba(255, 255, 255, 0.12)', values
    assert values['color'] == 'rgb(255, 255, 255)', values
    assert values['icon'] == 'rgb(255, 255, 255)', values


@pytest.mark.browser
def test_tactical_terminal_collapsed_plugin_flyout_keeps_dark_text(browser):
    driver = browser.driver
    driver.execute_script("OlivOSThemes.apply('tactical-terminal')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'tactical-terminal'"))
    browser.click('#sidebar-toggle')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('shell').dataset.sidebarCollapsed === 'true'"))
    browser.click('#plugin-pages-rail')
    browser.wait.until(lambda _: driver.execute_script(
        "const nav = document.getElementById('plugin-navigation');"
        "return document.getElementById('shell').dataset.pluginPagesOpen === 'true' && "
        "getComputedStyle(nav).visibility === 'visible'"))
    browser.wait.until(lambda _: driver.execute_script(
        "return getComputedStyle(document.querySelector('#plugin-navigation-toggle')).color"
        " === 'rgb(17, 19, 24)' && "
        "getComputedStyle(document.getElementById('plugin-navigation')).backgroundColor"
        " === 'rgb(236, 236, 234)'"))
    values = driver.execute_script("""
        const read = (selector) => {
          const node = document.querySelector(selector);
          return node ? getComputedStyle(node).color : '';
        };
        return {
          navBackground: getComputedStyle(
            document.getElementById('plugin-navigation')).backgroundColor,
          heading: read('#plugin-navigation-toggle'),
          group: read('#plugin-links .plugin-group-toggle'),
          entry: read('#plugin-links .plugin-link-entry'),
        };
    """)
    assert values['navBackground'] == 'rgb(236, 236, 234)', values
    assert values['heading'] == 'rgb(17, 19, 24)', values
    assert values['group'] not in ('rgb(255, 255, 255)', 'rgba(255, 255, 255, 0.78)'), values
    assert values['entry'] not in ('rgb(255, 255, 255)', 'rgba(255, 255, 255, 0.78)'), values


@pytest.mark.browser
@pytest.mark.parametrize('height', [900, 760, 700, 561])
def test_tactical_terminal_header_dividers_align_across_viewport_heights(browser, height):
    driver = browser.driver
    driver.execute_script("OlivOSThemes.apply('tactical-terminal')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'tactical-terminal'"))
    set_viewport(browser, 1440, height)
    values = driver.execute_script("""
        const header = document.querySelector('#shell > main > header').getBoundingClientRect();
        const sidebar = document.querySelector('#sidebar .sidebar-head').getBoundingClientRect();
        return {
          headerBottom: header.bottom,
          sidebarBottom: sidebar.bottom,
          eyebrowVisible: document.querySelector('.tt-eyebrow').getClientRects().length > 0,
        };
    """)
    assert abs(values['headerBottom'] - values['sidebarBottom']) <= 1, values
    assert values['eyebrowVisible'] is True, values


@pytest.mark.browser
def test_tactical_terminal_dashboard_logs_and_copy_follow_host(browser):
    driver = browser.driver
    driver.execute_script("""
        window.__ttOriginalApi = window.api;
        window.__ttLogCalls = [];
        window.api = async (path) => {
          window.__ttLogCalls.push(path);
          return {items: Array.from({length: 8}, (_, index) => ({
            level: 2,
            time: `2026-12-09 05:22:0${index + 1}`,
            op_text: `LOG ${index}`,
          }))};
        };
    """)
    try:
        driver.execute_script("OlivOSThemes.apply('tactical-terminal')")
        browser.wait.until(lambda _: driver.execute_script(
            "return document.documentElement.dataset.themeId === 'tactical-terminal'"))
        browser.wait.until(lambda _: driver.execute_script(
            "return document.querySelectorAll('.tt-log-line').length === 6"))
        values = driver.execute_script("""
            return {
              call: window.__ttLogCalls.at(-1),
              first: document.querySelector('.tt-log-message').textContent,
              last: [...document.querySelectorAll('.tt-log-message')].at(-1).textContent,
              time: document.querySelector('.tt-log-time').textContent,
            };
        """)
        assert 'tail=6' in values['call'], values
        assert values['first'] == 'LOG 2', values
        assert values['last'] == 'LOG 7', values
        assert values['time'] == '05:22:03', values

        driver.execute_script("OlivOSI18N.setLanguage('en-US')")
        browser.wait.until(lambda _: driver.execute_script(
            "return document.documentElement.lang === 'en-US'"))
        browser.wait.until(lambda _: driver.execute_script(
            "return document.querySelector('.tt-command-panel .tt-extra-head strong')"
            ".textContent === 'COMMAND CONSOLE'"))
        localized = driver.execute_script("""
            const input = document.querySelector('.tt-command-field input');
            return {
              event: document.querySelector('.tt-log-panel .tt-extra-head strong').textContent,
              command: document.querySelector('.tt-command-panel .tt-extra-head strong').textContent,
              placeholder: input.placeholder,
              label: input.getAttribute('aria-label'),
            };
        """)
        assert localized == {
            'event': 'EVENT LOG',
            'command': 'COMMAND CONSOLE',
            'placeholder': 'Enter a terminal command',
            'label': 'Enter a terminal command',
        }, localized

        driver.execute_script("window.api = async () => { throw new Error('offline'); }")
        browser.click('[data-page="logs"]')
        browser.wait.until(lambda _: driver.execute_script('return state.page') == 'logs')
        browser.click('[data-page="dashboard"]')
        browser.wait.until(lambda _: driver.execute_script('return state.page') == 'dashboard')
        browser.wait.until(lambda _: driver.execute_script(
            "return document.querySelector('.tt-log-empty')?.textContent.includes('LOG LINK LOST')"))
    finally:
        driver.execute_script("""
            OlivOSI18N.setLanguage('zh-CN');
            OlivOSThemes.apply('classic');
            window.api = window.__ttOriginalApi;
            delete window.__ttOriginalApi;
            delete window.__ttLogCalls;
        """)


@pytest.mark.browser
def test_tactical_terminal_hud_follows_page_and_unmounts(browser):
    driver = browser.driver
    driver.execute_script("OlivOSThemes.apply('tactical-terminal')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'tactical-terminal'"))
    browser.click('[data-page="dashboard"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'dashboard')
    browser.wait.until(lambda _: driver.execute_script(
        "return Boolean(document.querySelector('.tt-top-hud') && document.querySelector('.tt-alert-strip'))"))

    def snapshot():
        return driver.execute_script("""
        const title = document.getElementById('page-title');
        const header = document.querySelector('#shell > main > header');
        const sidebarHead = document.querySelector('#sidebar .sidebar-head');
        const scanline = getComputedStyle(document.body, '::after');
        const connection = getComputedStyle(document.getElementById('connection'));
        return {
          eyebrow: title.dataset.ttEyebrow,
          eyebrowText: document.querySelector('.tt-eyebrow')?.textContent || '',
          alertVisible: !document.querySelector('.tt-alert-strip').hidden,
          alertText: document.querySelector('.tt-alert-message')?.textContent || '',
          badge: document.querySelector('.tt-level-badge')?.textContent || '',
          status: document.querySelector('.tt-top-status')?.textContent || '',
          chips: document.querySelectorAll('.tt-sidebar-chip').length,
          footerLabel: getComputedStyle(
            document.querySelector('#shell .sidebar-footer'), '::before').content,
          footerVisible: !document.querySelector('.tt-page-footer').hidden,
          dashboardExtra: Boolean(document.querySelector('.tt-dashboard-extra')),
          cardMeters: document.querySelectorAll('.tt-card-meter').length,
          themeChips: document.querySelectorAll('.tt-theme-chip').length,
          commandPanel: Boolean(document.querySelector('.tt-command-panel')),
          dashboardPanel: getComputedStyle(
            document.querySelector('#statistics-content .dashboard-panel')).backgroundColor,
          headerBottom: header.getBoundingClientRect().bottom,
          sidebarHeadBottom: sidebarHead.getBoundingClientRect().bottom,
          scanline: {
            position: scanline.position,
            pointerEvents: scanline.pointerEvents,
            image: scanline.backgroundImage,
            opacity: scanline.opacity,
          },
          connection: {
            display: connection.display,
            position: connection.position,
            width: connection.width,
          },
        };
    """)
    values = browser.wait.until(
        lambda _: (lambda current: current if current['cardMeters'] == 3 else False)(snapshot()))
    assert values['eyebrow'] == 'OPS / DASHBOARD / 07', values
    assert values['eyebrowText'] == values['eyebrow'], values
    assert abs(values['headerBottom'] - values['sidebarHeadBottom']) <= 1, values
    assert values['alertVisible'] is True, values
    assert 'ALL SYSTEMS NOMINAL' in values['alertText'], values
    assert values['badge'].replace(' ', '') == '07OPS', values
    assert values['status'].startswith('UPLINK NOMINAL'), values
    assert values['chips'] == 0, values
    assert 'TACTICAL TERMINAL' in values['footerLabel'], values
    assert values['footerVisible'] is True, values
    assert values['dashboardExtra'] is True, values
    assert values['cardMeters'] == 3, values
    assert values['themeChips'] == 3, values
    assert values['commandPanel'] is True, values
    assert values['dashboardPanel'] == 'rgb(11, 16, 32)', values
    assert values['scanline']['position'] == 'fixed', values
    assert values['scanline']['pointerEvents'] == 'none', values
    assert 'repeating-linear-gradient' in values['scanline']['image'], values
    assert values['connection']['display'] != 'none', values
    assert values['connection']['position'] == 'absolute', values
    assert values['connection']['width'] == '1px', values

    browser.click('[data-page="logs"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'logs')
    assert driver.execute_script(
        "return !document.querySelector('.tt-alert-strip').hidden") is True
    assert driver.execute_script(
        "return document.querySelector('.tt-page-footer').hidden") is True
    assert driver.execute_script(
        "return document.getElementById('page-title').dataset.ttEyebrow") == 'OPS / EVENT LOG / 03'

    driver.execute_script("OlivOSThemes.apply('classic')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'classic'"))
    browser.wait.until(lambda _: driver.execute_script("""
        return !document.querySelector(
          '.tt-top-hud, .tt-alert-strip, .tt-atmosphere, .tt-sidebar-status, .tt-page-footer, '
            + '.tt-dashboard-extra, .tt-card-meter') &&
          !document.getElementById('page-title').dataset.ttEyebrow;
    """))


@pytest.mark.browser
def test_theme_behavior_lifecycle_uses_theme_owned_layout(browser):
    driver = browser.driver
    driver.execute_script("""
        localStorage.removeItem('olivos.webui.theme');
        localStorage.removeItem('olivos.webui.theme.id');
    """)
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    driver.execute_script("OlivOSI18N.setLanguage('zh-CN')")
    definition = {
        'id': 'probe-behavior',
        'order': 999,
        'apiVersion': 1,
        'scheme': 'both',
        'name': {'zh-CN': '行为探针', 'en-US': 'Behavior Probe'},
        'description': {'zh-CN': '验证主题行为生命周期', 'en-US': 'Behavior lifecycle probe'},
        'tokens': {'shared': {'--probe-color': 'rgb(1, 2, 3)'}},
    }
    driver.execute_script("""
        window.OlivOSThemeBehaviors['probe-behavior'] = {
          mount(context) {
            const atmosphere = document.createElement('div');
            atmosphere.className = 'probe-atmosphere';
            atmosphere.textContent = 'PROBE';
            const intro = document.createElement('div');
            intro.className = 'probe-intro';
            const title = document.createElement('h2');
            title.className = 'probe-intro-title';
            const description = document.createElement('p');
            description.className = 'probe-intro-description';
            intro.append(title, description);
            const pages = {
              dashboard: ['仪表盘导语', 'Dashboard intro'],
              accounts: ['账号导语', 'Accounts intro'],
            };
            this.render = (page, language) => {
              const copy = pages[page];
              intro.hidden = !copy;
              title.textContent = copy ? copy[language === 'en-US' ? 1 : 0] : '';
              description.textContent = copy ? 'description' : '';
            };
            window.__probeBehaviorNodes = {atmosphere, intro, title, description};
            context.body.prepend(atmosphere);
            context.pageRoot.prepend(intro);
            this.render(context.page, context.language);
          },
          update(context) {
            this.render(context.page, context.language);
          },
          unmount() {
            const nodes = window.__probeBehaviorNodes;
            if (!nodes) return;
            nodes.atmosphere.remove();
            nodes.intro.remove();
            window.__probeBehaviorNodes = null;
          },
        };
    """)
    assert driver.execute_script(
        'return OlivOSThemes.register(arguments[0])', definition) is True
    try:
        driver.execute_script("OlivOSThemes.apply('probe-behavior')")
        browser.wait.until(lambda _: driver.execute_script(
            "return document.documentElement.dataset.themeId === 'probe-behavior'"))
        browser.click('[data-page="dashboard"]')
        browser.wait.until(lambda _: driver.execute_script('return state.page') == 'dashboard')
        layout = driver.execute_script("""
            const nodes = window.__probeBehaviorNodes;
            return {
              atmosphere: nodes.atmosphere.textContent.trim(),
              hidden: nodes.intro.hidden,
              title: nodes.title.textContent,
              connected: nodes.intro.isConnected,
              token: getComputedStyle(document.documentElement)
                .getPropertyValue('--probe-color').trim(),
            };
        """)
        assert layout == {
            'atmosphere': 'PROBE', 'hidden': False,
            'title': '仪表盘导语', 'connected': True,
            'token': 'rgb(1, 2, 3)',
        }, layout

        browser.click('[data-page="accounts"]')
        browser.wait.until(lambda _: driver.execute_script('return state.page') == 'accounts')
        browser.wait.until(lambda _: driver.execute_script(
            "return window.__probeBehaviorNodes.title.textContent") == '账号导语')

        driver.execute_script("OlivOSThemes.setMode('dark'); OlivOSI18N.setLanguage('en-US')")
        browser.wait.until(lambda _: driver.execute_script(
            "return window.__probeBehaviorNodes.title.textContent") == 'Accounts intro')
        assert driver.execute_script("""
            return {
              mode: document.documentElement.dataset.theme,
              title: window.__probeBehaviorNodes.title.textContent,
              intro: window.__probeBehaviorNodes.intro.isConnected,
            };
        """) == {'mode': 'dark', 'title': 'Accounts intro', 'intro': True}
        driver.execute_script("OlivOSI18N.setLanguage('zh-CN')")

        driver.execute_script("OlivOSThemes.apply('classic')")
        browser.wait.until(lambda _: driver.execute_script(
            "return document.documentElement.dataset.themeId === 'classic'"))
        assert driver.execute_script("""
            return {
              atmosphere: Boolean(document.querySelector('.probe-atmosphere')),
              intro: Boolean(document.querySelector('.probe-intro')),
            };
        """) == {'atmosphere': False, 'intro': False}
    finally:
        driver.execute_script("""
            OlivOSI18N.setLanguage('zh-CN');
            OlivOSThemes.apply('classic');
            OlivOSThemes.unregister('probe-behavior');
            delete window.OlivOSThemeBehaviors['probe-behavior'];
            window.__probeBehaviorNodes = null;
            localStorage.removeItem('olivos.webui.theme');
            localStorage.removeItem('olivos.webui.theme.id');
        """)
    assert driver.execute_script("return OlivOSThemes.get('probe-behavior')") is None


@pytest.mark.browser
@pytest.mark.parametrize('legacy', ['paper', 'midnight', 'terminal', 'refined', 'grouped'])
def test_theme_legacy_ids_fall_back_to_classic(browser, legacy):
    driver = browser.driver
    driver.execute_script("""
        localStorage.setItem('olivos.webui.theme', 'light');
        localStorage.setItem('olivos.webui.theme.id', arguments[0]);
    """, legacy)
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    assert driver.execute_script("""
        return [
          document.documentElement.dataset.themeId,
          document.documentElement.dataset.theme,
          document.querySelector('#sidebar [data-theme-toggle]').disabled,
        ];
    """) == ['classic', 'light', False]


@pytest.mark.browser
def test_theme_previews_follow_current_scheme(browser):
    driver = browser.driver
    driver.execute_script("""
        localStorage.removeItem('olivos.webui.theme');
        localStorage.setItem('olivos.webui.theme.id', 'classic');
    """)
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.click('[data-page="themes"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'themes')
    driver.execute_script("OlivOSThemes.setMode('light')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.theme === 'light'"))

    def previews():
        return driver.execute_script("""
            return [...document.querySelectorAll('#theme-list .theme-card')].map((card) => ({
              id: card.dataset.themeId,
              scheme: card.querySelector('.theme-preview').dataset.previewScheme,
              background: getComputedStyle(card.querySelector('.theme-preview')).backgroundColor,
            }));
        """)

    light = {item['id']: item for item in previews()}
    assert light['classic']['scheme'] == 'light', light
    assert light['fluent']['scheme'] == 'light', light
    assert light['console']['scheme'] == 'dark', light
    assert light['olivos-avant-garde']['scheme'] == 'light', light
    assert light['dense-ai']['scheme'] == 'dark', light
    assert light['classic']['background'] == 'rgb(245, 246, 248)', light
    assert light['fluent']['background'] == 'rgb(249, 249, 249)', light
    assert light['console']['background'] == 'rgb(13, 15, 17)', light
    assert light['olivos-avant-garde']['background'] == 'rgb(0, 160, 234)', light
    assert light['dense-ai']['background'] == 'rgb(5, 6, 15)', light
    assert light['dense-ai-plus']['scheme'] == 'light', light
    assert light['dense-ai-plus']['background'] == 'rgb(238, 244, 255)', light
    assert light['golden-strawberry']['scheme'] == 'light', light
    assert light['golden-strawberry']['background'] == 'rgb(250, 250, 250)', light
    assert light['delicious-fruit']['scheme'] == 'light', light
    assert light['delicious-fruit']['background'] == 'rgb(240, 240, 240)', light
    assert light['lanota']['scheme'] == 'light', light
    assert light['lanota']['background'] == 'rgb(228, 210, 176)', light
    assert light['arcaea']['scheme'] == 'light', light
    assert light['arcaea']['background'] == 'rgb(231, 235, 248)', light

    driver.execute_script("OlivOSThemes.setMode('dark')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.theme === 'dark'"))
    dark = {item['id']: item for item in previews()}
    assert dark['classic']['scheme'] == 'dark', dark
    assert dark['fluent']['scheme'] == 'dark', dark
    assert dark['console']['scheme'] == 'dark', dark
    assert dark['olivos-avant-garde']['scheme'] == 'light', dark
    assert dark['dense-ai']['scheme'] == 'dark', dark
    assert dark['classic']['background'] == 'rgb(25, 27, 31)', dark
    assert dark['fluent']['background'] == 'rgb(39, 39, 39)', dark
    assert dark['console']['background'] == light['console']['background'], dark
    assert dark['olivos-avant-garde']['background'] == light['olivos-avant-garde']['background'], dark
    assert dark['dense-ai']['background'] == light['dense-ai']['background'], dark
    assert dark['dense-ai-plus']['scheme'] == 'dark', dark
    assert dark['dense-ai-plus']['background'] == 'rgb(12, 22, 43)', dark
    assert dark['golden-strawberry']['scheme'] == 'dark', dark
    assert dark['golden-strawberry']['background'] == 'rgb(10, 10, 10)', dark
    assert dark['delicious-fruit']['scheme'] == 'dark', dark
    assert dark['delicious-fruit']['background'] == 'rgb(41, 41, 41)', dark
    assert dark['lanota']['scheme'] == 'dark', dark
    assert dark['lanota']['background'] == 'rgb(21, 19, 28)', dark
    assert dark['arcaea']['scheme'] == 'dark', dark
    assert dark['arcaea']['background'] == 'rgb(17, 13, 31)', dark


@pytest.mark.browser
def test_theme_previews_show_component_details(browser):
    driver = browser.driver
    driver.execute_script("""
        localStorage.removeItem('olivos.webui.theme');
        localStorage.removeItem('olivos.webui.theme.id');
    """)
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.click('[data-page="themes"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'themes')
    previews = driver.execute_script("""
        return [...document.querySelectorAll('#theme-list .theme-card')].map((card) => {
          const preview = card.querySelector('.theme-preview');
          const style = getComputedStyle(preview);
          return {
            id: card.dataset.themeId,
            navs: preview.querySelectorAll('.theme-preview-nav').length,
            lines: preview.querySelectorAll('.theme-preview-line').length,
            hasInput: Boolean(preview.querySelector('.theme-preview-input')),
            hasButton: Boolean(preview.querySelector('.theme-preview-button')),
            hasBadge: Boolean(preview.querySelector('.theme-preview-badge')),
            hasLog: Boolean(preview.querySelector('.theme-preview-log')),
            height: preview.getBoundingClientRect().height,
            radius: style.borderRadius,
            overflow: preview.scrollWidth <= preview.clientWidth + 1,
          };
        });
    """)
    radii = {
        'classic': '8px',
        'olivos-avant-garde': '0px',
        'fluent': '8px',
        'olivos-tech': '0px',
        'olivos-neo-brutalism': '0px',
        'dashboard': '10px',
        'console': '0px',
        'dense-ai': '16px',
        'dense-ai-plus': '18px',
        'tactical-terminal': '2px',
        'prts': '0px',
        'metro': '0px',
        'golden-strawberry': '8px',
        'delicious-fruit': '3px',
        'lanota': '3px',
        'arcaea': '0px',
    }
    assert [preview['id'] for preview in previews] == list(radii), previews
    for preview in previews:
        assert preview['navs'] == 3, preview
        assert preview['lines'] >= 2, preview
        assert preview['hasInput'] and preview['hasButton'], preview
        assert preview['hasBadge'] and preview['hasLog'], preview
        assert preview['height'] >= 100, preview
        assert preview['radius'] == radii[preview['id']], preview
        assert preview['overflow'] is True, preview


@pytest.mark.browser
def test_theme_tokens_drive_shapes_and_fonts(browser):
    driver = browser.driver
    driver.execute_script("""
        localStorage.removeItem('olivos.webui.theme');
        localStorage.removeItem('olivos.webui.theme.id');
    """)
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.click('[data-page="themes"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'themes')
    expectations = {
        'classic': ('5px', '8px', 'Segoe UI'),
        'fluent': ('5px', '8px', 'Segoe UI'),
        'console': ('0px', '0px', 'Cascadia Mono'),
        'dashboard': ('8px', '10px', 'Segoe UI'),
        'olivos-tech': ('0px', '0px', 'Segoe UI'),
        'olivos-neo-brutalism': ('0px', '0px', 'Segoe UI'),
        'olivos-avant-garde': ('0px', '0px', 'Segoe UI'),
        'dense-ai': ('10px', '16px', 'Segoe UI'),
        'dense-ai-plus': ('999px', '24px', 'Segoe UI'),
        'tactical-terminal': ('0px', '2px', 'Bahnschrift'),
        'prts': ('0px', '0px', 'Bahnschrift'),
        'metro': ('0px', '0px', 'Segoe UI'),
        'golden-strawberry': ('7px', '8px', 'Renogare'),
        'delicious-fruit': ('4px', '3px', 'Georgia'),
        'lanota': ('3px', '3px', 'Palatino Linotype'),
        'arcaea': ('0px', '0px', 'Titillium Web'),
    }
    for theme_id, (segmented, surface, font_marker) in expectations.items():
        browser.click(f'#theme-list .theme-card[data-theme-id="{theme_id}"]')
        browser.wait.until(lambda _, target=theme_id: driver.execute_script(
            "return document.documentElement.dataset.themeId === arguments[0]", target))
        values = driver.execute_script("""
            const mode = getComputedStyle(document.getElementById('theme-mode-switch'));
            const card = getComputedStyle(document.querySelector('#theme-list .theme-card'));
            const title = getComputedStyle(document.getElementById('page-title'));
            return {mode: mode.borderRadius, card: card.borderRadius, title: title.fontFamily};
        """)
        assert values['mode'] == segmented, (theme_id, values)
        assert values['card'] == surface, (theme_id, values)
        assert font_marker in values['title'], (theme_id, values)


@pytest.mark.browser
def test_tech_theme_supports_light_and_dark(browser):
    driver = browser.driver
    driver.execute_script("""
        localStorage.removeItem('olivos.webui.theme');
        localStorage.removeItem('olivos.webui.theme.id');
    """)
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.click('[data-page="themes"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'themes')
    browser.click('#theme-list .theme-card[data-theme-id="olivos-tech"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'olivos-tech'"))

    card = driver.execute_script("""
        const card = document.querySelector('#theme-list .theme-card[data-theme-id="olivos-tech"]');
        return {
          name: card.querySelector('.theme-card-name').textContent,
          description: card.querySelector('.theme-card-desc').textContent,
          darkOnly: card.dataset.darkOnly,
          disabledModes: document.querySelectorAll('#theme-mode-switch button:disabled').length,
          toggleDisabled: document.querySelector('#sidebar [data-theme-toggle]').disabled,
        };
    """)
    assert card == {
        'name': '青果科技',
        'description': '只需将技术方法应用',
        'darkOnly': 'false',
        'disabledModes': 0,
        'toggleDisabled': False,
    }, card

    driver.execute_script("OlivOSThemes.setMode('light')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.theme === 'light'"))
    light = driver.execute_script("""
        const root = getComputedStyle(document.documentElement);
        return {
          bg: root.getPropertyValue('--bg').trim(),
          text: root.getPropertyValue('--text').trim(),
          sidebar: root.getPropertyValue('--sidebar-bg').trim(),
          primary: root.getPropertyValue('--primary-bg').trim(),
        };
    """)
    assert light == {
        'bg': '#0079b8', 'text': '#ffffff', 'sidebar': '#003b55', 'primary': '#ffffff',
    }, light

    driver.execute_script("OlivOSThemes.setMode('dark')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.theme === 'dark'"))
    dark = driver.execute_script("""
        const root = getComputedStyle(document.documentElement);
        return {
          bg: root.getPropertyValue('--bg').trim(),
          text: root.getPropertyValue('--text').trim(),
          sidebar: root.getPropertyValue('--sidebar-bg').trim(),
          primary: root.getPropertyValue('--primary-bg').trim(),
        };
    """)
    assert dark == {
        'bg': '#001722', 'text': '#f4fcff', 'sidebar': '#00131d', 'primary': '#27bbff',
    }, dark

    driver.execute_script("document.querySelector('#sidebar [data-language-toggle]').click()")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.lang === 'en-US'"))
    browser.wait.until(lambda _: driver.execute_script("""
        return document.querySelector(
          '#theme-list .theme-card[data-theme-id="olivos-tech"] .theme-card-name'
        ).textContent === 'OlivOS Tech';
    """))
    assert driver.execute_script("""
        return document.querySelector(
          '#theme-list .theme-card[data-theme-id="olivos-tech"] .theme-card-desc'
        ).textContent;
    """) == 'Just apply the technical method'


@pytest.mark.browser
def test_dashboard_theme_hides_active_dot_in_collapsed_sidebar(browser):
    driver = browser.driver
    set_viewport(browser, 1280, 800)
    driver.execute_script("OlivOSThemes.apply('dashboard')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'dashboard'"))
    browser.click('[data-page="themes"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'themes')

    def active_dot():
        return driver.execute_script("""
            const active = document.querySelector('#navigation button.active');
            const dot = getComputedStyle(active, '::after');
            return { display: dot.display, width: dot.width, content: dot.content };
        """)

    assert active_dot()['display'] != 'none', active_dot()
    driver.execute_script('setSidebarCollapsed(true, false)')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('shell').dataset.sidebarCollapsed === 'true'"))
    assert active_dot()['display'] == 'none', active_dot()

    driver.execute_script('setSidebarCollapsed(false, false)')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('shell').dataset.sidebarCollapsed === 'false'"))
    expanded = active_dot()
    assert expanded['display'] != 'none', expanded
    assert expanded['width'] == '6px', expanded


@pytest.mark.browser
def test_tech_theme_cards_keep_complete_selection_outline(browser):
    driver = browser.driver
    driver.execute_script("OlivOSThemes.apply('olivos-tech')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'olivos-tech'"))
    browser.click('[data-page="themes"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'themes')
    values = driver.execute_script("""
        const cards = [...document.querySelectorAll('#theme-list .theme-card')];
        const selected = document.querySelector(
          '#theme-list .theme-card[data-theme-id="olivos-tech"]');
        const style = getComputedStyle(selected);
        return {
          clips: cards.map((card) => getComputedStyle(card).clipPath),
          themeCount: OlivOSThemes.list().length,
          selectedBorder: style.borderTopWidth,
          selectedShadow: style.boxShadow,
          selectedChecked: selected.getAttribute('aria-checked'),
        };
    """)
    assert len(values['clips']) == values['themeCount'], values
    assert set(values['clips']) == {'none'}, values
    assert values['selectedBorder'] == '1px', values
    assert values['selectedShadow'] != 'none' and 'inset' in values['selectedShadow'], values
    assert values['selectedChecked'] == 'true', values


@pytest.mark.browser
def test_neo_brutalism_theme_is_light_only(browser):
    driver = browser.driver
    set_viewport(browser, 1280, 900)
    driver.execute_script("""
        localStorage.removeItem('olivos.webui.theme');
        localStorage.removeItem('olivos.webui.theme.id');
    """)
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.click('[data-page="themes"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'themes')
    driver.execute_script("OlivOSThemes.setMode('dark')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.theme === 'dark'"))

    browser.click('#theme-list .theme-card[data-theme-id="olivos-neo-brutalism"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'olivos-neo-brutalism'"))
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('theme-current').textContent.includes('青果新粗野派')"))
    values = driver.execute_script("""
        const card = document.querySelector(
          '#theme-list .theme-card[data-theme-id="olivos-neo-brutalism"]');
        const name = card.querySelector('.theme-card-name');
        const current = OlivOSThemes.current();
        return {
          scheme: document.documentElement.dataset.theme,
          mode: current.mode,
          lightOnly: current.lightOnly,
          darkOnly: current.darkOnly,
          darkAttr: card.dataset.darkOnly,
          lightAttr: card.dataset.lightOnly,
          hasBadge: Boolean(card.querySelector('.theme-card-badge')),
          name: name.textContent,
          currentText: document.getElementById('theme-current').textContent,
          disabledModes: document.querySelectorAll('#theme-mode-switch button:disabled').length,
          toggleDisabled: document.querySelector('#sidebar [data-theme-toggle]').disabled,
          previewScheme: card.querySelector('.theme-preview').dataset.previewScheme,
          noCardOverflow: card.scrollWidth <= card.clientWidth + 1,
        };
    """)
    assert values['scheme'] == 'light', values
    assert values['mode'] == 'dark', values
    assert values['lightOnly'] is True and values['darkOnly'] is False, values
    assert values['darkAttr'] == 'false' and values['lightAttr'] == 'true', values
    assert values['hasBadge'] is False, values
    assert values['name'] == '青果新粗野派', values
    assert values['currentText'] == '当前主题：青果新粗野派', values
    assert values['disabledModes'] == 3 and values['toggleDisabled'] is True, values
    assert values['previewScheme'] == 'light', values
    assert values['noCardOverflow'] is True, values

    browser.click('#theme-list .theme-card[data-theme-id="classic"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'classic'"))
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.theme === 'dark'"))
    assert driver.execute_script(
        "return document.querySelector('#sidebar [data-theme-toggle]').disabled") is False


@pytest.mark.browser
def test_avant_garde_theme_uses_white_cards_and_offset_glow(browser):
    driver = browser.driver
    driver.execute_script("""
        localStorage.removeItem('olivos.webui.theme');
        localStorage.removeItem('olivos.webui.theme.id');
    """)
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.click('[data-page="themes"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'themes')
    driver.execute_script("""
        const button = document.createElement('button');
        button.id = 'avant-primary-probe';
        button.className = 'primary';
        button.type = 'button';
        button.textContent = '加入';
        button.style.position = 'fixed';
        button.style.left = '24px';
        button.style.top = '180px';
        button.style.zIndex = '4000';
        document.body.append(button);
        const panel = document.createElement('section');
        panel.id = 'avant-panel-probe';
        panel.className = 'panel';
        panel.style.position = 'fixed';
        panel.style.left = '140px';
        panel.style.top = '180px';
        panel.style.width = '120px';
        panel.style.height = '60px';
        panel.style.zIndex = '4000';
        document.body.append(panel);
        const panelButton = document.createElement('button');
        panelButton.id = 'avant-panel-button';
        panelButton.className = 'primary';
        panelButton.type = 'button';
        panelButton.textContent = '加入';
        panel.append(panelButton);
    """)
    browser.click('#theme-list .theme-card[data-theme-id="olivos-avant-garde"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'olivos-avant-garde'"))
    browser.wait.until(lambda _: driver.execute_script("""
        const active = getComputedStyle(document.querySelector('#navigation button.active'));
        return active.backgroundColor === 'rgb(0, 160, 234)' &&
          active.color === 'rgb(255, 255, 255)';
    """))
    values = driver.execute_script("""
        const card = document.querySelector(
          '#theme-list .theme-card[data-theme-id="olivos-avant-garde"]');
        const panelStyle = getComputedStyle(document.getElementById('avant-panel-probe'));
        const nameStyle = getComputedStyle(card.querySelector('.theme-card-name'));
        const active = getComputedStyle(document.querySelector('#navigation button.active'));
        const logo = getComputedStyle(document.querySelector('#sidebar .brand-logo'));
        const title = getComputedStyle(document.getElementById('page-title'));
        const primary = getComputedStyle(document.getElementById('avant-primary-probe'));
        const panelPrimary = getComputedStyle(document.getElementById('avant-panel-button'));
        const current = OlivOSThemes.current();
        return {
          scheme: document.documentElement.dataset.theme,
          lightOnly: current.lightOnly,
          darkOnly: current.darkOnly,
          badge: (card.querySelector('.theme-card-badge')?.textContent) || '',
          name: card.querySelector('.theme-card-name').textContent,
          previewScheme: card.querySelector('.theme-preview').dataset.previewScheme,
          bodyBg: getComputedStyle(document.body).backgroundColor,
          selectionBg: getComputedStyle(document.documentElement)
            .getPropertyValue('--selection-bg').trim(),
          selectionText: getComputedStyle(document.documentElement)
            .getPropertyValue('--selection-text').trim(),
          titleColor: title.color,
          panelBg: panelStyle.backgroundColor,
          panelColor: panelStyle.color,
          panelBorder: panelStyle.borderTopColor,
          panelShadow: panelStyle.boxShadow,
          nameColor: nameStyle.color,
          navBg: active.backgroundColor,
          navColor: active.color,
          navShadow: active.boxShadow,
          logoBorderWidth: logo.borderTopWidth,
          logoBorderColor: logo.borderTopColor,
          logoShadow: logo.boxShadow,
          primaryBg: primary.backgroundColor,
          primaryColor: primary.color,
          primaryShadow: primary.boxShadow,
          panelPrimaryBg: panelPrimary.backgroundColor,
          panelPrimaryColor: panelPrimary.color,
          panelPrimaryContrast: (() => {
            const luminance = (rgb) => rgb.match(/\\d+/g).slice(0, 3).map((value) => {
              const channel = Number(value) / 255;
              return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
            }).reduce((sum, channel, i) => sum + channel * [0.2126, 0.7152, 0.0722][i], 0);
            const fg = luminance(panelPrimary.color);
            const bg = luminance(panelPrimary.backgroundColor);
            return (Math.max(fg, bg) + 0.05) / (Math.min(fg, bg) + 0.05);
          })(),
        };
    """)
    assert values['scheme'] == 'light', values
    assert values['lightOnly'] is True and values['darkOnly'] is False, values
    assert values['badge'] == '', values
    assert values['name'] == '青果先锋', values
    assert values['previewScheme'] == 'light', values
    assert values['bodyBg'] == 'rgb(0, 160, 234)', values
    assert values['selectionBg'] == '#00a0ea', values
    assert values['selectionText'] == '#ffffff', values
    assert values['titleColor'] == 'rgb(255, 255, 255)', values
    assert values['panelBg'] == 'rgb(255, 255, 255)', values
    assert values['panelColor'] == 'rgb(0, 108, 152)', values
    assert values['panelBorder'] == 'rgba(0, 0, 0, 0)', values
    assert '8px 8px 22px' in values['panelShadow'], values
    assert 'rgba(255, 255, 255' in values['panelShadow'], values
    assert values['nameColor'] == 'rgb(0, 108, 152)', values
    assert values['navBg'] == 'rgb(0, 160, 234)', values
    assert values['navColor'] == 'rgb(255, 255, 255)', values
    assert values['navShadow'] == 'none', values
    assert values['logoBorderWidth'] == '1px', values
    assert values['logoBorderColor'] == 'rgb(255, 255, 255)', values
    assert 'rgba(0, 160, 234' in values['logoShadow'], values
    assert values['primaryBg'] == 'rgb(255, 255, 255)', values
    assert values['primaryColor'] == 'rgb(0, 108, 152)', values
    assert '4px 4px 12px' in values['primaryShadow'], values
    assert 'rgba(255, 255, 255' in values['primaryShadow'], values
    assert values['panelPrimaryBg'] == 'rgb(0, 160, 234)', values
    # 品牌蓝底白字是青果先锋的既定配对；对比度约 2.91，主题个性化优先于 WCAG AA。
    assert values['panelPrimaryColor'] == 'rgb(255, 255, 255)', values
    assert values['panelPrimaryContrast'] >= 2.9, values
    driver.execute_script("""
        document.getElementById('avant-primary-probe')?.remove();
        document.getElementById('avant-panel-probe')?.remove();
    """)


@pytest.mark.browser
def test_avant_garde_performance_meter_fill_contrasts_with_brand_cards(browser):
    driver = browser.driver
    browser.host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', snapshot=statistics_snapshot,
        process_tree_snapshot=process_tree_snapshot,
        process_detail_snapshot=process_detail_snapshot)
    driver.execute_script("OlivOSThemes.apply('olivos-avant-garde')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'olivos-avant-garde'"))
    browser.open_sidebar()
    browser.click('[data-page="performance"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return state.page === 'performance' && !document.getElementById('performance-content').hidden"))
    values = driver.execute_script("""
        const selectors = [
          '#performance-cpu-cores .performance-core-item',
          '#performance-disk-volumes .performance-volume-item',
        ];
        return selectors.map((selector) => {
          const item = document.querySelector(selector);
          const meter = item.querySelector('.performance-meter');
          const fill = item.querySelector('.performance-meter-fill');
          return {
            item: getComputedStyle(item).backgroundColor,
            meter: getComputedStyle(meter).backgroundColor,
            fill: getComputedStyle(fill).backgroundColor,
          };
        });
    """)
    for value in values:
        assert value['item'] == 'rgb(0, 160, 234)', values
        assert value['meter'] == 'rgba(0, 59, 85, 0.28)', values
        assert value['fill'] == 'rgb(255, 255, 255)', values


@pytest.mark.browser
def test_avant_garde_segmented_and_toolbar_buttons_keep_contrast(browser):
    from selenium.webdriver.common.action_chains import ActionChains

    driver = browser.driver
    driver.execute_script("OlivOSThemes.apply('olivos-avant-garde')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'olivos-avant-garde'"))
    browser.click('[data-page="logs"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'logs')
    browser.wait.until(lambda _: driver.execute_script("""
        const selected = getComputedStyle(
          document.querySelector('#log-level-filter [data-log-level="2"]'));
        return selected.backgroundColor === 'rgb(255, 255, 255)' &&
          selected.color === 'rgb(0, 108, 152)';
    """))
    segmented = driver.execute_script("""
        const group = getComputedStyle(document.getElementById('log-level-filter'));
        const selected = getComputedStyle(
          document.querySelector('#log-level-filter [data-log-level="2"]'));
        const unselected = getComputedStyle(
          document.querySelector('#log-level-filter [data-log-level="-1"]'));
        const partial = getComputedStyle(
          document.querySelector('#log-level-filter [data-log-level="all"]'));
        return {
          groupBg: group.backgroundColor,
          groupBorder: group.borderTopColor,
          selectedBg: selected.backgroundColor,
          selectedColor: selected.color,
          unselectedBg: unselected.backgroundColor,
          unselectedColor: unselected.color,
          partialBg: partial.backgroundColor,
          partialColor: partial.color,
          partialShadow: partial.boxShadow,
        };
    """)
    assert segmented['groupBg'] == 'rgb(0, 160, 234)', segmented
    assert segmented['groupBorder'] == 'rgb(255, 255, 255)', segmented
    assert segmented['selectedBg'] == 'rgb(255, 255, 255)', segmented
    assert segmented['selectedColor'] == 'rgb(0, 108, 152)', segmented
    assert segmented['unselectedBg'] == 'rgb(0, 160, 234)', segmented
    assert segmented['unselectedColor'] == 'rgb(255, 255, 255)', segmented
    assert segmented['partialBg'] == 'rgb(0, 160, 234)', segmented
    assert segmented['partialColor'] == 'rgb(255, 255, 255)', segmented
    assert 'inset' in segmented['partialShadow'] and 'rgb(255, 255, 255)' in segmented['partialShadow'], segmented

    browser.click('[data-page="accounts"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'accounts')
    buttons = driver.execute_script("""
        const refresh = getComputedStyle(document.getElementById('refresh-accounts'));
        const primary = getComputedStyle(document.getElementById('save-accounts'));
        const category = getComputedStyle(document.getElementById('account-category'));
        const chevron = getComputedStyle(
          document.querySelector('.account-filters .select-chevron'));
        const empty = document.querySelector('#account-rows .account-empty');
        return {
          refreshShadow: refresh.boxShadow,
          primaryBg: primary.backgroundColor,
          primaryColor: primary.color,
          primaryShadow: primary.boxShadow,
          categoryShadow: category.boxShadow,
          chevronColor: chevron.color,
          emptyColor: empty ? getComputedStyle(empty).color : '',
        };
    """)
    assert buttons['refreshShadow'] == buttons['primaryShadow'], buttons
    assert '4px 4px 12px' in buttons['refreshShadow'], buttons
    assert buttons['categoryShadow'] == buttons['refreshShadow'], buttons
    assert buttons['chevronColor'] == 'rgb(0, 108, 152)', buttons
    assert buttons['emptyColor'] == 'rgb(0, 108, 152)', buttons
    assert buttons['primaryBg'] == 'rgb(255, 255, 255)', buttons
    assert buttons['primaryColor'] == 'rgb(0, 108, 152)', buttons
    assert 'rgba(255, 255, 255' in buttons['primaryShadow'], buttons

    refresh = driver.find_element('id', 'refresh-accounts')
    ActionChains(driver).move_to_element(refresh).perform()
    browser.wait.until(lambda _: driver.execute_script("""
        const style = getComputedStyle(document.getElementById('refresh-accounts'));
        return style.boxShadow.includes('5px 5px 14px') &&
          style.boxShadow.includes('rgba(255, 255, 255');
    """))
    ActionChains(driver).click_and_hold(refresh).perform()
    browser.wait.until(lambda _: driver.execute_script("""
        const style = getComputedStyle(document.getElementById('refresh-accounts'));
        return style.boxShadow.includes('2px 2px 8px') &&
          style.transform !== 'none';
    """))
    ActionChains(driver).release().perform()

    browser.find('#account-category').click()
    browser.wait.until(lambda _: browser.find('.select-menu').is_displayed())
    selected_option = driver.execute_script("""
        const option = document.querySelector('.select-menu-option[aria-selected="true"]');
        const style = getComputedStyle(option);
        const check = getComputedStyle(option, '::after');
        return {
          display: check.display,
          bg: style.backgroundColor,
          color: style.color,
        };
    """)
    assert selected_option['display'] == 'none', selected_option
    assert selected_option['bg'] == 'rgb(0, 160, 234)', selected_option
    assert selected_option['color'] == 'rgb(255, 255, 255)', selected_option
    driver.find_element(
        'css selector', '.select-menu-option[aria-selected="true"]').click()

    browser.click('[data-page="plugins"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'plugins')
    plugin_color = driver.execute_script("""
        const cell = document.querySelector('#plugin-rows .plugin-card-name');
        return cell ? getComputedStyle(cell).color : '';
    """)
    assert plugin_color == 'rgb(0, 108, 152)', plugin_color


@pytest.mark.browser
def test_dense_ai_theme_uses_spatial_glass_and_gradients(browser):
    driver = browser.driver
    browser.click('[data-page="themes"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'themes')
    driver.execute_script("OlivOSThemes.apply('dense-ai')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'dense-ai'"))
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.theme === 'dark'"))
    browser.wait.until(lambda _: driver.execute_script("""
        const active = getComputedStyle(document.querySelector('#navigation button.active'));
        return active.color === 'rgb(255, 255, 255)' &&
          active.backgroundImage.includes('linear-gradient');
    """))
    driver.execute_script("""
        const panel = document.createElement('section');
        panel.id = 'dense-panel-probe';
        panel.className = 'panel';
        panel.style.position = 'fixed';
        panel.style.left = '24px';
        panel.style.top = '180px';
        panel.style.width = '120px';
        panel.style.height = '60px';
        panel.style.zIndex = '4000';
        document.body.append(panel);
        const button = document.createElement('button');
        button.id = 'dense-primary-probe';
        button.className = 'primary';
        button.type = 'button';
        button.textContent = 'Generate';
        button.style.position = 'fixed';
        button.style.left = '160px';
        button.style.top = '180px';
        button.style.zIndex = '4000';
        document.body.append(button);
    """)
    values = driver.execute_script("""
        const root = getComputedStyle(document.documentElement);
        const panel = getComputedStyle(document.getElementById('dense-panel-probe'));
        const primary = getComputedStyle(document.getElementById('dense-primary-probe'));
        const active = getComputedStyle(document.querySelector('#navigation button.active'));
        const indicator = getComputedStyle(
          document.querySelector('#navigation button.active'), '::before');
        const card = document.querySelector('#theme-list .theme-card[data-theme-id="dense-ai"]');
        const cardStyle = getComputedStyle(card);
        const preview = getComputedStyle(card.querySelector('.theme-preview'));
        const current = OlivOSThemes.current();
        return {
          scheme: document.documentElement.dataset.theme,
          darkOnly: current.darkOnly,
          lightOnly: current.lightOnly,
          name: current.name,
          description: current.description,
          badge: (card.querySelector('.theme-card-badge')?.textContent) || '',
          previewScheme: card.querySelector('.theme-preview').dataset.previewScheme,
          previewBg: preview.backgroundColor,
          cardBorder: cardStyle.borderTopColor,
          bodyBg: getComputedStyle(document.body).backgroundColor,
          panelBg: panel.backgroundColor,
          panelColor: panel.color,
          panelBorder: panel.borderTopColor,
          panelFilter: panel.backdropFilter,
          primaryImage: primary.backgroundImage,
          primaryColor: primary.color,
          navImage: active.backgroundImage,
          navColor: active.color,
          indicatorImage: indicator.backgroundImage,
          selectionBg: root.getPropertyValue('--selection-bg').trim(),
          selectionText: root.getPropertyValue('--selection-text').trim(),
        };
    """)
    assert values['scheme'] == 'dark', values
    assert values['darkOnly'] is True and values['lightOnly'] is False, values
    assert values['name'] == '浓郁智能', values
    assert values['description'] == '我去，一眼AI！', values
    assert values['badge'] == '', values
    assert values['previewScheme'] == 'dark', values
    assert values['previewBg'] == 'rgb(5, 6, 15)', values
    assert '139, 92, 246' in values['cardBorder'], values
    assert values['bodyBg'] == 'rgb(5, 6, 15)', values
    assert values['panelBg'] == 'rgba(13, 16, 32, 0.58)', values
    assert values['panelColor'] == 'rgb(245, 247, 255)', values
    assert values['panelBorder'] == 'rgba(255, 255, 255, 0.1)', values
    assert 'blur(22px)' in values['panelFilter'], values
    assert 'linear-gradient' in values['primaryImage'], values
    assert values['primaryColor'] == 'rgb(7, 11, 22)', values
    assert 'linear-gradient' in values['navImage'], values
    assert values['navColor'] == 'rgb(255, 255, 255)', values
    assert 'linear-gradient' in values['indicatorImage'], values
    assert values['selectionBg'] == '#8b5cf6', values
    assert values['selectionText'] == '#ffffff', values
    driver.execute_script("""
        document.getElementById('dense-panel-probe')?.remove();
        document.getElementById('dense-primary-probe')?.remove();
    """)


@pytest.mark.browser
def test_dense_ai_theme_dialog_uses_gaussian_blur(browser):
    driver = browser.driver
    driver.execute_script("OlivOSThemes.apply('dense-ai')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'dense-ai'"))
    browser.click('[data-page="accounts"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'accounts')
    browser.click('#add-account')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('account-dialog').open"))
    values = driver.execute_script("""
        const dialog = document.getElementById('account-dialog');
        const style = getComputedStyle(dialog);
        const backdrop = getComputedStyle(dialog, '::backdrop');
        return {
          blur: backdrop.backdropFilter,
          dialogBlur: style.backdropFilter,
          background: style.backgroundColor,
          color: style.color,
        };
    """)
    assert 'blur(14px)' in values['blur'], values
    assert values['dialogBlur'] in ('none', ''), values
    assert values['background'] == 'rgba(13, 16, 32, 0.78)', values
    assert values['color'] == 'rgb(245, 247, 255)', values
    browser.click('#account-type-level-1')
    browser.wait.until(lambda _: browser.find('.select-menu').is_displayed())
    browser.wait.until(lambda _: driver.execute_script("""
        const menu = document.querySelector('.select-menu');
        const select = document.getElementById('account-type-level-1').getBoundingClientRect();
        const rect = menu.getBoundingClientRect();
        return menu.getAnimations().every((animation) => animation.playState === 'finished') &&
          Math.abs(rect.left - select.left) <= 2;
    """))
    menu = driver.execute_script("""
        const select = document.getElementById('account-type-level-1').getBoundingClientRect();
        const menu = document.querySelector('.select-menu').getBoundingClientRect();
        return {
          left: menu.left - select.left,
          top: menu.top - select.bottom,
          bottom: menu.bottom - innerHeight,
          width: menu.width - select.width,
        };
    """)
    assert abs(menu['left']) <= 2, menu
    assert menu['top'] >= -1, menu
    assert menu['bottom'] <= 1, menu
    assert menu['width'] >= -1, menu
    driver.find_element(
        'css selector', '.select-menu-option[aria-selected="true"]').click()
    driver.execute_script("document.getElementById('account-dialog').close()")


@pytest.mark.browser
@pytest.mark.parametrize('mode', ['light', 'dark'])
def test_dense_ai_plus_explicit_mode_and_theme_persist(browser, mode):
    driver = browser.driver
    opposite = 'dark' if mode == 'light' else 'light'
    driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
        'features': [{'name': 'prefers-color-scheme', 'value': opposite}],
    })
    try:
        browser.click('[data-page="themes"]')
        browser.click('#theme-list .theme-card[data-theme-id="dense-ai-plus"]')
        driver.execute_script('OlivOSThemes.setMode(arguments[0])', opposite)
        button = 2 if mode == 'light' else 3
        browser.click(f'#theme-mode-switch button:nth-child({button})')
        browser.wait.until(lambda _: driver.execute_script(
            'return document.documentElement.dataset.theme') == mode)
        driver.refresh()
        browser.wait.until(lambda _: browser.find('#shell').is_displayed())
        browser.wait.until(lambda _: driver.execute_script('return state.page') == 'themes')
        values = driver.execute_script("""
            const card = document.querySelector('#theme-list .theme-card[data-theme-id="dense-ai-plus"]');
            return {
              id: document.documentElement.dataset.themeId,
              scheme: document.documentElement.dataset.theme,
              mode: OlivOSThemes.current().mode,
              storedId: localStorage.getItem('olivos.webui.theme.id'),
              storedMode: localStorage.getItem('olivos.webui.theme'),
              checked: card.getAttribute('aria-checked'),
              darkOnly: card.dataset.darkOnly,
              lightOnly: card.dataset.lightOnly,
              badge: Boolean(card.querySelector('.theme-card-badge')),
              disabled: document.querySelectorAll('#theme-mode-switch button:disabled, [data-theme-toggle]:disabled')
                .length,
            };
        """)
        assert values == {
            'id': 'dense-ai-plus', 'scheme': mode, 'mode': mode,
            'storedId': 'dense-ai-plus', 'storedMode': mode, 'checked': 'true',
            'darkOnly': 'false', 'lightOnly': 'false', 'badge': False, 'disabled': 0,
        }, values
        assert driver.execute_script(
            "return document.querySelectorAll('.theme-atmosphere, .theme-intro').length") == 2
        assert browser.text('#theme-intro-title') == '为工作空间，注入灵感。'
    finally:
        driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {'features': []})


@pytest.mark.browser
def test_dense_ai_plus_system_mode_tracks_changes_after_refresh(browser):
    driver = browser.driver
    browser.click('[data-page="themes"]')
    browser.click('#theme-list .theme-card[data-theme-id="dense-ai-plus"]')
    driver.execute_script("OlivOSThemes.setMode('dark')")
    browser.click('#theme-mode-switch button:first-child')
    try:
        for scheme in ('light', 'dark', 'light'):
            driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
                'features': [{'name': 'prefers-color-scheme', 'value': scheme}],
            })
            browser.wait.until(lambda _: driver.execute_script(
                'return document.documentElement.dataset.theme') == scheme)
            driver.refresh()
            browser.wait.until(lambda _: browser.find('#shell').is_displayed())
            assert driver.execute_script("""
                return [document.documentElement.dataset.themeId, document.documentElement.dataset.theme,
                  OlivOSThemes.current().mode, localStorage.getItem('olivos.webui.theme')];
            """) == ['dense-ai-plus', scheme, 'system', 'system']
    finally:
        driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {'features': []})


@pytest.mark.browser
def test_dense_ai_plus_intro_follows_language_and_navigation(browser):
    driver = browser.driver
    driver.execute_script("OlivOSThemes.apply('dense-ai-plus')")
    browser.click('[data-page="accounts"]')

    def intro():
        return driver.execute_script("""
            return ['#theme-intro-title', '#theme-intro-description', '.theme-intro-eyebrow [data-i18n]']
              .map((selector) => document.querySelector(selector).textContent);
        """)

    browser.wait.until(lambda _: intro() == [
        '连接你的世界。', '在一个工作空间，管理每一个平台与账号。', '工作空间',
    ])
    assert browser.attribute('.theme-intro-eyebrow [data-i18n]', 'data-i18n') == 'workspace'
    assert browser.text('.theme-intro-eyebrow [aria-hidden="true"]') == '·'
    browser.click('#sidebar [data-language-toggle]')
    browser.wait.until(lambda _: intro() == [
        'Connect your world.', 'Every platform and account, together in one workspace.', 'Workspace',
    ])
    browser.click('[data-page="themes"]')
    browser.wait.until(lambda _: intro() == [
        'A little inspiration for your workspace.',
        'From first light to late night, make this space yours.', 'Workspace',
    ])
    browser.select()
    assert browser.text('h1') == '首页', '插件自己的内容不应被宿主主题翻译或覆盖'
    driver.switch_to.default_content()
    assert driver.execute_script('return state.page') == 'plugin-page'
    assert not browser.find('.theme-intro').is_displayed()
    assert driver.execute_script("return document.querySelector('.theme-intro').hidden") is True
    browser.click('[data-page="accounts"]')
    browser.wait.until(lambda _: browser.find('.theme-intro').is_displayed())
    assert intro() == [
        'Connect your world.', 'Every platform and account, together in one workspace.', 'Workspace',
    ]


@pytest.mark.browser
def test_dense_ai_plus_injects_once_and_removes_nodes_on_theme_exit(browser):
    driver = browser.driver
    driver.execute_script("""
        OlivOSThemes.apply('dense-ai-plus');
        window.decorationNodes = [...document.querySelectorAll('.theme-atmosphere, .theme-intro')];
        for (const mode of ['light', 'dark', 'system']) OlivOSThemes.setMode(mode);
        OlivOSI18N.setLanguage('en-US');
        OlivOSI18N.setLanguage('zh-CN');
    """)
    assert driver.execute_script("""
        return decorationNodes.length === 2 && decorationNodes.every((node) => node.isConnected) &&
          document.querySelectorAll('.theme-atmosphere, .theme-intro').length === 2;
    """)
    driver.execute_script("OlivOSThemes.apply('classic')")
    assert driver.execute_script("""
        return decorationNodes.every((node) => !node.isConnected) &&
          !document.querySelector('.theme-atmosphere, .theme-intro');
    """)
    browser.click('[data-page="notifications"]')
    driver.execute_script("OlivOSThemes.apply('dense-ai-plus')")
    browser.wait.until(lambda _: browser.text('#theme-intro-title') == '重要的事，不错过。')
    assert driver.execute_script("""
        return decorationNodes.every((node) => !node.isConnected) &&
          document.querySelectorAll('.theme-atmosphere, .theme-intro').length === 2;
    """)
    driver.execute_script("""
        localStorage.setItem('olivos.webui.theme.id', 'classic');
        window.dispatchEvent(new StorageEvent('storage', {key: 'olivos.webui.theme.id'}));
    """)
    browser.wait.until(lambda _: driver.execute_script(
        "return !document.querySelector('.theme-atmosphere, .theme-intro')"))


@pytest.mark.browser
@pytest.mark.parametrize('mode', ['light', 'dark'])
def test_dense_ai_plus_decorations_and_tokens_do_not_leak(browser, mode):
    driver = browser.driver
    assert driver.execute_script(
        "return document.querySelectorAll('.theme-atmosphere, .theme-intro').length") == 0
    driver.execute_script('OlivOSThemes.setMode(arguments[0])', mode)
    themes = driver.execute_script("return OlivOSThemes.list().map((theme) => theme.id)")

    def snapshot():
        return driver.execute_script("""
            const root = getComputedStyle(document.documentElement);
            return {
              tokens: ['--bg', '--font-display', '--radius-surface', '--radius-panel', '--radius-segmented',
                '--sidebar-bg', '--primary-bg'].map((key) => root.getPropertyValue(key).trim()),
              decorations: ['.theme-atmosphere', '.theme-intro']
                .map((selector) => document.querySelectorAll(selector).length),
              surfaces: ['body', 'header', '#sidebar', '#status-cards .panel'].map((selector) => {
                const style = getComputedStyle(document.querySelector(selector));
                return [style.backgroundImage, style.backdropFilter, style.borderRadius, style.fontFamily];
              }),
            };
        """)

    for theme_id in themes:
        if theme_id == 'dense-ai-plus':
            continue
        driver.execute_script('OlivOSThemes.apply(arguments[0])', theme_id)
        baseline = snapshot()
        assert baseline['decorations'] == [0, 0], (theme_id, baseline)
        driver.execute_script("OlivOSThemes.apply('dense-ai-plus')")
        browser.wait.until(lambda _: browser.find('.theme-atmosphere').is_displayed())
        assert browser.find('.theme-intro').is_displayed()
        driver.execute_script('OlivOSThemes.apply(arguments[0])', theme_id)
        browser.wait.until(lambda _: snapshot() == baseline, f'{theme_id} 切回后仍残留新主题样式')


@pytest.mark.browser
@pytest.mark.parametrize('mode', ['light', 'dark'])
def test_dense_ai_plus_glass_and_watermark_do_not_block_controls(browser, mode):
    driver = browser.driver
    driver.execute_script("OlivOSThemes.apply('dense-ai-plus'); OlivOSThemes.setMode(arguments[0])", mode)
    browser.wait.until(lambda _: browser.find('.theme-atmosphere').is_displayed())
    values = driver.execute_script("""
        const atmosphere = document.querySelector('body > .theme-atmosphere');
        const watermark = atmosphere.querySelector('span');
        const panel = getComputedStyle(document.querySelector('#status-cards .panel'));
        const channels = panel.backgroundColor.match(/[0-9.]+/g).map(Number);
        const hit = document.elementFromPoint(innerWidth / 2, innerHeight / 2);
        return {
          firstIntro: document.getElementById('page-scroll').firstElementChild.matches('.theme-intro'),
          hiddenFromAT: atmosphere.getAttribute('aria-hidden'),
          watermark: watermark.textContent,
          watermarkTransform: getComputedStyle(watermark).transform,
          watermarkSpacing: parseFloat(getComputedStyle(watermark).letterSpacing),
          watermarkOpacity: parseFloat(getComputedStyle(watermark).opacity),
          shadow: panel.boxShadow,
          pointers: [atmosphere, watermark].map((node) => getComputedStyle(node).pointerEvents),
          focusable: [atmosphere, watermark].some((node) => node.tabIndex >= 0),
          hitWatermark: atmosphere.contains(hit),
          panelBlur: panel.backdropFilter,
          panelAlpha: channels.length === 4 ? channels[3] : 1,
          panelRadius: panel.borderRadius,
          surfaceRadius: getComputedStyle(document.documentElement).getPropertyValue('--radius-surface').trim(),
        };
    """)
    assert values['firstIntro'] is True, values
    assert values['hiddenFromAT'] == 'true' and values['watermark'] == 'OLIVOS', values
    assert values['watermarkTransform'] == 'none' and values['watermarkSpacing'] > 0, values
    assert 0 < values['watermarkOpacity'] <= 0.05, values
    assert values['shadow'] != 'none' and 'inset' in values['shadow'], values
    assert values['pointers'] == ['none', 'none'], values
    assert values['focusable'] is False and values['hitWatermark'] is False, values
    blur = re.search(r'blur\(([0-9.]+)px\)', values['panelBlur'])
    assert blur and float(blur.group(1)) > 0, values
    assert 0 < values['panelAlpha'] < 1, values
    assert values['panelRadius'] == values['surfaceRadius'] == '24px', values
    browser.click('[data-page="themes"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'themes')
    assert browser.find('.theme-intro').is_displayed()


@pytest.mark.browser
@pytest.mark.parametrize('mode', ['light', 'dark'])
def test_dense_ai_plus_input_has_visible_focus_and_accepts_text(browser, mode):
    driver = browser.driver
    driver.execute_script("OlivOSThemes.apply('dense-ai-plus'); OlivOSThemes.setMode(arguments[0])", mode)
    browser.click('[data-page="accounts"]')
    browser.click('#account-search-toggle')
    driver.execute_script("document.getElementById('account-search').blur()")
    browser.wait.until(lambda _: driver.execute_script("""
        return document.getElementById('account-search').getAnimations()
          .every((animation) => animation.playState === 'finished');
    """))
    idle = driver.execute_script("""
        const style = getComputedStyle(document.getElementById('account-search'));
        return [style.boxShadow, style.outlineStyle, style.outlineWidth, style.outlineColor];
    """)
    browser.type_text('#account-search', 'dense-ai-plus')
    browser.wait.until(lambda _: driver.execute_script("""
        const input = document.getElementById('account-search');
        const style = getComputedStyle(input);
        const ring = style.boxShadow !== 'none' ||
          (style.outlineStyle !== 'none' && parseFloat(style.outlineWidth) > 0 &&
            !['transparent', 'rgba(0, 0, 0, 0)'].includes(style.outlineColor));
        const appearance = [style.boxShadow, style.outlineStyle, style.outlineWidth, style.outlineColor];
        return document.activeElement === input && input.matches(':focus-visible') && ring &&
          JSON.stringify(appearance) !== JSON.stringify(arguments[0]);
    """, idle))
    assert browser.attribute('#account-search', 'value') == 'dense-ai-plus'


@pytest.mark.browser
@pytest.mark.parametrize('mode', ['light', 'dark'])
def test_dense_ai_plus_dialog_blurs_backdrop_without_displacing_select(browser, mode):
    driver = browser.driver
    driver.execute_script("OlivOSThemes.apply('dense-ai-plus'); OlivOSThemes.setMode(arguments[0])", mode)
    browser.click('[data-page="accounts"]')
    browser.click('#add-account')
    browser.wait.until(lambda _: driver.execute_script("return document.getElementById('account-dialog').open"))
    backdrop = driver.execute_script("""
        return getComputedStyle(document.getElementById('account-dialog'), '::backdrop').backdropFilter;
    """)
    blur = re.search(r'blur\(([0-9.]+)px\)', backdrop)
    assert blur and float(blur.group(1)) > 0, backdrop
    browser.click('#account-type-level-1')
    browser.wait.until(lambda _: browser.find('.select-menu').is_displayed())
    browser.wait.until(lambda _: driver.execute_script("""
        return document.querySelector('.select-menu').getAnimations()
          .every((animation) => animation.playState === 'finished');
    """))
    menu = driver.execute_script("""
        const select = document.getElementById('account-type-level-1').getBoundingClientRect();
        const menu = document.querySelector('.select-menu').getBoundingClientRect();
        return {left: menu.left - select.left, top: menu.top - select.bottom,
          bottom: menu.bottom - innerHeight, width: menu.width - select.width};
    """)
    assert abs(menu['left']) <= 2 and menu['top'] >= -1, menu
    assert menu['bottom'] <= 1 and menu['width'] >= -1, menu
    browser.click('.select-menu-option[aria-selected="true"]')
    driver.execute_script("document.getElementById('account-dialog').close()")


@pytest.mark.browser
@pytest.mark.parametrize('mode', ['light', 'dark'])
def test_dense_ai_plus_collapsed_sidebar_keeps_plugin_flyout_clickable(browser, mode):
    driver = browser.driver
    driver.execute_script("OlivOSThemes.apply('dense-ai-plus'); OlivOSThemes.setMode(arguments[0])", mode)
    browser.click('#sidebar-toggle')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('shell').dataset.sidebarCollapsed === 'true'"))
    browser.click('#plugin-pages-rail')
    browser.wait.until(lambda _: driver.execute_script("""
        const navigation = document.getElementById('plugin-navigation');
        const rect = navigation.getBoundingClientRect();
        const hit = document.elementFromPoint(rect.right - 12, rect.top + 20);
        const style = getComputedStyle(navigation);
        return style.opacity === '1' && style.transform === 'none' &&
          rect.left >= 60 && rect.right <= innerWidth && navigation.contains(hit);
    """))
    browser.click('#plugin-links .plugin-link-entry[data-plugin-namespace="single"]')
    browser.wait.until(lambda _: driver.execute_script("""
        return state.page === 'plugin-page' &&
          document.getElementById('shell').dataset.pluginPagesOpen === 'false';
    """))


@pytest.mark.browser
@pytest.mark.parametrize('mode', ['light', 'dark'])
def test_dense_ai_plus_narrow_pages_keep_output_usable(browser, mode):
    driver = browser.driver
    bot = OlivOS.API.bot_info_T(id=34567, platform_sdk='terminal_link',
                                platform_platform='terminal', platform_model='default')
    with browser.host.lock:
        browser.host.accounts[bot.hash] = bot
        browser.host.terminals[('virtual_terminal', bot.hash)] = {}
    set_viewport(browser, 360, 780, mobile_device=True)
    driver.execute_script("OlivOSThemes.apply('dense-ai-plus'); OlivOSThemes.setMode(arguments[0])", mode)
    for page in ('dashboard', 'themes', 'logs', 'terminals'):
        browser.open_sidebar()
        browser.click(f'[data-page="{page}"]')
        browser.wait.until(lambda _: driver.execute_script('return state.page') == page)
        if page == 'logs':
            install_log_lines(driver, [{'level': 2, 'time': 1764892800, 'text': 'Dense AI Plus log'}])
            assert 'Dense AI Plus log' in browser.text('#log-output')
        elif page == 'terminals':
            browser.wait.until(lambda _: browser.find('#terminal-content').is_displayed())
            assert browser.find('#terminal-input').is_displayed()
        metrics = driver.execute_script("""
            const scroll = document.getElementById('page-scroll');
            const intro = document.querySelector('.theme-intro').getBoundingClientRect();
            const output = document.querySelector('#' + state.page + ' .output')?.getBoundingClientRect();
            return {
              viewport: innerWidth,
              documentWidth: document.documentElement.scrollWidth,
              scrollWidth: scroll.scrollWidth, clientWidth: scroll.clientWidth,
              introLeft: intro.left, introRight: intro.right, introHeight: intro.height,
              outputHeight: output?.height, outputBottom: output?.bottom, height: innerHeight,
            };
        """)
        assert metrics['documentWidth'] <= metrics['viewport'] + 1, (page, metrics)
        assert metrics['scrollWidth'] <= metrics['clientWidth'] + 1, (page, metrics)
        assert 0 <= metrics['introLeft'] < metrics['introRight'] <= metrics['viewport'] + 1, (page, metrics)
        if page in ('logs', 'terminals'):
            assert metrics['introHeight'] <= metrics['height'] * 0.2, (page, metrics)
            assert metrics['outputHeight'] >= metrics['height'] * 0.3, (page, metrics)
            assert metrics['outputBottom'] <= metrics['height'] + 1, (page, metrics)
    browser.type_text('#terminal-input', 'draft remains usable')
    assert browser.attribute('#terminal-input', 'value') == 'draft remains usable'


@pytest.mark.browser
@pytest.mark.parametrize('mode', ['light', 'dark'])
def test_dense_ai_plus_reduced_motion_stops_decorative_animation(browser, mode):
    driver = browser.driver
    driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
        'features': [{'name': 'prefers-reduced-motion', 'value': 'reduce'}],
    })
    try:
        driver.execute_script("OlivOSThemes.apply('dense-ai-plus'); OlivOSThemes.setMode(arguments[0])", mode)
        browser.click('[data-page="themes"]')
        browser.wait.until(lambda _: browser.find('.theme-intro').is_displayed())
        moving = driver.execute_script("""
            const maximum = (durations) => Math.max(...durations.split(',').map(parseFloat));
            const moving = [];
            for (const selector of ['.theme-atmosphere', '.theme-atmosphere span', '.theme-intro',
              '#theme-intro-title', '#theme-list .theme-card']) {
              for (const pseudo of [null, '::before', '::after']) {
                const style = getComputedStyle(document.querySelector(selector), pseudo);
                if ((style.animationName !== 'none' && maximum(style.animationDuration) > 0.00001) ||
                  maximum(style.transitionDuration) > 0.00001) {
                  moving.push([selector, pseudo, style.animationName,
                    style.animationDuration, style.transitionDuration]);
                }
              }
            }
            return moving;
        """)
        assert moving == [], moving
    finally:
        driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {'features': []})


@pytest.mark.browser
def test_neo_brutalism_select_check_is_explicitly_hidden(browser):
    driver = browser.driver
    driver.execute_script("OlivOSThemes.apply('olivos-neo-brutalism')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'olivos-neo-brutalism'"))
    driver.execute_script("""
        const option = document.createElement('div');
        option.id = 'neo-select-option-probe';
        option.className = 'select-menu-option';
        option.setAttribute('aria-selected', 'true');
        option.innerHTML = '<span class="select-menu-option-label">青果</span>' +
          '<span class="select-menu-option-detail">Asia/Shanghai</span>';
        document.body.append(option);
    """)
    values = driver.execute_script("""
        const option = document.getElementById('neo-select-option-probe');
        const check = getComputedStyle(option, '::after');
        const detail = getComputedStyle(option.querySelector('.select-menu-option-detail'));
        return {
          display: check.display,
          detailColor: detail.color,
          detailOpacity: detail.opacity,
        };
    """)
    assert values['display'] == 'none', values
    assert values['detailColor'] == 'rgb(11, 13, 15)', values
    assert values['detailOpacity'] == '0.72', values
    driver.execute_script("document.getElementById('neo-select-option-probe')?.remove()")


@pytest.mark.browser
def test_neo_brutalism_logo_has_ink_frame(browser):
    driver = browser.driver
    driver.execute_script("OlivOSThemes.apply('olivos-neo-brutalism')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'olivos-neo-brutalism'"))
    values = driver.execute_script("""
        const logo = getComputedStyle(document.querySelector('#sidebar .brand-logo'));
        return {
          shadow: logo.boxShadow,
          radius: logo.borderTopLeftRadius,
          width: logo.width,
          height: logo.height,
        };
    """)
    assert '0px 0px 0px 2px' in values['shadow'], values
    assert '3px 3px 0px 0px' in values['shadow'], values
    assert 'rgb(11, 13, 15)' in values['shadow'], values
    assert values['radius'] == '0px', values
    assert values['width'] == '44px' and values['height'] == '44px', values


@pytest.mark.browser
def test_avant_garde_sidebar_scrollbar_uses_local_muted(browser):
    driver = browser.driver
    set_viewport(browser, 1440, 900)
    driver.execute_script("OlivOSThemes.apply('olivos-avant-garde')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'olivos-avant-garde'"))
    driver.execute_script("""
        const scroll = document.querySelector('#sidebar .sidebar-scroll');
        const filler = document.createElement('div');
        filler.id = 'avant-sidebar-scroll-probe';
        filler.style.height = '1200px';
        scroll.append(filler);
        scroll.scrollTop = scroll.scrollHeight;
    """)
    browser.wait.until(lambda _: driver.execute_script("""
        const sidebar = document.getElementById('sidebar').getBoundingClientRect();
        return [...document.querySelectorAll(
          '#overlay-scrollbars .overlay-scrollbar[data-axis="y"]')]
          .some((node) => !node.hidden && node.dataset.visible === 'true' &&
            Math.abs(parseFloat(node.style.left) - (sidebar.right - 9)) <= 2);
    """))
    values = driver.execute_script("""
        const sidebar = document.getElementById('sidebar').getBoundingClientRect();
        const thumb = [...document.querySelectorAll(
          '#overlay-scrollbars .overlay-scrollbar[data-axis="y"]')]
          .find((node) => !node.hidden && node.dataset.visible === 'true' &&
            Math.abs(parseFloat(node.style.left) - (sidebar.right - 9)) <= 2);
        const style = getComputedStyle(thumb);
        const localMuted = getComputedStyle(document.querySelector('#sidebar .sidebar-scroll'))
          .getPropertyValue('--muted').trim();
        const expected = document.createElement('span').style;
        expected.color = localMuted;
        return {
          color: style.backgroundColor,
          token: thumb.style.getPropertyValue('--overlay-scrollbar-color'),
          localMuted,
          rootMuted: getComputedStyle(document.documentElement).getPropertyValue('--muted').trim(),
          expectedColor: expected.color,
        };
    """)
    assert values['localMuted'] != values['rootMuted'], values
    assert values['token'] == values['localMuted'], values
    assert values['color'] == values['expectedColor'], values
    driver.execute_script("""
        const scroll = document.querySelector('#sidebar .sidebar-scroll');
        scroll.scrollTop = 0;
        document.getElementById('avant-sidebar-scroll-probe')?.remove();
    """)
    browser.wait.until(lambda _: driver.execute_script("""
        return [...document.querySelectorAll('#overlay-scrollbars .overlay-scrollbar')]
          .every((node) => node.hidden || node.dataset.visible !== 'true');
    """))


@pytest.mark.browser
def test_neo_brutalism_primary_button_matches_selected_navigation(browser):
    from selenium.webdriver.common.action_chains import ActionChains
    from selenium.webdriver.common.by import By

    driver = browser.driver
    driver.execute_script("OlivOSThemes.apply('olivos-neo-brutalism')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'olivos-neo-brutalism'"))
    driver.execute_script("""
        const button = document.createElement('button');
        button.id = 'neo-button-probe';
        button.className = 'primary';
        button.type = 'button';
        button.textContent = '快速开始';
        button.style.position = 'fixed';
        button.style.left = '24px';
        button.style.top = '180px';
        button.style.zIndex = '4000';
        document.body.append(button);
    """)
    button = driver.find_element(By.ID, 'neo-button-probe')
    default = driver.execute_script("""
        const style = getComputedStyle(document.getElementById('neo-button-probe'));
        return {
          radius: style.borderTopLeftRadius,
          border: style.borderTopColor,
          background: style.backgroundColor,
          color: style.color,
          shadow: style.boxShadow,
        };
    """)
    assert default['radius'] == '0px', default
    assert default['background'] == 'rgb(0, 160, 234)', default
    assert default['border'] == 'rgb(11, 13, 15)', default
    assert default['color'] == 'rgb(11, 13, 15)', default
    assert default['shadow'] != 'none' and 'inset' in default['shadow'], default
    assert '3px 3px 0px' not in default['shadow'], default

    ActionChains(driver).move_to_element(button).perform()
    browser.wait.until(lambda _: driver.execute_script("""
        const style = getComputedStyle(document.getElementById('neo-button-probe'));
        return style.backgroundColor === 'rgb(39, 187, 255)' && style.color === 'rgb(11, 13, 15)';
    """))
    hover = driver.execute_script("""
        const style = getComputedStyle(document.getElementById('neo-button-probe'));
        return { background: style.backgroundColor, color: style.color, shadow: style.boxShadow };
    """)
    assert hover['background'] == 'rgb(39, 187, 255)', hover
    assert hover['color'] == 'rgb(11, 13, 15)', hover
    assert '3px 3px 0px' in hover['shadow'] and hover['shadow'] != default['shadow'], hover

    driver.execute_script("""
        const button = document.createElement('button');
        button.id = 'neo-secondary-probe';
        button.type = 'button';
        button.textContent = '刷新';
        button.style.position = 'fixed';
        button.style.left = '24px';
        button.style.top = '240px';
        button.style.zIndex = '4000';
        document.querySelector('#page-scroll > .page:not([hidden])').append(button);
    """)
    secondary = driver.find_element(By.ID, 'neo-secondary-probe')
    secondary_default = driver.execute_script(
        "return getComputedStyle(document.getElementById('neo-secondary-probe')).boxShadow")
    assert secondary_default == 'none', secondary_default
    ActionChains(driver).move_to_element(secondary).perform()
    browser.wait.until(lambda _: driver.execute_script(
        "return getComputedStyle(document.getElementById('neo-secondary-probe')).boxShadow.includes('3px 3px 0px')"))
    driver.execute_script("""
        document.getElementById('neo-button-probe')?.remove();
        document.getElementById('neo-secondary-probe')?.remove();
    """)


@pytest.mark.browser
def test_neo_brutalism_hover_shadow_scope(browser):
    from selenium.webdriver.common.action_chains import ActionChains
    from selenium.webdriver.common.by import By

    driver = browser.driver
    driver.execute_script("OlivOSThemes.apply('olivos-neo-brutalism')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'olivos-neo-brutalism'"))

    def hover_shadow(selector):
        element = driver.find_element(By.CSS_SELECTOR, selector)
        ActionChains(driver).move_to_element(element).perform()
        return driver.execute_script(
            "return getComputedStyle(document.querySelector(arguments[0])).boxShadow", selector)

    browser.click('[data-page="logs"]')
    browser.wait.until(lambda _: browser.find('#logs').is_displayed())
    assert '3px 3px 0px' not in hover_shadow('#log-level-filter [data-log-level="0"]')

    driver.execute_script("""
        const page = document.querySelector('#page-scroll > .page:not([hidden])');
        const probe = document.createElement('button');
        probe.id = 'neo-performance-probe';
        probe.className = 'performance-category';
        probe.type = 'button';
        probe.textContent = 'CPU';
        page.append(probe);
    """)
    assert '3px 3px 0px' not in hover_shadow('#neo-performance-probe')
    driver.execute_script("document.getElementById('neo-performance-probe')?.remove()")

    driver.execute_script("navigate('dashboard')")
    browser.wait.until(lambda _: browser.find('#dashboard').is_displayed())
    assert '3px 3px 0px' not in hover_shadow('#navigation [data-page="notifications"]')
    assert '3px 3px 0px' in hover_shadow('#check-update')

    # 市场页的标题按钮/依赖链接/筛选行/筛选分组头不应命中通用硬阴影按钮规则
    driver.execute_script("""
        const page = document.querySelector('#page-scroll > .page:not([hidden])');
        const wrap = document.createElement('div');
        wrap.id = 'neo-market-hover-probes';
        wrap.style.cssText = 'position:fixed;left:20px;top:40px;z-index:3000;'
          + 'display:flex;gap:8px;background:#fff;padding:8px;';
        for (const cls of [
          'market-card-title-btn',
          'market-dep-link',
          'market-filter-row',
          'market-filter-group-toggle',
        ]) {
          const btn = document.createElement('button');
          btn.type = 'button';
          btn.className = cls;
          btn.id = 'neo-probe-' + cls;
          btn.textContent = cls;
          btn.style.width = '160px';
          btn.style.height = '32px';
          wrap.append(btn);
        }
        page.append(wrap);
    """)
    for cls in (
        'market-card-title-btn',
        'market-dep-link',
        'market-filter-row',
        'market-filter-group-toggle',
    ):
        assert '3px 3px 0px' not in hover_shadow(f'#neo-probe-{cls}'), cls
    driver.execute_script("""
        const dep = document.getElementById('neo-probe-market-dep-link');
        if (dep) {
          dep.dispatchEvent(new PointerEvent('pointerover', { bubbles: true }));
        }
    """)
    assert driver.execute_script("""
        const dep = document.getElementById('neo-probe-market-dep-link');
        return getComputedStyle(dep).backgroundColor;
    """) == 'rgba(0, 0, 0, 0)'
    driver.execute_script("document.getElementById('neo-market-hover-probes')?.remove()")


@pytest.mark.browser
def test_console_theme_uses_square_corners(browser):
    driver = browser.driver
    driver.execute_script("""
        localStorage.removeItem('olivos.webui.theme');
        localStorage.removeItem('olivos.webui.theme.id');
    """)
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.click('[data-page="themes"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'themes')
    browser.click('#theme-list .theme-card[data-theme-id="console"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'console'"))
    values = driver.execute_script("""
        const root = getComputedStyle(document.documentElement);
        const names = [
          '--radius-xs', '--radius-sm', '--radius-control', '--radius-segmented',
          '--radius-panel', '--radius-surface', '--radius-card', '--radius-badge',
          '--radius-bubble', '--radius-pill',
        ];
        const preview = document.querySelector('#theme-list .theme-card[data-theme-id="console"] .theme-preview');
        const previewStyle = getComputedStyle(preview);
        return {
          radii: names.map((name) => [name, root.getPropertyValue(name).trim()]),
          preview: previewStyle.borderRadius,
          previewControl: previewStyle.getPropertyValue('--preview-control-radius').trim(),
          previewPill: previewStyle.getPropertyValue('--preview-pill-radius').trim(),
          previewDot: previewStyle.getPropertyValue('--preview-dot-radius').trim(),
          previewLevel: previewStyle.getPropertyValue('--preview-level-radius').trim(),
        };
    """)
    assert {value for _, value in values['radii']} == {'0px'}, values
    assert values['preview'] == '0px', values
    for key in ('previewControl', 'previewPill', 'previewDot', 'previewLevel'):
        assert values[key] == '0px', values


@pytest.mark.browser
def test_switch_thumb_uses_same_corner_radius_as_track(browser):
    driver = browser.driver
    browser.click('[data-page="themes"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'themes')
    driver.execute_script("""
        const track = document.createElement('input');
        track.type = 'checkbox';
        track.className = 'switch';
        track.id = 'theme-switch-probe';
        document.body.append(track);
    """)
    for theme_id in (
        'classic', 'fluent', 'console', 'dashboard', 'olivos-tech',
        'olivos-neo-brutalism', 'olivos-avant-garde', 'dense-ai', 'dense-ai-plus',
        'tactical-terminal', 'metro', 'golden-strawberry', 'delicious-fruit', 'lanota', 'arcaea',
    ):
        driver.execute_script('OlivOSThemes.apply(arguments[0])', theme_id)
        browser.wait.until(lambda _, target=theme_id: driver.execute_script(
            "return document.documentElement.dataset.themeId === arguments[0]", target))
        values = driver.execute_script("""
            const track = document.getElementById('theme-switch-probe');
            const trackStyle = getComputedStyle(track);
            const thumbStyle = getComputedStyle(track, '::before');
            return {
              track: trackStyle.borderTopLeftRadius,
              thumb: thumbStyle.borderTopLeftRadius,
              trackWidth: trackStyle.width,
              thumbWidth: thumbStyle.width,
            };
        """)
        assert values['track'] == values['thumb'], (theme_id, values)
        assert values['thumbWidth'] != '0px', (theme_id, values)
        if theme_id == 'console':
            assert values['track'] == '0px', values
    driver.execute_script("document.getElementById('theme-switch-probe')?.remove()")


@pytest.mark.browser
def test_theme_switch_preserves_page_layout(browser):
    driver = browser.driver
    driver.execute_script("""
        localStorage.removeItem('olivos.webui.theme');
        localStorage.removeItem('olivos.webui.theme.id');
    """)
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.click('[data-page="themes"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'themes')

    def metrics():
        return driver.execute_script("""
            const rect = (selector) => {
              const r = document.querySelector(selector).getBoundingClientRect();
              return [r.left, r.top, r.width, r.height].map((v) => Math.round(v * 2) / 2);
            };
            return {
              shell: getComputedStyle(document.getElementById('shell')).gridTemplateColumns,
              header: rect('header'),
              scroll: rect('#page-scroll'),
              navigation: rect('#navigation'),
              nav: [...document.querySelectorAll('#navigation [data-page]')].map((node) => {
                const r = node.getBoundingClientRect();
                return [r.left, r.top, r.width, r.height].map((v) => Math.round(v * 2) / 2);
              }),
              innerWidth,
              scrollWidth: document.documentElement.scrollWidth,
            };
        """)

    baseline = metrics()
    # dense-ai-plus 有独立导语和排版；其布局由专用窄屏/切回隔离用例验证。
    for theme_id in (
        'classic', 'fluent', 'console', 'dashboard', 'olivos-tech',
        'olivos-neo-brutalism', 'olivos-avant-garde', 'dense-ai', 'metro',
    ):
        browser.click(f'#theme-list .theme-card[data-theme-id="{theme_id}"]')
        browser.wait.until(lambda _, target=theme_id: driver.execute_script(
            "return document.documentElement.dataset.themeId === arguments[0]", target))
        current = metrics()
        assert current['shell'] == baseline['shell'], (theme_id, current)
        assert current['header'] == baseline['header'], (theme_id, current)
        assert current['scroll'] == baseline['scroll'], (theme_id, current)
        assert current['navigation'] == baseline['navigation'], (theme_id, current)
        assert current['nav'] == baseline['nav'], (theme_id, current)
        assert current['scrollWidth'] <= current['innerWidth'] + 1, (theme_id, current)


@pytest.mark.browser
def test_theme_switch_preserves_dashboard_layout(browser):
    driver = browser.driver
    driver.execute_script("""
        localStorage.removeItem('olivos.webui.theme');
        localStorage.removeItem('olivos.webui.theme.id');
    """)
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())

    def snapshot():
        return driver.execute_script("""
            const rect = (selector) => {
              const r = document.querySelector(selector).getBoundingClientRect();
              return [r.left, r.top, r.width, r.height].map((v) => Math.round(v * 2) / 2);
            };
            return {
              cards: rect('#status-cards'),
              cardHeights: [...document.querySelectorAll('#status-cards .card')]
                .map((node) => Math.round(node.getBoundingClientRect().height * 2) / 2),
              scroll: rect('#page-scroll'),
              scrollWidth: document.documentElement.scrollWidth,
              innerWidth,
            };
        """)

    baseline = snapshot()
    # 不把 dense-ai-plus 刻意增大的卡片/导语强行纳入原有主题的几何不变断言。
    for theme_id in (
        'classic', 'fluent', 'console', 'dashboard', 'olivos-tech',
        'olivos-neo-brutalism', 'olivos-avant-garde', 'dense-ai', 'metro',
    ):
        driver.execute_script('OlivOSThemes.apply(arguments[0])', theme_id)
        browser.wait.until(lambda _, target=theme_id: driver.execute_script(
            "return document.documentElement.dataset.themeId === arguments[0]", target))
        current = snapshot()
        assert current['cards'] == baseline['cards'], (theme_id, current)
        assert current['cardHeights'] == baseline['cardHeights'], (theme_id, current)
        assert current['scroll'] == baseline['scroll'], (theme_id, current)
        assert current['scrollWidth'] <= current['innerWidth'] + 1, (theme_id, current)


@pytest.mark.browser
def test_theme_component_tokens_are_themed(browser):
    driver = browser.driver
    driver.execute_script("""
        localStorage.removeItem('olivos.webui.theme');
        localStorage.removeItem('olivos.webui.theme.id');
    """)
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.click('[data-page="themes"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'themes')
    driver.execute_script("OlivOSThemes.setMode('light')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.theme === 'light'"))
    expectations = {
        'fluent': ('#f3f3f3', '#f0f0f0', '#006c98', '#ffffff'),
        'console': ('#101215', '#101215', '#63cfff', '#d6dbe0'),
        'dashboard': ('#0c1019', '#161d2b', '#63cfff', '#ffffff'),
        'olivos-tech': ('#003b55', '#003b55', '#27bbff', '#ffffff'),
        'olivos-neo-brutalism': ('#fffdf6', '#e5e0d5', '#006c98', '#fffdf6'),
        'olivos-avant-garde': ('#ffffff', 'transparent', '#006c98', '#ffffff'),
        'dense-ai': ('#080a18', '#0b0e1f', '#22d3ee', '#f8faff'),
        'dense-ai-plus': ('#f4f8ffcc', '#dfe9f8', '#3275cb', '#ffffff'),
        'tactical-terminal': ('#0a0f1e', 'transparent', '#1cc3e6', '#ffffff'),
        'prts': ('#0b0c0d', '#141516', '#18d1ff', '#f0f0f0'),
        'metro': ('#ffffff', '#ffffff', '#0078d7', '#ffffff'),
        'golden-strawberry': ('#f4f4f5', '#f0f0f3', '#0369a1', '#ffffff'),
        'delicious-fruit': ('#dddddd', '#dcdce2', '#1064c4', '#ffffff'),
        'lanota': ('#d9c39b', '#dfcca8', '#185e91', '#fbf6e9'),
        'arcaea': ('#dfe4f5', '#d9dff2', '#1472a6', '#ffffff'),
    }
    for theme_id, (sidebar, segmented, chart, switch) in expectations.items():
        browser.click(f'#theme-list .theme-card[data-theme-id="{theme_id}"]')
        browser.wait.until(lambda _, target=theme_id: driver.execute_script(
            "return document.documentElement.dataset.themeId === arguments[0]", target))
        values = driver.execute_script("""
            const root = getComputedStyle(document.documentElement);
            return {
              sidebar: root.getPropertyValue('--sidebar-bg').trim(),
              segmented: root.getPropertyValue('--segmented-bg').trim(),
              chart: root.getPropertyValue('--chart-disk').trim(),
              switch: root.getPropertyValue('--switch-thumb').trim(),
            };
        """)
        assert values == {
            'sidebar': sidebar,
            'segmented': segmented,
            'chart': chart,
            'switch': switch,
        }, (theme_id, values)


@pytest.mark.browser
def test_theme_navigation_indicator_uses_theme_tokens(browser):
    driver = browser.driver
    driver.execute_script("""
        localStorage.removeItem('olivos.webui.theme');
        localStorage.removeItem('olivos.webui.theme.id');
    """)
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.click('[data-page="themes"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'themes')
    expectations = {
        'classic': ('0px', '0px'),
        'fluent': ('3px', '2px'),
        'console': ('0px', '0px'),
        'dashboard': ('3px', '999px'),
        'olivos-tech': ('0px', '0px'),
        'olivos-neo-brutalism': ('0px', '0px'),
        'olivos-avant-garde': ('3px', '0px'),
        'dense-ai': ('2px', '2px'),
        'dense-ai-plus': ('3px', '999px'),
        'tactical-terminal': ('3px', '0px'),
        'prts': ('2px', '0px'),
        'golden-strawberry': ('0px', '0px'),
        'delicious-fruit': ('0px', '0px'),
        'lanota': ('0px', '0px'),
        'arcaea': ('0px', '0px'),
    }
    for theme_id, (width, radius) in expectations.items():
        browser.click(f'#theme-list .theme-card[data-theme-id="{theme_id}"]')
        browser.wait.until(lambda _, target=theme_id: driver.execute_script(
            "return document.documentElement.dataset.themeId === arguments[0]", target))
        values = driver.execute_script("""
            const active = document.querySelector('#navigation button.active');
            const style = getComputedStyle(active, '::before');
            return {
              width: style.width,
              radius: style.borderRadius,
              background: style.backgroundColor,
            };
        """)
        assert values['width'] == width, (theme_id, values)
        assert values['radius'] == radius, (theme_id, values)
        assert values['background'] not in ('rgba(0, 0, 0, 0)', 'transparent'), (theme_id, values)


@pytest.mark.browser
def test_console_active_surfaces_keep_text_contrast(browser):
    driver = browser.driver
    browser.click('[data-page="performance"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'performance')
    browser.wait.until(lambda _: driver.execute_script(
        "return !!document.querySelector('.performance-category.active')"))
    driver.execute_script("OlivOSThemes.apply('console')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'console'"))
    values = driver.execute_script("""
        const read = (node) => {
          const style = getComputedStyle(node);
          return { color: style.color, background: style.backgroundColor };
        };
        const rgb = (value) => value.match(/[0-9.]+/g).slice(0, 3).map(Number);
        const luminance = (value) => {
          const [r, g, b] = rgb(value).map((channel) => {
            const v = channel / 255;
            return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
          });
          return 0.2126 * r + 0.7152 * g + 0.0722 * b;
        };
        const contrast = (foreground, background) => {
          const a = luminance(foreground);
          const b = luminance(background);
          return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
        };
        const nav = read(document.querySelector('#navigation button.active'));
        const category = read(document.querySelector('.performance-category.active'));
        return {
          nav,
          category,
          navContrast: contrast(nav.color, nav.background),
          categoryContrast: contrast(category.color, category.background),
        };
    """)
    assert values['nav']['color'] == values['category']['color'], values
    assert values['nav']['background'] == values['category']['background'], values
    assert values['navContrast'] >= 4.5, values
    assert values['categoryContrast'] >= 4.5, values


@pytest.mark.browser
def test_theme_page_respects_reduced_motion(browser):
    driver = browser.driver
    driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
        'features': [{'name': 'prefers-reduced-motion', 'value': 'reduce'}],
    })
    browser.click('[data-page="themes"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'themes')
    duration = driver.execute_script(
        "return getComputedStyle(document.querySelector('#theme-list .theme-card')).transitionDuration")
    assert duration == '0s', duration
    driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {'features': []})


@pytest.mark.browser
def test_theme_page_fits_mobile(browser):
    driver = browser.driver
    set_viewport(browser, 390, 844, mobile_device=True)
    driver.execute_script("localStorage.removeItem('olivos.webui.theme.id')")
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.open_sidebar()
    browser.click('[data-page="themes"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'themes')
    metrics = driver.execute_script("""
        const grid = document.getElementById('theme-list').getBoundingClientRect();
        const card = document.querySelector('#theme-list .theme-card').getBoundingClientRect();
        return {
          gridLeft: grid.left,
          cardRight: card.right,
          innerWidth,
          scrollWidth: document.documentElement.scrollWidth,
        };
    """)
    assert metrics['gridLeft'] >= 0
    assert metrics['cardRight'] <= metrics['innerWidth'] + 0.5
    assert metrics['scrollWidth'] <= metrics['innerWidth'] + 1


@pytest.mark.browser
def test_refresh_restores_selected_plugin_page(browser):
    browser.select('webui/settings/index.html')
    browser.driver.switch_to.default_content()
    browser.driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    assert browser.driver.execute_script('return state.framePath') == 'webui/settings/index.html'


@pytest.mark.browser
@pytest.mark.parametrize('tab_id,pane_id', [
    ('manage-plugin-files', 'plugin-pane-files'),
    ('plugin-tab-market', 'plugin-pane-market'),
])
def test_refresh_restores_selected_plugin_tab(browser, tab_id, pane_id, monkeypatch):
    from test_plugin_market import OFFICIAL_URL, FakeResponse, entry_raw, index_raw, install_fake_network

    configure_backend_market(browser.host)
    install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, index_raw([entry_raw()])),
    })
    driver = browser.driver
    browser.click('[data-page="plugins"]')
    browser.wait.until(lambda _: driver.find_elements('css selector', '#plugin-rows .plugin-card'))
    browser.click(f'#{tab_id}')
    browser.wait.until(lambda _: driver.execute_script('''
        const pane = document.getElementById(arguments[0]);
        const tab = document.getElementById(arguments[1]);
        return !document.getElementById('plugins').hidden && !pane.hidden
          && tab.getAttribute('aria-selected') === 'true';
    ''', pane_id, tab_id))
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    assert driver.execute_script('''
        const pane = document.getElementById(arguments[0]);
        const tab = document.getElementById(arguments[1]);
        return !document.getElementById('plugins').hidden && !pane.hidden
          && tab.getAttribute('aria-selected') === 'true'
          && document.querySelectorAll('[data-plugin-tab][aria-selected="true"]').length === 1;
    ''', pane_id, tab_id)


@pytest.mark.browser
def test_plugin_registration_change_updates_group_navigation(browser):
    with browser.host.lock:
        browser.host.plugin_pages = [page for page in browser.host.plugin_pages
                                     if page['namespace'] != 'multi' or page.get('path') == 'webui/index.html']
    browser.click('[data-page="plugins"]')
    selector = '.plugin-page-group[data-plugin-namespace="multi"] .plugin-single-entry'
    browser.wait.until(lambda _: browser.find(selector).is_displayed())
    browser.select()
    assert browser.find('h1').text == '首页'


@pytest.mark.browser
@pytest.mark.parametrize('width,theme', [(390, 'light'), (1440, 'dark')])
def test_plugin_navigation_layout_fits_viewport(browser, width, theme):
    browser.driver.execute_cdp_cmd('Emulation.setDeviceMetricsOverride', {
        'width': width, 'height': 844, 'deviceScaleFactor': 1, 'mobile': False})
    browser.driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
        'features': [{'name': 'prefers-color-scheme', 'value': theme}]})
    browser.wait.until(
        lambda _: browser.driver.execute_script('return document.documentElement.dataset.theme') == theme)
    assert browser.driver.execute_script('return document.documentElement.scrollWidth <= innerWidth')


@pytest.mark.browser
def test_theme_toggle_switches_both_buttons_and_persists(browser):
    from selenium.webdriver.common.by import By
    driver = browser.driver
    driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
        'features': [{'name': 'prefers-color-scheme', 'value': 'light'}]})
    driver.execute_script("localStorage.removeItem('olivos.webui.theme')")
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.wait.until(lambda _: driver.execute_script(
        'return document.documentElement.dataset.theme') == 'light')

    def button_states():
        return driver.execute_script('''
            return [...document.querySelectorAll('[data-theme-toggle]')].map(button => ({
              pressed: button.getAttribute('aria-pressed'),
              label: button.querySelector('[data-theme-label]').textContent,
              action: button.getAttribute('aria-label'),
            }));
        ''')

    assert len(driver.find_elements(By.CSS_SELECTOR, '[data-theme-toggle]')) == 2
    assert button_states() == [
        {'pressed': 'false', 'label': '浅色模式', 'action': '切换到深色模式'},
        {'pressed': 'false', 'label': '浅色模式', 'action': '切换到深色模式'},
    ]
    browser.click('#sidebar [data-theme-toggle]')
    browser.wait.until(lambda _: driver.execute_script(
        'return document.documentElement.dataset.theme') == 'dark')
    assert driver.execute_script("return localStorage.getItem('olivos.webui.theme')") == 'dark'
    assert button_states() == [
        {'pressed': 'true', 'label': '深色模式', 'action': '切换到浅色模式'},
        {'pressed': 'true', 'label': '深色模式', 'action': '切换到浅色模式'},
    ]

    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.wait.until(lambda _: driver.execute_script(
        'return document.documentElement.dataset.theme') == 'dark')
    assert button_states()[0]['label'] == '深色模式'
    browser.click('#sidebar [data-theme-toggle]')
    browser.wait.until(lambda _: driver.execute_script(
        'return document.documentElement.dataset.theme') == 'light')
    assert driver.execute_script("return localStorage.getItem('olivos.webui.theme')") == 'light'


@pytest.mark.browser
def test_pwa_manifest_and_service_worker_cache_only_app_shell(browser):
    driver = browser.driver
    assert driver.execute_script('return window.isSecureContext') is True
    manifest = driver.execute_async_script('''
        const done = arguments[0];
        const link = document.querySelector('link[rel="manifest"]');
        if (!link) return done({error: 'missing manifest link'});
        fetch(link.href).then(response => response.json()).then(done)
          .catch(error => done({error: String(error)}));
    ''')
    assert manifest.get('error') is None
    assert manifest['start_url'] == '/'
    assert manifest['scope'] == '/'
    assert manifest['display'] == 'standalone'

    worker = driver.execute_async_script('''
        const done = arguments[0];
        navigator.serviceWorker.ready.then(async registration => {
          const cacheNames = await caches.keys();
          const cacheName = cacheNames.find(name => name.startsWith('olivos-webui-'));
          if (!cacheName) return done({error: 'missing cache', cacheNames});
          const cache = await caches.open(cacheName);
          const requests = await cache.keys();
          done({
            scope: registration.scope,
            cacheNames,
            paths: requests.map(request => new URL(request.url).pathname).sort(),
          });
        }).catch(error => done({error: String(error)}));
    ''')
    assert worker.get('error') is None
    assert worker['scope'] == driver.execute_script('return location.origin + `/`')
    for path in ('/', '/manifest.webmanifest', '/static/static-files.json',
                 '/static/app.js', '/static/theme.js',
                 '/static/style.css', '/static/icon-192.png', '/static/icon-512.png',
                 '/static/icon-maskable-512.png', '/static/apple-touch-icon.png'):
        assert path in worker['paths']
    assert not any(path.startswith(('/api/', '/ws/', '/plugin/')) for path in worker['paths'])
    browser.wait.until(lambda _: driver.execute_script('return !!navigator.serviceWorker.controller'))
    driver.execute_cdp_cmd('Network.enable', {})
    offline = {'offline': True, 'latency': 0, 'downloadThroughput': 0, 'uploadThroughput': 0}
    online = {'offline': False, 'latency': 0, 'downloadThroughput': -1, 'uploadThroughput': -1}
    driver.execute_cdp_cmd('Network.emulateNetworkConditions', offline)
    try:
        driver.get(driver.current_url)
        browser.wait.until(lambda _: driver.execute_script('return document.readyState') == 'complete')
        assert driver.title == 'OlivOS · WebUI'
    finally:
        driver.execute_cdp_cmd('Network.emulateNetworkConditions', online)


@pytest.mark.browser
def test_theme_toggle_follows_system_until_first_click(browser):
    driver = browser.driver
    driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
        'features': [{'name': 'prefers-color-scheme', 'value': 'dark'}]})
    driver.execute_script("localStorage.removeItem('olivos.webui.theme')")
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.wait.until(lambda _: driver.execute_script(
        'return document.documentElement.dataset.theme') == 'dark')
    assert browser.find('#sidebar [data-theme-toggle]').get_attribute('aria-label') == '切换到浅色模式'
    assert browser.find('#sidebar [data-theme-label]').text == '深色模式'

    driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
        'features': [{'name': 'prefers-color-scheme', 'value': 'light'}]})
    browser.wait.until(lambda _: driver.execute_script(
        'return document.documentElement.dataset.theme') == 'light')
    assert browser.find('#sidebar [data-theme-toggle]').get_attribute('aria-label') == '切换到深色模式'
    assert driver.execute_script("return localStorage.getItem('olivos.webui.theme')") is None


@pytest.mark.browser
def test_theme_and_logout_actions_share_layout_and_icons(browser):
    result = browser.driver.execute_script('''
        const theme = document.querySelector('#sidebar [data-theme-toggle]');
        const logout = document.getElementById('logout');
        const login = document.querySelector('#login [data-theme-toggle]');
        const loginLabel = login.querySelector('[data-theme-label]');
        const themeRect = theme.getBoundingClientRect();
        const logoutRect = logout.getBoundingClientRect();
        return {
          aligned: Math.abs(themeRect.left - logoutRect.left) < 0.5 &&
            Math.abs(themeRect.right - logoutRect.right) < 0.5 &&
            Math.abs(themeRect.width - logoutRect.width) < 0.5,
          stacked: logoutRect.top >= themeRect.bottom,
          sameHeight: Math.abs(themeRect.height - logoutRect.height) < 0.5,
          themeIcon: !!theme.querySelector('svg.theme-toggle-icon'),
          logoutIcon: !!logout.querySelector('svg.sidebar-action-icon'),
          loginIconOnly: login.classList.contains('theme-toggle-icon-only') &&
            getComputedStyle(loginLabel).position === 'absolute' &&
            parseFloat(getComputedStyle(loginLabel).width) <= 1,
          loginHasVisibleLabel: !!document.querySelector(
            '#login .theme-control > span:not([data-theme-label]):not(.login-version)'),
        };
    ''')
    assert result == {
        'aligned': True, 'stacked': True, 'sameHeight': True, 'themeIcon': True,
        'logoutIcon': True, 'loginIconOnly': True, 'loginHasVisibleLabel': False,
    }


@pytest.mark.browser
def test_sidebar_surfaces_share_active_navigation_corner_radius(browser):
    driver = browser.driver
    browser.click('[data-page="themes"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'themes')
    for theme_id in (
        'classic', 'fluent', 'console', 'dashboard', 'olivos-tech',
        'olivos-neo-brutalism', 'olivos-avant-garde', 'dense-ai', 'dense-ai-plus',
        'tactical-terminal', 'metro', 'golden-strawberry', 'delicious-fruit', 'lanota', 'arcaea',
    ):
        driver.execute_script('OlivOSThemes.apply(arguments[0])', theme_id)
        browser.wait.until(lambda _, target=theme_id: driver.execute_script(
            "return document.documentElement.dataset.themeId === arguments[0]", target))
        values = driver.execute_script("""
            const active = document.querySelector('#navigation button.active');
            const footer = [...document.querySelectorAll('#sidebar .sidebar-footer > .sidebar-action')];
            const logo = document.querySelector('#sidebar .brand-logo');
            const root = getComputedStyle(document.documentElement);
            return {
              page: active?.dataset.page || '',
              active: active ? getComputedStyle(active).borderTopLeftRadius : '',
              footer: footer.map((button) => getComputedStyle(button).borderTopLeftRadius),
              logo: getComputedStyle(logo).borderTopLeftRadius,
              panel: root.getPropertyValue('--radius-panel').trim(),
            };
        """)
        assert values['page'] == 'themes', (theme_id, values)
        assert len(values['footer']) == 3, (theme_id, values)
        assert values['active'] == values['panel'], (theme_id, values)
        # 新主题的品牌图标单独采用 20px 圆角，不改变侧栏按钮共享 panel 令牌的约定。
        expected_logo = '20px' if theme_id == 'dense-ai-plus' else values['panel']
        assert values['logo'] == expected_logo, (theme_id, values)
        assert all(radius == values['active'] for radius in values['footer']), (theme_id, values)


@pytest.mark.browser
def test_log_message_format_switch_is_single_select(browser):
    from selenium.webdriver.common.keys import Keys
    driver = browser.driver
    browser.click('[data-page="logs"]')
    browser.wait.until(lambda _: browser.find('#logs').is_displayed())
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'logs')

    def formats():
        return driver.execute_script("""
            const buttons = [...document.querySelectorAll('#log-message-mode [data-log-format]')];
            return {
              options: buttons.map((button) => button.dataset.logFormat),
              pressed: buttons.map((button) => button.getAttribute('aria-pressed')),
              menu: Boolean(document.querySelector('.select-menu')),
            };
        """)

    pressed = {'op': ['true', 'false'], 'cq': ['false', 'true']}
    initial = driver.execute_script('return state.logMessageMode')
    assert formats()['options'] == ['op', 'cq'], formats()
    assert formats()['pressed'] == pressed[initial], formats()
    assert formats()['menu'] is False, formats()

    other = 'cq' if initial == 'op' else 'op'
    browser.click(f'[data-log-format="{other}"]')
    browser.wait.until(lambda _: driver.execute_script('return state.logMessageMode') == other)
    assert formats()['pressed'] == pressed[other], formats()
    assert formats()['menu'] is False, formats()

    browser.find(f'[data-log-format="{initial}"]').send_keys(Keys.ENTER)
    browser.wait.until(lambda _: driver.execute_script('return state.logMessageMode') == initial)
    assert formats()['pressed'] == pressed[initial], formats()


@pytest.mark.browser
def test_custom_select_scrolls_only_when_options_overflow(browser):
    from selenium.webdriver.common.by import By
    driver = browser.driver
    before = driver.execute_script('''
        const count = path => performance.getEntriesByName(new URL(path, location.href).href).length;
        return {accounts: count('/api/accounts'), status: count('/api/status')};
    ''')
    browser.click('[data-page="accounts"]')
    browser.wait.until(lambda _: browser.find('#accounts').is_displayed())
    # 等进入账号页触发的 GET /api/accounts 和随后的 GET /api/status 完成，避免更新分类列表覆盖注入的选项。
    browser.wait.until(lambda _: driver.execute_script('''
        const entries = path => performance.getEntriesByName(new URL(path, location.href).href);
        const accounts = entries('/api/accounts');
        const status = entries('/api/status');
        return accounts.length > arguments[0].accounts &&
          status.length > arguments[0].status &&
          accounts.at(-1).responseEnd > 0 &&
          status.at(-1).responseEnd > 0 &&
          status.at(-1).startTime >= accounts.at(-1).responseEnd;
    ''', before))
    driver.execute_script("""
        const select = document.getElementById('account-category');
        for (let index = 0; index < 20; index += 1) {
          select.append(new Option(`选项 ${index}`, `option-${index}`));
        }
    """)
    browser.find('#account-category').click()
    browser.wait.until(lambda _: browser.find('.select-menu').is_displayed())
    browser.wait.until(lambda _: driver.execute_script(
        "return document.querySelector('.select-menu').classList.contains('is-scrollable')"))
    assert driver.execute_script("""
        const menu = document.querySelector('.select-menu');
        return {
          overflowY: getComputedStyle(menu).overflowY,
          hasOverflow: menu.scrollHeight > menu.clientHeight + 2,
        };
    """) == {'overflowY': 'auto', 'hasOverflow': True}
    driver.find_elements(By.CSS_SELECTOR, '.select-menu-option')[0].click()


@pytest.mark.browser
def test_log_level_filter_is_multi_select_switch(browser):
    driver = browser.driver
    set_viewport(browser, 1440, 900)
    browser.click('[data-page="logs"]')
    browser.wait.until(lambda _: browser.find('#logs').is_displayed())

    chrome = driver.execute_script("""
        const filter = document.getElementById('log-level-filter');
        const buttons = [...filter.querySelectorAll('button')];
        const filterRect = filter.getBoundingClientRect();
        const lastRect = buttons[buttons.length - 1].getBoundingClientRect();
        return {
          hasLabel: Boolean(document.querySelector('.log-filter-control')) ||
            document.querySelector('#logs .toolbar').textContent.includes('日志级别'),
          trailingGap: filterRect.right - lastRect.right,
          overflow: filter.scrollWidth > filter.clientWidth,
        };
    """)
    assert chrome['hasLabel'] is False, chrome
    assert 0 <= chrome['trailingGap'] <= 2, chrome
    assert chrome['overflow'] is False, chrome

    def levels():
        return driver.execute_script("""
            const buttons = [...document.querySelectorAll(
              '#log-level-filter [data-log-level]:not([data-log-level="all"])')];
            return {
              selected: buttons.filter(button => button.getAttribute('aria-pressed') === 'true')
                .map(button => button.dataset.logLevel),
              allPartial: document.querySelector('#log-level-filter [data-log-level="all"]')
                .dataset.partial,
              hasDetails: Boolean(document.getElementById('log-filter')),
            };
        """)

    initial = levels()
    assert initial['selected'] == ['2', '3', '4', '5'], initial
    assert initial['allPartial'] == 'true', initial
    assert initial['hasDetails'] is False, initial

    browser.click('[data-log-level="-1"]')
    browser.wait.until(lambda _: '-1' in levels()['selected'])
    assert set(levels()['selected']) == {'-1', '2', '3', '4', '5'}, levels()

    browser.click('[data-log-level="all"]')
    browser.wait.until(lambda _: len(levels()['selected']) == 7)
    assert levels()['allPartial'] == 'false', levels()

    browser.click('[data-log-level="all"]')
    browser.wait.until(lambda _: levels()['selected'] == [])
    assert levels()['allPartial'] == 'false', levels()


@pytest.mark.browser
def test_log_toolbar_controls_share_segmented_style(browser):
    driver = browser.driver
    set_viewport(browser, 1440, 900)
    browser.click('[data-page="logs"]')
    browser.wait.until(lambda _: browser.find('#logs').is_displayed())

    def controls():
        return driver.execute_script("""
            return ['#log-level-filter', '#log-view-switch',
                    '#log-message-mode', '.output-toggle'].map((selector) => {
              const node = document.querySelector(selector);
              const selected = node.querySelector('button[aria-pressed="true"], button.active');
              const indicator = getComputedStyle(node, '::before');
              const usesIndicator = node.classList.contains('has-seg-indicator') &&
                indicator.opacity !== '0' && indicator.opacity !== '';
              return {
                selector,
                height: node.getBoundingClientRect().height,
                radius: getComputedStyle(node).borderRadius,
                selectedBackground: usesIndicator
                  ? indicator.backgroundColor
                  : (selected ? getComputedStyle(selected).backgroundColor : null),
              };
            });
        """)

    desktop = controls()
    desktop_heights = {round(item['height'], 1) for item in desktop}
    assert len(desktop_heights) == 1, desktop
    assert {item['radius'] for item in desktop} == {'5px'}, desktop
    assert len({item['selectedBackground'] for item in desktop}) == 1, desktop

    counter = driver.execute_script("""
        const node = document.querySelector('.output-status');
        return {
          height: node.getBoundingClientRect().height,
          radius: getComputedStyle(node).borderRadius,
        };
    """)
    assert round(counter['height'], 1) == next(iter(desktop_heights)), counter
    assert counter['radius'] == '5px', counter

    set_viewport(browser, 390, 844, mobile_device=True)
    mobile = controls()
    mobile_heights = {round(item['height'], 1) for item in mobile}
    assert mobile_heights == desktop_heights, mobile
    assert max(mobile_heights) <= 36, mobile
    mobile_counter = driver.execute_script(
        "return document.querySelector('.output-status').getBoundingClientRect().height")
    assert round(mobile_counter, 1) == next(iter(mobile_heights)), mobile_counter
    bottoms = driver.execute_script("""
        return ['#log-view-switch', '#log-message-mode', '.output-toggle']
          .map((selector) => document.querySelector(selector).getBoundingClientRect().bottom);
    """)
    assert len({round(bottom, 1) for bottom in bottoms}) == 1, bottoms
    set_viewport(browser, 1440, 900)


@pytest.mark.browser
def test_segmented_controls_share_sliding_indicator_across_themes(browser):
    driver = browser.driver
    driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
        'features': [{'name': 'prefers-reduced-motion', 'value': 'no-preference'}],
    })
    browser.host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', snapshot=statistics_snapshot,
        process_tree_snapshot=process_tree_snapshot,
        process_detail_snapshot=process_detail_snapshot)

    def indicator(selector):
        return driver.execute_script("""
            const group = document.querySelector(arguments[0]);
            const active = group.querySelector(
              'button.active, button[aria-pressed="true"], button[aria-selected="true"]');
            const before = getComputedStyle(group, '::before');
            const activeStyle = getComputedStyle(active);
            const groupRect = group.getBoundingClientRect();
            const activeRect = active.getBoundingClientRect();
            const segX = parseFloat(group.style.getPropertyValue('--seg-x'));
            const segSx = parseFloat(group.style.getPropertyValue('--seg-sx'));
            return {
              hasIndicator: group.classList.contains('has-seg-indicator'),
              segX,
              activeBackground: activeStyle.backgroundColor,
              activeBackgroundImage: activeStyle.backgroundImage,
              activeShadow: activeStyle.boxShadow,
              beforeContent: before.content,
              beforeBackground: before.backgroundColor,
              beforeBackgroundImage: before.backgroundImage,
              beforeShadow: before.boxShadow,
              beforeOpacity: before.opacity,
              beforeTransition: before.transitionProperty,
              beforeDuration: before.transitionDuration,
              leftDelta: Math.abs(
                groupRect.left + parseFloat(getComputedStyle(group).borderLeftWidth) + segX - activeRect.left),
              widthDelta: Math.abs(segSx * 100 - activeRect.width),
            };
        """, selector)

    def assert_indicator(selector):
        data = indicator(selector)
        assert data['hasIndicator'], (selector, data)
        assert data['activeBackground'] == 'rgba(0, 0, 0, 0)', (selector, data)
        assert data['activeBackgroundImage'] == 'none', (selector, data)
        assert data['activeShadow'] == 'none', (selector, data)
        assert data['beforeContent'] not in ('none', 'normal', ''), (selector, data)
        assert data['beforeOpacity'] == '1', (selector, data)
        assert (data['beforeBackground'] != 'rgba(0, 0, 0, 0)'
                or data['beforeBackgroundImage'] != 'none'), (selector, data)
        assert 'transform' in data['beforeTransition'], (selector, data)
        assert data['leftDelta'] < 1 and data['widthDelta'] < 1, (selector, data)
        return data

    browser.click('[data-page="plugins"]')
    browser.wait.until(lambda _: driver.execute_script("return state.page === 'plugins'"))
    tabs = assert_indicator('.plugin-tabs')
    assert tabs['beforeDuration'] != '0s', tabs
    browser.click('#manage-plugin-files')
    browser.wait.until(lambda _: driver.execute_script(
        "return state.pluginTab === 'files' && "
        "document.querySelector('#manage-plugin-files').classList.contains('active')"))
    assert assert_indicator('.plugin-tabs')['segX'] != tabs['segX']

    browser.click('[data-page="performance"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return state.page === 'performance' && !document.getElementById('performance-content').hidden"))
    window_switch = assert_indicator('#performance-window-switch')
    browser.click('#performance-window-switch [data-performance-window="5m"]')
    browser.wait.until(lambda _: driver.execute_script("return state.performanceWindow === '5m'"))
    assert driver.execute_script(
        "return document.querySelector('#performance-window-switch [data-performance-window=\"5m\"]')"
        ".classList.contains('active')")
    assert assert_indicator('#performance-window-switch')['segX'] != window_switch['segX']

    browser.click('[data-page="logs"]')
    browser.wait.until(lambda _: driver.execute_script("return state.page === 'logs'"))
    log_view = assert_indicator('#log-view-switch')
    assert_indicator('#log-message-mode')
    browser.click('[data-log-view="text"]')
    browser.wait.until(lambda _: driver.execute_script("return state.logViewMode === 'text'"))
    assert assert_indicator('#log-view-switch')['segX'] != log_view['segX']

    browser.click('[data-page="themes"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return state.page === 'themes' && document.querySelector('#theme-mode-switch .active')"))
    assert_indicator('#theme-mode-switch')
    for theme_id in ('classic', 'console', 'dashboard', 'dense-ai', 'dense-ai-plus', 'fluent',
                     'metro', 'olivos-avant-garde', 'olivos-neo-brutalism', 'olivos-tech',
                     'prts', 'tactical-terminal', 'golden-strawberry', 'delicious-fruit',
                     'lanota', 'arcaea'):
        driver.execute_script("OlivOSThemes.apply(arguments[0])", theme_id)
        browser.wait.until(lambda _, theme_id=theme_id: driver.execute_script(
            "return document.documentElement.dataset.themeId === arguments[0]", theme_id))
        browser.wait.until(lambda _: driver.execute_script("""
            const group = document.querySelector('#theme-mode-switch');
            const active = group.querySelector('button.active');
            return group.classList.contains('has-seg-indicator') && active
              && getComputedStyle(active).backgroundColor === 'rgba(0, 0, 0, 0)';
        """))
        driver.execute_async_script(
            "const done = arguments[0]; requestAnimationFrame(() => requestAnimationFrame(done));")
        data = assert_indicator('#theme-mode-switch')
        if theme_id == 'dense-ai-plus':
            assert '-2px' not in data['beforeShadow'], data
    driver.execute_script("OlivOSThemes.apply('classic')")


@pytest.mark.browser
def test_reload_plugin_callout_layout_on_desktop_and_mobile(browser):
    driver = browser.driver
    browser.open_sidebar()
    browser.click('[data-page="plugins"]')
    browser.wait.until(lambda _: driver.execute_script("return state.page === 'plugins'"))
    # 等进入插件页触发的 loadOpkFiles() 完成，避免晚到的空清单响应把 #plugin-files-pending 重新隐藏。
    browser.wait.until(lambda _: driver.execute_script("return Boolean(state.opk.inventory)"))
    driver.execute_script("""
        state.opk.inventory = { reload_required: true };
        renderMarketAlertBanner();
        document.getElementById('plugin-files-pending').hidden = false;
    """)
    for width, height, mobile in ((1024, 900, False), (390, 844, True)):
        set_viewport(browser, width, height, mobile_device=mobile)
        for tab, pane, selector in (
            ('market', 'plugin-pane-market', '#market-alert-banner'),
            ('files', 'plugin-pane-files', '#plugin-files-pending'),
        ):
            driver.execute_script("applyPluginTabUi(arguments[0])", tab)
            metrics = driver.execute_script("""
                const pane = document.getElementById(arguments[0]);
                const callout = document.querySelector(arguments[1]);
                const button = callout.querySelector('button');
                const strong = callout.querySelector('strong');
                const style = getComputedStyle(callout);
                const cr = callout.getBoundingClientRect();
                const br = button.getBoundingClientRect();
                const sr = strong.getBoundingClientRect();
                const scroll = document.getElementById('page-scroll');
                return {
                  padding: style.padding,
                  radius: style.borderTopLeftRadius,
                  borderWidths: [
                    style.borderTopWidth, style.borderRightWidth,
                    style.borderBottomWidth, style.borderLeftWidth,
                  ],
                  paneVisible: !pane.hidden,
                  calloutInside: cr.left >= 0 && cr.right <= innerWidth + 1,
                  buttonInside: br.left >= cr.left && br.right <= cr.right - 1
                    && br.top >= cr.top && br.bottom <= cr.bottom,
                  textInside: sr.left >= cr.left + 1,
                  overflow: scroll.scrollWidth - scroll.clientWidth,
                };
            """, pane, selector)
            assert metrics['padding'] == '14px 16px', (width, tab, metrics)
            assert metrics['radius'] != '0px', (width, tab, metrics)
            assert metrics['borderWidths'] == ['1px', '1px', '1px', '1px'], (width, tab, metrics)
            assert metrics['paneVisible'] and metrics['calloutInside'], (width, tab, metrics)
            assert metrics['buttonInside'] and metrics['textInside'], (width, tab, metrics)
            assert metrics['overflow'] <= 1, (width, tab, metrics)


@pytest.mark.browser
def test_terminal_toolbar_reuses_output_controls(browser):
    driver = browser.driver
    host = browser.host
    bot = OlivOS.API.bot_info_T(id=34567, platform_sdk='terminal_link',
                                platform_platform='terminal', platform_model='default')
    with host.lock:
        host.accounts[bot.hash] = bot
        host.terminals[('virtual_terminal', bot.hash)] = {}

    browser.click('[data-page="terminals"]')
    browser.wait.until(lambda _: browser.find('#terminals').is_displayed())
    browser.wait.until(lambda _: browser.find('#terminal-content').is_displayed())

    metrics = driver.execute_script("""
        const toolbar = document.querySelector('#terminals .output-toolbar');
        const toggle = toolbar.querySelector('.output-toggle');
        const status = toolbar.querySelector('.output-status');
        const view = document.getElementById('terminal-view-switch');
        const scroll = document.getElementById('terminal-scroll');
        const form = document.getElementById('terminal-form');
        const picker = document.getElementById('terminal-picker');
        return {
          pickerVisible: !picker.hidden,
          pickerExpanded: picker.getAttribute('aria-expanded'),
          pickerLabel: document.getElementById('terminal-picker-current').textContent,
          toggleTag: scroll.tagName,
          togglePressed: scroll.getAttribute('aria-pressed'),
          toggleHeight: toggle.getBoundingClientRect().height,
          statusHeight: status.getBoundingClientRect().height,
          viewHeight: view.getBoundingClientRect().height,
          viewRadius: getComputedStyle(view).borderRadius,
          inputHeight: form.querySelector('#terminal-input').getBoundingClientRect().height,
          optionsHeight: form.querySelector('#terminal-options > summary').getBoundingClientRect().height,
          sendHeight: form.querySelector('button[type="submit"]').getBoundingClientRect().height,
          textPressed: view.querySelector('[data-terminal-view="text"]')
            .getAttribute('aria-pressed'),
          bubblesPressed: view.querySelector('[data-terminal-view="bubbles"]')
            .getAttribute('aria-pressed'),
          hasCheckbox: Boolean(toolbar.querySelector('input[type="checkbox"]')),
          stateText: document.getElementById('terminal-state').textContent,
        };
    """)
    assert metrics['toggleTag'] == 'BUTTON', metrics
    assert metrics['togglePressed'] == 'true', metrics
    for key in ('toggleHeight', 'statusHeight', 'viewHeight'):
        assert abs(metrics[key] - 34) <= 1, metrics
    assert metrics['viewRadius'] == '5px', metrics
    assert metrics['textPressed'] == 'false', metrics
    assert metrics['bubblesPressed'] == 'true', metrics
    assert metrics['hasCheckbox'] is False, metrics
    assert metrics['stateText'], metrics
    assert metrics['pickerVisible'] is True, metrics
    assert metrics['pickerExpanded'] == 'false', metrics
    assert metrics['pickerLabel'] == '虚拟终端 · 34567', metrics
    assert abs(metrics['inputHeight'] - metrics['optionsHeight']) <= 1, metrics
    assert abs(metrics['sendHeight'] - metrics['optionsHeight']) <= 1, metrics
    order = driver.execute_script("""
        const view = document.getElementById('terminal-view-switch');
        const toggle = document.querySelector('#terminal-content .output-toolbar .output-toggle');
        return {
          first: view.querySelector('[data-terminal-view]').dataset.terminalView,
          logSwitchAfter: view.nextElementSibling?.id === 'terminal-log-view-switch',
          beforeToggle: Boolean(
            view.compareDocumentPosition(toggle) & Node.DOCUMENT_POSITION_FOLLOWING),
        };
    """)
    assert order == {
        'first': 'bubbles', 'logSwitchAfter': True, 'beforeToggle': True,
    }, order

    options = driver.execute_script("""
        const options = document.getElementById('terminal-options');
        const send = document.querySelector('#terminal-form button[type="submit"]');
        return {
          nextSibling: options.nextElementSibling === send,
          summary: options.querySelector('summary').textContent,
          fieldsVisible: !document.getElementById('virtual-options-fields').hidden,
          emptyVisible: !document.getElementById('terminal-options-empty').hidden,
          outputHeight: document.getElementById('terminal-output').getBoundingClientRect().height,
        };
    """)
    assert options['nextSibling'] is True, options
    assert options['summary'] == '配置', options
    assert options['fieldsVisible'] is True, options
    assert options['emptyVisible'] is False, options
    opened_height = driver.execute_script("""
        document.getElementById('terminal-options').open = true;
        return document.getElementById('terminal-output').getBoundingClientRect().height;
    """)
    assert abs(opened_height - options['outputHeight']) <= 1, (options, opened_height)
    assert driver.execute_script("""
        const panel = document.querySelector('.terminal-options-panel').getBoundingClientRect();
        return panel.top >= 0 && panel.bottom <= innerHeight + 0.5;
    """), '配置面板超出视口'
    driver.execute_script("document.getElementById('terminal-options').open = false;")

    driver.execute_script("""
        state.selected.model = 'napcat';
        state.terminalViewMode = terminalViewModeFor(state.selected);
        updateTerminalViewControl();
        updateTerminalOptions(state.selected);
    """)
    fallback = driver.execute_script("""
        return {
          fields: document.getElementById('virtual-options-fields').hidden,
          empty: document.getElementById('terminal-options-empty').hidden,
          bubblesHidden: document.getElementById('terminal-view-switch').hidden,
          cardsVisible: !document.getElementById('terminal-log-view-switch').hidden,
          cardsPressed: document.querySelector(
            '#terminal-log-view-switch [data-terminal-view="cards"]').getAttribute('aria-pressed'),
          textPressed: document.querySelector(
            '#terminal-log-view-switch [data-terminal-view="text"]').getAttribute('aria-pressed'),
          countVisible: !document.getElementById('terminal-count-wrap').hidden,
        };
    """)
    assert fallback == {
        'fields': True, 'empty': False, 'bubblesHidden': True, 'cardsVisible': True,
        'cardsPressed': 'true', 'textPressed': 'false', 'countVisible': True,
    }, fallback
    driver.execute_script("""
        closeStream('terminal');
        state.terminalLogs = [
          {name: 'NapCat', time: 1764892800, text: 'terminal card line'},
          {name: '', time: 1764892801,
           text: '[NapCat] - [2026/12/5 15:19:39] - raw terminal line'},
        ];
        renderTerminalLogs();
    """)
    log_cards = driver.find_elements('css selector', '#terminal-output .log-card')
    assert len(log_cards) == 2
    log_card = driver.execute_script("""
        const cards = [...document.querySelectorAll('#terminal-output .log-card')];
        return {
          label: cards[0].querySelector('.log-card-level').textContent,
          text: cards[0].querySelector('.log-card-message').textContent,
          datetime: cards[0].querySelector('.log-card-time').getAttribute('datetime'),
          rawText: cards[1].querySelector('.log-card-message').textContent,
          rawLabels: cards[1].querySelectorAll('.log-card-level').length,
          rawTags: [...cards[1].querySelectorAll('.log-card-tag')]
            .map((item) => [item.textContent, item.dataset.kind]),
          rawTimes: cards[1].querySelectorAll('.log-card-time').length,
          count: document.getElementById('terminal-count').textContent,
          bubbles: document.querySelectorAll('#terminal-output .output-bubble').length,
        };
    """)
    assert log_card['label'] == 'NapCat', log_card
    assert log_card['text'] == 'terminal card line', log_card
    assert log_card['datetime'], log_card
    assert log_card['rawText'] == 'raw terminal line', log_card
    assert log_card['rawLabels'] == 0, log_card
    assert log_card['rawTags'] == [
        ['NapCat', 'bracket'], ['2026/12/5 15:19:39', 'bracket'],
    ], log_card
    assert log_card['rawTimes'] == 1, log_card
    assert log_card['count'] == '2 / 500 条', log_card
    assert log_card['bubbles'] == 0, log_card

    browser.click('#terminal-log-view-switch [data-terminal-view="text"]')
    browser.wait.until(lambda _: driver.execute_script('return state.terminalViewMode') == 'text')
    assert len(driver.find_elements('css selector', '#terminal-output .log-line')) == 2
    assert not driver.find_elements('css selector', '#terminal-output .log-card')
    browser.click('#terminal-log-view-switch [data-terminal-view="cards"]')
    browser.wait.until(lambda _: driver.execute_script('return state.terminalViewMode') == 'cards')

    driver.execute_script("""
        state.selected.model = 'virtual_terminal';
        state.terminalViewMode = terminalViewModeFor(state.selected);
        updateTerminalViewControl();
        updateTerminalOptions(state.selected);
    """)

    driver.execute_script("""
        closeStream('terminal');
        state.terminalLogs = Array.from({length: 60}, (_, index) => ({
          name: 'NapCat', time: 1764892800 + index,
          text: `terminal line ${index} ` + 'x'.repeat(80),
        }));
        renderTerminalLogs();
    """)
    assert driver.execute_script('return state.terminalViewMode') == 'bubbles'
    bubbles = driver.find_elements('css selector', '#terminal-output .output-bubble')
    assert len(bubbles) == 60
    assert not driver.find_elements('css selector', '#terminal-output .log-line')
    assert not driver.find_elements('css selector', '#terminal-output .log-card')
    first = driver.execute_script("""
        const bubble = document.querySelector('#terminal-output .output-bubble');
        return {
          name: bubble.querySelector('.output-bubble-name').textContent,
          datetime: bubble.querySelector('.output-bubble-time').getAttribute('datetime'),
          text: bubble.querySelector('.output-bubble-text').textContent,
        };
    """)
    assert first['name'] == 'NapCat', first
    assert first['datetime'], first
    assert 'terminal line 0' in first['text'], first

    browser.click('#terminal-scroll')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('terminal-scroll').getAttribute('aria-pressed')") == 'false')
    driver.execute_script("document.getElementById('terminal-output').scrollTop = 0")
    driver.execute_script('renderTerminalLogs()')
    assert driver.execute_script(
        "return document.getElementById('terminal-output').scrollTop") <= 1

    def self_flags():
        return driver.execute_script("""
            return [...document.querySelectorAll('#terminal-output .output-bubble')]
              .map((node) => node.classList.contains('output-bubble-self'));
        """)

    driver.execute_script("""
        state.terminalLogs = [
          {name: '甲', time: 1764892800, user_id: '88888888', text: 'self one'},
          {name: '乙', time: 1764892801, user_id: '99999999', text: '[A] - <B> - other'},
          {name: 'BOT', time: 1764892802, text: 'bot'},
        ];
        renderTerminalLogs();
    """)
    assert self_flags() == [True, False, False], self_flags()
    geometry = driver.execute_script("""
        const output = document.getElementById('terminal-output');
        const bubbles = [...output.querySelectorAll('.output-bubble')];
        const selfBubble = output.querySelector('.output-bubble-self');
        const contentRight = output.getBoundingClientRect().right -
          parseFloat(getComputedStyle(output).paddingRight);
        return {
          available: output.clientWidth,
          widths: bubbles.map((node) => node.getBoundingClientRect().width),
          selfRight: selfBubble.getBoundingClientRect().right,
          contentRight,
          bubbleTags: [...bubbles[1].querySelectorAll('.output-bubble-tag')]
            .map((node) => [node.textContent, node.dataset.kind]),
          bubbleText: bubbles[1].querySelector('.output-bubble-text').textContent,
        };
    """)
    assert max(geometry['widths']) < geometry['available'] * 0.5, geometry
    assert abs(geometry['selfRight'] - geometry['contentRight']) <= 1, geometry
    assert geometry['bubbleTags'] == [['A', 'bracket'], ['B', 'angle']], geometry
    assert geometry['bubbleText'] == 'other', geometry
    driver.execute_script("""
        const field = document.getElementById('virtual-user');
        field.value = '99999999';
        field.dispatchEvent(new Event('input', {bubbles: true}));
    """)
    assert self_flags() == [False, True, False], self_flags()
    driver.execute_script("""
        const field = document.getElementById('virtual-user');
        field.value = '88888888';
        field.dispatchEvent(new Event('input', {bubbles: true}));
    """)
    assert self_flags() == [True, False, False], self_flags()

    browser.click('#terminal-view-switch [data-terminal-view="text"]')
    browser.wait.until(lambda _: driver.execute_script('return state.terminalViewMode') == 'text')
    assert len(driver.find_elements('css selector', '#terminal-output .log-line')) == 3
    assert not driver.find_elements('css selector', '#terminal-output .output-bubble')
    assert driver.execute_script(
        "return localStorage.getItem('olivos.webui.terminalView')") == 'text'

    browser.click('#terminal-view-switch [data-terminal-view="bubbles"]')
    browser.wait.until(lambda _: driver.execute_script('return state.terminalViewMode') == 'bubbles')
    assert len(driver.find_elements('css selector', '#terminal-output .output-bubble')) == 3
    assert not driver.find_elements('css selector', '#terminal-output .log-line')
    assert driver.execute_script(
        "return localStorage.getItem('olivos.webui.terminalView')") == 'bubbles'

    browser.click('#terminal-scroll')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('terminal-scroll').getAttribute('aria-pressed')") == 'true')

    for width, height in ((1440, 900), (1440, 680), (1440, 520), (800, 720),
                          (390, 844), (390, 560), (320, 640), (320, 480)):
        set_viewport(browser, width, height, mobile_device=width <= 800)
        geometry = driver.execute_script("""
            const main = document.getElementById('page-scroll');
            const mainStyle = getComputedStyle(main);
            const pageStyle = getComputedStyle(document.querySelector('#page-scroll > .page:not([hidden])'));
            const output = document.getElementById('terminal-output');
            const form = document.getElementById('terminal-form');
            const rect = output.getBoundingClientRect();
            const formRect = form.getBoundingClientRect();
            return {
              rightGap: innerWidth - rect.right,
              formBottomGap: innerHeight - formRect.bottom,
              inlinePadding: parseFloat(mainStyle.paddingRight) + parseFloat(pageStyle.marginRight),
              blockPadding: parseFloat(mainStyle.paddingBottom),
              height: rect.height,
              scrollWidth: document.documentElement.scrollWidth,
              mainOverflow: main.scrollHeight - main.clientHeight,
              formBelowOutput: formRect.top >= rect.bottom - 1,
            };
        """)
        label = f'{width}x{height}'
        assert abs(geometry['rightGap'] - geometry['inlinePadding']) <= 1, (label, geometry)
        assert abs(geometry['formBottomGap'] - geometry['blockPadding']) <= 1, (label, geometry)
        assert geometry['height'] > 100, (label, geometry)
        assert geometry['scrollWidth'] <= width + 1, (label, geometry)
        assert geometry['mainOverflow'] <= 1, (label, geometry)
        assert geometry['formBelowOutput'] is True, (label, geometry)
    set_viewport(browser, 1440, 900)


@pytest.mark.browser
def test_terminal_picker_uses_drawer_for_many_terminals(browser):
    driver = browser.driver
    before = driver.execute_script(
        "return performance.getEntriesByName(new URL('/api/terminals', location.href).href).length")
    browser.click('[data-page="terminals"]')
    browser.wait.until(lambda _: browser.find('#terminal-empty').is_displayed())
    # 等进入终端页触发的 GET /api/terminals 完成，避免晚到的空列表覆盖注入的终端。
    browser.wait.until(lambda _: driver.execute_script('''
        const entries = performance.getEntriesByName(new URL('/api/terminals', location.href).href);
        return entries.length > arguments[0] && entries.at(-1).responseEnd > 0;
    ''', before))
    driver.execute_script("""
        state.terminals = Array.from({length: 6}, (_, index) => ({
          model: 'napcat', id: String(100000 + index), hash: 'fake' + index,
        }));
        state.selected = state.terminals[0];
        renderTerminals();
    """)

    layout = driver.execute_script("""
        const items = [...document.querySelectorAll('#terminal-drawer-list [role="option"]')];
        return {
          pickerHidden: document.getElementById('terminal-picker').hidden,
          current: document.getElementById('terminal-picker-current').textContent,
          items: items.map((node) => node.textContent),
          selected: items.filter((node) => node.getAttribute('aria-selected') === 'true').length,
        };
    """)
    assert layout['pickerHidden'] is False, layout
    assert layout['current'] == 'NapCat · 100000', layout
    assert layout['items'] == [f'NapCat · {100000 + index}' for index in range(6)], layout
    assert layout['selected'] == 1, layout

    browser.click('#terminal-picker')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('terminal-drawer').dataset.open === 'true'"))
    drawer = driver.execute_script("""
        const close = getComputedStyle(document.getElementById('terminal-drawer-close'));
        const selected = document.querySelector('#terminal-drawer-list [aria-selected="true"]');
        const selectedStyle = getComputedStyle(selected);
        return {
          expanded: document.getElementById('terminal-picker').getAttribute('aria-expanded'),
          role: document.getElementById('terminal-drawer').getAttribute('role'),
          modal: document.getElementById('terminal-drawer').getAttribute('aria-modal'),
          listVisible: document.getElementById('terminal-drawer-list').checkVisibility(),
          closeSize: [close.width, close.height],
          closeBackground: close.backgroundColor,
          selectedRadius: selectedStyle.borderRadius,
          selectedShadow: selectedStyle.boxShadow,
        };
    """)
    assert drawer == {
        'expanded': 'true', 'role': 'dialog', 'modal': 'true', 'listVisible': True,
        'closeSize': ['44px', '44px'], 'closeBackground': 'rgba(0, 0, 0, 0)',
        'selectedRadius': '8px', 'selectedShadow': 'none',
    }, drawer

    time.sleep(0.3)
    styles = driver.execute_script("""
        return [arguments[0], arguments[1]].map((selector) => {
          const node = document.querySelector(selector);
          const style = getComputedStyle(node);
          const indicator = getComputedStyle(node, '::before');
          return {
            background: style.backgroundColor,
            border: style.borderColor,
            shadow: style.boxShadow,
            indicatorWidth: indicator.width,
            indicatorRadius: indicator.borderRadius,
            indicatorColor: indicator.backgroundColor,
          };
        });
    """, '#terminal-drawer-list button[aria-selected="true"]', '#navigation button.active')
    assert styles[0] == styles[1], styles
    backgrounds = driver.execute_script("""
        return [arguments[0], arguments[1], arguments[2]].map((selector) =>
          getComputedStyle(document.querySelector(selector)).backgroundColor);
    """, '#terminal-picker', '#terminal-drawer', '#sidebar')
    assert backgrounds[0] == backgrounds[1] == backgrounds[2], backgrounds

    browser.click('#terminal-drawer-backdrop')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('terminal-drawer').hidden"))

    browser.click('#terminal-picker')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('terminal-drawer').dataset.open === 'true'"))
    driver.execute_script(
        "document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}))")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('terminal-drawer').hidden"))


def install_log_lines(driver, lines):
    """停掉日志流后注入固定日志，避免后台推送和异步历史回放干扰断言。

    ``logGeneration`` 是 openLogs() 的取消令牌：页面切换后仍在途的 /api/logs
    响应会晚到并覆盖 state.logs（CI 慢速环境下尤其明显），这里主动递增让它失效。
    """
    driver.execute_script("""
        logGeneration += 1;
        closeStream('logs');
        state.logs = arguments[0];
        renderLogs();
    """, lines)


@pytest.mark.browser
def test_log_cards_keep_equal_insets_at_narrow_width(browser):
    driver = browser.driver
    set_viewport(browser, 200, 844, mobile_device=True)
    driver.execute_script("localStorage.removeItem('olivos.webui.logView')")
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.open_sidebar()
    browser.click('[data-page="logs"]')
    browser.wait.until(lambda _: browser.find('#logs').is_displayed())
    driver.execute_script("setSidebarOpen(false)")
    browser.wait.until(lambda _: driver.execute_script('return !state.sidebarOpen'))
    time.sleep(0.4)
    install_log_lines(driver, [
        {'level': 2, 'time': 1764892800, 'text': '[INFO] info line',
         'op_text': '[INFO] info line', 'cq_text': '[INFO] info line'},
        {'level': 3, 'time': 1764892860, 'text': '[WARN] warn line',
         'op_text': '[WARN] warn line', 'cq_text': '[WARN] warn line'},
    ])

    def metrics():
        return driver.execute_script("""
            const output = document.getElementById('log-output');
            const card = output.querySelector('.log-card');
            const level = card.querySelector('.log-card-level');
            const times = card.querySelector('.log-card-times');
            const outputRect = output.getBoundingClientRect();
            const cardRect = card.getBoundingClientRect();
            return {
              leftGap: cardRect.left - outputRect.left,
              rightGap: outputRect.right - cardRect.right,
              levelLeft: level.getBoundingClientRect().left,
              levelRight: level.getBoundingClientRect().right,
              cardLeft: cardRect.left,
              timesRight: times.getBoundingClientRect().right,
              cardRight: cardRect.right,
              levelInset: level.getBoundingClientRect().left - cardRect.left,
              timeInset: cardRect.right - times.getBoundingClientRect().right,
              cardScrollWidth: card.scrollWidth,
              cardClientWidth: card.clientWidth,
            };
        """)

    for width in (1200, 200, 100):
        set_viewport(browser, width, 844, mobile_device=True)
        time.sleep(0.2)
        current = metrics()
        assert abs(current['leftGap'] - current['rightGap']) <= 0.5, (width, current)
        assert current['levelLeft'] >= current['cardLeft'] - 0.5, (width, current)
        assert current['levelRight'] <= current['cardRight'] + 0.5, (width, current)
        assert current['timesRight'] <= current['cardRight'] + 0.5, (width, current)
        assert abs(current['levelInset'] - current['timeInset']) <= 0.5, (width, current)
        assert current['cardScrollWidth'] <= current['cardClientWidth'] + 1, (width, current)


@pytest.mark.browser
def test_log_view_switch_defaults_to_cards_and_persists(browser):
    driver = browser.driver
    driver.execute_script("localStorage.removeItem('olivos.webui.logView')")
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.click('[data-page="logs"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'logs')
    browser.wait.until(lambda _: browser.find('#logs').is_displayed())

    assert driver.execute_script('return state.logViewMode') == 'cards'
    assert browser.attribute('#log-view-switch [data-log-view="cards"]', 'aria-pressed') == 'true'
    assert browser.attribute('#log-view-switch [data-log-view="text"]', 'aria-pressed') == 'false'

    install_log_lines(driver, [
        {'level': 2, 'time': 1764892800, 'text': 'plain info',
         'op_text': 'OP info', 'cq_text': 'CQ info'},
        {'level': 4, 'time': 1764892860, 'text': 'plain error',
         'op_text': 'OP error', 'cq_text': 'CQ error'},
    ])
    cards = driver.find_elements('css selector', '#log-output .log-card')
    assert len(cards) == 2
    assert [card.get_attribute('data-level') for card in cards] == ['2', '4']
    assert [card.find_element('css selector', '.log-card-level').text for card in cards] == ['INFO', 'ERROR']
    assert [card.find_element('css selector', '.log-card-message').text for card in cards] == ['OP info', 'OP error']
    assert all(card.find_element('css selector', '.log-card-time').get_attribute('datetime')
               for card in cards)
    assert not driver.find_elements('css selector', '#log-output .log-line')

    def card_layout():
        return driver.execute_script("""
            const card = document.querySelector('#log-output .log-card');
            const level = card.querySelector('.log-card-level').getBoundingClientRect();
            const message = card.querySelector('.log-card-message').getBoundingClientRect();
            const time = card.querySelector('.log-card-time').getBoundingClientRect();
            const errorCard = document.querySelector('#log-output .log-card[data-level="4"]');
            const errorLevel = getComputedStyle(
              errorCard.querySelector('.log-card-level')).color;
            const errorMessage = getComputedStyle(
              errorCard.querySelector('.log-card-message')).color;
            const infoMessage = getComputedStyle(
              document.querySelector('#log-output .log-card[data-level="2"] .log-card-message')).color;
            const divider = getComputedStyle(card, '::before');
            return {
              inline: message.top < level.bottom && time.top < level.bottom,
              stacked: message.top >= level.bottom && message.top >= time.bottom,
              errorLevel,
              errorMessage,
              infoMessage,
              bodyText: getComputedStyle(document.body).color,
              dividerWidth: divider.borderTopWidth,
              dividerStyle: divider.borderTopStyle,
            };
        """)

    desktop = card_layout()
    assert desktop['inline'] is True, desktop
    assert desktop['errorMessage'] == desktop['errorLevel'], desktop
    assert desktop['infoMessage'] == desktop['bodyText'], desktop
    assert desktop['dividerWidth'] == '0px', desktop

    set_viewport(browser, 800, 720, mobile_device=True)
    mobile = card_layout()
    assert mobile['stacked'] is True, mobile
    assert (mobile['dividerWidth'], mobile['dividerStyle']) == ('1px', 'solid'), mobile
    set_viewport(browser, 1440, 900)

    browser.click('#log-view-switch [data-log-view="text"]')
    browser.wait.until(lambda _: driver.execute_script('return state.logViewMode') == 'text')
    assert driver.execute_script("return localStorage.getItem('olivos.webui.logView')") == 'text'
    assert browser.attribute('#log-view-switch [data-log-view="text"]', 'aria-pressed') == 'true'
    assert not driver.find_elements('css selector', '#log-output .log-card')
    assert len(driver.find_elements('css selector', '#log-output .log-line')) == 2

    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.click('[data-page="logs"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'logs')
    assert driver.execute_script('return state.logViewMode') == 'text'
    assert browser.attribute('#log-view-switch [data-log-view="text"]', 'aria-pressed') == 'true'
    driver.execute_script("localStorage.removeItem('olivos.webui.logView')")


@pytest.mark.browser
def test_log_cards_parse_prefixed_source_and_time(browser):
    driver = browser.driver
    driver.execute_script("localStorage.removeItem('olivos.webui.logView')")
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.click('[data-page="logs"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'logs')
    browser.wait.until(lambda _: browser.find('#logs').is_displayed())
    install_log_lines(driver, [{
        'level': 4,
        'time': 1764892800,
        'text': 'fallback',
        'op_text': '[NapCat] - [2026/12/5 15:19:39] - <group|1111111111111111> - plugin started',
        'cq_text': '[NapCat] - [2026/12/5 15:19:39] - <group|1111111111111111> - plugin started',
    }])
    card = driver.execute_script("""
        const node = document.querySelector('#log-output .log-card');
        const times = [...node.querySelectorAll('.log-card-time')];
        const tags = [...node.querySelectorAll('.log-card-tag')];
        const level = node.querySelector('.log-card-level');
        return {
          label: level.textContent,
          levelColor: getComputedStyle(level).color,
          tags: tags.map((item) => item.textContent),
          tagKinds: tags.map((item) => item.dataset.kind),
          tagColors: tags.map((item) => getComputedStyle(item).color),
          tagBorders: tags.map((item) => getComputedStyle(item).borderTopStyle),
          tagTruncated: tags.map((item) => item.scrollWidth > item.clientWidth + 1),
          message: node.querySelector('.log-card-message').textContent,
          times: times.map((item) => item.textContent),
          datetime: times.map((item) => item.getAttribute('datetime')).filter(Boolean).length,
        };
    """)
    assert card['label'] == 'ERROR', card
    assert card['tags'] == [
        'NapCat', '2026/12/5 15:19:39', 'group|1111111111111111',
    ], card
    assert card['tagTruncated'] == [False, False, False], card
    assert card['tagKinds'] == ['bracket', 'bracket', 'angle'], card
    assert card['tagBorders'] == ['solid', 'solid', 'solid'], card
    assert card['tagColors'][0] == card['levelColor'], card
    assert card['tagColors'][1] == card['levelColor'], card
    assert card['tagColors'][2] != card['levelColor'], card
    assert card['message'] == 'plugin started', card
    assert len(card['times']) == 1 and card['datetime'] == 1, card
    driver.execute_script("localStorage.removeItem('olivos.webui.logView')")


@pytest.mark.browser
def test_log_cards_follow_message_format_and_strip_ansi(browser):
    driver = browser.driver
    driver.execute_script("localStorage.removeItem('olivos.webui.logView')")
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.click('[data-page="logs"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'logs')
    browser.wait.until(lambda _: browser.find('#logs').is_displayed())

    install_log_lines(driver, [{
        'level': 4,
        'time': 1764892800,
        'text': 'fallback',
        'op_text': '\u001b[31mOP line\u001b[0m\nsecond',
        'cq_text': 'CQ line\nsecond',
    }])
    initial = driver.execute_script('return state.logMessageMode')
    message = driver.execute_script(
        "return document.querySelector('#log-output .log-card-message').textContent")
    assert message == ('CQ line\nsecond' if initial == 'cq' else 'OP line\nsecond')
    assert '\u001b' not in message

    target = 'cq' if initial == 'op' else 'op'
    browser.click(f'[data-log-format="{target}"]')
    browser.wait.until(lambda _: driver.execute_script('return state.logMessageMode') == target)
    message = driver.execute_script(
        "return document.querySelector('#log-output .log-card-message').textContent")
    assert message == ('CQ line\nsecond' if target == 'cq' else 'OP line\nsecond')

    browser.click(f'[data-log-format="{initial}"]')
    browser.wait.until(lambda _: driver.execute_script('return state.logMessageMode') == initial)


@pytest.mark.browser
def test_log_auto_scroll_toggle_preserves_position_when_off(browser):
    driver = browser.driver
    driver.execute_script("localStorage.removeItem('olivos.webui.logView')")
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.click('[data-page="logs"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'logs')
    browser.wait.until(lambda _: browser.find('#logs').is_displayed())

    install_log_lines(driver, [
        {'level': 2, 'time': 1764892800 + index, 'text': f'line {index}',
         'op_text': f'line {index} ' + 'x' * 120, 'cq_text': f'line {index}'}
        for index in range(80)
    ])

    def scroll_state():
        return driver.execute_script("""
            const output = document.getElementById('log-output');
            return {
              pressed: document.getElementById('log-scroll').getAttribute('aria-pressed'),
              top: output.scrollTop,
              max: output.scrollHeight - output.clientHeight,
            };
        """)

    browser.wait.until(lambda _: scroll_state()['max'] > 100)
    assert scroll_state()['pressed'] == 'true'
    assert scroll_state()['top'] >= scroll_state()['max'] - 2, scroll_state()

    browser.click('#log-scroll')
    browser.wait.until(lambda _: scroll_state()['pressed'] == 'false')
    driver.execute_script("document.getElementById('log-output').scrollTop = 0")
    driver.execute_script('renderLogs()')
    assert scroll_state()['top'] <= 1, scroll_state()

    browser.click('#log-view-switch [data-log-view="text"]')
    browser.wait.until(lambda _: driver.execute_script('return state.logViewMode') == 'text')
    assert len(driver.find_elements('css selector', '#log-output .log-line')) == 80
    assert scroll_state()['pressed'] == 'false'
    assert scroll_state()['top'] <= 1, scroll_state()

    browser.click('#log-scroll')
    browser.wait.until(lambda _: scroll_state()['pressed'] == 'true')
    browser.wait.until(lambda _: scroll_state()['top'] >= scroll_state()['max'] - 2)
    driver.execute_script("localStorage.removeItem('olivos.webui.logView')")


@pytest.mark.browser
def test_log_toolbar_and_cards_fit_mobile_width(browser):
    driver = browser.driver
    driver.execute_script("localStorage.removeItem('olivos.webui.logView')")
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    set_viewport(browser, 1440, 900)
    browser.click('[data-page="logs"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'logs')
    browser.wait.until(lambda _: browser.find('#logs').is_displayed())

    install_log_lines(driver, [
        {'level': 2, 'time': 1764892800, 'text': 'short',
         'op_text': 'short', 'cq_text': 'short'},
        {'level': 4, 'time': 1764892860, 'text': 'long',
         'op_text': '[NapCat] - [2026/12/5 15:19:39] - <group> - '
                    + 'https://example.com/' + 'segment/' * 60,
         'cq_text': 'long'},
    ])

    for width, height in ((800, 720), (390, 844), (320, 640)):
        set_viewport(browser, width, height, mobile_device=width <= 800)
        layout = driver.execute_script("""
            const output = document.getElementById('log-output');
            const outputRect = output.getBoundingClientRect();
            const controls = [
              '#log-level-filter', '#log-view-switch',
              '#log-message-mode button', '#log-scroll', '#log-count',
            ].map((selector) => {
              const rect = document.querySelector(selector).getBoundingClientRect();
              return {
                selector, left: rect.left, right: rect.right,
                top: rect.top, height: rect.height,
              };
            });
            const cards = [...output.querySelectorAll('.log-card')].map((card) => {
              const rect = card.getBoundingClientRect();
              return {left: rect.left, right: rect.right};
            });
            const levelSwitch = document.getElementById('log-level-filter');
            const cardNodes = [...output.querySelectorAll('.log-card')];
            const tagged = cardNodes[1];
            const meta = tagged.querySelector('.log-card-meta').getBoundingClientRect();
            const times = tagged.querySelector('.log-card-times').getBoundingClientRect();
            const taggedRect = tagged.getBoundingClientRect();
            const firstMeta = cardNodes[0].querySelector('.log-card-meta').getBoundingClientRect();
            const firstTimes = cardNodes[0].querySelector('.log-card-times').getBoundingClientRect();
            return {
              scrollWidth: document.documentElement.scrollWidth,
              innerWidth,
              outputLeft: outputRect.left,
              outputRight: outputRect.right,
              controls,
              cards,
              levelOverflow: levelSwitch.scrollWidth > levelSwitch.clientWidth,
              metaWithinCard: meta.left >= taggedRect.left - 0.5 &&
                meta.right <= taggedRect.right + 0.5,
              metaTimesSeparate: meta.right <= times.left + 1,
              singleLineHeader: Math.abs(firstMeta.top - firstTimes.top) <= 1,
              timesWithinCard: times.right <= taggedRect.right + 0.5,
            };
        """)
        label = f'{width}x{height}'
        assert layout['scrollWidth'] <= layout['innerWidth'] + 1, (label, layout)
        for control in layout['controls']:
            assert control['left'] >= -0.5, (label, control)
            assert control['right'] <= layout['innerWidth'] + 0.5, (label, control)
        for card in layout['cards']:
            assert card['left'] >= layout['outputLeft'] - 0.5, (label, card)
            assert card['right'] <= layout['outputRight'] + 0.5, (label, card)
        assert layout['metaWithinCard'] is True, (label, layout)
        assert layout['metaTimesSeparate'] is True, (label, layout)
        assert layout['singleLineHeader'] is True, (label, layout)
        assert layout['timesWithinCard'] is True, (label, layout)
        if width == 320:
            assert layout['levelOverflow'], (label, layout)
        if width <= 800:
            heights = {control['selector']: control['height'] for control in layout['controls']}
            assert 31.5 <= heights['#log-message-mode button'] <= 36, (label, heights)
            assert 31.5 <= heights['#log-scroll'] <= 36, (label, heights)

    set_viewport(browser, 1440, 900)
    driver.execute_script("localStorage.removeItem('olivos.webui.logView')")


@pytest.mark.browser
def test_log_card_stacks_message_for_narrow_desktop(browser):
    """956px 桌面窗口下正文应换成整行，而不是被标签和时间夹成细列。"""
    driver = browser.driver
    driver.execute_script("localStorage.removeItem('olivos.webui.logView')")
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    set_viewport(browser, 956, 850)
    browser.click('[data-page="logs"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'logs')
    browser.wait.until(lambda _: browser.find('#logs').is_displayed())

    install_log_lines(driver, [{
        'level': 2,
        'time': 1764892860,
        'text': '[qqGuild|102072875] - [unity] - group_message - '
                'Host(-) Group(61552CD0EC6519A8184636F346B76061) '
                'User[白](0B87F797EEF1EA6CE350F2C5CB36E089) : '
                '[OP:reply,id=REFIDX_Ltrpy5Z3eKmHxD9yVxRzJLbmJ47rCb] 逃过一小瓶',
    }])
    layout = driver.execute_script("""
        const card = document.querySelector('#log-output .log-card');
        const cardRect = card.getBoundingClientRect();
        const meta = card.querySelector('.log-card-meta').getBoundingClientRect();
        const message = card.querySelector('.log-card-message').getBoundingClientRect();
        const time = card.querySelector('.log-card-time').getBoundingClientRect();
        return {
          cardWidth: cardRect.width,
          cardHeight: cardRect.height,
          metaRight: meta.right,
          metaBottom: meta.bottom,
          messageTop: message.top,
          messageWidth: message.width,
          timeLeft: time.left,
          timeWidth: time.width,
          timeHeight: time.height,
          dividerWidth: getComputedStyle(card, '::before').borderTopWidth,
        };
    """)
    assert layout['messageTop'] >= layout['metaBottom'] - 0.5, layout
    assert layout['messageWidth'] >= layout['cardWidth'] * 0.8, layout
    assert layout['timeHeight'] <= 24, layout
    assert layout['timeWidth'] >= 100, layout
    assert layout['metaRight'] <= layout['timeLeft'] + 1, layout
    assert layout['cardHeight'] < 200, layout
    assert layout['dividerWidth'] == '1px', layout

    set_viewport(browser, 1440, 900)
    driver.execute_script("localStorage.removeItem('olivos.webui.logView')")


@pytest.mark.browser
def test_log_card_time_stays_single_line_with_long_tags(browser):
    """多个长标签不能把时间挤成竖排；正文应保持整行宽度。"""
    driver = browser.driver
    driver.execute_script("localStorage.removeItem('olivos.webui.logView')")
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    set_viewport(browser, 1440, 900)
    browser.click('[data-page="logs"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'logs')
    browser.wait.until(lambda _: browser.find('#logs').is_displayed())

    install_log_lines(driver, [{
        'level': 2,
        'time': 1764892860,
        'text': '[qqGuild|102072875] - [unity] - group_message - '
                'Host(-) Group(EB298437098EA00282377141F86DBB79) '
                'User[万年历](0A9B49B9A8E62568B8E79F3EFF7706D12) : 继续查了，退出',
    }])

    for width, height in ((800, 720), (471, 838), (390, 844), (320, 640)):
        set_viewport(browser, width, height, mobile_device=True)
        layout = driver.execute_script("""
            const card = document.querySelector('#log-output .log-card');
            const cardRect = card.getBoundingClientRect();
            const meta = card.querySelector('.log-card-meta').getBoundingClientRect();
            const message = card.querySelector('.log-card-message').getBoundingClientRect();
            const time = card.querySelector('.log-card-time');
            const timeRect = time.getBoundingClientRect();
            return {
              cardWidth: cardRect.width,
              metaRight: meta.right,
              messageWidth: message.width,
              timeLeft: timeRect.left,
              timeWidth: timeRect.width,
              timeHeight: timeRect.height,
              timeOverflow: time.scrollWidth > time.clientWidth + 1,
            };
        """)
        label = f'{width}x{height}'
        assert layout['timeHeight'] <= 24, (label, layout)
        assert layout['timeWidth'] >= 100, (label, layout)
        assert layout['timeOverflow'] is False, (label, layout)
        assert layout['metaRight'] <= layout['timeLeft'] + 1, (label, layout)
        assert layout['messageWidth'] >= layout['cardWidth'] * 0.8, (label, layout)

    set_viewport(browser, 1440, 900)
    driver.execute_script("localStorage.removeItem('olivos.webui.logView')")


@pytest.mark.browser
def test_log_output_keeps_bottom_gap_aligned_with_inline_padding(browser):
    # 宽窄屏下日志面板的底边距离都应与页面左右内边距一致，且不随视口高度或工具栏换行漂移。
    driver = browser.driver
    set_viewport(browser, 1440, 900)
    browser.click('[data-page="logs"]')
    browser.wait.until(lambda _: browser.find('#logs').is_displayed())

    for width, height in ((1440, 900), (1440, 680), (1024, 768), (801, 720),
                          (800, 720), (390, 844), (390, 640), (320, 640)):
        set_viewport(browser, width, height, mobile_device=width <= 800)
        geometry = driver.execute_script("""
            const main = document.getElementById('page-scroll');
            const mainStyle = getComputedStyle(main);
            const pageStyle = getComputedStyle(document.querySelector('#page-scroll > .page:not([hidden])'));
            const output = document.getElementById('log-output');
            const rect = output.getBoundingClientRect();
            return {
              rightGap: innerWidth - rect.right,
              bottomGap: innerHeight - rect.bottom,
              inlinePadding: parseFloat(mainStyle.paddingRight) + parseFloat(pageStyle.marginRight),
              blockPadding: parseFloat(mainStyle.paddingBottom),
              height: rect.height,
            };
        """)
        label = f'{width}x{height}'
        assert abs(geometry['rightGap'] - geometry['inlinePadding']) <= 1, (label, geometry)
        assert abs(geometry['bottomGap'] - geometry['blockPadding']) <= 1, (label, geometry)
        assert geometry['height'] > 250, (label, geometry)


@pytest.mark.browser
@pytest.mark.parametrize('width', [320, 1440])
def test_login_page_shows_version_beside_theme_toggle(browser, width):
    driver = browser.driver
    driver.execute_cdp_cmd('Emulation.setDeviceMetricsOverride', {
        'width': width, 'height': 844, 'deviceScaleFactor': 1, 'mobile': False})
    driver.execute_script('resetLogin()')
    browser.wait.until(lambda _: browser.find('#login').is_displayed())
    browser.wait.until(lambda _: browser.find('#login-version').is_displayed())
    browser.wait.until(lambda _: driver.execute_script(
        "return document.querySelector('[data-version-number]').textContent"
    ) == f'{OlivOS.infoAPI.OlivOS_Version}-src({OlivOS.infoAPI.OlivOS_SVN})')
    layout = driver.execute_script("""
        const row = document.querySelector('.login-theme-control');
        const version = document.getElementById('login-version');
        const slogan = version.querySelector('[data-version-slogan]');
        const theme = row.querySelector('[data-theme-toggle]');
        const rowRect = row.getBoundingClientRect();
        const versionRect = version.getBoundingClientRect();
        const themeRect = theme.getBoundingClientRect();
        return {
          slogan: slogan.textContent,
          versionLeft: Math.abs(versionRect.left - rowRect.left) < 1,
          themeRight: Math.abs(themeRect.right - rowRect.right) < 1,
          insideRow: versionRect.top >= rowRect.top - 1 && versionRect.bottom <= rowRect.bottom + 1,
          noOverflow: document.documentElement.scrollWidth <= innerWidth,
        };
    """)
    assert layout == {
        'slogan': OlivOS.infoAPI.OlivOS_Version_Slogan,
        'versionLeft': True,
        'themeRight': True,
        'insideRow': True,
        'noOverflow': True,
    }


@pytest.mark.browser
@pytest.mark.parametrize('width', [320, 1440])
def test_login_theme_row_keeps_language_toggle_left_when_version_unavailable(browser, width):
    driver = browser.driver
    driver.execute_cdp_cmd('Emulation.setDeviceMetricsOverride', {
        'width': width, 'height': 844, 'deviceScaleFactor': 1, 'mobile': False})
    driver.execute_script('resetLogin()')
    browser.wait.until(lambda _: browser.find('#login').is_displayed())
    layout = driver.execute_script("""
        const version = document.getElementById('login-version');
        version.hidden = true;
        const rowEl = document.querySelector('.login-theme-control');
        const row = rowEl.getBoundingClientRect();
        const lang = rowEl.querySelector('[data-language-toggle]').getBoundingClientRect();
        const theme = rowEl.querySelector('[data-theme-toggle]').getBoundingClientRect();
        version.hidden = false;
        return {
          langLeft: Math.abs(lang.left - row.left) < 1,
          themeRight: Math.abs(theme.right - row.right) < 1,
          noOverflow: document.documentElement.scrollWidth <= innerWidth,
        };
    """)
    assert layout == {'langLeft': True, 'themeRight': True, 'noOverflow': True}


@pytest.mark.browser
def test_account_dialog_custom_select_is_not_covered_by_modal(browser):
    from selenium.webdriver.common.by import By
    from selenium.webdriver.common.keys import Keys
    driver = browser.driver
    browser.click('[data-page="accounts"]')
    browser.wait.until(lambda _: browser.find('#accounts').is_displayed())
    browser.click('#add-account')
    browser.wait.until(lambda _: driver.execute_script(
        'return document.getElementById("account-dialog").open'))
    choose_account_preset(browser, '自定义')
    browser.wait.until(lambda _: browser.find('#account-sdk').is_displayed())
    select = browser.find('#account-sdk')
    select.click()
    browser.wait.until(lambda _: browser.find('.select-menu').is_displayed())
    geometry = driver.execute_script('''
        const menu = document.querySelector('.select-menu');
        const dialog = document.getElementById('account-dialog');
        const rect = menu.getBoundingClientRect();
        const hit = document.elementFromPoint(rect.left + rect.width / 2, rect.top + 12);
        return {
          inDialog: menu.closest('dialog') === dialog,
          inViewport: rect.left >= 0 && rect.top >= 0 &&
            rect.right <= innerWidth && rect.bottom <= innerHeight,
          hitMenu: !!hit?.closest('.select-menu'),
        };
    ''')
    assert geometry == {'inDialog': True, 'inViewport': True, 'hitMenu': True}

    driver.execute_script('''
        document.getElementById('account-sdk').append(new Option('动态 SDK', 'dynamic-sdk'));
    ''')
    select.send_keys(Keys.ESCAPE)
    browser.wait.until(lambda _: not driver.find_elements(By.CSS_SELECTOR, '.select-menu'))
    select.send_keys(Keys.ENTER)
    browser.wait.until(lambda _: browser.find('.select-menu').is_displayed())
    labels = driver.execute_script(
        'return [...document.querySelectorAll(".select-menu-option")].map(item => item.textContent)')
    assert '动态 SDK' in labels
    driver.execute_script('''
        const select = document.getElementById('account-sdk');
        select.querySelector('option[value="dynamic-sdk"]')?.remove();
        closeSelectMenu();
    ''')


@pytest.mark.browser
@pytest.mark.parametrize('from_label', [False, True], ids=['select', 'label'])
def test_account_dialog_touch_select_opens_only_on_tap(browser, qr_device, from_label):
    driver = browser.driver
    browser.open_sidebar()
    browser.click('[data-page="accounts"]')
    browser.wait.until(lambda _: browser.find('#accounts').is_displayed())
    browser.click('#add-account')
    choose_account_preset(browser, '自定义')
    browser.wait.until(lambda _: browser.find('#account-server-type').is_displayed())
    select = '#account-server-type'

    def activation_point(recenter=False):
        return driver.execute_script('''
            const control = document.querySelector(arguments[0]);
            if (arguments[2]) control.scrollIntoView({block: 'center'});
            const target = arguments[1] ? control.labels[0] : control;
            let bounds = control.getBoundingClientRect();
            if (target !== control) {
              const text = document.createRange();
              text.selectNodeContents(target.firstChild);
              bounds = text.getBoundingClientRect();
            }
            const x = (bounds.left + bounds.right) / 2, y = (bounds.top + bounds.bottom) / 2;
            const hit = document.elementFromPoint(x, y);
                return hit === target || target.contains(hit) ? [x, y] : null;
        ''', select, from_label, recenter)

    def touch(event_type, point=None):
        points = [] if point is None else [{'x': point[0], 'y': point[1], 'id': 0}]
        driver.execute_cdp_cmd('Input.dispatchTouchEvent', {'type': event_type, 'touchPoints': points})

    before = browser.attribute(select, 'value')
    x, y = browser.wait.until(lambda _: activation_point(recenter=True))
    before_scroll, max_scroll = driver.execute_script('''
        const dialog = document.getElementById('account-dialog');
        const select = document.querySelector(arguments[0]);
        window.accountSelectSwipe = {ended: false, opened: false};
        const start = dialog.scrollTop;
        dialog.addEventListener('scrollend', () => {
            if (dialog.scrollTop !== start) window.accountSelectSwipe.ended = true;
        });
        const observer = new MutationObserver((records) => {
            if (select.getAttribute('aria-expanded') === 'true' || records.some(r => r.oldValue === 'true')) {
                window.accountSelectSwipe.opened = true;
            }
        });
        observer.observe(select, {attributes: true, attributeFilter: ['aria-expanded'], attributeOldValue: true});
        return [start, dialog.scrollHeight - dialog.clientHeight];
    ''', select)
    assert max_scroll >= 100
    touch('touchStart', (x, y))
    try:
        touch('touchMove', (x, y + (100 if before_scroll > max_scroll / 2 else -100)))
        # 等待滚动实际开始再抬起，避免输入太快被合并为轻点。
        browser.wait.until(lambda _: driver.execute_script(
            'return document.getElementById("account-dialog").scrollTop',
        ) != before_scroll)
    finally:
        touch('touchEnd')
    browser.wait.until(lambda _: driver.execute_script('return window.accountSelectSwipe.ended'))
    assert not driver.execute_script('return window.accountSelectSwipe.opened')
    assert browser.attribute(select, 'aria-expanded') == 'false'
    assert browser.attribute(select, 'value') == before

    driver.execute_async_script('''
        const select = document.querySelector(arguments[0]);
        const dialog = select.closest('dialog');
        const done = arguments[1];
        const top = dialog.scrollTop;
        const settled = () => requestAnimationFrame(() => requestAnimationFrame(done));
        const onScrollEnd = () => settled();
        dialog.addEventListener('scrollend', onScrollEnd, {once: true});
        select.scrollIntoView({block: 'center'});
        if (dialog.scrollTop === top) {
            dialog.removeEventListener('scrollend', onScrollEnd);
            settled();
        }
    ''', select)
    touch('touchStart', browser.wait.until(lambda _: activation_point()))
    assert browser.attribute(select, 'aria-expanded') == 'false'
    touch('touchEnd')
    browser.wait.until(lambda _: browser.attribute(select, 'aria-expanded') == 'true')
    option = browser.wait.until(lambda _: driver.execute_script('''
        const menu = document.querySelector('.select-menu');
        if (!menu || menu.getAnimations().some((animation) => animation.playState !== 'finished')) return null;
        const option = [...menu.querySelectorAll('[role="option"]')].find((item) => item.textContent === 'websocket');
        const r = option.getBoundingClientRect();
        const x = (r.left + r.right) / 2, y = (r.top + r.bottom) / 2;
        return document.elementFromPoint(x, y)?.closest('[role="option"]') === option ? [x, y] : null;
    '''))
    touch('touchStart', option)
    touch('touchEnd')
    browser.wait.until(lambda _: browser.attribute(select, 'value') == 'websocket')
    assert browser.attribute(select, 'aria-expanded') == 'false'


@pytest.fixture
def account_qr(browser, monkeypatch):
    """记录实际 Flask 请求的路径和状态，不截取密钥、请求正文或账号响应。"""
    remote = QQBindRemote(monkeypatch)
    calls = []
    app = browser.host.app
    dispatch = app.wsgi_app

    def observe(environ, start_response):
        def started(status, headers, exc_info=None):
            calls.append((environ['REQUEST_METHOD'], environ['PATH_INFO'], status.split()[0]))
            return start_response(status, headers, exc_info)

        return dispatch(environ, started)

    monkeypatch.setattr(app, 'wsgi_app', observe)
    browser.click('[data-page="accounts"]')
    browser.wait.until(lambda _: browser.find('#accounts').is_displayed())
    return SimpleNamespace(remote=remote, calls=calls)


@pytest.fixture
def qr_device(browser, request):
    device = getattr(request, 'param', 'touch')
    driver = browser.driver
    if device == 'desktop':
        yield
        return
    set_viewport(browser, 390, 700, mobile_device=True)
    if device == 'mobile-agent':
        driver.execute_cdp_cmd('Emulation.setUserAgentOverride', {'userAgent': 'Mozilla/5.0 (iPhone) Mobile'})
        try:
            yield
        finally:
            driver.execute_cdp_cmd('Emulation.setUserAgentOverride', {'userAgent': ''})
    else:
        driver.execute_cdp_cmd('Emulation.setTouchEmulationEnabled', {'enabled': True, 'maxTouchPoints': 1})
        try:
            yield
        finally:
            driver.execute_cdp_cmd('Emulation.setTouchEmulationEnabled', {'enabled': False})


def choose_account_option(browser, select, label):
    from selenium.webdriver.common.by import By
    browser.click(select)
    browser.driver.find_element(By.XPATH, f'//*[@role="option"][normalize-space(.)="{label}"]').click()


def choose_account_preset(browser, title):
    if title == '自定义':
        choose_account_option(browser, '#account-type-level-1', '自定义')
        assert browser.attribute('#account-type-level-1', 'value') == 'custom'
        assert browser.driver.execute_script('return state.accountTypeCustom === true')
        return
    parts = title.split('/')
    for index, part in enumerate(parts):
        choose_account_option(browser, f'#account-type-level-{index + 1}', part)
    next_level = f'#account-type-level-{len(parts) + 1}'
    if browser.driver.find_elements('css selector', next_level):
        choose_account_option(browser, next_level, '-')
    assert [browser.attribute(f'#account-type-level-{index + 1}', 'value')
            for index in range(len(parts))] == parts
    assert browser.driver.execute_script('return presetFor(state.draft)?.title') == title


def quick_account_qr(browser):
    browser.click('#add-account-menu-toggle')
    browser.click('#account-add-qr')


def account_confirm(browser, text, accept=True):
    from selenium.webdriver.support import expected_conditions as ec
    alert = browser.wait.until(ec.alert_is_present())
    assert text in alert.text
    if accept:
        alert.accept()
    else:
        alert.dismiss()


def qr_blob(browser):
    return browser.wait.until(lambda _: browser.driver.execute_script('''
        const image = document.querySelector('#qr-image');
        return image.complete && image.naturalWidth && image.src.startsWith('blob:') && image.src;
    '''))


def assert_revoked_blob(browser, url):
    assert browser.driver.execute_async_script('''
        const done = arguments[1];
        fetch(arguments[0]).then(() => done(false), () => done(true));
    ''', url)


def assert_no_qq_jump(browser):
    for selector in ('#qr-qq-jump', '#qr-toggle-code', '#qr-jump-hint'):
        assert not browser.find(selector).is_displayed()
    assert browser.find('#qr-qq-jump').raw().get_dom_attribute('href') is None


@pytest.mark.browser
@pytest.mark.parametrize('qr_device', ['touch', 'mobile-agent'], indirect=True)
def test_mobile_qr_prefers_qq_jump_with_exact_utf8_url(browser, account_qr, qr_device, monkeypatch):
    connect_url = 'https://q.qq.com/授权'
    monkeypatch.setattr(OlivOS.qqGuildv2QrBindAPI, '_CONNECT_URL', connect_url)
    manager = browser.host.qr_bind_manager
    create = manager.create_session

    def padded_session():
        session = create()
        return dict(session, qr_url=f" \t{session['qr_url']}\n ")

    monkeypatch.setattr(manager, 'create_session', padded_session)
    quick_account_qr(browser)
    browser.wait.until(lambda _: browser.find('#qr-qq-jump').is_displayed())
    assert browser.text('#qr-qq-jump') == '在 QQ 中登录'
    assert browser.text('#qr-toggle-code') == '改用二维码'
    assert browser.attribute('#qr-toggle-code', 'aria-expanded') == 'false'
    assert browser.find('#qr-qq-jump').raw().get_dom_attribute('target') is None
    assert not browser.find('#qr-image').is_displayed() and not browser.find('#qr-link').is_displayed()
    assert browser.find('#qr-image').raw().get_dom_attribute('src') is None

    href = browser.attribute('#qr-qq-jump', 'href')
    assert href.startswith('mqqapi://forward/url?')
    encoded, plugin_auth = href.split('?', 1)[1].split('&')
    assert plugin_auth == 'plg_auth=1'
    params = dict(part.split('=', 1) for part in unquote(encoded).split('&'))
    assert params['src_type'] == 'web' and params['version'] == '1'
    assert params['t'].isdigit()
    decoded = base64.b64decode(params['url_prefix'], validate=True).decode('utf-8')
    task_id, = account_qr.remote.keys
    assert decoded == f'{connect_url}?task_id={task_id}&_wv=2&source=OlivOS'


@pytest.mark.browser
def test_mobile_qr_jump_actions_fit_viewport_and_align_labels(browser, account_qr, qr_device):
    quick_account_qr(browser)
    browser.wait.until(lambda _: browser.find('#qr-qq-jump').is_displayed())
    jump, toggle = browser.driver.execute_script('''
        return ['#qr-qq-jump', '#qr-toggle-code'].map(selector => {
            const control = document.querySelector(selector);
            const rect = control.getBoundingClientRect();
            const text = document.createRange();
            text.selectNodeContents(control);
            const label = text.getBoundingClientRect();
            return {
                height: rect.height, top: rect.top, center: (label.top + label.bottom) / 2,
                fits: rect.left >= 0 && rect.right <= innerWidth && rect.top >= 0 && rect.bottom <= innerHeight,
            };
        });
    ''')
    assert jump['fits'] and toggle['fits']
    assert jump['height'] == toggle['height'] >= 44
    assert jump['top'] == toggle['top']
    assert jump['center'] == pytest.approx(toggle['center'], abs=1)


@pytest.mark.browser
@pytest.mark.parametrize('origin', ['http://q.qq.com', 'https://q.qq.com.example.test', 'https://bot@q.qq.com'])
def test_mobile_qr_keeps_untrusted_url_out_of_links(browser, account_qr, qr_device, monkeypatch, origin):
    monkeypatch.setattr(OlivOS.qqGuildv2QrBindAPI, '_CONNECT_URL', origin + '/connect.html')
    quick_account_qr(browser)
    qr_blob(browser)
    assert_no_qq_jump(browser)
    assert not browser.find('#qr-link').is_displayed()
    assert browser.find('#qr-link').raw().get_dom_attribute('href') is None


@pytest.mark.browser
@pytest.mark.parametrize(('qr_device', 'message'), [
    ('touch', '正在准备 QQ 登录…'), ('desktop', '正在获取二维码…'),
], indirect=['qr_device'])
def test_account_qr_preparation_hint_matches_device(browser, account_qr, qr_device, monkeypatch, message):
    manager = browser.host.qr_bind_manager
    create = manager.create_session
    entered, release = threading.Event(), threading.Event()

    def slow_create():
        entered.set()
        assert release.wait(15)
        return create()

    monkeypatch.setattr(manager, 'create_session', slow_create)
    quick_account_qr(browser)
    try:
        assert entered.wait(5)
        assert browser.text('#qr-status') == message
    finally:
        release.set()
    browser.wait.until(lambda _: '确认绑定' in browser.text('#qr-status'))


@pytest.mark.browser
@pytest.mark.parametrize('expire', [False, True], ids=['loaded', 'expired-during-load'])
def test_mobile_qr_disclosure_shows_code_and_web_fallback(browser, account_qr, qr_device, monkeypatch, expire):
    manager = browser.host.qr_bind_manager
    get_png = manager.get_qr_png
    entered, release = threading.Event(), threading.Event()

    def slow_image(bind_id):
        png = get_png(bind_id)
        entered.set()
        assert release.wait(15)
        return png

    monkeypatch.setattr(manager, 'get_qr_png', slow_image)
    quick_account_qr(browser)
    browser.click('#qr-toggle-code')
    try:
        assert entered.wait(5)
        assert browser.text('#qr-status') == '正在加载二维码…'
        if expire:
            account_qr.remote.status = 3
            browser.driver.execute_script("document.dispatchEvent(new Event('visibilitychange'))")
            browser.wait.until(lambda _: '二维码已过期' in browser.text('#qr-status'))
    finally:
        release.set()
    if expire:
        browser.wait.until(lambda _: any(method == 'GET' and path.endswith('/qrcode')
                                         for method, path, _ in account_qr.calls))
        assert '二维码已过期' in browser.text('#qr-status')
        assert not browser.find('#qr-image').is_displayed()
        assert_no_qq_jump(browser)
        return
    blob = qr_blob(browser)
    assert browser.text('#qr-status') == '请在 QQ 中确认绑定。'
    assert browser.find('#qr-image').is_displayed() and browser.find('#qr-link').is_displayed()
    assert browser.attribute('#qr-link', 'href').startswith('https://q.qq.com/qqbot/openclaw/connect.html?')
    assert browser.attribute('#qr-toggle-code', 'aria-expanded') == 'true'
    browser.click('#qr-toggle-code')
    assert not browser.find('#qr-image').is_displayed() and not browser.find('#qr-link').is_displayed()
    browser.click('#qr-toggle-code')
    assert qr_blob(browser) == blob and browser.find('#qr-image').is_displayed()


@pytest.mark.browser
@pytest.mark.parametrize(('end', 'message'), [('cancel', ''), ('expire', '过期'), ('error', '扫码状态无效')])
def test_mobile_qr_ending_clears_jump_and_stops_polling(browser, account_qr, qr_device, end, message):
    quick_account_qr(browser)
    browser.click('#qr-toggle-code')
    blob = qr_blob(browser)
    if end == 'cancel':
        browser.click('#qr-actions [data-close="qr-dialog"]')
        assert not browser.find('#qr-dialog').is_displayed()
    else:
        account_qr.remote.status = 3 if end == 'expire' else 9
        browser.wait.until(lambda _: message in browser.text('#qr-status'))
    path = browser.wait.until(lambda _: next((path for method, path, status in account_qr.calls
                                             if method == 'DELETE' and '/qr-bind/' in path and status == '200'), ''))
    assert_no_qq_jump(browser)
    assert browser.find('#qr-link').raw().get_dom_attribute('href') is None
    assert browser.find('#qr-image').raw().get_dom_attribute('src') is None
    assert_revoked_blob(browser, blob)
    polls = [call for call in account_qr.calls if call[:2] == ('GET', path)]
    browser.driver.execute_async_script('''
        document.dispatchEvent(new Event('visibilitychange'));
        setTimeout(arguments[0], 2200);
    ''')
    assert [call for call in account_qr.calls if call[:2] == ('GET', path)] == polls


@pytest.mark.browser
@pytest.mark.parametrize('return_during_poll', [False, True], ids=['repeat-visible', 'return-while-polling'])
def test_mobile_qr_foreground_polls_once_without_waiting_for_timer(
    browser, account_qr, qr_device, monkeypatch, return_during_poll,
):
    import requests

    manager = browser.host.qr_bind_manager
    create = manager.create_session
    monkeypatch.setattr(manager, 'create_session', lambda: dict(create(), poll_interval=60))
    remote = account_qr.remote
    remote.status = 1 if return_during_poll else 2
    entered, release = threading.Event(), threading.Event()

    def slow_poll(url, **kwargs):
        response = remote.post(url, **kwargs)
        if url.endswith('/poll_bind_result') and not entered.is_set():
            entered.set()
            assert release.wait(15)
        return response

    monkeypatch.setattr(requests, 'post', slow_poll)
    quick_account_qr(browser)
    browser.wait.until(lambda _: browser.find('#qr-qq-jump').is_displayed())
    try:
        # 记录 GET 发起而非响应，避免服务端的会话锁掩盖并发请求。
        hidden, paths = browser.driver.execute_script('''
            const send = window.fetch;
            const polls = [];
            window.fetch = (path, options) => {
              if (typeof path === 'string' && /^\\/api\\/accounts\\/qqguild\\/qr-bind\\/[^/]+$/.test(path) &&
                  (options?.method ?? 'GET') === 'GET') polls.push(path);
              return send(path, options);
            };
            window.qrPolls = polls;
            window.changeQrVisibility = (hidden) => {
              Object.defineProperty(document, 'hidden', { configurable: true, value: hidden });
              try {
                document.dispatchEvent(new Event('visibilitychange'));
              } finally {
                delete document.hidden;
              }
            };
            window.changeQrVisibility(true);
            const hidden = polls.length;
            window.changeQrVisibility(false);
            window.changeQrVisibility(false);
            return [hidden, polls];
        ''')
        assert hidden == 0
        path, = paths
        assert entered.wait(5)
        if return_during_poll:
            remote.status = 2
            assert browser.driver.execute_script('''
                window.changeQrVisibility(true);
                window.changeQrVisibility(false);
                window.changeQrVisibility(false);
                return window.qrPolls;
            ''') == [path]
    finally:
        release.set()
    browser.wait.until(lambda _: remote.app_id in browser.text('#account-rows'))
    expected = 2 if return_during_poll else 1
    assert browser.driver.execute_script('return window.qrPolls') == [path] * expected
    assert account_qr.calls.count(('GET', path, '200')) == expected
    assert_no_qq_jump(browser)


@pytest.mark.browser
@pytest.mark.parametrize('mode', ['quick', 'editor'])
def test_mobile_qr_jump_click_keeps_dialog_and_completes_on_return(browser, account_qr, qr_device, mode):
    driver = browser.driver
    if mode == 'quick':
        quick_account_qr(browser)
    else:
        browser.click('#add-account')
        choose_account_preset(browser, 'QQ官方/公域/V2')
        browser.click('#account-qr-fill')
    browser.wait.until(lambda _: browser.find('#qr-qq-jump').is_displayed())
    assert len(driver.window_handles) == 1
    driver.execute_script('''
        window.__qrJumpBeforePrevent = null;
        document.getElementById('qr-qq-jump').addEventListener('click', (ev) => {
          window.__qrJumpBeforePrevent = ev.defaultPrevented;
          ev.preventDefault();
        });
    ''')
    browser.click('#qr-qq-jump')
    state_after = driver.execute_script('''
        const beforeEvent = new Event('beforeunload', { cancelable: true });
        window.dispatchEvent(beforeEvent);
        window.dispatchEvent(new Event('pagehide'));
        return [
          window.__qrJumpBeforePrevent,
          beforeEvent.defaultPrevented,
          document.getElementById('qr-dialog').open,
          Boolean(state.qr),
        ];
    ''')
    assert len(driver.window_handles) == 1
    assert state_after == [False, False, True, True]
    assert browser.find('#qr-qq-jump').is_displayed()
    assert not any(method == 'DELETE' and '/qr-bind/' in path for method, path, _ in account_qr.calls)

    account_qr.remote.status = 2
    driver.execute_script('''
        Object.defineProperty(document, 'hidden', { configurable: true, value: true });
        document.dispatchEvent(new Event('visibilitychange'));
        delete document.hidden;
        document.dispatchEvent(new Event('visibilitychange'));
    ''')
    browser.wait.until(lambda _: not browser.find('#qr-dialog').is_displayed())
    if mode == 'editor':
        assert browser.find('#account-dialog').is_displayed()
        assert '已填入凭据' in browser.text('#account-status')
        assert browser.attribute('#account-form [data-field="id"]', 'value') == account_qr.remote.app_id
        assert browser.attribute('#account-form [data-field="server.access_token"]', 'value') == (
            account_qr.remote.app_secret)
        assert not browser.host.account_path.exists() and not browser.text('#accounts-dirty')
        assert not any(call[:2] == ('POST', '/api/accounts') for call in account_qr.calls)
        browser.click('#account-form button[type="submit"]')
        assert not browser.find('#account-dialog').is_displayed()
        assert not browser.host.account_path.exists()
        browser.click('#save-accounts')
    browser.wait.until(
        lambda _: account_qr.remote.app_id in browser.text('#account-rows') and not browser.text('#accounts-dirty'))
    browser.wait.until(lambda _: (
        '已保存' if mode == 'editor' else account_qr.remote.app_id
    ) in toast_text(browser))
    assert_no_qq_jump(browser)


@pytest.mark.browser
def test_mobile_qr_background_completion_waits_for_foreground_and_shows_notice(
    browser, account_qr, qr_device, monkeypatch,
):
    driver = browser.driver
    manager = browser.host.qr_bind_manager
    create = manager.create_session
    monkeypatch.setattr(manager, 'create_session', lambda: dict(create(), poll_interval=60))
    driver.execute_script("""
        state.notifications = [];
        state.notificationClearedAt = 0;
        localStorage.removeItem('olivos.webui.notifications');
        localStorage.removeItem('olivos.webui.notifications.cleared');
        updateNotificationBadge();
    """)
    quick_account_qr(browser)
    browser.wait.until(lambda _: browser.find('#qr-qq-jump').is_displayed())

    account_qr.remote.status = 2
    pending_state = driver.execute_async_script('''
        const done = arguments[0];
        Object.defineProperty(document, 'hidden', { configurable: true, value: true });
        document.dispatchEvent(new Event('visibilitychange'));
        pollQrBind(state.qr).then(() => done({
            open: document.getElementById('qr-dialog').open,
            pending: Boolean(state.qr?.pendingCredentials?.length),
            toastCount: document.querySelectorAll('#toast-stack .toast').length,
        }));
    ''')
    assert pending_state == {'open': True, 'pending': True, 'toastCount': 0}
    assert not browser.host.account_path.exists()

    driver.execute_script('''
        delete document.hidden;
        document.dispatchEvent(new Event('visibilitychange'));
    ''')
    browser.wait.until(lambda _: not browser.find('#qr-dialog').is_displayed())
    browser.wait.until(lambda _: browser.host.account_path.is_file() and not browser.text('#accounts-dirty'))
    browser.wait.until(lambda _: '已添加' in toast_text(browser))
    assert account_qr.remote.app_id in toast_text(browser)
    messages = driver.execute_script("return state.notifications.map((item) => item.message)")
    assert len([message for message in messages if '已添加' in message]) == 1, messages
    assert not any('账号已保存' in message for message in messages), messages
    assert_no_qq_jump(browser)


@pytest.mark.browser
@pytest.mark.parametrize('accept', [False, True])
def test_mobile_qr_duplicate_account_prompts_in_dialog_and_handles_choice(
    browser, account_qr, qr_device, monkeypatch, accept,
):
    driver = browser.driver
    remote = account_qr.remote
    path = browser.host.account_path
    remote.status = 2
    quick_account_qr(browser)
    browser.wait.until(lambda _: path.is_file() and not browser.text('#accounts-dirty'))
    original, = json.loads(path.read_text(encoding='utf-8'))['account']

    remote.status = 1
    remote.app_secret += '-rotated'
    manager = browser.host.qr_bind_manager
    create = manager.create_session
    monkeypatch.setattr(manager, 'create_session', lambda: dict(create(), poll_interval=60))
    quick_account_qr(browser)
    browser.wait.until(lambda _: browser.find('#qr-qq-jump').is_displayed())

    remote.status = 2
    driver.execute_async_script('''
        const done = arguments[0];
        Object.defineProperty(document, 'hidden', { configurable: true, value: true });
        document.dispatchEvent(new Event('visibilitychange'));
        pollQrBind(state.qr).then(done);
    ''')
    driver.execute_script('''
        delete document.hidden;
        document.dispatchEvent(new Event('visibilitychange'));
    ''')
    browser.wait.until(lambda _: browser.find('#qr-confirm').is_displayed())
    assert remote.app_id in browser.text('#qr-confirm-message')
    assert '已存在' in browser.text('#qr-confirm-message')

    if accept:
        browser.click('#qr-confirm-accept')
        browser.wait.until(lambda _: not browser.find('#qr-dialog').is_displayed())
        browser.wait.until(lambda _: '已更新' in toast_text(browser))
        updated, = json.loads(path.read_text(encoding='utf-8'))['account']
        assert updated['server']['access_token'] == remote.app_secret
    else:
        browser.click('#qr-confirm-skip')
        browser.wait.until(lambda _: not browser.find('#qr-dialog').is_displayed())
        browser.wait.until(lambda _: '未更新' in toast_text(browser))
        assert json.loads(path.read_text(encoding='utf-8'))['account'] == [original]
    assert not browser.find('#qr-confirm').is_displayed()
    assert remote.app_id in toast_text(browser)


@pytest.mark.browser
def test_mobile_qr_background_network_failure_keeps_session_and_recovers(browser, account_qr, qr_device, monkeypatch):
    driver = browser.driver
    manager = browser.host.qr_bind_manager
    create = manager.create_session
    monkeypatch.setattr(manager, 'create_session', lambda: dict(create(), poll_interval=60))
    quick_account_qr(browser)
    browser.wait.until(lambda _: browser.find('#qr-qq-jump').is_displayed())

    failed = driver.execute_async_script('''
        const done = arguments[0];
        const origFetch = window.fetch;
        let dropped = false;
        window.fetch = (path, options) => {
          if (!dropped && typeof path === 'string' && /^\\/api\\/accounts\\/qqguild\\/qr-bind\\/[^/]+$/.test(path) &&
              (options?.method ?? 'GET') === 'GET') {
            dropped = true;
            return Promise.reject(new TypeError('Failed to fetch'));
          }
          return origFetch(path, options);
        };
        Object.defineProperty(document, 'hidden', { configurable: true, value: true });
        document.dispatchEvent(new Event('visibilitychange'));
        pollQrBind(state.qr).then(() => {
          window.fetch = origFetch;
          done({ dropped, open: document.getElementById('qr-dialog').open, hasQr: Boolean(state.qr) });
        });
    ''')
    assert failed == {'dropped': True, 'open': True, 'hasQr': True}
    assert browser.find('#qr-qq-jump').is_displayed()
    assert not any(method == 'DELETE' and '/qr-bind/' in path for method, path, _ in account_qr.calls)

    account_qr.remote.status = 2
    driver.execute_script('''
        delete document.hidden;
        document.dispatchEvent(new Event('visibilitychange'));
    ''')
    browser.wait.until(lambda _: account_qr.remote.app_id in browser.text('#account-rows'))
    assert_no_qq_jump(browser)


@pytest.mark.browser
def test_account_split_menu_and_qr_preset_visibility(browser, account_qr):
    from selenium.webdriver.common.by import By
    from selenium.webdriver.common.keys import Keys
    toggle = browser.find('#add-account-menu-toggle')
    assert browser.driver.execute_script('''
        const button = document.getElementById('add-account-menu-toggle');
        const svg = button.querySelector('svg');
        if (!svg) return false;
        const br = button.getBoundingClientRect();
        const sr = svg.getBoundingClientRect();
        const dx = Math.abs((br.left + br.width / 2) - (sr.left + sr.width / 2));
        const dy = Math.abs((br.top + br.height / 2) - (sr.top + sr.height / 2));
        return sr.width > 0 && sr.height > 0 && dx <= 1.5 && dy <= 1.5;
    ''')
    toggle.click()
    browser.wait.until(lambda _: browser.driver.execute_script('''
        const menu = document.getElementById('account-add-menu');
        return !menu.hidden && menu.getAnimations().every(animation => animation.playState === 'finished');
    '''))
    assert browser.driver.execute_script('''
        const menu = document.getElementById('account-add-menu').getBoundingClientRect();
        const toggle = document.getElementById('add-account-menu-toggle').getBoundingClientRect();
        return menu.left >= 0 && Math.abs(menu.right - toggle.right) <= 1;
    ''')
    items = browser.find('#account-add-menu').find_elements(By.XPATH, './*')
    assert [item.text for item in items] == [
        '新增账号（通用）', 'QQ 官方扫码创建', '从剪贴板导入', '从 JSON 文件导入',
    ]
    assert toggle.get_attribute('aria-expanded') == 'true'
    browser.find('#account-add-general').send_keys(Keys.ESCAPE)
    assert not browser.find('#account-add-menu').is_displayed()
    assert browser.driver.switch_to.active_element == toggle.raw()
    toggle.click()
    browser.click('#page-title')
    assert toggle.get_attribute('aria-expanded') == 'false'
    toggle.click()
    browser.click('#account-add-general')
    assert not browser.find('#account-add-menu').is_displayed()
    bar = browser.find('#account-qr-bind-bar')
    assert not bar.is_displayed()  # 默认 NapCat
    for preset, visible in [('QQ官方/公域/V2', True), ('QQ官方/公域/V1', False),
                            ('QQ官方/沙盒/V2/Webhook', True), ('QQ官方/私域/V2/指定intents', True)]:
        choose_account_preset(browser, preset)
        assert bar.is_displayed() is visible
        if preset == 'QQ官方/公域/V2':
            assert 'IP白名单' not in browser.text('#account-note')
    assert not account_qr.remote.keys


@pytest.mark.browser
def test_split_menu_width_stays_inside_its_viewport(browser, account_qr):
    set_viewport(browser, 320, 568, mobile_device=True)
    browser.driver.execute_script("""
        document.getElementById('account-add-general').textContent = '超长的新增账号方式文案'.repeat(8);
    """)
    browser.click('#add-account-menu-toggle')
    browser.wait.until(lambda _: browser.driver.execute_script("""
        const menu = document.getElementById('account-add-menu');
        return !menu.hidden && menu.getAnimations().every(animation => animation.playState === 'finished');
    """))
    assert browser.find('#account-add-menu').is_displayed()
    assert browser.driver.execute_script("""
        const menu = document.getElementById('account-add-menu').getBoundingClientRect();
        return menu.width > 0 && menu.height > 0 &&
          menu.left >= 0 && menu.right <= innerWidth && menu.width <= innerWidth - 16;
    """)
    # 菜单开着时把视口拉宽，宽度上限与位置要跟着重算，不能沿用窄屏时的内联上限。
    set_viewport(browser, 900, 700)
    browser.wait.until(lambda _: browser.driver.execute_script("""
        const menu = document.getElementById('account-add-menu');
        return parseFloat(menu.style.maxWidth) === document.documentElement.clientWidth - 16;
    """))
    assert browser.driver.execute_script("""
        const menu = document.getElementById('account-add-menu').getBoundingClientRect();
        const width = document.documentElement.clientWidth;
        return menu.right <= width && menu.left >= 0;
    """)


@pytest.mark.browser
def test_mobile_account_split_keeps_two_touch_targets_and_menu_in_view(browser, account_qr):
    set_viewport(browser, 320, 568)
    browser.click('#add-account-menu-toggle')
    assert browser.driver.execute_script('''
        const bounds = (id) => document.getElementById(id).getBoundingClientRect();
        const add = bounds('add-account'), toggle = bounds('add-account-menu-toggle');
        const menu = bounds('account-add-menu');
        return add.height >= 44 && toggle.height >= 44 && toggle.width >= 44 &&
          Math.abs(add.right - toggle.left) < 1 && menu.left >= 0 && menu.right <= innerWidth;
    ''')


@pytest.mark.browser
def test_qr_quick_account_saves_then_updates_only_confirmed_secret(browser, account_qr):
    remote = account_qr.remote
    path = browser.host.account_path
    remote.status = 2
    quick_account_qr(browser)
    browser.wait.until(lambda _: path.is_file() and not browser.text('#accounts-dirty'))
    original, = json.loads(path.read_text(encoding='utf-8'))['account']
    assert str(original['id']) == remote.app_id
    assert (original['sdk_type'], original['platform_type'], original['model_type'], original['enable']) == (
        'qqGuildv2_link', 'qqGuild', 'public', True)
    assert (original['server']['type'], original['server']['auto'], original['server']['access_token']) == (
        'websocket', True, remote.app_secret)

    # 同一 AppID 可以已有非默认预设；快捷入口只应修改它的密钥。
    browser.click('#account-rows .actions button:nth-child(2)')
    choose_account_preset(browser, 'QQ官方/私域/V2')
    choose_account_preset(browser, '自定义')
    browser.click('#account-debug')
    choose_account_preset(browser, 'QQ官方/私域/V2')
    browser.click('#account-form button[type="submit"]')
    browser.click('#account-rows [role="switch"]')
    remote.app_secret += '-rotated'
    quick_account_qr(browser)
    account_confirm(browser, '一并保存', accept=False)
    assert len(remote.keys) == 1 and not browser.find('#qr-dialog').is_displayed()
    quick_account_qr(browser)
    account_confirm(browser, '一并保存')
    account_confirm(browser, '仅更新 AppSecret', accept=False)
    assert json.loads(path.read_text(encoding='utf-8'))['account'] == [original]
    assert browser.text('#accounts-dirty')

    quick_account_qr(browser)
    account_confirm(browser, '一并保存')
    account_confirm(browser, '仅更新 AppSecret')
    browser.wait.until(lambda _: not browser.text('#accounts-dirty'))
    original.update(enable=False, debug=True, model_type='private')
    original['server']['access_token'] = remote.app_secret
    assert json.loads(path.read_text(encoding='utf-8'))['account'] == [original]
    assert account_qr.calls.count(('POST', '/api/accounts', '200')) == 2


@pytest.mark.browser
@pytest.mark.parametrize(('preset', 'review'), [
    ('QQ官方/私域/V2', '账号配置'), ('QQ官方/公域/V2/Webhook', 'Webhook'), ('QQ官方/沙盒/V2/指定intents', 'intents'),
])
def test_account_qr_editor_stages_until_manual_save(browser, account_qr, preset, review):
    remote = account_qr.remote
    path = browser.host.account_path
    browser.click('#add-account')
    choose_account_preset(browser, preset)
    browser.type_text('#account-form [data-field="id"]', '1234')
    choose_account_preset(browser, '自定义')
    browser.click('#account-debug')
    choose_account_preset(browser, preset)
    browser.click('#account-qr-fill')
    qr_blob(browser)
    assert browser.attribute('#qr-link', 'href').startswith('https://q.qq.com/qqbot/openclaw/connect.html?')
    assert_no_qq_jump(browser)
    remote.status = 2
    browser.wait.until(lambda _: not browser.find('#qr-dialog').is_displayed())
    assert browser.find('#account-dialog').is_displayed()
    assert review in browser.text('#account-status') and '确定' in browser.text('#account-status')
    assert not browser.text('#account-error')
    assert browser.driver.execute_script('''
        const note = document.getElementById('account-status');
        const [r, g, b] = getComputedStyle(note).color.match(/[0-9]+/g).map(Number);
        return g > r && g > b;
    ''')
    assert browser.attribute('#account-form [data-field="id"]', 'value') == remote.app_id
    assert browser.attribute('#account-form [data-field="server.access_token"]', 'value') == remote.app_secret
    assert browser.find('#account-debug').raw().is_selected()
    assert remote.app_id not in browser.text('#account-rows') and not browser.text('#accounts-dirty')
    assert not path.exists() and not any(call[:2] == ('POST', '/api/accounts') for call in account_qr.calls)
    if review == 'Webhook':
        browser.wait.until(lambda _: browser.attribute('#webhook-url', 'value').endswith('/' + remote.app_id))
    elif review == 'intents':
        browser.type_text('#account-form [data-field="server.port"]', '33554432')
    browser.click('#account-form button[type="submit"]')
    assert not browser.find('#account-dialog').is_displayed()
    assert remote.app_id in browser.text('#account-rows') and browser.text('#accounts-dirty')
    assert not path.exists() and not any(call[:2] == ('POST', '/api/accounts') for call in account_qr.calls)
    browser.click('#save-accounts')
    browser.wait.until(lambda _: not browser.text('#accounts-dirty'))
    row, = json.loads(path.read_text(encoding='utf-8'))['account']
    assert str(row['id']) == remote.app_id and row['server']['access_token'] == remote.app_secret
    assert row['debug'] is True
    if review == 'intents':
        assert row['server']['port'] == 33554432


@pytest.mark.browser
def test_account_qr_expiry_refresh_keeps_editor_callback_and_revokes_image(browser, account_qr):
    browser.click('#add-account')
    choose_account_preset(browser, 'QQ官方/公域/V2/指定intents')
    browser.type_text('#account-form [data-field="server.port"]', '4096')
    browser.click('#account-qr-fill')
    first = qr_blob(browser)
    account_qr.remote.status = 3
    browser.wait.until(lambda _: '过期' in browser.text('#qr-status'))
    assert not browser.find('#qr-link').is_displayed() and not browser.find('#qr-image').is_displayed()
    assert_revoked_blob(browser, first)
    account_qr.remote.status = 1
    browser.click('#qr-refresh')
    assert qr_blob(browser) != first
    account_qr.remote.status = 2
    browser.wait.until(lambda _: not browser.find('#qr-dialog').is_displayed())
    assert browser.find('#account-dialog').is_displayed()
    assert browser.attribute('#account-form [data-field="id"]', 'value') == account_qr.remote.app_id
    assert browser.attribute('#account-form [data-field="server.port"]', 'value') == '4096'
    browser.click('#account-form button[type="submit"]')
    assert account_qr.remote.app_id in browser.text('#account-rows')
    assert not browser.host.account_path.exists()
    assert len(account_qr.remote.keys) == 2
    browser.click('#refresh-accounts')
    account_confirm(browser, '放弃尚未应用')
    browser.wait.until(lambda _: not browser.text('#accounts-dirty'))


@pytest.mark.browser
@pytest.mark.parametrize('pending', ['create_bind_task', 'poll_bind_result'])
def test_account_qr_cancel_inflight_never_applies_late_result(browser, account_qr, monkeypatch, pending):
    import requests
    entered, release = threading.Event(), threading.Event()
    remote = account_qr.remote
    remote.status = 2

    def slow_post(url, **kwargs):
        if url.endswith('/' + pending):
            entered.set()
            assert release.wait(15)
        return remote.post(url, **kwargs)

    monkeypatch.setattr(requests, 'post', slow_post)
    quick_account_qr(browser)
    try:
        assert entered.wait(8)
        image = qr_blob(browser) if pending == 'poll_bind_result' else None
        browser.click('#qr-actions [data-close="qr-dialog"]')
        assert not browser.find('#qr-dialog').is_displayed()
    finally:
        release.set()
    browser.wait.until(lambda _: any(method == 'DELETE' and '/qr-bind/' in path and status == '200'
                                     for method, path, status in account_qr.calls))
    if image:
        assert_revoked_blob(browser, image)
    assert not browser.host.account_path.exists() and not browser.text('#accounts-dirty')
    assert remote.app_id not in browser.text('#account-rows')


@pytest.mark.browser
def test_account_options_disclosure_uses_shared_button_style(browser):
    driver = browser.driver
    browser.click('[data-page="accounts"]')
    browser.wait.until(lambda _: browser.find('#accounts').is_displayed())
    browser.click('#add-account')
    browser.wait.until(lambda _: browser.find('#account-dialog').is_displayed())

    metrics = driver.execute_script("""
        const details = document.querySelector('#account-form details.options-disclosure');
        const summary = details.querySelector('summary');
        const style = getComputedStyle(summary);
        return {
          height: summary.getBoundingClientRect().height,
          radius: style.borderRadius,
          marker: getComputedStyle(summary, '::before').content,
          open: details.open,
          visible: document.getElementById('account-extends').checkVisibility(),
        };
    """)
    assert abs(metrics['height'] - 36) <= 1, metrics
    assert metrics['radius'] == '4px', metrics
    assert '▸' not in metrics['marker'], metrics
    assert metrics['open'] is False and metrics['visible'] is False, metrics

    browser.click('#account-form details.options-disclosure > summary')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.querySelector('#account-form details.options-disclosure').open"))
    assert driver.execute_script(
        "return document.getElementById('account-extends').checkVisibility()")


@pytest.mark.browser
def test_account_type_cascading_selects_resolve_each_segment(browser):
    driver = browser.driver
    browser.click('[data-page="accounts"]')
    browser.wait.until(lambda _: browser.find('#accounts').is_displayed())
    browser.click('#add-account')
    browser.wait.until(lambda _: browser.find('#account-dialog').is_displayed())

    def level_values():
        return driver.execute_script(
            "return [...document.querySelectorAll('#account-type-levels select')]"
            ".map((select) => select.value)")

    assert level_values() == ['QQ', 'NapCat', '默认']
    root_labels = driver.execute_script(
        "return [...document.querySelectorAll('#account-type-level-1 option')]"
        ".map((option) => option.textContent)")
    assert 'QQ官方' in root_labels and root_labels[-1] == '自定义'

    choose_account_preset(browser, 'QQ官方/公域/V2')
    assert level_values() == ['QQ官方', '公域', 'V2', '__current__']
    assert driver.execute_script('''return {
        sdk: state.draft.sdk_type, platform: state.draft.platform_type, model: state.draft.model_type,
        auto: state.draft.server.auto, type: state.draft.server.type,
        hidden: document.getElementById('account-manual-fields').hidden,
    }''') == {
        'sdk': 'qqGuildv2_link', 'platform': 'qqGuild', 'model': 'public',
        'auto': True, 'type': 'websocket', 'hidden': True,
    }

    choose_account_preset(browser, 'QQ官方/公域/V2/纯频道/Webhook')
    assert level_values() == ['QQ官方', '公域', 'V2', '纯频道', 'Webhook']
    assert driver.execute_script('''return {
        model: state.draft.model_type, type: state.draft.server.type,
    }''') == {'model': 'public_guild_only', 'type': 'post'}

    choose_account_option(browser, '#account-type-level-5', '-')
    assert level_values() == ['QQ官方', '公域', 'V2', '纯频道', '__current__']
    assert driver.execute_script('''return {
        model: state.draft.model_type, type: state.draft.server.type,
    }''') == {'model': 'public_guild_only', 'type': 'websocket'}
    choose_account_option(browser, '#account-type-level-4', '-')
    assert level_values() == ['QQ官方', '公域', 'V2', '__current__']
    assert driver.execute_script('''return {
        model: state.draft.model_type, type: state.draft.server.type,
    }''') == {'model': 'public', 'type': 'websocket'}

    choose_account_preset(browser, 'KOOK')
    assert level_values() == ['KOOK', '__current__']
    choose_account_option(browser, '#account-type-level-2', '消息兼容')
    assert level_values() == ['KOOK', '消息兼容']
    assert driver.execute_script('return state.draft.model_type') == 'text'

    choose_account_preset(browser, '自定义')
    assert level_values() == ['custom']
    assert driver.execute_script('''return {
        custom: state.accountTypeCustom,
        sdk: state.draft.sdk_type,
        model: state.draft.model_type,
    }''') == {'custom': True, 'sdk': 'kaiheila_link', 'model': 'text'}


@pytest.mark.browser
def test_account_manual_configuration_fields_show_only_for_custom(browser):
    driver = browser.driver
    browser.click('[data-page="accounts"]')
    browser.wait.until(lambda _: browser.find('#accounts').is_displayed())
    browser.click('#add-account')
    browser.wait.until(lambda _: browser.find('#account-dialog').is_displayed())
    field_ids = [
        'account-sdk', 'account-platform', 'account-model',
        'account-server-type', 'account-auto', 'account-debug',
    ]

    def manual_state():
        return driver.execute_script('''
            const details = document.querySelector('#account-form details.options-disclosure');
            const manual = document.getElementById('account-manual-fields');
            const ids = arguments[0];
            return {
              summary: details.querySelector('summary').textContent.trim(),
              open: details.open,
              hidden: manual.hidden,
              inDetails: details.contains(manual),
              allInManual: ids.every((id) => manual.contains(document.getElementById(id))),
              visible: ids.filter((id) => document.getElementById(id).checkVisibility()),
            };
        ''', field_ids)

    assert manual_state() == {
        'summary': '手动配置', 'open': False, 'hidden': True,
        'inDetails': True, 'allInManual': True, 'visible': [],
    }
    choose_account_preset(browser, '自定义')
    assert manual_state() == {
        'summary': '手动配置', 'open': True, 'hidden': False,
        'inDetails': True, 'allInManual': True, 'visible': field_ids,
    }
    choose_account_preset(browser, 'QQ官方/公域/V2')
    after_preset = manual_state()
    assert after_preset['hidden'] is True and after_preset['visible'] == []


@pytest.mark.browser
def test_account_field_grid_stretches_lone_last_field(browser):
    driver = browser.driver
    browser.click('[data-page="accounts"]')
    browser.wait.until(lambda _: browser.find('#accounts').is_displayed())
    browser.click('#add-account')
    browser.wait.until(lambda _: browser.find('#account-dialog').is_displayed())

    def metrics(selector):
        return driver.execute_script('''
            const grid = document.querySelector(arguments[0]);
            const items = [...grid.children];
            const bounds = grid.getBoundingClientRect();
            return {
              count: items.length,
              left: bounds.left,
              width: bounds.width,
              items: items.map((item) => {
                const rect = item.getBoundingClientRect();
                return {left: rect.left, width: rect.width};
              }),
            };
        ''', selector)

    single = metrics('#account-fields')
    assert single['count'] == 1
    assert abs(single['items'][0]['left'] - single['left']) <= 1
    assert abs(single['items'][0]['width'] - single['width']) <= 1

    choose_account_preset(browser, 'onebotV11/正向WS')
    odd = metrics('#account-fields')
    assert odd['count'] == 3
    assert abs(odd['items'][0]['width'] - odd['items'][1]['width']) <= 1
    assert abs(odd['items'][-1]['left'] - odd['left']) <= 1
    assert abs(odd['items'][-1]['width'] - odd['width']) <= 1


@pytest.mark.browser
def test_account_editor_reopens_custom_account_with_manual_fields(browser):
    driver = browser.driver
    browser.click('[data-page="accounts"]')
    browser.wait.until(lambda _: browser.find('#accounts').is_displayed())
    browser.click('#add-account')
    browser.wait.until(lambda _: browser.find('#account-dialog').is_displayed())
    choose_account_preset(browser, '自定义')
    choose_account_option(browser, '#account-model', '默认')
    for field, value in [
        ('id', '51088'), ('server.host', 'http://127.0.0.1'),
        ('server.port', '5700'), ('server.access_token', 'fixture-token-51088'),
    ]:
        browser.type_text(f'#account-form [data-field="{field}"]', value)
    browser.click('#account-form button[type="submit"]')
    browser.wait.until(lambda _: not browser.find('#account-dialog').is_displayed())
    browser.click('#save-accounts')
    browser.wait.until(lambda _: not browser.text('#accounts-dirty'))

    browser.click('#account-rows .actions button:nth-child(2)')
    browser.wait.until(lambda _: browser.find('#account-dialog').is_displayed())
    assert driver.execute_script('''return {
        custom: state.accountTypeCustom,
        levels: [...document.querySelectorAll('#account-type-levels select')].map((select) => select.value),
        open: document.querySelector('#account-form details.options-disclosure').open,
        hidden: document.getElementById('account-manual-fields').hidden,
        debug: document.getElementById('account-debug').checkVisibility(),
    }''') == {
        'custom': True, 'levels': ['custom'], 'open': True, 'hidden': False, 'debug': True,
    }


@pytest.mark.browser
@pytest.mark.parametrize('qr_device', ['desktop', 'touch'], indirect=True)
def test_terminal_qr_keeps_original_link_and_releases_image_on_escape(browser, tmp_path, qr_device):
    import qrcode
    from selenium.webdriver.common.keys import Keys

    bot = OlivOS.API.bot_info_T(id=23456, platform_sdk='onebot', platform_platform='qq',
                                platform_model='napcat_show_new')
    host = browser.host
    with host.lock:
        host.accounts[bot.hash] = bot
    image = tmp_path / 'data/terminal-qr.png'
    image.parent.mkdir(exist_ok=True)
    qrcode.make('fixture-terminal').save(image)
    url = f'http://127.0.0.1:{host.config["port"]}/api/health'

    def emit(event, **fields):
        host.consume(OlivOS.API.Control.packet('send', {'data': {
            'action': 'napcat', 'event': event, 'hash': bot.hash, **fields,
        }}))

    emit('init')
    emit('qrcode_url', url=url)
    browser.wait.until(lambda _: browser.find('#qr-link').is_displayed())
    emit('qrcode', path=str(image))
    blob = qr_blob(browser)
    assert str(bot.id) in browser.text('#qr-title')
    assert browser.attribute('#qr-link', 'href') == url
    assert not browser.find('#qr-actions').is_displayed() and not browser.find('#qr-status').is_displayed()
    assert_no_qq_jump(browser)
    browser.find('#qr-dialog [data-close]').send_keys(Keys.ESCAPE)
    browser.wait.until(lambda _: not browser.find('#qr-dialog').is_displayed())
    assert_revoked_blob(browser, blob)


@pytest.mark.browser
@pytest.mark.parametrize('dirty', [False, True], ids=['clean', 'confirmed-dirty'])
def test_account_qr_page_reload_deletes_session(browser, account_qr, dirty):
    if dirty:
        browser.click('#add-account')
        choose_account_preset(browser, 'QQ官方/公域/V2')
        browser.type_text('#account-form [data-field="id"]', '444444')
        browser.click('#account-form button[type="submit"]')
    quick_account_qr(browser)
    if dirty:
        account_confirm(browser, '一并保存')
    qr_blob(browser)
    session_path, = [path.removesuffix('/qrcode') for method, path, status in account_qr.calls
                     if method == 'GET' and path.endswith('/qrcode') and status == '200']
    browser.driver.refresh()
    browser.wait.until(lambda _: ('DELETE', session_path, '200') in account_qr.calls)
    with pytest.raises(KeyError):
        browser.host.qr_bind_manager.get_qr_png(session_path.rsplit('/', 1)[-1])
    assert not browser.host.account_path.exists()


@pytest.mark.browser
def test_qr_quick_account_applies_multiple_credentials_and_editor_warns(browser, account_qr):
    remote = account_qr.remote
    path = browser.host.account_path
    remote.credentials = [('11111111', 'secret-alpha'), ('22222222', 'secret-beta')]
    remote.status = 2
    quick_account_qr(browser)
    browser.wait.until(lambda _: path.is_file() and not browser.text('#accounts-dirty'))
    saved = json.loads(path.read_text(encoding='utf-8'))['account']
    assert {(str(row['id']), row['server']['access_token']) for row in saved} == {
        ('11111111', 'secret-alpha'), ('22222222', 'secret-beta'),
    }

    remote.credentials = [('33333333', 'secret-gamma'), ('44444444', 'secret-delta')]
    browser.click('#add-account')
    choose_account_preset(browser, 'QQ官方/公域/V2')
    browser.click('#account-qr-fill')
    browser.wait.until(lambda _: not browser.find('#qr-dialog').is_displayed())
    assert browser.find('#account-dialog').is_displayed()
    assert '44444444' in browser.text('#account-status')
    assert browser.attribute('#account-form [data-field="id"]', 'value') == '33333333'
    assert browser.attribute('#account-form [data-field="server.access_token"]', 'value') == 'secret-gamma'
    assert '33333333' not in browser.text('#account-rows')
    browser.click('#account-form button[type="submit"]')
    assert '33333333' in browser.text('#account-rows')
    browser.click('#refresh-accounts')
    account_confirm(browser, '放弃尚未应用')
    browser.wait.until(lambda _: not browser.text('#accounts-dirty'))


@pytest.mark.browser
def test_account_save_preserves_concurrent_edits_during_inflight_request(browser, account_qr):
    driver = browser.driver
    browser.click('#add-account')
    choose_account_preset(browser, 'QQ官方/公域/V2')
    browser.type_text('#account-form [data-field="id"]', '555555')
    browser.type_text('#account-form [data-field="server.access_token"]', 'secret-555')
    browser.click('#account-form button[type="submit"]')
    browser.wait.until(lambda _: browser.text('#accounts-dirty'))

    result = driver.execute_async_script('''
        const done = arguments[arguments.length - 1];
        const originalFetch = window.fetch;
        let releasePost = null;
        let postStarted = false;
        window.fetch = (path, options) => {
          if (path === '/api/accounts' && options?.method === 'POST') {
            postStarted = true;
            return new Promise((resolve, reject) => {
              releasePost = () => originalFetch(path, options).then(resolve, reject);
            });
          }
          return originalFetch(path, options);
        };
        const saving = saveAccounts();
        const waitStart = () => {
          if (!postStarted) return setTimeout(waitStart, 10);
          state.accounts[0].debug = true;
          dirty();
          releasePost();
          saving.then(() => {
            window.fetch = originalFetch;
            done({
              dirty: state.dirty,
              dirtyText: document.getElementById('accounts-dirty').textContent,
              debugKept: state.accounts[0].debug === true,
              notice: [...document.querySelectorAll('#toast-stack .toast-message')].at(-1)?.textContent || '',
            });
          }, (error) => {
            window.fetch = originalFetch;
            done({ error: String(error) });
          });
        };
        waitStart();
    ''')
    assert result.get('error') is None
    assert result['dirty'] is True
    assert result['dirtyText'] != ''
    assert result['debugKept'] is True
    assert '新的本地编辑' in result['notice']
    browser.click('#save-accounts')
    browser.wait.until(lambda _: not browser.text('#accounts-dirty'))
    saved, = json.loads(browser.host.account_path.read_text(encoding='utf-8'))['account']
    assert saved['debug'] is True


ACCOUNT_IDS = (51001, 51002, 51003)
ACCOUNT_IMPORT = '#account-import-dialog'
ACCOUNT_IMPORT_CANCEL = f'{ACCOUNT_IMPORT} .dialog-actions [data-close="account-import-dialog"]'


def transfer_account(account_id, **fields):
    row = {
        'id': account_id, 'sdk_type': 'onebot', 'platform_type': 'qq', 'model_type': 'default',
        'server': {'auto': False, 'type': 'post', 'host': 'http://127.0.0.1', 'port': 5700,
                   'access_token': f'fixture-token-{account_id}'},
        'password': f'fixture-password-{account_id}', 'extends': {}, 'enable': True, 'debug': False,
    }
    return dict(row, **fields)


def account_file_rows(host):
    return json.loads(host.account_path.read_text(encoding='utf-8'))['account']


def account_table(browser):
    return browser.driver.execute_script('''
        return Array.from(document.querySelectorAll('#account-rows .account-card'), row => ({
          id: (row.querySelector('.account-card-name') || row.querySelector('.account-card-id')).textContent.trim(),
          checked: row.querySelector('.account-select').checked,
          offline: row.querySelector('.account-status-badge').textContent.includes('离线'),
        }));
    ''')


def account_order(browser):
    return [int(row['id']) for row in account_table(browser)]


def selected_accounts(browser):
    return [int(row['id']) for row in account_table(browser) if row['checked']]


def account_row(position):
    return f'#account-rows .account-card:nth-child({position})'


def wait_account_menu_open(browser, selector):
    # .account-split-menu 展开时带有 select-menu-in（opacity 0 -> 1）入场动画，
    # 等动画结束后再断言 is_displayed() 或发送按键，避免在首帧透明态误判。
    browser.wait.until(lambda _: browser.driver.execute_script('''
        const menu = document.querySelector(arguments[0]);
        return !!menu && !menu.hidden &&
          menu.getAnimations().every(animation => animation.playState === 'finished');
    ''', selector) and browser.find(selector).is_displayed())


@pytest.fixture
def account_transfer(browser):
    from OlivOS.webUI import pageAPI

    rows = [transfer_account(account_id) for account_id in ACCOUNT_IDS]
    rows[0]['extends'] = {'retired': 'previous-fixture-value'}
    host = browser.host
    path = host.account_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'account': rows}), encoding='utf-8')
    with host.lock:
        host.accounts = pageAPI.load_accounts(host)

    browser.click('[data-page="accounts"]')
    browser.wait.until(lambda _: account_order(browser) == list(ACCOUNT_IDS))
    # 等进入账号页触发的 GET /api/accounts 和随后的 GET /api/status 完成，避免和首个用户操作竞争。
    browser.wait.until(lambda _: browser.driver.execute_script('''
        const requests = path => performance.getEntriesByName(new URL(path, location.href).href);
        const accounts = requests('/api/accounts');
        const status = requests('/api/status');
        return accounts.length >= 2 && status.length >= 2 &&
          status.at(-1).startTime >= accounts.at(-1).responseEnd;
    '''))
    return browser


def assert_card_layout(browser, selector, count, columns):
    metrics = browser.wait.until(lambda _: browser.driver.execute_script('''
        const cards = [...document.querySelectorAll(arguments[0])];
        if (cards.length !== arguments[1] || !cards[0].getClientRects().length) return null;
        const grid = cards[0].parentElement.getBoundingClientRect();
        const rects = cards.map(card => card.getBoundingClientRect());
        return {
          positions: rects.map(rect => [Math.round(rect.left), Math.round(rect.top)]),
          noOverflow: document.documentElement.scrollWidth <= innerWidth + 1 &&
            rects.every((rect, i) => rect.left >= grid.left - 1 && rect.right <= grid.right + 1 &&
              cards[i].scrollWidth <= cards[i].clientWidth + 1),
        };
    ''', selector, count))
    assert metrics['noOverflow'], metrics
    assert len({x for x, _ in metrics['positions']}) == columns, metrics
    assert len({y for _, y in metrics['positions']}) == (count + columns - 1) // columns, metrics


@pytest.mark.browser
def test_account_and_plugin_cards_adapt_from_one_to_multiple_columns(account_transfer):
    browser = account_transfer
    for width, columns in ((320, 1), (650, 2), (1600, 3)):
        set_viewport(browser, width, 800, mobile_device=width < 800)
        assert_card_layout(browser, '#account-rows .account-card', len(ACCOUNT_IDS), columns)

    with browser.host.lock:
        for index in range(3):
            browser.host.plugins[f'demo-{index}'] = [
                f'插件 {index}', '2.0.0', 'OlivOS', [], '说明' * 60, '', 1]
    browser.click('[data-page="plugins"]')
    for width, columns in ((1600, 4), (650, 2), (320, 1)):
        set_viewport(browser, width, 800, mobile_device=width < 800)
        assert_card_layout(browser, '#plugin-rows .plugin-card', 5, columns)


@pytest.mark.browser
def test_account_card_details_are_read_only_until_edit_is_selected(account_transfer):
    browser = account_transfer
    set_viewport(browser, 320, 700, mobile_device=True)
    view = f'{account_row(1)} .account-card-actions button:first-child'
    browser.click(view)
    info = '#account-info-dialog'
    assert browser.find(info).is_displayed()
    assert not browser.find('#account-dialog').is_displayed()
    details = browser.driver.execute_script('''
        return Object.fromEntries([...document.querySelectorAll('#account-details > div')]
          .map(item => [item.querySelector('dt').textContent, item.querySelector('dd').textContent]));
    ''')
    assert details['账号 ID'] == '51001'
    assert details['平台'] == 'qq'
    assert details['连接地址'] == 'http://127.0.0.1:5700'
    assert browser.wait.until(lambda _: browser.text('#account-connection') == '状态未知')
    assert 'fixture-token' not in browser.text(info)
    assert 'fixture-password' not in browser.text(info)
    assert not browser.driver.find_elements('css selector', f'{info} input, {info} textarea')
    browser.click('#account-info-edit-btn')
    assert not browser.find(info).is_displayed()
    assert browser.find('#account-dialog').is_displayed()
    assert browser.attribute('#account-form [data-field="id"]', 'value') == '51001'
    browser.click('#account-form button[data-close="account-dialog"]')
    assert not browser.text('#accounts-dirty')


@pytest.mark.browser
def test_account_card_ignores_a_failed_status_request_after_reopening_details(account_transfer):
    browser = account_transfer
    script = browser.driver.execute_script
    script('''
        const request = window.api;
        window.api = (url, ...args) => {
          if (url === '/api/status' && document.getElementById('account-info-dialog').open &&
              !window.rejectFirstAccountStatus) {
            return new Promise((_, reject) => {
              window.rejectFirstAccountStatus = () => reject(new Error('stale account status fixture'));
            });
          }
          return request(url, ...args);
        };
    ''')
    browser.click(f'{account_row(1)} .account-card-actions button:first-child')
    assert browser.text('#account-connection') == '正在读取…'
    browser.click('#account-info-dialog .dialog-title [data-close="account-info-dialog"]')
    browser.click(f'{account_row(2)} .account-card-actions button:first-child')
    browser.wait.until(lambda _: browser.text('#account-connection') == '状态未知')
    browser.driver.execute_async_script('''
        window.rejectFirstAccountStatus();
        requestAnimationFrame(() => requestAnimationFrame(arguments[0]));
    ''')
    assert '51002' in browser.text('#account-details')
    assert browser.text('#account-connection') == '状态未知'
    assert 'stale account status fixture' not in toast_text(browser)


@pytest.mark.browser
def test_offline_account_cards_keep_theme_indicator_when_selected(account_transfer):
    browser = account_transfer
    with browser.host.lock:
        for links, bot in enumerate(list(browser.host.accounts.values())[:2]):
            browser.host.runtime[f'fixture-link-{links}'] = SimpleNamespace(
                Proc_type='fixture', bot_info=bot, active_links=links)
    browser.click('#refresh-accounts')
    browser.wait.until(lambda _: browser.text(f'{account_row(1)} .account-status-badge') == '离线')
    assert browser.text(f'{account_row(2)} .account-status-badge') == '在线'
    browser.click(f'{account_row(1)} .account-select')

    rings = {'classic', 'console', 'olivos-neo-brutalism', 'olivos-tech', 'tactical-terminal'}
    stripes = {'fluent', 'dashboard', 'dense-ai', 'dense-ai-plus', 'olivos-avant-garde', 'prts'}
    driver = browser.driver
    for mode in ('light', 'dark'):
        for theme in sorted(rings | stripes):
            driver.execute_script('OlivOSThemes.apply(arguments[0]); OlivOSThemes.setMode(arguments[1]);', theme, mode)
            markers = driver.execute_script('''
                const cards = [...document.querySelectorAll('#account-rows .account-card')];
                const isRed = (color) => {
                  const [red, green, blue, alpha = 1] = color.match(/[\\d.]+/g).map(Number);
                  return alpha > 0 && red > Math.max(green, blue) + 20;
                };
                return cards.slice(0, 2).map(card => {
                  const border = getComputedStyle(card);
                  const before = getComputedStyle(card, '::before');
                  return {
                    ring: ['Top', 'Right', 'Bottom', 'Left'].every(side =>
                      parseFloat(border[`border${side}Width`]) > 0 && isRed(border[`border${side}Color`])),
                    stripe: before.content !== 'none' && parseFloat(before.width) > 0 &&
                      parseFloat(before.left) < card.clientWidth / 4 && isRed(before.backgroundColor),
                  };
                });
            ''')
            assert markers == [
                {'ring': theme in rings, 'stripe': theme in stripes},
                {'ring': False, 'stripe': False},
            ], (theme, mode, markers)
    assert selected_accounts(browser) == [51001]


@pytest.mark.browser
def test_empty_account_grid_spans_all_columns_and_disables_selection(browser):
    browser.click('[data-page="accounts"]')
    browser.wait.until(lambda _: browser.find('#account-rows .account-empty').is_displayed())
    assert browser.driver.execute_script('''
        const grid = document.querySelector('#account-rows').getBoundingClientRect();
        const empty = document.querySelector('#account-rows .account-empty').getBoundingClientRect();
        return Math.abs(grid.width - empty.width) < 1;
    ''')
    assert not browser.find('#accounts-select-all').is_enabled()
    assert not browser.find('#export-accounts-copy').is_enabled()
    assert not browser.find('#export-accounts-menu-toggle').is_enabled()


@pytest.mark.browser
def test_account_selection_and_export_menu_follow_current_rows(account_transfer):
    from selenium.webdriver.common.keys import Keys

    browser = account_transfer
    driver = browser.driver
    header = '#accounts-select-all'
    copy = '#export-accounts-copy'
    toggle = '#export-accounts-menu-toggle'
    export_menu = '#account-export-menu'
    add_menu = '#account-add-menu'
    assert browser.text(copy) == '复制所选'
    assert not browser.find(copy).is_enabled() and not browser.find(toggle).is_enabled()

    browser.click(f'{account_row(2)} .account-select')
    assert selected_accounts(browser) == [51002]
    assert driver.execute_script('return document.querySelector(arguments[0]).indeterminate', header)
    assert browser.text(copy) == '复制所选 (1)'
    assert browser.find(copy).is_enabled() and browser.find(toggle).is_enabled()

    browser.click('#add-account-menu-toggle')
    wait_account_menu_open(browser, add_menu)
    browser.click(toggle)
    assert not browser.find(add_menu).is_displayed()
    wait_account_menu_open(browser, export_menu)
    assert driver.execute_script('''
        const menu = document.querySelector('#account-export-menu').getBoundingClientRect();
        const toggle = document.querySelector('#export-accounts-menu-toggle').getBoundingClientRect();
        return menu.left >= 0 && Math.abs(menu.right - toggle.right) <= 1;
    ''')
    browser.click('#add-account-menu-toggle')
    assert not browser.find(export_menu).is_displayed()
    wait_account_menu_open(browser, add_menu)
    browser.click(toggle)
    wait_account_menu_open(browser, export_menu)
    browser.find('#account-export-clipboard').send_keys(Keys.ESCAPE)
    assert not browser.find(export_menu).is_displayed()
    assert driver.switch_to.active_element == browser.find(toggle).raw()
    browser.click(toggle)
    wait_account_menu_open(browser, export_menu)
    browser.click('[data-page="plugins"]')
    browser.wait.until(lambda _: browser.attribute(toggle, 'aria-expanded') == 'false')
    browser.click('[data-page="accounts"]')
    browser.wait.until(lambda _: not browser.find(copy).is_enabled())

    browser.click(header)
    assert selected_accounts(browser) == list(ACCOUNT_IDS)
    assert browser.attribute(header, 'checked') == 'true'
    assert not driver.execute_script('return document.querySelector(arguments[0]).indeterminate', header)
    assert browser.text(copy) == '复制所选 (3)'
    browser.click(header)
    assert selected_accounts(browser) == []
    assert not browser.find(copy).is_enabled() and not browser.find(toggle).is_enabled()

    browser.click(f'{account_row(2)} .account-select')
    browser.click(f'{account_row(2)} .actions button:nth-child(2)')
    browser.click('#account-form button[type="submit"]')
    browser.wait.until(lambda _: not browser.find('#account-dialog').is_displayed())
    assert selected_accounts(browser) == [51002]
    browser.click(f'{account_row(2)} .actions button:last-child')
    assert '删除账号 51002' in browser.text('#account-delete-dialog')
    browser.click('#account-delete-confirm')
    assert selected_accounts(browser) == []
    assert account_order(browser) == [51001, 51003]
    browser.click(f'{account_row(2)} .account-select')
    browser.click('#refresh-accounts')
    account_confirm(browser, '放弃尚未应用')
    browser.wait.until(lambda _: account_order(browser) == list(ACCOUNT_IDS))
    assert selected_accounts(browser) == []


@pytest.mark.browser
def test_keyboard_account_sort_keeps_handle_focus_and_persists_file_order(account_transfer):
    from selenium.webdriver.common.keys import Keys

    browser = account_transfer
    driver = browser.driver
    first = f'{account_row(1)} .account-drag-handle'
    second = f'{account_row(2)} .account-drag-handle'
    revision = driver.execute_script('return state.revision')
    old_rows = account_file_rows(browser.host)
    browser.click(f'{account_row(1)} .account-select')
    browser.find(first).send_keys(Keys.ARROW_UP)
    assert account_order(browser) == list(ACCOUNT_IDS)
    assert not browser.text('#accounts-dirty')

    browser.find(first).send_keys(Keys.ARROW_DOWN)
    assert account_order(browser) == [51002, 51001, 51003]
    assert driver.switch_to.active_element == browser.find(second).raw()
    assert selected_accounts(browser) == [51001]
    browser.find(second).send_keys(Keys.ARROW_UP)
    assert account_order(browser) == list(ACCOUNT_IDS)
    assert driver.switch_to.active_element == browser.find(first).raw()
    browser.find(first).send_keys(Keys.ARROW_DOWN)
    assert browser.text('#accounts-dirty') == '有未应用的修改'
    assert account_file_rows(browser.host) == old_rows

    browser.click('#save-accounts')
    browser.wait.until(lambda _: not browser.text('#accounts-dirty'))
    assert account_file_rows(browser.host) == [old_rows[1], old_rows[0], old_rows[2]]
    assert [bot.id for bot in browser.host.accounts.values()] == [51002, 51001, 51003]
    assert driver.execute_script('return state.revision') != revision
    assert selected_accounts(browser) == []
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#accounts').is_displayed())
    assert account_order(browser) == [51002, 51001, 51003]


def observe_account_pointer(browser):
    browser.driver.execute_script('''
        document.addEventListener('pointerdown', event => {
          const handle = event.target.closest('.account-drag-handle');
          if (handle) window.accountTestPointer = {
            handle, id: event.pointerId, type: event.pointerType, trusted: event.isTrusted,
          };
        }, true);
    ''')


def account_pointer_capture(browser, pointer_type):
    return browser.driver.execute_script('''
        const pointer = window.accountTestPointer;
        return !!pointer && pointer.trusted && pointer.type === arguments[0] &&
          pointer.handle.hasPointerCapture(pointer.id) &&
          pointer.handle.closest('.account-card').classList.contains('account-row-dragging');
    ''', pointer_type)


def account_drag_coordinates(browser):
    return browser.driver.execute_script('''
        const cards = [...document.querySelectorAll('#account-rows .account-card')];
        const row = cards[0].getBoundingClientRect();
        const handle = cards[0].querySelector('.account-drag-handle').getBoundingClientRect();
        const last = cards.at(-1).getBoundingClientRect();
        const x = Math.round(handle.left + handle.width / 2), y = Math.round(handle.top + handle.height / 2);
        return [x, y, Math.round(x + last.left - row.left + (last.width - row.width) / 2),
          Math.round(y + last.top - row.top + (last.height - row.height) / 2)];
    ''')


def mouse_account_pointer(browser, event_type, x, y):
    phase = {
        'mousePressed': {'button': 'left', 'buttons': 1, 'clickCount': 1},
        # Chromium CDP 的鼠标移动需同时传 button 和 buttons，才能把事件投递给已捕获指针的元素。
        'mouseMoved': {'button': 'left', 'buttons': 1},
        'mouseReleased': {'button': 'left', 'buttons': 0, 'clickCount': 1},
    }
    browser.driver.execute_cdp_cmd('Input.dispatchMouseEvent', dict(type=event_type, x=x, y=y, **phase[event_type]))


@pytest.mark.browser
def test_account_mouse_drag_uses_threshold_and_captures_outside_handle(account_transfer):
    browser = account_transfer
    browser.driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
        'features': [{'name': 'prefers-reduced-motion', 'value': 'no-preference'}],
    })
    set_viewport(browser, 1600, 900)
    browser.click(f'{account_row(1)} .account-select')
    observe_account_pointer(browser)
    x, y, target_x, target_y = account_drag_coordinates(browser)
    baseline = browser.driver.execute_script('''
        return [...document.querySelectorAll('#account-rows .account-card')]
          .map(card => card.getBoundingClientRect().toJSON());
    ''')
    assert baseline[0]['top'] == baseline[-1]['top'] and baseline[0]['left'] < baseline[-1]['left']
    mouse_account_pointer(browser, 'mousePressed', x, y)
    try:
        mouse_account_pointer(browser, 'mouseMoved', x, y + 2)
        assert not account_pointer_capture(browser, 'mouse')
    finally:
        mouse_account_pointer(browser, 'mouseReleased', x, y + 2)
    assert account_order(browser) == list(ACCOUNT_IDS)
    assert not browser.text('#accounts-dirty')

    mouse_account_pointer(browser, 'mousePressed', x, y)
    try:
        mouse_account_pointer(browser, 'mouseMoved', target_x, target_y)
        assert account_pointer_capture(browser, 'mouse')
        assert account_order(browser) == list(ACCOUNT_IDS)
        assert not browser.text('#accounts-dirty')
        motion = browser.driver.execute_script('''
            const rows = [...document.querySelectorAll('#account-rows .account-card')];
            const target = (node) => {
              const matrix = new DOMMatrixReadOnly(node.style.transform);
              return [matrix.m41, matrix.m42];
            };
            return {
              sorting: document.getElementById('account-rows').classList.contains('account-rows-sorting'),
              bodyDragging: document.body.classList.contains('account-dragging-active'),
              dragged: target(rows[0]),
              siblings: [target(rows[1]), target(rows[2])],
              siblingTransition: getComputedStyle(rows[1]).transitionProperty,
            };
        ''')
        assert motion['sorting'] and motion['bodyDragging']
        assert motion['dragged'] == pytest.approx([target_x - x, target_y - y])
        for i, shift in enumerate(motion['siblings'], start=1):
            assert shift == pytest.approx([baseline[i - 1]['left'] - baseline[i]['left'],
                                          baseline[i - 1]['top'] - baseline[i]['top']])
        assert 'transform' in motion['siblingTransition']
        browser.wait.until(lambda _: browser.driver.execute_script('''
            const slot = document.querySelector('#account-rows > .account-drop-slot:not([hidden])');
            if (!slot) return false;
            const rect = slot.getBoundingClientRect();
            const base = arguments[0];
            return ['left', 'top', 'width', 'height'].every(key => Math.abs(rect[key] - base[key]) < 1);
        ''', baseline[-1]))
    finally:
        mouse_account_pointer(browser, 'mouseReleased', target_x, target_y)
    assert account_order(browser) == [51002, 51003, 51001]
    assert selected_accounts(browser) == [51001]
    assert browser.text('#accounts-dirty') == '有未应用的修改'
    assert browser.driver.execute_script('''
        const rows = [...document.querySelectorAll('#account-rows .account-card')];
        const slots = document.querySelectorAll('#account-rows > .account-drop-slot');
        return !document.getElementById('account-rows').classList.contains('account-rows-sorting') &&
          !document.body.classList.contains('account-dragging-active') &&
          slots.length === 1 && slots[0].hidden && rows.every(row => row.style.transform === '');
    ''')


@pytest.mark.browser
def test_account_sort_animates_reorder_and_respects_reduced_motion(account_transfer):
    from selenium.webdriver.common.keys import Keys

    browser = account_transfer
    driver = browser.driver
    driver.execute_script('''
        const originalAnimate = Element.prototype.animate;
        window.accountSortAnimations = [];
        Element.prototype.animate = function(keyframes, options) {
          if (this.matches('#account-rows .account-card')) {
            window.accountSortAnimations.push({
              rowId: this.dataset.accountRowId,
              from: keyframes[0]?.transform || '',
              to: keyframes.at(-1)?.transform || '',
              duration: options?.duration || 0,
            });
          }
          return originalAnimate.call(this, keyframes, options);
        };
    ''')
    driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
        'features': [{'name': 'prefers-reduced-motion', 'value': 'no-preference'}],
    })
    try:
        browser.find(f'{account_row(1)} .account-drag-handle').send_keys(Keys.ARROW_DOWN)
        assert account_order(browser) == [51002, 51001, 51003]
        recorded = driver.execute_script('return window.accountSortAnimations')
        assert len(recorded) == 2
        assert all(item['from'].startswith('translate3d(') and item['to'] == 'translate3d(0, 0, 0)'
                   and item['duration'] > 0 for item in recorded)
        browser.wait.until(lambda _: driver.execute_script('''
            const rows = [...document.querySelectorAll('#account-rows .account-card')];
            return rows.every(row => !row.classList.contains('account-row-settling') &&
              row.getAnimations().every(animation => animation.playState === 'finished'));
        '''))

        driver.execute_script('window.accountSortAnimations = [];')
        driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
            'features': [{'name': 'prefers-reduced-motion', 'value': 'reduce'}],
        })
        browser.find(f'{account_row(2)} .account-drag-handle').send_keys(Keys.ARROW_UP)
        assert account_order(browser) == list(ACCOUNT_IDS)
        assert driver.execute_script('return window.accountSortAnimations') == []
    finally:
        driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {'features': []})


@pytest.mark.browser
def test_account_drag_defers_status_redraw_and_escape_keeps_selection(account_transfer):
    from selenium.webdriver.common.action_chains import ActionChains
    from selenium.webdriver.common.keys import Keys
    from selenium.webdriver.support.ui import WebDriverWait

    browser = account_transfer
    observe_account_pointer(browser)
    browser.click(f'{account_row(1)} .account-select')
    x, y, target_x, target_y = account_drag_coordinates(browser)
    mouse_account_pointer(browser, 'mousePressed', x, y)
    try:
        mouse_account_pointer(browser, 'mouseMoved', target_x, target_y)
        assert account_pointer_capture(browser, 'mouse')
        # 真正的状态轮询应读到连接变化，但拖动中的行要保持不动，直到 Escape 取消。
        with browser.host.lock:
            browser.host.runtime['fixture-link'] = SimpleNamespace(
                Proc_type='fixture', bot_info=next(iter(browser.host.accounts.values())), active_links=0)
            browser.host.update_available = True
        WebDriverWait(browser.driver, 15).until(lambda driver: driver.execute_script('''
            return document.querySelector('#update-status').textContent.includes('发现可用更新');
        '''))
        assert account_pointer_capture(browser, 'mouse')
        assert not account_table(browser)[0]['offline']
        assert selected_accounts(browser) == [51001]

        ActionChains(browser.driver).send_keys(Keys.ESCAPE).perform()
        browser.wait.until(lambda _: account_table(browser)[0]['offline'])
        assert not account_pointer_capture(browser, 'mouse')
    finally:
        mouse_account_pointer(browser, 'mouseReleased', target_x, target_y)
    assert account_order(browser) == list(ACCOUNT_IDS)
    assert selected_accounts(browser) == [51001]
    assert not browser.text('#accounts-dirty')


@pytest.mark.browser
@pytest.mark.parametrize('active', [False, True], ids=['before-threshold', 'dragging'])
def test_account_drag_defers_websocket_reload_until_window_blur(account_transfer, active):
    from OlivOS.webUI import pageAPI

    browser = account_transfer
    host = browser.host
    script = browser.driver.execute_script
    script('''
        const request = window.api;
        window.accountReloads = 0;
        window.api = (url, ...args) => {
          if (url === '/api/accounts') window.accountReloads++;
          return request(url, ...args);
        };
    ''')
    observe_account_pointer(browser)
    x, y, target_x, target_y = account_drag_coordinates(browser)
    mouse_account_pointer(browser, 'mousePressed', x, y)
    try:
        if active:
            mouse_account_pointer(browser, 'mouseMoved', target_x, target_y)
            assert account_pointer_capture(browser, 'mouse')
        rows = account_file_rows(host) + [transfer_account(51004)]
        with host.lock:
            host.account_path.write_text(json.dumps({'account': rows}), encoding='utf-8')
            host.accounts = pageAPI.load_accounts(host)
            host.publish('events', {'type': 'accounts'})
            sequence = host.sequence
        browser.wait.until(lambda _: script('return state.seenEvents.has(arguments[0])', sequence))
        assert script('return window.accountReloads') == 0
        assert account_order(browser) == list(ACCOUNT_IDS)
        assert account_pointer_capture(browser, 'mouse') == active
        script("window.dispatchEvent(new Event('blur'))")
        browser.wait.until(lambda _: account_order(browser) == [*ACCOUNT_IDS, 51004])
        assert script('return window.accountReloads') == 1
        mouse_account_pointer(browser, 'mouseMoved', target_x, target_y)
        assert not account_pointer_capture(browser, 'mouse')
        assert not browser.find('#account-rows > .account-drop-slot').is_displayed()
    finally:
        mouse_account_pointer(browser, 'mouseReleased', target_x, target_y)
    assert account_order(browser) == [*ACCOUNT_IDS, 51004]
    assert not browser.text('#accounts-dirty')


@pytest.mark.browser
def test_account_drag_scrolls_to_rows_below_the_viewport(account_transfer):
    browser = account_transfer
    driver = browser.driver
    set_viewport(browser, 600, 490)
    x, y, _, target = account_drag_coordinates(browser)
    bottom = driver.execute_script('return innerHeight')
    assert y < bottom < target
    observe_account_pointer(browser)
    assert driver.execute_script('''
        return document.elementFromPoint(arguments[0], arguments[1])?.matches('.account-drag-handle');
    ''', x, y)
    mouse_account_pointer(browser, 'mousePressed', x, y)
    try:
        mouse_account_pointer(browser, 'mouseMoved', x + 8, y + 10)
        assert account_pointer_capture(browser, 'mouse')
        pointer_top = driver.execute_script('''
            const card = document.querySelector('#account-rows .account-row-dragging');
            const top = card.getBoundingClientRect().top;
            document.getElementById('page-scroll').scrollTop += 60;
            return top;
        ''')
        browser.wait.until(lambda _: driver.execute_script('''
            const card = document.querySelector('#account-rows .account-row-dragging');
            return document.getElementById('page-scroll').scrollTop >= 60 &&
                Math.abs(card.getBoundingClientRect().top - arguments[0]) < 1;
        ''', pointer_top))
        mouse_account_pointer(browser, 'mouseMoved', x, bottom - 8)
        assert account_pointer_capture(browser, 'mouse')
        browser.wait.until(lambda _: driver.execute_script('''
            const main = document.getElementById('page-scroll');
            const slot = document.querySelector('#account-rows > .account-drop-slot:not([hidden])');
            const grid = document.getElementById('account-rows');
            const last = grid.querySelector('.account-card:last-of-type');
            return main.scrollTop > 0 && slot &&
                Math.abs(slot.getBoundingClientRect().top - (grid.getBoundingClientRect().top + last.offsetTop)) < 1;
        '''))
    finally:
        mouse_account_pointer(browser, 'mouseReleased', x, bottom - 8)
    assert account_order(browser) == [51002, 51003, 51001]


@pytest.mark.browser
def test_account_touch_drag_can_cancel_and_reorder_at_320px(account_transfer):
    browser = account_transfer
    driver = browser.driver
    set_viewport(browser, 320, 1200, mobile_device=True)
    assert driver.execute_script('''
        const handle = document.querySelector('#account-rows .account-drag-handle');
        const check = document.querySelector('#account-rows .account-select');
        const h = handle.getBoundingClientRect();
        const c = check.getBoundingClientRect();
        return innerWidth === 320 && document.documentElement.scrollWidth === innerWidth &&
          h.left >= 0 && h.right <= c.left && c.right <= innerWidth &&
          h.width >= 44 && h.height >= 44 && h.top < c.bottom && c.top < h.bottom &&
          getComputedStyle(handle).touchAction === 'none';
    ''')
    observe_account_pointer(browser)
    x, y, _, target = account_drag_coordinates(browser)

    def touch(event_type, point_y=None):
        points = [] if point_y is None else [{'x': x, 'y': point_y, 'id': 0}]
        driver.execute_cdp_cmd('Input.dispatchTouchEvent', {'type': event_type, 'touchPoints': points})

    driver.execute_cdp_cmd('Emulation.setTouchEmulationEnabled', {'enabled': True, 'maxTouchPoints': 1})
    try:
        touch('touchStart', y)
        touch('touchMove', target)
        browser.wait.until(lambda _: account_pointer_capture(browser, 'touch'))
        touch('touchCancel')
        assert account_order(browser) == list(ACCOUNT_IDS)
        assert not browser.text('#accounts-dirty')
        assert not account_pointer_capture(browser, 'touch')
        browser.wait.until(lambda _: driver.execute_script('''
            return [...document.querySelectorAll('#account-rows .account-card')].every(
              row => row.getAnimations().every(animation => animation.playState === 'finished'));
        '''))

        x, y, _, target = account_drag_coordinates(browser)
        assert driver.execute_script('''
            return document.elementFromPoint(arguments[0], arguments[1])?.matches('.account-drag-handle');
        ''', x, y)
        touch('touchStart', y)
        touch('touchMove', target)
        browser.wait.until(lambda _: account_pointer_capture(browser, 'touch'))
        assert browser.attribute('#sidebar-toggle', 'aria-expanded') == 'false'
        touch('touchEnd')
        assert account_order(browser) == [51002, 51003, 51001]
        assert browser.text('#accounts-dirty') == '有未应用的修改'
    finally:
        driver.execute_cdp_cmd('Emulation.setTouchEmulationEnabled', {'enabled': False})


def wait_account_export(browser, path, ids):
    """等待下载完整落盘：Chrome 会先创建文件，内容可能稍后才写完。"""

    def ready(_):
        try:
            text = path.read_text(encoding='utf-8')
            payload = json.loads(text)
            exported_ids = [int(row['id']) for row in payload['account']]
        except (OSError, UnicodeDecodeError, ValueError, KeyError, TypeError):
            return False
        return text if exported_ids == ids else False

    return browser.wait.until(ready)


def assert_account_export(text, ids):
    payload = json.loads(text)
    assert list(payload) == ['account']
    assert [int(row['id']) for row in payload['account']] == ids
    # Windows 剪贴板会转换换行；保留对 JSON 缩进和内容的严格检查。
    assert text.replace('\r\n', '\n') == json.dumps(payload, indent=2, ensure_ascii=False)
    for row in payload['account']:
        assert set(row) == set(transfer_account(row['id']))
        assert row['password'] == f'fixture-password-{row["id"]}'
        assert row['server']['access_token'] == f'fixture-token-{row["id"]}'


@pytest.mark.browser
def test_account_row_copy_and_batch_copy_use_browser_clipboard(account_transfer):
    from selenium.webdriver.common.keys import Keys

    browser = account_transfer
    driver = browser.driver
    origin = driver.execute_script('return location.origin')
    driver.execute_cdp_cmd('Browser.grantPermissions', {
        'origin': origin, 'permissions': ['clipboardReadWrite', 'clipboardSanitizedWrite'],
    })
    driver.execute_script('''
        const execCommand = document.execCommand.bind(document);
        document.execCommand = (command, ...args) => command === 'copy' ? false : execCommand(command, ...args);
    ''')

    def expect_copy(ids):
        browser.wait.until(lambda _: toast_text(browser) == f'已复制 {len(ids)} 个账号。')
        text = driver.execute_async_script('''
            const done = arguments[0];
            navigator.clipboard.readText().then(done, error => done({error: error.message}));
        ''')
        assert isinstance(text, str), text
        assert_account_export(text, ids)

    try:
        browser.click(f'{account_row(2)} .account-select')
        row_copy = f'{account_row(1)} .actions button:nth-child(3)'
        assert browser.text(row_copy) == '复制'
        browser.click(row_copy)
        expect_copy([51001])
        assert selected_accounts(browser) == [51002]
        assert not browser.find('#account-copy-fallback-dialog').is_displayed()

        browser.click(f'{account_row(1)} .account-select')
        browser.find(f'{account_row(1)} .account-drag-handle').send_keys(Keys.ARROW_DOWN)
        browser.click('#export-accounts-copy')
        expect_copy([51002, 51001])
        browser.click(f'{account_row(3)} .account-select')
        browser.click('#export-accounts-menu-toggle')
        browser.click('#account-export-clipboard')
        expect_copy([51002, 51001, 51003])
        open_clipboard_import(browser)
        preview = browser.wait.until(lambda _: import_list(browser))
        assert len(preview) == 3
        for row, account_id in zip(preview, [51002, 51001, 51003]):
            assert str(account_id) in row['text'] and '重复（覆盖）' in row['text']
        assert not browser.find('#account-import-text').is_displayed()
        browser.click(ACCOUNT_IMPORT_CANCEL)
    finally:
        driver.execute_cdp_cmd('Browser.resetPermissions', {})


@pytest.mark.browser
def test_account_export_strips_qsign_editor_metadata(account_transfer):
    from selenium.webdriver.common.keys import Keys

    browser = account_transfer
    driver = browser.driver
    browser.click(f'{account_row(1)} .actions button:nth-child(2)')
    browser.click('#account-form details > summary')
    server = {'addr': 'http://127.0.0.1:8080', 'key': 'fixture-signing-key'}
    browser.find('#account-extends').send_keys(Keys.CONTROL, 'a', Keys.NULL, Keys.BACKSPACE)
    browser.type_text('#account-extends', json.dumps({'qsign-server': [dict(server, _source_index=-1)]}))
    browser.click('#account-form button[type="submit"]')
    browser.wait.until(lambda _: not browser.find('#account-dialog').is_displayed())
    driver.execute_script('''
        Object.defineProperty(navigator, 'clipboard', {configurable: true, value: undefined});
        document.execCommand = () => false;
    ''')
    browser.click(f'{account_row(1)} .actions button:nth-child(3)')
    browser.wait.until(lambda _: browser.find('#account-copy-fallback-dialog').is_displayed())
    text = browser.attribute('#account-copy-fallback-text', 'value')
    assert_account_export(text, [51001])
    assert json.loads(text)['account'][0]['extends']['qsign-server'] == [server]


@pytest.mark.browser
@pytest.mark.parametrize('legacy_available', [True, False], ids=['legacy-copy', 'manual-copy'])
def test_account_copy_falls_back_when_clipboard_write_is_denied(account_transfer, legacy_available):
    browser = account_transfer
    driver = browser.driver
    driver.execute_script('''
        const legacyAvailable = arguments[0];
        const execCommand = document.execCommand.bind(document);
        window.accountTestCopy = [];
        Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {
          writeText: () => {
            window.accountTestCopy.push('writeText');
            return Promise.reject(new DOMException('Denied', 'NotAllowedError'));
          },
        }});
        document.execCommand = (command, ...args) => {
          if (command !== 'copy') return execCommand(command, ...args);
          const field = document.activeElement;
          window.accountTestCopy.push('execCommand', field.value.slice(field.selectionStart, field.selectionEnd));
          return legacyAvailable;
        };
    ''', legacy_available)
    browser.click(f'{account_row(1)} .actions button:nth-child(3)')
    calls = browser.wait.until(lambda _: driver.execute_script(
        'return window.accountTestCopy.length === 3 && window.accountTestCopy'))
    assert calls[:2] == ['writeText', 'execCommand']
    assert_account_export(calls[2], [51001])
    dialog = '#account-copy-fallback-dialog'
    if legacy_available:
        assert not browser.find(dialog).is_displayed()
    else:
        browser.wait.until(lambda _: browser.find(dialog).is_displayed())
        assert driver.execute_script('''
            const text = document.querySelector('#account-copy-fallback-text');
            return document.activeElement === text && text.readOnly &&
              text.selectionStart === 0 && text.selectionEnd === text.value.length && text.value;
        ''') == calls[2]
        browser.click(f'{dialog} .dialog-actions button')
        assert not browser.find(dialog).is_displayed()


def clipboard_import_value(browser, value=None, *, denied=False):
    browser.driver.execute_script('''
        const [text, denied] = arguments;
        Object.defineProperty(navigator, 'clipboard', {configurable: true, value: text === null && !denied
          ? undefined : {readText: () => denied
            ? Promise.reject(new DOMException('Denied', 'NotAllowedError')) : Promise.resolve(text)}});
    ''', value, denied)


def open_clipboard_import(browser):
    browser.click('#add-account-menu-toggle')
    browser.click('#account-import-clipboard')
    browser.wait.until(lambda _: browser.find(ACCOUNT_IMPORT).is_displayed())


def import_list(browser):
    return browser.driver.execute_script('''
        return Array.from(document.querySelectorAll('#account-import-list li'), row => {
          const box = row.querySelector('input[type="checkbox"]');
          return {text: row.innerText, checked: box.checked, disabled: box.disabled};
        });
    ''')


def import_checkbox(preview, account_id):
    position = next(i for i, row in enumerate(preview, 1) if str(account_id) in row['text'])
    return f'#account-import-list li:nth-child({position}) input[type="checkbox"]'


def upload_account_json(browser, path):
    from selenium.webdriver.common.by import By

    driver = browser.driver
    driver.execute_cdp_cmd('Page.setInterceptFileChooserDialog', {'enabled': True})
    try:
        browser.click('#add-account-menu-toggle')
        browser.click('#account-import-file-trigger')
        # WebDriver 为真实文件输入选择本地文件，应用仍负责读取、校验和清空输入。
        driver.find_element(By.ID, 'account-import-file').send_keys(str(path.resolve()))
        browser.wait.until(lambda _: browser.find(ACCOUNT_IMPORT).is_displayed())
        browser.wait.until(lambda _: not browser.attribute('#account-import-file', 'value'))
    finally:
        driver.execute_cdp_cmd('Page.setInterceptFileChooserDialog', {'enabled': False})


@pytest.mark.browser
def test_account_json_download_and_repeated_upload_round_trip(account_transfer, tmp_path):
    from selenium.webdriver.common.keys import Keys

    browser = account_transfer
    driver = browser.driver
    downloads = tmp_path / 'downloads'
    downloads.mkdir()
    path = downloads / 'account.json'
    driver.execute_cdp_cmd('Browser.setDownloadBehavior', {'behavior': 'allow', 'downloadPath': str(downloads)})
    try:
        browser.find(f'{account_row(1)} .account-drag-handle').send_keys(Keys.ARROW_DOWN)
        browser.click('#accounts-select-all')
        browser.click('#export-accounts-menu-toggle')
        browser.click('#account-export-file')
        text = wait_account_export(browser, path, [51002, 51001, 51003])
        assert_account_export(text, [51002, 51001, 51003])
    finally:
        driver.execute_cdp_cmd('Browser.setDownloadBehavior', {'behavior': 'default'})

    for _ in range(2):
        upload_account_json(browser, path)
        preview = browser.wait.until(lambda _: import_list(browser))
        assert len(preview) == 3
        for row, account_id in zip(preview, [51002, 51001, 51003]):
            assert str(account_id) in row['text'] and '重复（覆盖）' in row['text']
            assert row['checked'] and not row['disabled']
        browser.click(ACCOUNT_IMPORT_CANCEL)
        assert not browser.find(ACCOUNT_IMPORT).is_displayed()
    assert account_order(browser) == [51002, 51001, 51003]
    assert [row['id'] for row in account_file_rows(browser.host)] == list(ACCOUNT_IDS)


@pytest.mark.browser
@pytest.mark.parametrize(('content', 'error'), [
    (b'not JSON', r'JSON|解析'),
    (b' ' * (1024 * 1024 + 1), r'1\s*Mi?B|大小|过大|超过'),
    (b'{"account": {}}', r'account|数组|格式'),
], ids=['invalid-json', 'oversize', 'invalid-wrapper'])
def test_account_file_import_reports_invalid_input(account_transfer, tmp_path, content, error):
    browser = account_transfer
    path = tmp_path / 'invalid.json'
    path.write_bytes(content)
    upload_account_json(browser, path)
    browser.wait.until(lambda _: re.search(error, browser.text('#account-import-error')))
    assert import_list(browser) == [] and not browser.find('#account-import-confirm').is_enabled()
    assert account_order(browser) == list(ACCOUNT_IDS)
    assert not browser.text('#accounts-dirty')


@pytest.mark.browser
@pytest.mark.parametrize('shape', ['wrapped', 'array', 'single'])
def test_clipboard_account_import_always_previews_before_staging(account_transfer, shape):
    browser = account_transfer
    account_id = 123456789012345678 if shape == 'single' else 51004
    row = transfer_account(account_id)
    clipboard_import_value(browser, json.dumps({'wrapped': {'account': [row]}, 'array': [row], 'single': row}[shape]))
    open_clipboard_import(browser)
    preview, = browser.wait.until(lambda _: import_list(browser))
    assert all(text in preview['text'] for text in ('新增', str(account_id), 'qq', 'onebot', 'default'))
    assert preview['checked'] and not preview['disabled']
    assert not browser.find('#account-import-text').is_displayed()
    assert browser.text('#account-import-confirm') == '确认导入（新增 1，覆盖 0）'
    assert account_order(browser) == list(ACCOUNT_IDS)
    assert not browser.text('#accounts-dirty')

    browser.click('#account-import-confirm')
    assert not browser.find(ACCOUNT_IMPORT).is_displayed()
    assert account_order(browser) == [*ACCOUNT_IDS, account_id]
    assert browser.text('#accounts-dirty') == '有未应用的修改'
    assert [row['id'] for row in account_file_rows(browser.host)] == list(ACCOUNT_IDS)


@pytest.mark.browser
@pytest.mark.parametrize(('value', 'denied'), [(None, False), (None, True), ('', False), ('{', False)],
                         ids=['unavailable', 'permission-denied', 'empty', 'invalid-json'])
def test_clipboard_account_import_opens_manual_paste_and_can_cancel(account_transfer, value, denied):
    from selenium.webdriver.common.keys import Keys

    browser = account_transfer
    if denied:
        set_viewport(browser, 320, 640, mobile_device=True)
    clipboard_import_value(browser, value, denied=denied)
    open_clipboard_import(browser)
    browser.wait.until(lambda _: '解析 JSON' in browser.text('#account-import-error'))
    assert not browser.find('#account-import-confirm').is_enabled()
    field = '#account-import-text'
    assert browser.driver.switch_to.active_element == browser.find(field).raw()
    if denied:
        assert browser.driver.execute_script('''
            const rect = document.querySelector('#account-import-dialog').getBoundingClientRect();
            return innerWidth === 320 && rect.left >= 0 && rect.right <= innerWidth &&
              rect.top >= 0 && rect.bottom <= innerHeight;
        ''')
    browser.find(field).send_keys(Keys.CONTROL, 'a', Keys.NULL, Keys.BACKSPACE)
    browser.type_text(field, json.dumps(transfer_account(51004)))
    browser.click('#account-import-parse')
    preview, = browser.wait.until(lambda _: import_list(browser))
    assert '新增' in preview['text'] and '51004' in preview['text']
    assert not browser.text('#account-import-error')
    browser.click(ACCOUNT_IMPORT_CANCEL)
    assert not browser.find(ACCOUNT_IMPORT).is_displayed()
    assert account_order(browser) == list(ACCOUNT_IDS)
    assert not browser.text('#accounts-dirty')


@pytest.mark.browser
def test_account_import_merges_duplicates_sanitizes_and_selectively_replaces_drafts(account_transfer):
    browser = account_transfer
    driver = browser.driver
    original = account_file_rows(browser.host)
    local_hash = driver.execute_script('return state.accounts[0].hash')

    # 先建立尚未保存的账号；下一次预览必须和当前草稿而不是磁盘比对。
    clipboard_import_value(browser, json.dumps(transfer_account(51004)))
    open_clipboard_import(browser)
    browser.click('#account-import-confirm')
    browser.click(f'{account_row(1)} .account-select')

    earlier = transfer_account(51001, password='fixture-discarded-password')
    latest = transfer_account(51001, hash='fixture-foreign-hash', password='fixture-new-password')
    latest['server']['access_token'] = 'fixture-new-access-token'
    added = transfer_account(51005, hash='fixture-new-foreign-hash', extends={
        'qsign-server': [{'addr': 'http://127.0.0.1:8080', 'key': 'fixture-qsign-key', '_source_index': -99}],
    })
    masked = transfer_account(51006, password='********')
    malformed = transfer_account({'password': 'fixture-invalid-id-password'})
    payload = [earlier, transfer_account(51002, enable=False), latest, masked, added,
               transfer_account(51004, debug=True), malformed]
    clipboard_import_value(browser, json.dumps({'account': payload}))
    set_viewport(browser, 320, 568, mobile_device=True)
    open_clipboard_import(browser)
    preview = browser.wait.until(lambda _: import_list(browser))
    assert len(preview) == 6
    assert sum(row['disabled'] for row in preview) == 2
    assert all(row['checked'] != row['disabled'] for row in preview)
    assert sum('重复（覆盖）' in row['text'] for row in preview) == 3
    assert sum('无效' in row['text'] for row in preview) == 2
    assert any('新增' in row['text'] and '51005' in row['text'] for row in preview)
    assert any('51006' in row['text'] and re.search(r'脱敏|占位', row['text']) for row in preview)
    counts = browser.text('#account-import-counts')
    assert counts == '总数 7 / 新增 1 / 重复 3 / 无效 2 / 已合并批内重复 1 条'
    assert browser.text('#account-import-confirm') == '确认导入（新增 1，覆盖 3）'
    assert driver.execute_script('''
        const confirm = document.querySelector('#account-import-confirm');
        const rect = confirm.getBoundingClientRect();
        const hit = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2);
        return innerWidth === 320 && innerHeight === 568 && rect.left >= 0 && rect.right <= innerWidth &&
          rect.top >= 0 && rect.bottom <= innerHeight && confirm.contains(hit);
    ''')
    dialog = browser.text(ACCOUNT_IMPORT)
    for private in (earlier['password'], latest['password'], latest['server']['access_token'],
                    original[0]['password'], original[0]['server']['access_token'], 'fixture-qsign-key',
                    'fixture-invalid-id-password', 'fixture-foreign-hash', '********', 'previous-fixture-value'):
        assert private not in dialog

    added_checkbox = import_checkbox(preview, 51005)
    skipped_checkbox = import_checkbox(preview, 51002)
    browser.click('#account-import-uncheck-conflicts')
    assert browser.text('#account-import-confirm') == '确认导入（新增 1，覆盖 0）'
    browser.click(added_checkbox)
    assert not browser.find('#account-import-confirm').is_enabled()
    browser.click('#account-import-check-conflicts')
    assert browser.text('#account-import-confirm') == '确认导入（新增 0，覆盖 3）'
    browser.click(added_checkbox)
    browser.click(skipped_checkbox)
    assert browser.text('#account-import-confirm') == '确认导入（新增 1，覆盖 2）'

    browser.click('#account-import-confirm')
    assert not browser.find(ACCOUNT_IMPORT).is_displayed()
    assert account_order(browser) == [*ACCOUNT_IDS, 51004, 51005]
    assert selected_accounts(browser) == [51001]
    assert driver.execute_script('return [state.accounts[0].hash, state.accounts.at(-1).hash ?? null]') == [
        local_hash, None,
    ]
    assert browser.text('#accounts-dirty') == '有未应用的修改'
    assert account_file_rows(browser.host) == original

    browser.click('#save-accounts')
    browser.wait.until(lambda _: not browser.text('#accounts-dirty'))
    saved = account_file_rows(browser.host)
    assert [row['id'] for row in saved] == [*ACCOUNT_IDS, 51004, 51005]
    assert saved[0]['password'] == latest['password']
    assert saved[0]['server']['access_token'] == latest['server']['access_token']
    assert saved[0].get('extends', {}) == {}
    assert driver.execute_script('return state.accounts[0].hash') == local_hash
    assert saved[1:3] == original[1:3]
    assert saved[3]['debug'] is True
    assert saved[4]['extends']['qsign-server'] == [{'addr': 'http://127.0.0.1:8080', 'key': 'fixture-qsign-key'}]
    assert selected_accounts(browser) == []


@pytest.mark.browser
def test_account_transfer_review_edge_cases(account_transfer):
    browser = account_transfer
    driver = browser.driver

    # 1) 导出菜单展开时点击主按钮「复制所选」必须同时关闭下拉菜单，且异步双触发降级弹窗不抛 InvalidStateError。
    driver.execute_script('''
        window.accountCopyRejects = [];
        Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {
          writeText: () => new Promise((_, reject) => {
            window.accountCopyRejects.push(() => reject(new DOMException('Denied', 'NotAllowedError')));
          }),
        }});
        document.execCommand = () => false;
    ''')
    browser.click(f'{account_row(1)} .account-select')
    browser.click('#export-accounts-menu-toggle')
    wait_account_menu_open(browser, '#account-export-menu')
    browser.click('#export-accounts-copy')
    assert not browser.find('#account-export-menu').is_displayed()
    assert browser.attribute('#export-accounts-menu-toggle', 'aria-expanded') == 'false'
    browser.click('#export-accounts-copy')
    browser.wait.until(lambda _: driver.execute_script('return window.accountCopyRejects.length === 2'))
    driver.execute_script('for (const reject of window.accountCopyRejects) reject();')
    browser.wait.until(lambda _: browser.find('#account-copy-fallback-dialog').is_displayed())
    assert not driver.find_elements('css selector', '#toast-stack .toast')
    browser.click('#account-copy-fallback-dialog .dialog-actions button')
    assert not browser.find('#account-copy-fallback-dialog').is_displayed()

    # 2) 未保存的编辑草稿带前导零 ID 和字符串端口时，导出端口应归一化为整数且导入预览能正确识别重复与无差异。
    browser.click('#add-account')
    browser.find('#account-form [data-field="id"]').send_keys('0051009')
    browser.click('#account-form details > summary')
    browser.type_text('#account-form [data-field="server.host"]', 'http://127.0.0.1')
    browser.type_text('#account-form [data-field="server.port"]', '5700')
    browser.type_text('#account-form [data-field="server.access_token"]', 'fixture-token-51009')
    browser.click('#account-form button[type="submit"]')
    browser.wait.until(lambda _: not browser.find('#account-dialog').is_displayed())
    exported = json.loads(driver.execute_script('return accountExportText([state.accounts.at(-1)])'))
    assert exported['account'][0]['server']['port'] == 5700
    assert isinstance(exported['account'][0]['server']['port'], int)

    clipboard_import_value(browser, json.dumps([exported['account'][0], {'id': ''}]))
    open_clipboard_import(browser)
    preview = browser.wait.until(lambda _: import_list(browser))
    assert len(preview) == 2
    assert '重复（覆盖）' in preview[0]['text'] and '51009' in preview[0]['text'] and '配置相同' in preview[0]['text']
    assert '无效' in preview[1]['text'] and '账号 —' in preview[1]['text'] and '— / — / —' in preview[1]['text']
    browser.click(ACCOUNT_IMPORT_CANCEL)
    assert not browser.find(ACCOUNT_IMPORT).is_displayed()

    # 3) 剪贴板导入超过 1 MB 时在前端直接给出明确提示，不落到 413 通用错误。
    clipboard_import_value(browser, '{"x":"' + 'a' * (1024 * 1024) + '"}')
    open_clipboard_import(browser)
    browser.wait.until(lambda _: re.search(r'1\s*Mi?B|超过', browser.text('#account-import-error')))
    assert '413' not in browser.text('#account-import-error')
    browser.click(ACCOUNT_IMPORT_CANCEL)
    assert not browser.find(ACCOUNT_IMPORT).is_displayed()

    # 4) 账号启用开关圆点在开启与关闭状态下均应垂直居中且左右边距对称。
    assert driver.execute_script('''
        const sw = document.querySelector('#account-rows .switch');
        const track = getComputedStyle(sw);
        const thumb = getComputedStyle(sw, '::before');
        const rect = sw.getBoundingClientRect();
        const borderX = parseFloat(track.borderLeftWidth) + parseFloat(track.borderRightWidth);
        const borderY = parseFloat(track.borderTopWidth) + parseFloat(track.borderBottomWidth);
        const padX = parseFloat(track.paddingLeft) + parseFloat(track.paddingRight);
        const padY = parseFloat(track.paddingTop) + parseFloat(track.paddingBottom);
        const thumbW = parseFloat(thumb.width);
        const thumbH = parseFloat(thumb.height);
        const tx = new DOMMatrixReadOnly(thumb.transform).m41;
        const leftInset = parseFloat(track.borderLeftWidth) + parseFloat(track.paddingLeft);
        const rightGapChecked = rect.width - (leftInset + tx + thumbW);
        return track.display.endsWith('flex') && track.alignItems === 'center' &&
          Math.abs((rect.height - borderY - padY) - thumbH) < 0.5 &&
          Math.abs(leftInset - rightGapChecked) < 0.5 &&
          Math.abs((rect.width - borderX - padX) - (thumbW + tx)) < 0.5;
    ''')


@pytest.mark.browser
def test_mobile_custom_select_menu_opens_above_and_fits_viewport(browser):
    driver = browser.driver
    set_viewport(browser, 320, 568)
    driver.execute_script('''
        const select = document.createElement('select');
        select.id = 'edge-select';
        select.setAttribute('data-searchable', '');
        for (let index = 0; index < 12; index += 1) {
          select.append(new Option(`选项 ${index}`, `v${index}`));
        }
        Object.assign(select.style, {
          position: 'fixed', left: '8px', top: '330px', width: '190px', zIndex: '100',
        });
        document.body.append(select);
        enhanceSelects(document);
    ''')
    browser.click('#edge-select')
    browser.wait.until(lambda _: driver.execute_script(
        'return !!document.querySelector(".select-menu.opens-above")'))
    browser.wait.until(lambda _: driver.execute_script(
        'return document.querySelector(".select-menu").getAnimations()'
        '.every(item => item.playState === "finished")'))
    geometry = driver.execute_script('''
        const menu = document.querySelector('.select-menu');
        const select = document.getElementById('edge-select');
        const menuRect = menu.getBoundingClientRect();
        const selectRect = select.getBoundingClientRect();
        return {
          inViewport: menuRect.left >= 8 && menuRect.top >= 8 &&
            menuRect.right <= innerWidth - 8 && menuRect.bottom <= innerHeight - 8,
          aboveSelect: menuRect.bottom <= selectRect.top - 4,
          touchHeight: selectRect.height >= 44 &&
            document.getElementById('sidebar-toggle').getBoundingClientRect().height >= 44,
          fitsPage: document.documentElement.scrollWidth <= innerWidth,
        };
    ''')
    assert geometry == {
        'inViewport': True, 'aboveSelect': True, 'touchHeight': True, 'fitsPage': True,
    }
    browser.find('.select-menu input').send_keys('v11')
    assert driver.execute_script('''
        const menu = document.querySelector('.select-menu');
        const option = menu.querySelector('[data-active="true"]');
        const anchor = document.getElementById('edge-select').getBoundingClientRect();
        return option?.textContent === '选项 11' && menu.getBoundingClientRect().top >= anchor.bottom &&
          getComputedStyle(menu).opacity === '1' && !menu.getAnimations().length;
    ''')
    driver.execute_script('''
        closeSelectMenu();
        document.getElementById('edge-select').remove();
    ''')


@pytest.mark.browser
def test_desktop_sidebar_collapses_and_persists(browser):
    driver = browser.driver
    width = driver.execute_script(
        "return document.getElementById('sidebar').getBoundingClientRect().width")
    main_width = driver.execute_script(
        "return document.querySelector('main').getBoundingClientRect().width")
    browser.click('#sidebar-toggle')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('shell').dataset.sidebarCollapsed === 'true'"))
    browser.wait.until(lambda _: driver.execute_script('''
        const sidebar = document.getElementById('sidebar');
        const pluginNav = document.getElementById('plugin-navigation');
        return sidebar.getBoundingClientRect().width < 70 &&
          getComputedStyle(pluginNav).visibility === 'hidden' &&
          getComputedStyle(pluginNav).pointerEvents === 'none' &&
          [...document.querySelectorAll('#sidebar .sidebar-footer > .sidebar-action')].every(
            button => Math.abs(button.getBoundingClientRect().height - 44) < 0.5);
    '''))
    assert browser.find('#sidebar-toggle').get_attribute('aria-expanded') == 'false'
    assert browser.find('#sidebar-toggle').get_attribute('aria-label') == '展开侧边栏'
    # 收起后插件页导航变成默认隐藏的浮层，仍保留内容供窄栏入口再次打开。
    plugin_nav = driver.execute_script('''
        const nav = document.getElementById('plugin-navigation');
        const style = getComputedStyle(nav);
        return {
          display: style.display,
          opacity: Number(style.opacity),
          visibility: style.visibility,
          pointerEvents: style.pointerEvents,
          transitionDuration: style.transitionDuration,
        };
    ''')
    assert plugin_nav['display'] != 'none', plugin_nav
    assert plugin_nav['opacity'] < 0.05, plugin_nav
    assert plugin_nav['visibility'] == 'hidden', plugin_nav
    assert plugin_nav['pointerEvents'] == 'none', plugin_nav
    assert plugin_nav['transitionDuration'] == '0s', plugin_nav
    assert driver.execute_script(
        "return getComputedStyle(document.querySelector('.sidebar-footer')).display") == 'flex'
    theme_toggle = browser.find('#sidebar [data-theme-toggle]')
    logout = browser.find('#logout')
    assert theme_toggle.is_displayed() and theme_toggle.is_enabled()
    assert logout.is_displayed() and logout.is_enabled()
    initial_theme = driver.execute_script('return document.documentElement.dataset.theme')
    theme_toggle.click()
    browser.wait.until(lambda _: driver.execute_script(
        'return document.documentElement.dataset.theme') != initial_theme)
    assert driver.execute_script('''
        const buttons = [...document.querySelectorAll('#sidebar .sidebar-footer > .sidebar-action')];
        return buttons.length === 3 && buttons.every(button => {
          const rect = button.getBoundingClientRect();
          return rect.width >= 44 && rect.height === 44 &&
            [...button.querySelectorAll('svg')].some(icon => icon.getBoundingClientRect().width > 0);
        });
    ''')
    # 标签不能退回 display: none，而是收敛成 0 宽并透明，才能跟着折叠动画一起淡出。
    labels = driver.execute_script('''
        return [...document.querySelectorAll('#sidebar .sidebar-action-label')].map(label => {
          const style = getComputedStyle(label);
          return {
            text: label.textContent.trim(),
            display: style.display,
            opacity: Number(style.opacity),
            width: label.getBoundingClientRect().width,
          };
        });
    ''')
    assert labels
    for label in labels:
        assert label['display'] != 'none', labels
        assert label['opacity'] < 0.05, labels
        assert label['width'] < 1, labels
    assert driver.execute_script(
        "return document.querySelector('main').getBoundingClientRect().width") > main_width
    assert width > 150

    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('shell').dataset.sidebarCollapsed === 'true'"))
    assert driver.execute_script(
        "return document.getElementById('sidebar').getBoundingClientRect().width < 100")
    assert browser.find('#sidebar-toggle').get_attribute('aria-expanded') == 'false'


@pytest.mark.browser
def test_desktop_sidebar_collapse_transitions_instead_of_jumping(browser):
    driver = browser.driver
    # 该用例专门验证过渡效果，固定成「允许动画」，避免系统开了减少动态效果时必然失败。
    driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
        'features': [{'name': 'prefers-reduced-motion', 'value': 'no-preference'}]})
    expanded = driver.execute_script(
        "return document.getElementById('sidebar').getBoundingClientRect().width")
    plugin_expanded = driver.execute_script(
        "return document.getElementById('plugin-navigation').getBoundingClientRect().height")
    assert expanded > 150
    assert plugin_expanded > 40

    sample_script = """
        const done = arguments[0];
        const aside = document.getElementById('sidebar');
        const logo = aside.querySelector('.brand-logo');
        const navBtn = aside.querySelector('#navigation button[data-page="dashboard"]');
        const navIcon = navBtn.querySelector('.nav-icon');
        const pluginNav = document.getElementById('plugin-navigation');
        const footerBtn = aside.querySelector('.sidebar-footer > .sidebar-action');
        const footerIcon = footerBtn.querySelector('svg');
        const snap = () => ({
          asideW: aside.getBoundingClientRect().width,
          logoX: logo.getBoundingClientRect().left,
          navIconX: navIcon.getBoundingClientRect().left,
          navBtnH: navBtn.getBoundingClientRect().height,
          footerIconX: footerIcon.getBoundingClientRect().left,
          footerBtnH: footerBtn.getBoundingClientRect().height,
          pluginDisp: getComputedStyle(pluginNav).display,
          pluginH: pluginNav.getBoundingClientRect().height,
          pluginOp: Number(getComputedStyle(pluginNav).opacity),
          pluginVis: getComputedStyle(pluginNav).visibility,
        });
        const frames = [snap()];
        const start = performance.now();
        document.getElementById('sidebar-toggle').click();
        frames.push(snap());
        function step() {
          frames.push(snap());
          if (performance.now() - start < 420) requestAnimationFrame(step);
          else done(frames);
        }
        requestAnimationFrame(step);
    """

    collapse = driver.execute_async_script(sample_script)
    # 收缩全程：宽度与插件页面平滑过渡，图标单调左移（不往外跳也不回弹），插件页面不瞬间消失。
    assert any(expanded - 5 > frame['asideW'] > 70 for frame in collapse), collapse
    assert collapse[-1]['asideW'] < 70, collapse[-1]
    assert all(frame['pluginDisp'] != 'none' for frame in collapse), collapse
    # 窄栏浮层是固定定位的独立面板，不能再拿高度收缩判断动画；收起时应立即隐藏避免闪现。
    assert collapse[-1]['pluginVis'] == 'hidden' and collapse[-1]['pluginOp'] < 0.05, collapse[-1]
    for key in ('logoX', 'navIconX', 'footerIconX'):
        assert all(b[key] <= a[key] + 0.6 for a, b in zip(collapse, collapse[1:])), (key, collapse)
    assert all(b['footerBtnH'] >= a['footerBtnH'] - 0.6 for a, b in zip(collapse, collapse[1:])), collapse
    assert all(abs(frame['navBtnH'] - collapse[0]['navBtnH']) < 0.6 for frame in collapse), collapse

    expand = driver.execute_async_script(sample_script)
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('shell').dataset.sidebarCollapsed === 'false'"))
    # 展开全程：宽度与插件页面平滑恢复，图标单调右移，插件页面不在窄栏里撑高回流。
    assert any(70 < frame['asideW'] < expanded - 5 for frame in expand), expand
    assert abs(expand[-1]['asideW'] - expanded) < 1, expand[-1]
    assert all(frame['pluginH'] <= plugin_expanded + 2 for frame in expand if frame['asideW'] > 70), expand
    assert abs(expand[-1]['pluginH'] - plugin_expanded) < 2 and expand[-1]['pluginOp'] > 0.95, expand[-1]
    assert expand[-1]['pluginVis'] == 'visible', expand[-1]
    # 首帧仍是 64px 宽的收起布局，切回展开样式时允许一次布局重排；从侧栏开始变宽后必须单调右移。
    expanding = [frame for frame in expand if frame['asideW'] > 70]
    for key in ('logoX', 'navIconX', 'footerIconX'):
        assert all(b[key] >= a[key] - 0.6 for a, b in zip(expanding, expanding[1:])), (key, expanding)
    assert all(b['footerBtnH'] <= a['footerBtnH'] + 0.6 for a, b in zip(expanding, expanding[1:])), expanding


@pytest.mark.browser
def test_sidebar_reversal_keeps_page_aligned_and_scrollable(browser):
    driver = browser.driver
    driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
        'features': [{'name': 'prefers-reduced-motion', 'value': 'no-preference'}]})
    try:
        set_viewport(browser, 1280, 720)
        browser.click('[data-page="themes"]')
        browser.wait.until(lambda _: browser.find('#theme-list').is_displayed())
        result = driver.execute_async_script('''
            const done = arguments[0];
            const rail = document.getElementById('sidebar');
            const main = document.querySelector('#shell > main');
            const toggle = document.getElementById('sidebar-toggle');
            const start = rail.getBoundingClientRect().width;
            toggle.click();
            requestAnimationFrame(() => requestAnimationFrame(() => {
              const before = rail.getBoundingClientRect().right;
              toggle.click();
              const after = rail.getBoundingClientRect().right;
              const gap = Math.abs(main.getBoundingClientRect().left - after);
              Promise.allSettled([...rail.getAnimations(), ...main.getAnimations()].map(a => a.finished))
                .then(() => done({before, after, gap, start,
                  end: rail.getBoundingClientRect().right,
                  left: main.getBoundingClientRect().left,
                  expanded: toggle.getAttribute('aria-expanded')}));
            }));
        ''')
        assert abs(result['before'] - result['after']) < 1 and result['gap'] < 1, result
        assert result['expanded'] == 'true' and result['end'] == result['left'] == result['start'], result
        assert driver.execute_script('''
            const scroll = document.getElementById('page-scroll');
            scroll.scrollTop = scroll.scrollHeight;
            const card = document.querySelector('#theme-list .theme-card:last-child');
            const rect = card.getBoundingClientRect();
            const hit = document.elementFromPoint(rect.left + 20, rect.bottom - 20);
            return scroll.scrollTop > 0 && hit?.closest('.theme-card') === card;
        ''')
    finally:
        driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {'features': []})
        set_viewport(browser, 1440, 900)


@pytest.mark.browser
def test_mobile_sidebar_drawer_opens_closes_and_returns_focus(browser):
    driver = browser.driver
    set_viewport(browser, 390, 844)
    assert browser.find('#sidebar-toggle').get_attribute('aria-expanded') == 'false'
    assert driver.execute_script(
        "return document.getElementById('sidebar').getAttribute('aria-hidden')") == 'true'

    browser.click('#sidebar-toggle')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('shell').dataset.sidebarOpen === 'true'"))
    assert browser.find('#sidebar-toggle').get_attribute('aria-expanded') == 'true'
    assert driver.execute_script(
        "return document.getElementById('sidebar').getAttribute('aria-hidden')") == 'false'
    assert driver.execute_script('return document.body.classList.contains("sidebar-open")')
    assert driver.execute_script('return document.activeElement.id') == 'sidebar-close'
    assert driver.execute_script(
        "return getComputedStyle(document.getElementById('sidebar-backdrop')).visibility") == 'visible'
    assert driver.execute_script(
        "return document.elementFromPoint(innerWidth - 10, innerHeight / 2).id") == 'sidebar-backdrop'

    driver.execute_script("document.elementFromPoint(innerWidth - 10, innerHeight / 2).click()")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('shell').dataset.sidebarOpen === 'false'"))
    assert driver.execute_script('return document.body.classList.contains("sidebar-open")') is False
    assert driver.execute_script('return document.activeElement.id') == 'sidebar-toggle'

    browser.click('#sidebar-toggle')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('shell').dataset.sidebarOpen === 'true'"))
    driver.execute_script(
        "document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}))")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('shell').dataset.sidebarOpen === 'false'"))
    assert driver.execute_script('return document.activeElement.id') == 'sidebar-toggle'


def drawer_touch(browser, phase, x=None, y=None, *, timestamp=None):
    points = [] if x is None else [{'x': x, 'y': y, 'id': 0}]
    params = {'type': phase, 'touchPoints': points}
    if timestamp is not None:
        params['timestamp'] = timestamp
    browser.driver.execute_cdp_cmd('Input.dispatchTouchEvent', params)


def close_sidebar(browser):
    # 触摸滑动会抑制紧随其后的合成 click；CDP 触摸序列不一定生成该 click，
    # 因此按侧栏实际状态重试关闭，避免第一次点击被吞掉后一直等待。
    script = browser.driver.execute_script

    def closed(_):
        if script('return document.getElementById("sidebar").getBoundingClientRect().right <= 0'):
            return True
        browser.click('#sidebar-close')
        return script('return document.getElementById("sidebar").getBoundingClientRect().right <= 0')

    browser.wait.until(closed)


@pytest.mark.browser
def test_mobile_sidebar_scrollbar_hides_with_drawer(browser):
    driver = browser.driver
    set_viewport(browser, 390, 700, mobile_device=True)
    browser.open_sidebar()
    driver.execute_script("""
        const scroll = document.querySelector('#sidebar .sidebar-scroll');
        const filler = document.createElement('div');
        filler.id = 'sidebar-scroll-probe';
        filler.style.height = '1200px';
        scroll.append(filler);
        scroll.scrollTop = scroll.scrollHeight;
    """)
    browser.wait.until(lambda _: driver.execute_script("""
        const sidebar = document.getElementById('sidebar').getBoundingClientRect();
        const thumb = [...document.querySelectorAll(
          '#overlay-scrollbars .overlay-scrollbar[data-axis="y"]')]
          .find((node) => !node.hidden && node.dataset.visible === 'true' &&
            Math.abs(parseFloat(node.style.left) - (sidebar.right - 9)) <= 2);
        window.__sidebarScrollThumb = thumb;
        return Boolean(thumb);
    """))
    close_sidebar(browser)
    assert driver.execute_script(
        "return window.__sidebarScrollThumb?.hidden === true")
    assert driver.execute_script("""
        return [...document.querySelectorAll(
          '#overlay-scrollbars .overlay-scrollbar[data-axis="y"]')]
          .every((node) => node.hidden || node.dataset.visible !== 'true');
    """)

    browser.open_sidebar()
    driver.execute_script("""
        const scroll = document.querySelector('#sidebar .sidebar-scroll');
        scroll.scrollTop = 0;
        scroll.scrollTop = scroll.scrollHeight;
    """)
    browser.wait.until(lambda _: driver.execute_script("""
        const sidebar = document.getElementById('sidebar').getBoundingClientRect();
        return [...document.querySelectorAll(
          '#overlay-scrollbars .overlay-scrollbar[data-axis="y"]')]
          .some((node) => !node.hidden && node.dataset.visible === 'true' &&
            Math.abs(parseFloat(node.style.left) - (sidebar.right - 9)) <= 2);
    """))
    driver.execute_script("""
        document.getElementById('sidebar-scroll-probe')?.remove();
        delete window.__sidebarScrollThumb;
    """)


@pytest.mark.browser
def test_mobile_sidebar_scrollbar_hides_when_swiped_closed(browser):
    driver = browser.driver
    set_viewport(browser, 390, 700, mobile_device=True)
    browser.open_sidebar()
    driver.execute_script("""
        const scroll = document.querySelector('#sidebar .sidebar-scroll');
        const filler = document.createElement('div');
        filler.id = 'sidebar-scroll-probe';
        filler.style.height = '1200px';
        scroll.append(filler);
        scroll.scrollTop = scroll.scrollHeight;
    """)
    browser.wait.until(lambda _: driver.execute_script("""
        const sidebar = document.getElementById('sidebar').getBoundingClientRect();
        const thumb = [...document.querySelectorAll(
          '#overlay-scrollbars .overlay-scrollbar[data-axis="y"]')]
          .find((node) => !node.hidden && node.dataset.visible === 'true' &&
            Math.abs(parseFloat(node.style.left) - (sidebar.right - 9)) <= 2);
        window.__sidebarScrollThumb = thumb;
        return Boolean(thumb);
    """))
    y = driver.execute_script(
        "return document.querySelector('#sidebar .sidebar-scroll').getBoundingClientRect().top + 200")
    drawer_touch(browser, 'touchStart', 250, y)
    drawer_touch(browser, 'touchMove', 40, y)
    drawer_touch(browser, 'touchEnd')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('sidebar').getBoundingClientRect().right <= 0"))
    assert driver.execute_script(
        "return window.__sidebarScrollThumb?.hidden === true")
    driver.execute_script("""
        document.getElementById('sidebar-scroll-probe')?.remove();
        delete window.__sidebarScrollThumb;
    """)


def wait_for_desktop_sidebar(browser, *, collapsed):
    # 状态标记在动画开始前就已更新；按钮随主栏移动，等两栏都到位再按坐标点击。
    browser.wait.until(lambda driver: driver.execute_script('''
        const collapsed = arguments[0];
        const shell = document.getElementById('shell');
        const sidebar = document.getElementById('sidebar');
        const main = shell.querySelector('main');
        const width = collapsed ? '--sidebar-collapsed-width' : '--sidebar-width';
        const target = parseFloat(getComputedStyle(sidebar).getPropertyValue(width));
        return shell.dataset.sidebarCollapsed === String(collapsed)
          && Math.abs(sidebar.getBoundingClientRect().width - target) < 1
          && Math.abs(main.getBoundingClientRect().left - sidebar.getBoundingClientRect().right) < 1
          && [sidebar, main].every(el => el.getAnimations().every(a => a.playState === 'finished'));
    ''', collapsed))


@pytest.mark.browser
def test_desktop_sidebar_scrollbar_hides_when_collapsed(browser):
    driver = browser.driver
    set_viewport(browser, 1280, 700)
    driver.execute_script('setSidebarCollapsed(false, false)')
    wait_for_desktop_sidebar(browser, collapsed=False)
    driver.execute_script("""
        const scroll = document.querySelector('#sidebar .sidebar-scroll');
        const filler = document.createElement('div');
        filler.id = 'sidebar-scroll-probe';
        filler.style.height = '1200px';
        scroll.append(filler);
        scroll.scrollTop = scroll.scrollHeight;
    """)
    browser.wait.until(lambda _: driver.execute_script("""
        const sidebar = document.getElementById('sidebar').getBoundingClientRect();
        const thumb = [...document.querySelectorAll(
          '#overlay-scrollbars .overlay-scrollbar[data-axis="y"]')]
          .find((node) => !node.hidden && node.dataset.visible === 'true' &&
            Math.abs(parseFloat(node.style.left) - (sidebar.right - 9)) <= 2);
        window.__sidebarScrollThumb = thumb;
        return Boolean(thumb);
    """))
    browser.click('#sidebar-toggle')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('shell').dataset.sidebarCollapsed === 'true'"))
    assert driver.execute_script(
        "return window.__sidebarScrollThumb?.hidden === true")
    wait_for_desktop_sidebar(browser, collapsed=True)
    browser.click('#sidebar-toggle')
    wait_for_desktop_sidebar(browser, collapsed=False)
    # 展开动画期间定位滚动条会把滑块留在中间位置；等宽度稳定后再滚动，
    # 让 scroll 监听按最终布局重新定位滑块。
    driver.execute_script("""
        const scroll = document.querySelector('#sidebar .sidebar-scroll');
        scroll.scrollTop = 0;
        scroll.scrollTop = scroll.scrollHeight;
    """)
    browser.wait.until(lambda _: driver.execute_script("""
        const sidebar = document.getElementById('sidebar').getBoundingClientRect();
        return [...document.querySelectorAll(
          '#overlay-scrollbars .overlay-scrollbar[data-axis="y"]')]
          .some((node) => !node.hidden && node.dataset.visible === 'true' &&
            Math.abs(parseFloat(node.style.left) - (sidebar.right - 9)) <= 2);
    """))
    driver.execute_script("""
        document.getElementById('sidebar-scroll-probe')?.remove();
        delete window.__sidebarScrollThumb;
    """)


@pytest.mark.browser
def test_mobile_sidebar_swipe_follows_and_settles_after_short_drag(browser, qr_device):
    script = browser.driver.execute_script
    y = script('return document.getElementById("dashboard").getBoundingClientRect().top + 24')
    width = script('return document.getElementById("sidebar").getBoundingClientRect().width')

    def visible_width():
        return script('return document.getElementById("sidebar").getBoundingClientRect().right')

    def expect_preview(distance):
        # 在手指仍按下时测真实位置与遮罩，不以最终开关状态代替跟手验证。
        browser.wait.until(lambda _: abs(visible_width() - distance) <= 9)
        opacity = script('return Number(getComputedStyle(document.getElementById("sidebar-backdrop")).opacity)')
        assert opacity == pytest.approx(distance / width, abs=0.03)

    drawer_touch(browser, 'touchStart', 84, y)
    drawer_touch(browser, 'touchMove', 274, y)
    expect_preview(190)
    drawer_touch(browser, 'touchMove', 112, y)
    expect_preview(28)
    drawer_touch(browser, 'touchEnd')
    browser.wait.until(lambda _: visible_width() <= 0)
    assert browser.attribute('#sidebar-toggle', 'aria-expanded') == 'false'

    # 从屏幕中间偏左起手；第一小段带一点斜向，下一段转为明确横向。
    drawer_touch(browser, 'touchStart', 133, y)
    drawer_touch(browser, 'touchMove', 139, y + 6)
    drawer_touch(browser, 'touchMove', 178, y + 10)
    expect_preview(45)
    drawer_touch(browser, 'touchEnd')
    browser.wait.until(lambda _: visible_width() >= width - 1)
    assert browser.attribute('#sidebar-toggle', 'aria-expanded') == 'true'

    # 左半边经常正好落在导航行；拖动只能关抽屉，不能把这次手势当成点击。
    def nav_point():
        return script('''
            const button = document.querySelector('#navigation [data-page="accounts"]');
            const rect = button.getBoundingClientRect();
            const x = rect.left + 34;
            const y = rect.top + rect.height / 2;
            return document.elementFromPoint(x, y)?.closest('button') === button ? [x, y] : null;
        ''')

    x, y = browser.wait.until(lambda _: nav_point())
    assert x < width / 4
    drawer_touch(browser, 'touchStart', x, y)
    drawer_touch(browser, 'touchMove', x - 38, y)
    expect_preview(width - 38)
    drawer_touch(browser, 'touchMove', x - 18, y)
    expect_preview(width - 18)
    drawer_touch(browser, 'touchEnd')
    browser.wait.until(lambda _: visible_width() >= width - 1)
    assert browser.attribute('#sidebar-toggle', 'aria-expanded') == 'true'

    drawer_touch(browser, 'touchStart', x, y)
    drawer_touch(browser, 'touchMove', x - 6, y + 6)
    drawer_touch(browser, 'touchMove', x - 34, y + 10)
    expect_preview(width - 34)
    drawer_touch(browser, 'touchEnd')
    browser.wait.until(lambda _: visible_width() <= 0)
    assert browser.attribute('#sidebar-toggle', 'aria-expanded') == 'false'
    assert script('return document.activeElement.id') == 'sidebar-toggle'
    assert browser.find('#dashboard').is_displayed()
    browser.open_sidebar()
    # 真实鼠标点击仍可使用；触屏轻点由独立用例验证，避免 CDP 连续拖动后的手势抑制窗口。
    browser.click('#navigation [data-page="accounts"]')
    browser.wait.until(lambda _: browser.find('#accounts').is_displayed())


@pytest.mark.browser
def test_mobile_sidebar_swipe_navigation_still_accepts_touch_tap(browser, qr_device):
    browser.open_sidebar()
    x, y = browser.driver.execute_script('''
        const rect = document.querySelector('#navigation [data-page="accounts"]').getBoundingClientRect();
        return [rect.left + 55, rect.top + rect.height / 2];
    ''')
    drawer_touch(browser, 'touchStart', x, y)
    drawer_touch(browser, 'touchEnd')
    browser.wait.until(lambda _: browser.find('#accounts').is_displayed())


@pytest.mark.browser
def test_mobile_sidebar_swipe_open_closes_on_single_backdrop_tap(browser, qr_device):
    script = browser.driver.execute_script
    y = script('return document.getElementById("dashboard").getBoundingClientRect().top + 24')
    width = script('return document.getElementById("sidebar").getBoundingClientRect().width')
    # 在遮罩可见区下方放一个探针按钮，验证单次轻点遮罩立刻关闭且绝不穿透。
    tx, ty = script("""
        const sbWidth = document.getElementById('sidebar').getBoundingClientRect().width;
        const x = Math.round(sbWidth + (window.innerWidth - sbWidth) / 2);
        const btn = document.createElement('button');
        btn.id = 'swipe-backdrop-probe';
        btn.type = 'button';
        btn.textContent = 'probe';
        btn.style.cssText = `position:fixed;left:${x - 24}px;top:120px;width:48px;height:48px;z-index:5;`;
        btn.addEventListener('click', () => { window._underBackdropClicked = true; });
        document.body.append(btn);
        return [x, 144];
    """)
    try:
        for trial in range(3):
            drawer_touch(browser, 'touchStart', 72, y)
            drawer_touch(browser, 'touchMove', 120, y + 6)
            browser.wait.until(lambda _: script(
                'return document.getElementById("sidebar").getBoundingClientRect().right') > 20)
            drawer_touch(browser, 'touchMove', 230, y + 12)
            drawer_touch(browser, 'touchEnd')
            browser.wait.until(lambda _: script(
                'return document.getElementById("shell").dataset.sidebarOpen === "true" && '
                'document.getElementById("sidebar").getBoundingClientRect().right >= arguments[0] - 1',
                width))
            hit_id = script(
                'return document.elementFromPoint(arguments[0], arguments[1])?.id',
                tx,
                ty,
            )
            assert hit_id == 'sidebar-backdrop'
            script('window._underBackdropClicked = false')
            drawer_touch(browser, 'touchStart', tx, ty)
            drawer_touch(browser, 'touchEnd')
            browser.wait.until(lambda _: script(
                'return document.getElementById("shell").dataset.sidebarOpen === "false" && '
                'document.getElementById("sidebar").getBoundingClientRect().right <= 0'))
            assert script('return window._underBackdropClicked') is False, trial
    finally:
        script('document.getElementById("swipe-backdrop-probe")?.remove()')


@pytest.mark.browser
@pytest.mark.parametrize('hold', [0.015, 0.25], ids=['quick', 'held'])
def test_mobile_sidebar_swipe_commits_short_flick_but_not_held_drag(browser, qr_device, hold):
    script = browser.driver.execute_script
    y = script('return document.getElementById("dashboard").getBoundingClientRect().top + 24')
    start = time.time() - 0.5
    drawer_touch(browser, 'touchStart', 133, y, timestamp=start)
    drawer_touch(browser, 'touchMove', 163, y, timestamp=start + 0.03)
    browser.wait.until(lambda _: script('return document.querySelector("#sidebar").getBoundingClientRect().right') > 20)
    drawer_touch(browser, 'touchEnd', timestamp=start + 0.03 + hold)
    opened = hold < 0.08
    browser.wait.until(lambda _: script('''
        const drawer = document.querySelector('#sidebar');
        const rect = drawer.getBoundingClientRect();
        return arguments[0] ? rect.left >= -1 : rect.right <= 0;
    ''', opened))
    assert browser.attribute('#sidebar-toggle', 'aria-expanded') == str(opened).lower()


@pytest.mark.browser
def test_mobile_sidebar_swipe_suppresses_button_click_and_preserves_vertical_scroll(browser, qr_device):
    script = browser.driver.execute_script
    browser.open_sidebar()
    browser.click('[data-page="accounts"]')
    browser.wait.until(lambda _: browser.find('#accounts').is_displayed())
    browser.wait.until(lambda _: script('return document.getElementById("sidebar").getBoundingClientRect().right <= 0'))
    x, y = script('''
        const button = document.getElementById('add-account').getBoundingClientRect();
        return [button.left + button.width / 2, button.top + button.height / 2];
    ''')
    assert script('return document.elementFromPoint(arguments[0], arguments[1]).id', x, y) == 'add-account'
    drawer_touch(browser, 'touchStart', x, y)
    drawer_touch(browser, 'touchMove', x + 40, y)
    drawer_touch(browser, 'touchMove', x + 195, y)
    browser.wait.until(lambda _: script('return document.getElementById("sidebar").getBoundingClientRect().right > 60'))
    drawer_touch(browser, 'touchEnd')
    browser.driver.execute_async_script('requestAnimationFrame(() => requestAnimationFrame(arguments[0]))')
    assert script('return document.querySelector("#accounts").hidden') is False
    assert not browser.find('#account-dialog').is_displayed()
    browser.wait.until(lambda _: browser.attribute('#sidebar-toggle', 'aria-expanded') == 'true')
    close_sidebar(browser)
    browser.click('#add-account')
    assert browser.find('#account-dialog').is_displayed()
    browser.click('#account-form button[data-close="account-dialog"]')

    browser.open_sidebar()
    browser.click('[data-page="dashboard"]')
    browser.wait.until(lambda _: browser.find('#dashboard').is_displayed())
    set_viewport(browser, 390, 480, mobile_device=True)
    browser.wait.until(lambda _: script('return document.getElementById("sidebar").getBoundingClientRect().right <= 0'))
    x, y = script('''
        document.getElementById('page-scroll').scrollTop = 0;
        const card = document.querySelector('#status-cards .card:nth-child(3)');
        const rect = card.getBoundingClientRect();
        const x = rect.left + rect.width / 2;
        const y = Math.min(rect.bottom - 10, innerHeight - 30);
        return card.contains(document.elementFromPoint(x, y)) ? [x, y] : null;
    ''')
    assert script('''
        const scroll = document.getElementById('page-scroll');
        return scroll.scrollHeight - scroll.clientHeight;
    ''') > 40
    drawer_touch(browser, 'touchStart', x, y)
    try:
        drawer_touch(browser, 'touchMove', x + 3, y - 18)
        drawer_touch(browser, 'touchMove', x + 10, y - 57)
        drawer_touch(browser, 'touchMove', x + 28, y - 145)
        browser.wait.until(lambda _: script(
            "return document.getElementById('page-scroll').scrollTop > 30"))
        assert script('return document.getElementById("sidebar").getBoundingClientRect().right <= 0')
    finally:
        drawer_touch(browser, 'touchEnd')
    assert browser.attribute('#sidebar-toggle', 'aria-expanded') == 'false'


@pytest.mark.browser
def test_mobile_account_card_swipe_opens_sidebar_without_opening_details(account_transfer):
    browser = account_transfer
    driver = browser.driver
    set_viewport(browser, 390, 700, mobile_device=True)
    driver.execute_cdp_cmd('Emulation.setTouchEmulationEnabled', {'enabled': True, 'maxTouchPoints': 1})
    try:
        x, y = driver.execute_script('''
            const card = document.querySelector('#account-rows .account-card');
            card.scrollIntoView({block: 'center'});
            const button = card.querySelector('.account-card-actions button');
            const rect = button.getBoundingClientRect();
            const x = rect.left + rect.width / 2, y = rect.top + rect.height / 2;
            return button.contains(document.elementFromPoint(x, y)) ? [x, y] : null;
        ''')
        drawer_touch(browser, 'touchStart', x, y)
        try:
            drawer_touch(browser, 'touchMove', x + 40, y)
            drawer_touch(browser, 'touchMove', x + 165, y)
            browser.wait.until(lambda _: driver.execute_script(
                'return document.getElementById("sidebar").getBoundingClientRect().right > 60'))
        finally:
            drawer_touch(browser, 'touchEnd')
        browser.wait.until(lambda _: browser.attribute('#sidebar-toggle', 'aria-expanded') == 'true')
        assert not browser.find('#account-info-dialog').is_displayed()
        assert account_order(browser) == list(ACCOUNT_IDS)
        assert not browser.text('#accounts-dirty')
    finally:
        driver.execute_cdp_cmd('Emulation.setTouchEmulationEnabled', {'enabled': False})


@pytest.mark.browser
def test_mobile_plugin_timezone_label_swipe_stays_in_options_popover(browser, qr_device):
    script = browser.driver.execute_script
    browser.open_sidebar()
    browser.click('[data-page="plugins"]')
    browser.click('#plugin-options-toggle')
    browser.wait.until(lambda _: browser.find('#plugin-schedule-timezone').is_enabled())
    browser.wait.until(lambda _: script('return document.getElementById("sidebar").getBoundingClientRect().right <= 0'))
    x, y = script('''
        const label = document.querySelector('label[for="plugin-schedule-timezone"]');
        const rect = label.getBoundingClientRect();
        const x = rect.left + Math.min(64, rect.width / 2), y = rect.top + rect.height / 2;
        return document.elementFromPoint(x, y) === label ? [x, y] : null;
    ''')
    drawer_touch(browser, 'touchStart', x, y)
    drawer_touch(browser, 'touchMove', x + 80, y)
    drawer_touch(browser, 'touchMove', x + 160, y)
    drawer_touch(browser, 'touchEnd')
    assert browser.attribute('#sidebar-toggle', 'aria-expanded') == 'false'
    assert browser.attribute('#plugin-options-toggle', 'aria-expanded') == 'true'
    assert not script('return !!document.querySelector(".select-menu")')
    browser.click('label[for="plugin-schedule-timezone"]')
    assert browser.attribute('#plugin-schedule-timezone', 'aria-expanded') == 'true'


@pytest.mark.browser
@pytest.mark.parametrize('delta', [165, -110], ids=['right-opens', 'left-stays-closed'])
@pytest.mark.parametrize('page,selector', [
    ('plugins', '#plugin-rows .plugin-card'),
    ('themes', '#theme-list .theme-card[data-theme-id="fluent"]'),
])
def test_mobile_card_routes_swipe_without_activating_card(browser, qr_device, delta, page, selector):
    script = browser.driver.execute_script
    browser.open_sidebar()
    browser.click(f'[data-page="{page}"]')
    browser.wait.until(lambda _: script('return document.querySelector(arguments[0]) && '
                                        'document.getElementById("sidebar").getBoundingClientRect().right <= 0',
                                        selector))
    theme = script('return document.documentElement.dataset.themeId')
    x, y = browser.wait.until(lambda _: script('''
        const card = document.querySelector(arguments[0]);
        card.scrollIntoView({block: 'center'});
        const rect = card.getBoundingClientRect();
        const x = Math.max(120, rect.left + 24), y = rect.top + 25;
        return card.contains(document.elementFromPoint(x, y)) ? [x, y] : null;
    ''', selector))
    drawer_touch(browser, 'touchStart', x, y)
    try:
        drawer_touch(browser, 'touchMove', x + delta // 3, y)
        drawer_touch(browser, 'touchMove', x + delta, y)
        if delta > 0:
            browser.wait.until(lambda _: script(
                'return document.getElementById("sidebar").getBoundingClientRect().right > 60'))
    finally:
        drawer_touch(browser, 'touchEnd')
    browser.wait.until(lambda _: browser.attribute('#sidebar-toggle', 'aria-expanded') == str(delta > 0).lower())
    assert not script('return !!document.querySelector("dialog[open]")')
    assert script('return document.documentElement.dataset.themeId') == theme


@pytest.mark.browser
@pytest.mark.parametrize('target', ['host-header', 'iframe'])
def test_mobile_plugin_page_sidebar_swipe_uses_header_not_frame(browser, qr_device, target):
    script = browser.driver.execute_script
    browser.select()
    browser.type_text('#draft', 'plugin keeps its input')
    browser.driver.switch_to.default_content()
    browser.wait.until(lambda _: script('''
        return document.querySelector('#plugin-frame-container iframe:not([hidden])') &&
            document.getElementById('sidebar').getBoundingClientRect().right <= 0;
    '''))
    x, y = script('''
        const node = arguments[0] === 'iframe' ? state.frame : document.getElementById('page-title');
        const bounds = node.getBoundingClientRect();
        return [bounds.left + Math.min(35, bounds.width / 2), bounds.top + Math.min(90, bounds.height / 2)];
    ''', target)
    drawer_touch(browser, 'touchStart', x, y)
    drawer_touch(browser, 'touchMove', x + 40, y)
    drawer_touch(browser, 'touchMove', x + 195, y)
    opened = target == 'host-header'
    try:
        if opened:
            browser.wait.until(lambda _: script(
                'return document.getElementById("sidebar").getBoundingClientRect().right > 140'))
        else:
            assert script('return document.getElementById("sidebar").getBoundingClientRect().right <= 0')
    finally:
        drawer_touch(browser, 'touchEnd')
    browser.wait.until(lambda _: browser.attribute('#sidebar-toggle', 'aria-expanded') == str(opened).lower())
    if opened:
        close_sidebar(browser)
    browser.driver.switch_to.frame(browser.find('#plugin-frame-container iframe').raw())
    assert browser.attribute('#draft', 'value') == 'plugin keeps its input'


@pytest.mark.browser
@pytest.mark.parametrize('selector', [
    '#plugin-navigation-toggle',
    '.plugin-page-group[data-plugin-namespace="multi"] .plugin-group-toggle',
    '.plugin-link-entry[data-plugin-namespace="single"]',
    '#plugin-links .plugin-link-external',
], ids=['section', 'group', 'page', 'external'])
def test_mobile_plugin_sidebar_rows_swipe_closed_without_activation(browser, qr_device, selector):
    driver = browser.driver
    browser.open_sidebar()
    x, y, expanded = driver.execute_script('''
        const control = document.querySelector(arguments[0]);
        control.scrollIntoView({block: 'center'});
        const rect = control.getBoundingClientRect();
        const x = rect.left + Math.min(100, rect.width / 2);
        const y = rect.top + rect.height / 2;
        return control.contains(document.elementFromPoint(x, y))
            ? [x, y, control.getAttribute('aria-expanded')] : null;
    ''', selector)
    windows = len(driver.window_handles)
    drawer_touch(browser, 'touchStart', x, y)
    drawer_touch(browser, 'touchMove', x - 65, y)
    try:
        browser.wait.until(lambda _: driver.execute_script('''
            const rect = document.getElementById('sidebar').getBoundingClientRect();
            return rect.left < -45 && rect.right > 0;
        '''))
    finally:
        drawer_touch(browser, 'touchEnd')
    browser.wait.until(lambda _: browser.attribute('#sidebar-toggle', 'aria-expanded') == 'false')
    assert browser.find('#dashboard').is_displayed()
    assert browser.attribute(selector, 'aria-expanded') == expanded
    assert len(driver.window_handles) == windows


def _prepare_mobile_logs_output(browser, mode):
    script = browser.driver.execute_script
    browser.open_sidebar()
    browser.click('[data-page="logs"]')
    browser.wait.until(lambda _: browser.find('#logs').is_displayed())
    browser.wait.until(lambda _: script('return document.getElementById("sidebar").getBoundingClientRect().right <= 0'))
    # 复用 install_log_lines 递增 logGeneration，避免在途的 /api/logs 响应覆盖注入的日志。
    install_log_lines(browser.driver, [
        {
            'sequence': index + 1,
            'level': 2,
            'time': 1733400000 + index,
            'message': f'[OlivOS][PluginAPI]<bot=12345> mobile swipe line #{index}',
        }
        for index in range(40)
    ])
    script('''
        setLogViewMode(arguments[0]);
        document.getElementById('log-output').scrollTop = 0;
    ''', mode)
    assert script('''
        const output = document.getElementById('log-output');
        return output.scrollHeight - output.clientHeight;
    ''') > 80


def _prepare_mobile_terminal_output(browser):
    script = browser.driver.execute_script
    browser.open_sidebar()
    browser.click('[data-page="terminals"]')
    browser.wait.until(lambda _: browser.find('#terminals').is_displayed())
    browser.wait.until(lambda _: script('return document.getElementById("sidebar").getBoundingClientRect().right <= 0'))
    script('''
        document.getElementById('terminal-empty').hidden = true;
        document.getElementById('terminal-content').hidden = false;
        const output = document.getElementById('terminal-output');
        output.replaceChildren(...Array.from({length: 40}, (_, index) => {
            const line = document.createElement('div');
            line.className = 'log-line';
            line.textContent = `[INFO] terminal line #${index}`;
            return line;
        }));
        output.scrollTop = 0;
    ''')
    assert script('''
        const output = document.getElementById('terminal-output');
        return output.scrollHeight - output.clientHeight;
    ''') > 80


@pytest.mark.browser
@pytest.mark.parametrize('mode', ['cards', 'text'])
def test_mobile_logs_output_swipe_opens_sidebar(browser, qr_device, mode):
    script = browser.driver.execute_script
    _prepare_mobile_logs_output(browser, mode)
    x, y = script('''
        const rect = document.getElementById('log-output').getBoundingClientRect();
        return [Math.round(rect.left + 80), Math.round(rect.top + Math.min(180, rect.height / 2))];
    ''')
    drawer_touch(browser, 'touchStart', x, y)
    try:
        drawer_touch(browser, 'touchMove', x + 20, y)
        drawer_touch(browser, 'touchMove', x + 65, y)
        drawer_touch(browser, 'touchMove', x + 150, y)
        browser.wait.until(lambda _: script(
            'return document.getElementById("sidebar").getBoundingClientRect().right > 60'))
    finally:
        drawer_touch(browser, 'touchEnd')
    browser.wait.until(lambda _: browser.attribute('#sidebar-toggle', 'aria-expanded') == 'true')


@pytest.mark.browser
@pytest.mark.parametrize('mode', ['cards', 'text'])
def test_mobile_logs_output_vertical_scroll_does_not_open_sidebar(browser, qr_device, mode):
    script = browser.driver.execute_script
    _prepare_mobile_logs_output(browser, mode)
    x, vy = script('''
        const rect = document.getElementById('log-output').getBoundingClientRect();
        return [Math.round(rect.left + 80), Math.round(Math.min(rect.bottom - 30, rect.top + rect.height * 0.75))];
    ''')
    drawer_touch(browser, 'touchStart', x, vy)
    try:
        drawer_touch(browser, 'touchMove', x + 2, vy - 20)
        drawer_touch(browser, 'touchMove', x + 4, vy - 75)
        drawer_touch(browser, 'touchMove', x + 6, vy - 160)
        browser.wait.until(lambda _: script('return document.getElementById("log-output").scrollTop > 30'))
        assert script('return document.getElementById("sidebar").getBoundingClientRect().right <= 0')
    finally:
        drawer_touch(browser, 'touchEnd')
    assert browser.attribute('#sidebar-toggle', 'aria-expanded') == 'false'


@pytest.mark.browser
def test_mobile_logs_count_swipe_opens_sidebar(browser, qr_device):
    script = browser.driver.execute_script
    _prepare_mobile_logs_output(browser, 'cards')
    cx, cy = script('''
        const rect = document.getElementById('log-count').getBoundingClientRect();
        return [Math.round(rect.left + rect.width / 2), Math.round(rect.top + rect.height / 2)];
    ''')
    drawer_touch(browser, 'touchStart', cx, cy)
    try:
        drawer_touch(browser, 'touchMove', cx + 25, cy)
        drawer_touch(browser, 'touchMove', cx + 110, cy)
        browser.wait.until(lambda _: script(
            'return document.getElementById("sidebar").getBoundingClientRect().right > 60'))
    finally:
        drawer_touch(browser, 'touchEnd')
    browser.wait.until(lambda _: browser.attribute('#sidebar-toggle', 'aria-expanded') == 'true')


@pytest.mark.browser
def test_mobile_terminal_output_swipe_opens_sidebar(browser, qr_device):
    script = browser.driver.execute_script
    _prepare_mobile_terminal_output(browser)
    x, y = script('''
        const rect = document.getElementById('terminal-output').getBoundingClientRect();
        return [Math.round(rect.left + 80), Math.round(rect.top + Math.min(180, rect.height / 2))];
    ''')
    drawer_touch(browser, 'touchStart', x, y)
    try:
        drawer_touch(browser, 'touchMove', x + 20, y)
        drawer_touch(browser, 'touchMove', x + 65, y)
        drawer_touch(browser, 'touchMove', x + 150, y)
        browser.wait.until(lambda _: script(
            'return document.getElementById("sidebar").getBoundingClientRect().right > 60'))
    finally:
        drawer_touch(browser, 'touchEnd')
    browser.wait.until(lambda _: browser.attribute('#sidebar-toggle', 'aria-expanded') == 'true')


@pytest.mark.browser
def test_mobile_terminal_output_vertical_scroll_does_not_open_sidebar(browser, qr_device):
    script = browser.driver.execute_script
    _prepare_mobile_terminal_output(browser)
    x, vy = script('''
        const rect = document.getElementById('terminal-output').getBoundingClientRect();
        return [Math.round(rect.left + 80), Math.round(Math.min(rect.bottom - 30, rect.top + rect.height * 0.75))];
    ''')
    drawer_touch(browser, 'touchStart', x, vy)
    try:
        drawer_touch(browser, 'touchMove', x + 2, vy - 20)
        drawer_touch(browser, 'touchMove', x + 4, vy - 75)
        drawer_touch(browser, 'touchMove', x + 6, vy - 160)
        browser.wait.until(lambda _: script('return document.getElementById("terminal-output").scrollTop > 30'))
        assert script('return document.getElementById("sidebar").getBoundingClientRect().right <= 0')
    finally:
        drawer_touch(browser, 'touchEnd')
    assert browser.attribute('#sidebar-toggle', 'aria-expanded') == 'false'


@pytest.mark.browser
@pytest.mark.parametrize('mobile', [False, True], ids=['desktop', 'mobile'])
def test_page_header_keeps_navigation_title_and_connection_visible_when_scrolled(browser, mobile):
    driver = browser.driver
    set_viewport(browser, 390 if mobile else 1200, 360, mobile_device=mobile)
    browser.wait.until(lambda _: browser.text('#connection') == '已连接')
    driver.execute_script('''
        const page = document.querySelector('#page-scroll > .page:not([hidden])');
        const probe = document.createElement('div');
        probe.id = 'header-scroll-probe';
        probe.style.height = '800px';
        page.append(probe);
    ''')
    pinned = driver.execute_script('''
        const main = document.querySelector('#shell > main');
        const header = main.firstElementChild;
        const scroller = document.getElementById('page-scroll');
        scroller.scrollTop = scroller.scrollHeight;
        const rect = header.getBoundingClientRect();
        const style = getComputedStyle(header);
        const sidebarDivider = getComputedStyle(document.querySelector('.sidebar-head'));
        const title = document.getElementById('page-title').getBoundingClientRect();
        const status = document.getElementById('connection').getBoundingClientRect();
        return {
            scrolled: scroller.scrollTop > 40,
            scrollHeight: scroller.scrollHeight,
            clientHeight: scroller.clientHeight,
            overflowY: getComputedStyle(scroller).overflowY,
            top: Math.abs(rect.top) < 1,
            aligned: title.right <= status.left && status.bottom < rect.bottom,
            fullWidth: Math.abs(rect.width - main.clientWidth) <= 1,
            divider: style.borderBottomWidth === '1px' && style.borderBottomStyle === 'solid' &&
                style.borderBottomColor === sidebarDivider.borderBottomColor,
        };
    ''', mobile)
    driver.execute_script("document.getElementById('header-scroll-probe')?.remove()")
    assert all(pinned.values()), pinned
    assert browser.text('#page-title') == '仪表盘'
    browser.click('#sidebar-toggle')
    assert browser.attribute('#sidebar-toggle', 'aria-expanded') == str(mobile).lower()


@pytest.mark.browser
def test_browser_mode_does_not_repeat_top_safe_area(browser):
    driver = browser.driver
    set_viewport(browser, 390, 844, mobile_device=True)
    browser.wait.until(lambda _: browser.text('#connection') == '已连接')
    driver.execute_cdp_cmd('Emulation.setSafeAreaInsetsOverride', {'insets': {'top': 47}})
    try:
        state = driver.execute_script('''
            const header = document.querySelector('#shell > main > header');
            return {
              browser: matchMedia('(display-mode: browser)').matches,
              safeTop: getComputedStyle(document.documentElement)
                .getPropertyValue('--safe-area-top').trim(),
              paddingTop: getComputedStyle(header).paddingTop,
            };
        ''')
    finally:
        driver.execute_cdp_cmd('Emulation.setSafeAreaInsetsOverride', {'insets': {}})
    assert state == {'browser': True, 'safeTop': '0px', 'paddingTop': '20px'}, state


@pytest.mark.browser
@pytest.mark.usefixtures('chrome_session')
def test_standalone_mode_uses_top_safe_area(navigation_host, tmp_path):
    url = f"http://127.0.0.1:{navigation_host.config['port']}"
    # --app 启动应用窗口，使页面命中 display-mode: standalone。
    last_error = None
    for attempt in range(3):
        session = ChromeSession(tmp_path / ('standalone-profile-%d' % attempt), app_url=url)
        # 临时独立窗口未设置覆盖率上下文，关闭 Profiler 避免双实例额外开销。
        session.coverage_enabled = False
        try:
            try:
                driver = session.open()
                # --app 偶发只打开空白窗口；显式导航可确保首屏加载，并保持 standalone。
                driver.get(url)
                login_ui(driver, navigation_host.test_password)
            except Exception as error:
                # CI 上第二个 Chrome 实例可能启动失败或首屏超时，换干净 profile 重试。
                last_error = error
                continue
            driver.execute_cdp_cmd('Emulation.setDeviceMetricsOverride', {
                'width': 390, 'height': 844, 'deviceScaleFactor': 1, 'mobile': True,
            })
            driver.execute_cdp_cmd('Emulation.setSafeAreaInsetsOverride', {'insets': {'top': 47}})
            state = driver.execute_script('''
                const header = document.querySelector('#shell > main > header');
                return {
                  standalone: matchMedia('(display-mode: standalone)').matches,
                  safeTop: getComputedStyle(document.documentElement)
                    .getPropertyValue('--safe-area-top').trim(),
                  paddingTop: getComputedStyle(header).paddingTop,
                };
            ''')
            break
        finally:
            session.close()
    else:
        raise last_error
    assert state == {'standalone': True, 'safeTop': '47px', 'paddingTop': '67px'}, state


@pytest.mark.browser
def test_sidebar_orders_performance_between_logs_and_terminals(browser):
    # 主导航保持“仪表盘、账号、日志、通知、性能、主题、终端、插件、设置”的顺序。
    assert browser.driver.execute_script("""
        return [...document.querySelectorAll('#navigation [data-page]')]
          .map((node) => node.dataset.page);
    """) == [
        'dashboard', 'accounts', 'logs', 'notifications', 'performance', 'themes', 'terminals', 'plugins', 'settings',
    ]


@pytest.mark.browser
def test_mobile_sidebar_closes_after_navigation(browser):
    driver = browser.driver
    driver.execute_cdp_cmd('Emulation.setDeviceMetricsOverride', {
        'width': 390, 'height': 844, 'deviceScaleFactor': 1, 'mobile': False})
    browser.open_sidebar()
    browser.click('[data-page="accounts"]')
    browser.wait.until(lambda _: browser.find('#accounts').is_displayed())
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('shell').dataset.sidebarOpen === 'false'"))
    assert driver.execute_script('return document.activeElement.id') == 'sidebar-toggle'
    assert browser.find('[data-page="accounts"]').get_attribute('aria-current') == 'page'


@pytest.mark.browser
@pytest.mark.parametrize('width', [320, 390])
def test_mobile_sidebar_drawer_fits_viewport(browser, width):
    driver = browser.driver
    set_viewport(browser, width, 844)
    browser.open_sidebar()
    assert driver.execute_script('return document.documentElement.scrollWidth <= innerWidth')
    assert driver.execute_script('''
        const sidebar = document.getElementById('sidebar').getBoundingClientRect();
        return sidebar.right <= innerWidth && sidebar.width <= innerWidth &&
          document.querySelector('.sidebar-head').getBoundingClientRect().top === 0;
    ''')


@pytest.mark.browser
def test_sidebar_viewport_switch_clears_mobile_state(browser):
    driver = browser.driver
    set_viewport(browser, 390, 844)
    browser.open_sidebar()

    set_viewport(browser, 1440, 900)
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('shell').dataset.sidebarOpen === 'false'"))
    assert driver.execute_script('return document.body.classList.contains("sidebar-open")') is False
    assert driver.execute_script(
        "return document.getElementById('sidebar').hasAttribute('aria-hidden')") is False
    assert driver.execute_script(
        "return document.getElementById('sidebar').getBoundingClientRect().width") > 150

    set_viewport(browser, 390, 844)
    assert browser.find('#sidebar-toggle').get_attribute('aria-expanded') == 'false'
    assert driver.execute_script(
        "return document.getElementById('sidebar').getAttribute('aria-hidden')") == 'true'


@pytest.mark.browser
def test_mobile_plugin_page_keeps_regular_layout_and_sidebar_drawer(browser):
    driver = browser.driver
    set_viewport(browser, 390, 844)

    identity = browser.select()
    browser.type_text('#draft', 'mobile draft')
    driver.switch_to.default_content()

    # 插件页不再独占可视区域：没有移动端工具栏，也不做全屏覆盖。
    assert driver.execute_script("return !document.getElementById('plugin-mobile-toolbar')")
    assert driver.execute_script(
        "return getComputedStyle(document.getElementById('plugin-page')).position") == 'static'
    assert driver.execute_script('return state.frame.getBoundingClientRect().height > 200')

    # 顶栏的侧边栏按钮在插件页上同样能唤出抽屉。
    browser.click('#sidebar-toggle')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('shell').dataset.sidebarOpen === 'true'"))
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('sidebar').getBoundingClientRect().left >= -1"))
    assert driver.execute_script('return document.activeElement.id') == 'sidebar-close'

    browser.click('[data-page="plugins"]')
    browser.wait.until(lambda _: browser.find('#plugins').is_displayed())
    assert browser.select() == identity
    assert browser.find('#draft').get_attribute('value') == 'mobile draft'


@pytest.mark.browser
@pytest.mark.parametrize(('width', 'height'), [(1200, 800), (390, 844)], ids=['desktop', 'mobile'])
def test_plugin_page_frame_insets_match_page_padding(browser, width, height):
    driver = browser.driver
    driver.execute_cdp_cmd('Emulation.setDeviceMetricsOverride', {
        'width': width, 'height': height, 'deviceScaleFactor': 1, 'mobile': False})
    browser.select()
    driver.switch_to.default_content()
    insets = driver.execute_script("""
        const scroll = document.getElementById('page-scroll');
        const frame = document.querySelector('#plugin-frame-container iframe:not([hidden])');
        const style = getComputedStyle(scroll);
        const scrollRect = scroll.getBoundingClientRect();
        const frameRect = frame.getBoundingClientRect();
        return {
          left: frameRect.left - scrollRect.left,
          right: scrollRect.right - frameRect.right,
          bottom: scrollRect.bottom - frameRect.bottom,
          paddingInline: parseFloat(style.paddingLeft),
          paddingBottom: parseFloat(style.paddingBottom),
          overflow: scroll.scrollHeight - scroll.clientHeight,
        };
    """)
    assert abs(insets['left'] - insets['right']) <= 1, insets
    assert abs(insets['bottom'] - insets['left']) <= 1, insets
    assert abs(insets['left'] - insets['paddingInline']) <= 1, insets
    assert abs(insets['bottom'] - insets['paddingBottom']) <= 1, insets
    assert insets['overflow'] <= 1, insets


@pytest.mark.browser
def test_prts_plugin_page_keeps_iframe_full_width(browser):
    """PRTS 页脚不能注入插件页，否则会与 iframe 并排并挤压 iframe。"""
    driver = browser.driver
    driver.execute_script("OlivOSThemes.apply('prts')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'prts'"))
    try:
        browser.select()
        driver.switch_to.default_content()
        values = driver.execute_script("""
            const page = document.getElementById('plugin-page');
            const frame = document.querySelector('#plugin-frame-container iframe:not([hidden])');
            const scroll = document.getElementById('page-scroll');
            const style = getComputedStyle(scroll);
            const frameRect = frame.getBoundingClientRect();
            const scrollRect = scroll.getBoundingClientRect();
            return {
              footerInPage: Boolean(page.querySelector('.prts-page-footer')),
              alertStripHidden: (() => {
                const strip = document.querySelector('.prts-alert-strip');
                return Boolean(strip) && getComputedStyle(strip).display === 'none';
              })(),
              left: frameRect.left - scrollRect.left,
              right: scrollRect.right - frameRect.right,
              paddingLeft: parseFloat(style.paddingLeft),
              paddingRight: parseFloat(style.paddingRight),
            };
        """)
        assert values['footerInPage'] is False, values
        assert values['alertStripHidden'] is True, values
        assert abs(values['left'] - values['paddingLeft']) <= 1, values
        assert abs(values['right'] - values['paddingRight']) <= 1, values
    finally:
        driver.switch_to.default_content()
        driver.execute_script("OlivOSThemes.apply('classic')")


@pytest.mark.browser
def test_prts_alert_strip_only_shows_on_dashboard(browser):
    """PRTS 系统状态条只在仪表盘出现，切换到其它页面时隐藏。"""
    driver = browser.driver
    set_viewport(browser, 1440, 900)

    def alert_visible():
        return driver.execute_script("""
            const strip = document.querySelector('.prts-alert-strip');
            return Boolean(strip) && !strip.hidden
              && getComputedStyle(strip).display !== 'none';
        """)

    browser.click('[data-page="dashboard"]')
    browser.wait.until(lambda _: driver.execute_script('return state.page') == 'dashboard')
    driver.execute_script("OlivOSThemes.apply('prts')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'prts'"))
    try:
        browser.wait.until(lambda _: alert_visible())
        assert driver.execute_script(
            "return document.querySelector('.prts-alert-message').textContent") == (
            'SYSTEM ONLINE · DOCTOR AUTHORIZATION VERIFIED · AWAITING COMMAND')
        for page in (
            'accounts', 'logs', 'notifications', 'performance',
            'themes', 'terminals', 'plugins', 'settings',
        ):
            browser.click(f'[data-page="{page}"]')
            browser.wait.until(lambda _, target=page: driver.execute_script(
                'return state.page === arguments[0]', target))
            browser.wait.until(lambda _: alert_visible() is False)
        browser.click('[data-page="dashboard"]')
        browser.wait.until(lambda _: driver.execute_script('return state.page') == 'dashboard')
        browser.wait.until(lambda _: alert_visible() is True)
    finally:
        browser.click('[data-page="dashboard"]')
        driver.execute_script("OlivOSThemes.apply('classic')")


@pytest.mark.browser
@pytest.mark.parametrize('width', [320, 390, 1440])
def test_dashboard_version_card_keeps_slogan_within_viewport(browser, width):
    driver = browser.driver
    driver.execute_cdp_cmd('Emulation.setDeviceMetricsOverride', {
        'width': width, 'height': 844, 'deviceScaleFactor': 1, 'mobile': False})
    browser.open_sidebar()
    browser.click('[data-page="dashboard"]')
    browser.wait.until(lambda _: driver.execute_script(
        'return document.querySelector(".card-version .version-slogan")?.textContent',
    ) == OlivOS.infoAPI.OlivOS_Version_Slogan)
    assert driver.execute_script(
        'return document.querySelector(".card-version .version-value").textContent',
    ) == f'{OlivOS.infoAPI.OlivOS_Version}-src({OlivOS.infoAPI.OlivOS_SVN})'
    # 版本号折行、简称省略号截断，版本卡自身不能把整页撑出横向滚动条。
    assert driver.execute_script("""
        const card = document.querySelector('.card-version');
        return [card.scrollWidth <= card.clientWidth + 1,
                document.documentElement.scrollWidth <= innerWidth];
    """) == [True, True]


@pytest.mark.browser
@pytest.mark.parametrize('tag', [None, '1.0.8-ci', '1.0.8-beta.10', '1.0.8-rc.2', '1.0.8'])
def test_dashboard_and_login_show_installed_build_tag(browser, monkeypatch, tag):
    monkeypatch.setattr(olivos_booter, '_packager', lambda: 'pyinstaller')
    monkeypatch.setattr(OlivOS.updateAPI, 'update_identity', lambda: {'tag': tag} if tag else None)
    expected = f'{tag}({OlivOS.infoAPI.OlivOS_SVN})' if tag else OlivOS.infoAPI.OlivOS_Version_Short
    set_viewport(browser, 320, 844, mobile_device=True)
    browser.driver.refresh()
    browser.wait.until(lambda _: browser.text('.card-version .version-value') == expected)
    assert browser.text('.card-version .version-slogan') == OlivOS.infoAPI.OlivOS_Version_Slogan
    assert browser.driver.execute_script('return document.documentElement.scrollWidth <= innerWidth')
    browser.driver.execute_script('resetLogin()')
    browser.wait.until(lambda _: browser.text('[data-version-number]') == expected)
    assert browser.driver.execute_script('''
        const version = document.getElementById('login-version');
        return version.scrollWidth <= version.clientWidth + 1 && document.documentElement.scrollWidth <= innerWidth;
    ''')


@pytest.mark.browser
@pytest.mark.parametrize('language', ['zh-CN', 'en-US'])
def test_dashboard_actions_fit_equal_columns_on_mobile(browser, language):
    driver = browser.driver
    driver.execute_script('OlivOSI18N.setLanguage(arguments[0])', language)
    for width in (320, 390, 500):
        set_viewport(browser, width, 700, mobile_device=True)
        actions = driver.execute_script('''
            const toolbar = document.querySelector('#dashboard .runtime-summary > .toolbar');
            const bounds = toolbar.getBoundingClientRect();
            return [...toolbar.children].map(control => {
              const rect = control.getBoundingClientRect();
              return {x: rect.left, y: rect.top, width: rect.width, height: rect.height,
                fits: rect.left >= bounds.left && rect.right <= bounds.right &&
                  control.scrollWidth <= control.clientWidth + 1};
            });
        ''')
        first, second, third, fourth, fifth = actions
        assert first['y'] == second['y'] < third['y'] < fourth['y'] == fifth['y'], actions
        assert first['x'] == third['x'] == fourth['x'] < second['x'] == fifth['x'], actions
        assert all(action['fits'] and action['height'] >= 44 for action in actions), actions
        buttons = [first, second, fourth, fifth]
        assert max(action['width'] for action in buttons) - min(action['width'] for action in buttons) < 1, actions
        assert abs(third['width'] - (first['width'] + second['width'] + 8)) < 1, actions


@pytest.mark.browser
def test_recovery_notice_and_login_errors_follow_all_theme_colors(browser):
    driver = browser.driver
    themes = driver.execute_script('return OlivOSThemes.list().map(theme => theme.id)')
    for theme in themes:
        for mode in ('light', 'dark'):
            colors = driver.execute_script('''
                OlivOSThemes.apply(arguments[0]);
                OlivOSThemes.setMode(arguments[1]);
                const probe = document.createElement('span');
                document.body.append(probe);
                const resolve = color => {
                  document.querySelector('.login-card').append(probe);
                  probe.style.color = color;
                  return getComputedStyle(probe).color;
                };
                resetLogin('OlivOS 已恢复，请重新登录。', 'success');
                const notice = document.getElementById('login-error');
                const success = {color: getComputedStyle(notice).color, role: notice.getAttribute('role')};
                const expectedSuccess = resolve('color-mix(in srgb, var(--success) 85%, var(--control-text))');
                resetLogin('fixture login error');
                const error = {color: getComputedStyle(notice).color, role: notice.getAttribute('role')};
                const expectedError = resolve('var(--danger)');
                resetLogin();
                const empty = {text: notice.textContent, background: getComputedStyle(notice).backgroundColor};
                probe.remove();
                return {success, expectedSuccess, error, expectedError, empty};
            ''', theme, mode)
            assert colors['success'] == {'color': colors['expectedSuccess'], 'role': 'status'}, (theme, mode, colors)
            assert colors['error'] == {'color': colors['expectedError'], 'role': 'alert'}, (theme, mode, colors)
            assert colors['success']['color'] != colors['error']['color'], (theme, mode, colors)
            assert colors['empty'] == {'text': '', 'background': 'rgba(0, 0, 0, 0)'}, (theme, mode, colors)
    driver.execute_script('''
        resetLogin('recovered', 'success');
        document.getElementById('token').value = 'wrong-fixture';
        login(null);
    ''')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('login-error').textContent.length > 0"))
    assert driver.execute_script("return document.getElementById('login-error').dataset.kind") == 'error'
    assert driver.execute_script("return document.getElementById('login-error').getAttribute('role')") == 'alert'
    driver.execute_script("OlivOSThemes.apply('classic'); OlivOSThemes.setMode('light')")


@pytest.mark.browser
@pytest.mark.parametrize('width', [320, 1440])
def test_restart_and_stop_are_adjacent_and_theme_colored(browser, width):
    driver = browser.driver
    set_viewport(browser, width, 844, mobile_device=width == 320)
    driver.execute_script('''
        for (const id of ['dashboard-restart', 'exit']) document.getElementById(id).style.transition = 'none';
    ''')
    themes = driver.execute_script('return OlivOSThemes.list().map(theme => theme.id)')
    for theme in themes:
        for mode in ('light', 'dark'):
            colors = driver.execute_script('''
                OlivOSThemes.apply(arguments[0]);
                OlivOSThemes.setMode(arguments[1]);
                state.instance = {restart_supported: true, ready: true};
                syncRestartButton();
                const restart = document.getElementById('dashboard-restart');
                const stop = document.getElementById('exit');
                const adjacent = restart.nextElementSibling === stop;
                const first = restart.getBoundingClientRect(), second = stop.getBoundingClientRect();
                const styles = getComputedStyle(restart), stopStyles = getComputedStyle(stop);
                const probe = document.createElement('span');
                probe.style.color = 'color-mix(in srgb, var(--toast-warning) 60%, var(--control-text))';
                document.body.append(probe);
                restart.parentElement.append(probe);
                const expected = getComputedStyle(probe).color;
                probe.remove();
                const enabled = {color: styles.color, background: styles.backgroundColor, opacity: styles.opacity};
                state.instance.ready = false;
                syncRestartButton();
                return {adjacent, sameRow: Math.abs(first.top - second.top) < 1, next: first.right <= second.left,
                  color: enabled.color, expected, background: enabled.background,
                  stopColor: stopStyles.color, stopBackground: stopStyles.backgroundColor,
                  enabledOpacity: enabled.opacity, disabled: restart.disabled,
                  disabledOpacity: getComputedStyle(restart).opacity,
                  overflow: document.documentElement.scrollWidth > innerWidth};
            ''', theme, mode)
            assert colors['adjacent'] and colors['sameRow'] and colors['next'] and not colors['overflow'], (
                theme, mode, width, colors)
            if theme == 'olivos-avant-garde':
                # 青果先锋为主题重启按钮显式定义了 warning 琥珀色。
                expected_restart_color = 'rgb(138, 90, 0)'
            else:
                expected_restart_color = colors['expected']
            assert colors['color'] == expected_restart_color != colors['stopColor'], (theme, mode, width, colors)
            assert colors['background'] != colors['stopBackground'], (theme, mode, width, colors)
            assert colors['disabled'] and float(colors['disabledOpacity']) < float(colors['enabledOpacity'])
    driver.execute_script('''
        OlivOSThemes.apply('classic'); OlivOSThemes.setMode('light');
        for (const id of ['dashboard-restart', 'exit']) document.getElementById(id).style.removeProperty('transition');
    ''')


@pytest.fixture
def update_release(navigation_host, monkeypatch):
    release = SimpleNamespace(channel='latest', tag='1.0.8-beta.1', supported=True, ready=True, receipt=None,
                              recovery_timeout=1, update_recovery_timeout=120)
    monkeypatch.setattr(OlivOS.updateAPI, 'update_settings', lambda root: {
        'channel': release.channel, 'supported': release.supported, 'current_tag': release.tag, 'error': None})
    monkeypatch.setattr(OlivOS.updateAPI, 'update_identity', lambda: {'tag': release.tag})
    monkeypatch.setattr(OlivOS.updateAPI, 'update_receipt', lambda: release.receipt)
    monkeypatch.setattr(olivos_booter, 'runtime_info', lambda: {
        'ready': release.ready, 'restart_supported': True, 'recovery_timeout': release.recovery_timeout})
    monkeypatch.setattr(olivos_booter, 'update_recovery_timeout', lambda: release.update_recovery_timeout)
    return release


def update_request(browser, action):
    packet = browser.host.test_update_requests.get(timeout=5)
    assert packet.action == action
    return packet.key


def update_event(browser, action, **fields):
    browser.host.consume(OlivOS.API.Control.packet('send', {'data': dict(fields, action=action)}))


def offer_update(browser, **request):
    update_event(browser, 'update_check_result', **request, status='available', channel='beta',
                 current_tag='1.0.8-beta.1', candidate_id='beta-offer', tag='1.0.9-beta.1',
                 install_tag='1.0.9-beta.1')


@pytest.mark.browser
def test_dashboard_update_channel_requires_install_confirmation(update_release, browser):
    from selenium.webdriver.common.keys import Keys

    set_viewport(browser, 320, 844, mobile_device=True)
    browser.driver.execute_script("OlivOSI18N.setLanguage('en-US')")
    browser.wait.until(lambda _: browser.text('#connection') == 'Connected')
    browser.wait.until(lambda _: 'Channel: Stable' in browser.text('#update-status'))
    update_event(browser, 'update_check_result', status='available', channel='latest')
    browser.wait.until(lambda _: browser.text('#update-message') == 'An update is available.')
    assert not browser.find('#update-dialog').is_displayed()
    assert browser.host.test_update_requests.empty()

    browser.click('#update-channel-toggle')
    stable = browser.find('[data-update-channel=latest]')
    beta = browser.find('[data-update-channel=beta]')
    assert stable.get_attribute('aria-checked') == 'true'
    assert beta.get_attribute('aria-checked') == 'false'
    assert browser.driver.execute_script('''
        const menu = document.querySelector('#update-channel-menu').getBoundingClientRect();
        const toggle = document.querySelector('#update-channel-toggle').getBoundingClientRect();
        return menu.left >= 0 && menu.right <= innerWidth && Math.abs(menu.right - toggle.right) <= 1;
    ''')
    stable.send_keys(Keys.ARROW_DOWN)
    assert browser.driver.switch_to.active_element == beta.raw()
    beta.send_keys(Keys.ENTER)
    change = update_request(browser, 'update_channel')
    assert change.pop('channel') == 'beta'
    assert 'Channel: Stable' in browser.text('#update-status')
    update_release.channel = 'beta'
    offer_update(browser, **change)
    browser.wait.until(lambda _: browser.find('#update-dialog').is_displayed())
    assert 'Channel: Beta' in browser.text('#update-status')
    assert browser.text('#update-from') == '1.0.8-beta.1'
    assert browser.text('.card-version .version-value') == f'1.0.8-beta.1({OlivOS.infoAPI.OlivOS_SVN})'
    assert browser.text('#update-to') == '1.0.9-beta.1'
    assert browser.text('#update-dialog-channel') == 'Beta'
    assert browser.text('#update-install') == 'Install and restart'
    assert browser.host.test_update_requests.empty()
    update_release.ready = False
    browser.wait.until(lambda _: not browser.find('#update-install').is_enabled())
    assert browser.text('#update-initializing') == 'OlivOS is initializing. Try again shortly.'
    assert browser.host.test_update_requests.empty()
    update_release.ready = True
    browser.wait.until(lambda _: browser.find('#update-install').is_enabled())
    browser.click('#update-cancel')
    assert not browser.find('#update-dialog').is_displayed()
    assert browser.host.test_update_requests.empty()

    browser.click('#check-update')
    check = update_request(browser, 'update_check')
    assert browser.text('#update-message') == 'Checking for updates…'
    offer_update(browser, request_id='another-tab', started_at=check['started_at'])
    browser.wait.until(lambda driver: driver.execute_script(
        'return state.seenEvents.has(arguments[0])', browser.host.sequence))
    assert browser.text('#update-message') == 'Checking for updates…'
    assert not browser.find('#update-dialog').is_displayed()
    offer_update(browser, **check)
    browser.click('#update-install')
    install = update_request(browser, 'update_install')
    assert install.pop('candidate_id') == 'beta-offer'
    assert browser.text('#update-message') == 'Requesting update installation…'
    assert re.fullmatch(r'[0-9a-f]{32}', install['request_id'])
    # No result event: the authenticated status poll must recover the terminal reason.
    browser.host.instance_operation = dict(install, operation='update', phase='cancelled', install_status='stale')
    browser.wait.until(lambda _: browser.text('#update-message') ==
                       'This update is no longer available to install. Check for updates again.')
    assert not browser.find('#update-dialog').is_displayed()
    assert browser.find('#check-update').is_enabled()


@pytest.mark.browser
def test_dashboard_update_channel_switch_discards_only_completed_status(update_release, browser):
    browser.wait.until(lambda _: '稳定版' in browser.text('#update-status'))
    browser.click('#check-update')
    update_event(browser, 'update_check_result', **update_request(browser, 'update_check'),
                 status='latest', channel='latest')
    browser.wait.until(lambda _: browser.text('#update-message') == '检查完成，当前已是最新版本。')

    update_release.channel = 'beta'
    update_event(browser, 'update_check_result', request_id='other-tab', status='ahead', channel='beta')
    browser.wait.until(lambda _: '测试版' in browser.text('#update-status'))
    assert '最新版本' not in browser.text('#update-message')

    browser.click('#check-update')
    request = update_request(browser, 'update_check')
    update_release.channel = 'latest'
    update_event(browser, 'update_check_result', request_id='other-tab', status='ahead', channel='latest')
    browser.wait.until(lambda _: '稳定版' in browser.text('#update-status'))
    assert browser.text('#update-message') == '正在检查更新…'
    update_event(browser, 'update_check_result', **request, status='ahead', channel='latest')
    browser.wait.until(lambda _: '等待所选渠道追上' in browser.text('#update-message'))


def confirm_update(browser, release):
    release.channel = 'beta'
    browser.click('#check-update')
    offer_update(browser, **update_request(browser, 'update_check'))
    browser.click('#update-install')
    install = update_request(browser, 'update_install')
    assert install.pop('candidate_id') == 'beta-offer'
    return install


@pytest.mark.browser
def test_dashboard_update_unsupported_is_a_warning_not_an_error(update_release, browser):
    warning = '当前运行方式不支持自更新，请按原部署方式升级。'
    update_release.supported = False
    for status, message, kind in (
        ('unsupported', warning, 'WARN'),
        ('error', '检查更新失败，请检查网络连接或稍后重试。', 'ERROR'),
    ):
        browser.click('#check-update')
        update_event(browser, 'update_check_result', **update_request(browser, 'update_check'),
                     status=status, channel='latest')
        assert wait_for_toast_kind(browser, message) == kind
        assert browser.text('#update-message') == message

    update_release.supported = True
    install = confirm_update(browser, update_release)
    update_event(browser, 'instance_lifecycle', data=dict(install, operation='update', phase='cancelled',
                 install_status='unsupported'))
    assert wait_for_toast_kind(browser, warning) == 'WARN'


@pytest.mark.browser
def test_dashboard_update_stop_waits_for_confirmation_and_restores_snapshots(update_release, browser):
    driver = browser.driver
    set_viewport(browser, 320, 844, mobile_device=True)
    install = confirm_update(browser, update_release)
    stop = browser.find('#update-stop')
    assert not stop.is_displayed()
    update_event(browser, 'instance_lifecycle', data=dict(install, operation='update', phase='preparing'))
    update_event(browser, 'update_progress', **install, status='downloading', attempt=1, downloaded=1024, total=2048)
    browser.wait.until(lambda _: '50%' in browser.text('#update-counts'))
    for language, label in (('zh-CN', '停止更新'), ('en-US', 'Stop update')):
        driver.execute_script('OlivOSI18N.setLanguage(arguments[0])', language)
        assert stop.accessible_name == label and stop.is_enabled()
        assert driver.execute_script('''
            const button = document.getElementById('update-stop');
            const rect = button.getBoundingClientRect();
            const next = document.getElementById('dashboard-reload-plugins').getBoundingClientRect();
            return rect.height >= 44 && rect.left >= 0 && rect.right <= next.left &&
              button.scrollWidth <= button.clientWidth && document.documentElement.scrollWidth <= innerWidth;
        ''')
    stop.click()
    assert update_request(browser, 'update_cancel') == {
        'request_id': install['request_id'], 'started_at': install['started_at']}
    assert browser.text('#update-message') == 'Stopping the update…'
    assert not stop.is_enabled() and not browser.find('#update-download').is_displayed()
    assert not browser.find('#dashboard-restart').is_enabled()
    stop.raw().click()
    update_event(browser, 'instance_lifecycle', data=dict(install, operation='update', phase='cancelling'))
    update_event(browser, 'update_progress', **install, status='authorizing')
    browser.wait_plugin_events()
    assert not stop.is_enabled() and browser.text('#update-message') == 'Stopping the update…'
    assert browser.host.test_update_requests.empty()
    driver.refresh()
    browser.wait.until(lambda _: browser.text('#update-message') == 'Stopping the update…')
    assert stop.is_displayed() and not stop.is_enabled()
    assert not browser.find('#check-update').is_enabled()
    driver.execute_script("OlivOSI18N.setLanguage('zh-CN')")
    assert browser.text('#update-message') == '正在停止更新…'
    update_event(browser, 'instance_lifecycle', data=dict(install, operation='update', phase='cancelled',
                 reason='user_cancelled'))
    browser.wait.until(lambda _: browser.text('#update-message') == '更新已停止，OlivOS 仍在运行。')
    assert not stop.is_displayed() and browser.find('#check-update').is_enabled()
    assert browser.find('#dashboard-restart').is_enabled()
    assert not driver.execute_script("return document.querySelector('#toast-stack .toast[data-kind=error]')")
    driver.refresh()
    browser.wait.until(lambda _: browser.text('#update-message') == '更新已停止，OlivOS 仍在运行。')
    assert browser.find('#check-update').is_enabled() and not stop.is_displayed()


@pytest.mark.browser
def test_dashboard_update_stop_tray_after_missed_preparing_and_failed_request(update_release, browser, monkeypatch):
    from aiohttp import web

    host = browser.host
    install = {'request_id': 'tray-install', 'started_at': time.time()}
    # 模拟准备事件已从回放窗口淘汰，旁路事件比可恢复的下载快照更新。
    with host.lock:
        update_event(browser, 'instance_lifecycle', data=dict(install, operation='update', phase='preparing',
                     source='tray'))
        host.streams['events'].pop()
        update_event(browser, 'update_progress', **install, status='downloading', attempt=1, downloaded=1, total=4)
        update_event(browser, 'update_install_result', request_id='other', status='busy')
        update_event(browser, 'update_progress', request_id='other', status='authorizing')
    browser.wait_plugin_events()
    browser.wait.until(lambda _: '25%' in browser.text('#update-counts'))
    assert '托盘发起' in browser.text('#update-details')
    dispatch_http = host._dispatch_http

    async def reject_cancel(request, body, length):
        if request.path == '/api/update/cancel':
            return web.json_response({'error': 'Service unavailable'}, status=503)
        return await dispatch_http(request, body, length)

    monkeypatch.setattr(host, '_dispatch_http', reject_cancel)
    browser.click('#update-stop')
    assert wait_for_toast_kind(browser, '无法确认停止更新的请求：Service unavailable') == 'ERROR'
    assert browser.find('#update-stop').is_enabled() and '25%' in browser.text('#update-counts')
    monkeypatch.setattr(host, '_dispatch_http', dispatch_http)
    update_event(browser, 'instance_lifecycle', data=dict(install, operation='update', phase='saving'))
    browser.wait.until(lambda _: '正在保存并重启' in browser.text('#update-message'))
    browser.click('#update-stop')
    assert update_request(browser, 'update_cancel') == install
    update_event(browser, 'instance_lifecycle', data=dict(install, operation='update', phase='cancelled',
                 reason='user_cancelled'))
    browser.wait.until(lambda _: browser.text('#update-message') == '更新已停止，OlivOS 仍在运行。')
    assert browser.find('#dashboard-restart').is_enabled()


@pytest.mark.browser
def test_dashboard_update_stop_loses_race_to_handoff(update_release, browser, monkeypatch):
    install = confirm_update(browser, update_release)
    update_event(browser, 'instance_lifecycle', data=dict(install, operation='update', phase='preparing'))
    host = browser.host
    dispatch_http = host._dispatch_http

    async def handoff_before_cancel(request, body, length):
        if request.path == '/api/update/cancel':
            with host.lock:
                update_event(browser, 'instance_lifecycle', data=dict(install, operation='update', phase='stopping'))
                host.streams['events'].pop()
        return await dispatch_http(request, body, length)

    monkeypatch.setattr(host, '_dispatch_http', handoff_before_cancel)
    browser.click('#update-stop')
    browser.wait.until(lambda _: '等待重新连接' in browser.text('#login-error'))
    assert not browser.find('#token').is_enabled()
    assert host.test_update_requests.empty()


def observe_download_speed(driver):
    # 记录下载时实际显示的速度，避免慢速 WebDriver 在断流归零之后才读到界面。
    driver.execute_script('''
        const label = document.getElementById('update-speed');
        window.speedSamples = [];
        const observer = new MutationObserver(() => {
            if (label.getClientRects().length) window.speedSamples.push(label.textContent);
        });
        observer.observe(label, { childList: true });
    ''')


@pytest.mark.browser
def test_dashboard_update_tray_observer_restores_download_and_recovers(update_release, browser):
    driver = browser.driver
    update_release.channel = 'beta'
    install = {'request_id': 'tray-install', 'started_at': time.time()}
    start = dict(install, operation='update', phase='preparing', source='tray')
    update_event(browser, 'instance_lifecycle', data=start)
    observe_download_speed(driver)
    update_event(browser, 'update_progress', **install, status='downloading', attempt=1, downloaded=2097152,
                 total=8388608, speed_bps=1048576, channel='beta', install_tag='preview-3')
    browser.wait.until(lambda _: '25%' in browser.text('#update-counts'))
    assert '托盘发起' in browser.text('#update-details') and 'preview-3' in browser.text('#update-details')
    assert '下载速度：1.0 MiB/s' in driver.execute_script('return window.speedSamples')
    assert not browser.find('#update-dialog').is_displayed()
    driver.refresh()
    browser.wait.until(lambda _: '25%' in browser.text('#update-counts'))
    assert not browser.find('#check-update').is_enabled()
    assert not browser.find('#dashboard-restart').is_enabled()
    assert '托盘发起' in browser.text('#update-details')
    assert browser.host.test_update_requests.empty()
    update_event(browser, 'update_progress', **install, status='authorizing')
    browser.wait.until(lambda _: '这台电脑' in browser.text('#update-message'))
    assert not browser.find('#update-download').is_displayed()
    update_event(browser, 'instance_lifecycle', data=dict(install, operation='update', phase='stopping'))
    browser.wait.until(lambda _: '等待重新连接' in browser.text('#login-error'))
    assert not browser.find('#token').is_enabled()
    update_release.receipt = install['request_id']
    browser.host.instance_id = 'new-after-tray'
    browser.wait.until(lambda _: '已更新至' in browser.text('#login-error'))
    assert browser.find('#token').is_enabled()


@pytest.mark.browser
def test_dashboard_update_second_tab_and_remote_prompt(update_release, browser):
    driver = browser.driver
    first, url = driver.current_window_handle, driver.current_url
    driver.switch_to.new_window('tab')
    second = driver.current_window_handle
    try:
        driver.execute_cdp_cmd('Network.enable', {})
        driver.execute_cdp_cmd('Network.setExtraHTTPHeaders', {'headers': {'X-Forwarded-For': '192.0.2.4'}})
        driver.get(url)
        browser.wait.until(lambda _: browser.find('#check-update').is_enabled())
        driver.switch_to.window(first)
        update_release.channel = 'beta'
        browser.click('#check-update')
        offer_update(browser, **update_request(browser, 'update_check'))
        browser.wait.until(lambda _: browser.find('#update-dialog').is_displayed())
        driver.switch_to.window(second)
        browser.wait.until(lambda _: '可用更新' in browser.text('#update-message'))
        assert not browser.find('#update-dialog').is_displayed()
        driver.switch_to.window(first)
        browser.click('#update-install')
        install = update_request(browser, 'update_install')
        assert install.pop('source') == 'webui_local'
        install.pop('candidate_id')
        update_event(browser, 'instance_lifecycle', data=dict(install, operation='update', phase='preparing',
                     source='webui_local'))
        driver.switch_to.window(second)
        driver.execute_script("OlivOSI18N.setLanguage('en-US')")
        set_viewport(browser, 320, 844, mobile_device=True)
        observe_download_speed(driver)
        update_event(browser, 'update_progress', **install, status='downloading', attempt=2, downloaded=524288,
                     total=None, speed_bps=262144, channel='beta', install_tag='preview-3')
        browser.wait.until(lambda d: 'Download speed: 256.0 KiB/s' in d.execute_script('return window.speedSamples'))
        details = browser.text('#update-details')
        assert 'local WebUI' in details and 'Target: preview-3' in details
        assert 'mirror 1' in browser.text('#update-message')
        assert 'total size unknown' in browser.text('#update-counts')
        assert driver.execute_script('return document.documentElement.scrollWidth <= innerWidth')
        assert not browser.find('#check-update').is_enabled()
        update_event(browser, 'update_progress', **install, status='authorizing')
        browser.wait.until(lambda _: 'remote browser' in browser.text('#update-message'))
        assert browser.text('#update-stop') == 'Stop update' and browser.find('#update-stop').is_enabled()
        driver.execute_script("OlivOSI18N.setLanguage('zh-CN')")
        assert '远程浏览器无法代为确认' in browser.text('#update-message')
        update_event(browser, 'instance_lifecycle', data=dict(install, operation='update', phase='cancelled',
                     install_status='download_failed'))
        for tab in (second, first):
            driver.switch_to.window(tab)
            browser.wait.until(lambda _: '所有下载地址' in browser.text('#update-message'))
            assert browser.find('#check-update').is_enabled()
            assert not browser.find('#update-dialog').is_displayed()
        assert browser.host.test_update_requests.empty()
    finally:
        driver.switch_to.window(second)
        driver.close()
        driver.switch_to.window(first)


@pytest.mark.browser
def test_dashboard_update_download_progress_and_mirror_retry(update_release, browser):
    driver = browser.driver
    install = confirm_update(browser, update_release)
    mib = 1024 * 1024

    def progress(status, **fields):
        update_event(browser, 'update_progress', status=status, **{**install, **fields})
        browser.wait.until(lambda driver: driver.execute_script(
            'return state.seenEvents.has(arguments[0])', browser.host.sequence))

    progress('checking')
    assert browser.text('#update-message') == '正在检查更新信息…'
    progress('downloading', request_id='another-install', attempt=1, downloaded=1, total=2)
    assert not browser.find('#update-progress').is_displayed()
    observe_download_speed(driver)
    progress('downloading', attempt=1, downloaded=24 * mib, total=64 * mib, speed_bps=2 * mib)
    assert '下载速度：2.0 MiB/s' in driver.execute_script('return window.speedSamples')
    assert browser.text('#update-message') == '正在下载更新…'
    assert browser.text('#update-counts') == '24.0 MiB / 64.0 MiB · 37%'
    assert driver.execute_script("return document.getElementById('update-progress').position") == 0.375
    assert not browser.find('#check-update').is_enabled()
    assert not browser.find('#dashboard-restart').is_enabled()
    progress('downloading', attempt=1, downloaded=mib, total=64 * mib)
    progress('checking')
    assert '37%' in browser.text('#update-counts')
    progress('extracting')
    assert browser.text('#update-message') == '正在解压更新…'
    assert not browser.find('#update-progress').is_displayed()

    # 解压失败后换源，上一镜像的总大小和迟到事件都不能影响新下载。
    progress('downloading', attempt=2, downloaded=0, total=None)
    assert '镜像 1' in browser.text('#update-message')
    assert browser.text('#update-speed') == '正在等待下载速度…'
    assert browser.text('#update-counts') == '已下载 0 B（总大小未知）'
    progress('downloading', attempt=2, downloaded=512 * 1024, total=None)
    progress('downloading', attempt=1, downloaded=64 * mib, total=64 * mib)
    driver.execute_script("OlivOSI18N.setLanguage('en-US')")
    set_viewport(browser, 320, 844, mobile_device=True)
    assert 'mirror 1' in browser.text('#update-message')
    assert browser.text('#update-counts') == 'Downloaded 512.0 KiB (total size unknown)'
    assert driver.execute_script('''
        const bar = document.getElementById('update-progress');
        const row = document.getElementById('update-download');
        return bar.position === -1 && bar.clientWidth > 0 && row.scrollWidth <= row.clientWidth;
    ''')
    progress('downloading', attempt=2, downloaded=mib, total=4 * mib)
    assert '25%' in browser.text('#update-counts')
    progress('downloading', attempt=2, downloaded=5 * mib, total=4 * mib)
    assert browser.text('#update-counts') == 'Downloaded 5.0 MiB (total size unknown)'
    assert driver.execute_script("return document.getElementById('update-progress').position") == -1
    progress('preparing')
    progress('downloading', attempt=3, downloaded=1, total=2)
    assert browser.text('#update-message') == 'Preparing to install the update…'
    assert not browser.find('#update-progress').is_displayed()
    update_event(browser, 'update_install_result', **install, status='installing', save_timeout=5, recovery_timeout=30)
    progress('downloading', attempt=4, downloaded=1, total=2)
    assert 'Saving' in browser.text('#update-message')
    assert not browser.find('#update-progress').is_displayed()
    update_event(browser, 'instance_lifecycle', data=dict(install, operation='update', phase='cancelled'))
    browser.wait.until(lambda _: 'cancelled' in browser.text('#update-message'))
    progress('checking')
    assert 'cancelled' in browser.text('#update-message')
    assert browser.find('#check-update').is_enabled()

    install = confirm_update(browser, update_release)
    update_event(browser, 'instance_lifecycle', data=dict(install, operation='update', phase='stopping'))
    browser.wait.until(lambda _: 'Waiting to reconnect' in browser.text('#login-error'))
    assert not browser.find('#token').is_enabled()
    assert not browser.find('#shell').is_displayed()


@pytest.mark.browser
def test_dashboard_update_legacy_health_allows_sign_in_without_claiming_success(update_release, browser, monkeypatch):
    from aiohttp import web

    dispatch_http = browser.host._dispatch_http
    health = {'status': 'OK', 'instance_id': browser.host.instance_id, 'version': '1.0.8'}

    async def legacy_health(request, body, length):
        if request.path == '/api/health':
            return web.json_response(health)
        return await dispatch_http(request, body, length)

    monkeypatch.setattr(browser.host, '_dispatch_http', legacy_health)
    install = confirm_update(browser, update_release)

    def still_waiting():
        since = browser.driver.execute_script('return performance.now()')
        browser.wait.until(lambda driver: driver.execute_script('''
            return performance.getEntriesByType('resource').some(entry =>
                new URL(entry.name).pathname === '/api/health' && entry.startTime > arguments[0]);
        ''', since))
        assert browser.find('#login').is_displayed()
        assert not browser.find('#token').is_enabled()
        assert not browser.find('#login-form button[type=submit]').is_enabled()

    update_event(browser, 'instance_lifecycle', data=dict(install, operation='update', phase='stopping'))
    browser.wait.until(lambda _: browser.text('#login-error') == 'OlivOS 正在重启，等待重新连接…')
    assert not browser.find('#shell').is_displayed()
    still_waiting()
    health.update(instance_id='replacement', ready=True)
    still_waiting()
    health['update_request_id'] = None
    del health['ready']
    still_waiting()
    del health['update_request_id']
    browser.wait.until(lambda _: '此版本无法确认更新结果' in browser.text('#login-error'))
    assert browser.attribute('#login-error', 'data-kind') == 'info'
    assert browser.find('#token').is_enabled()
    assert browser.find('#login-form button[type=submit]').is_enabled()


@pytest.mark.browser
def test_dashboard_update_recovery_checks_receipt_and_instance(update_release, browser, monkeypatch):
    from aiohttp import web

    dispatch_http = browser.host._dispatch_http
    lose_ack = threading.Event()

    async def lose_install_response(request, body, length):
        response = await dispatch_http(request, body, length)
        if request.path == '/api/update/install' and response.status == 202:
            # The real server accepted the attempt; the proxy never delivered its acknowledgement.
            await asyncio.to_thread(lose_ack.wait, 6)
            return web.Response(status=504)
        return response

    monkeypatch.setattr(browser.host, '_dispatch_http', lose_install_response)
    driver = browser.driver
    install = confirm_update(browser, update_release)

    def assert_unchanged_after_health_probe(notice):
        since = driver.execute_script('return performance.now()')
        browser.wait.until(lambda driver: driver.execute_script('''
            return performance.getEntriesByType('resource').some(entry =>
                new URL(entry.name).pathname === '/api/health' && entry.startTime > arguments[0]);
        ''', since))
        assert browser.text('#login-error') == notice

    # Reinstalling the same actual tag still requires a fresh instance. No installing event is delivered.
    try:
        update_release.receipt = install['request_id']
        assert_unchanged_after_health_probe('')
        assert browser.text('#update-message') == '正在请求安装更新…'
    finally:
        lose_ack.set()
    browser.wait.until(lambda _: browser.text('#update-message') == '未收到安装响应，正在确认更新结果…')
    assert browser.find('#shell').is_displayed()
    update_release.ready = False
    browser.host.instance_id = 'replacement-instance'
    with browser.host.lock:
        browser.host.browser_tokens.clear()
    awaiting_ready = 'OlivOS 正在重启，等待重新连接…'
    browser.wait.until(lambda _: browser.text('#login-error') == awaiting_ready)
    assert not browser.find('#login-form button[type=submit]').is_enabled()
    assert not browser.find('#token').is_enabled()
    driver.execute_script('''
        document.getElementById('token').value = 'wrong-password';
        document.getElementById('login-form').dispatchEvent(new Event('submit', { cancelable: true }));
    ''')
    assert_unchanged_after_health_probe(awaiting_ready)

    # 只以新实例和事务回执确认恢复，不比对实际运行的 tag。
    update_release.ready = True
    update_release.receipt = None
    assert_unchanged_after_health_probe(awaiting_ready)
    update_release.receipt = 'another-update'
    assert_unchanged_after_health_probe(awaiting_ready)
    update_release.tag = '1.0.8-beta.1'
    update_release.receipt = install['request_id']
    save_timeout = pageAPI.instance_status(browser.host)['save_timeout']
    driver.execute_script('''
        const now = performance.now.bind(performance);
        const offset = arguments[0];
        performance.now = () => now() + offset;
    ''', (48 * 60 + save_timeout + update_release.recovery_timeout + 1) * 1000)
    browser.wait.until(lambda _: browser.text('#login-error') == '已更新至 1.0.8-beta.1，请重新登录。')
    assert browser.attribute('#login-error', 'role') == 'status'
    assert browser.find('#token').is_enabled()
    assert browser.find('#login-form button[type=submit]').is_enabled()
    assert browser.host.test_update_requests.empty()
    driver.execute_script('delete performance.now')


@pytest.mark.browser
def test_dashboard_restart_rejection_keeps_in_progress_update(update_release, browser):
    from selenium.webdriver.support import expected_conditions as ec

    browser.click('#dashboard-restart')
    browser.wait.until(ec.alert_is_present()).accept()
    restart = update_request(browser, 'restart_total')
    active = {'operation': 'update', 'phase': 'preparing', 'started_at': restart['started_at'] - 1}
    update_event(browser, 'instance_lifecycle', data=active)
    rejected = {'operation': 'restart', 'phase': 'cancelled', 'reason': 'instance_busy'}
    update_event(browser, 'instance_lifecycle', data=dict(rejected, started_at=restart['started_at'] + 1))
    browser.wait.until(lambda driver: driver.execute_script(
        'return state.seenEvents.has(arguments[0])', browser.host.sequence))
    assert '请稍后重试' not in toast_text(browser)
    update_event(browser, 'instance_lifecycle', data=dict(rejected, **restart))
    browser.wait.until(lambda _: 'OlivOS 正在重启或更新' in toast_text(browser))
    assert browser.host.instance_operation == active
    assert not browser.find('#check-update').is_enabled()
    assert not browser.find('#dashboard-restart').is_enabled()


@pytest.mark.browser
def test_dashboard_update_reports_lifecycle_cancellation_and_recovery_timeout(update_release, browser):
    install = confirm_update(browser, update_release)
    update_event(browser, 'update_install_result', **install, status='installing', install_tag=update_release.tag,
                 save_timeout=20, recovery_timeout=20)
    browser.wait.until(lambda _: browser.text('#update-message') == '正在保存并重启 OlivOS…')
    assert not browser.find('#dashboard-restart').is_enabled()
    update_event(browser, 'instance_lifecycle', data=dict(install, request_id='other-attempt',
                 operation='update', phase='cancelled', reason='timeout'))
    browser.wait.until(lambda driver: driver.execute_script(
        'return state.seenEvents.has(arguments[0])', browser.host.sequence))
    assert '正在保存并重启' in browser.text('#update-message')
    update_event(browser, 'instance_lifecycle',
                 data=dict(install, operation='update', phase='cancelled', reason='timeout'))
    browser.wait.until(lambda _: browser.text('#update-message') == '保存超时，更新已取消。')
    assert browser.find('#dashboard-restart').is_enabled()

    install = confirm_update(browser, update_release)
    update_event(browser, 'update_install_result', **install, status='initializing')
    browser.wait.until(lambda _: browser.text('#update-message') == 'OlivOS 正在初始化，请稍后重试。')

    install = confirm_update(browser, update_release)
    update_event(browser, 'update_progress', **install, status='preparing')
    update_event(browser, 'update_progress', **install, status='authorizing')
    browser.wait.until(lambda _: '确认 Windows 授权' in browser.text('#update-message'))
    assert not browser.find('#dashboard-restart').is_enabled()
    update_event(browser, 'instance_lifecycle', data=dict(install, operation='update', phase='cancelled',
                 install_status='uac_cancelled'))
    browser.wait.until(lambda _: '已取消 Windows 授权' in browser.text('#update-message'))
    assert browser.find('#shell').is_displayed()
    assert browser.find('#check-update').is_enabled()

    install = confirm_update(browser, update_release)
    update_event(browser, 'instance_lifecycle', data=dict(install, operation='update', phase='cancelled',
                 install_status='permission_denied'))
    browser.wait.until(lambda _: '当前实例仍在运行' in browser.text('#update-message'))
    assert '.bak' in browser.text('#update-message')
    assert browser.find('#dashboard-restart').is_enabled()

    install = confirm_update(browser, update_release)
    update_event(browser, 'update_install_result', **install, status='installing', install_tag=update_release.tag,
                 save_timeout=0.05, recovery_timeout=0.05)
    browser.wait.until(lambda _: '.bak' in browser.text('#update-message'))
    assert '超时' in browser.text('#update-message') and '日志' in browser.text('#update-message')
    assert browser.find('#shell').is_displayed()
    assert browser.find('#check-update').is_enabled()


@pytest.mark.browser
@pytest.mark.parametrize('language,label,warning,notice', [
    ('zh-CN', '停止 OlivOS', '确定停止 OlivOS？所有账号和插件都将停止运行。', '正在停止 OlivOS…'),
    ('en-US', 'Stop OlivOS', 'Stop OlivOS? This will stop all accounts and plugins.', 'Stopping OlivOS…'),
])
def test_dashboard_stop_olivos_localizes_confirmation_and_progress(browser, language, label, warning, notice):
    from selenium.webdriver.support import expected_conditions as ec

    browser.driver.execute_script('OlivOSI18N.setLanguage(arguments[0])', language)
    assert browser.text('#exit') == label
    browser.click('#exit')
    prompt = browser.wait.until(ec.alert_is_present())
    assert prompt.text == warning
    prompt.dismiss()
    assert not toast_text(browser)

    # 浏览器夹具没有真实的主控进程，确认只会向测试队列发送关停请求。
    browser.click('#exit')
    browser.wait.until(ec.alert_is_present()).accept()
    browser.wait.until(lambda _: toast_text(browser) == notice)


@pytest.mark.browser
def test_dashboard_uptime_advances_smoothly_between_status_refreshes(browser):
    driver = browser.driver
    browser.open_sidebar()
    browser.click('[data-page="dashboard"]')
    browser.wait.until(lambda _: driver.execute_script("""
        return state.page === 'dashboard' && !!state.uptimeSnapshot &&
          document.getElementById('runtime').textContent.startsWith('运行时长：');
    """))
    # 状态每 3 秒刷新；显示只到秒，时分秒固定两位，任何一次校准都不能让文本回退或跨越超过一秒。
    driver.set_script_timeout(30)
    try:
        result = driver.execute_async_script("""
        const done = arguments[arguments.length - 1];
        const runtime = document.getElementById('runtime');
        const values = [];
        function parse(text) {
          const match = text.match(/^运行时长：(\\d+) 天 (\\d{2}) 时 (\\d{2}) 分 (\\d{2}) 秒$/);
          if (!match) return null;
          return (((Number(match[1]) * 24 + Number(match[2])) * 60 + Number(match[3])) * 60 +
            Number(match[4]));
        }
        let count = 0;
        function step() {
          const value = parse(runtime.textContent);
          if (value === null) {
            done({error: runtime.textContent});
            return;
          }
          values.push(value);
          count += 1;
          if (count >= 25) {
            done({values});
            return;
          }
          setTimeout(step, 50);
        }
        step();
    """)
    finally:
        try:
            driver.set_script_timeout(120)
        except Exception:
            pass
    assert 'error' not in result, result.get('error')
    deltas = [later - earlier for earlier, later in zip(result['values'], result['values'][1:])]
    assert all(delta >= 0 for delta in deltas), deltas
    assert all(delta <= 1 for delta in deltas), deltas
    assert any(delta > 0 for delta in deltas), deltas
    # 运行时长跨越分钟、小时和天后必须继续累计，不能因单位换算出错而重置。
    uptime_boundaries = driver.execute_script(r'''
        return [59, 60, 61, 3599, 3600, 86399, 86400].map(
          (seconds) => uptimeText(seconds * 1000));
    ''')
    assert uptime_boundaries == [
        '运行时长：0 天 00 时 00 分 59 秒',
        '运行时长：0 天 00 时 01 分 00 秒',
        '运行时长：0 天 00 时 01 分 01 秒',
        '运行时长：0 天 00 时 59 分 59 秒',
        '运行时长：0 天 01 时 00 分 00 秒',
        '运行时长：0 天 23 时 59 分 59 秒',
        '运行时长：1 天 00 时 00 分 00 秒',
    ]


def statistics_snapshot(inbound=120, outbound=45, inbound_per_minute=5.0,
                        cpu_percent=32.5, memory_percent=37.5, disk_percent=25.0,
                        process_threads=18, process_handles=400, process_num_fds=None):
    # 仪表盘浏览器用例使用的完整快照，字段与 statisticsAPI.server.snapshot() 保持一致。
    now = time.time()
    timestamps = [now - 30, now - 20, now - 10, now]

    def window_timestamps(capacity, interval):
        return [now - interval * (capacity - index - 1) for index in range(capacity)]

    def padded(values, capacity, lead=0):
        missing = max(0, capacity - len(values))
        if lead == 'first' and values:
            lead = values[0]
        return [lead] * missing + values[-capacity:]

    def performance_window(interval, cpu_value, capacity=60):
        series_timestamps = window_timestamps(capacity, interval)
        series = {key: [cpu_value, cpu_value + 1, cpu_value + 2] for key in (
            'cpu_percent', 'load_1', 'memory_percent', 'swap_percent', 'swap_in_bps',
            'swap_out_bps', 'disk_percent', 'disk_read_bps', 'disk_write_bps',
            'network_recv_bps', 'network_sent_bps', 'process_count', 'process_rss',
            'process_cpu_percent', 'process_threads', 'process_handles',
        )}
        # 进程与线程数量使用独立序列，便于验证缩略图确实使用线程数而非进程数。
        series['process_count'] = [3, 3, 4]
        series['process_threads'] = [18, 19, 20]
        series = {key: padded(item, capacity, 'first') for key, item in series.items()}
        return {
            'interval': interval,
            'capacity': capacity,
            'timestamps': series_timestamps,
            **series,
        }

    def traffic_window(capacity, interval, base):
        series_timestamps = window_timestamps(capacity, interval)
        return {
            'interval': interval,
            'capacity': capacity,
            'timestamps': series_timestamps,
            'inbound': padded([base, base + 1, base + 2], capacity),
            'outbound': padded([base + 3, base + 4, base + 5], capacity),
            'events': padded([base + 6, base + 7, base + 8], capacity),
            'failed': padded([0, 1, 0], capacity),
        }

    return {
        'available': True,
        'sampled_at': now,
        'performance': {
            'sampled_at': now,
            'system': {
                'os': 'Windows',
                'os_release': '11',
                'os_version': '10.0.22631',
                'architecture': 'AMD64',
                'hostname': 'OLIVOS-TEST',
                'cpu_model': 'Test CPU 9000',
                'python_version': '3.11.9',
                'python_implementation': 'CPython',
                'working_directory': 'D:/fixture',
            },
            'cpu': {'percent': cpu_percent, 'count': 8, 'load_1': 1.25, 'load_5': 1.0,
                    'load_15': 0.8, 'physical_count': 4, 'frequency_mhz': 2400,
                    'per_cpu_percent': [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0]},
            'memory': {'total': 16 * 1024 ** 3, 'used': 6 * 1024 ** 3,
                       'available': 10 * 1024 ** 3, 'free': 2 * 1024 ** 3,
                       'percent': memory_percent, 'cached': 3 * 1024 ** 3,
                       'buffers': 256 * 1024 ** 2, 'shared': 128 * 1024 ** 2,
                       'swap_total': 4 * 1024 ** 3, 'swap_used': 1024 ** 3,
                       'swap_free': 3 * 1024 ** 3, 'swap_percent': 25.0,
                       'swap_in_bps': 512, 'swap_out_bps': 256, 'page_faults': None},
            'disk': {'path': 'D:/fixture', 'total': 512 * 1024 ** 3, 'used': 128 * 1024 ** 3,
                     'percent': disk_percent, 'volume_count': 2,
                     'volumes': [{'device': 'C:', 'mountpoint': 'C:\\', 'total': 256 * 1024 ** 3,
                                  'used': 64 * 1024 ** 3, 'percent': 25.0},
                                 {'device': 'D:', 'mountpoint': 'D:\\', 'total': 256 * 1024 ** 3,
                                  'used': 64 * 1024 ** 3, 'percent': 25.0}],
                     'read_bps': 1024, 'write_bps': 2048, 'read_iops': 12.0,
                     'write_iops': 8.0, 'read_latency_ms': 1.8,
                     'write_latency_ms': 2.4},
            'network': {'sent_bps': 4096, 'recv_bps': 8192,
                        'packets_sent_per_second': 10, 'packets_recv_per_second': 20,
                        'errin_per_second': 0.5, 'errout_per_second': 0.25,
                        'dropin_per_second': 1.0, 'dropout_per_second': 0.0,
                        'connection_count': 7,
                        'tcp_states': {'ESTABLISHED': 4, 'TIME_WAIT': 3},
                        'interfaces': [
                            {'name': 'eth0', 'sent_bps': 2048, 'recv_bps': 4096,
                             'errin_per_second': 0.5, 'errout_per_second': 0.0,
                             'dropin_per_second': 1.0, 'dropout_per_second': 0.0},
                            {'name': 'wlan0', 'sent_bps': 1024, 'recv_bps': 2048,
                             'errin_per_second': 0.0, 'errout_per_second': 0.0,
                             'dropin_per_second': 0.0, 'dropout_per_second': 0.0},
                        ]},
            'process': {'count': 3, 'rss': 256 * 1024 ** 2, 'cpu_percent': 12.5,
                        'threads': process_threads, 'handles': process_handles,
                        'num_fds': process_num_fds},
            'history': {
                'interval': 1.0,
                'capacity': 120,
                'timestamps': timestamps,
                'cpu_percent': [10.0, 20.0, 30.0, cpu_percent],
                'load_1': [0.8, 0.95, 1.1, 1.25],
                'memory_percent': [34.0, 35.0, 36.0, memory_percent],
                'swap_percent': [0.0, 0.0, 0.0, 0.0],
                'swap_in_bps': [0, 128, 256, 512],
                'swap_out_bps': [0, 64, 128, 256],
                'disk_percent': [20.0, 21.0, 23.0, disk_percent],
                'disk_read_bps': [100, 200, 500, 1024],
                'disk_write_bps': [200, 400, 1000, 2048],
                'network_recv_bps': [1000, 2000, 4000, 8192],
                'network_sent_bps': [500, 1000, 2000, 4096],
                'process_count': [2, 2, 3, 3],
                'process_rss': [200 * 1024 ** 2, 220 * 1024 ** 2,
                                240 * 1024 ** 2, 256 * 1024 ** 2],
                'process_cpu_percent': [8.0, 9.0, 10.0, 12.5],
                'process_threads': [16, 17, 18, process_threads],
                'process_handles': [380, 390, 395, process_handles],
            },
            'sampling': {'interval': 1.0, 'history_capacity': 120,
                         'long_history_capacity': 901, 'rollup_interval': 60.0,
                         'rollup_capacity': 1441, 'last_sampled_at': now},
            'windows': {
                '1m': performance_window(1.0, 41.0),
                '5m': performance_window(5.0, 51.0),
                '15m': performance_window(15.0, 61.0),
                '1h': performance_window(60.0, 71.0),
                '6h': performance_window(360.0, 81.0),
                '24h': performance_window(600.0, 91.0, 144),
            },
        },
        'traffic': {
            'inbound_total': inbound,
            'outbound_total': outbound,
            'event_total': inbound + 10,
            'failed_total': 2,
            'inbound_per_minute': inbound_per_minute,
            'outbound_per_minute': 3.0,
            'event_per_minute': 6.0,
            'failed_per_minute': 1.0,
            'bucket_seconds': 5.0,
            'history_capacity': 60,
            'history': [
                {'ts': now - 10, 'inbound': 10, 'outbound': 4, 'events': 11, 'failed': 0},
                {'ts': now - 5, 'inbound': 12, 'outbound': 5, 'events': 13, 'failed': 1},
                {'ts': now, 'inbound': 8, 'outbound': 3, 'events': 9, 'failed': 1},
            ],
            'windows': {
                '1m': traffic_window(12, 5.0, 10),
                '5m': traffic_window(60, 5.0, 20),
                '15m': traffic_window(60, 15.0, 30),
                '1h': traffic_window(60, 60.0, 40),
                '6h': traffic_window(60, 360.0, 50),
                '24h': traffic_window(144, 600.0, 60),
            },
        },
    }


PROCESS_ROOT_CREATED_AT = time.time() - 60
PROCESS_CHILD_CREATED_AT = time.time() - 30


def process_tree_snapshot():
    # 进程标签使用按需接口，这里提供一棵包含父子进程和线程的最小树。
    now = time.time()
    return {
        'available': True,
        'sampled_at': now,
        'root_pid': 1000,
        'process_count': 2,
        'thread_count': 3,
        'roots': [{
            'pid': 1000,
            'ppid': 900,
            'name': 'python.exe',
            'status': 'running',
            'username': 'tester',
            'create_time': PROCESS_ROOT_CREATED_AT,
            'cmdline': 'python.exe main.py --token ********',
            'exe': 'C:/OlivOS/python.exe',
            'memory_rss': 128 * 1024 ** 2,
            'memory_vms': 256 * 1024 ** 2,
            'memory_percent': 3.2,
            'memory_peak': 144 * 1024 ** 2,
            'memory_private': 120 * 1024 ** 2,
            'memory_shared': 8 * 1024 ** 2,
            'cpu_percent': 2.5,
            'cpu_user': 1.2,
            'cpu_system': 0.3,
            'cpu_children_user': 0.1,
            'cpu_children_system': 0.05,
            'cpu_iowait': 0.0,
            'nice': 0,
            'io_priority': {'class': 2, 'value': 0},
            'cpu_affinity': [0, 1, 2, 3],
            'ctx_switches': {'voluntary': 120, 'involuntary': 4},
            'io': {'read_count': 10, 'write_count': 20,
                   'read_bytes': 10240, 'write_bytes': 20480},
            'thread_count': 2,
            'handles': 100,
            'num_fds': 42,
            'threads': [
                {'id': 1001, 'user': 0.8, 'system': 0.2, 'cpu_percent': 50.0,
                 'name': 'main', 'python_name': 'MainThread', 'state': 'S',
                 'priority': 20, 'nice': 0, 'processor': 1,
                 'ctx_switches': {'voluntary': 30, 'involuntary': 1},
                 'wchan': 'futex_wait_queue_me',
                 'start_time': PROCESS_ROOT_CREATED_AT + 1,
                 'start_module': 'python311.dll+0x4A2C'},
                {'id': 1002, 'user': 0.4, 'system': 0.1, 'cpu_percent': 25.0,
                 'name': 'worker', 'python_name': 'Thread-1', 'state': 'R',
                 'priority': 20, 'nice': 0, 'processor': 2,
                 'ctx_switches': {'voluntary': 10, 'involuntary': 0}},
            ],
            'threads_truncated': False,
            'children': [{
                'pid': 1001,
                'ppid': 1000,
                'name': 'python.exe',
                'status': 'sleeping',
                'username': 'tester',
                'create_time': PROCESS_CHILD_CREATED_AT,
                'cmdline': 'python.exe plugin_worker.py',
                'exe': 'C:/OlivOS/python.exe',
                'memory_rss': 64 * 1024 ** 2,
                'memory_vms': 128 * 1024 ** 2,
                'memory_percent': 1.6,
                'cpu_percent': 0.5,
                'cpu_user': 0.2,
                'cpu_system': 0.1,
                'thread_count': 1,
                'handles': 20,
                'num_fds': 18,
                'threads': [
                    {'id': 1003, 'user': 0.2, 'system': 0.1, 'cpu_percent': 0.0,
                     'name': 'worker', 'state': 'S', 'priority': 20, 'nice': 0, 'processor': 3},
                ],
                'threads_truncated': False,
                'children': [],
            }],
        }],
    }


def process_detail_snapshot(pid, create_time=None):
    # 进程详情按需加载，覆盖文件、连接、完整内存和内存映射四类高成本数据。
    return {
        'available': True,
        'pid': pid,
        'create_time': create_time or 0.0,
        'sampled_at': time.time(),
        'open_files': {
            'count': 2,
            'items': [
                {'path': 'C:/OlivOS/logfile/a.log', 'fd': 3, 'mode': 'r', 'position': 0},
                {'path': 'C:/OlivOS/conf/account.json', 'fd': 4, 'mode': 'r', 'position': 0},
            ],
            'truncated': False,
        },
        'connections': {
            'count': 1,
            'items': [{
                'fd': 5, 'family': 'AF_INET', 'type': 'SOCK_STREAM',
                'laddr': {'ip': '127.0.0.1', 'port': 8080},
                'raddr': {'ip': '127.0.0.1', 'port': 9090},
                'status': 'ESTABLISHED',
            }],
            'truncated': False,
        },
        'memory_full': {
            'rss': 128 * 1024 ** 2, 'vms': 256 * 1024 ** 2,
            'uss': 96 * 1024 ** 2, 'pss': 100 * 1024 ** 2,
            'private': 120 * 1024 ** 2, 'peak_wset': 144 * 1024 ** 2,
        },
        'memory_maps': {
            'count': 1,
            'items': [{
                'path': 'C:/Windows/System32/ntdll.dll',
                'metrics': {'rss': 4096, 'size': 8192, 'pss': 5000},
            }],
            'truncated': False,
        },
        'errors': [],
    }


def chart_contract(driver, selector):
    # 读取图表容量与每条折线的实际点数，用于验证空桶回填后横轴点位固定。
    return driver.execute_script(r"""
        const svg = document.querySelector(arguments[0]).querySelector('svg');
        return {
          capacity: Number(svg.dataset.capacity),
          seriesCount: Number(svg.dataset.seriesCount),
          pointCounts: [...svg.querySelectorAll('.chart-series')].map(
            (series) => series.getAttribute('points').trim().split(/\s+/).length),
        };
    """, selector)


def hover_chart(driver, selector, ratio):
    # 按图表真实宽度换算指针位置并悬停，返回值来自页面实际生成的时间提示框。
    return driver.execute_script("""
        const container = document.querySelector(arguments[0]);
        const svg = container.querySelector('svg');
        const rect = svg.getBoundingClientRect();
        container.dispatchEvent(new PointerEvent('pointermove', {
          bubbles: true,
          clientX: rect.left + rect.width * arguments[1],
          clientY: rect.top + rect.height / 2,
        }));
        const tooltip = container.querySelector('.chart-tooltip');
        const cursor = container.querySelector('.chart-cursor');
        return {
          hidden: tooltip.hidden,
          text: tooltip.textContent,
          rows: [...tooltip.querySelectorAll('.chart-tooltip-row')].map((row) => {
            const label = row.querySelector('.chart-tooltip-label');
            const value = row.querySelector('.chart-tooltip-value');
            return {
              label: label ? label.textContent : '',
              value: value ? value.textContent : '',
            };
          }),
          cursorVisible: getComputedStyle(cursor).display !== 'none',
        };
    """, selector, ratio)


def metric_card_text(driver, label):
    # 按指标名称读取合并网格中的卡片文本，避免依赖卡片在 DOM 里的固定序号。
    return driver.execute_script("""
        const card = [...document.querySelectorAll('#performance-metrics .metric-card')]
          .find((node) => node.querySelector('.metric-label').textContent === arguments[0]);
        return card ? card.textContent : '';
    """, label)


@pytest.mark.browser
def test_dashboard_statistics_render_update_and_stay_mobile_safe(browser):
    driver = browser.driver
    counts = {
        'inbound': 120, 'inbound_per_minute': 5.0,
        'cpu': 32.5, 'memory': 37.5, 'disk': 25.0,
    }

    def snapshot():
        return statistics_snapshot(
            inbound=counts['inbound'], inbound_per_minute=counts['inbound_per_minute'],
            cpu_percent=counts['cpu'], memory_percent=counts['memory'],
            disk_percent=counts['disk'])

    browser.host.runtime['statistics'] = SimpleNamespace(Proc_type='statistics', snapshot=snapshot)
    browser.open_sidebar()
    browser.click('[data-page="dashboard"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return !document.getElementById('statistics-content').hidden"))
    assert browser.find('#performance-title').text == '性能'
    assert driver.execute_script(
        "return document.querySelectorAll('#statistics-content .dashboard-panel').length") == 1
    assert driver.execute_script("return document.querySelectorAll('.metric-card').length") == 6
    assert 'CPU' in browser.find('#performance-metrics').text
    assert '内存' in browser.find('#performance-metrics').text
    assert '磁盘' in browser.find('#performance-metrics').text
    assert '收发消息' in browser.find('#performance-metrics').text
    assert '事件总量' not in browser.find('#performance-metrics').text
    assert 'OlivOS 进程' not in browser.find('#performance-metrics').text
    assert '2 个卷' in browser.find('#performance-metrics').text
    # 网络与消息卡片分别合并上下行、出入站数据，并和普通性能指标处于同一网格。
    network_text = metric_card_text(driver, '网络')
    assert '↓ 8.0 KiB/s' in network_text and '↑ 4.0 KiB/s' in network_text
    traffic_text = metric_card_text(driver, '收发消息')
    assert '↓ 5 条/分钟 · ↑ 3 条/分钟' in traffic_text
    assert '累计 收 120 · 发 45' in traffic_text
    # 磁盘卡的环图表示占用率，小字同时展示读写瞬时速率。
    disk_text = metric_card_text(driver, '磁盘')
    assert '读取 1.0 KiB/s' in disk_text and '写入 2.0 KiB/s' in disk_text
    # OlivOS 进程规模归入 CPU 卡，进程 CPU/内存占整机的比例分别画成环内副弧。
    cpu_text = metric_card_text(driver, 'CPU')
    assert 'OlivOS 3 进程' in cpu_text and '18 线程' in cpu_text and '0.13 核心' in cpu_text
    assert '| OlivOS 3 进程' in cpu_text
    cpu_ring = '.metric-ring-card[data-ring="cpu"] .metric-ring'
    assert abs(float(browser.attribute(cpu_ring, 'data-secondary-percent')) - 1.5625) < 0.0001
    assert abs(float(browser.attribute(f'{cpu_ring} .metric-ring-secondary', 'stroke-dashoffset')) - 98.4375) < 0.0001
    memory_text = metric_card_text(driver, '内存')
    assert 'OlivOS 256.0 MiB (1.6%)' in memory_text and '| OlivOS 256.0 MiB' in memory_text
    assert '换入' not in memory_text and '换出' not in memory_text
    memory_ring = '.metric-ring-card[data-ring="memory"] .metric-ring'
    assert abs(float(browser.attribute(memory_ring, 'data-secondary-percent')) - 1.5625) < 0.0001
    memory_arc = f'{memory_ring} .metric-ring-secondary'
    assert abs(float(browser.attribute(memory_arc, 'stroke-dashoffset')) - 98.4375) < 0.0001
    # CPU、内存、磁盘使用环形卡，网络和消息卡保留文字卡。
    rings = driver.execute_script("""
        return [...document.querySelectorAll('.metric-ring-card')].map((card) => ({
          label: card.querySelector('.metric-label').textContent,
          value: card.querySelector('.metric-value').textContent,
          offset: Number(card.querySelector('.metric-ring-progress').getAttribute('stroke-dashoffset')),
        }));
    """)
    assert [(item['label'], item['value'], item['offset']) for item in rings] == [
        ('CPU', '32.5%', 67.5),
        ('内存', '37.5%', 62.5),
        ('磁盘', '25.0%', 75.0),
    ]
    # 六张趋势图分别嵌入 CPU、内存、磁盘、网络、收发消息和失败事件卡片，独立趋势区不再保留。
    assert driver.execute_script("return document.querySelectorAll('.trend-card').length") == 0
    cards = driver.execute_script("""
        return [...document.querySelectorAll('#performance-metrics .metric-card')].map((card) => {
          const chart = card.querySelector('.metric-card-chart');
          return {
            label: card.querySelector('.metric-label').textContent,
            chart: chart ? chart.id : '',
            ring: Boolean(card.querySelector('.metric-ring')),
          };
        });
    """)
    assert cards == [
        {'label': 'CPU', 'chart': 'dashboard-cpu-chart', 'ring': True},
        {'label': '内存', 'chart': 'dashboard-memory-chart', 'ring': True},
        {'label': '磁盘', 'chart': 'dashboard-disk-chart', 'ring': True},
        {'label': '网络', 'chart': 'dashboard-network-chart', 'ring': False},
        {'label': '收发消息', 'chart': 'dashboard-traffic-chart', 'ring': False},
        {'label': '失败事件', 'chart': 'dashboard-failure-chart', 'ring': False},
    ]
    # 这一页的折线图不再显示图例，信息由图表悬停提示和卡片文字承担。
    assert driver.execute_script(
        "return document.querySelectorAll('#performance-metrics .chart-legend').length") == 0
    # CPU/内存/磁盘/网络图固定 120 点容量，收发消息与失败事件图沿用统计模块的 60 点容量；
    # 性能序列左侧空槽用最早有效值回填，流量计数序列才补零。
    assert chart_contract(driver, '#dashboard-cpu-chart') == {
        'capacity': 120, 'seriesCount': 1, 'pointCounts': [120]}
    assert chart_contract(driver, '#dashboard-memory-chart') == {
        'capacity': 120, 'seriesCount': 1, 'pointCounts': [120]}
    # 内存图只绘制占用率；换入/换出改由性能页图表展示。
    assert driver.execute_script("""
        return [...document.querySelectorAll('#dashboard-memory-chart .chart-series')]
          .map((series) => series.dataset.series);
    """) == ['chart-series-memory']
    # 比例类图表保持线性，磁盘 IO、网络使用对数标尺；收发消息和失败事件使用线性标尺。
    assert driver.execute_script("""
        return ['#dashboard-cpu-chart', '#dashboard-memory-chart', '#dashboard-disk-chart',
          '#dashboard-network-chart', '#dashboard-traffic-chart',
          '#dashboard-failure-chart'].map(
          (selector) => document.querySelector(selector).querySelector('svg').dataset.scale);
    """) == ['linear', 'linear', 'log', 'log', 'linear', 'linear']
    assert chart_contract(driver, '#dashboard-disk-chart') == {
        'capacity': 120, 'seriesCount': 2, 'pointCounts': [120, 120]}
    # 磁盘折线图必须绘制读取/写入速率，而不是磁盘占用率。
    assert driver.execute_script("""
        return [...document.querySelectorAll('#dashboard-disk-chart .chart-series')]
          .map((series) => series.dataset.series);
    """) == ['chart-series-disk-read', 'chart-series-disk-write']
    assert chart_contract(driver, '#dashboard-network-chart') == {
        'capacity': 120, 'seriesCount': 2, 'pointCounts': [120, 120]}
    assert chart_contract(driver, '#dashboard-traffic-chart') == {
        'capacity': 60, 'seriesCount': 2, 'pointCounts': [60, 60]}
    assert chart_contract(driver, '#dashboard-failure-chart') == {
        'capacity': 60, 'seriesCount': 1, 'pointCounts': [60]}
    # 环形图绝对定位在折线图左侧，与图表区域重叠但保留原有百分比显示。
    assert driver.execute_script("""
        const card = [...document.querySelectorAll('#performance-metrics .metric-card')]
          .find((node) => node.querySelector('.metric-label').textContent === 'CPU');
        const ring = card.querySelector('.metric-ring');
        const chart = card.querySelector('.metric-card-chart');
        const ringRect = ring.getBoundingClientRect();
        const chartRect = chart.getBoundingClientRect();
        return getComputedStyle(ring).position === 'absolute' &&
          Math.abs(ringRect.left - chartRect.left) <= 1 &&
          ringRect.right > chartRect.left &&
          ringRect.bottom > chartRect.top &&
          ringRect.top < chartRect.bottom;
    """)
    # 六张卡片图都使用渐变面积填充，性能页仍保持无面积的独立图表。
    assert driver.execute_script("""
        return ['#dashboard-cpu-chart', '#dashboard-memory-chart', '#dashboard-disk-chart',
          '#dashboard-network-chart', '#dashboard-traffic-chart',
          '#dashboard-failure-chart'].map((selector) => {
          const chart = document.querySelector(selector);
          const areas = [...chart.querySelectorAll('.chart-area')];
          return [areas.length, areas.every(
            (area) => area.getAttribute('fill').startsWith('url(#'))];
        });
    """) == [[1, True], [1, True], [2, True], [2, True], [2, True], [1, True]]
    # 左侧空槽用最早采样回填，不能把尚未采样的区域直接压到 0 基线。
    leading_cpu = driver.execute_script("""
        const line = document.querySelector('#dashboard-cpu-chart .chart-series-cpu');
        const points = line.getAttribute('points').trim().split(/\\s+/);
        const history = state.statistics.performance.history.cpu_percent;
        return {
          first: points[0].split(',')[1],
          firstActual: points[points.length - history.length].split(',')[1],
          baseline: '38.00',
        };
    """)
    assert leading_cpu['first'] == leading_cpu['firstActual']
    assert leading_cpu['first'] != leading_cpu['baseline']
    network_tip = hover_chart(driver, '#dashboard-network-chart', 0.999)
    assert network_tip['hidden'] is False and network_tip['cursorVisible'] is True
    assert '网络下行' in network_tip['text'] and '8.0 KiB/s' in network_tip['text']
    assert '网络上行' in network_tip['text'] and '4.0 KiB/s' in network_tip['text']
    disk_tip = hover_chart(driver, '#dashboard-disk-chart', 0.999)
    assert '读取' in disk_tip['text'] and '1.0 KiB/s' in disk_tip['text']
    assert '写入' in disk_tip['text'] and '2.0 KiB/s' in disk_tip['text']
    memory_tip = hover_chart(driver, '#dashboard-memory-chart', 0.999)
    assert '内存使用率' in memory_tip['text'] and '37.5%' in memory_tip['text']
    assert '换入' not in memory_tip['text'] and '换出' not in memory_tip['text']
    # 收发消息和失败事件的悬停值直接使用桶内实际条数，不再换算成条/分钟。
    traffic_tip = hover_chart(driver, '#dashboard-traffic-chart', 0.999)
    assert '收' in traffic_tip['text'] and '8 条' in traffic_tip['text']
    assert '发' in traffic_tip['text'] and '3 条' in traffic_tip['text']
    failure_tip = hover_chart(driver, '#dashboard-failure-chart', 0.999)
    assert '失败' in failure_tip['text'] and '1 条' in failure_tip['text']

    # 悬停提示高于图表时必须能溢出显示，不能被子卡片裁掉底部。
    # 内存图现在只绘制一条序列，临时补足提示行以稳定覆盖超高场景。
    tooltip_overflow = driver.execute_script("""
        const chart = document.querySelector('#dashboard-memory-chart');
        const tooltip = chart.querySelector('.chart-tooltip');
        const rows = [...tooltip.querySelectorAll('.chart-tooltip-row')];
        const extraRows = [];
        for (let index = 0; index < 4; index += 1) {
          const row = rows[index % rows.length].cloneNode(true);
          tooltip.append(row);
          extraRows.push(row);
        }
        const result = {
          overflow: getComputedStyle(chart).overflow,
          tooltipBottom: tooltip.getBoundingClientRect().bottom,
          chartBottom: chart.getBoundingClientRect().bottom,
        };
        extraRows.forEach((row) => row.remove());
        return result;
    """)
    assert tooltip_overflow['overflow'] == 'visible'
    assert tooltip_overflow['tooltipBottom'] > tooltip_overflow['chartBottom']
    padding_tip = hover_chart(driver, '#dashboard-network-chart', 0.0)
    assert padding_tip['hidden'] is False
    assert '暂无历史采样' in padding_tip['text']
    # 百分比越界与非法值只能在环图边界内收敛，不能生成负数或超出整圈的进度。
    clamped = driver.execute_script("""
        const high = ringMetricCard('High', 150, '', 'cpu');
        const low = ringMetricCard('Low', 'invalid', '', 'cpu');
        return [high, low].map((card) => [
          card.querySelector('.metric-value').textContent,
          card.querySelector('.metric-ring-progress').getAttribute('stroke-dashoffset'),
        ]);
    """)
    assert clamped == [['100.0%', '0'], ['0.0%', '100']]

    # 修改快照后主动刷新，确认轮询会把累计值更新到现有卡片，而不是重复堆叠。
    counts['inbound'] = 140
    counts['inbound_per_minute'] = 6.0
    counts['cpu'] = 46.0
    counts['memory'] = 51.0
    counts['disk'] = 72.0
    driver.execute_async_script("""
        const done = arguments[0];
        refreshStatus().then(() => done(true), (error) => done(String(error)));
    """)
    traffic_text = metric_card_text(driver, '收发消息')
    assert '↓ 6 条/分钟 · ↑ 3 条/分钟' in traffic_text
    assert '累计 收 140 · 发 45' in traffic_text
    assert driver.execute_script("return document.querySelectorAll('.metric-card').length") == 6
    assert driver.execute_script("return document.querySelectorAll('.metric-card-chart').length") == 6
    updated = driver.execute_script("""
        return [...document.querySelectorAll('.metric-ring-card .metric-value')]
          .map((node) => node.textContent);
    """)
    assert updated == ['46.0%', '51.0%', '72.0%']

    # 宽屏 3 列，中等宽度 2 列，窄屏 1 列。
    def metric_rows(selector):
        return driver.execute_script("""
            const tops = [...document.querySelectorAll(arguments[0])].map(
              (card) => Math.round(card.getBoundingClientRect().top));
            const rows = [];
            for (const top of tops) {
              if (!rows.length || rows[rows.length - 1].top !== top) rows.push({top, count: 0});
              rows[rows.length - 1].count += 1;
            }
            return rows.map((row) => row.count);
        """, selector)

    assert metric_rows('#performance-metrics .metric-card') == [3, 3]

    # 所有卡片应保持等高，避免不同行因小字换行而高低不齐。
    assert driver.execute_script("""
        const heights = [...document.querySelectorAll('#performance-metrics .metric-card')]
          .map((card) => Math.round(card.getBoundingClientRect().height));
        return new Set(heights).size;
    """) == 1

    # 折线图和环形图保持与调整前相近的高度，避免卡片被撑得过高。
    visual = driver.execute_script("""
        const card = [...document.querySelectorAll('#performance-metrics .metric-card')]
          .find((node) => node.querySelector('.metric-label').textContent === 'CPU');
        const chart = card.querySelector('.metric-card-chart').getBoundingClientRect();
        const ring = card.querySelector('.metric-ring').getBoundingClientRect();
        return {chart: chart.height, ringWidth: ring.width, ringHeight: ring.height};
    """)
    assert 74 <= visual['chart'] <= 84
    assert 64 <= visual['ringWidth'] <= 74
    assert abs(visual['ringWidth'] - visual['ringHeight']) <= 1

    set_viewport(browser, 900, 720, mobile_device=True)
    panel_tops = driver.execute_script("""
        return [...document.querySelectorAll('.dashboard-panel')].map(
          (panel) => Math.round(panel.getBoundingClientRect().top));
    """)
    assert len(panel_tops) == 1

    assert metric_rows('#performance-metrics .metric-card') == [2, 2, 2]

    # 两列布局下环形卡与普通卡同排，折线图底边必须对齐。
    chart_bottoms = driver.execute_script("""
        const cards = [...document.querySelectorAll('#performance-metrics .metric-card')];
        const find = (label) => cards.find(
          (node) => node.querySelector('.metric-label').textContent === label);
        return ['磁盘', '网络'].map((label) => Math.round(
          find(label).querySelector('.metric-card-chart').getBoundingClientRect().bottom));
    """)
    assert abs(chart_bottoms[0] - chart_bottoms[1]) <= 1

    # 窄屏降到单列，同时避免水平滚动、图表越界并保持卡片对比度。
    set_viewport(browser, 390, 640, mobile_device=True)
    assert metric_rows('#performance-metrics .metric-card') == [1, 1, 1, 1, 1, 1]

    set_viewport(browser, 320, 640, mobile_device=True)
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.scrollWidth <= innerWidth"))
    assert metric_rows('#performance-metrics .metric-card') == [1, 1, 1, 1, 1, 1]
    chart_cards_fit = driver.execute_script("""
        return [...document.querySelectorAll('.metric-chart-card')].every((card) => {
          const chart = card.querySelector('.metric-card-chart').getBoundingClientRect();
          const box = card.getBoundingClientRect();
          return chart.left >= box.left && chart.right <= box.right;
        });
    """)
    assert chart_cards_fit
    contrasts = driver.execute_script("""
        function channels(color) {
          return (color.match(/[\\d.]+/g) || []).slice(0, 3).map(Number);
        }
        function luminance(color) {
          const values = channels(color).map((value) => {
            value /= 255;
            return value <= 0.03928 ? value / 12.92 : Math.pow((value + 0.055) / 1.055, 2.4);
          });
          return values[0] * 0.2126 + values[1] * 0.7152 + values[2] * 0.0722;
        }
        function contrast(theme) {
          document.documentElement.dataset.theme = theme;
          const card = document.querySelector('.metric-card');
          const value = card.querySelector('.metric-value');
          const first = luminance(getComputedStyle(card).backgroundColor);
          const second = luminance(getComputedStyle(value).color);
          return (Math.max(first, second) + 0.05) / (Math.min(first, second) + 0.05);
        }
        return {light: contrast('light'), dark: contrast('dark')};
    """)
    assert contrasts['light'] >= 7
    assert contrasts['dark'] >= 7
    assert driver.execute_script("return document.documentElement.scrollWidth <= innerWidth")

    # 移动端必须按工具栏、更新通知、运行时长、性能标题、收发消息卡片依次纵向排列。
    tops = driver.execute_script("""
        const trafficCard = [...document.querySelectorAll('#performance-metrics .metric-card')]
          .find((card) => card.querySelector('.metric-label').textContent === '收发消息');
        const selectors = [
          '#dashboard .runtime-summary .toolbar',
          '#update-status',
          '#runtime',
          '#performance-title',
        ];
        const tops = selectors.map((selector) => Math.round(
          document.querySelector(selector).getBoundingClientRect().top));
        tops.push(Math.round(trafficCard.getBoundingClientRect().top));
        return tops;
    """)
    assert all(later > earlier for earlier, later in zip(tops, tops[1:])), tops
    # 检查更新工具栏与新版本通知都位于运行状态分割线之上。
    divider_layout = driver.execute_script("""
        const toolbar = document.querySelector('#dashboard .runtime-summary .toolbar');
        const update = document.getElementById('update-status');
        const divider = document.getElementById('runtime-details');
        const dividerTop = divider.getBoundingClientRect().top;
        return {
          toolbarAbove: toolbar.getBoundingClientRect().bottom <= dividerTop + 1,
          updateAbove: update.getBoundingClientRect().bottom <= dividerTop + 1,
          hasBorder: parseFloat(getComputedStyle(divider).borderTopWidth) > 0,
        };
    """)
    assert divider_layout == {'toolbarAbove': True, 'updateAbove': True, 'hasBorder': True}
    # 仪表盘只能通过 /api/status 获取统计，不能再请求旧路由。
    assert not driver.execute_script("""
        return performance.getEntriesByType('resource')
          .some((entry) => entry.name.includes('/api/statistics'));
    """)


@pytest.mark.browser
def test_performance_page_renders_category_navigation_and_mobile_layout(browser):
    driver = browser.driver
    browser.host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', snapshot=statistics_snapshot,
        process_tree_snapshot=process_tree_snapshot,
        process_detail_snapshot=process_detail_snapshot)
    browser.open_sidebar()
    browser.click('[data-page="performance"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return state.page === 'performance' && !document.getElementById('performance-content').hidden"))
    assert browser.find('#page-title').text == '性能'
    assert browser.find('[data-page="performance"]').get_attribute('aria-current') == 'page'
    time.sleep(0.2)
    # 性能分类复用主页面导航的选中态：主题背景、主色边框与左侧强调条应与导航基准一致。
    assert driver.execute_script("""
        const navigation = getComputedStyle(
          document.querySelector('#navigation [data-page="performance"]'));
        const performanceCategory = getComputedStyle(
          document.querySelector('[data-performance-category="overview"]'));
        return {
          background: performanceCategory.backgroundColor === navigation.backgroundColor,
          border: performanceCategory.borderColor === navigation.borderColor,
          shadow: performanceCategory.boxShadow === navigation.boxShadow,
        };
    """) == {'background': True, 'border': True, 'shadow': True}
    navigation_button = '#navigation [data-page="performance"]'
    category_button = '[data-performance-category="overview"]'
    pressed_script = """
        const style = getComputedStyle(document.querySelector(arguments[0]));
        return {
          background: style.backgroundColor,
          border: style.borderColor,
          shadow: style.boxShadow,
          outline: style.outline,
        };
    """
    browser.press(navigation_button)
    time.sleep(0.2)
    navigation_pressed = driver.execute_script(pressed_script, navigation_button)
    browser.release()
    time.sleep(0.05)
    browser.press(category_button)
    time.sleep(0.2)
    category_pressed = driver.execute_script(pressed_script, category_button)
    browser.release()
    assert category_pressed == navigation_pressed
    assert driver.execute_script("""
        return ['performance-cpu-chart-title', 'performance-memory-chart-title',
          'performance-disk-usage-chart-title', 'performance-network-chart-title',
          'performance-load-chart-title', 'performance-traffic-chart-title'].map(
          (id) => document.getElementById(id).textContent);
    """) == ['CPU', '内存', '磁盘', '网络', 'OlivOS 负载', '消息']
    # CPU 详情默认隐藏在概览之后，读取 textContent 以校验已渲染内容。
    assert '负载 1.25' in browser.find('#performance-cpu-readout').get_attribute('textContent')
    assert 'OlivOS 负载 0.13 核心' in browser.find('#performance-load-readout').get_attribute(
        'textContent')
    assert browser.find('[data-performance-stat="cpu-machine-load"]').get_attribute(
        'textContent') == '1.25 / 1.00 / 0.80'
    assert browser.find('[data-performance-stat="cpu-load"]').get_attribute(
        'textContent') == '0.13 核心'
    assert browser.find('[data-performance-stat="cpu-model"]').get_attribute(
        'textContent') == 'Test CPU 9000'
    assert '正在读取监测数据' not in browser.find('#performance-statistics-note').text
    assert browser.find('[data-performance-stat="system-cpu-model"]').text == 'Test CPU 9000'
    assert browser.find('[data-performance-stat="system-os"]').text == 'Windows'
    assert browser.find('[data-performance-stat="system-python-version"]').text == '3.11.9'
    assert browser.find('[data-performance-stat="system-memory-total"]').text == '16.0 GiB'
    assert 'Windows 11' in browser.find('#performance-overview-readout').text

    # 左侧分类导航按任务管理器风格排列，默认选中概览，性能类目显示小型趋势图。
    category_state = driver.execute_script("""
        return [...document.querySelectorAll('#performance-content .performance-category')]
          .map((node) => ({
            key: node.dataset.performanceCategory,
            selected: node.getAttribute('aria-selected'),
            mini: Boolean(node.querySelector('[data-performance-mini] .mini-line')),
          }));
    """)
    assert [item['key'] for item in category_state] == [
        'overview', 'cpu', 'memory', 'disk', 'network', 'traffic', 'processes',
    ]
    assert category_state[0]['selected'] == 'true'
    assert not category_state[0]['mini']
    assert all(item['mini'] for item in category_state[1:])
    # CPU、内存、磁盘迷你趋势图固定使用 0-100 标度，稳定值不应贴顶。
    percentage_minis = driver.execute_script(r'''
        return ['cpu', 'memory', 'disk'].map((key) => {
          const svg = document.querySelector('[data-performance-mini=' + key + '] svg');
          const points = svg.querySelector('.mini-line').getAttribute('points')
            .trim().split(/\s+/);
          return {
            maximum: Number(svg.dataset.maximum),
            y: Number(points[points.length - 1].split(',')[1]),
          };
        });
    ''')
    assert [item['maximum'] for item in percentage_minis] == [100, 100, 100]
    assert all(item['y'] > 10 for item in percentage_minis)
    process_summary = driver.execute_script(
        'return document.querySelector(`[data-performance-summary=processes]`).textContent')
    assert process_summary == '3 进程 · 18 线程'
    process_mini = driver.execute_script('''
        const svg = document.querySelector(`[data-performance-mini=processes] svg`);
        return {maximum: Number(svg.dataset.maximum),
                points: svg.querySelector('.mini-line').getAttribute('points')};
    ''')
    assert process_mini['maximum'] == 20
    assert process_mini['points']
    assert browser.find('#performance-process-count-readout').get_attribute(
        'textContent') == '3 进程 · 18 线程'
    network_summary = driver.execute_script(
        "return document.querySelector('[data-performance-summary=\"network\"]').textContent")
    assert '↓ 8.0 KiB/s' in network_summary
    assert '↑' not in network_summary
    network_value = driver.execute_script(
        "return document.getElementById('performance-network-value').textContent")
    assert '↓ 8.0 KiB/s' in network_value
    assert '↑ 4.0 KiB/s' in network_value
    traffic_summary = driver.execute_script(
        "return document.querySelector('[data-performance-summary=\"traffic\"]').textContent")
    assert '↓ 5' in traffic_summary
    assert '↑ 3' in traffic_summary
    assert '条/分钟' not in traffic_summary
    assert driver.execute_script("""
        const list = document.querySelector('.performance-categories');
        const detail = document.querySelector('.performance-detail');
        return getComputedStyle(document.getElementById('performance-content')).display === 'grid' &&
          list.getBoundingClientRect().right <= detail.getBoundingClientRect().left;
    """)
    assert driver.execute_script("""
        return [...document.querySelectorAll('[data-performance-view]')]
          .filter((view) => !view.hidden).map((view) => view.dataset.performanceView);
    """) == ['overview']

    # 进程标签按需读取进程树，显示父子进程与每个进程下的线程。
    browser.click('[data-performance-category="processes"]')
    browser.wait.until(lambda _: driver.execute_script("""
        return !document.getElementById('performance-view-processes').hidden &&
          document.querySelectorAll('#performance-process-tree .process-node').length === 2;
    """))
    assert '2 个进程' in browser.find('#performance-processes-readout').text
    assert '3 个线程' in browser.find('#performance-processes-readout').text
    process_summary = browser.find('#performance-view-processes .performance-view-value').text
    assert process_summary.startswith('3 ')
    assert len(process_summary.split()) == 8
    assert ' 18 ' in process_summary
    assert ' 400 ' in process_summary
    assert driver.execute_script("""
        return {
          rootBadge: document.querySelector('.process-root-badge').textContent,
          threads: document.querySelectorAll('#performance-process-tree .process-thread').length,
          children: document.querySelectorAll('#performance-process-tree .process-children .process-node').length,
        };
    """) == {'rootBadge': 'OlivOS 主进程', 'threads': 3, 'children': 1}
    process_row_text = driver.execute_script(
        "return document.querySelector('#performance-process-tree .process-row').textContent")
    assert '句柄 100' in process_row_text
    assert '文件描述符 42' in process_row_text
    process_facts = driver.execute_script(
        "return document.querySelector('.process-facts').textContent")
    assert '虚拟内存' in process_facts
    assert '256.0 MiB' in process_facts
    assert 'CPU 亲和性' in process_facts
    assert '0-3（4）' in process_facts
    assert '读 10.0 KiB（10 次）' in process_facts
    assert '写 20.0 KiB（20 次）' in process_facts
    process_commands = driver.execute_script("""
        return [...document.querySelectorAll('.process-command')]
          .map((node) => node.textContent).join('\\n');
    """)
    assert 'C:/OlivOS/python.exe' in process_commands
    assert 'main.py' in process_commands
    first_thread = driver.execute_script(
        "return document.querySelector('#performance-process-tree .process-thread').textContent")
    assert 'main' in first_thread
    assert 'MainThread' in first_thread
    assert '睡眠' in first_thread
    assert 'CPU 50.0%' in first_thread
    assert 'Nice 0' in first_thread
    assert '等待 futex_wait_queue_me' in first_thread
    assert '启动 ' in first_thread
    assert '起始 python311.dll+0x4A2C' in first_thread

    # 线程行悬停时整行高亮，便于在长线程列表中横向对齐各列字段。
    browser.hover('#performance-process-tree .process-thread')
    browser.wait.until(lambda _: driver.execute_script("""
        const row = document.querySelector('#performance-process-tree .process-thread');
        const background = getComputedStyle(row).backgroundColor;
        return background !== 'rgba(0, 0, 0, 0)' && background !== 'transparent';
    """))

    # 文件、连接与内存详情只在用户点击后按需请求，并限制展示条目数。
    browser.click('#performance-process-tree .process-detail-button')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.querySelector('.process-detail-summary') !== null"))
    detail_text = driver.execute_script(
        "return document.querySelector('.process-detail').textContent")
    assert '打开文件 2' in detail_text
    assert '网络连接 1' in detail_text
    assert '内存映射 1' in detail_text
    assert 'C:/OlivOS/logfile/a.log' in detail_text
    assert '127.0.0.1:8080' in detail_text
    assert 'ntdll.dll' in detail_text
    assert '独占' in detail_text

    # 收起进程节点并展开详情分组后刷新，展开状态必须保留。
    driver.execute_async_script("""
        const done = arguments[0];
        const branch = document.querySelector('[data-process-branch]');
        branch.dataset.refreshMarker = 'old';
        branch.open = false;
        document.querySelector('[data-process-detail-group="files"]').open = true;
        setTimeout(done, 0);
    """)
    browser.click('#performance-processes-refresh')
    browser.wait.until(lambda _: driver.execute_script(
        "return !document.querySelector('[data-process-branch]').dataset.refreshMarker"))
    assert driver.execute_script("""
        return {
          branchOpen: document.querySelector('[data-process-branch]').open,
          filesOpen: document.querySelector('[data-process-detail-group="files"]').open,
          connectionsOpen: document.querySelector('[data-process-detail-group="connections"]').open,
        };
    """) == {'branchOpen': False, 'filesOpen': True, 'connectionsOpen': False}
    browser.click('[data-performance-category="cpu"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return !document.getElementById('performance-view-cpu').hidden"))

    # 换出与 Swap 使用率使用不同颜色，且折线与图例颜色保持一致。
    swap_colors = driver.execute_script("""
        const chart = document.querySelector('#performance-memory-chart');
        return [
          getComputedStyle(chart.querySelector('.chart-series-swap')).stroke,
          getComputedStyle(chart.querySelector('.chart-series-swap-out')).stroke,
          getComputedStyle(document.querySelector('#performance-view-memory .legend-swap')).color,
          getComputedStyle(document.querySelector('#performance-view-memory .legend-swap-out')).color,
        ];
    """)
    assert swap_colors[0] != swap_colors[1]
    assert swap_colors[2] != swap_colors[3]
    assert swap_colors[0] == swap_colors[2] and swap_colors[1] == swap_colors[3]

    # 切换左侧分类后，右侧只展示对应详情，悬停提示使用该分类的图表。
    tooltip_cases = {
        'cpu': [
            ('#performance-cpu-chart', ['CPU 使用率', '43.0%', '负载', '43.00']),
            ('#performance-load-chart', ['OlivOS 负载', '0.43 核心']),
        ],
        'memory': [
            ('#performance-memory-chart',
             ['内存使用率', '43.0%', 'Swap 使用率', '43.0%', '换入', '43 B/s', '换出', '43 B/s']),
            ('#performance-process-memory-chart', ['OlivOS 进程内存', '43 B']),
        ],
        'disk': [
            ('#performance-disk-usage-chart', ['磁盘占用率', '43.0%']),
            ('#performance-disk-io-chart', ['读取', '43 B/s', '写入', '43 B/s']),
        ],
        'network': [
            ('#performance-network-chart', ['网络下行', '43 B/s', '网络上行', '43 B/s']),
        ],
        'traffic': [
            ('#performance-traffic-chart', ['12 条', '15 条']),
            ('#performance-failure-chart', ['失败事件', '0 条']),
        ],
        'processes': [
            ('#performance-process-count-chart', ['进程数', '线程数']),
        ],
    }
    # 进程趋势图按“标签 → 数值”逐行精确比对，避免 '4'/'20' 命中 '14'/'120' 等错误计数。
    exact_tooltip_rows = {
        '#performance-process-count-chart': [('进程数', '4'), ('线程数', '20')],
    }
    for category, cases in tooltip_cases.items():
        browser.click(f'[data-performance-category="{category}"]')
        browser.wait.until(lambda _: driver.execute_script(
            "return !document.querySelector('[data-performance-view=\"' + arguments[0] + '\"]').hidden",
            category))
        assert driver.execute_script(
            "return [...document.querySelectorAll('[data-performance-view]')]"
            ".filter((view) => !view.hidden).map((view) => view.dataset.performanceView)",
        ) == [category]
        assert driver.execute_script(
            "return document.querySelector('[data-performance-category=\"' + arguments[0] + '\"]')"
            ".getAttribute('aria-selected')", category) == 'true'
        for selector, fragments in cases:
            tooltip = hover_chart(driver, selector, 0.999)
            assert tooltip['hidden'] is False, (category, selector)
            for fragment in fragments:
                assert fragment in tooltip['text'], (category, selector, fragment, tooltip['text'])
            expected_rows = exact_tooltip_rows.get(selector)
            if expected_rows is not None:
                rows = [(row['label'], row['value']) for row in tooltip['rows']]
                assert rows == expected_rows, (category, selector, rows)
    browser.click('[data-performance-category="cpu"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return !document.getElementById('performance-view-cpu').hidden"))
    # 采样不足时不能再留下左侧空白区；最左端也应命中真实采样点。
    left_tooltip = hover_chart(driver, '#performance-cpu-chart', 0.0)['text']
    assert '暂无历史采样' not in left_tooltip
    assert 'CPU 使用率' in left_tooltip

    # 刷新快照时只更新现有节点；线程缺失显示破折号，句柄缺失时不展示，文件描述符按可用性展示。
    updated = statistics_snapshot(cpu_percent=55.0, process_threads=None,
                                  process_handles=None, process_num_fds=42)
    browser.host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', snapshot=lambda: updated)
    driver.execute_async_script("""
        const done = arguments[0];
        refreshStatus().then(() => done(true), (error) => done(String(error)));
    """)
    assert '55.0%' in browser.find('#performance-cpu-readout').text
    browser.click('[data-performance-category="memory"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return !document.getElementById('performance-view-memory').hidden"))
    assert '— 线程' in browser.find('#performance-process-memory-readout').text
    assert '句柄' not in browser.find('#performance-process-memory-readout').text
    assert '42 文件描述符' in browser.find('#performance-process-memory-readout').text
    assert driver.execute_script(
        "return document.getElementById('performance-fact-handles').hidden")
    assert driver.execute_script(
        "return document.querySelectorAll('#performance-content .performance-panel').length") == 16

    # 所有事实网格需按当前列数补齐占位项，占位项必须实际渲染且与普通事实单元格同色。
    categories = ('overview', 'cpu', 'memory', 'disk', 'network', 'traffic')
    expected_counts = {
        'overview': 6, 'cpu': 8, 'memory': 13, 'disk': 10, 'network': 8, 'traffic': 8,
    }

    def select_fact_category(category):
        browser.click(f'[data-performance-category="{category}"]')
        browser.wait.until(lambda _: driver.execute_script(
            "return !document.querySelector('[data-performance-view=\"' + arguments[0] + '\"]').hidden",
            category))
        # 等待视口变化触发的占位同步帧执行完成。
        driver.execute_async_script(
            'requestAnimationFrame(() => requestAnimationFrame(() => arguments[0]()));')

    def measure_fact_grid(category):
        return driver.execute_script("""
            const category = arguments[0];
            const grid = document.querySelector(
              `#performance-view-${category} .performance-fact-grid`);
            const template = getComputedStyle(grid).gridTemplateColumns;
            const repeated = template.match(/^repeat\\((\\d+),/);
            const visible = (node) => !node.hidden && getComputedStyle(node).display !== 'none';
            const facts = [...grid.children].filter(
              (node) => node.classList.contains('performance-fact') && visible(node));
            const fillers = facts.filter(
              (node) => node.classList.contains('performance-fact-empty'));
            return {
              count: facts.length - fillers.length,
              rendered: facts.length,
              columns: repeated ? Number(repeated[1]) : template.split(' ').filter(Boolean).length,
              factBackground: getComputedStyle(facts[0]).backgroundColor,
              fillerBackground: fillers.length
                ? getComputedStyle(fillers[0]).backgroundColor
                : null,
              fillersLaidOut: fillers.every((node) => {
                const rect = node.getBoundingClientRect();
                return rect.width > 0 && rect.height > 0;
              }),
            };
        """, category)

    def assert_fact_layout(expected_columns):
        for category in categories:
            select_fact_category(category)
            item = measure_fact_grid(category)
            assert item['count'] == expected_counts[category], category
            assert item['columns'] == expected_columns, category
            assert item['rendered'] % item['columns'] == 0, category
            assert item['fillerBackground'] in (None, item['factBackground']), category
            assert item['fillersLaidOut'], category

    set_viewport(browser, 1280, 800)
    assert_fact_layout(3)
    set_viewport(browser, 900, 800)
    assert_fact_layout(2)

    # 桌面端左右两栏各自滚动，内容不足时不应占出滚动条。
    set_viewport(browser, 1280, 420)
    scroll_layout = driver.execute_script("""
        const categories = document.querySelector('.performance-categories');
        const detail = document.querySelector('.performance-detail');
        const main = document.getElementById('page-scroll');
        categories.scrollTop = categories.scrollHeight;
        detail.scrollTop = 0;
        return {
          categoriesOverflow: getComputedStyle(categories).overflowY,
          detailOverflow: getComputedStyle(detail).overflowY,
          categoriesScrollTop: categories.scrollTop,
          detailScrollTop: detail.scrollTop,
          sameHeight: Math.abs(categories.offsetHeight - detail.offsetHeight) <= 1,
          mainFits: main.scrollHeight <= main.clientHeight + 1,
          bottomGap: Math.round(innerHeight -
            document.getElementById('performance-content').getBoundingClientRect().bottom),
          mainPaddingBottom: Math.round(parseFloat(getComputedStyle(main).paddingBottom)),
        };
    """)
    assert scroll_layout['categoriesOverflow'] == 'auto'
    assert scroll_layout['detailOverflow'] == 'auto'
    assert scroll_layout['categoriesScrollTop'] > 0
    assert scroll_layout['detailScrollTop'] == 0
    assert scroll_layout['sameHeight']
    assert scroll_layout['mainFits'], scroll_layout
    assert scroll_layout['bottomGap'] >= scroll_layout['mainPaddingBottom']
    detail_scroll = driver.execute_script("""
        const categories = document.querySelector('.performance-categories');
        const detail = document.querySelector('.performance-detail');
        categories.scrollTop = 0;
        detail.scrollTop = detail.scrollHeight;
        return {categories: categories.scrollTop, detail: detail.scrollTop};
    """)
    assert detail_scroll['categories'] == 0
    assert detail_scroll['detail'] > 0

    set_viewport(browser, 1400, 1280)
    assert driver.execute_script("""
        const categories = document.querySelector('.performance-categories');
        const detail = document.querySelector('.performance-detail');
        return categories.scrollHeight <= categories.clientHeight &&
          detail.scrollHeight <= detail.clientHeight;
    """)

    # 移动端分类导航改用抽屉，右侧详情单列显示且所有分类都不撑出视口。
    set_viewport(browser, 390, 844, mobile_device=True)
    browser.open_sidebar()
    browser.click('[data-page="performance"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('shell').dataset.sidebarOpen === 'false'"))

    set_viewport(browser, 320, 640, mobile_device=True)
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.scrollWidth <= innerWidth"))
    assert driver.execute_script("""
        const drawer = document.querySelector('.performance-nav-drawer');
        const toggle = document.getElementById('performance-nav-toggle');
        return getComputedStyle(drawer).position === 'fixed' &&
          getComputedStyle(drawer).visibility === 'hidden' &&
          getComputedStyle(document.querySelector('.performance-categories')).flexDirection === 'column' &&
          toggle.getAttribute('aria-expanded') === 'false';
    """)
    for category in ('overview', 'cpu', 'memory', 'disk', 'network', 'traffic'):
        browser.click('#performance-nav-toggle')
        browser.wait.until(lambda _: driver.execute_script(
            "return document.body.classList.contains('performance-nav-open') && "
            "document.getElementById('performance-nav-toggle').getAttribute('aria-expanded') === 'true'"))
        browser.click(f'[data-performance-category="{category}"]')
        browser.wait.until(lambda _: driver.execute_script(
            "return !document.body.classList.contains('performance-nav-open') && "
            "!document.querySelector('[data-performance-view=\"' + arguments[0] + '\"]').hidden",
            category))
        assert driver.execute_script("""
            const view = [...document.querySelectorAll('[data-performance-view]')]
              .find((node) => !node.hidden);
            return [...view.querySelectorAll('.performance-panel')].every((panel) => (
              panel.getBoundingClientRect().right <= document.documentElement.clientWidth + 1
            )) && document.documentElement.scrollWidth <= innerWidth;
        """)

    # 数据刷新只更新抽屉内容，不能把用户正在浏览的滚动位置拉回当前分类。
    set_viewport(browser, 320, 360, mobile_device=True)
    browser.click('#performance-nav-toggle')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.body.classList.contains('performance-nav-open')"))
    browser.host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', snapshot=lambda: statistics_snapshot(cpu_percent=33.0),
        process_tree_snapshot=process_tree_snapshot,
        process_detail_snapshot=process_detail_snapshot)
    scroll_before_refresh = driver.execute_script("""
        const bar = document.querySelector('.performance-categories');
        bar.scrollTop = bar.scrollHeight;
        return bar.scrollTop;
    """)
    driver.execute_async_script("""
        const done = arguments[arguments.length - 1];
        refreshStatus().then(() => done(true), (error) => done(String(error)));
    """)
    scroll_after_refresh = driver.execute_script("""
        const bar = document.querySelector('.performance-categories');
        return {
          after: bar.scrollTop,
          open: state.performanceNavOpen,
        };
    """)
    assert scroll_before_refresh > 0
    assert scroll_after_refresh['after'] == scroll_before_refresh
    assert scroll_after_refresh['open']
    browser.click('#performance-nav-close')
    browser.wait.until(lambda _: driver.execute_script(
        "return !document.body.classList.contains('performance-nav-open')"))
    set_viewport(browser, 320, 640, mobile_device=True)

    # 进程页在移动端使用卡片、字段网格与分行线程，选择后抽屉应关闭并更新当前分类。
    browser.host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', snapshot=lambda: updated,
        process_tree_snapshot=process_tree_snapshot,
        process_detail_snapshot=process_detail_snapshot)
    browser.click('#performance-nav-toggle')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.body.classList.contains('performance-nav-open')"))
    driver.execute_script(
        "document.querySelector('[data-performance-category=\"processes\"]').click()")
    browser.wait.until(lambda _: driver.execute_script("""
        return !document.body.classList.contains('performance-nav-open') &&
          !document.getElementById('performance-view-processes').hidden &&
          document.querySelectorAll('#performance-process-tree .process-row').length === 2;
    """))
    browser.wait.until(lambda _: driver.execute_script("""
        return document.getElementById('performance-nav-current').textContent.trim() == '进程';
    """))
    process_layout = driver.execute_script("""
        const row = document.querySelector('#performance-process-tree .process-row');
        const name = row.querySelector('.process-name');
        const pid = row.querySelector('.process-pid');
        const meta = row.querySelector('.process-meta');
        const thread = document.querySelector('#performance-process-tree .process-thread');
        const threadId = thread.querySelector('.process-thread-id');
        const threadMeta = thread.querySelector('.process-thread-cpu');
        const facts = row.closest('.process-branch').querySelector('.process-facts');
        const refresh = document.getElementById('performance-processes-refresh');
        const heading = document.querySelector('.performance-view-heading-processes');
        const headingValue = document.querySelector('.performance-view-value-processes');
        const drawer = document.querySelector('.performance-nav-drawer');
        return {
          rowDisplay: getComputedStyle(row).display,
          rowColumns: getComputedStyle(row).gridTemplateColumns.split(' ').filter(Boolean).length,
          pidBelowName: pid.getBoundingClientRect().top >= name.getBoundingClientRect().bottom,
          metaBelowName: meta.getBoundingClientRect().top >= name.getBoundingClientRect().bottom,
          threadDisplay: getComputedStyle(thread).display,
          threadMetaBelow: threadMeta.getBoundingClientRect().top >=
            threadId.getBoundingClientRect().bottom,
          factsDisplay: getComputedStyle(facts).display,
          factsColumns: getComputedStyle(facts).gridTemplateColumns.split(' ').filter(Boolean).length,
          refreshHeight: refresh.getBoundingClientRect().height,
          headingDisplay: getComputedStyle(heading).display,
          headingAlign: getComputedStyle(headingValue).textAlign,
          drawerPosition: getComputedStyle(drawer).position,
          fits: document.documentElement.scrollWidth <= innerWidth,
        };
    """)
    assert process_layout['rowDisplay'] == 'grid'
    assert process_layout['rowColumns'] == 3
    assert process_layout['pidBelowName']
    assert process_layout['metaBelowName']
    assert process_layout['threadDisplay'] == 'grid'
    assert process_layout['threadMetaBelow']
    assert process_layout['factsDisplay'] == 'grid'
    assert process_layout['factsColumns'] >= 2
    assert process_layout['refreshHeight'] >= 40
    assert process_layout['headingDisplay'] == 'grid'
    assert process_layout['headingAlign'] == 'left'
    assert process_layout['drawerPosition'] == 'fixed'
    assert process_layout['fits']


@pytest.mark.browser
def test_performance_process_tree_refresh_preserves_nodes(browser):
    # 轮询刷新只同步文本与属性，保留进程/线程节点，避免打断悬停、选中和展开。
    driver = browser.driver
    browser.host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', snapshot=statistics_snapshot,
        process_tree_snapshot=process_tree_snapshot,
        process_detail_snapshot=process_detail_snapshot)
    browser.open_sidebar()
    browser.click('[data-page="performance"]')
    browser.click('[data-performance-category="processes"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.querySelectorAll('#performance-process-tree .process-thread').length === 3"))
    original = driver.execute_script("""
        window.__processNode = document.querySelector('#performance-process-tree .process-node');
        window.__threadNode = document.querySelector('#performance-process-tree .process-thread');
        return window.__threadNode.textContent;
    """)
    assert 'CPU 50.0%' in original

    updated = process_tree_snapshot()
    updated['roots'][0]['threads'][0]['cpu_percent'] = 66.6
    browser.host.runtime['statistics'].process_tree_snapshot = lambda: updated
    driver.execute_async_script("""
        const done = arguments[0];
        refreshPerformanceProcesses().then(() => done(true), () => done(false));
    """)
    state = driver.execute_script("""
        const thread = document.querySelector('#performance-process-tree .process-thread');
        return {
          sameThread: thread === window.__threadNode,
          sameProcess: document.querySelector('#performance-process-tree .process-node') === window.__processNode,
          text: thread.textContent,
        };
    """)
    assert state['sameThread'] and state['sameProcess']
    assert 'CPU 66.6%' in state['text']


@pytest.mark.browser
def test_performance_process_tree_refresh_preserves_nodes_when_structure_changes(browser):
    # 新增线程、子进程或根进程时，只插入新增节点，不能把未变化节点从 DOM 中摘下来。
    driver = browser.driver
    snapshot = process_tree_snapshot()
    browser.host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', snapshot=statistics_snapshot,
        process_tree_snapshot=lambda: snapshot,
        process_detail_snapshot=process_detail_snapshot)
    browser.open_sidebar()
    browser.click('[data-page=performance]')
    browser.click('[data-performance-category=processes]')
    browser.wait.until(lambda _: driver.execute_script(
        r'''return document.querySelectorAll('#performance-process-tree .process-thread').length === 3'''))
    driver.execute_script('''
        const nodes = document.querySelectorAll('#performance-process-tree .process-node');
        window.__rootNode = nodes[0];
        window.__childNode = nodes[1];
        window.__threadNode = document.querySelector('#performance-process-tree .process-thread');
    ''')

    updated = process_tree_snapshot()
    root = updated['roots'][0]
    root['threads'].append({
        'id': 1004, 'user': 0.0, 'system': 0.0, 'cpu_percent': 5.0,
        'name': 'extra', 'state': 'S', 'start_time': PROCESS_ROOT_CREATED_AT + 5,
    })
    root['thread_count'] = 3
    updated['roots'].append({
        'pid': 2000, 'ppid': 1, 'name': 'helper.exe', 'status': 'running',
        'username': 'tester', 'create_time': PROCESS_ROOT_CREATED_AT - 5,
        'memory_rss': 32 * 1024 ** 2, 'memory_vms': 64 * 1024 ** 2,
        'thread_count': 0, 'threads': [], 'threads_truncated': False, 'children': [],
    })
    updated['process_count'] = 3
    updated['thread_count'] = 4
    browser.host.runtime['statistics'].process_tree_snapshot = lambda: updated
    driver.execute_async_script('''
        const done = arguments[0];
        refreshPerformanceProcesses().then(() => done(true), () => done(false));
    ''')
    state = driver.execute_script('''
        const roots = [...document.querySelectorAll(
          '#performance-process-tree .process-tree-list > .process-node')];
        return {
          sameRoot: roots[0] === window.__rootNode,
          sameChild: roots[0].querySelector('.process-node') === window.__childNode,
          sameThread: document.querySelector('#performance-process-tree .process-thread') ===
            window.__threadNode,
          rootCount: roots.length,
          childCount: roots[0].querySelectorAll('.process-children > .process-node').length,
          threadCount: document.querySelectorAll('#performance-process-tree .process-thread').length,
        };
    ''')
    assert state == {
        'sameRoot': True,
        'sameChild': True,
        'sameThread': True,
        'rootCount': 2,
        'childCount': 1,
        'threadCount': 4,
    }


@pytest.mark.browser
def test_performance_process_tree_refresh_preserves_live_toggle_state(browser):
    # 刷新先于排队的 toggle 处理器执行时，必须保留 details 的实时 open 状态，不能被旧快照覆盖。
    driver = browser.driver
    browser.host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', snapshot=statistics_snapshot,
        process_tree_snapshot=process_tree_snapshot,
        process_detail_snapshot=process_detail_snapshot)
    browser.open_sidebar()
    browser.click('[data-page=performance]')
    browser.click('[data-performance-category=processes]')
    browser.wait.until(lambda _: driver.execute_script(
        r'''return document.querySelectorAll('#performance-process-tree .process-thread').length === 3'''))

    state = driver.execute_script('''
        const branch = document.querySelector('#performance-process-tree .process-branch');
        const key = branch.dataset.processBranch;
        branch.open = false;
        state.performanceProcessOpen[key] = true;
        renderProcessTree(state.performanceProcesses);
        const current = document.querySelector('#performance-process-tree .process-branch');
        return {same: current === branch, open: current.open};
    ''')
    assert state == {'same': True, 'open': False}


@pytest.mark.browser
def test_performance_process_detail_groups_reconcile_by_key(browser):
    # 内存信息出现或消失时，详情分组必须按 data 键复用，避免事件处理器写入其他分组的状态键。
    driver = browser.driver
    browser.host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', snapshot=statistics_snapshot,
        process_tree_snapshot=process_tree_snapshot,
        process_detail_snapshot=process_detail_snapshot)
    browser.open_sidebar()
    browser.click('[data-page=performance]')
    browser.click('[data-performance-category=processes]')
    browser.wait.until(lambda _: driver.execute_script(
        r'''return document.querySelectorAll('#performance-process-tree .process-thread').length === 3'''))
    driver.execute_script("""
        const button = document.querySelector('#performance-process-tree .process-detail-button');
        button.scrollIntoView({block: 'center'});
        button.click();
    """)
    browser.wait.until(lambda _: driver.execute_script(
        """return document.querySelector('.process-detail [data-process-detail-group="files"]') !== null"""))
    driver.execute_script('''
        const detail = document.querySelector('.process-detail');
        const groups = {};
        for (const name of ['files', 'connections', 'maps']) {
          groups[name] = detail.querySelector(`[data-process-detail-group="${name}"]`);
        }
        groups.files.open = true;
        window.__detailGroups = {key: detail.dataset.processDetail, groups};
    ''')
    browser.wait.until(lambda _: driver.execute_script('''
        const key = window.__detailGroups.key;
        return state.performanceProcessDetailGroups[key]?.files === true;
    '''))
    result = driver.execute_script('''
        const {key, groups} = window.__detailGroups;
        const entry = state.performanceProcessDetails[key];
        const memory = entry.data.memory_full;
        const snapshot = () => {
          const detail = document.querySelector(
            `.process-detail[data-process-detail="${CSS.escape(key)}"]`);
          const group = (name) => detail.querySelector(
            `[data-process-detail-group="${name}"]`);
          return {
            files: group('files') === groups.files,
            connections: group('connections') === groups.connections,
            maps: group('maps') === groups.maps,
            filesOpen: group('files').open,
          };
        };
        entry.data.memory_full = {};
        renderProcessTree(state.performanceProcesses);
        const withoutMemory = snapshot();
        entry.data.memory_full = memory;
        renderProcessTree(state.performanceProcesses);
        return {
          withoutMemory,
          withMemory: snapshot(),
          groupState: state.performanceProcessDetailGroups[key],
        };
    ''')
    expected = {'files': True, 'connections': True, 'maps': True, 'filesOpen': True}
    assert result['withoutMemory'] == expected
    assert result['withMemory'] == expected
    assert result['groupState']['files'] is True


@pytest.mark.browser
def test_performance_process_tree_refresh_replaces_process_when_identity_changes(browser):
    # 同 PID、同结构但启动时间变化表示旧进程退出且新进程复用身份，必须换节点以重新绑定处理器。
    driver = browser.driver
    snapshot = process_tree_snapshot()
    browser.host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', snapshot=statistics_snapshot,
        process_tree_snapshot=lambda: snapshot,
        process_detail_snapshot=process_detail_snapshot)
    browser.open_sidebar()
    browser.click('[data-page=performance]')
    browser.click('[data-performance-category=processes]')
    browser.wait.until(lambda _: driver.execute_script(
        r'''return document.querySelectorAll('#performance-process-tree .process-thread').length === 3'''))
    driver.execute_script('''
        const root = document.querySelector(
          '#performance-process-tree .process-tree-list > .process-node');
        window.__replacedRoot = root;
        window.__replacedKey = root.dataset.processKey;
    ''')

    updated = process_tree_snapshot()
    updated['roots'][0]['create_time'] = PROCESS_ROOT_CREATED_AT + 10
    browser.host.runtime['statistics'].process_tree_snapshot = lambda: updated
    driver.execute_async_script('''
        const done = arguments[0];
        refreshPerformanceProcesses().then(() => done(true), () => done(false));
    ''')
    state = driver.execute_script('''
        const root = document.querySelector(
          '#performance-process-tree .process-tree-list > .process-node');
        return {
          sameRoot: root === window.__replacedRoot,
          changedKey: root.dataset.processKey !== window.__replacedKey,
          branchKey: root.querySelector('.process-branch').dataset.processBranch,
          nodeKey: root.dataset.processKey,
        };
    ''')
    assert state['sameRoot'] is False
    assert state['changedKey'] is True
    assert state['branchKey'] == state['nodeKey']


@pytest.mark.browser
def test_performance_charts_use_percentage_and_independent_series_scales(browser):
    # 图表缩放是独立行为：百分比图固定 100%，非百分比序列各自缩放，并按线性/对数标尺绘制。
    driver = browser.driver
    browser.host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', snapshot=statistics_snapshot,
        process_tree_snapshot=process_tree_snapshot,
        process_detail_snapshot=process_detail_snapshot)
    browser.open_sidebar()
    browser.click('[data-page="performance"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return state.page === 'performance' && !document.getElementById('performance-content').hidden"))

    # 默认 1 分钟窗口下，前端点数必须与后端窗口数组长度一致，并保持固定容量。
    expected = {
        '#performance-cpu-chart': (60, 2),
        '#performance-memory-chart': (60, 4),
        '#performance-disk-usage-chart': (60, 1),
        '#performance-disk-io-chart': (60, 2),
        '#performance-network-chart': (60, 2),
        '#performance-load-chart': (60, 1),
        '#performance-process-memory-chart': (60, 1),
        '#performance-traffic-chart': (12, 2),
        '#performance-failure-chart': (12, 1),
    }
    for selector, (capacity, series_count) in expected.items():
        actual = chart_contract(driver, selector)
        assert actual['capacity'] == capacity, selector
        assert actual['seriesCount'] == series_count, selector
        assert actual['pointCounts'] == [capacity] * series_count, selector

    # CPU、磁盘占用、流量与失败事件保持线性；内存、磁盘 IO、网络使用对数标尺。
    assert driver.execute_script("""
        return ['#performance-cpu-chart', '#performance-memory-chart',
          '#performance-disk-usage-chart', '#performance-disk-io-chart',
          '#performance-network-chart', '#performance-load-chart',
          '#performance-process-memory-chart', '#performance-traffic-chart',
          '#performance-failure-chart'].map(
          (selector) => document.querySelector(selector).querySelector('svg').dataset.scale);
    """) == ['linear', 'log', 'linear', 'log', 'log', 'linear', 'linear', 'linear', 'linear']

    # 百分比折线固定使用 100% 标度，实际坐标必须反映真实百分比而不是贴顶或压底。
    percentage_points = driver.execute_script(r'''
        return [
          ['#performance-cpu-chart', '.chart-series-cpu'],
          ['#performance-memory-chart', '.chart-series-memory'],
          ['#performance-memory-chart', '.chart-series-swap'],
          ['#performance-disk-usage-chart', '.chart-series-disk'],
        ].map(([chart, series]) => {
          const svg = document.querySelector(chart).querySelector('svg');
          const line = svg.querySelector(series);
          const points = line.getAttribute('points').trim().split(/\s+/);
          return {
            series: chart + ' ' + series,
            chartMaximum: Number(svg.dataset.maximum),
            seriesMaximum: Number(line.dataset.maximum),
            scale: line.dataset.scale,
            lastY: Number(points[points.length - 1].split(',')[1]),
          };
        });
    ''')
    assert all(item['chartMaximum'] == 100 for item in percentage_points)
    assert all(item['seriesMaximum'] == 100 for item in percentage_points)
    assert [item['scale'] for item in percentage_points] == ['linear', 'log', 'log', 'linear']
    by_series = {item['series']: item for item in percentage_points}
    cpu_percent = by_series['#performance-cpu-chart .chart-series-cpu']
    memory_percent = by_series['#performance-memory-chart .chart-series-memory']
    swap_percent = by_series['#performance-memory-chart .chart-series-swap']
    disk_percent = by_series['#performance-disk-usage-chart .chart-series-disk']
    assert abs(cpu_percent['lastY'] - 22.52) < 0.3
    assert abs(memory_percent['lastY'] - 8.48) < 0.4
    assert abs(swap_percent['lastY'] - 8.48) < 0.1
    assert abs(disk_percent['lastY'] - 22.52) < 0.1

    # 非百分比序列使用自身最大值：满值点应贴近图表顶部，而不是被整图 100% 标度压到底部。
    independent = driver.execute_script(r'''
        return [
          ['#performance-cpu-chart', '.chart-series-machine-load'],
          ['#performance-memory-chart', '.chart-series-swap-in'],
        ].map(([chart, series]) => {
          const line = document.querySelector(chart).querySelector(series);
          const points = line.getAttribute('points').trim().split(/\s+/);
          return {
            maximum: Number(line.dataset.maximum),
            lastY: Number(points[points.length - 1].split(',')[1]),
          };
        });
    ''')
    assert [item['maximum'] for item in independent] == [43, 43]
    assert all(abs(item['lastY'] - 2.0) < 0.1 for item in independent)

    # 刻线使用固定 0-100 参考量程：线性图等距，对数图非等距且不随数据最大值变化。
    grid_contracts = driver.execute_script("""
        return ['#performance-cpu-chart', '#performance-memory-chart',
          '#performance-disk-io-chart', '#performance-network-chart'].map((selector) => {
          const svg = document.querySelector(selector).querySelector('svg');
          const gridlines = [...svg.querySelectorAll('.chart-grid')];
          const ys = gridlines.map((line) => Number(line.getAttribute('y1')));
          const values = gridlines.map((line) => Number(line.dataset.gridValue));
          const gaps = ys.slice(1).map((value, index) => Math.abs(value - ys[index]));
          return {scale: svg.dataset.scale, maximum: Number(svg.dataset.maximum),
            count: ys.length, values, gaps};
        });
    """)
    assert grid_contracts[0]['scale'] == 'linear'
    assert grid_contracts[0]['count'] == 5
    assert grid_contracts[0]['values'] == [0, 25, 50, 75, 100]
    assert max(grid_contracts[0]['gaps']) - min(grid_contracts[0]['gaps']) < 0.01
    assert len({contract['maximum'] for contract in grid_contracts[1:]}) > 1
    reference_gaps = grid_contracts[1]['gaps']
    for contract in grid_contracts[1:]:
        assert contract['scale'] == 'log'
        assert contract['count'] == 5
        assert contract['values'] == [0, 25, 50, 75, 100]
        assert max(contract['gaps']) - min(contract['gaps']) > 1
        assert all(abs(left - right) < 0.01 for left, right in zip(reference_gaps, contract['gaps']))


@pytest.mark.browser
def test_performance_chart_series_fill_plot_width_in_every_window(browser):
    # 每个时间窗都应让现有采样铺满绘图区，并让首尾采样点贴住折线图左右边缘。
    driver = browser.driver
    browser.host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', snapshot=statistics_snapshot,
        process_tree_snapshot=process_tree_snapshot,
        process_detail_snapshot=process_detail_snapshot)
    browser.open_sidebar()
    browser.click('[data-page="performance"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return state.page === 'performance' && !document.getElementById('performance-content').hidden"))

    selectors = [
        '#performance-cpu-chart', '#performance-memory-chart',
        '#performance-disk-usage-chart', '#performance-disk-io-chart',
        '#performance-network-chart', '#performance-load-chart',
        '#performance-process-memory-chart', '#performance-traffic-chart',
        '#performance-failure-chart',
    ]
    for window_key in ('1m', '5m', '15m', '1h', '6h', '24h'):
        browser.click(f'[data-performance-window="{window_key}"]')
        browser.wait.until(lambda _, key=window_key: driver.execute_script(
            'return state.performanceWindow === arguments[0]', key))
        contracts = driver.execute_script("""
            return arguments[0].map((selector) => {
              const svg = document.querySelector(selector).querySelector('svg');
              return {
                selector,
                capacity: Number(svg.dataset.capacity),
                samples: Number(svg.dataset.samples),
                series: [...svg.querySelectorAll('.chart-series')].map((line) => {
                  const xs = line.getAttribute('points').trim().split(/\\s+/)
                    .map((point) => Number(point.split(',')[0]));
                  return {count: xs.length, firstX: xs[0], lastX: xs[xs.length - 1]};
                }),
              };
            });
        """, selectors)
        for chart in contracts:
            assert chart['capacity'] >= 2, (window_key, chart['selector'])
            for item in chart['series']:
                assert chart['samples'] == chart['capacity'], (window_key, chart['selector'])
                assert item['count'] == chart['samples'], (window_key, chart['selector'])
                assert item['firstX'] == 0, (window_key, chart['selector'])
                assert item['lastX'] == 100, (window_key, chart['selector'])


@pytest.mark.browser
def test_performance_chart_points_follow_backend_window_shift(browser):
    # 前端点数必须等于后端窗口数组长度；窗口推进时，旧点应整体左移而不是被重新拉伸。
    driver = browser.driver
    snapshot = statistics_snapshot()
    window = snapshot['performance']['windows']['1m']
    capacity = window['capacity']
    window['cpu_percent'] = [0] * (capacity - 1) + [99.0]
    browser.host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', snapshot=lambda: snapshot,
        process_tree_snapshot=process_tree_snapshot,
        process_detail_snapshot=process_detail_snapshot)
    browser.open_sidebar()
    browser.click('[data-page=performance]')
    browser.wait.until(lambda _: driver.execute_script(
        r'''return state.page === 'performance' && !document.getElementById('performance-content').hidden'''))

    def cpu_points():
        text = driver.execute_script(r'''
            return document.querySelector('#performance-cpu-chart .chart-series-cpu').getAttribute('points');
        ''')
        return [tuple(map(float, point.split(','))) for point in text.split()]

    before = cpu_points()
    assert len(before) == len(window['cpu_percent']) == capacity
    top_before = min(range(len(before)), key=lambda index: before[index][1])
    assert top_before == capacity - 1

    window['cpu_percent'] = [0] * (capacity - 2) + [99.0, 0]
    driver.execute_script(
        'state.statistics = arguments[0]; renderPerformanceStatistics(arguments[0]);', snapshot)
    after = cpu_points()
    top_after = min(range(len(after)), key=lambda index: after[index][1])
    assert len(after) == len(window['cpu_percent']) == capacity
    assert top_after == top_before - 1
    assert after[top_before][0] > after[top_after][0]


@pytest.mark.browser
def test_performance_one_minute_traffic_mini_uses_window_capacity(browser):
    # 1 分钟流量窗口按 5 秒分桶只有 12 个点，缩略图必须按窗口容量铺满，不能固定留 60 个槽位。
    driver = browser.driver
    snapshot = statistics_snapshot()
    browser.host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', snapshot=lambda: snapshot,
        process_tree_snapshot=process_tree_snapshot,
        process_detail_snapshot=process_detail_snapshot)
    browser.open_sidebar()
    browser.click('[data-page=performance]')
    browser.wait.until(lambda _: driver.execute_script(
        r'''return state.page === 'performance' && !document.getElementById('performance-content').hidden'''))

    traffic_window = snapshot['traffic']['windows']['1m']
    assert traffic_window['capacity'] == 12
    browser.click('#performance-window-switch button:first-child')
    browser.wait.until(lambda _: driver.execute_script(
        r'''return state.performanceWindow === '1m' '''))
    points = driver.execute_script(r'''
        const line = document.querySelector('[data-performance-mini=traffic] .mini-line');
        return line.getAttribute('points').trim().split(/ +/).map(
          (point) => Number(point.split(',')[0]));
    ''')
    assert len(points) == traffic_window['capacity']
    assert points[0] == 2
    assert points[-1] == 98


@pytest.mark.browser
def test_performance_chart_backfills_empty_leading_buckets(browser):
    # 窗口左侧尚未采样的空桶由最早有效值回填，不能补成 0 把折线压到底部。
    driver = browser.driver
    snapshot = statistics_snapshot()
    window = snapshot['performance']['windows']['1m']
    capacity = window['capacity']
    window['cpu_percent'] = [None] * (capacity - 1) + [64.0]
    browser.host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', snapshot=lambda: snapshot,
        process_tree_snapshot=process_tree_snapshot,
        process_detail_snapshot=process_detail_snapshot)
    browser.open_sidebar()
    browser.click('[data-page=performance]')
    browser.wait.until(lambda _: driver.execute_script(
        r'''return state.page === 'performance' && !document.getElementById('performance-content').hidden'''))

    points = driver.execute_script(r'''
        const line = document.querySelector('#performance-cpu-chart .chart-series-cpu');
        return line.getAttribute('points').trim().split(/\s+/).map(
          (point) => Number(point.split(',')[1]));
    ''')
    assert len(points) == capacity
    assert abs(points[0] - points[-1]) < 0.01
    assert abs(points[0] - 38.0) > 1


@pytest.mark.browser
def test_performance_extended_metrics_and_local_time_window_switch(browser):
    # 性能页要展示细化的 CPU、内存、磁盘、网络与消息质量数据，并支持本地切换时间窗。
    driver = browser.driver
    browser.host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', snapshot=statistics_snapshot,
        process_tree_snapshot=process_tree_snapshot,
        process_detail_snapshot=process_detail_snapshot)
    browser.open_sidebar()
    browser.click('[data-page="performance"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return state.page === 'performance' && !document.getElementById('performance-content').hidden"))

    details = driver.execute_script(r'''
        const stat = (name) => document.querySelector(`[data-performance-stat="${name}"]`).textContent;
        const volumes = [...document.querySelectorAll('#performance-disk-volumes .performance-volume-item')];
        return {
          windows: [...document.querySelectorAll('[data-performance-window]')].map((button) => ({
            key: button.dataset.performanceWindow,
            active: button.classList.contains('active'),
            disabled: button.disabled,
          })),
          sampled: document.getElementById('performance-sampled').textContent,
          cpuLoad: stat('cpu-machine-load'),
          cpuPhysical: stat('cpu-physical'),
          cpuFrequency: stat('cpu-frequency'),
          coreCount: document.querySelectorAll('#performance-cpu-cores .performance-core-item').length,
          coreFill: document.querySelector('#performance-cpu-cores .performance-meter-fill').style.width,
          memoryFree: stat('memory-free'),
          memoryCached: stat('memory-cached'),
          memoryBuffers: stat('memory-buffers'),
          memoryShared: stat('memory-shared'),
          swapTotal: stat('memory-swap-total'),
          swapUsed: stat('memory-swap-used'),
          swapFree: stat('memory-swap-free'),
          diskReadIops: stat('disk-read-iops'),
          diskWriteLatency: stat('disk-write-latency'),
          diskReadout: document.getElementById('performance-disk-io-readout').textContent,
          volumeCount: volumes.length,
          volumeText: volumes[0]?.querySelector('.performance-volume-meta')?.textContent || '',
          volumeFill: volumes[0]?.querySelector('.performance-meter-fill')?.style.width,
        };
    ''')
    assert details['windows'] == [
        {'key': '1m', 'active': True, 'disabled': False},
        {'key': '5m', 'active': False, 'disabled': False},
        {'key': '15m', 'active': False, 'disabled': False},
        {'key': '1h', 'active': False, 'disabled': False},
        {'key': '6h', 'active': False, 'disabled': False},
        {'key': '24h', 'active': False, 'disabled': False},
    ]
    assert re.fullmatch(r'更新于 \d{2}:\d{2}:\d{2}', details['sampled'])
    assert details['cpuLoad'] == '1.25 / 1.00 / 0.80'
    assert details['cpuPhysical'] == '4'
    assert details['cpuFrequency'] == '2400 MHz'
    assert details['coreCount'] == 8
    assert details['coreFill'] == '10%'
    assert details['memoryFree'] == '2.0 GiB'
    assert details['memoryCached'] == '3.0 GiB'
    assert details['memoryBuffers'] == '256.0 MiB'
    assert details['memoryShared'] == '128.0 MiB'
    assert details['swapTotal'] == '4.0 GiB'
    assert details['swapUsed'] == '1.0 GiB'
    assert details['swapFree'] == '3.0 GiB'
    assert details['diskReadIops'] == '12.0 次/秒'
    assert details['diskWriteLatency'] == '2.40 ms'
    assert '读取 1.0 KiB/s（12.0 次/秒，1.80 ms）' in details['diskReadout']
    assert details['volumeCount'] == 2
    assert '剩余 192.0 GiB' in details['volumeText']
    assert details['volumeFill'] == '25%'

    quality = driver.execute_script(r'''
        const stat = (name) => document.querySelector(`[data-performance-stat="${name}"]`).textContent;
        const interfaces = [...document.querySelectorAll(
          '#performance-network-interfaces .performance-interface-item')];
        return {
          networkErrors: stat('network-errors'),
          networkDrops: stat('network-drops'),
          networkConnections: stat('network-connections'),
          networkTcpStates: stat('network-tcp-states'),
          interfaceCount: interfaces.length,
          interfaceText: interfaces[0]?.textContent || '',
          trafficEvents: stat('traffic-events'),
          trafficFailed: stat('traffic-failed'),
          trafficFailedRate: stat('traffic-failed-rate'),
          trafficFailedTotal: stat('traffic-failed-total'),
          trafficReadout: document.getElementById('performance-traffic-readout').textContent,
          failureSeries: document.querySelector('#performance-failure-chart .chart-series-failed') !== null,
        };
    ''')
    assert quality['networkErrors'] == '收 0.5 个/秒 / 发 0.3 个/秒'
    assert quality['networkDrops'] == '收 1.0 个/秒 / 发 0.0 个/秒'
    assert quality['networkConnections'] == '7'
    assert quality['networkTcpStates'] == 'ESTABLISHED 4 · TIME_WAIT 3'
    assert quality['interfaceCount'] == 2
    assert 'eth0' in quality['interfaceText']
    assert quality['trafficEvents'] == '6 条/分钟'
    assert quality['trafficFailed'] == '1 条/分钟'
    assert quality['trafficFailedRate'] == '16.7%'
    assert quality['trafficFailedTotal'] == '2'
    assert '失败 1 条/分钟' in quality['trafficReadout']
    assert quality['failureSeries']

    switched = driver.execute_script(r'''
        const cpuY = () => {
          const line = document.querySelector('#performance-cpu-chart .chart-series-cpu');
          const points = line.getAttribute('points').trim().split(/\s+/);
          return Number(points[points.length - 1].split(',')[1]);
        };
        const beforeY = cpuY();
        const originalFetch = window.fetch;
        let requests = 0;
        window.fetch = function (...args) {
          if (String(args[0]).includes('/api/status?windows=1')) requests += 1;
          return originalFetch.apply(this, args);
        };
        document.querySelector('[data-performance-window="5m"]').click();
        const five = {
          active: document.querySelector('[data-performance-window="5m"]').classList.contains('active'),
          sampled: document.getElementById('performance-sampled').textContent,
          cpuY: cpuY(),
          trafficCapacity: Number(document.querySelector('#performance-traffic-chart svg').dataset.capacity),
          failureCapacity: Number(document.querySelector('#performance-failure-chart svg').dataset.capacity),
        };
        document.querySelector('[data-performance-window="15m"]').click();
        const fifteen = {
          active: document.querySelector('[data-performance-window="15m"]').classList.contains('active'),
          sampled: document.getElementById('performance-sampled').textContent,
          cpuY: cpuY(),
        };
        document.querySelector('[data-performance-window="24h"]').click();
        const daily = {
          active: document.querySelector('[data-performance-window="24h"]').classList.contains('active'),
          sampled: document.getElementById('performance-sampled').textContent,
          cpuCapacity: Number(document.querySelector('#performance-cpu-chart svg').dataset.capacity),
          trafficCapacity: Number(
            document.querySelector('#performance-traffic-chart svg').dataset.capacity),
          failureCapacity: Number(
            document.querySelector('#performance-failure-chart svg').dataset.capacity),
        };
        window.fetch = originalFetch;
        return {beforeY, requests, five, fifteen, daily};
    ''')
    assert switched['requests'] == 0
    assert switched['five']['active'] is True
    assert re.fullmatch(r'更新于 \d{2}:\d{2}:\d{2}', switched['five']['sampled'])
    assert switched['five']['cpuY'] < switched['beforeY']
    assert switched['five']['trafficCapacity'] == 60
    assert switched['five']['failureCapacity'] == 60
    assert switched['fifteen']['active'] is True
    assert re.fullmatch(r'更新于 \d{2}:\d{2}:\d{2}', switched['fifteen']['sampled'])
    assert switched['fifteen']['cpuY'] < switched['five']['cpuY']
    assert switched['daily']['active'] is True
    assert re.fullmatch(r'更新于 \d{2}:\d{2}:\d{2}', switched['daily']['sampled'])
    assert switched['daily']['cpuCapacity'] == 144
    assert switched['daily']['trafficCapacity'] == 144
    assert switched['daily']['failureCapacity'] == 144

    browser.click('[data-performance-category="traffic"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return !document.getElementById('performance-view-traffic').hidden"))
    daily_tip = hover_chart(driver, '#performance-traffic-chart', 0.999)
    assert '条 / 10 分钟' in daily_tip['text']
    assert re.search(r'\d{1,2}[/-]\d{1,2}[ T,]*\d{2}:\d{2}:\d{2}', daily_tip['text'])


@pytest.mark.browser
def test_performance_window_falls_back_when_backend_has_no_windows(browser):
    # 旧统计组件只返回默认历史时，窗口按钮应禁用并回退到原容量，页面不能报错。
    snapshot = statistics_snapshot()
    snapshot['performance'].pop('windows', None)
    snapshot['traffic'].pop('windows', None)
    browser.host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', snapshot=lambda: snapshot,
        process_tree_snapshot=process_tree_snapshot,
        process_detail_snapshot=process_detail_snapshot)
    driver = browser.driver
    browser.open_sidebar()
    browser.click('[data-page="performance"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return state.page === 'performance' && !document.getElementById('performance-content').hidden"))

    fallback = driver.execute_script(r'''
        const buttons = [...document.querySelectorAll('[data-performance-window]')];
        const before = {
          disabled: buttons.map((button) => button.disabled),
          sampled: document.getElementById('performance-sampled').textContent,
          cpuCapacity: Number(document.querySelector('#performance-cpu-chart svg').dataset.capacity),
          trafficCapacity: Number(document.querySelector('#performance-traffic-chart svg').dataset.capacity),
        };
        buttons[1].click();
        return {
          before,
          windowKey: state.performanceWindow,
          cpuCapacity: Number(document.querySelector('#performance-cpu-chart svg').dataset.capacity),
          contentVisible: !document.getElementById('performance-content').hidden,
          note: document.getElementById('performance-statistics-note').textContent,
        };
    ''')
    assert fallback['before']['disabled'] == [True, True, True, True, True, True]
    assert re.fullmatch(r'更新于 \d{2}:\d{2}:\d{2}', fallback['before']['sampled'])
    assert fallback['before']['cpuCapacity'] == 120
    assert fallback['before']['trafficCapacity'] == 60
    assert fallback['windowKey'] == '1m'
    assert fallback['cpuCapacity'] == 120
    assert fallback['contentVisible'] is True
    assert fallback['note'] == ''


@pytest.mark.browser
def test_performance_navigation_uses_drawer_only_at_mobile_width(browser):
    # 宽竖屏不属于性能抽屉断点；900x1200 应继续使用 801-1100px 的横向导航。
    driver = browser.driver
    browser.host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', snapshot=statistics_snapshot,
        process_tree_snapshot=process_tree_snapshot,
        process_detail_snapshot=process_detail_snapshot)
    browser.open_sidebar()
    browser.click('[data-page="performance"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return state.page === 'performance' && !document.getElementById('performance-content').hidden"))

    # 800px 及以下显示抽屉按钮，并打开固定抽屉。
    set_viewport(browser, 800, 1200, mobile_device=True)
    browser.wait.until(lambda _: driver.execute_script("""
        return innerWidth === 800 &&
          getComputedStyle(document.getElementById('performance-nav-toggle')).display !== 'none' &&
          getComputedStyle(document.getElementById('performance-nav-drawer')).position === 'fixed';
    """))
    browser.click('#performance-nav-toggle')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.body.classList.contains('performance-nav-open')"))

    # 加宽到 900px 后自动关闭抽屉，并恢复横向导航而不是纵向抽屉。
    set_viewport(browser, 900, 1200)
    browser.wait.until(lambda _: driver.execute_script("""
        return innerWidth === 900 && !state.performanceNavOpen &&
          !document.body.classList.contains('performance-nav-open');
    """))
    layout = driver.execute_script("""
        const toggle = document.getElementById('performance-nav-toggle');
        const drawer = document.getElementById('performance-nav-drawer');
        const categories = document.querySelector('.performance-categories');
        return {
          compact: matchMedia('(max-width: 800px)').matches,
          portrait: matchMedia('(orientation: portrait)').matches,
          toggleDisplay: getComputedStyle(toggle).display,
          drawerPosition: getComputedStyle(drawer).position,
          direction: getComputedStyle(categories).flexDirection,
        };
    """)
    assert layout == {
        'compact': False,
        'portrait': True,
        'toggleDisplay': 'none',
        'drawerPosition': 'sticky',
        'direction': 'row',
    }


@pytest.mark.browser
def test_performance_drawer_traps_focus_and_exposes_modal_state(browser):
    # 抽屉打开时是模态对话框：键盘焦点必须循环在关闭按钮和当前分类之间。
    from selenium.webdriver.common.action_chains import ActionChains
    from selenium.webdriver.common.keys import Keys

    driver = browser.driver
    browser.host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', snapshot=statistics_snapshot,
        process_tree_snapshot=process_tree_snapshot,
        process_detail_snapshot=process_detail_snapshot)
    browser.open_sidebar()
    browser.click('[data-page="performance"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return state.page === 'performance' && !document.getElementById('performance-content').hidden"))
    set_viewport(browser, 320, 844, mobile_device=True)

    browser.click('#performance-nav-toggle')
    browser.wait.until(lambda _: driver.execute_script("""
        const drawer = document.getElementById('performance-nav-drawer');
        return document.body.classList.contains('performance-nav-open') &&
          drawer.contains(document.activeElement) &&
          document.activeElement.dataset.performanceCategory === 'overview';
    """))
    assert driver.execute_script("""
        const drawer = document.getElementById('performance-nav-drawer');
        return {
          role: drawer.getAttribute('role'),
          modal: drawer.getAttribute('aria-modal'),
          labelledby: drawer.getAttribute('aria-labelledby'),
        };
    """) == {'role': 'dialog', 'modal': 'true', 'labelledby': 'performance-nav-title'}

    visited = set()
    for _ in range(4):
        ActionChains(driver).send_keys(Keys.TAB).perform()
        visited.add(driver.execute_script("""
            const active = document.activeElement;
            return active.id || active.dataset.performanceCategory;
        """))
    assert visited == {'performance-nav-close', 'performance-category-overview'}
    ActionChains(driver).key_down(Keys.SHIFT).send_keys(Keys.TAB).key_up(Keys.SHIFT).perform()
    assert driver.execute_script(
        "return document.getElementById('performance-nav-drawer')"
        ".contains(document.activeElement)")

    browser.click('#performance-nav-close')
    browser.wait.until(lambda _: driver.execute_script(
        "return !document.body.classList.contains('performance-nav-open')"))
    assert driver.execute_script("""
        const drawer = document.getElementById('performance-nav-drawer');
        return [drawer.getAttribute('role'), drawer.getAttribute('aria-modal')];
    """) == [None, None]


@pytest.mark.browser
def test_performance_drawer_closes_when_statistics_become_unavailable(browser):
    # 统计数据在抽屉打开期间失效时，必须先关闭抽屉并解除页面滚动锁定。
    driver = browser.driver
    browser.host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', snapshot=statistics_snapshot,
        process_tree_snapshot=process_tree_snapshot,
        process_detail_snapshot=process_detail_snapshot)
    browser.open_sidebar()
    browser.click('[data-page="performance"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return state.page === 'performance' && !document.getElementById('performance-content').hidden"))
    set_viewport(browser, 320, 640, mobile_device=True)
    browser.click('#performance-nav-toggle')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.body.classList.contains('performance-nav-open')"))

    def fail():
        raise RuntimeError('fixture statistics failure while drawer open')

    browser.host.runtime['statistics'] = SimpleNamespace(Proc_type='statistics', snapshot=fail)
    driver.execute_async_script("""
        const done = arguments[arguments.length - 1];
        refreshStatus().then(() => done(true), (error) => done(String(error)));
    """)
    browser.wait.until(lambda _: '暂不可用' in browser.find('#performance-statistics-note').text)

    assert driver.execute_script("return document.getElementById('performance-content').hidden")
    assert driver.execute_script("""
        return {
          open: state.performanceNavOpen,
          bodyClass: document.body.classList.contains('performance-nav-open'),
          expanded: document.getElementById('performance-nav-toggle').getAttribute('aria-expanded'),
        };
    """) == {'open': False, 'bodyClass': False, 'expanded': 'false'}


@pytest.mark.browser
def test_performance_process_page_avoids_horizontal_overflow_across_widths(browser):
    # 进程树在手机、平板和窄桌面断点下都不能产生页面或详情栏级横向滚动条。
    driver = browser.driver
    # 用无空格长字符串模拟真实进程名、线程名和路径，覆盖最小内容宽度撑破布局的情况。
    long_name = 'OlivOSProcessNameWithoutBreak' * 8
    process_tree = process_tree_snapshot()
    process_tree['roots'][0]['name'] = long_name
    process_tree['roots'][0]['cmdline'] = 'C:/' + 'very-long-directory/' * 12 + 'runner.exe'
    process_tree['roots'][0]['threads'][0]['name'] = long_name
    process_tree['roots'][0]['threads'][0]['python_name'] = long_name
    process_tree['roots'][0]['children'][0]['name'] = long_name
    process_detail = process_detail_snapshot(1000, PROCESS_ROOT_CREATED_AT)
    process_detail['open_files']['items'][0]['path'] = 'C:/' + 'very-long-directory/' * 12 + 'a.log'

    def tree_snapshot():
        return process_tree

    def detail_snapshot(pid, create_time=None):
        return process_detail

    browser.host.runtime['statistics'] = SimpleNamespace(
        Proc_type='statistics', snapshot=statistics_snapshot,
        process_tree_snapshot=tree_snapshot,
        process_detail_snapshot=detail_snapshot)
    browser.open_sidebar()
    browser.click('[data-page="performance"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return state.page === 'performance' && !document.getElementById('performance-content').hidden"))
    browser.click('[data-performance-category="processes"]')
    browser.wait.until(lambda _: driver.execute_script("""
        return !document.getElementById('performance-view-processes').hidden &&
          document.querySelectorAll('#performance-process-tree .process-row').length === 2;
    """))
    browser.click('#performance-process-tree .process-detail-button')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.querySelector('.process-detail-summary') !== null"))

    for width in (320, 360, 390, 480, 640, 768, 800, 801, 900, 1024, 1030, 1031, 1100, 1101, 1280):
        set_viewport(browser, width, 700, mobile_device=width <= 800)
        browser.wait.until(lambda _, expected=width: driver.execute_script(
            "return innerWidth === arguments[0]", expected))
        layout = driver.execute_script("""
            const root = document.getElementById('performance-view-processes');
            const detail = document.querySelector('.performance-detail');
            const categories = document.querySelector('.performance-categories');
            const drawer = document.querySelector('.performance-nav-drawer');
            const workbench = document.querySelector('.performance-workbench');
            const viewport = document.documentElement.clientWidth;
            const overflow = [...root.querySelectorAll('*')].filter((node) => {
              const rect = node.getBoundingClientRect();
              if (!rect.width && !rect.height) return false;
              return rect.left < -1 || rect.right > viewport + 1;
            }).slice(0, 8).map((node) => ({
              tag: node.tagName.toLowerCase(),
              className: String(node.className || ''),
              left: Math.round(node.getBoundingClientRect().left),
              right: Math.round(node.getBoundingClientRect().right),
            }));
            return {
              viewport,
              documentWidth: document.documentElement.scrollWidth,
              workbenchColumns: getComputedStyle(workbench).gridTemplateColumns
                .split(' ').filter(Boolean).length,
              categoriesDirection: getComputedStyle(categories).flexDirection,
              drawerPosition: getComputedStyle(drawer).position,
              detailWidth: detail.clientWidth,
              detailScrollWidth: detail.scrollWidth,
              categoriesWidth: categories.clientWidth,
              categoriesScrollWidth: categories.scrollWidth,
              overflow,
            };
        """)
        assert layout['documentWidth'] <= layout['viewport'] + 1, (width, layout)
        assert layout['workbenchColumns'] == (1 if width <= 1100 else 2), (width, layout)
        assert layout['categoriesDirection'] == (
            'row' if 800 < width <= 1100 else 'column'
        ), (width, layout)
        assert layout['drawerPosition'] == (
            'fixed' if width <= 800 else 'sticky' if width <= 1100 else 'static'
        ), (width, layout)
        assert layout['detailScrollWidth'] <= layout['detailWidth'] + 1, (width, layout['overflow'])
        if width > 1100:
            assert layout['categoriesScrollWidth'] <= layout['categoriesWidth'] + 1, (width, layout)
        assert layout['overflow'] == [], (width, layout)


@pytest.mark.browser
def test_dashboard_statistics_failure_degrades_without_blocking_page(browser):
    driver = browser.driver

    def fail():
        raise RuntimeError('fixture statistics failure')

    browser.host.runtime['statistics'] = SimpleNamespace(Proc_type='statistics', snapshot=fail)
    browser.open_sidebar()
    browser.click('[data-page="dashboard"]')
    browser.wait.until(lambda _: '暂不可用' in browser.find('#statistics-note').text)
    assert driver.execute_script("return document.getElementById('statistics-content').hidden")
    assert browser.find('[data-page="dashboard"]').is_displayed()
    assert browser.find('#runtime').is_displayed()


@pytest.mark.browser
def test_performance_statistics_failure_degrades_without_blocking_page(browser):
    driver = browser.driver

    def fail():
        raise RuntimeError('fixture performance statistics failure')

    browser.host.runtime['statistics'] = SimpleNamespace(Proc_type='statistics', snapshot=fail)
    browser.open_sidebar()
    browser.click('[data-page="performance"]')
    browser.wait.until(lambda _: '暂不可用' in browser.find('#performance-statistics-note').text)
    assert browser.find('#page-title').text == '性能'
    assert driver.execute_script("return document.getElementById('performance-content').hidden")
    assert browser.find('#performance-statistics-note').is_displayed()
    assert browser.find('[data-page="performance"]').is_displayed()


@pytest.mark.browser
def test_external_plugin_link_opens_separate_tab(browser):
    browser.click('.plugin-link-external')
    browser.wait.until(lambda _: len(browser.driver.window_handles) == 2)
    browser.driver.switch_to.window(browser.driver.window_handles[-1])
    browser.wait.until(lambda _: 'OK' in browser.find('body').text)


@pytest.mark.browser
def test_plugin_priority_editor_updates_order_and_file(browser):
    from selenium.webdriver.common.keys import Keys

    host = browser.host
    with host.lock:
        host.plugin_order = ['multi', 'single']
        host.plugin_priority = {
            namespace: {'default': 20000, 'user': None, 'effective': 20000, 'source': 'default'}
            for namespace in ('multi', 'single')
        }
    browser.click('[data-page="plugins"]')
    # 登录时已用空优先级渲染过一轮插件卡；不能把旧卡当作已加载新版优先级。
    # 必须等点击触发的 loadPlugins 把 20000 拉回 state 后再断言，否则会读到旧渲染。
    browser.wait.until(lambda _: browser.driver.execute_script(
        "return state.pluginPriority['single']?.effective === 20000"))
    card = '#plugin-rows .plugin-card[data-plugin-namespace="single"]'
    assert browser.text(f'{card} .plugin-prio-num') == '20000'
    assert not browser.find(card).find_elements('css selector', 'input, .plugin-prio-default')
    browser.click(f'{card} .actions button:last-child')
    assert browser.find('#menu-dialog').is_displayed()
    browser.find('#menu-priority-input').send_keys(Keys.CONTROL, 'a', Keys.NULL, '100')
    browser.click('#menu-priority-apply')
    browser.wait.until(lambda _: browser.text('#menu-priority') == '100（默认 20000）')
    document = json.loads((host.root / 'conf/plugin_priority.json').read_text(encoding='utf-8'))
    assert document['plugins']['single'] == {'priority': 100}
    browser.click('#menu-dialog [data-close="menu-dialog"]')
    assert browser.text(f'{card} .plugin-prio-num') == '100'
    assert browser.text(f'{card} .plugin-prio-default') == '默认 20000'
    assert browser.attribute('#plugin-rows .plugin-card:first-child', 'data-plugin-namespace') == 'single'
    browser.click(f'{card} .actions button:last-child')
    browser.click('#menu-priority-reset')
    browser.wait.until(lambda _: browser.text('#menu-priority') == '20000（默认）')
    browser.click('#menu-dialog [data-close="menu-dialog"]')
    assert browser.text(f'{card} .plugin-prio-num') == '20000'
    assert 'single' not in json.loads((host.root / 'conf/plugin_priority.json').read_text(encoding='utf-8'))['plugins']
    assert not browser.driver.find_elements('css selector', f'{card} .plugin-prio-default')


@pytest.mark.browser
@pytest.mark.parametrize('height', [260, 420, 560, 561, 600, 641, 700, 701, 760, 761, 900])
def test_desktop_sidebar_plugin_list_stays_reachable_across_viewport_heights(browser, height):
    driver = browser.driver
    set_viewport(browser, 1280, height)
    metrics = driver.execute_script('''
        const aside = document.getElementById('sidebar');
        const scrollBox = aside.querySelector('.sidebar-scroll');
        const plinks = document.getElementById('plugin-links');
        const footer = document.querySelector('.sidebar-footer');
        const logout = document.getElementById('logout');
        const lastEntry = plinks.querySelector('.plugin-link-entry[data-plugin-namespace="single"]');
        const asideRect = aside.getBoundingClientRect();
        const scrollRect = scrollBox.getBoundingClientRect();
        const linksRect = plinks.getBoundingClientRect();
        const footerRect = footer.getBoundingClientRect();
        const logoutRect = logout.getBoundingClientRect();
        const logo = aside.querySelector('.brand-logo');
        const logoTop = logo.getBoundingClientRect().top;
        const plinksOverflow = getComputedStyle(plinks).overflowY;
        scrollBox.scrollTop = 0;
        const footerVisibleWithoutScroll = logoutRect.top >= asideRect.top - 0.5 &&
          footerRect.bottom <= asideRect.bottom + 0.5;
        scrollBox.scrollTop = scrollBox.scrollHeight;
        const boxMaxScroll = scrollBox.scrollTop;
        let lastEntryReachable = false;
        if (plinksOverflow === 'visible') {
          lastEntry.scrollIntoView({block: 'nearest'});
          const rect = lastEntry.getBoundingClientRect();
          const currentScrollRect = scrollBox.getBoundingClientRect();
          lastEntryReachable = rect.height > 20 && rect.top >= currentScrollRect.top - 1 &&
            rect.bottom <= currentScrollRect.bottom + 1 && rect.bottom <= footerRect.top + 1;
        } else {
          plinks.scrollTop = plinks.scrollHeight;
          const rect = lastEntry.getBoundingClientRect();
          const containerRect = plinks.getBoundingClientRect();
          lastEntryReachable = rect.height > 20 && rect.top >= containerRect.top - 1 &&
            rect.bottom <= containerRect.bottom + 1;
          plinks.scrollTop = 0;
        }
        const logoPinned = logoTop >= 0 && logoTop === logo.getBoundingClientRect().top;
        scrollBox.scrollTop = 0;
        return {
            logoPinned,
            boxScroll: boxMaxScroll > 0,
            boxOverflow: scrollBox.scrollHeight - scrollBox.clientHeight,
            plinksOverflow,
          plinksClientHeight: plinks.clientHeight,
          plinksScrollHeight: plinks.scrollHeight,
          noOverlap: scrollRect.bottom <= footerRect.top + 0.5 &&
            (plinksOverflow === 'visible' || linksRect.bottom <= scrollRect.bottom + 0.5),
          footerVisibleWithoutScroll,
          lastEntryReachable,
        };
    ''')
    assert metrics['noOverlap'], (height, metrics)
    assert metrics['logoPinned'], (height, metrics)
    assert metrics['footerVisibleWithoutScroll'], (height, metrics)
    assert metrics['lastEntryReachable'], (height, metrics)
    # 桌面端与移动端一致：保持 Logo 置顶、底栏固定，中段导航和插件列表走统一全局滚动，无内嵌双滚动条。
    assert metrics['plinksOverflow'] == 'visible', (height, metrics)
    assert metrics['plinksClientHeight'] >= metrics['plinksScrollHeight'] - 1, (height, metrics)
    if height <= 600:
        assert metrics['boxScroll'], (height, metrics)
    elif height >= 900:
        # 新增通知、主题与设置三个导航项后，900px 桌面视口允许中段出现不超过三个导航项高度的滚动；
        # 页脚固定、最后入口可达与无内嵌双滚动条仍由上面的断言保证。
        assert metrics['boxOverflow'] <= 150, (height, metrics['boxOverflow'])

    if height in (420, 561):
        browser.click('#plugin-navigation-toggle')
        collapsed = driver.execute_script('''
            const scrollBox = document.querySelector('#sidebar .sidebar-scroll');
            const pnav = document.getElementById('plugin-navigation');
            const phead = document.getElementById('plugin-navigation-head');
            const footer = document.querySelector('.sidebar-footer');
            phead.scrollIntoView({block: 'start'});
            return {
              overflow: scrollBox.scrollHeight - scrollBox.clientHeight,
              headPreserved: pnav.getBoundingClientRect().height >= phead.getBoundingClientRect().height - 1,
              noOverlap: phead.getBoundingClientRect().bottom <= footer.getBoundingClientRect().top + 0.5,
            };
        ''')
        browser.click('#plugin-navigation-toggle')
        assert collapsed['headPreserved'] and collapsed['noOverlap'], (height, collapsed)
        if height == 561:
            # 折叠插件列表后原本刚好放下；新增通知与主题导航项后允许两个导航项高度的滚动。
            assert collapsed['overflow'] <= 100, (height, collapsed['overflow'])


@pytest.mark.browser
def test_desktop_sidebar_preserves_plugin_list_floor_when_font_scales(browser):
    driver = browser.driver
    set_viewport(browser, 1280, 780)
    try:
        driver.execute_script('document.body.style.fontSize = "20px"')
        metrics = driver.execute_script('''
            const aside = document.getElementById('sidebar');
            const logo = aside.querySelector('.brand-logo');
            const scrollBox = aside.querySelector('.sidebar-scroll');
            const plinks = document.getElementById('plugin-links');
            const footer = document.querySelector('.sidebar-footer');
            const logout = document.getElementById('logout');
            const logoTop = logo.getBoundingClientRect().top;
            scrollBox.scrollTop = scrollBox.scrollHeight;
            const logoPinned = logoTop >= 0 && logoTop === logo.getBoundingClientRect().top;
            scrollBox.scrollTop = 0;
            return {
              logoPinned,
              boxScroll: scrollBox.scrollHeight > scrollBox.clientHeight + 1,
              plinksOverflow: getComputedStyle(plinks).overflowY,
              plinksClientHeight: plinks.clientHeight,
              plinksScrollHeight: plinks.scrollHeight,
              footerVisible: logout.getBoundingClientRect().bottom <= aside.getBoundingClientRect().bottom + 0.5,
              noOverlap: scrollBox.getBoundingClientRect().bottom <= footer.getBoundingClientRect().top + 0.5,
            };
        ''')
    finally:
        driver.execute_script('document.body.style.fontSize = ""')
    assert metrics['logoPinned'], metrics
    assert metrics['boxScroll'], metrics
    assert metrics['plinksOverflow'] == 'visible', metrics
    assert metrics['plinksClientHeight'] >= metrics['plinksScrollHeight'] - 1, metrics
    assert metrics['plinksClientHeight'] >= 160, metrics
    assert metrics['footerVisible'], metrics
    assert metrics['noOverlap'], metrics


@pytest.mark.browser
@pytest.mark.parametrize('width,height', [(390, 600), (640, 360)])
def test_mobile_sidebar_drawer_uses_unified_scroll_on_short_viewport(browser, width, height):
    driver = browser.driver
    set_viewport(browser, width, height, mobile_device=True)
    browser.open_sidebar()
    try:
        metrics = driver.execute_script('''
            const aside = document.getElementById('sidebar');
            const scrollBox = aside.querySelector('.sidebar-scroll');
            const plinks = document.getElementById('plugin-links');
            const footer = document.querySelector('.sidebar-footer');
            const logout = document.getElementById('logout');
            const lastEntry = plinks.querySelector('.plugin-link-entry[data-plugin-namespace="single"]');
            const asideRect = aside.getBoundingClientRect();
            const scrollRect = scrollBox.getBoundingClientRect();
            const footerRect = footer.getBoundingClientRect();
            const noOverlap = scrollRect.bottom <= footerRect.top + 0.5;
            const logo = aside.querySelector('.brand-logo');
            const logoTop = logo.getBoundingClientRect().top;
            scrollBox.scrollTop = 0;
            const footerVisibleWithoutScroll = logout.getBoundingClientRect().top >= asideRect.top - 0.5 &&
              footerRect.bottom <= asideRect.bottom + 0.5;
            scrollBox.scrollTop = scrollBox.scrollHeight;
            const boxScroll = scrollBox.scrollTop > 0;
            lastEntry.scrollIntoView({block: 'nearest'});
            const entryRect = lastEntry.getBoundingClientRect();
            const entryVisible = entryRect.height > 20 && entryRect.top >= scrollRect.top - 1 &&
              entryRect.bottom <= scrollRect.bottom + 1 && entryRect.bottom <= footerRect.top + 1;
            return {
              logoPinned: logoTop >= 0 && logoTop === logo.getBoundingClientRect().top,
              boxScroll,
              plinksOverflow: getComputedStyle(plinks).overflowY,
              noOverlap,
              footerVisibleWithoutScroll,
              entryVisible,
              noHorizontalOverflow: scrollBox.scrollWidth <= scrollBox.clientWidth + 1,
            };
        ''')
    finally:
        driver.execute_script('setSidebarOpen(false)')
    assert metrics == {
        'logoPinned': True,
        'boxScroll': True,
        'plinksOverflow': 'visible',
        'noOverlap': True,
        'footerVisibleWithoutScroll': True,
        'entryVisible': True,
        'noHorizontalOverflow': True,
    }


@pytest.mark.browser
def test_short_viewport_collapsed_sidebar_keeps_controls_within_bounds(browser):
    driver = browser.driver
    set_viewport(browser, 1280, 420)
    try:
        driver.execute_script('setSidebarCollapsed(true, false)')
        browser.wait.until(lambda _: driver.execute_script(
            "return document.getElementById('sidebar').getBoundingClientRect().width < 70"))
        collapsed_metrics = driver.execute_script('''
            const aside = document.getElementById('sidebar');
            const scrollBox = aside.querySelector('.sidebar-scroll');
            const footer = aside.querySelector('.sidebar-footer');
            const asideRect = aside.getBoundingClientRect();
            const visibleLeft = asideRect.left + aside.clientLeft;
            const visibleRight = visibleLeft + aside.clientWidth;
            const scrollControls = [...scrollBox.querySelectorAll('#navigation button')];
            const footerControls = [...footer.querySelectorAll('button')];
            return {
              boxScroll: scrollBox.scrollHeight > scrollBox.clientHeight + 1,
              footerVisible: footer.getBoundingClientRect().bottom <= asideRect.bottom + 0.5,
              clipped: [...scrollControls, ...footerControls].filter((node) => {
                const container = footer.contains(node) ? aside : scrollBox;
                const cRect = container.getBoundingClientRect();
                const cLeft = Math.max(visibleLeft, cRect.left + container.clientLeft);
                const cRight = Math.min(visibleRight, cLeft + container.clientWidth);
                const rect = node.getBoundingClientRect();
                return rect.left < cLeft - 0.5 || rect.right > cRight + 0.5;
              }).length,
            };
        ''')
    finally:
        driver.execute_script('setSidebarCollapsed(false, false)')
    assert collapsed_metrics == {'boxScroll': True, 'footerVisible': True, 'clipped': 0}


@pytest.mark.browser
def test_short_viewport_plugin_frame_keeps_minimum_readable_height(browser):
    driver = browser.driver
    set_viewport(browser, 1280, 260)
    browser.select()
    driver.switch_to.default_content()
    frame_metrics = driver.execute_script('''
        const main = document.getElementById('page-scroll');
        return {
          frameHeight: Math.round(state.frame.getBoundingClientRect().height),
          mainScroll: main.scrollHeight > main.clientHeight + 1,
        };
    ''')
    assert frame_metrics['frameHeight'] >= 250, frame_metrics
    assert frame_metrics['mainScroll'], frame_metrics


@pytest.mark.browser
def test_short_viewport_dialog_fits_viewport_and_scrolls(browser):
    driver = browser.driver
    set_viewport(browser, 1280, 260)
    # 账号字段与类型下拉在打开新增对话框时才渲染；直接 showModal 内容不足一屏，无法验证滚动。
    browser.click('[data-page="accounts"]')
    browser.wait.until(lambda _: browser.find('#accounts').is_displayed())
    browser.click('#add-account')
    browser.wait.until(lambda _: browser.find('#account-dialog').is_displayed())
    dialog_metrics = driver.execute_script('''
        const dialog = document.getElementById('account-dialog');
        const rect = dialog.getBoundingClientRect();
        const result = {
          fitsViewport: rect.top >= -0.5 && rect.bottom <= innerHeight + 0.5 && rect.height <= innerHeight,
          overflowY: getComputedStyle(dialog).overflowY,
          canScroll: dialog.scrollHeight > dialog.clientHeight + 1,
        };
        dialog.close();
        return result;
    ''')
    assert dialog_metrics == {'fitsViewport': True, 'overflowY': 'auto', 'canScroll': True}


@pytest.mark.browser
@pytest.mark.parametrize('mode,width,height,mobile', [
    ('desktop-expanded', 1280, 900, False),
    ('desktop-collapsed', 1280, 900, False),
    ('mobile-drawer', 390, 760, True),
])
def test_sidebar_head_divider_matches_footer_on_desktop_and_mobile(browser, mode, width, height, mobile):
    driver = browser.driver
    set_viewport(browser, width, height, mobile_device=mobile)
    if mobile:
        browser.open_sidebar()
    elif mode == 'desktop-collapsed':
        driver.execute_script('setSidebarCollapsed(true, false)')
        browser.wait.until(lambda _: driver.execute_script(
            "return document.getElementById('sidebar').getBoundingClientRect().width < 70"))
    try:
        metrics = driver.execute_script('''
            const aside = document.getElementById('sidebar');
            const head = aside.querySelector('.sidebar-head');
            const brand = aside.querySelector('.brand');
            const scrollBox = aside.querySelector('.sidebar-scroll');
            const footer = aside.querySelector('.sidebar-footer');
            const headStyle = getComputedStyle(head);
            const footerStyle = getComputedStyle(footer);
            const asideRect = aside.getBoundingClientRect();
            const headRect = head.getBoundingClientRect();
            const brandRect = brand.getBoundingClientRect();
            const scrollRect = scrollBox.getBoundingClientRect();
            return {
              borderWidthMatch: headStyle.borderBottomWidth === footerStyle.borderTopWidth
                && headStyle.borderBottomWidth === '1px',
              borderStyleMatch: headStyle.borderBottomStyle === footerStyle.borderTopStyle
                && headStyle.borderBottomStyle === 'solid',
              borderColorMatch: headStyle.borderBottomColor === footerStyle.borderTopColor,
              fullWidth: Math.abs(headRect.width - aside.clientWidth) <= 1,
              breathingRoom: headRect.bottom - brandRect.bottom >= 9.5,
              noScrollOverlap: scrollRect.top >= headRect.bottom - 0.5,
              insideAside: headRect.left >= asideRect.left - 0.5 && headRect.right <= asideRect.right + 0.5,
            };
        ''')
    finally:
        if mobile:
            driver.execute_script('setSidebarOpen(false)')
        elif mode == 'desktop-collapsed':
            driver.execute_script('setSidebarCollapsed(false, false)')
    assert metrics == {
        'borderWidthMatch': True,
        'borderStyleMatch': True,
        'borderColorMatch': True,
        'fullWidth': True,
        'breathingRoom': True,
        'noScrollOverlap': True,
        'insideAside': True,
    }, (mode, metrics)


@pytest.mark.browser
def test_plugin_file_card_delete_button_is_bottom_right_and_plugin_sized(browser):
    import zipfile

    opk_dir = browser.host.root / 'plugin/app' / '实用'
    opk_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(opk_dir / 'ActionDemo.opk', 'w') as archive:
        archive.writestr('app.json', json.dumps({
            'name': '按钮尺寸演示', 'namespace': 'ActionDemo', 'version': '1.0.0', 'svn': 1,
            'compatible_svn': 190, 'priority': 1, 'support': ['all'],
        }))
        archive.writestr('__init__.py', 'from . import main\n')
        archive.writestr('main.py', 'class Event:\n    pass\n')

    driver = browser.driver
    set_viewport(browser, 1280, 800, mobile_device=False)
    browser.click('[data-page="plugins"]')
    browser.wait.until(lambda _: driver.find_elements(
        'css selector', '#plugin-rows .plugin-card .actions button'))
    browser.click('#manage-plugin-files')
    browser.wait.until(lambda _: driver.find_elements(
        'css selector', '#plugin-file-rows .opk-file-card .opk-file-card-actions button'))
    metrics = driver.execute_script('''
        const card = document.querySelector('#plugin-file-rows .opk-file-card');
        const actions = card.querySelector('.opk-file-card-actions');
        const status = card.querySelector('.opk-file-status');
        const button = actions.querySelector('button');
        const reference = document.querySelector('#plugin-rows .plugin-card .actions button');
        const cr = card.getBoundingClientRect();
        const ar = actions.getBoundingClientRect();
        const sr = status.getBoundingClientRect();
        const br = button.getBoundingClientRect();
        const bs = getComputedStyle(button);
        const rs = getComputedStyle(reference);
        const props = ['minHeight', 'paddingTop', 'paddingRight', 'paddingBottom',
          'paddingLeft', 'fontSize', 'lineHeight'];
        return {
          justify: getComputedStyle(actions).justifyContent,
          rightAligned: Math.abs(br.right - ar.right) <= 1,
          bottomAnchored: ar.bottom <= cr.bottom && cr.bottom - ar.bottom <= 16,
          inLowerRight: br.left >= cr.left + cr.width / 2 && br.top >= cr.top + cr.height / 2,
          compactGap: ar.top - sr.bottom,
          sameRow: Math.abs((br.top + br.height / 2) - (sr.top + sr.height / 2)) <= 6,
          sameSize: props.every((prop) => bs[prop] === rs[prop]),
          buttonHeight: br.height,
          referenceMinHeight: rs.minHeight,
        };
    ''')
    assert metrics['justify'] in ('flex-end', 'flow-end'), metrics
    assert metrics['rightAligned'] and metrics['bottomAnchored'], metrics
    assert metrics['inLowerRight'], metrics
    assert metrics['compactGap'] <= 12, metrics
    assert metrics['sameRow'], metrics
    assert metrics['sameSize'], metrics


@pytest.mark.browser
@pytest.mark.parametrize('width,height,mobile,columns', [
    (1600, 900, False, 4),
    (320, 760, True, 1),
])
def test_plugin_files_renders_operable_opks_above_source_plugins(browser, width, height, mobile, columns):
    import zipfile

    app_dir = browser.host.root / 'plugin/app'
    source_root = app_dir / 'SourceDemo'
    source_root.mkdir(parents=True, exist_ok=True)
    (source_root / 'app.json').write_text(json.dumps({
        'name': '源码演示', 'namespace': 'SourceDemo', 'version': '1.0.0', 'svn': 1, 'compatible_svn': 190,
    }), encoding='utf-8')

    source_only_dir = app_dir / '源码区' / 'SourceOnly'
    source_only_dir.mkdir(parents=True, exist_ok=True)
    (source_only_dir / 'app.json').write_text(json.dumps({
        'name': '仅源码演示', 'namespace': 'SourceOnly', 'version': '1.0.0', 'svn': 1, 'compatible_svn': 190,
    }), encoding='utf-8')

    opk_dir = app_dir / '实用'
    opk_dir.mkdir(parents=True, exist_ok=True)
    for index in range(4):
        namespace = f'OpkDemo{index}'
        with zipfile.ZipFile(opk_dir / f'{namespace}.opk', 'w') as archive:
            archive.writestr('app.json', json.dumps({
                'name': f'OPK演示 {index}', 'namespace': namespace, 'version': '1.0.0', 'svn': 1,
                'compatible_svn': 190,
            }))
            archive.writestr('__init__.py', 'from . import main\n')
            archive.writestr('main.py', 'class Event:\n    pass\n')

    driver = browser.driver
    set_viewport(browser, width, height, mobile_device=mobile)
    if mobile:
        browser.open_sidebar()
    browser.click('[data-page="plugins"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return !document.getElementById('plugins').hidden"))
    browser.click('#manage-plugin-files')
    browser.wait.until(lambda _: driver.execute_script('''
        const panel = document.getElementById('plugin-files');
        const table = document.getElementById('plugin-files-table');
        const sources = document.getElementById('plugin-files-sources');
        return !panel.hidden && !table.hidden && !sources.hidden
          && document.querySelectorAll('#plugin-file-rows .opk-file-card').length > 0
          && sources.querySelectorAll('.opk-source').length >= 2;
    '''))
    assert_card_layout(browser, '#plugin-file-rows .opk-file-card', 4, columns)

    all_metrics = driver.execute_script('''
        const table = document.getElementById('plugin-files-table');
        const sources = document.getElementById('plugin-files-sources');
        const filter = document.getElementById('plugin-files-filter');
        const tableRect = table.getBoundingClientRect();
        const sourcesRect = sources.getBoundingClientRect();
        const sourcesStyle = getComputedStyle(sources);
        const options = [...filter.options];
        const firstDisabled = options.findIndex((opt) => opt.disabled);
        const lastEnabled = options.reduce((idx, opt, i) => (opt.disabled ? idx : i), -1);
        return {
          tableBeforeSourcesInDom: Boolean(table.compareDocumentPosition(sources) & Node.DOCUMENT_POSITION_FOLLOWING),
          tableAboveSourcesVisually: tableRect.bottom <= sourcesRect.top + 0.5,
          sourcesDividerShown: sourcesStyle.borderTopWidth === '1px' && sourcesStyle.borderTopStyle === 'solid',
          enabledOptionsBeforeDisabled: firstDisabled !== -1 && lastEnabled < firstDisabled,
        };
    ''')
    assert all_metrics == {
        'tableBeforeSourcesInDom': True,
        'tableAboveSourcesVisually': True,
        'sourcesDividerShown': True,
        'enabledOptionsBeforeDisabled': True,
    }, all_metrics
    first_opk = '#plugin-file-rows .opk-file-card:first-child'
    assert browser.text(f'{first_opk} .opk-file-card-name') == 'OPK演示 0'
    assert 'OpkDemo0.opk' in browser.text(f'{first_opk} .opk-file-path')
    assert '·' not in browser.text(first_opk)
    assert '·' not in browser.text('#plugin-files-sources')
    browser.click(f'{first_opk} .opk-file-select')
    assert browser.find('#plugin-files-delete-selected').is_enabled()
    browser.click(f'{first_opk} .opk-file-select')

    opk_only_metrics = driver.execute_script('''
        const filter = document.getElementById('plugin-files-filter');
        filter.value = '实用';
        filter.dispatchEvent(new Event('change', { bubbles: true }));
        return {
          tableHidden: document.getElementById('plugin-files-table').hidden,
          sourcesHidden: document.getElementById('plugin-files-sources').hidden,
        };
    ''')
    assert opk_only_metrics == {'tableHidden': False, 'sourcesHidden': True}, opk_only_metrics

    source_only_metrics = driver.execute_script('''
        const filter = document.getElementById('plugin-files-filter');
        filter.value = '源码区';
        filter.dispatchEvent(new Event('change', { bubbles: true }));
        const sources = document.getElementById('plugin-files-sources');
        return {
          tableHidden: document.getElementById('plugin-files-table').hidden,
          sourcesHidden: sources.hidden,
          noTopDividerWhenTableHidden: getComputedStyle(sources).borderTopWidth === '0px',
        };
    ''')
    assert source_only_metrics == {
        'tableHidden': True,
        'sourcesHidden': False,
        'noTopDividerWhenTableHidden': True,
    }, source_only_metrics
    source_layout = driver.execute_script('''
        const container = document.getElementById('plugin-files-sources');
        const head = container.querySelector('.opk-sources-head');
        const list = container.querySelector('.opk-source-list');
        const entries = [...container.querySelectorAll('.opk-source')];
        const code = entries[0]?.querySelector('code');
        return {
          headText: head ? head.textContent : '',
          repeatedHintCount: entries.filter((entry) =>
            entry.textContent.includes('不可上传')).length,
          grid: list ? getComputedStyle(list).display : '',
          entryCount: entries.length,
          pathsTitleMatch: entries.every((entry) =>
            entry.title && entry.querySelector('code')?.textContent === entry.title),
          codeClipped: code ? getComputedStyle(code).overflow === 'hidden' : false,
        };
    ''')
    assert '源码插件' in source_layout['headText'], source_layout
    assert '不可上传' in source_layout['headText'], source_layout
    assert source_layout['repeatedHintCount'] == 0, source_layout
    assert source_layout['grid'] == 'grid' and source_layout['entryCount'] >= 1, source_layout
    assert source_layout['pathsTitleMatch'] and source_layout['codeClipped'], source_layout


@pytest.mark.browser
def test_language_switch_localizes_static_and_dynamic_text(browser):
    driver = browser.driver
    assert browser.text('#sidebar [data-language-toggle]') == '简体中文'
    assert browser.attribute('#sidebar [data-language-toggle]', 'aria-label') == '切换到英文'
    driver.execute_script("document.querySelector('#sidebar [data-language-toggle]').click()")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.lang === 'en-US'"))
    browser.wait.until(lambda _: driver.execute_script(
        "return document.querySelector('#navigation [data-page=dashboard] .nav-label').textContent === 'Dashboard'"))
    theme_label = driver.execute_script(
        "return document.querySelector('#sidebar [data-theme-toggle]').getAttribute('aria-label')")
    assert theme_label in ('Switch to dark mode', 'Switch to light mode')
    browser.click('[data-page="accounts"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('page-title').textContent === 'Accounts'"))
    driver.refresh()
    browser.wait.until(lambda _: driver.execute_script(
        "return !document.getElementById('shell').hidden && document.documentElement.lang === 'en-US'"))
    assert driver.execute_script(
        "return document.getElementById('page-title').textContent") == 'Accounts'


@pytest.mark.browser
@pytest.mark.parametrize('width,height,padding', [(1280, 520, 24), (390, 640, 14)])
def test_page_scroll_starts_below_header_and_uses_compact_scrollbar(browser, width, height, padding):
    driver = browser.driver
    set_viewport(browser, width, height, mobile_device=width <= 800)
    if width <= 800:
        browser.open_sidebar()
    browser.click('[data-page="dashboard"]')
    browser.wait.until(lambda _: browser.find('#dashboard').is_displayed())
    driver.execute_script("""
        const filler = document.createElement('div');
        filler.id = 'page-scroll-probe';
        filler.style.height = '1600px';
        document.getElementById('dashboard').append(filler);
    """)
    metrics = driver.execute_script("""
        const main = document.querySelector('#shell > main');
        const scroll = document.getElementById('page-scroll');
        const header = document.querySelector('#shell > main > header');
        const scrollRect = scroll.getBoundingClientRect();
        const headerRect = header.getBoundingClientRect();
        const scrollStyle = getComputedStyle(scroll);
        const page = document.querySelector('#page-scroll > .page:not([hidden])');
        const pageStyle = getComputedStyle(page);
        const contentTopGap = page.getBoundingClientRect().top - headerRect.bottom;
        scroll.scrollTop = scroll.scrollHeight;
        return {
          startsAtHeader: Math.abs(scrollRect.top - headerRect.bottom) <= 0.5,
          contentTopGap,
          scrollPaddingLeft: parseFloat(scrollStyle.paddingLeft),
          scrollPaddingRight: parseFloat(scrollStyle.paddingRight),
          pageMarginRight: parseFloat(pageStyle.marginRight),
          scrollRightEdge: Math.abs(scrollRect.right - innerWidth) <= 1,
          connectionMarginRight: parseFloat(
            getComputedStyle(document.getElementById('connection')).marginRight),
          scrolls: scroll.scrollTop > 0,
          thin: getComputedStyle(scroll).scrollbarWidth,
          headerOutside: !scroll.contains(header),
          mainOverflow: getComputedStyle(main).overflowY,
        };
    """)
    assert metrics['startsAtHeader'] is True, metrics
    assert metrics['contentTopGap'] == padding, metrics
    assert metrics['scrolls'] is True, metrics
    browser.wait.until(lambda _: driver.execute_script(
        "return Boolean(document.querySelector("
        "'#overlay-scrollbars .overlay-scrollbar[data-axis=\"y\"][data-visible=\"true\"]'))"))
    browser.wait.until(lambda _: driver.execute_script(
        "return [...document.querySelectorAll('#overlay-scrollbars .overlay-scrollbar')]"
        ".every((node) => node.hidden)"))
    if width > 800:
        driver.execute_cdp_cmd('Input.dispatchMouseEvent', {
            'type': 'mouseMoved', 'x': width - 8, 'y': 300})
        browser.wait.until(lambda _: driver.execute_script(
            "return Boolean(document.querySelector("
            "'#overlay-scrollbars .overlay-scrollbar[data-axis=\"y\"][data-visible=\"true\"]'))"))
        driver.execute_cdp_cmd('Input.dispatchMouseEvent', {
            'type': 'mouseMoved', 'x': 100, 'y': 300})
        browser.wait.until(lambda _: driver.execute_script(
            "return [...document.querySelectorAll('#overlay-scrollbars .overlay-scrollbar')]"
            ".every((node) => node.hidden)"))
    driver.execute_script("document.getElementById('page-scroll-probe')?.remove()")
    assert metrics['thin'] == 'none', metrics
    assert metrics['headerOutside'] is True, metrics
    assert metrics['mainOverflow'] == 'hidden', metrics
    assert metrics['scrollPaddingLeft'] == padding, metrics
    assert metrics['scrollPaddingRight'] == padding, metrics
    assert metrics['pageMarginRight'] == 0, metrics
    assert metrics['scrollRightEdge'] is True, metrics
    assert metrics['connectionMarginRight'] == 48, metrics


@pytest.mark.browser
@pytest.mark.parametrize('width,height', [(1280, 900), (1280, 700), (1080, 710)])
def test_sidebar_and_page_header_dividers_align(browser, width, height):
    driver = browser.driver
    driver.execute_script("localStorage.setItem('olivos.webui.language', 'zh-CN')")
    set_viewport(browser, width, height)
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())

    def metrics():
        return driver.execute_script("""
            const sidebar = document.querySelector('#sidebar .sidebar-head').getBoundingClientRect();
            const header = document.querySelector('#shell > main > header').getBoundingClientRect();
            const subtitle = document.querySelector('#sidebar .brand-text span');
            return {
              sidebarBottom: sidebar.bottom,
              headerBottom: header.bottom,
              subtitleVisible: Boolean(subtitle && subtitle.getClientRects().length),
            };
        """)

    chinese = metrics()
    assert chinese['subtitleVisible'] is True, chinese
    assert abs(chinese['sidebarBottom'] - chinese['headerBottom']) <= 1, chinese

    driver.execute_script("document.querySelector('#sidebar [data-language-toggle]').click()")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.lang === 'en-US'"))
    english = metrics()
    assert english['subtitleVisible'] is False, english
    assert abs(english['sidebarBottom'] - english['headerBottom']) <= 1, english
    driver.execute_script("localStorage.setItem('olivos.webui.language', 'zh-CN')")


@pytest.mark.browser
def test_collapsed_sidebar_exposes_plugin_pages(browser):
    driver = browser.driver
    expanded_divider = driver.execute_script('''
        const style = getComputedStyle(document.getElementById('plugin-navigation-group'));
        return {boxShadow: style.boxShadow};
    ''')
    assert 'inset' in expanded_divider['boxShadow'], expanded_divider
    assert '1px' in expanded_divider['boxShadow'], expanded_divider
    expanded_count = driver.execute_script('''
        const nav = document.getElementById('plugin-nav-count');
        const rail = document.getElementById('plugin-pages-rail-count');
        return {
          navHidden: nav.hidden, navText: nav.textContent,
          railHidden: rail.hidden, railText: rail.textContent,
        };
    ''')
    assert expanded_count == {
        'navHidden': True, 'navText': '',
        'railHidden': True, 'railText': '',
    }, expanded_count
    expanded_edges = driver.execute_script('''
        const toggle = document.getElementById('plugin-navigation-toggle').getBoundingClientRect();
        const group = document.querySelector('#plugin-links .plugin-group-toggle').getBoundingClientRect();
        return {toggleLeft: toggle.left, toggleRight: toggle.right, groupLeft: group.left, groupRight: group.right};
    ''')
    assert abs(expanded_edges['toggleLeft'] - expanded_edges['groupLeft']) <= 1, expanded_edges
    assert abs(expanded_edges['toggleRight'] - expanded_edges['groupRight']) <= 1, expanded_edges

    browser.click('#sidebar-toggle')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('shell').dataset.sidebarCollapsed === 'true' && "
        "document.getElementById('sidebar').getBoundingClientRect().width < 70"))
    rail = browser.find('#plugin-pages-rail')
    browser.wait.until(lambda _: rail.is_displayed())
    assert rail.get_attribute('aria-expanded') == 'false'
    collapsed_divider = driver.execute_script('''
        const group = getComputedStyle(document.getElementById('plugin-navigation-group'));
        const rail = getComputedStyle(document.getElementById('plugin-pages-rail'), '::before');
        return {groupShadow: group.boxShadow, railHeight: rail.height, railContent: rail.content};
    ''')
    assert collapsed_divider['groupShadow'] == 'none', collapsed_divider
    assert collapsed_divider['railHeight'] == '1px', collapsed_divider
    assert collapsed_divider['railContent'] not in ('none', 'normal'), collapsed_divider

    browser.click('#plugin-pages-rail')
    browser.wait.until(lambda _: driver.execute_script(
        "const nav = document.getElementById('plugin-navigation');"
        "return document.getElementById('shell').dataset.pluginPagesOpen === 'true' && "
        "getComputedStyle(nav).visibility === 'visible' && "
        "getComputedStyle(nav).transform === 'none'"))
    metrics = driver.execute_script('''
        const sidebar = document.getElementById('sidebar').getBoundingClientRect();
        const nav = document.getElementById('plugin-navigation').getBoundingClientRect();
        return {sidebarRight: sidebar.right, navLeft: nav.left, navTop: nav.top, navBottom: nav.bottom,
          viewport: [innerWidth, innerHeight]};
    ''')
    assert metrics['navLeft'] >= metrics['sidebarRight'] - 1, metrics
    assert metrics['navTop'] >= 0 and metrics['navBottom'] <= metrics['viewport'][1], metrics
    collapsed_edges = driver.execute_script('''
        const toggle = document.getElementById('plugin-navigation-toggle').getBoundingClientRect();
        const group = document.querySelector('#plugin-links .plugin-group-toggle').getBoundingClientRect();
        return {toggleLeft: toggle.left, toggleRight: toggle.right, groupLeft: group.left, groupRight: group.right};
    ''')
    assert abs(collapsed_edges['toggleLeft'] - collapsed_edges['groupLeft']) <= 1, collapsed_edges
    assert abs(collapsed_edges['toggleRight'] - collapsed_edges['groupRight']) <= 1, collapsed_edges

    driver.execute_script(
        "document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}))")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('shell').dataset.pluginPagesOpen === 'false'"))
    browser.click('#plugin-pages-rail')
    browser.wait.until(lambda _: driver.execute_script(
        "return document.getElementById('shell').dataset.pluginPagesOpen === 'true'"))

    browser.click('#plugin-links .plugin-link-entry[data-plugin-namespace="single"]')
    browser.wait.until(lambda _: driver.execute_script(
        "return state.page === 'plugin-page' && "
        "Boolean(state.frame && !state.frame.hidden) && "
        "document.getElementById('shell').dataset.pluginPagesOpen === 'false'"))
    active_count = driver.execute_script('''
        const nav = document.getElementById('plugin-nav-count');
        const rail = document.getElementById('plugin-pages-rail-count');
        return {
          navHidden: nav.hidden, navText: nav.textContent,
          railHidden: rail.hidden, railText: rail.textContent,
        };
    ''')
    assert active_count == {
        'navHidden': False, 'navText': '1',
        'railHidden': False, 'railText': '1',
    }, active_count

    browser.click('#plugin-pages-rail')
    browser.wait.until(lambda _: driver.execute_script(
        "const nav = document.getElementById('plugin-navigation');"
        "return document.getElementById('shell').dataset.pluginPagesOpen === 'true' && "
        "getComputedStyle(nav).transform === 'none'"))
    close_boxes = driver.execute_script('''
        const toggle = document.getElementById('plugin-navigation-toggle').getBoundingClientRect();
        const headClose = document.getElementById('plugin-pages-close').getBoundingClientRect();
        const entry = document.querySelector('#plugin-links .plugin-link-entry.active');
        const pageClose = entry && entry.parentElement.querySelector('.plugin-link-close');
        const entryRect = entry && entry.getBoundingClientRect();
        const pageCloseRect = pageClose && pageClose.getBoundingClientRect();
        return {
          toggle: {left: toggle.left, right: toggle.right},
          headClose: {left: headClose.left, right: headClose.right},
          entry: entryRect && {left: entryRect.left, right: entryRect.right},
          pageClose: pageCloseRect && {left: pageCloseRect.left, right: pageCloseRect.right},
          pageCloseVisible: pageClose && getComputedStyle(pageClose).visibility,
        };
    ''')
    assert close_boxes['headClose']['left'] >= close_boxes['toggle']['left'], close_boxes
    assert close_boxes['headClose']['right'] <= close_boxes['toggle']['right'], close_boxes
    assert close_boxes['pageClose']['left'] >= close_boxes['entry']['left'], close_boxes
    assert close_boxes['pageClose']['right'] <= close_boxes['entry']['right'], close_boxes
    assert close_boxes['pageCloseVisible'] == 'visible', close_boxes


@pytest.mark.browser
def test_plugin_navigation_count_tracks_active_pages(browser):
    driver = browser.driver

    def badges():
        return driver.execute_script('''
            const nav = document.getElementById('plugin-nav-count');
            const rail = document.getElementById('plugin-pages-rail-count');
            return {
              navHidden: nav.hidden,
              navText: nav.textContent,
              railHidden: rail.hidden,
              railText: rail.textContent,
            };
        ''')

    # 初始未打开任何插件页面：分组总数仍展示，但蓝色活跃计数在为 0 时隐藏。
    assert browser.find('.plugin-page-group[data-plugin-namespace="multi"] .plugin-group-count').text == '4'
    assert badges() == {'navHidden': True, 'navText': '', 'railHidden': True, 'railText': ''}

    browser.click('#plugin-links .plugin-link-entry[data-plugin-namespace="single"]')
    browser.wait.until(lambda _: badges() == {
        'navHidden': False, 'navText': '1', 'railHidden': False, 'railText': '1',
    })

    browser.click(
        '#plugin-links .plugin-link-entry[data-plugin-namespace="multi"][data-plugin-path="webui/index.html"]')
    browser.wait.until(lambda _: badges() == {
        'navHidden': False, 'navText': '2', 'railHidden': False, 'railText': '2',
    })

    # 切回主页面后，已保活的插件页面仍计入活跃数量。
    browser.click('#navigation [data-page="dashboard"]')
    browser.wait.until(lambda _: browser.find('#dashboard').is_displayed())
    assert badges() == {'navHidden': False, 'navText': '2', 'railHidden': False, 'railText': '2'}

    driver.execute_script(
        "document.querySelector('#plugin-links .plugin-link-entry[data-plugin-namespace=\"single\"]')"
        ".parentElement.querySelector('.plugin-link-close').click()")
    browser.wait.until(lambda _: badges() == {
        'navHidden': False, 'navText': '1', 'railHidden': False, 'railText': '1',
    })

    browser.click('#plugin-pages-close')
    browser.wait.until(lambda _: badges() == {
        'navHidden': True, 'navText': '', 'railHidden': True, 'railText': '',
    })


@pytest.mark.browser
def test_plugin_navigation_drops_removed_page_frame_when_plugin_stays_loaded(browser):
    driver = browser.driver
    browser.click(
        '#plugin-links .plugin-link-entry[data-plugin-namespace="multi"][data-plugin-path="webui/index.html"]')
    browser.wait.until(lambda _: driver.execute_script(
        'return state.frames.size === 1 && Boolean(state.frame && !state.frame.hidden)'))

    # 插件命名空间仍保留，但移除已打开的子页面后，应销毁对应缓存并归零计数。
    result = driver.execute_script('''
        state.pages = state.pages.filter(
            (page) => !(page.namespace === 'multi' && page.path === 'webui/index.html'));
        renderPluginNavigation();
        const nav = document.getElementById('plugin-nav-count');
        const rail = document.getElementById('plugin-pages-rail-count');
        return {
          frames: state.frames.size,
          navHidden: nav.hidden,
          navText: nav.textContent,
          railHidden: rail.hidden,
          railText: rail.textContent,
        };
    ''')
    assert result == {
        'frames': 0,
        'navHidden': True, 'navText': '',
        'railHidden': True, 'railText': '',
    }, result


@pytest.mark.browser
def test_plugin_page_open_aborts_if_suspended_during_session_check(browser):
    driver = browser.driver
    result = driver.execute_async_script('''
        const done = arguments[arguments.length - 1];
        let releaseSession;
        state.sessionRefresh = new Promise((resolve) => {
          releaseSession = resolve;
        });
        const target = state.pages.find(
            (page) => page.namespace === 'multi' && page.path === 'webui/index.html');
        const keptPlugins = {...state.plugins};
        const keptPages = state.pages.filter(
            (page) => !(page.namespace === 'multi' && page.path === 'webui/index.html'));
        const opening = openPluginPage(target);
        setTimeout(() => {
          suspendPluginPages();
          // 模拟重载完成且命名空间仍保留，但原页面已移除；随后旧会话检查才返回。
          state.plugins = keptPlugins;
          state.pages = keptPages;
          renderPluginNavigation();
          state.sessionRefresh = null;
          releaseSession();
          opening.then(() => {
            const nav = document.getElementById('plugin-nav-count');
            const rail = document.getElementById('plugin-pages-rail-count');
            done({
              frames: state.frames.size,
              navHidden: nav.hidden,
              navText: nav.textContent,
              railHidden: rail.hidden,
              railText: rail.textContent,
            });
          }, (error) => done({error: String(error)}));
        }, 50);
    ''')
    assert result == {
        'frames': 0,
        'navHidden': True, 'navText': '',
        'railHidden': True, 'railText': '',
    }, result


def _seed_plugin_accounts_bots(host):
    bots = []
    for account_id, enable in ((10001, True), (10002, False)):
        bot = OlivOS.API.bot_info_T(
            id=account_id,
            password='fixture-password',
            server_auto=True,
            server_type='websocket',
            host='NONEED',
            port=0,
            access_token='fixture-token',
            platform_sdk='terminal_link',
            platform_platform='terminal',
            platform_model='default',
        )
        bot.enable = enable
        bots.append(bot)
    host.account_path.parent.mkdir(parents=True, exist_ok=True)
    OlivOS.accountAPI.Account.save(str(host.account_path), host, {bot.hash: bot for bot in bots})
    with host.lock:
        host.accounts = {bot.hash: bot for bot in bots}
    return bots[0], bots[1]


@pytest.mark.browser
def test_plugin_accounts_dialog_filters_enabled_and_saves_disabled_account(browser):
    bot_enabled, bot_disabled = _seed_plugin_accounts_bots(browser.host)
    browser.click('[data-page="plugins"]')
    card = '#plugin-rows .plugin-card[data-plugin-namespace="single"]'
    browser.wait.until(lambda _: browser.driver.find_elements('css selector', card))

    # 打开入口 A（插件卡片「分账号」按钮），默认只列出已开启账号。
    browser.click(f'{card} .actions button:nth-last-child(2)')
    browser.wait.until(lambda _: browser.find('#plugin-accounts-dialog').is_displayed())
    rows = browser.driver.execute_script(
        'return [...document.querySelectorAll("#plugin-accounts-list .plugin-accounts-row")]'
        '.map((row) => row.dataset.accountHash)')
    assert rows == [bot_enabled.hash]

    # 点击「显示全部账号」，已停用账号出现且复选框可操作；勾选变更后不丢焦点并成功保存。
    browser.click('#plugin-accounts-show-all')
    browser.wait.until(lambda _: len(browser.driver.find_elements(
        'css selector', '#plugin-accounts-list .plugin-accounts-row')) == 2)
    disabled_input = f'#plugin-accounts-list .plugin-accounts-row[data-account-hash="{bot_disabled.hash}"] input'
    browser.click(disabled_input)
    assert browser.driver.execute_script(
        'return document.activeElement === document.querySelector(arguments[0])',
        disabled_input,
    )
    browser.click('#plugin-accounts-save')
    browser.wait.until(lambda _: not browser.driver.execute_script(
        'return document.getElementById("plugin-accounts-dialog").open'))

    saved = json.loads((browser.host.root / pageAPI.PLUGIN_ACCOUNTS_PATH).read_text(encoding='utf-8'))
    assert saved['plugins']['single']['disabled_accounts'] == [bot_disabled.hash]
    assert '有 1 个账号停用' in browser.text(f'{card} .plugin-accounts-badge')


@pytest.mark.browser
def test_account_plugins_dialog_switches_accounts_and_saves_changes(browser):
    bot_enabled, bot_disabled = _seed_plugin_accounts_bots(browser.host)
    browser.click('[data-page="plugins"]')
    browser.wait.until(lambda _: browser.driver.find_elements('css selector', '#configure-plugins-by-account'))

    # 打开入口 B（工具栏「按账号配置」），默认只列出已开启账号。
    browser.click('#configure-plugins-by-account')
    browser.wait.until(lambda _: browser.find('#account-plugins-dialog').is_displayed())
    accounts = browser.driver.execute_script(
        'return [...document.querySelectorAll("#account-plugins-account-list .account-plugins-account-item")]'
        '.map((item) => item.dataset.accountHash)')
    assert accounts == [bot_enabled.hash]

    # 点击「显示全部账号」后切换到已停用账号，焦点保持在按钮上，再取消勾选插件并保存。
    browser.click('#account-plugins-show-all')
    disabled_btn = (
        f'#account-plugins-account-list .account-plugins-account-item[data-account-hash="{bot_disabled.hash}"]'
    )
    browser.wait.until(lambda _: browser.driver.find_elements('css selector', disabled_btn))
    browser.click(disabled_btn)
    assert browser.driver.execute_script(
        'return document.activeElement === document.querySelector(arguments[0])',
        disabled_btn,
    )
    plugin_input = '#account-plugins-list .plugin-accounts-row[data-plugin-namespace="multi"] input'
    browser.click(plugin_input)
    assert browser.driver.execute_script(
        'return document.activeElement === document.querySelector(arguments[0])',
        plugin_input,
    )
    browser.click('#account-plugins-save')
    browser.wait.until(lambda _: not browser.driver.execute_script(
        'return document.getElementById("account-plugins-dialog").open'))

    saved = json.loads((browser.host.root / pageAPI.PLUGIN_ACCOUNTS_PATH).read_text(encoding='utf-8'))
    assert saved['plugins']['multi']['disabled_accounts'] == [bot_disabled.hash]


@pytest.mark.browser
def test_avant_garde_market_hover_controls_have_no_button_glow(browser):
    from selenium.webdriver.common.action_chains import ActionChains
    from selenium.webdriver.common.by import By

    driver = browser.driver
    driver.execute_script("""
        localStorage.removeItem('olivos.webui.theme');
        localStorage.removeItem('olivos.webui.theme.id');
    """)
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    driver.execute_script("OlivOSThemes.apply('olivos-avant-garde')")
    browser.wait.until(lambda _: driver.execute_script(
        "return document.documentElement.dataset.themeId === 'olivos-avant-garde'"))
    driver.execute_script("""
        const page = document.querySelector('#page-scroll > .page:not([hidden])');
        const wrap = document.createElement('div');
        wrap.id = 'avant-market-hover-probes';
        wrap.style.cssText = 'position:fixed;left:20px;top:40px;z-index:3000;'
          + 'display:flex;gap:8px;background:#fff;padding:8px;';
        for (const cls of [
          'market-card-title-btn',
          'market-dep-link',
          'market-filter-row',
          'market-filter-group-toggle',
        ]) {
          const btn = document.createElement('button');
          btn.type = 'button';
          btn.className = cls;
          btn.id = 'avant-probe-' + cls;
          btn.textContent = cls;
          btn.style.width = '160px';
          btn.style.height = '32px';
          wrap.append(btn);
        }
        page.append(wrap);
    """)
    for cls in (
        'market-card-title-btn',
        'market-dep-link',
        'market-filter-row',
        'market-filter-group-toggle',
    ):
        selector = f'#avant-probe-{cls}'
        ActionChains(driver).move_to_element(driver.find_element(By.CSS_SELECTOR, selector)).perform()
        values = driver.execute_script("""
            const node = document.querySelector(arguments[0]);
            const style = getComputedStyle(node);
            return { shadow: style.boxShadow, background: style.backgroundColor };
        """, selector)
        assert 'rgba(255, 255, 255' not in values['shadow'], (cls, values)
        if cls == 'market-dep-link':
            assert values['background'] == 'rgba(0, 0, 0, 0)', (cls, values)
    driver.execute_script("document.getElementById('avant-market-hover-probes')?.remove()")


@pytest.mark.browser
def test_theme_components_cover_market_opk_metric_dialog_and_metro_states(browser):
    driver = browser.driver
    driver.execute_script("""
        localStorage.removeItem('olivos.webui.theme');
        localStorage.removeItem('olivos.webui.theme.id');
    """)
    driver.refresh()
    browser.wait.until(lambda _: browser.find('#shell').is_displayed())
    driver.execute_script("""
        const page = document.getElementById('page-scroll') || document.body;
        const host = document.createElement('div');
        host.id = 'theme-matrix-probes';
        host.style.cssText = 'position:fixed;left:20px;top:80px;z-index:3000;width:320px;'
          + 'display:flex;flex-direction:column;gap:6px;';
        page.append(host);
        const make = (tag, id, cls, text = '') => {
          const node = document.createElement(tag);
          node.id = id;
          node.className = cls;
          node.textContent = text;
          host.append(node);
          return node;
        };
        make('div', 'probe-opk-normal', 'opk-file-card');
        make('div', 'probe-opk-selected', 'opk-file-card is-selected');
        make('div', 'probe-account-selected', 'account-card is-selected');
        const queued = make('div', 'probe-opk-queued', 'opk-file-card');
        queued.dataset.queued = 'true';
        make('div', 'probe-metric', 'metric-card');
        const chipWrap = document.createElement('div');
        chipWrap.className = 'panel';
        chipWrap.style.padding = '4px';
        host.append(chipWrap);
        const chip = document.createElement('button');
        chip.type = 'button';
        chip.id = 'probe-empty-chip';
        chip.className = 'market-category-chip is-empty';
        chip.textContent = '空';
        chipWrap.append(chip);
        make('div', 'probe-perf-active', 'performance-category active', '概览');
        make('div', 'probe-terminal-list', 'terminal-drawer-list');
        const terminal = document.createElement('button');
        terminal.type = 'button';
        terminal.id = 'probe-terminal-selected';
        terminal.setAttribute('aria-selected', 'true');
        terminal.textContent = '终端';
        document.getElementById('probe-terminal-list').append(terminal);
        const accent = document.createElement('span');
        accent.id = 'probe-accent-color';
        accent.style.color = 'var(--accent)';
        const panel = document.createElement('span');
        panel.id = 'probe-panel-color';
        panel.style.backgroundColor = 'var(--panel)';
        host.append(accent, panel);
        const link = document.createElement('button');
        link.type = 'button';
        link.id = 'probe-plugin-active';
        link.className = 'plugin-link-entry active';
        link.textContent = 'active';
        const pluginLinks = document.getElementById('plugin-links');
        if (pluginLinks) pluginLinks.append(link);
    """)
    themes = (
        'classic', 'olivos-avant-garde', 'fluent', 'olivos-tech',
        'olivos-neo-brutalism', 'dashboard', 'console', 'dense-ai',
        'dense-ai-plus', 'tactical-terminal', 'prts', 'metro',
        'golden-strawberry', 'delicious-fruit', 'lanota', 'arcaea',
    )
    try:
        for theme_id in themes:
            driver.execute_script('OlivOSThemes.apply(arguments[0])', theme_id)
            browser.wait.until(lambda _, target=theme_id: driver.execute_script(
                "return document.documentElement.dataset.themeId === arguments[0]", target))
            driver.execute_async_script('const done = arguments[0]; setTimeout(done, 250);')
            values = driver.execute_script("""
                const styleOf = (selector, pseudo = null) => {
                  const node = document.querySelector(selector);
                  return node ? getComputedStyle(node, pseudo) : null;
                };
                const pick = (style) => style ? {
                  bg: style.backgroundColor,
                  border: style.borderTopColor,
                  borderStyle: style.borderTopStyle,
                  shadow: style.boxShadow,
                  radius: style.borderTopLeftRadius,
                } : null;
                const before = (selector) => {
                  const style = styleOf(selector, '::before');
                  return style ? { width: style.width, bg: style.backgroundColor } : null;
                };
                const settingsDialog = styleOf('#plugin-market-settings-dialog');
                const oldDialog = styleOf('#account-info-dialog');
                const rgba = (value) => {
                  const parts = value.match(/[0-9.]+/g).map(Number);
                  const scale = value.startsWith('color(srgb') ? 255 : 1;
                  const alpha = parts.length > 3 ? parts[3] : 1;
                  return [parts[0] * scale, parts[1] * scale, parts[2] * scale, alpha];
                };
                const blend = (front, back) => [0, 1, 2].map((index) => (
                  front[index] * front[3] + back[index] * (1 - front[3])
                ));
                const luminanceRgb = (rgb) => {
                  const [r, g, b] = rgb.map((part) => {
                    const c = part / 255;
                    return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
                  });
                  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
                };
                const contrastRgb = (foreground, background) => {
                  const first = luminanceRgb(foreground);
                  const second = luminanceRgb(background);
                  return (Math.max(first, second) + 0.05) / (Math.min(first, second) + 0.05);
                };
                const chipStyle = styleOf('#probe-empty-chip');
                const chipElement = document.getElementById('probe-empty-chip');
                const chipBg = blend(
                  rgba(chipStyle.backgroundColor),
                  rgba(getComputedStyle(chipElement.parentElement).backgroundColor),
                );
                return {
                  accent: styleOf('#probe-accent-color').color,
                  emptyChip: {
                    opacity: chipStyle.opacity,
                    color: chipStyle.color,
                    bg: chipStyle.backgroundColor,
                    contrast: contrastRgb(rgba(chipStyle.color).slice(0, 3), chipBg),
                  },
                  panelBg: styleOf('#probe-panel-color').backgroundColor,
                  opkNormal: pick(styleOf('#probe-opk-normal')),
                  opkSelected: pick(styleOf('#probe-opk-selected')),
                  accountSelected: pick(styleOf('#probe-account-selected')),
                  opkQueued: pick(styleOf('#probe-opk-queued')),
                  metric: pick(styleOf('#probe-metric')),
                  perfActive: pick(styleOf('#probe-perf-active')),
                  perfBefore: before('#probe-perf-active'),
                  terminalSelected: pick(styleOf('#probe-terminal-selected')),
                  terminalBefore: before('#probe-terminal-selected'),
                  pluginActive: pick(styleOf('#probe-plugin-active')),
                  pluginBefore: before('#probe-plugin-active'),
                  settingsDialog: {
                    bg: settingsDialog.backgroundColor,
                    border: settingsDialog.borderTopColor,
                    shadow: settingsDialog.boxShadow,
                  },
                  oldDialog: {
                    bg: oldDialog.backgroundColor,
                    border: oldDialog.borderTopColor,
                    shadow: oldDialog.boxShadow,
                  },
                };
            """)
            opk_selected_changed = any(
                values['opkSelected'][key] != values['opkNormal'][key]
                for key in ('bg', 'border', 'shadow')
            )
            assert opk_selected_changed, (theme_id, values['opkNormal'], values['opkSelected'])
            if theme_id == 'olivos-neo-brutalism':
                assert 'inset' in values['opkSelected']['shadow'], (theme_id, values['opkSelected'])
            else:
                assert values['opkSelected']['bg'] == values['accountSelected']['bg'], (theme_id, values)
                assert 'inset' not in values['opkSelected']['shadow'], (theme_id, values['opkSelected'])
            assert values['opkQueued']['borderStyle'] == 'dashed', (theme_id, values['opkQueued'])
            assert values['emptyChip']['opacity'] == '1', (theme_id, values['emptyChip'])
            assert values['emptyChip']['contrast'] >= 4.5, (theme_id, values['emptyChip'])
            if theme_id in ('classic', 'fluent', 'dashboard', 'metro'):
                assert values['opkSelected']['border'] == values['accent'], (theme_id, values)
            if theme_id in ('fluent', 'dashboard', 'olivos-neo-brutalism', 'olivos-tech'):
                assert values['metric']['shadow'] != 'none', (theme_id, values['metric'])
            if theme_id == 'olivos-neo-brutalism':
                assert '3px 3px 0px' in values['metric']['shadow'], values['metric']
            if theme_id in ('console', 'metro'):
                assert values['metric']['bg'] == values['panelBg'], (theme_id, values['metric'])
                assert values['metric']['shadow'] == 'none', (theme_id, values['metric'])
            if theme_id == 'metro':
                assert values['metric']['radius'] == '0px', values['metric']
                for key in ('perfActive', 'terminalSelected', 'pluginActive'):
                    assert values[key]['bg'] != 'rgba(0, 0, 0, 0)', (theme_id, key, values[key])
                for key in ('perfBefore', 'terminalBefore', 'pluginBefore'):
                    assert values[key]['width'] != '0px', (theme_id, key, values[key])
            assert values['settingsDialog'] == values['oldDialog'], (theme_id, values)
    finally:
        driver.execute_script("""
            document.getElementById('theme-matrix-probes')?.remove();
            document.getElementById('probe-plugin-active')?.remove();
        """)


@pytest.mark.browser
@pytest.mark.parametrize('existing_name, expected', [('Foo.opk', 'sub'), ('Foo-old.opk', '')])
def test_opk_batch_keep_dir_defaults_to_overwrite_else_first(browser, existing_name, expected):
    driver = browser.driver
    browser.open_sidebar()
    browser.click('[data-page="plugins"]')
    browser.wait.until(lambda _: driver.execute_script("return state.page === 'plugins'"))
    browser.wait.until(lambda _: driver.execute_script("return !!state.opk.inventory"))
    try:
        driver.execute_script("""
            const existingName = arguments[0];
            state.opk.uploads.clear();
            state.opk.inventory = {
              folders: [{ path: '' }, { path: 'sub' }],
              opks: [{
                namespace: 'Foo', parent_dir: 'sub', path: 'sub/' + existingName,
                filename: existingName, version: '0.9', svn: 1, name: 'Foo',
              }],
            };
            state.opk.uploads.set('up-demo', {
              target: '',
              summary: {
                upload_id: 'up-demo', filename: 'Foo.opk', name: 'Foo', namespace: 'Foo',
                version: '1.0', svn: 1, source: 'local', target_dir: '',
                warnings: [], validation_errors: [], binary_warnings: [], existing_opks: [],
              },
            });
            renderOpkBatch();
        """, existing_name)
        result = driver.execute_script("""
            const radios = [...document.querySelectorAll(
              '#plugin-batch-dialog .opk-batch-placements input[type="radio"]')];
            return {
              values: radios.map((radio) => radio.value),
              checked: radios.filter((radio) => radio.checked).map((radio) => radio.value),
            };
        """)
        assert result['values'] == ['', 'sub'], result
        assert result['checked'] == [expected], result
        assert driver.execute_script("return state.opk.uploads.get('up-demo').keep === arguments[0]",
                                     expected)
    finally:
        driver.execute_script("""
            state.opk.uploads.clear();
            state.opk.inventory = null;
            if (typeof renderOpkBatch === 'function') renderOpkBatch();
        """)


@pytest.mark.browser
def test_reload_buttons_show_reloading_on_every_page(browser):
    driver = browser.driver
    browser.open_sidebar()
    browser.click('[data-page="plugins"]')
    browser.wait.until(lambda _: driver.execute_script("return state.page === 'plugins'"))
    browser.wait.until(lambda _: driver.execute_script("return !!state.opk.inventory"))
    ids = ['reload-plugins', 'dashboard-reload-plugins', 'reload-plugin-files', 'plugin-files-reload']

    def snapshot():
        return driver.execute_script("""
            return arguments[0].map((id) => {
              const node = document.getElementById(id);
              return { id, disabled: node.disabled, text: node.textContent, busy: node.getAttribute('aria-busy') };
            });
        """, ids)

    before = snapshot()
    assert [node['text'] for node in before] == ['重载插件', '重载插件', '立即重载插件', '重载插件']
    assert all(not node['disabled'] and node['busy'] == 'false' for node in before), before
    try:
        driver.execute_script("""
            window.__origApi = window.api;
            window.api = () => new Promise(() => {});
            state.opk.inventory = { reload_required: true };
            document.getElementById('plugin-files-pending').hidden = false;
            renderMarketAlertBanner();
        """)
        assert driver.execute_script("return !!document.getElementById('market-reload-plugins')")
        driver.execute_script("applyPluginTabUi('files')")
        # 走真实按钮触发的 runAction 路径（api 挂起，不会完成）。
        browser.click('#reload-plugin-files')
        browser.wait.until(lambda _: driver.execute_script("return Boolean(state.actions.reload)"))
        busy = snapshot()
        assert all(node['disabled'] and node['text'] == '正在重载插件…' and node['busy'] == 'true'
                   for node in busy), busy
        assert driver.execute_script("""
            const node = document.getElementById('market-reload-plugins');
            return node.disabled && node.textContent === '正在重载插件…' && node.getAttribute('aria-busy') === 'true';
        """)
        browser.click('[data-page="dashboard"]')
        browser.wait.until(lambda _: driver.execute_script("return state.page === 'dashboard'"))
        assert driver.execute_script("""
            const node = document.getElementById('dashboard-reload-plugins');
            return node.disabled && node.textContent === '正在重载插件…' && node.getAttribute('aria-busy') === 'true';
        """)
    finally:
        driver.execute_script("""
            clearAction('reload');
            window.api = window.__origApi;
            state.opk.inventory = null;
            if (typeof renderMarketAlertBanner === 'function') renderMarketAlertBanner();
        """)
    after = snapshot()
    assert [node['text'] for node in after] == ['重载插件', '重载插件', '立即重载插件', '重载插件']
    assert all(not node['disabled'] and node['busy'] == 'false' for node in after), after


@pytest.mark.browser
def test_plugin_tab_indicator_slides_instead_of_snapping(browser):
    driver = browser.driver
    driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
        'features': [{'name': 'prefers-reduced-motion', 'value': 'no-preference'}]})
    browser.open_sidebar()
    browser.click('[data-page="plugins"]')
    browser.wait.until(lambda _: driver.execute_script("return state.page === 'plugins'"))
    browser.wait.until(lambda _: driver.execute_script(
        "return document.querySelector('.plugin-tabs').classList.contains('has-seg-indicator')"))
    time.sleep(0.35)

    def indicator():
        return driver.execute_script("""
            const group = document.querySelector('.plugin-tabs');
            const matrix = new DOMMatrixReadOnly(getComputedStyle(group, '::before').transform);
            return { x: matrix.m41, styleX: parseFloat(group.style.getPropertyValue('--seg-x')) };
        """)

    for tab_id in ('manage-plugin-files', 'plugin-tab-market', 'plugin-tab-loaded', 'plugin-tab-market'):
        start = indicator()['x']
        driver.execute_script("""
            const group = document.querySelector('.plugin-tabs');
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
            window.__tabSlideProbe = {
              state: probeState,
              cleanup() {
                for (const [name, handler] of listeners) group.removeEventListener(name, handler);
                delete group.classList.add;
                delete window.__tabSlideProbe;
              },
            };
        """)
        try:
            browser.click('#' + tab_id)
            target = driver.execute_script(
                "return document.querySelector('.plugin-tabs button.active').offsetLeft")
            browser.wait.until(lambda _: abs(indicator()['x'] - target) < 1)
            end = indicator()
            probe = driver.execute_script("return window.__tabSlideProbe.state")
        finally:
            driver.execute_script("if (window.__tabSlideProbe) window.__tabSlideProbe.cleanup()")
        assert abs(end['styleX'] - target) < 1 and abs(end['x'] - target) < 1, (tab_id, end, target)
        if abs(target - start) > 4:
            # 改用 transition 事件与 seg-no-anim 拦截替代固定 20ms 采样，避免慢速 CI 下
            # 尚未出帧（mid == start）或已超过 95%/到达终点造成假失败。
            assert not probe['snapped'], (tab_id, start, target, probe)
            assert probe['cancels'] == 0, (tab_id, start, target, probe)
            assert probe['runs'] > 0 or probe['starts'] > 0 or probe['ends'] > 0, (tab_id, start, target, probe)


@pytest.mark.browser
def test_opk_batch_keep_dir_default_matches_casefold_existing_name(browser):
    driver = browser.driver
    browser.open_sidebar()
    browser.click('[data-page="plugins"]')
    browser.wait.until(lambda _: driver.execute_script("return state.page === 'plugins'"))
    browser.wait.until(lambda _: driver.execute_script("return !!state.opk.inventory"))
    try:
        driver.execute_script("""
            state.opk.uploads.clear();
            state.opk.inventory = {
              folders: [{ path: '' }, { path: 'sub' }],
              opks: [{
                namespace: 'Straße', parent_dir: 'sub', path: 'sub/STRASSE.opk',
                filename: 'STRASSE.opk', version: '0.9', svn: 1, name: 'Straße',
              }],
            };
            state.opk.uploads.set('up-unicode', {
              target: '',
              summary: {
                upload_id: 'up-unicode', filename: 'Straße.opk', name: 'Straße',
                namespace: 'Straße', version: '1.0', svn: 1, source: 'local', target_dir: '',
                warnings: [], validation_errors: [], binary_warnings: [], existing_opks: [],
              },
            });
            renderOpkBatch();
        """)
        result = driver.execute_script("""
            const radios = [...document.querySelectorAll(
              '#plugin-batch-dialog .opk-batch-placements input[type="radio"]')];
            return {
              values: radios.map((radio) => radio.value),
              checked: radios.filter((radio) => radio.checked).map((radio) => radio.value),
              keep: state.opk.uploads.get('up-unicode').keep,
            };
        """)
        assert result['values'] == ['', 'sub'], result
        assert result['checked'] == ['sub'] and result['keep'] == 'sub', result
    finally:
        driver.execute_script("""
            state.opk.uploads.clear();
            state.opk.inventory = null;
            if (typeof renderOpkBatch === 'function') renderOpkBatch();
        """)


@pytest.mark.browser
def test_golden_strawberry_theme_light_dark_sprites_animations_and_unmount(browser):
    driver = browser.driver
    driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
        'features': [{'name': 'prefers-reduced-motion', 'value': 'no-preference'}],
    })
    try:
        driver.execute_script("OlivOSThemes.apply('golden-strawberry'); OlivOSThemes.setMode('light');")
        browser.wait.until(lambda _: driver.execute_script(
            "return document.documentElement.dataset.themeId === 'golden-strawberry'"
            " && document.documentElement.dataset.theme === 'light'"))
        browser.click('[data-page="dashboard"]')
        browser.wait.until(lambda _: driver.execute_script(
            "return state.page === 'dashboard'"
            " && document.querySelectorAll('#status-cards .gs-card-berry').length >= 4"))

        light = driver.execute_script("""
            const headerAfter = getComputedStyle(document.querySelector('#shell > main > header'), '::after');
            const atmo = document.querySelector('.gs-atmosphere');
            const svgs = [...document.querySelectorAll('.gs-berry-svg')];
            const cardBerries = [...document.querySelectorAll('#status-cards .gs-card-berry')];
            return {
              bg: getComputedStyle(document.body).backgroundColor,
              toggleDisabled: document.querySelector('#sidebar [data-theme-toggle]').disabled,
              prismHeight: headerAfter.height,
              prismAnim: headerAfter.animationName,
              atmoPointer: atmo ? getComputedStyle(atmo).pointerEvents : '',
              atmoOverflow: atmo ? getComputedStyle(atmo).overflow : '',
              hasHero: Boolean(document.querySelector('.gs-dashboard-hero')),
              cardBerries: cardBerries.map((node) => node.dataset.gsBerry),
              crispAll: svgs.length >= 6 && svgs.every((svg) => svg.getAttribute('shape-rendering') === 'crispEdges'),
              viewBoxes: [...new Set(svgs.map((svg) => svg.getAttribute('viewBox')))].sort(),
              connectionState: document.getElementById('connection')?.dataset.gsState || '',
              overflow: document.documentElement.scrollWidth - window.innerWidth,
            };
        """)
        assert light['bg'] == 'rgb(250, 250, 250)', light
        assert light['toggleDisabled'] is False, light
        assert light['prismHeight'] == '2px' and light['prismAnim'] == 'gs-prism-flow', light
        assert light['atmoPointer'] == 'none' and light['atmoOverflow'] == 'hidden', light
        assert light['hasHero'] is False, light
        assert light['cardBerries'] == ['platinum', 'golden', 'silver', 'rainbow'], light
        assert light['crispAll'] is True, light
        assert light['viewBoxes'] == ['0 0 18 16', '0 0 18 21', '0 0 20 18'], light
        assert light['connectionState'] in ('connected', 'sync', 'offline'), light
        assert light['overflow'] <= 1, light

        # 验证右上角已无暂停动效按钮、状态胶囊居中、呼吸光圈同心、彩虹草莓光晕紧凑且含 4 角色多动作背景
        polish = driver.execute_script("""
            const conn = document.getElementById('connection');
            const rb = document.querySelector('#status-cards .gs-card-berry[data-gs-berry="rainbow"]');
            const cast = [...document.querySelectorAll('.gs-cast-item')];
            const cs = getComputedStyle(conn);
            const dot = getComputedStyle(conn, '::before');
            const ring = getComputedStyle(conn, '::after');
            const rbBefore = getComputedStyle(rb, '::before');
            const rbStyle = getComputedStyle(rb);
            const padLeft = parseFloat(cs.paddingLeft);
            const dotW = parseFloat(dot.width);
            const ringLeft = parseFloat(ring.left);
            return {
              hasMotionToggle: Boolean(document.querySelector('.gs-motion-toggle, .gs-header-hud')),
              connCenter: ['flex', 'inline-flex'].includes(cs.display)
                && cs.alignItems === 'center' && cs.justifyContent === 'center',
              ringBoxSizing: ring.boxSizing,
              ringCenterDelta: Math.abs(ringLeft - (padLeft + dotW / 2)),
              ringHeight: ring.height,
              dotHeight: dot.height,
              rainbowAura: rbBefore.backgroundImage.includes('conic-gradient'),
              rainbowAuraW: parseFloat(rbBefore.width),
              rainbowShadow: rbStyle.boxShadow,
              castChars: [...new Set(cast.map((n) => n.dataset.gsChar))].sort(),
              castPoseCount: new Set(cast.map((n) => n.dataset.gsPose)).size,
              castImgsReady: cast.length >= 16 && cast.every((n) => {
                const img = n.querySelector('img');
                return Boolean(img && img.src.startsWith('data:image/png;base64,'));
              }),
            };
        """)
        assert polish['hasMotionToggle'] is False, polish
        assert polish['connCenter'] is True, polish
        assert polish['ringBoxSizing'] == 'border-box', polish
        assert polish['ringCenterDelta'] <= 0.5 and polish['ringHeight'] == polish['dotHeight'], polish
        assert polish['rainbowAura'] is True and polish['rainbowAuraW'] <= 24, polish
        assert polish['rainbowShadow'] == 'none', polish
        assert polish['castChars'] == ['badeline', 'granny', 'madeline', 'theo'], polish
        assert polish['castPoseCount'] >= 16 and polish['castImgsReady'] is True, polish

        # 验证 info 与 warn 在浅/深色模式下色相清晰分离（T22 紫 vs 暖橙黄）
        gs_info_warn_light = driver.execute_script("""
            const root = getComputedStyle(document.documentElement);
            return {
              info: root.getPropertyValue('--gs-info').trim(),
              warn: root.getPropertyValue('--log-level-warn').trim(),
              toastWarn: root.getPropertyValue('--toast-warning').trim(),
            };
        """)
        assert gs_info_warn_light == {'info': '#8f2ce0', 'warn': '#c2410c', 'toastWarn': '#c2410c'}, gs_info_warn_light

        # 切到深色模式并验证动画帧推进（金草莓 + 在线卡彩虹草莓）与 #status-cards 刷新重挂
        driver.execute_script("OlivOSThemes.setMode('dark');")
        browser.wait.until(lambda _: driver.execute_script(
            "return document.documentElement.dataset.theme === 'dark'"))
        assert driver.execute_script("return getComputedStyle(document.body).backgroundColor") == 'rgb(10, 10, 10)'
        gs_info_warn_dark = driver.execute_script("""
            const root = getComputedStyle(document.documentElement);
            return {
              info: root.getPropertyValue('--gs-info').trim(),
              warn: root.getPropertyValue('--log-level-warn').trim(),
              toastWarn: root.getPropertyValue('--toast-warning').trim(),
            };
        """)
        assert gs_info_warn_dark == {'info': '#bd60ff', 'warn': '#f59e0b', 'toastWarn': '#f59e0b'}, gs_info_warn_dark

        initial_d = driver.execute_script(
            "return document.querySelector('.gs-header-berry .gs-berry-svg path')?.getAttribute('d') || ''")
        browser.wait.until(lambda _: driver.execute_script(
            "return (document.querySelector('.gs-header-berry .gs-berry-svg path')?.getAttribute('d') || '')"
            " !== arguments[0]", initial_d))

        rainbow_initial = driver.execute_script("""
            const svg = document.querySelector('#status-cards .gs-card-berry[data-gs-berry="rainbow"] .gs-berry-svg');
            return svg ? [...svg.querySelectorAll('path')].map((p) => p.getAttribute('d') || '').join('|') : '';
        """)
        browser.wait.until(lambda _: driver.execute_script("""
            const svg = document.querySelector('#status-cards .gs-card-berry[data-gs-berry="rainbow"] .gs-berry-svg');
            const now = svg ? [...svg.querySelectorAll('path')].map((p) => p.getAttribute('d') || '').join('|') : '';
            return Boolean(now) && now !== arguments[0];
        """, rainbow_initial))

        # 重复刷新 #status-cards，验证断开节点清理且卡片草莓重新挂载无残留
        driver.execute_script("""
            const host = document.getElementById('status-cards');
            const clones = [...host.children].map((node) => {
              const copy = node.cloneNode(true);
              copy.querySelectorAll('.gs-card-berry').forEach((badge) => badge.remove());
              return copy;
            });
            host.replaceChildren(...clones);
        """)
        browser.wait.until(lambda _: driver.execute_script(
            "return document.querySelectorAll('#status-cards .gs-card-berry').length === 4"))

        # 插件页 iframe 保持全宽，不混入任何破坏布局的装饰
        browser.select()
        driver.switch_to.default_content()
        iframe_ok = driver.execute_script("""
            const frame = document.querySelector('#plugin-frame-container iframe:not([hidden])');
            const scroll = document.getElementById('page-scroll');
            const fr = frame.getBoundingClientRect();
            const sr = scroll.getBoundingClientRect();
            const style = getComputedStyle(scroll);
            return Math.abs((fr.left - sr.left) - parseFloat(style.paddingLeft)) <= 1
              && Math.abs((sr.right - fr.right) - parseFloat(style.paddingRight)) <= 1;
        """)
        assert iframe_ok is True

        # 切回经典主题：100% 干净卸载
        driver.execute_script("OlivOSThemes.apply('classic')")
        browser.wait.until(lambda _: driver.execute_script(
            "return document.documentElement.dataset.themeId === 'classic'"))
        leftovers = driver.execute_script("""
            return {
              nodes: document.querySelectorAll(
                '.gs-atmosphere, .gs-cast-layer, .gs-sparkle-layer, .gs-header-berry, .gs-header-hud,'
                + ' .gs-brand-berry, .gs-login-berry, .gs-dashboard-hero, .gs-card-berry'
              ).length,
              bodyMotion: document.body.dataset.gsMotion || '',
              connState: document.getElementById('connection')?.dataset.gsState || '',
            };
        """)
        assert leftovers == {'nodes': 0, 'bodyMotion': '', 'connState': ''}, leftovers
    finally:
        driver.switch_to.default_content()
        driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {'features': []})
        driver.execute_script("OlivOSI18N.setLanguage('zh-CN'); OlivOSThemes.apply('classic');")


@pytest.mark.browser
def test_delicious_fruit_theme_light_dark_sprites_animations_and_unmount(browser):
    driver = browser.driver
    driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
        'features': [{'name': 'prefers-reduced-motion', 'value': 'no-preference'}],
    })
    try:
        driver.execute_script("OlivOSThemes.apply('delicious-fruit'); OlivOSThemes.setMode('light');")
        browser.wait.until(lambda _: driver.execute_script(
            "return document.documentElement.dataset.themeId === 'delicious-fruit'"
            " && document.documentElement.dataset.theme === 'light'"))
        browser.click('[data-page="dashboard"]')
        browser.wait.until(lambda _: driver.execute_script(
            "return state.page === 'dashboard'"
            " && document.querySelectorAll('#status-cards .df-rating-verdict').length >= 3"))

        light = driver.execute_script("""
            const header = getComputedStyle(document.querySelector('#shell > main > header'));
            const atmo = document.querySelector('.df-atmosphere');
            const appleSvg = document.querySelector('.df-header-apple svg');
            const groups = appleSvg ? [...appleSvg.querySelectorAll('g')] : [];
            const cardBgs = [...document.querySelectorAll('#status-cards .card')]
              .map((card) => getComputedStyle(card).backgroundColor);
            return {
              bg: getComputedStyle(document.body).backgroundColor,
              toggleDisabled: document.querySelector('#sidebar [data-theme-toggle]').disabled,
              headerBorderStyle: header.borderBottomStyle,
              headerBorderWidth: header.borderBottomWidth,
              removedChromeCount: document.querySelectorAll('.df-skin-tag, .df-fx-toggle').length,
              footerText: document.querySelector('#dashboard .df-page-footer')?.textContent?.trim() || '',
              footerChildren: document.querySelectorAll('#dashboard .df-page-footer > *').length,
              atmoPointer: atmo ? getComputedStyle(atmo).pointerEvents : '',
              atmoOverflow: atmo ? getComputedStyle(atmo).overflow : '',
              moteCount: document.querySelectorAll('.df-atmo-mote').length,
              appleViewBox: appleSvg?.getAttribute('viewBox') || '',
              appleCrisp: appleSvg?.getAttribute('shape-rendering') || '',
              frameRectCounts: groups.map((group) => group.querySelectorAll('rect').length),
              distinctCardColors: new Set(cardBgs).size,
              verdictCount: document.querySelectorAll('#status-cards .df-rating-verdict').length,
              overflow: document.documentElement.scrollWidth - window.innerWidth,
            };
        """)
        assert light['bg'] == 'rgb(240, 240, 240)', light
        assert light['toggleDisabled'] is False, light
        assert light['headerBorderStyle'] == 'double' and light['headerBorderWidth'] == '6px', light
        assert light['removedChromeCount'] == 0, light
        assert light['footerText'] == '美味水果' and light['footerChildren'] == 1, light
        assert light['atmoPointer'] == 'none' and light['atmoOverflow'] == 'hidden', light
        assert light['moteCount'] >= 5, light
        assert light['appleViewBox'] == '0 0 21 24' and light['appleCrisp'] == 'crispEdges', light
        assert light['frameRectCounts'] == [112, 111], light
        assert light['distinctCardColors'] >= 3, light
        assert light['verdictCount'] >= 2, light
        assert light['overflow'] <= 1, light

        df_conn = driver.execute_script("""
            const cs = getComputedStyle(document.getElementById('connection'));
            return {
              display: cs.display,
              align: cs.alignItems,
              justify: cs.justifyContent,
              lineHeight: cs.lineHeight,
            };
        """)
        assert df_conn['display'] in ('flex', 'inline-flex'), df_conn
        assert df_conn['align'] == 'center' and df_conn['justify'] == 'center', df_conn

        df_info_warn_light = driver.execute_script("""
            const root = getComputedStyle(document.documentElement);
            return {
              info: root.getPropertyValue('--df-info').trim(),
              warn: root.getPropertyValue('--log-level-warn').trim(),
              toastWarn: root.getPropertyValue('--toast-warning').trim(),
            };
        """)
        assert df_info_warn_light == {'info': '#893a1a', 'warn': '#8a5a00', 'toastWarn': '#8a5a00'}, df_info_warn_light

        # 贴墙藤蔓和三色水都使用单格图块，背景动画不应拉伸它们。
        browser.wait.until(lambda _: driver.execute_script("""
            const tiles = document.querySelectorAll(
              '.df-atmosphere :is([data-df-kind="vine"], [data-df-kind="water"]) img');
            return tiles.length > 0 && [...tiles].every(img => img.complete
              && img.naturalWidth === 32 && img.naturalHeight === 32
              && img.clientWidth === img.naturalWidth && img.clientHeight === img.naturalHeight);
        """))
        scene_info = driver.execute_script("""
            const motes = [...document.querySelectorAll('.df-atmosphere .df-atmo-mote')];
            const kids = motes.filter((m) => m.dataset.dfKind === 'kid');
            const saves = motes.filter((m) => m.dataset.dfKind === 'save');
            const vines = motes.filter(m => m.dataset.dfKind === 'vine');
            const water = motes.filter(m => m.dataset.dfKind === 'water');
            const swatch = document.createElement('canvas');
            swatch.width = water.length;
            swatch.height = 1;
            const ctx = swatch.getContext('2d');
            water.forEach((m, i) => ctx.drawImage(m.querySelector('img'), i, 0, 1, 1));
            const rgba = ctx.getImageData(0, 0, water.length, 1).data;
            // 直接测量原图的非透明范围，避免两种朝向复用同一张图或被二次翻转。
            swatch.width = swatch.height = 32;
            const vineBounds = Object.fromEntries(vines.map(m => {
              const img = m.querySelector('img');
              ctx.clearRect(0, 0, 32, 32);
              ctx.drawImage(img, 0, 0);
              const pixels = ctx.getImageData(0, 0, 32, 32).data;
              let left = 32, right = -1;
              for (let i = 3; i < pixels.length; i += 4) {
                if (!pixels[i]) continue;
                const x = Math.floor(i / 4) % 32;
                left = Math.min(left, x);
                right = Math.max(right, x);
              }
              return [m.dataset.dfPose, [left, right, getComputedStyle(img).transform]];
            }));
            return {
              kinds: [...new Set(motes.map((m) => m.dataset.dfKind))].sort(),
              kidPoses: new Set(kids.map((m) => m.dataset.dfPose)).size,
              savePoses: [...new Set(saves.map((m) => m.dataset.dfPose))].sort(),
              vineBounds,
              waterColors: Object.fromEntries(water.map((m, i) => [
                m.dataset.dfPose, Array.from(rgba.subarray(i * 4, i * 4 + 4)),
              ])),
              imgCount: motes.filter((m) => m.querySelector('img[src^="data:image/png;base64,"]')).length,
              hasSparkLayer: Boolean(document.querySelector('.df-spark-layer')),
            };
        """)
        assert scene_info['kinds'] == [
            'apple', 'brick', 'cloud', 'kid', 'save', 'spike', 'tree', 'vine', 'water',
        ], scene_info
        assert scene_info['kidPoses'] >= 5 and scene_info['imgCount'] >= 22, scene_info
        assert scene_info['savePoses'] == ['save_green', 'save_red'], scene_info
        assert scene_info['vineBounds'] == {
            'walljump_l': [18, 31, 'none'], 'walljump_r': [0, 13, 'none'],
        }, scene_info
        # Canvas 预乘透明度再还原时，RGB 通道可能有 1 级舍入误差。
        assert scene_info['waterColors']['water'] == pytest.approx([64, 64, 255, 185], abs=1)
        assert scene_info['waterColors']['water2'] == pytest.approx([63, 153, 255, 185], abs=1)
        assert scene_info['waterColors']['water3'] == pytest.approx([128, 128, 128, 185], abs=1)
        assert scene_info['hasSparkLayer'] is False, scene_info

        # 验证切入设置页期间反代提示框不会被向下起始过渡抵消上浮动画
        proxy_motion = driver.execute_script("""
            const page = document.getElementById('settings');
            const notice = document.getElementById('settings-proxy-banner');
            const prevHidden = notice.hidden;
            page.classList.add('is-entering');
            notice.hidden = false;
            const tr = getComputedStyle(notice).transitionProperty;
            page.classList.remove('is-entering');
            notice.hidden = prevHidden;
            return tr;
        """)
        assert proxy_motion == 'none', proxy_motion

        # 验证 #page-scroll 未建立层叠上下文陷阱，且 header/login 层级正确
        stacking = driver.execute_script("""
            return {
              pageScrollZ: getComputedStyle(document.getElementById('page-scroll')).zIndex,
              headerZ: getComputedStyle(document.querySelector('#shell > main > header')).zIndex,
              loginZ: getComputedStyle(document.getElementById('login')).zIndex,
            };
        """)
        assert stacking == {'pageScrollZ': 'auto', 'headerZ': '9', 'loginZ': '1'}, stacking

        # 验证中文在线卡片评语不含英文前缀，英文模式仍保留英文评语
        online_zh = driver.execute_script(
            "return document.querySelector('#status-cards .card:nth-child(4) .df-rating-verdict')?.textContent || ''")
        assert online_zh in ('全线在线', '稳定在线', '待机观察'), online_zh

        # 验证语言切换同步更新顶栏苹果 tooltip、精简页脚文本与在线卡英文评语
        driver.execute_script("OlivOSI18N.setLanguage('en-US')")
        browser.wait.until(lambda _: driver.execute_script(
            "const el = document.querySelector('#status-cards .card:nth-child(4) .df-rating-verdict');"
            "const v = el?.textContent || '';"
            "const ft = document.querySelector('#dashboard .df-page-footer')?.textContent?.trim() || '';"
            "return (document.querySelector('.df-header-apple')?.title || '').includes('Delicious Fruit')"
            " && ft === 'Delicious Fruit'"
            " && ['Brilliant!', 'Good Run', 'Standby'].includes(v);"))
        driver.execute_script("OlivOSI18N.setLanguage('zh-CN')")
        browser.wait.until(lambda _: driver.execute_script(
            "return (document.querySelector('.df-header-apple')?.title || '').includes('美味水果')"
            " && (document.querySelector('#dashboard .df-page-footer')?.textContent?.trim() || '') === '美味水果'"))

        # 1:1 苹果双帧动画自动切换（300ms 周期）
        browser.wait.until(lambda _: driver.execute_script(
            "const groups = [...document.querySelectorAll('.df-header-apple svg g')];"
            "return groups.length === 2 && groups[0].hasAttribute('hidden') && !groups[1].hasAttribute('hidden');"))

        # 切换到 Halloween 深色皮肤 + 点击红苹果触发 IWBTG 原版 Kid #ff0000 像素血喷溅
        driver.execute_script("OlivOSThemes.setMode('dark');")
        browser.wait.until(lambda _: driver.execute_script(
            "return document.documentElement.dataset.theme === 'dark'"))
        assert driver.execute_script("return getComputedStyle(document.body).backgroundColor") == 'rgb(41, 41, 41)'
        assert driver.execute_script(
            "return getComputedStyle(document.querySelector('.df-atmo-ember')).display") != 'none'
        df_info_warn_dark = driver.execute_script("""
            const root = getComputedStyle(document.documentElement);
            return {
              info: root.getPropertyValue('--df-info').trim(),
              warn: root.getPropertyValue('--log-level-warn').trim(),
              toastWarn: root.getPropertyValue('--toast-warning').trim(),
            };
        """)
        assert df_info_warn_dark == {'info': '#e59d70', 'warn': '#ffd43b', 'toastWarn': '#ffd43b'}, df_info_warn_dark

        driver.execute_script("document.querySelector('.df-header-apple').click()")
        blood_state = driver.execute_script("""
            const canvas = document.querySelector('.df-blood-canvas');
            const ctx = canvas?.getContext('2d');
            const rect = document.querySelector('.df-header-apple').getBoundingClientRect();
            const dpr = canvas.width / Math.max(1, window.innerWidth);
            const sx = Math.max(0, Math.floor((rect.left - 30) * dpr));
            const sy = Math.max(0, Math.floor((rect.top - 30) * dpr));
            const sw = Math.min(canvas.width - sx, Math.ceil((rect.width + 60) * dpr));
            const sh = Math.min(canvas.height - sy, Math.ceil((rect.height + 60) * dpr));
            const img = ctx.getImageData(sx, sy, Math.max(1, sw), Math.max(1, sh)).data;
            let redPixels = 0;
            for (let i = 0; i < img.length; i += 4) {
              if (img[i] === 255 && img[i + 1] === 0 && img[i + 2] === 0 && img[i + 3] > 0) {
                redPixels += 1;
              }
            }
            return {
              active: canvas?.dataset.dfBloodActive === 'true',
              popoverAttr: canvas?.getAttribute('popover') || '',
              redPixels,
            };
        """)
        assert blood_state['active'] is True and blood_state['redPixels'] > 0, blood_state
        assert blood_state['popoverAttr'] == 'manual', blood_state

        # 验证任意非按钮位置点击也能触发小范围溅血（远离点击处 160px 外无红色血珠扩散）
        click_blood = driver.execute_script("""
            const canvas = document.querySelector('.df-blood-canvas');
            const ctx = canvas?.getContext('2d');
            const cx = Math.round(window.innerWidth * 0.52);
            const cy = Math.round(window.innerHeight * 0.56);
            const target = document.elementFromPoint(cx, cy) || document.getElementById('page-title');
            target.dispatchEvent(new MouseEvent('click', {
              bubbles: true,
              cancelable: true,
              clientX: cx,
              clientY: cy,
            }));
            const dpr = canvas.width / Math.max(1, window.innerWidth);
            const countRed = (x0, y0, size) => {
              const sx = Math.max(0, Math.floor(x0 * dpr));
              const sy = Math.max(0, Math.floor(y0 * dpr));
              const sw = Math.min(canvas.width - sx, Math.ceil(size * dpr));
              const sh = Math.min(canvas.height - sy, Math.ceil(size * dpr));
              if (sw <= 0 || sh <= 0) return 0;
              const img = ctx.getImageData(sx, sy, sw, sh).data;
              let count = 0;
              for (let i = 0; i < img.length; i += 4) {
                if (img[i] === 255 && img[i + 1] === 0 && img[i + 2] === 0 && img[i + 3] > 0) {
                  count += 1;
                }
              }
              return count;
            };
            return {
              active: canvas?.dataset.dfBloodActive === 'true',
              nearRed: countRed(cx - 70, cy - 70, 140),
              farRed: countRed(cx + 180, cy + 160, 80),
            };
        """)
        assert click_blood['active'] is True and click_blood['nearRed'] > 0, click_blood
        assert click_blood['farRed'] == 0, click_blood

        # 插件页 iframe 保持全宽，不注入底部横条
        browser.select()
        driver.switch_to.default_content()
        plugin_check = driver.execute_script("""
            const frame = document.querySelector('#plugin-frame-container iframe:not([hidden])');
            const scroll = document.getElementById('page-scroll');
            const footer = document.querySelector('.df-page-footer');
            const fr = frame.getBoundingClientRect();
            const sr = scroll.getBoundingClientRect();
            const style = getComputedStyle(scroll);
            return {
              removedChromeCount: document.querySelectorAll('.df-skin-tag, .df-fx-toggle').length,
              footerHiddenOnPlugin: Boolean(!footer || footer.hidden),
              leftOk: Math.abs((fr.left - sr.left) - parseFloat(style.paddingLeft)) <= 1,
              rightOk: Math.abs((sr.right - fr.right) - parseFloat(style.paddingRight)) <= 1,
            };
        """)
        assert plugin_check == {
            'removedChromeCount': 0,
            'footerHiddenOnPlugin': True,
            'leftOk': True,
            'rightOk': True,
        }, plugin_check

        # 切回经典主题：100% 干净卸载
        driver.execute_script("OlivOSThemes.apply('classic')")
        browser.wait.until(lambda _: driver.execute_script(
            "return document.documentElement.dataset.themeId === 'classic'"))
        leftovers = driver.execute_script("""
            return {
              nodes: document.querySelectorAll(
                '.df-atmosphere, .df-spark-layer, .df-blood-canvas, .df-top-chrome, .df-apple-badge,'
                + ' .df-skin-tag, .df-fx-toggle, .df-page-footer, .df-rating-verdict'
              ).length,
            };
        """)
        assert leftovers == {'nodes': 0}, leftovers
    finally:
        driver.switch_to.default_content()
        driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {'features': []})
        driver.execute_script("OlivOSI18N.setLanguage('zh-CN'); OlivOSThemes.apply('classic');")


@pytest.mark.browser
@pytest.mark.parametrize('theme, selector', [
    ('lanota', '.ln-harmony-canvas'),
    ('delicious-fruit', '.df-blood-canvas'),
    ('arcaea', '.arc-pure-canvas'),
])
def test_theme_click_effects_follow_visible_controls(browser, theme, selector):
    driver = browser.driver
    motion = {'name': 'prefers-reduced-motion', 'value': 'no-preference'}
    driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {'features': [motion]})
    try:
        browser.click('[data-page="settings"]')
        browser.wait.until(lambda _: browser.find('#settings-webui-port').is_enabled())
        driver.execute_script('OlivOSThemes.apply(arguments[0])', theme)
        clicks = driver.execute_script('''
            const canvas = document.querySelector(arguments[0]);
            const file = document.getElementById('account-import-file');
            file.addEventListener('click', e => e.preventDefault(), {once: true});
            file.click();
            const hidden = canvas.matches(':popover-open');
            document.querySelector('.account-select-all-control span').click();
            const disabled = canvas.matches(':popover-open');

            const port = document.getElementById('settings-webui-port');
            const label = port.labels[0];
            label.click();
            const ctx = canvas.getContext('2d');
            function paintedAt(node) {
              const rect = node.getBoundingClientRect();
              const x = (rect.left + rect.width / 2) * canvas.width / innerWidth;
              const y = (rect.top + rect.height / 2) * canvas.height / innerHeight;
              return ctx.getImageData(x - 16, y - 16, 32, 32).data.some((v, i) => i % 4 === 3 && v > 0);
            }
            return {hidden, disabled, label: paintedAt(label), input: paintedAt(port)};
        ''', selector)
        assert clicks == {'hidden': False, 'disabled': False, 'label': False, 'input': True}, clicks

        driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
            'features': [motion, {'name': 'forced-colors', 'value': 'active'}],
        })
        assert driver.execute_script('''
            document.getElementById('page-title').click();
            return getComputedStyle(document.querySelector(arguments[0])).display;
        ''', selector) == 'none'
    finally:
        driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {'features': []})
        driver.execute_script("OlivOSThemes.apply('classic')")


@pytest.mark.browser
@pytest.mark.parametrize('theme, selector', [
    ('lanota', '.ln-harmony-canvas'),
    ('delicious-fruit', '.df-blood-canvas'),
    ('arcaea', '.arc-pure-canvas'),
])
def test_theme_rapid_presses_and_simultaneous_touches(browser, theme, selector):
    driver = browser.driver
    driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
        'features': [{'name': 'prefers-reduced-motion', 'value': 'no-preference'}],
    })
    driver.execute_cdp_cmd('Emulation.setTouchEmulationEnabled', {'enabled': True, 'maxTouchPoints': 5})
    try:
        driver.execute_script('OlivOSThemes.apply(arguments[0])', theme)
        result = driver.execute_script('''
            const canvas = document.querySelector(arguments[0]);
            const ctx = canvas.getContext('2d');
            const at = (x, y) => ctx.getImageData(
              Math.round(x * canvas.width / innerWidth) - 12,
              Math.round(y * canvas.height / innerHeight) - 12, 24, 24).data;
            const painted = pixels => pixels.some((v, i) => i % 4 === 3 && v > 0);
            const title = document.getElementById('page-title');
            const points = Array.from({length: 10}, (_, i) => [
              Math.round(innerWidth * (0.25 + (i % 5) * 0.16)),
              Math.round(innerHeight * (i < 5 ? 0.32 : 0.58)),
            ]);
            let first;
            for (const [i, [x, y]] of points.entries()) {
              const opts = {bubbles: true, clientX: x, clientY: y, pointerType: 'touch',
                pointerId: i + 1, button: -1, buttons: 1};
              title.dispatchEvent(new PointerEvent('pointerdown', opts));
              if (!i) first = at(x, y);
              title.dispatchEvent(new PointerEvent('pointerup', opts));
              title.dispatchEvent(new PointerEvent('click', {...opts, detail: i + 1}));
            }
            const after = at(...points[0]);
            return {immediate: painted(first), unchanged: first.every((v, i) => v === after[i]),
                    painted: points.map(p => painted(at(...p)))};
        ''', selector)
        assert result == {'immediate': True, 'unchanged': True, 'painted': [True] * 10}, result

        # 真实触控序列：四个独立触点在尚未抬手、也没有 click 时都必须已出图。
        points = driver.execute_script('''
            const canvas = document.querySelector(arguments[0]);
            window.pressSamples = [];
            window.samplePress = e => {
              if (e.pointerType !== 'touch') return;
              const pixels = canvas.getContext('2d').getImageData(
                e.clientX * canvas.width / innerWidth - 10,
                e.clientY * canvas.height / innerHeight - 10, 20, 20).data;
              pressSamples.push([e.pointerId, e.button, pixels.some((v, i) => i % 4 === 3 && v > 0)]);
            };
            document.addEventListener('pointerdown', samplePress, true);
            return [0.25, 0.42, 0.59, 0.76].map((x, id) => ({id, x: innerWidth * x, y: innerHeight * .84}));
        ''', selector)
        driver.execute_cdp_cmd('Input.dispatchTouchEvent', {'type': 'touchStart', 'touchPoints': points})
        try:
            samples = browser.wait.until(lambda _: driver.execute_script(
                'return pressSamples.length >= 4 && pressSamples'))
            assert len({pointer for pointer, button, painted in samples if painted}) == 4, samples
            assert all(button in (-1, 0) for pointer, button, painted in samples), samples
        finally:
            driver.execute_cdp_cmd('Input.dispatchTouchEvent', {'type': 'touchEnd', 'touchPoints': []})
    finally:
        driver.execute_script('''
            document.removeEventListener('pointerdown', window.samplePress, true);
            delete window.samplePress;
            delete window.pressSamples;
            OlivOSThemes.apply('classic');
        ''')
        driver.execute_cdp_cmd('Emulation.setTouchEmulationEnabled', {'enabled': False})
        driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {'features': []})


@pytest.mark.browser
def test_lanota_theme_light_dark_crystals_harmony_and_unmount(browser):
    driver = browser.driver
    driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
        'features': [{'name': 'prefers-reduced-motion', 'value': 'no-preference'}],
    })
    try:
        driver.execute_script("OlivOSThemes.apply('lanota'); OlivOSThemes.setMode('light');")
        browser.wait.until(lambda _: driver.execute_script(
            "return document.documentElement.dataset.themeId === 'lanota'"
            " && document.documentElement.dataset.theme === 'light'"))
        browser.click('[data-page="dashboard"]')
        browser.wait.until(lambda _: driver.execute_script(
            "return state.page === 'dashboard'"
            " && document.querySelectorAll('#status-cards .ln-card-crystal').length === 4"))
        browser.wait.until(lambda _: driver.execute_script(
            "return document.getElementById('connection')?.dataset.lnState === 'connected'"))

        light = driver.execute_script("""
            const atmo = document.querySelector('.ln-atmosphere');
            const rings = [...document.querySelectorAll('.ln-atmosphere .ln-atmo-ring')];
            const plates = rings.map(ring => {
              const url = getComputedStyle(ring).maskImage.split('"')[1];
              const source = decodeURIComponent(url.slice(url.indexOf(',') + 1));
              return new DOMParser().parseFromString(source, 'image/svg+xml').documentElement;
            });
            const shards = [...document.querySelectorAll('.ln-atmosphere .ln-atmo-shard')];
            const cards = [...document.querySelectorAll('#status-cards .card')];
            const medallions = cards.map((card) => card.querySelector('.ln-card-crystal'));
            const cardLabels = cards.map((card) => (
              card.querySelector('span:not(.ln-card-crystal)')?.textContent?.trim() || ''
            ));
            const centerDeltas = medallions.map((med) => {
              const svg = med?.querySelector('svg');
              if (!med || !svg) return { dx: 99, dy: 99 };
              const mr = med.getBoundingClientRect();
              const sr = svg.getBoundingClientRect();
              return {
                dx: Math.abs((sr.left + sr.width / 2) - (mr.left + mr.width / 2)),
                dy: Math.abs((sr.top + sr.height / 2) - (mr.top + mr.height / 2)),
              };
            });
            const gradIds = [...document.querySelectorAll('#status-cards .ln-card-crystal linearGradient')]
              .map((g) => g.getAttribute('id'));
            const crest = document.querySelector('#sidebar .brand .ln-crest');
            const crestSvg = crest?.querySelector('svg');
            const crestDelta = crest && crestSvg ? (() => {
              const cr = crest.getBoundingClientRect();
              const sr = crestSvg.getBoundingClientRect();
              return {
                dx: Math.abs((sr.left + sr.width / 2) - (cr.left + cr.width / 2)),
                dy: Math.abs((sr.top + sr.height / 2) - (cr.top + cr.height / 2)),
              };
            })() : { dx: 99, dy: 99 };
            const conn = document.getElementById('connection');
            const cs = getComputedStyle(conn);
            const root = getComputedStyle(document.documentElement);
            const statusText = document.getElementById('status-cards').textContent || '';
            const sidebarHead = document.querySelector('.sidebar-head');
            const mainHeader = document.querySelector('#shell > main > header');
            const sidebarHeadRect = sidebarHead.getBoundingClientRect();
            const mainHeaderRect = mainHeader.getBoundingClientRect();
            const asideAfter = getComputedStyle(document.querySelector('aside'), '::after');
            const visiblePlates = rings
              .filter((ring) => getComputedStyle(ring).display !== 'none')
              .map((ring) => ring.dataset.lnPlate);
            const hiddenPlates = rings
              .filter((ring) => getComputedStyle(ring).display === 'none')
              .map((ring) => ring.dataset.lnPlate);
            return {
              bg: getComputedStyle(document.body).backgroundColor,
              toggleDisabled: document.querySelector('#sidebar [data-theme-toggle]').disabled,
              atmoPointer: atmo ? getComputedStyle(atmo).pointerEvents : '',
              atmoOverflow: atmo ? getComputedStyle(atmo).overflow : '',
              ringCount: rings.length,
              visiblePlates,
              hiddenPlates,
              plateViewBoxes: [...new Set(plates.map((r) => r.getAttribute('viewBox')))],
              minPlateElements: Math.min(...plates.map((r) => r.querySelectorAll('path, circle, line').length)),
              topbarDelta: Math.abs(sidebarHeadRect.bottom - mainHeaderRect.bottom),
              sidebarHeadShadow: getComputedStyle(sidebarHead).boxShadow,
              mainHeaderShadow: getComputedStyle(mainHeader).boxShadow,
              sidebarStripeVisible: asideAfter.content !== 'none' && asideAfter.display !== 'none',
              shardCount: shards.length,
              shardsHaveVars: shards.length >= 5 && shards.every((s) => (
                Boolean(s.style.getPropertyValue('--ln-x'))
                && Boolean(s.style.getPropertyValue('--ln-s'))
                && Boolean(s.style.getPropertyValue('--ln-dur'))
                && Boolean(s.style.getPropertyValue('--ln-delay'))
                && Boolean(s.style.getPropertyValue('--ln-dx'))
              )),
              crystals: medallions.map((m) => m?.dataset.lnCrystal || ''),
              centerDeltas,
              uniqueGradCount: new Set(gradIds).size,
              cardLabels,
              hasMiddleDot: statusText.includes('·') || (conn.textContent || '').includes('·'),
              hasDifficultyLabel: /whisper|acoustic|ultra|master/i.test(statusText),
              hasSidebarCrest: Boolean(crest),
              hasLoginCrest: Boolean(document.querySelector('#login .brand .ln-login-crest')),
              crestDelta,
              connText: conn.textContent.trim(),
              connState: conn.dataset.lnState || '',
              connCenter: ['flex', 'inline-flex'].includes(cs.display)
                && cs.alignItems === 'center' && cs.justifyContent === 'center',
              infoToken: root.getPropertyValue('--ln-info').trim(),
              warnToken: root.getPropertyValue('--log-level-warn').trim(),
              toastWarnToken: root.getPropertyValue('--toast-warning').trim(),
              overflow: document.documentElement.scrollWidth - window.innerWidth,
            };
        """)
        assert light['bg'] == 'rgb(228, 210, 176)', light
        assert light['toggleDisabled'] is False, light
        assert light['atmoPointer'] == 'none' and light['atmoOverflow'] == 'hidden', light
        assert light['ringCount'] == 4 and light['shardCount'] >= 5 and light['shardsHaveVars'] is True, light
        assert light['visiblePlates'] == ['tune', 'tune'] and light['hiddenPlates'] == ['purify', 'purify'], light
        assert light['plateViewBoxes'] == ['0 0 600 600'] and light['minPlateElements'] >= 80, light
        assert light['topbarDelta'] <= 0.5, light
        assert 'rgba(' in light['sidebarHeadShadow'] and 'rgba(' in light['mainHeaderShadow'], light
        assert light['sidebarStripeVisible'] is True, light
        assert light['crystals'] == ['blue', 'purple', 'red', 'green'], light
        assert all(d['dx'] <= 0.5 and d['dy'] <= 0.5 for d in light['centerDeltas']), light
        assert light['uniqueGradCount'] == 4, light
        assert light['cardLabels'] == ['版本', '账号', '启用', '在线'], light
        assert light['hasMiddleDot'] is False and light['hasDifficultyLabel'] is False, light
        assert light['hasSidebarCrest'] is True and light['hasLoginCrest'] is True, light
        assert light['crestDelta']['dx'] <= 0.5 and light['crestDelta']['dy'] <= 0.5, light
        assert light['connText'] == '调律中' and light['connState'] == 'connected', light
        assert light['connCenter'] is True, light
        assert light['infoToken'] == '#185e91', light
        assert light['warnToken'] == '#823800' and light['toastWarnToken'] == '#823800', light
        assert light['overflow'] <= 1, light

        # 验证语言切换时 #connection 同步切换 调律中 <-> Tuning，非连接态保留原样文案
        driver.execute_script("OlivOSI18N.setLanguage('en-US')")
        browser.wait.until(lambda _: driver.execute_script(
            "const c = document.getElementById('connection');"
            "return c?.textContent?.trim() === 'Tuning' && c?.dataset.lnState === 'connected'"))
        set_viewport(browser, 801, 600)
        assert driver.execute_script('''
            return [...document.querySelectorAll('#status-cards .card')].every(card => {
              const label = document.createRange();
              label.selectNodeContents(card.firstElementChild);
              const badge = card.querySelector('.ln-card-crystal').getBoundingClientRect();
              return label.getBoundingClientRect().right <= badge.left;
            });
        ''')
        set_viewport(browser, 1440, 900)
        driver.execute_script("OlivOSI18N.setLanguage('zh-CN')")
        browser.wait.until(lambda _: driver.execute_script(
            "const c = document.getElementById('connection');"
            "return c?.textContent?.trim() === '调律中' && c?.dataset.lnState === 'connected'"))

        driver.execute_script("document.getElementById('connection').textContent = '连接断开，正在重连…'")
        browser.wait.until(lambda _: driver.execute_script(
            "const c = document.getElementById('connection');"
            "return c?.dataset.lnState === 'offline' && c?.textContent?.trim() === '连接断开，正在重连…'"))
        driver.execute_script("document.getElementById('connection').textContent = '已连接'")
        browser.wait.until(lambda _: driver.execute_script(
            "const c = document.getElementById('connection');"
            "return c?.dataset.lnState === 'connected' && c?.textContent?.trim() === '调律中'"))

        # 验证 #status-cards 刷新后同步重挂 4 枚音矿徽章
        driver.execute_script("""
            const host = document.getElementById('status-cards');
            const clones = [...host.children].map((node) => {
              const copy = node.cloneNode(true);
              copy.querySelectorAll('.ln-card-crystal').forEach((badge) => badge.remove());
              return copy;
            });
            host.replaceChildren(...clones);
        """)
        browser.wait.until(lambda _: driver.execute_script(
            "return [...document.querySelectorAll('#status-cards .ln-card-crystal')]"
            ".map((n) => n.dataset.lnCrystal).join(',') === 'blue,purple,red,green'"))

        # 切换到深色模式并验证背景色与 INFO/WARN 区分
        driver.execute_script("OlivOSThemes.setMode('dark');")
        browser.wait.until(lambda _: driver.execute_script(
            "return document.documentElement.dataset.theme === 'dark'"))
        dark = driver.execute_script("""
            const root = getComputedStyle(document.documentElement);
            const rings = [...document.querySelectorAll('.ln-atmosphere .ln-atmo-ring')];
            return {
              bg: getComputedStyle(document.body).backgroundColor,
              info: root.getPropertyValue('--ln-info').trim(),
              warn: root.getPropertyValue('--log-level-warn').trim(),
              toastWarn: root.getPropertyValue('--toast-warning').trim(),
              visiblePlates: rings
                .filter((ring) => getComputedStyle(ring).display !== 'none')
                .map((ring) => ring.dataset.lnPlate),
              hiddenPlates: rings
                .filter((ring) => getComputedStyle(ring).display === 'none')
                .map((ring) => ring.dataset.lnPlate),
            };
        """)
        assert dark['bg'] == 'rgb(21, 19, 28)', dark
        assert dark['info'] and dark['warn'] and dark['info'] != dark['warn'], dark
        assert dark['info'] != dark['toastWarn'], dark
        assert dark['visiblePlates'] == ['purify', 'purify'] and dark['hiddenPlates'] == ['tune', 'tune'], dark

        # 点击任意非按钮区域（例如页面标题）也触发 Harmony!! 特效
        harmony_any_click = driver.execute_script("""
            const title = document.getElementById('page-title');
            const rect = title.getBoundingClientRect();
            const cx = Math.round(rect.left + rect.width / 2);
            const cy = Math.round(rect.top + rect.height / 2);
            title.dispatchEvent(new MouseEvent('click', {
              bubbles: true,
              cancelable: true,
              clientX: cx,
              clientY: cy,
            }));
            const canvas = document.querySelector('.ln-harmony-canvas');
            const ctx = canvas?.getContext('2d');
            const dpr = canvas.width / Math.max(1, window.innerWidth);
            const sx = Math.max(0, Math.floor((cx - 48) * dpr));
            const sy = Math.max(0, Math.floor((cy - 48) * dpr));
            const sw = Math.min(canvas.width - sx, Math.ceil(96 * dpr));
            const sh = Math.min(canvas.height - sy, Math.ceil(96 * dpr));
            const data = ctx.getImageData(sx, sy, Math.max(1, sw), Math.max(1, sh)).data;
            let painted = 0;
            for (let i = 3; i < data.length; i += 4) {
              if (data[i] > 16) painted += 1;
            }
            return {
              active: canvas?.dataset.lnHarmonyActive === 'true',
              painted,
            };
        """)
        assert harmony_any_click['active'] is True and harmony_any_click['painted'] > 20, harmony_any_click

        # 点击和像素采样放在同一个浏览器任务，避免两次 WebDriver 调用之间特效已结束。
        harmony_probe = """
            const target = document.querySelector(arguments[0]);
            target.click();
            const canvas = document.querySelector('.ln-harmony-canvas');
            const ctx = canvas?.getContext('2d');
            const rect = target.getBoundingClientRect();
            const dpr = canvas.width / Math.max(1, window.innerWidth);
            const sx = Math.max(0, Math.floor((rect.left + rect.width / 2 - 48) * dpr));
            const sy = Math.max(0, Math.floor((rect.top + rect.height / 2 - 48) * dpr));
            const sw = Math.min(canvas.width - sx, Math.ceil(96 * dpr));
            const sh = Math.min(canvas.height - sy, Math.ceil(96 * dpr));
            const data = ctx.getImageData(sx, sy, Math.max(1, sw), Math.max(1, sh)).data;
            let painted = 0;
            for (let i = 3; i < data.length; i += 4) {
              if (data[i] > 16) painted += 1;
            }
            return {
              active: canvas?.dataset.lnHarmonyActive === 'true',
              painted,
            };
        """
        harmony_btn = driver.execute_script(harmony_probe, '#navigation button[data-page="dashboard"]')
        assert harmony_btn['active'] is True and harmony_btn['painted'] > 20, harmony_btn

        harmony_crystal = driver.execute_script(harmony_probe, '#status-cards .ln-card-crystal')
        assert harmony_crystal['active'] is True and harmony_crystal['painted'] > 20, harmony_crystal

        # 模态 <dialog> 打开时点击内部按钮：.ln-harmony-canvas 升入 Top Layer (:popover-open) 并绘制像素
        modal_harmony = driver.execute_script("""
            const dlg = document.createElement('dialog');
            dlg.id = 'ln-modal-harmony-probe';
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.id = 'ln-modal-harmony-btn';
            btn.textContent = 'Confirm';
            dlg.append(btn);
            document.body.append(dlg);
            try {
              dlg.showModal();
              btn.click();
              const canvas = document.querySelector('.ln-harmony-canvas');
              const ctx = canvas?.getContext('2d');
              const rect = btn.getBoundingClientRect();
              const dpr = canvas.width / Math.max(1, window.innerWidth);
              const sx = Math.max(0, Math.floor((rect.left + rect.width / 2 - 48) * dpr));
              const sy = Math.max(0, Math.floor((rect.top + rect.height / 2 - 48) * dpr));
              const sw = Math.min(canvas.width - sx, Math.ceil(96 * dpr));
              const sh = Math.min(canvas.height - sy, Math.ceil(96 * dpr));
              const data = ctx.getImageData(sx, sy, Math.max(1, sw), Math.max(1, sh)).data;
              let painted = 0;
              for (let i = 3; i < data.length; i += 4) {
                if (data[i] > 16) painted += 1;
              }
              return {
                popoverAttr: canvas?.getAttribute('popover') || '',
                popoverOpen: Boolean(canvas?.matches?.(':popover-open')),
                active: canvas?.dataset.lnHarmonyActive === 'true',
                painted,
              };
            } finally {
              if (dlg.open) dlg.close();
              dlg.remove();
            }
        """)
        assert modal_harmony['popoverAttr'] == 'manual', modal_harmony
        assert modal_harmony['popoverOpen'] is True, modal_harmony
        assert modal_harmony['active'] is True and modal_harmony['painted'] > 20, modal_harmony

        # 日志页激活态筛选按钮与未激活态区分清晰，且可滚动 .panel.output 无 ::before border-image
        browser.click('[data-page="logs"]')
        browser.wait.until(lambda _: driver.execute_script("return state.page === 'logs'"))
        logs_qa = driver.execute_script("""
            const active = document.querySelector('#log-level-filter [data-log-level="2"]');
            const inactive = document.querySelector('#log-level-filter [data-log-level="-1"]');
            const as = getComputedStyle(active);
            const is = getComputedStyle(inactive);
            const outBefore = getComputedStyle(document.getElementById('log-output'), '::before');
            return {
              activePressed: active.getAttribute('aria-pressed'),
              inactivePressed: inactive.getAttribute('aria-pressed'),
              distinct: as.backgroundColor !== is.backgroundColor
                || as.color !== is.color
                || as.borderTopColor !== is.borderTopColor,
              outBeforeContent: outBefore.content,
              outBeforeBorderImg: outBefore.borderImageSource,
            };
        """)
        assert logs_qa['activePressed'] == 'true' and logs_qa['inactivePressed'] == 'false', logs_qa
        assert logs_qa['distinct'] is True, logs_qa
        assert logs_qa['outBeforeContent'] == 'none' or logs_qa['outBeforeBorderImg'] == 'none', logs_qa
        browser.click('[data-page="dashboard"]')
        browser.wait.until(lambda _: driver.execute_script("return state.page === 'dashboard'"))

        # 折叠侧栏底部 3 个图标按钮左右居中（L/R 差值 <= 1px）
        browser.click('#sidebar-toggle')
        wait_for_desktop_sidebar(browser, collapsed=True)
        collapsed_icons = driver.execute_script("""
            const asideRect = document.getElementById('sidebar').getBoundingClientRect();
            return [...document.querySelectorAll('#sidebar .sidebar-footer > .sidebar-action')].map((btn) => {
              const svg = [...btn.querySelectorAll('svg')].find((el) => getComputedStyle(el).display !== 'none');
              const sr = svg.getBoundingClientRect();
              const leftGap = sr.left - asideRect.left;
              const rightGap = asideRect.right - sr.right;
              return Math.abs(leftGap - rightGap);
            });
        """)
        assert len(collapsed_icons) == 3 and all(delta <= 1.0 for delta in collapsed_icons), collapsed_icons
        browser.click('#sidebar-toggle')
        wait_for_desktop_sidebar(browser, collapsed=False)

        # reduced-motion 立即清空并禁用 Harmony 动画
        driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
            'features': [{'name': 'prefers-reduced-motion', 'value': 'reduce'}],
        })
        browser.wait.until(lambda _: driver.execute_script(
            "return !document.querySelector('.ln-harmony-canvas')?.dataset.lnHarmonyActive"))
        driver.execute_script("document.querySelector('#status-cards .ln-card-crystal').click()")
        assert driver.execute_script(
            "return !document.querySelector('.ln-harmony-canvas')?.dataset.lnHarmonyActive") is True
        driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
            'features': [{'name': 'prefers-reduced-motion', 'value': 'no-preference'}],
        })

        set_viewport(browser, 390, 844, mobile_device=True)

        def mobile_frame():
            return driver.execute_script('''
                const shell = document.getElementById('shell');
                const main = shell.querySelector(':scope > main');
                const edge = document.getElementById('sidebar-frame');
                const left = getComputedStyle(edge);
                const right = getComputedStyle(shell, '::after');
                const sidebar = document.getElementById('sidebar');
                const backdrop = getComputedStyle(document.getElementById('sidebar-backdrop'));
                const drawer = getComputedStyle(sidebar);
                return {
                  top: main.getBoundingClientRect().top,
                  bottomGap: innerHeight - document.getElementById('page-scroll').getBoundingClientRect().bottom,
                  left: left.display === 'block' && left.borderLeftStyle === 'solid'
                    && parseFloat(left.width) >= 12,
                  right: right.display === 'block' && right.borderRightStyle === 'solid'
                    && parseFloat(right.width) >= 9,
                  fade: left.transitionProperty === 'opacity' && parseFloat(left.transitionDuration) > 0,
                  opacity: Number(left.opacity),
                  underBackdrop: Math.max(Number(left.zIndex), Number(right.zIndex)) < Number(backdrop.zIndex)
                    && Number(backdrop.zIndex) < Number(drawer.zIndex),
                  sameInk: left.borderLeftColor === right.borderRightColor
                    && drawer.borderLeftColor === right.borderRightColor
                    && left.borderLeftWidth === right.borderRightWidth
                    && drawer.borderLeftWidth === right.borderRightWidth
                    && Number(right.opacity) === 1 && right.boxShadow === 'none',
                  cornersClear: [edge, main, main.querySelector('header'), sidebar.querySelector('.sidebar-footer')]
                    .every(node => getComputedStyle(node, '::after').content === 'none')
                    && getComputedStyle(edge, '::before').content === 'none'
                    && getComputedStyle(sidebar.querySelector('.sidebar-head'), '::before').content === 'none',
                };
            ''')

        closed = mobile_frame()
        assert closed['top'] == 0 and closed['left'] and closed['right'], closed
        assert closed['cornersClear'] and abs(closed['bottomGap']) <= 1, closed
        assert closed['fade'] and closed['opacity'] == 1, closed
        assert closed['sameInk'] and closed['underBackdrop'], closed
        browser.click('#sidebar-toggle')
        browser.wait.until(lambda _: driver.execute_script('''
            const shell = document.getElementById('shell');
            const sidebar = document.getElementById('sidebar');
            const frame = getComputedStyle(document.getElementById('sidebar-frame'));
            return shell.dataset.sidebarOpen === 'true'
              && sidebar.getBoundingClientRect().left >= -1
              && getComputedStyle(sidebar, '::after').display === 'block'
              && getComputedStyle(sidebar).borderLeftStyle === 'solid'
              && Number(getComputedStyle(document.getElementById('sidebar-backdrop')).opacity) === 1
              && Number(frame.opacity) === 0;
        '''))
        opened = mobile_frame()
        assert opened['cornersClear'] and opened['right'] and opened['underBackdrop'], opened
        assert opened['sameInk'], opened
        browser.click('#sidebar-close')
        browser.wait.until(lambda _: driver.execute_script('''
            const shell = document.getElementById('shell');
            const frame = getComputedStyle(document.getElementById('sidebar-frame'));
            return shell.dataset.sidebarOpen === 'false' && Number(frame.opacity) === 1
              && Number(getComputedStyle(document.getElementById('sidebar-backdrop')).opacity) === 0;
        '''))
        assert mobile_frame() == closed
        mobile_overflow = driver.execute_script(
            "return document.documentElement.scrollWidth - window.innerWidth")
        assert mobile_overflow <= 1, mobile_overflow
        set_viewport(browser, 1440, 900)
        assert driver.execute_script(
            "return getComputedStyle(document.getElementById('sidebar-frame')).display") == 'none'
        browser.click('#sidebar-toggle')
        wait_for_desktop_sidebar(browser, collapsed=True)
        assert driver.execute_script(
            "return getComputedStyle(document.getElementById('sidebar'), '::after').display") == 'block'
        browser.click('#sidebar-toggle')
        wait_for_desktop_sidebar(browser, collapsed=False)

        # 插件页 iframe 保持全宽，不注入额外装饰
        browser.select()
        driver.switch_to.default_content()
        iframe_ok = driver.execute_script("""
            const frame = document.querySelector('#plugin-frame-container iframe:not([hidden])');
            const scroll = document.getElementById('page-scroll');
            const fr = frame.getBoundingClientRect();
            const sr = scroll.getBoundingClientRect();
            const style = getComputedStyle(scroll);
            return Math.abs((fr.left - sr.left) - parseFloat(style.paddingLeft)) <= 1
              && Math.abs((sr.right - fr.right) - parseFloat(style.paddingRight)) <= 1;
        """)
        assert iframe_ok is True

        # 切回经典主题：100% 干净卸载并恢复 #connection 原文
        driver.execute_script("OlivOSThemes.apply('classic')")
        browser.wait.until(lambda _: driver.execute_script(
            "return document.documentElement.dataset.themeId === 'classic'"))
        leftovers = driver.execute_script("""
            const conn = document.getElementById('connection');
            return {
              nodes: document.querySelectorAll(
                '#sidebar-frame, .ln-atmosphere, .ln-atmo-ring, .ln-atmo-shard, .ln-harmony-canvas,'
                + ' .ln-crest, .ln-login-crest, .ln-card-crystal'
              ).length,
              connState: conn?.dataset.lnState || '',
              connText: conn?.textContent?.trim() || '',
            };
        """)
        assert leftovers == {'nodes': 0, 'connState': '', 'connText': '已连接'}, leftovers
    finally:
        driver.switch_to.default_content()
        driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {'features': []})
        set_viewport(browser, 1440, 900)
        driver.execute_script("""
            if (document.getElementById('shell')?.dataset.sidebarCollapsed === 'true') {
              document.getElementById('sidebar-toggle')?.click();
            }
            OlivOSI18N.setLanguage('zh-CN');
            OlivOSThemes.apply('classic');
        """)


@pytest.mark.browser
def test_arcaea_theme_light_dark_diamonds_pure_and_unmount(browser):
    driver = browser.driver
    driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
        'features': [{'name': 'prefers-reduced-motion', 'value': 'no-preference'}],
    })
    try:
        driver.execute_script("OlivOSThemes.apply('arcaea'); OlivOSThemes.setMode('light');")
        browser.wait.until(lambda _: driver.execute_script(
            "return document.documentElement.dataset.themeId === 'arcaea'"
            " && document.documentElement.dataset.theme === 'light'"))
        browser.click('[data-page="dashboard"]')
        browser.wait.until(lambda _: driver.execute_script(
            "return state.page === 'dashboard'"
            " && document.querySelectorAll('#status-cards .arc-card-diamond').length === 4"))
        browser.wait.until(lambda _: driver.execute_script(
            "return document.getElementById('connection')?.dataset.arcState === 'connected'"))

        light = driver.execute_script("""
            const atmo = document.querySelector('.arc-atmosphere');
            const rings = [...document.querySelectorAll('.arc-atmosphere .arc-atmo-ring')];
            const shards = [...document.querySelectorAll('.arc-atmosphere .arc-atmo-shard')];
            const cards = [...document.querySelectorAll('#status-cards .card')];
            const medallions = cards.map((card) => card.querySelector('.arc-card-diamond'));
            const cardLabels = cards.map((card) => (
              card.querySelector('span:not(.arc-card-diamond)')?.textContent?.trim() || ''
            ));
            const centerDeltas = medallions.map((med) => {
              const svg = med?.querySelector('svg');
              if (!med || !svg) return { dx: 99, dy: 99 };
              const mr = med.getBoundingClientRect();
              const sr = svg.getBoundingClientRect();
              return {
                dx: Math.abs((sr.left + sr.width / 2) - (mr.left + mr.width / 2)),
                dy: Math.abs((sr.top + sr.height / 2) - (mr.top + mr.height / 2)),
              };
            });
            const gradIds = [...document.querySelectorAll('#status-cards .arc-card-diamond linearGradient')]
              .map((g) => g.getAttribute('id'));
            const crest = document.querySelector('#sidebar .brand .arc-crest');
            const crestSvg = crest?.querySelector('svg');
            const crestDelta = crest && crestSvg ? (() => {
              const cr = crest.getBoundingClientRect();
              const sr = crestSvg.getBoundingClientRect();
              return {
                dx: Math.abs((sr.left + sr.width / 2) - (cr.left + cr.width / 2)),
                dy: Math.abs((sr.top + sr.height / 2) - (cr.top + cr.height / 2)),
              };
            })() : { dx: 99, dy: 99 };
            const loginCrest = document.querySelector('#login .brand .arc-login-crest');
            const conn = document.getElementById('connection');
            const cs = getComputedStyle(conn);
            const root = getComputedStyle(document.documentElement);
            const statusText = document.getElementById('status-cards').textContent || '';
            const sidebarHead = document.querySelector('.sidebar-head');
            const mainHeader = document.querySelector('#shell > main > header');
            const sidebarHeadRect = sidebarHead.getBoundingClientRect();
            const mainHeaderRect = mainHeader.getBoundingClientRect();
            const shardShapes = [...new Set(shards.map((s) => s.dataset.arcShape))];
            const shardDepths = [...new Set(shards.map((s) => s.dataset.arcDepth))].sort();
            const shardAnims = [...new Set(shards.map((s) => getComputedStyle(s).animationName))];
            const iceShard = document.querySelector(".arc-atmo-shard[data-arc-shard='ice']");
            return {
              bg: getComputedStyle(document.body).backgroundColor,
              toggleDisabled: document.querySelector('#sidebar [data-theme-toggle]').disabled,
              atmoPointer: atmo ? getComputedStyle(atmo).pointerEvents : '',
              atmoOverflow: atmo ? getComputedStyle(atmo).overflow : '',
              ringCount: rings.length,
              topbarDelta: Math.abs(sidebarHeadRect.bottom - mainHeaderRect.bottom),
              sidebarHeadShadow: getComputedStyle(sidebarHead).boxShadow,
              mainHeaderShadow: getComputedStyle(mainHeader).boxShadow,
              shardCount: shards.length,
              shardShapes,
              shardDepths,
              shardAnims,
              minShardPrimitives: Math.min(
                ...shards.map((s) => s.querySelectorAll('polygon, polyline, path').length),
              ),
              iceShardColor: iceShard ? getComputedStyle(iceShard).color : '',
              shardsHaveVars: shards.length >= 20 && shards.every((s) => (
                Boolean(s.style.getPropertyValue('--arc-x'))
                && Boolean(s.style.getPropertyValue('--arc-y'))
                && Boolean(s.style.getPropertyValue('--arc-s'))
                && Boolean(s.style.getPropertyValue('--arc-rot'))
                && Boolean(s.style.getPropertyValue('--arc-amp'))
                && Boolean(s.style.getPropertyValue('--arc-dur'))
                && Boolean(s.style.getPropertyValue('--arc-delay'))
                && Boolean(s.style.getPropertyValue('--arc-op'))
              )),
              diamonds: medallions.map((m) => m?.dataset.arcDiamond || ''),
              centerDeltas,
              uniqueGradCount: new Set(gradIds).size,
              cardLabels,
              hasMiddleDot: statusText.includes('·') || (conn.textContent || '').includes('·'),
              hasDifficultyLabel: /past|present|future|beyond|eternal/i.test(statusText),
              hasSidebarCrest: Boolean(crest),
              hasLoginCrest: Boolean(loginCrest),
              crestDelta,
              connText: conn.textContent.trim(),
              connState: conn.dataset.arcState || '',
              connCenter: ['flex', 'inline-flex'].includes(cs.display)
                && cs.alignItems === 'center' && cs.justifyContent === 'center',
              infoToken: root.getPropertyValue('--arc-info').trim(),
              warnToken: root.getPropertyValue('--log-level-warn').trim(),
              toastWarnToken: root.getPropertyValue('--toast-warning').trim(),
              overflow: document.documentElement.scrollWidth - window.innerWidth,
            };
        """)
        assert light['bg'] == 'rgb(231, 235, 248)', light
        assert light['toggleDisabled'] is False, light
        assert light['atmoPointer'] == 'none' and light['atmoOverflow'] == 'hidden', light
        assert light['ringCount'] == 0, light
        assert light['shardCount'] >= 20 and light['shardsHaveVars'] is True, light
        assert len(light['shardShapes']) >= 4 and light['shardDepths'] == ['far', 'mid', 'near'], light
        assert light['shardAnims'] == ['arc-shard-float'] and light['minShardPrimitives'] >= 4, light
        assert light['topbarDelta'] <= 0.5, light
        assert 'rgba(' in light['sidebarHeadShadow'] and 'rgba(' in light['mainHeaderShadow'], light
        assert light['diamonds'] == ['cyan', 'violet', 'crimson', 'emerald'], light
        assert all(d['dx'] <= 0.5 and d['dy'] <= 0.5 for d in light['centerDeltas']), light
        assert light['uniqueGradCount'] == 4, light
        assert light['cardLabels'] == ['版本', '账号', '启用', '在线'], light
        assert light['hasMiddleDot'] is False and light['hasDifficultyLabel'] is False, light
        assert light['hasSidebarCrest'] is True and light['hasLoginCrest'] is True, light
        assert light['crestDelta']['dx'] <= 0.5 and light['crestDelta']['dy'] <= 0.5, light
        assert light['connText'] == '共鸣中' and light['connState'] == 'connected', light
        assert light['connCenter'] is True, light
        assert light['infoToken'] == '#1472a6', light
        assert light['warnToken'] == '#8f4900' and light['toastWarnToken'] == '#8f4900', light
        assert light['overflow'] <= 1, light

        # 验证语言切换时 #connection 同步切换 共鸣中 <-> Resonating，且 801px 窄宽卡片标签不与菱晶重叠
        driver.execute_script("OlivOSI18N.setLanguage('en-US')")
        browser.wait.until(lambda _: driver.execute_script(
            "const c = document.getElementById('connection');"
            "return c?.textContent?.trim() === 'Resonating' && c?.dataset.arcState === 'connected'"))
        set_viewport(browser, 801, 600)
        assert driver.execute_script('''
            return [...document.querySelectorAll('#status-cards .card')].every(card => {
              const label = document.createRange();
              label.selectNodeContents(card.firstElementChild);
              const badge = card.querySelector('.arc-card-diamond').getBoundingClientRect();
              return label.getBoundingClientRect().right <= badge.left;
            });
        ''')
        set_viewport(browser, 1440, 900)
        driver.execute_script("OlivOSI18N.setLanguage('zh-CN')")
        browser.wait.until(lambda _: driver.execute_script(
            "const c = document.getElementById('connection');"
            "return c?.textContent?.trim() === '共鸣中' && c?.dataset.arcState === 'connected'"))

        driver.execute_script("document.getElementById('connection').textContent = '连接断开，正在重连…'")
        browser.wait.until(lambda _: driver.execute_script(
            "const c = document.getElementById('connection');"
            "return c?.dataset.arcState === 'offline' && c?.textContent?.trim() === '连接断开，正在重连…'"))
        driver.execute_script("document.getElementById('connection').textContent = '已连接'")
        browser.wait.until(lambda _: driver.execute_script(
            "const c = document.getElementById('connection');"
            "return c?.dataset.arcState === 'connected' && c?.textContent?.trim() === '共鸣中'"))

        # 验证 #status-cards 刷新后同步重挂 4 枚多切面菱晶徽章
        driver.execute_script("""
            const host = document.getElementById('status-cards');
            const clones = [...host.children].map((node) => {
              const copy = node.cloneNode(true);
              copy.querySelectorAll('.arc-card-diamond').forEach((badge) => badge.remove());
              return copy;
            });
            host.replaceChildren(...clones);
        """)
        browser.wait.until(lambda _: driver.execute_script(
            "return [...document.querySelectorAll('#status-cards .arc-card-diamond')]"
            ".map((n) => n.dataset.arcDiamond).join(',') === 'cyan,violet,crimson,emerald'"))

        # 切换到深色模式并验证背景色、残片对立侧换色与 INFO/WARN 区分
        driver.execute_script("OlivOSThemes.setMode('dark');")
        browser.wait.until(lambda _: driver.execute_script(
            "return document.documentElement.dataset.theme === 'dark'"))
        dark = driver.execute_script("""
            const root = getComputedStyle(document.documentElement);
            const iceShard = document.querySelector(".arc-atmo-shard[data-arc-shard='ice']");
            return {
              bg: getComputedStyle(document.body).backgroundColor,
              info: root.getPropertyValue('--arc-info').trim(),
              warn: root.getPropertyValue('--log-level-warn').trim(),
              toastWarn: root.getPropertyValue('--toast-warning').trim(),
              ringCount: document.querySelectorAll('.arc-atmosphere .arc-atmo-ring').length,
              iceShardColor: iceShard ? getComputedStyle(iceShard).color : '',
            };
        """)
        assert dark['bg'] == 'rgb(17, 13, 31)', dark
        assert dark['info'] and dark['warn'] and dark['info'] != dark['warn'], dark
        assert dark['info'] != dark['toastWarn'], dark
        assert dark['ringCount'] == 0, dark
        assert dark['iceShardColor'] and dark['iceShardColor'] != light['iceShardColor'], (light, dark)

        # 点击任意非按钮区域、导航按钮与菱晶徽章均触发 PURE 光棱爆发画布绘制
        pure_any_click = driver.execute_script("""
            const title = document.getElementById('page-title');
            const rect = title.getBoundingClientRect();
            const cx = Math.round(rect.left + rect.width / 2);
            const cy = Math.round(rect.top + rect.height / 2);
            title.dispatchEvent(new MouseEvent('click', {
              bubbles: true,
              cancelable: true,
              clientX: cx,
              clientY: cy,
            }));
            const canvas = document.querySelector('.arc-pure-canvas');
            const ctx = canvas?.getContext('2d');
            const dpr = canvas.width / Math.max(1, window.innerWidth);
            const sx = Math.max(0, Math.floor((cx - 48) * dpr));
            const sy = Math.max(0, Math.floor((cy - 48) * dpr));
            const sw = Math.min(canvas.width - sx, Math.ceil(96 * dpr));
            const sh = Math.min(canvas.height - sy, Math.ceil(96 * dpr));
            const data = ctx.getImageData(sx, sy, Math.max(1, sw), Math.max(1, sh)).data;
            let painted = 0;
            for (let i = 3; i < data.length; i += 4) {
              if (data[i] > 16) painted += 1;
            }
            return {
              active: canvas?.dataset.arcPureActive === 'true',
              painted,
            };
        """)
        assert pure_any_click['active'] is True and pure_any_click['painted'] > 20, pure_any_click

        pure_probe = """
            const target = document.querySelector(arguments[0]);
            target.click();
            const canvas = document.querySelector('.arc-pure-canvas');
            const ctx = canvas?.getContext('2d');
            const rect = target.getBoundingClientRect();
            const dpr = canvas.width / Math.max(1, window.innerWidth);
            const sx = Math.max(0, Math.floor((rect.left + rect.width / 2 - 48) * dpr));
            const sy = Math.max(0, Math.floor((rect.top + rect.height / 2 - 48) * dpr));
            const sw = Math.min(canvas.width - sx, Math.ceil(96 * dpr));
            const sh = Math.min(canvas.height - sy, Math.ceil(96 * dpr));
            const data = ctx.getImageData(sx, sy, Math.max(1, sw), Math.max(1, sh)).data;
            let painted = 0;
            for (let i = 3; i < data.length; i += 4) {
              if (data[i] > 16) painted += 1;
            }
            return {
              active: canvas?.dataset.arcPureActive === 'true',
              painted,
            };
        """
        pure_btn = driver.execute_script(pure_probe, '#navigation button[data-page="dashboard"]')
        assert pure_btn['active'] is True and pure_btn['painted'] > 20, pure_btn

        pure_diamond = driver.execute_script(pure_probe, '#status-cards .arc-card-diamond')
        assert pure_diamond['active'] is True and pure_diamond['painted'] > 20, pure_diamond

        # reduced-motion 立即清空并禁用 PURE 动画
        driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
            'features': [{'name': 'prefers-reduced-motion', 'value': 'reduce'}],
        })
        browser.wait.until(lambda _: driver.execute_script(
            "return !document.querySelector('.arc-pure-canvas')?.dataset.arcPureActive"))
        driver.execute_script("document.querySelector('#status-cards .arc-card-diamond').click()")
        reduced_state = driver.execute_script("""
            const shard = document.querySelector('.arc-atmosphere .arc-atmo-shard');
            const st = shard ? getComputedStyle(shard) : null;
            return {
              pureActive: Boolean(document.querySelector('.arc-pure-canvas')?.dataset.arcPureActive),
              shardAnim: st ? st.animationName : '',
              shardOpacity: st ? Number.parseFloat(st.opacity) : 0,
            };
        """)
        assert reduced_state['pureActive'] is False, reduced_state
        assert reduced_state['shardAnim'] == 'none' and reduced_state['shardOpacity'] > 0, reduced_state
        driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
            'features': [{'name': 'prefers-reduced-motion', 'value': 'no-preference'}],
        })

        # 验证深色模式 --on-accent、nav-badge 对比度、主题预览菱形点与弹窗/筛选器/forced-colors 回归
        dark_tokens = driver.execute_script("""
            const root = getComputedStyle(document.documentElement);
            const badge = document.querySelector('#navigation .nav-badge');
            return {
              onAccent: root.getPropertyValue('--on-accent').trim(),
              badgeBg: badge ? getComputedStyle(badge).backgroundColor : '',
            };
        """)
        assert dark_tokens['onAccent'] == '#110d1f', dark_tokens
        assert dark_tokens['badgeBg'] == 'rgb(181, 29, 58)', dark_tokens

        # 主题页预览缩略图 .theme-preview-nav-dot 应旋转 45° 为菱形
        browser.click('[data-page="themes"]')
        browser.wait.until(lambda _: driver.execute_script(
            "return state.page === 'themes'"
            " && Boolean(document.querySelector(\"[data-theme-preview='arcaea'] .theme-preview-nav-dot\"))"))
        preview_dot = driver.execute_script("""
            const dot = document.querySelector("[data-theme-preview='arcaea'] .theme-preview-nav-dot");
            return dot ? getComputedStyle(dot).transform : '';
        """)
        assert preview_dot.startswith('matrix(') and preview_dot != 'none', preview_dot

        # 桌面 1440px 下 #market-filters-dialog 为侧栏静态面板，不应用 modal 分割线/clip-path/filter
        browser.click('[data-page="plugins"]')
        browser.wait.until(lambda _: driver.execute_script("return state.page === 'plugins'"))
        driver.execute_script("applyPluginTabUi('market')")
        browser.wait.until(lambda _: driver.execute_script(
            "return Boolean(document.getElementById('market-filters-dialog'))"))
        market_filters = driver.execute_script("""
            const dlg = document.getElementById('market-filters-dialog');
            const st = getComputedStyle(dlg);
            return {
              clipPath: st.clipPath,
              filter: st.filter,
              bgImage: st.backgroundImage,
            };
        """)
        assert market_filters['clipPath'] == 'none' and market_filters['filter'] == 'none', market_filters
        assert '180' not in market_filters['bgImage'], market_filters

        # #account-dialog 不设置 clip-path/filter，关闭按钮不被六边形裁切，弹窗内 .select-menu 与 trigger 对齐
        browser.click('[data-page="accounts"]')
        browser.wait.until(lambda _: driver.execute_script("return state.page === 'accounts'"))
        driver.execute_script("document.getElementById('account-add-general').click()")
        browser.wait.until(lambda _: driver.execute_script("""
            const dlg = document.getElementById('account-dialog');
            return Boolean(dlg?.open)
              && dlg.getAnimations().every((anim) => anim.playState === 'finished');
        """))
        acct_dialog = driver.execute_script("""
            const dlg = document.getElementById('account-dialog');
            const ds = getComputedStyle(dlg);
            const closeBtn = dlg.querySelector('.dialog-title button[data-close]');
            const cs = getComputedStyle(closeBtn);
            const details = dlg.querySelector('details.options-disclosure');
            if (details) details.open = true;
            const manual = dlg.querySelector('#account-manual-fields');
            if (manual) manual.hidden = false;
            const sel = [...dlg.querySelectorAll('.select-shell > select')]
              .find((el) => el.offsetParent !== null);
            return {
              clipPath: ds.clipPath,
              filter: ds.filter,
              closeClip: cs.clipPath,
              closePadLeft: cs.paddingLeft,
              hasSelect: Boolean(sel),
              selectId: sel ? sel.id : '',
            };
        """)
        assert acct_dialog['clipPath'] == 'none' and acct_dialog['filter'] == 'none', acct_dialog
        assert acct_dialog['closeClip'] == 'none' and acct_dialog['closePadLeft'] == '0px', acct_dialog
        assert acct_dialog['hasSelect'] is True and acct_dialog['selectId'], acct_dialog
        sel_css = f"#{acct_dialog['selectId']}"
        browser.click(sel_css)
        browser.wait.until(lambda _: driver.execute_script(
            "return Boolean(document.querySelector('.select-menu'))"))
        select_align = driver.execute_script("""
            const sel = document.getElementById(arguments[0]);
            const menu = document.querySelector('.select-menu');
            const sr = sel.getBoundingClientRect();
            const mr = menu.getBoundingClientRect();
            return {
              leftDelta: Math.abs(mr.left - sr.left),
              belowDelta: Math.abs(mr.top - sr.bottom),
              aboveDelta: Math.abs(mr.bottom - sr.top),
              menuRect: { left: mr.left, top: mr.top, right: mr.right, bottom: mr.bottom },
              selRect: { left: sr.left, top: sr.top, right: sr.right, bottom: sr.bottom },
            };
        """, acct_dialog['selectId'])
        assert select_align['leftDelta'] <= 4, select_align
        assert min(select_align['belowDelta'], select_align['aboveDelta']) <= 4, select_align
        driver.execute_script("document.getElementById('account-dialog').close()")
        browser.wait.until(lambda _: driver.execute_script(
            "return !document.getElementById('account-dialog')?.open"))
        browser.click('[data-page="dashboard"]')
        browser.wait.until(lambda _: driver.execute_script("return state.page === 'dashboard'"))

        # forced-colors 模式下设置弹窗去除 border-image 与 clip-path，且点击不激活 .arc-pure-canvas
        driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
            'features': [
                {'name': 'prefers-reduced-motion', 'value': 'no-preference'},
                {'name': 'forced-colors', 'value': 'active'},
            ],
        })
        browser.wait.until(lambda _: driver.execute_script(
            "return matchMedia('(forced-colors: active)').matches"
            " && !document.querySelector('.arc-pure-canvas')?.dataset.arcPureActive"))
        forced = driver.execute_script("""
            document.querySelector('#status-cards .arc-card-diamond')?.click();
            const confirmDlg = getComputedStyle(document.getElementById('settings-confirm-dialog'));
            const restartDlg = getComputedStyle(document.getElementById('settings-restart-dialog'));
            return {
              confirmBorderImage: confirmDlg.borderImageSource,
              confirmClip: confirmDlg.clipPath,
              restartBorderImage: restartDlg.borderImageSource,
              restartClip: restartDlg.clipPath,
              pureActive: Boolean(document.querySelector('.arc-pure-canvas')?.dataset.arcPureActive),
            };
        """)
        assert forced['confirmBorderImage'] == 'none' and forced['confirmClip'] == 'none', forced
        assert forced['restartBorderImage'] == 'none' and forced['restartClip'] == 'none', forced
        assert forced['pureActive'] is False, forced
        driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {
            'features': [{'name': 'prefers-reduced-motion', 'value': 'no-preference'}],
        })

        # 390px 移动端零横向溢出
        set_viewport(browser, 390, 844, mobile_device=True)
        mobile_overflow = driver.execute_script(
            "return document.documentElement.scrollWidth - window.innerWidth")
        assert mobile_overflow <= 1, mobile_overflow
        set_viewport(browser, 1440, 900)

        # 切回经典主题：干净卸载并恢复 #connection 原文
        driver.execute_script("OlivOSThemes.apply('classic')")
        browser.wait.until(lambda _: driver.execute_script(
            "return document.documentElement.dataset.themeId === 'classic'"))
        leftovers = driver.execute_script("""
            const conn = document.getElementById('connection');
            return {
              nodes: document.querySelectorAll(
                '.arc-atmosphere, .arc-atmo-ring, .arc-atmo-shard, .arc-pure-canvas,'
                + ' .arc-crest, .arc-login-crest, .arc-card-diamond'
              ).length,
              connState: conn?.dataset.arcState || '',
              connText: conn?.textContent?.trim() || '',
            };
        """)
        assert leftovers == {'nodes': 0, 'connState': '', 'connText': '已连接'}, leftovers
    finally:
        driver.switch_to.default_content()
        driver.execute_cdp_cmd('Emulation.setEmulatedMedia', {'features': []})
        set_viewport(browser, 1440, 900)
        driver.execute_script("""
            if (document.getElementById('shell')?.dataset.sidebarCollapsed === 'true') {
              document.getElementById('sidebar-toggle')?.click();
            }
            OlivOSI18N.setLanguage('zh-CN');
            OlivOSThemes.apply('classic');
        """)
