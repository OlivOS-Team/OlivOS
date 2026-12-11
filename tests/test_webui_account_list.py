"""账号列表的筛选、真实昵称和滚动行为。"""

import json
import time
from types import SimpleNamespace

import pytest

import OlivOS
from OlivOS.webUI import pageAPI
import test_webui_navigation as navigation
from test_webui_navigation import (account_file_rows, account_order, selected_accounts, set_viewport, transfer_account)

pytestmark = pytest.mark.browser
browser_fixture = navigation.browser
navigation_host = navigation.navigation_host


@pytest.fixture
def open_accounts(browser_fixture, monkeypatch):
    browser = browser_fixture

    def open_list(rows, names=None, width=1200, height=700, online=None):
        host = browser.host
        host.account_path.parent.mkdir(parents=True, exist_ok=True)
        host.account_path.write_text(json.dumps({'account': rows}), encoding='utf-8')
        with host.lock:
            host.accounts = pageAPI.load_accounts(host)
        if names:
            samples = {bot.hash: names[bot.id] for bot in host.accounts.values() if bot.id in names}
            host.runtime['protocol'] = SimpleNamespace(
                account_activity=lambda: {bot.hash: time.monotonic() for bot in host.accounts.values()
                                          if bot.hash in samples and (online is None or bot.id in online)},
            )
            send = host.send_control

            def transport(action, key=None):
                if action != 'send' or key.get('data', {}).get('action') != 'account_nickname_request':
                    return send(action, key)
                request = key['data']
                host.Proc_info.rx_queue.put(OlivOS.API.Control.packet('send', {
                    'target': {'type': 'webUI', 'fliter': 'rx_only'},
                    'data': {'action': 'account_nickname_reply', 'request_id': request['request_id'],
                             'hash': request['hash'], 'nickname': samples[request['hash']]},
                }))

            monkeypatch.setattr(host, 'send_control', transport)
        set_viewport(browser, width, height, mobile_device=width <= 800)
        browser.open_sidebar()
        browser.click('[data-page="accounts"]')
        browser.wait.until(lambda _: browser.driver.execute_script('''
            const path = new URL('/api/accounts/nicknames', location.href).href;
            return performance.getEntriesByName(path).length > 0;
        '''))
        assert account_order(browser) == [row['id'] for row in rows]
        return browser

    return open_list


def protocol_account(account_id, category):
    row = transfer_account(account_id)
    if category == 'napcat':
        row.update(model_type='napcat_default')
    elif category == 'qqguild':
        row.update(platform_type='qqGuild', sdk_type='qqGuildv2_link', model_type='public',
                   server=dict(row['server'], auto=True, type='websocket'))
    return row


def pick_category(browser, title):
    browser.click('#account-category')
    option = browser.wait.until(lambda _: browser.driver.execute_script('''
        const menu = document.querySelector('.select-menu');
        if (!menu || menu.getAnimations().some(animation => animation.playState !== 'finished')) return null;
        return [...menu.querySelectorAll('[role="option"]')].find(item => item.textContent === arguments[0])?.id;
    ''', title))
    browser.click(f'#{option}')


def test_account_lookup_searches_real_nickname_and_raw_category(open_accounts):
    browser = open_accounts([
        protocol_account(61001, 'napcat'), protocol_account(61002, 'qqguild'), protocol_account(61003, 'napcat'),
    ], names={61001: '星河一号', 61002: '星河二号'})
    browser.wait.until(lambda _: '星河二号' in browser.text('#account-rows'))
    assert browser.text('#account-search-toggle') == '搜索账号'
    browser.click('#account-search-toggle')
    assert browser.attribute('#account-search-toggle', 'aria-expanded') == 'true'
    assert browser.driver.execute_script('return document.activeElement.id') == 'account-search'
    browser.find('#account-search').send_keys('星河 QQGUILD')
    assert account_order(browser) == [61002]
    assert browser.text('.account-nickname') == '星河二号'
    browser.click('#account-search-toggle')
    browser.click('#account-search-toggle')
    browser.find('#account-search').send_keys('61003 NAPCAT')
    assert account_order(browser) == [61003]
    assert not browser.driver.execute_script('return !!document.querySelector(".account-nickname")')


