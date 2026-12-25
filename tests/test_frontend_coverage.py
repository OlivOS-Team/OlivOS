# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   tests/test_frontend_coverage.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   WebUI 前端覆盖率采集辅助函数的单元测试。
'''

import gzip
import json
from types import SimpleNamespace

import pytest

import webui_test_support
from frontend_coverage_support import (
    filter_coverage_scripts,
    prepare_frontend_coverage,
    reset_raw_coverage,
    write_coverage_payload,
)
from webui_test_support import ChromeSession, login_ui


class FakeSwitchTo:
    def __init__(self):
        self.selected = None

    def window(self, handle):
        self.selected = handle


class FakeDriver:
    def __init__(self, coverage_result=None):
        self.coverage_result = coverage_result or {'result': []}
        self.commands = []
        self._window_handles = ['main']
        self.switch_to = FakeSwitchTo()

    @property
    def window_handles(self):
        return self._window_handles

    def execute_cdp_cmd(self, command, params):
        self.commands.append((command, params))
        if command == 'Profiler.takePreciseCoverage':
            return self.coverage_result
        return {}


class FailingDriver(FakeDriver):
    """模拟 Profiler 启动失败的浏览器驱动。"""

    def execute_cdp_cmd(self, command, params):
        if command == 'Profiler.enable':
            raise RuntimeError('profiler unavailable')
        return super().execute_cdp_cmd(command, params)


@pytest.mark.parametrize('recovers', [True, False])
def test_login_ui_retries_input_readiness_and_reports_final_page_state(monkeypatch, recovers):
    from selenium.common.exceptions import TimeoutException
    from selenium.webdriver.support import ui

    refreshes, submissions, observations = [], [], []
    field = SimpleNamespace(clear=lambda: None, send_keys=lambda value: None)
    submit = SimpleNamespace(click=lambda: submissions.append(True))
    driver = SimpleNamespace(
        refresh=lambda: refreshes.append(True),
        find_element=lambda by, selector: field if selector == 'token' else submit,
        execute_script=lambda script: observations.append(True) or {
            'href': 'http://fixture.invalid/', 'readyState': 'complete', 'loggedIn': bool(submissions),
            'loginVisible': not submissions, 'error': '', 'submitDisabled': False,
        },
    )

    class Wait:
        def __init__(self, driver, timeout):
            pass

        def until(self, condition, message):
            if message == '登录页输入框未出现':
                if not refreshes or not recovers:
                    raise TimeoutException(message)
                return field
            return condition(driver)

    monkeypatch.setattr(ui, 'WebDriverWait', Wait)
    if recovers:
        login_ui(driver, 'fixture-password')
        assert submissions == [True]
    else:
        with pytest.raises(AssertionError, match='fixture.invalid.*登录页输入框未出现'):
            login_ui(driver, 'fixture-password')
        assert submissions == []
    assert refreshes == [True]
    assert observations


def test_filter_coverage_scripts_keeps_only_webui_scripts():
    # 只保留 app.js 与 theme.js，排除插件、Service Worker 和第三方脚本。
    result = [
        {'url': 'http://127.0.0.1:2048/static/app.js', 'functions': [{'functionName': 'a'}]},
        {'url': 'http://127.0.0.1:2048/static/theme.js?version=1', 'functions': []},
        {'url': 'http://127.0.0.1:2048/static/timezone-cities-zh.js', 'functions': []},
        {'url': 'http://127.0.0.1:2048/service-worker.js', 'functions': []},
        {'url': 'chrome-extension://demo/inject.js', 'functions': []},
    ]
    scripts, ignored = filter_coverage_scripts(result)
    assert [item['name'] for item in scripts] == ['app.js', 'theme.js']
    assert ignored == 3


def test_write_coverage_payload_uses_gzip_and_preserves_metadata(tmp_path):
    # raw 报告必须是可解压 JSON，并保留测试节点、结果和脚本数据。
    path = write_coverage_payload(
        tmp_path,
        nodeid='tests/test_webui_navigation.py::test_example',
        outcome='passed',
        scripts=[{'name': 'app.js', 'url': 'http://127.0.0.1/static/app.js', 'functions': []}],
        ignored_script_count=2,
        collected_at='2026-11-25T00:00:00+00:00',
    )
    payload = json.loads(gzip.decompress(path.read_bytes()))
    assert payload['nodeid'] == 'tests/test_webui_navigation.py::test_example'
    assert payload['outcome'] == 'passed'
    assert payload['ignored_script_count'] == 2
    assert payload['scripts'][0]['name'] == 'app.js'
    assert path.parent.name == 'raw' and path.suffix == '.gz'


def test_write_coverage_payload_keeps_same_timestamp_chunks(tmp_path, monkeypatch):
    # 同一 nodeid/outcome/时间戳连续写入正常负载与 incomplete 标记时不能互相覆盖。
    import frontend_coverage_support

    monkeypatch.setattr(frontend_coverage_support.time, 'time_ns', lambda: 123)
    first = write_coverage_payload(
        tmp_path, nodeid='tests/test_example.py::test_case', outcome='passed',
        scripts=[], collected_at='2026-11-25T00:00:00+00:00',
    )
    second = write_coverage_payload(
        tmp_path, nodeid='tests/test_example.py::test_case', outcome='passed',
        scripts=[], collected_at='2026-11-25T00:00:00+00:00',
    )
    assert first != second
    assert len(list((tmp_path / 'raw').glob('*.gz'))) == 2


def test_chrome_session_starts_precise_coverage_before_navigation(tmp_path, monkeypatch):
    # 必须实际走浏览器打开流程：Profiler 在首次导航前启动，否则首页脚本会缺失。
    from selenium import webdriver

    class RecordingDriver(FakeDriver):
        def get(self, url):
            self.commands.append(('navigate', url))

    driver = RecordingDriver()
    monkeypatch.delenv('OLIVOS_CHROMEDRIVER', raising=False)
    monkeypatch.delenv('OLIVOS_CHROME_BINARY', raising=False)
    monkeypatch.setattr(webdriver, 'Chrome', lambda service=None, options=None: driver)
    session = ChromeSession(tmp_path)
    session.coverage_enabled = True
    session.coverage_directory = tmp_path / 'coverage'
    assert session.open() is driver
    driver.get('http://127.0.0.1:2048/')
    assert driver.commands == [
        ('Profiler.enable', {}),
        ('Profiler.startPreciseCoverage', {'callCount': True, 'detailed': True}),
        ('navigate', 'http://127.0.0.1:2048/'),
    ]


def test_chrome_session_filters_and_writes_taken_coverage(tmp_path):
    # 用例结束时只写入 WebUI 脚本，并记录测试节点与结果。
    session = ChromeSession(tmp_path)
    session.driver = FakeDriver({'result': [
        {'url': 'http://127.0.0.1/static/app.js', 'scriptId': '1', 'functions': []},
        {'url': 'chrome-extension://demo/inject.js', 'scriptId': '2', 'functions': []},
    ]})
    session.coverage_enabled = True
    session.coverage_directory = tmp_path / 'coverage'
    session.coverage_open = True
    session.set_coverage_context('tests/test_example.py::test_case', 'passed')
    path = session.take_coverage()
    payload = json.loads(gzip.decompress(path.read_bytes()))
    assert payload['nodeid'] == 'tests/test_example.py::test_case'
    assert payload['outcome'] == 'passed'
    assert payload['ignored_script_count'] == 1
    assert [item['name'] for item in payload['scripts']] == ['app.js']


def test_chrome_session_writes_incomplete_when_browser_is_closed(tmp_path):
    # 浏览器已关闭时仍写 incomplete 标记，避免报告把缺失片段当成完整。
    class ClosedDriver(FakeDriver):
        @property
        def window_handles(self):
            raise RuntimeError('browser is closed')

    session = ChromeSession(tmp_path)
    session.driver = ClosedDriver()
    session.coverage_enabled = True
    session.coverage_directory = tmp_path / 'coverage'
    session.coverage_open = True
    session.set_coverage_context('tests/test_example.py::test_case', 'passed')
    path = session.take_coverage()
    payload = json.loads(gzip.decompress(path.read_bytes()))
    assert payload['scripts'] == []
    assert 'no active browser window' in payload['error']
    assert session.coverage_errors == [
        'take: no active browser window',
        'incomplete: take: no active browser window',
    ]


def test_chrome_session_open_discards_stale_driver_without_coverage_or_double_quit(tmp_path, monkeypatch):
    # 旧 driver 已失效时跳过覆盖率采集，但仍 quit 一次以释放残留浏览器进程。
    from selenium import webdriver
    from selenium.common.exceptions import WebDriverException

    class StaleDriver(FakeDriver):
        def __init__(self):
            super().__init__()
            self.quit_calls = 0

        @property
        def window_handles(self):
            raise WebDriverException('fixture stale session')

        def quit(self):
            self.quit_calls += 1

    replacement = FakeDriver()
    replacement.set_page_load_timeout = lambda value: None
    replacement.set_script_timeout = lambda value: None
    monkeypatch.delenv('OLIVOS_CHROMEDRIVER', raising=False)
    monkeypatch.delenv('OLIVOS_CHROME_BINARY', raising=False)
    monkeypatch.setattr(webdriver, 'Chrome', lambda service=None, options=None: replacement)
    stale = StaleDriver()
    session = ChromeSession(tmp_path)
    session.coverage_enabled = True
    session.coverage_open = True
    session.set_coverage_context('tests/test_example.py::test_case', 'passed')
    session.driver = stale
    assert session.open() is replacement
    assert stale.commands == []
    assert stale.quit_calls == 1
    assert session.driver is replacement


def test_chrome_session_open_retries_renderer_disconnect(tmp_path, monkeypatch):
    # Windows CI 重开浏览器时 renderer 偶发尚未就绪，应等待后重试创建会话。
    from selenium import webdriver
    from selenium.common.exceptions import SessionNotCreatedException

    replacement = FakeDriver()
    attempts, delays = [], []
    transient = SessionNotCreatedException(
        'session not created\nfrom disconnected: unable to connect to renderer')

    def fake_chrome(service=None, options=None):
        attempts.append(True)
        if len(attempts) == 1:
            raise transient
        return replacement

    monkeypatch.delenv('OLIVOS_CHROMEDRIVER', raising=False)
    monkeypatch.delenv('OLIVOS_CHROME_BINARY', raising=False)
    monkeypatch.setattr(webdriver, 'Chrome', fake_chrome)
    monkeypatch.setattr(webui_test_support.time, 'sleep', delays.append)
    session = ChromeSession(tmp_path)
    assert session.open() is replacement
    assert len(attempts) == 2
    assert delays == [webui_test_support.SESSION_START_RETRY_DELAY]
    assert session.driver is replacement


def test_chrome_session_open_stops_retrying_renderer_disconnect_after_limit(tmp_path, monkeypatch):
    # renderer 持续无法连接时最多按退避启动三次，不无限重试。
    from selenium import webdriver
    from selenium.common.exceptions import SessionNotCreatedException

    attempts, delays = [], []

    def fake_chrome(service=None, options=None):
        attempts.append(True)
        raise SessionNotCreatedException(
            'session not created\nfrom disconnected: unable to connect to renderer')

    monkeypatch.delenv('OLIVOS_CHROMEDRIVER', raising=False)
    monkeypatch.delenv('OLIVOS_CHROME_BINARY', raising=False)
    monkeypatch.setattr(webdriver, 'Chrome', fake_chrome)
    monkeypatch.setattr(webui_test_support.time, 'sleep', delays.append)
    session = ChromeSession(tmp_path)
    with pytest.raises(SessionNotCreatedException):
        session.open()
    assert len(attempts) == webui_test_support.SESSION_START_ATTEMPTS
    assert delays == [
        webui_test_support.SESSION_START_RETRY_DELAY,
        webui_test_support.SESSION_START_RETRY_DELAY * 2,
    ]
    assert session.driver is None


def test_chrome_session_open_does_not_retry_configuration_errors(tmp_path, monkeypatch):
    # 版本不匹配等配置错误不属于瞬态失败，应立即抛出而不是等待重试。
    from selenium import webdriver
    from selenium.common.exceptions import SessionNotCreatedException

    attempts, delays = [], []

    def fake_chrome(service=None, options=None):
        attempts.append(True)
        raise SessionNotCreatedException(
            'session not created: This version of ChromeDriver only supports Chrome version 158')

    monkeypatch.delenv('OLIVOS_CHROMEDRIVER', raising=False)
    monkeypatch.delenv('OLIVOS_CHROME_BINARY', raising=False)
    monkeypatch.setattr(webdriver, 'Chrome', fake_chrome)
    monkeypatch.setattr(webui_test_support.time, 'sleep', delays.append)
    session = ChromeSession(tmp_path)
    with pytest.raises(SessionNotCreatedException):
        session.open()
    assert len(attempts) == 1
    assert delays == []


def test_chrome_session_close_can_skip_intermediate_coverage(tmp_path, monkeypatch):
    # 跳过覆盖率时应连存活探测一起跳过，避免无响应的 driver 拖住重开。
    calls = []

    class UnresponsiveDriver(FakeDriver):
        @property
        def window_handles(self):
            raise RuntimeError('probe should be skipped')

        def quit(self):
            calls.append('quit')

    session = ChromeSession(tmp_path)
    session.driver = UnresponsiveDriver()
    session.coverage_enabled = True
    session.coverage_open = True
    monkeypatch.setattr(session, 'take_coverage', lambda: calls.append('coverage'))
    session.close(take_coverage=False)
    assert calls == ['quit']
    assert session.driver is None
    assert session.coverage_open is False


def test_chrome_session_close_quits_after_probe_error(tmp_path):
    # 存活探测抛出任意异常时仍要清空 driver 并 quit，避免 open() 无法替换失效会话。
    calls = []

    class BrokenDriver(FakeDriver):
        @property
        def window_handles(self):
            raise RuntimeError('probe failed')

        def quit(self):
            calls.append('quit')

    session = ChromeSession(tmp_path)
    session.driver = BrokenDriver()
    session.coverage_enabled = True
    session.coverage_open = True
    session.set_coverage_context('tests/test_example.py::test_case', 'passed')
    session.close()
    assert calls == ['quit']
    assert session.driver is None
    assert session.coverage_open is False
    assert 'take: no active browser window' in session.coverage_errors


def test_chrome_session_close_skips_probe_when_coverage_disabled(tmp_path):
    # 覆盖率关闭时 teardown 不应再发 window_handles 探测。
    calls = []
    probes = []

    class UnresponsiveDriver(FakeDriver):
        @property
        def window_handles(self):
            probes.append(True)
            raise RuntimeError('probe should be skipped')

        def quit(self):
            calls.append('quit')

    session = ChromeSession(tmp_path)
    session.driver = UnresponsiveDriver()
    session.coverage_enabled = False
    session.coverage_open = True
    session.close()
    assert calls == ['quit']
    assert probes == []
    assert session.coverage_errors == []


def test_chrome_session_quit_is_bounded_and_stops_service(tmp_path):
    # quit 无响应时使用更短的命令超时，并停止 ChromeDriver 服务。
    class Executor:
        def __init__(self):
            self.timeouts = []

        def set_timeout(self, value):
            self.timeouts.append(value)

    class Service:
        def __init__(self):
            self.stopped = False

        def stop(self):
            self.stopped = True

    class Driver:
        def __init__(self):
            self.command_executor = Executor()
            self.service = Service()
            self.quit_saw_timeout = False

        def quit(self):
            self.quit_saw_timeout = self.command_executor.timeouts == [10]
            raise RuntimeError('unresponsive')

    session = ChromeSession(tmp_path)
    driver = Driver()
    session._quit_driver(driver)
    assert driver.command_executor.timeouts == [10]
    assert driver.quit_saw_timeout is True
    assert driver.service.stopped is True


def test_chrome_session_close_cleans_up_after_malformed_coverage_response(tmp_path):
    # 覆盖率响应格式异常时 close 仍要清空 driver 并 quit。
    calls = []

    class MalformedDriver(FakeDriver):
        def execute_cdp_cmd(self, command, params):
            if command == 'Profiler.takePreciseCoverage':
                self.commands.append((command, params))
                return []
            return super().execute_cdp_cmd(command, params)

        def quit(self):
            calls.append('quit')

    session = ChromeSession(tmp_path)
    session.driver = MalformedDriver()
    session.coverage_enabled = True
    session.coverage_directory = tmp_path / 'coverage'
    session.coverage_open = True
    session.set_coverage_context('tests/test_example.py::test_case', 'passed')
    session.close()
    assert calls == ['quit']
    assert session.driver is None
    assert any('malformed' in error for error in session.coverage_errors)


def test_chrome_session_marker_failure_does_not_persist_complete_payload(tmp_path, monkeypatch):
    # incomplete 标记写失败时不能只留下脚本负载，否则报告会当成完整覆盖。
    script = {
        'url': 'http://127.0.0.1/static/app.js', 'scriptId': '1',
        'functions': [{'functionName': 'app', 'ranges': [{'startOffset': 0, 'endOffset': 1, 'count': 1}],
                       'isBlockCoverage': False}],
    }
    session = ChromeSession(tmp_path)
    session.driver = FakeDriver({'result': [script]})
    session.coverage_enabled = True
    session.coverage_directory = tmp_path / 'coverage'
    session.coverage_open = True
    session.coverage_incomplete = 'old failure'
    session.set_coverage_context('tests/test_example.py::test_case', 'passed')
    monkeypatch.setattr(session, '_write_incomplete_coverage', lambda *args, **kwargs: None)
    assert session.take_coverage() is None
    assert not (tmp_path / 'coverage' / 'raw').exists()
    pending = session.coverage_pending
    assert pending[:3] == ('tests/test_example.py::test_case', 'passed', 'old failure')
    assert pending[3] and pending[4] == 0


def test_chrome_session_writes_incomplete_when_driver_gone_after_reopen(tmp_path):
    # 旧浏览器采集失败且新浏览器不可用时，仍要留下 incomplete 标记。
    session = ChromeSession(tmp_path)
    session.coverage_enabled = True
    session.coverage_directory = tmp_path / 'coverage'
    session.coverage_nodeid = 'tests/test_example.py::test_case'
    session.coverage_incomplete = 'old failure'
    session.driver = None
    path = session.take_coverage()
    payload = json.loads(gzip.decompress(path.read_bytes()))
    assert payload['scripts'] == []
    assert 'old failure' in payload['error']


def test_chrome_session_reopen_marks_coverage_incomplete(tmp_path):
    # 重开浏览器后保留新浏览器覆盖率，同时明确写入 incomplete 标记。
    script = {
        'url': 'http://127.0.0.1/static/app.js', 'scriptId': '1',
        'functions': [{'functionName': 'app', 'ranges': [{'startOffset': 0, 'endOffset': 1, 'count': 1}],
                       'isBlockCoverage': False}],
    }
    session = ChromeSession(tmp_path)
    session.driver = FakeDriver({'result': [script]})
    session.coverage_enabled = True
    session.coverage_directory = tmp_path / 'coverage'
    session.coverage_open = True
    session.set_coverage_context('tests/test_example.py::test_case', 'passed')
    session.coverage_incomplete = 'browser reopened; pre-reopen segment not merged'
    session.take_coverage()
    payloads = [json.loads(gzip.decompress(path.read_bytes()))
                for path in (tmp_path / 'coverage' / 'raw').glob('*.gz')]
    normal = [payload for payload in payloads if payload['scripts'] and not payload['error']]
    marker = [payload for payload in payloads if payload['error']]
    assert normal and marker
    assert 'reopened' in marker[0]['error']


def test_chrome_session_reopen_marker_keeps_ignored_count(tmp_path):
    # 没有匹配脚本时，incomplete 标记仍要保留被忽略脚本数量。
    session = ChromeSession(tmp_path)
    session.driver = FakeDriver({'result': [
        {'url': 'chrome-extension://demo/inject.js', 'scriptId': '2', 'functions': []},
    ]})
    session.coverage_enabled = True
    session.coverage_directory = tmp_path / 'coverage'
    session.coverage_open = True
    session.set_coverage_context('tests/test_example.py::test_case', 'passed')
    session.coverage_incomplete = 'browser reopened; pre-reopen segment not merged'
    path = session.take_coverage()
    payload = json.loads(gzip.decompress(path.read_bytes()))
    assert payload['scripts'] == []
    assert payload['ignored_script_count'] == 1
    assert 'reopened' in payload['error']


def test_chrome_session_flushes_pending_marker_under_original_nodeid(tmp_path):
    # 标记写失败后重试时，必须回到原始 nodeid，不能归到下一个测试。
    script = {
        'url': 'http://127.0.0.1/static/app.js', 'scriptId': '1',
        'functions': [{'functionName': 'app', 'ranges': [{'startOffset': 0, 'endOffset': 1, 'count': 1}],
                       'isBlockCoverage': False}],
    }
    session = ChromeSession(tmp_path)
    session.driver = FakeDriver({'result': [script]})
    session.coverage_enabled = True
    session.coverage_directory = tmp_path / 'coverage'
    session.coverage_open = True
    session.coverage_pending = ('tests/test_example.py::test_old', 'failed', 'old failure', [], 0)
    session.set_coverage_context('tests/test_example.py::test_new', 'passed')
    session.take_coverage()
    payloads = [json.loads(gzip.decompress(path.read_bytes()))
                for path in (tmp_path / 'coverage' / 'raw').glob('*.gz')]
    by_node = {payload['nodeid']: payload for payload in payloads}
    assert by_node['tests/test_example.py::test_old']['error'] == 'old failure'
    assert by_node['tests/test_example.py::test_old']['outcome'] == 'failed'
    assert by_node['tests/test_example.py::test_new']['scripts'][0]['name'] == 'app.js'


def test_chrome_session_flushes_pending_scripts_under_original_nodeid(tmp_path):
    # 标记失败时已采集的脚本和 ignored 计数随 pending 保存，重试仍写回原测试。
    script = {
        'name': 'app.js', 'url': 'http://127.0.0.1/static/app.js', 'scriptId': '1',
        'functions': [{'functionName': 'app', 'ranges': [{'startOffset': 0, 'endOffset': 1, 'count': 1}],
                       'isBlockCoverage': False}],
    }
    session = ChromeSession(tmp_path)
    session.driver = FakeDriver({'result': [script]})
    session.coverage_enabled = True
    session.coverage_directory = tmp_path / 'coverage'
    session.coverage_open = True
    session.coverage_pending = (
        'tests/test_example.py::test_old', 'failed', 'old failure', [script], 1)
    session.set_coverage_context('tests/test_example.py::test_new', 'passed')
    session.take_coverage()
    payloads = [json.loads(gzip.decompress(path.read_bytes()))
                for path in (tmp_path / 'coverage' / 'raw').glob('*.gz')]
    old = [payload for payload in payloads if payload['nodeid'].endswith('test_old')]
    new = [payload for payload in payloads if payload['nodeid'].endswith('test_new')]
    assert any(payload['scripts'] and payload['ignored_script_count'] == 1 for payload in old)
    assert any(payload['error'] == 'old failure' and payload['ignored_script_count'] == 0 for payload in old)
    assert new[0]['scripts'][0]['name'] == 'app.js'


def test_chrome_session_incomplete_marker_does_not_duplicate_ignored_count(tmp_path):
    # ignored 计数只写在脚本负载里，incomplete 标记不能重复计数。
    session = ChromeSession(tmp_path)
    session.driver = FakeDriver({'result': [
        {'url': 'http://127.0.0.1/static/app.js', 'scriptId': '1',
         'functions': [{'functionName': 'app', 'ranges': [{'startOffset': 0, 'endOffset': 1, 'count': 1}],
                        'isBlockCoverage': False}]},
        {'url': 'chrome-extension://demo/inject.js', 'scriptId': '2', 'functions': []},
    ]})
    session.coverage_enabled = True
    session.coverage_directory = tmp_path / 'coverage'
    session.coverage_open = True
    session.coverage_incomplete = 'browser reopened'
    session.set_coverage_context('tests/test_example.py::test_case', 'passed')
    session.take_coverage()
    payloads = [json.loads(gzip.decompress(path.read_bytes()))
                for path in (tmp_path / 'coverage' / 'raw').glob('*.gz')]
    normal = next(payload for payload in payloads if payload['scripts'])
    marker = next(payload for payload in payloads if payload['error'])
    assert normal['ignored_script_count'] == 1
    assert marker['ignored_script_count'] == 0


def test_chrome_session_reopen_reason_keeps_new_collection_error(tmp_path):
    # 重开提示不能掩盖替换浏览器自己的采集错误。
    session = ChromeSession(tmp_path)
    session.driver = FakeDriver()
    session.coverage_enabled = True
    session.coverage_directory = tmp_path / 'coverage'
    session.coverage_open = False
    session.coverage_incomplete = 'browser reopened'
    session.set_coverage_context('tests/test_example.py::test_case', 'passed')
    path = session.take_coverage()
    payload = json.loads(gzip.decompress(path.read_bytes()))
    assert 'browser reopened' in payload['error']
    assert 'Chrome DevTools' in payload['error']


def test_chrome_session_writes_incomplete_payload_when_profiler_start_fails(tmp_path):
    # Profiler 启动失败时仍要留下不完整记录，避免报告把缺失当成完整覆盖。
    session = ChromeSession(tmp_path)
    session.driver = FailingDriver()
    session.coverage_enabled = True
    session.coverage_directory = tmp_path / 'coverage'
    assert session.start_coverage() is False
    session.set_coverage_context('tests/test_example.py::test_case', 'passed')
    path = session.take_coverage()
    payload = json.loads(gzip.decompress(path.read_bytes()))
    assert payload['nodeid'] == 'tests/test_example.py::test_case'
    assert payload['scripts'] == []
    assert 'profiler unavailable' in payload['error']


def test_chrome_session_writes_incomplete_payload_when_no_scripts_match(tmp_path):
    # 只采集到非 WebUI 脚本时也要写入不完整记录，并保留被忽略的脚本数量。
    session = ChromeSession(tmp_path)
    session.driver = FakeDriver({'result': [
        {'url': 'chrome-extension://demo/inject.js', 'scriptId': '2', 'functions': []},
    ]})
    session.coverage_enabled = True
    session.coverage_directory = tmp_path / 'coverage'
    session.coverage_open = True
    session.set_coverage_context('tests/test_example.py::test_case', 'passed')
    path = session.take_coverage()
    payload = json.loads(gzip.decompress(path.read_bytes()))
    assert payload['scripts'] == []
    assert payload['ignored_script_count'] == 1
    assert '未采集到 WebUI 脚本' in payload['error']


def test_reset_raw_coverage_removes_previous_run(tmp_path):
    # 新会话开始前清空 raw 目录，但不应删除输出目录中的其它文件。
    previous = write_coverage_payload(
        tmp_path,
        nodeid='tests/test_example.py::test_old',
        outcome='passed',
        scripts=[],
    )
    kept = tmp_path / 'keep.txt'
    kept.write_text('keep', encoding='utf-8')
    reset_raw_coverage(tmp_path)
    assert not previous.exists()
    assert not previous.parent.exists()
    assert kept.is_file()


def test_prepare_frontend_coverage_clears_raw_when_enabled(tmp_path, monkeypatch):
    # 开启覆盖率时，会话入口必须清掉上一次运行留下的 raw 数据。
    previous = write_coverage_payload(
        tmp_path,
        nodeid='tests/test_example.py::test_old',
        outcome='passed',
        scripts=[],
    )
    monkeypatch.setenv('OLIVOS_WEBUI_COVERAGE', '1')
    monkeypatch.setenv('OLIVOS_WEBUI_COVERAGE_DIR', str(tmp_path))
    prepare_frontend_coverage()
    assert not previous.exists()


def test_prepare_frontend_coverage_keeps_raw_when_disabled(tmp_path, monkeypatch):
    # 未开启覆盖率时不应清理目录，避免影响用户已有的报告数据。
    previous = write_coverage_payload(
        tmp_path,
        nodeid='tests/test_example.py::test_old',
        outcome='passed',
        scripts=[],
    )
    monkeypatch.delenv('OLIVOS_WEBUI_COVERAGE', raising=False)
    monkeypatch.setenv('OLIVOS_WEBUI_COVERAGE_DIR', str(tmp_path))
    prepare_frontend_coverage()
    assert previous.is_file()


def test_chrome_session_updates_instance_client_config_without_touching_sibling(tmp_path):
    # 两个 ChromeSession 并存时，改写超时必须只作用在当前驱动的 _client_config 上。
    class Executor:
        def __init__(self, timeout):
            self._client_config = SimpleNamespace(timeout=timeout)

        def set_timeout(self, value):
            raise AssertionError('should not call deprecated classmethod set_timeout')

    class ConfigDriver(FakeDriver):
        def __init__(self, timeout):
            super().__init__()
            self.command_executor = Executor(timeout)

        def execute_cdp_cmd(self, command, params):
            if command == 'Profiler.takePreciseCoverage':
                assert self.command_executor._client_config.timeout == 30
            return super().execute_cdp_cmd(command, params)

    first = ChromeSession(tmp_path / 'first')
    first.driver = ConfigDriver(90)
    first.coverage_enabled = True
    first.coverage_directory = tmp_path / 'coverage'
    first.coverage_open = True
    first.set_coverage_context('tests/test_example.py::test_isolation', 'passed')

    sibling = ChromeSession(tmp_path / 'sibling')
    sibling.driver = ConfigDriver(45)

    first.take_coverage()
    assert first.driver.command_executor._client_config.timeout == 90
    assert sibling.driver.command_executor._client_config.timeout == 45


def test_chrome_session_quit_stops_real_service_process_tree_without_shutdown_http(tmp_path, monkeypatch):
    # quit 失败且 service 持有真实子进程时，直接终止进程树，不走无超时的 /shutdown。
    import webui_test_support

    stopped = []

    class RealLikeService:
        def __init__(self):
            self.process = SimpleNamespace(pid=424242, stdin=None, stdout=None, stderr=None)
            self.log_output = None

        def stop(self):
            raise AssertionError('must not invoke unbounded Service.stop() /shutdown HTTP call')

    class HangingDriver:
        def __init__(self):
            self.command_executor = SimpleNamespace(_client_config=SimpleNamespace(timeout=120))
            self.service = RealLikeService()

        def quit(self):
            assert self.command_executor._client_config.timeout == 10
            raise TimeoutError('quit timed out')

    monkeypatch.setattr(webui_test_support, 'stop_process_tree', lambda process: stopped.append(process.pid))
    session = ChromeSession(tmp_path)
    session._quit_driver(HangingDriver())
    assert stopped == [424242]
    assert session.coverage_errors == []


def test_disable_executor_read_retries_blocks_get_and_delete_timeout_retries():
    from urllib3.exceptions import ReadTimeoutError
    from webui_test_support import _disable_executor_read_retries

    class FakeConn:
        def __init__(self):
            self.cleared = False

        def clear(self):
            self.cleared = True

    class FakeExecutor:
        def __init__(self):
            self._client_config = SimpleNamespace(keep_alive=True, init_args_for_pool_manager={})
            self._conn = FakeConn()
            self.captured_retries = None

        def _get_connection_manager(self):
            args = self._client_config.init_args_for_pool_manager['init_args_for_pool_manager']
            self.captured_retries = args['retries']
            return FakeConn()

    old_conn = FakeExecutor()
    previous = old_conn._conn
    _disable_executor_read_retries(old_conn)
    assert previous.cleared is True
    retries = old_conn.captured_retries
    assert retries is not None
    for method in ('GET', 'DELETE'):
        with pytest.raises(ReadTimeoutError):
            retries.increment(method=method, error=ReadTimeoutError(None, 'http://127.0.0.1/', 'timeout'))


def test_chrome_session_ensure_window_ignores_disappearing_extra_tab(tmp_path):
    from selenium.common.exceptions import NoSuchWindowException

    class FlakyTabsDriver(FakeDriver):
        def __init__(self):
            super().__init__()
            self._window_handles = ['main', 'gone']
            self.closed = []

        def close(self):
            self.closed.append(self.switch_to.selected)
            raise NoSuchWindowException('already closed')

    session = ChromeSession(tmp_path)
    driver = FlakyTabsDriver()
    session.driver = driver
    assert session.ensure_window() is driver
    assert driver.closed == ['gone']
    assert driver.switch_to.selected == 'main'