def test_open_account_search_finds_a_bot_after_it_comes_online(open_accounts):
    online = set()
    browser = open_accounts([protocol_account(61001, 'napcat')], names={61001: '星河一号'}, online=online)
    browser.click('#account-search-toggle')
    browser.find('#account-search').send_keys('星河')
    assert browser.text('#account-rows') == '没有符合条件的账号。'
    online.add(61001)
    browser.wait.until(lambda _: account_order(browser) == [61001])
    assert browser.text('.account-nickname') == '星河一号'


def test_account_category_menu_closes_when_other_window_changes_choices(open_accounts):
    browser = open_accounts([protocol_account(62001, 'qqguild'), protocol_account(62002, 'napcat')])
    browser.click('#account-category')
    assert browser.attribute('#account-category', 'aria-expanded') == 'true'
    host = browser.host
    with host.lock:
        host.account_path.write_text(json.dumps({'account': [protocol_account(62002, 'napcat')]}), encoding='utf-8')
        host.accounts = pageAPI.load_accounts(host)
    host.publish('events', {'type': 'accounts'})
    browser.wait.until(lambda _: account_order(browser) == [62002])
    assert browser.attribute('#account-category', 'aria-expanded') == 'false'
    pick_category(browser, 'onebotV11/Http/NapCat')
    assert account_order(browser) == [62002]


def test_account_category_combines_with_search_selects_and_deletes_the_visible_account(open_accounts):
    browser = open_accounts([
        protocol_account(62001, 'qqguild'), protocol_account(62002, 'napcat'),
        protocol_account(62003, 'qqguild'), protocol_account(62004, 'napcat'),
    ])
    pick_category(browser, 'onebotV11/Http/NapCat')
    assert account_order(browser) == [62002, 62004]
    assert browser.text('#account-filter-note') == '筛选时不能调整顺序'
    assert not browser.find('#account-rows .account-drag-handle').is_enabled()
    browser.click('#accounts-select-all')
    assert browser.text('#export-accounts-copy') == '复制所选 (2)'
    assert selected_accounts(browser) == [62002, 62004]
    browser.click('#account-search-toggle')
    browser.find('#account-search').send_keys('62004')
    assert account_order(browser) == [62004]
    assert selected_accounts(browser) == [62004]
    assert browser.text('#export-accounts-copy') == '复制所选 (1)'
    browser.click('#account-rows .actions button.danger')
    assert '62004' in browser.text('#account-delete-dialog')
    browser.click('#account-delete-confirm')
    assert browser.text('#account-rows') == '没有符合条件的账号。'
    assert not browser.find('#export-accounts-copy').is_enabled()
    browser.click('#account-search-toggle')
    pick_category(browser, '全部分类')
    assert account_order(browser) == [62001, 62002, 62003]
    browser.click('#save-accounts')
    browser.wait.until(lambda _: not browser.text('#accounts-dirty'))
    assert [row['id'] for row in account_file_rows(browser.host)] == [62001, 62002, 62003]


def account_scroll(browser):
    return browser.driver.execute_script('''
        const scroller = document.getElementById('page-scroll');
        return {top: scroller.scrollTop, max: scroller.scrollHeight - scroller.clientHeight,
                overflow: scroller.scrollWidth - scroller.clientWidth};
    ''')


def tap_account_control(browser, selector):
    driver = browser.driver
    point = browser.wait.until(lambda _: driver.execute_script('''
        const button = document.querySelector(arguments[0]);
        const rect = button.getBoundingClientRect();
        const x = rect.left + rect.width / 2;
        const y = rect.top + rect.height / 2;
        return document.elementFromPoint(x, y) === button ? {x, y} : null;
    ''', selector))
    driver.execute_cdp_cmd('Input.dispatchTouchEvent', {'type': 'touchStart', 'touchPoints': [point]})
    driver.execute_cdp_cmd('Input.dispatchTouchEvent', {'type': 'touchEnd', 'touchPoints': []})


@pytest.mark.parametrize('mobile,tail', [(False, False), (False, True), (True, False), (True, True)])
def test_account_removal_and_save_keep_actual_scroll(open_accounts, mobile, tail):
    ids = list(range(63000, 63027))
    browser = open_accounts([transfer_account(account_id) for account_id in ids],
                            width=390 if mobile else 1200, height=640)
    target = len(ids) if tail else 15
    selector = f'#account-rows > .account-card:nth-child({target}) .actions button.danger'
    browser.driver.execute_script('''
        document.querySelector(arguments[0]).scrollIntoView({block: 'center', inline: 'nearest'});
    ''', selector)
    browser.wait.until(lambda _: browser.find('#back-to-top').is_displayed())
    if tail:
        browser.driver.execute_script('''
            const scroller = document.getElementById('page-scroll');
            scroller.scrollTop = scroller.scrollHeight;
        ''')
    before = account_scroll(browser)
    assert before['top'] > 200
    assert (before['top'] == before['max']) == tail
    assert before['overflow'] == 0
    if mobile:
        browser.driver.execute_cdp_cmd('Emulation.setTouchEmulationEnabled', {'enabled': True, 'maxTouchPoints': 1})

    def activate(control):
        if mobile:
            tap_account_control(browser, control)
        else:
            browser.click(control)

    activate(selector)
    browser.wait.until(lambda _: browser.find('#account-delete-dialog').is_displayed())
    assert str(ids[target - 1]) in browser.text('#account-delete-dialog')
    assert account_scroll(browser) == before
    assert account_order(browser) == ids and not browser.text('#accounts-dirty')
    if mobile and tail:
        activate('#account-delete-cancel')
        browser.wait.until(lambda _: not browser.find('#account-delete-dialog').is_displayed())
        assert account_scroll(browser) == before
        assert account_order(browser) == ids and not browser.text('#accounts-dirty')
        activate(selector)
        browser.wait.until(lambda _: browser.find('#account-delete-dialog').is_displayed())
        assert account_scroll(browser) == before
    activate('#account-delete-confirm')
    browser.wait.until(lambda _: not browser.find('#account-delete-dialog').is_displayed())
    remaining = [account_id for i, account_id in enumerate(ids, 1) if i != target]
    assert account_order(browser) == remaining
    after = account_scroll(browser)
    assert after['top'] == min(before['top'], after['max'])
    assert after['overflow'] == 0
    # 从视口外激活保存，专测异步响应重绘，不让 WebDriver 自动滚到工具栏。
    browser.driver.execute_script("document.getElementById('save-accounts').click()")
    browser.wait.until(lambda _: not browser.text('#accounts-dirty'))
    assert [row['id'] for row in account_file_rows(browser.host)] == remaining
    saved = account_scroll(browser)
    assert saved['top'] == min(after['top'], saved['max'])
    assert saved['overflow'] == 0


def test_mobile_account_dock_keeps_last_card_reachable_and_can_discard(open_accounts):
    ids = list(range(64000, 64008))
    browser = open_accounts([transfer_account(account_id) for account_id in ids], width=320, height=640)
    driver = browser.driver
    first_switch = '#account-rows .account-card:first-child .switch'
    browser.click(first_switch)
    browser.wait.until(lambda _: browser.find('#accounts-dirty-bar').is_displayed())
    assert browser.attribute(first_switch, 'checked') is None
    driver.execute_script("document.getElementById('page-scroll').scrollTop = 240")
    browser.wait.until(lambda _: browser.find('#back-to-top').is_displayed())
    driver.execute_script('''
        const scroll = document.getElementById('page-scroll');
        scroll.scrollTop = scroll.scrollHeight;
    ''')
    assert driver.execute_script('''
        const deleteButton = [...document.querySelectorAll('.account-card .actions button.danger')].at(-1);
        const rect = deleteButton.getBoundingClientRect();
        const target = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2);
        return deleteButton.contains(target);
    ''')
    browser.click('#back-to-top')
    browser.wait.until(lambda _: account_scroll(browser)['top'] == 0
                       and not browser.find('#back-to-top').is_displayed())
    browser.click('#accounts-discard')
    browser.wait.until(lambda _: not browser.find('#accounts-dirty-bar').is_displayed())
    assert browser.attribute(first_switch, 'checked') == 'true'
    assert account_order(browser) == ids
