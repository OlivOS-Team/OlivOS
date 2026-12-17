# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   tests/test_plugin_market.py
@Author    :   OlivOS-Team
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   WebUI 插件市场配置、多源目录缓存、下载候选、校验与生命周期的离线回归测试
'''

import copy
import hashlib
import io
import json
import queue
import threading
import time
import zipfile

import pytest
import requests

from OlivOS.core.info import infoAPI
from OlivOS.webUI import pluginFileAPI, pluginMarketAPI
from webui_test_support import make_host


NAMESPACE = 'MarketFixture'
OFFICIAL_ID = 'olivos-official'
OFFICIAL_URL = pluginMarketAPI.OFFICIAL_SOURCE_URL


def plugin_members(namespace=NAMESPACE, version='1.0', svn=1, extra_manifest=None):
    manifest = {
        'name': 'Market fixture',
        'namespace': namespace,
        'version': version,
        'svn': svn,
        'priority': 30000,
        'support': [],
        'compatible_svn': infoAPI.OlivOS_SVN_Compatible,
    }
    if extra_manifest:
        manifest.update(extra_manifest)
    return {
        'app.json': json.dumps(manifest, ensure_ascii=False),
        '__init__.py': b'from . import main\n',
        'main.py': b'class Event:\n    @staticmethod\n    def init(plugin_event, Proc):\n        pass\n',
    }


def zip_bytes(members):
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return output.getvalue()


def market_asset(raw_bytes, namespace=NAMESPACE, **overrides):
    asset = {
        'filename': f'{namespace}.opk',
        'size': len(raw_bytes),
        'sha256': hashlib.sha256(raw_bytes).hexdigest(),
        'origin_url': f'https://github.com/OlivOS-Team/{namespace}/releases/download/v1/{namespace}.opk',
        'direct_urls': [],
        'allow_proxy_rewrite': True,
    }
    asset.update(overrides)
    return asset


def entry_raw(namespace=NAMESPACE, *, name='Market Fixture', version='1.0', svn=1, asset=None,
              dependencies=None, tags=(), category='utility', trust_tier='official',
              status='active', status_reason='', detail_url=None, versions=None, **latest_extra):
    latest = {
        'channel': 'stable',
        'version': version,
        'svn': svn,
        'tag': f'{namespace}-v{version}-svn{svn}',
        'published_at': '2026-12-01T00:00:00Z',
        'compatible_svn': infoAPI.OlivOS_SVN_Compatible,
        'min_olivos_svn': 0,
        'asset': asset or {},
        'dependencies': dependencies or {'plugins': [], 'optional_plugins': [], 'conflicts': [], 'python': []},
        'audit': {'has_binaries': False, 'binary_files': [], 'checked_at': '2026-12-01T00:00:00Z', 'ci_passed': True},
        'features': {'has_webui': False, 'has_menu': False, 'has_schedule': False},
    }
    latest.update(latest_extra)
    return {
        'namespace': namespace,
        'name': name,
        'author': 'OlivOS-Team',
        'summary': f'{namespace} summary',
        'category': category,
        'tags': list(tags),
        'license': 'AGPL-3.0',
        'trust_tier': trust_tier,
        'status': status,
        'status_reason': status_reason,
        'icon_url': '',
        'links': {'repository': f'https://github.com/OlivOS-Team/{namespace}'},
        'detail_url': detail_url
        if detail_url is not None
        else f'https://plugin.olivos.run/api/v1/feed/details/{namespace}.json',
        'latest': latest,
        'versions': versions or [latest],
    }


def index_raw(plugins, *, source_id='olivos-official', name='OlivOS 官方源',
              generated_at='2026-12-17T00:00:00Z', ttl_seconds=3600, mirrors_url=None,
              schema_version=1):
    document = {
        'schema_version': schema_version,
        'source_id': source_id,
        'name': name,
        'generated_at': generated_at,
        'ttl_seconds': ttl_seconds,
        'plugins': plugins,
    }
    if mirrors_url is not None:
        document['mirrors_url'] = mirrors_url
    return json.dumps(document, ensure_ascii=False).encode('utf-8')


class FakeResponse:
    """requests.Response 最小替身：只需要代码实际读取的字段。"""

    def __init__(self, status_code=200, body=b'', *, headers=None, chunks=None, url=''):
        self.status_code = status_code
        self.headers = requests.structures.CaseInsensitiveDict(headers or {})
        self._body = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode('utf-8')
        self._chunks = chunks
        self.url = url
        self.closed = False

    def json(self):
        return json.loads(self._body.decode('utf-8'))

    def iter_content(self, chunk_size=64 * 1024):
        if self._chunks is not None:
            for chunk in self._chunks:
                if isinstance(chunk, Exception):
                    raise chunk
                yield chunk
            return
        for index in range(0, len(self._body), chunk_size):
            yield self._body[index:index + chunk_size]

    def close(self):
        self.closed = True


class FakeSession:
    """按 URL 前缀返回预定响应的请求会话替身，可记录每次请求。"""

    def __init__(self, routes=None):
        self.routes = routes or {}
        self.calls = []
        self.headers = {}
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.closed = True
        return False

    def request(self, method, url, headers=None, timeout=30, stream=False, allow_redirects=False):
        self.calls.append({
            'method': method,
            'url': url,
            'headers': dict(headers or {}),
            'timeout': timeout,
            'stream': stream,
        })
        handler = None
        for prefix, candidate in self.routes.items():
            if url.startswith(prefix):
                handler = candidate
                break
        if handler is None:
            raise requests.ConnectionError(f'no fixture route for {url}')
        if callable(handler):
            result = handler(self, method, url, headers or {})
        else:
            result = handler
        if isinstance(result, list):
            result = result.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def close(self):
        self.closed = True

    @property
    def trust_env(self):
        return True

    @trust_env.setter
    def trust_env(self, value):
        pass


@pytest.fixture
def host(tmp_path):
    # 与真实运行一致：plugin/app 作为现有分类根目录存在，批量校验才可定位上传目标
    (tmp_path / 'plugin/app').mkdir(parents=True, exist_ok=True)
    service = make_host(root_path=tmp_path, rx_queue=queue.Queue(), control_queue=queue.Queue())
    yield service
    service.on_terminate()


@pytest.fixture
def client(host):
    client = host.app.test_client()
    client.environ_base['HTTP_X_AUTH_TOKEN'] = host.test_token
    return client


@pytest.fixture
def manager(host):
    manager = host.plugin_market
    yield manager
    manager.shutdown()


def install_fake_network(monkeypatch, routes):
    """给 pluginMarketAPI 的 HTTP 会话换成本地替身，避免任何真实网络请求。"""
    sessions = []

    def factory(network_conf=None):
        session = FakeSession(routes)
        sessions.append(session)
        return session

    monkeypatch.setattr(pluginMarketAPI, 'create_http_session', factory)
    monkeypatch.setattr(pluginMarketAPI, 'resolve_host_ips', lambda hostname, port=443: ['93.184.216.34'])
    return sessions


def wait_for_task(manager, task_id, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        task = manager.tasks.get(task_id)
        if task and task['status'] in ('done', 'failed', 'cancelled'):
            return task
        time.sleep(0.02)
    raise AssertionError(f'task {task_id} did not finish')


# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------

def test_config_defaults_and_env_overrides(host, manager, monkeypatch):
    document, effective, revision, overrides, error = manager.get_effective_config()
    assert error is None
    assert document['download_mode'] == 'frontend'
    assert document['sources'][0]['id'] == OFFICIAL_ID
    assert document['sources'][0]['url'] == OFFICIAL_URL
    assert document['sources'][0]['builtin'] is True
    assert overrides == {}

    monkeypatch.setenv('OLIVOS_MARKET_DOWNLOAD_MODE', 'backend')
    monkeypatch.setenv('OLIVOS_MARKET_PROVIDER_SOURCE_URL', 'https://provider.example/feed/index.json')
    _, effective, _, overrides, _ = manager.get_effective_config()
    assert effective['download_mode'] == 'backend'
    assert overrides['download_mode'] == 'backend'
    assert effective['sources'][0]['id'] == pluginMarketAPI.PROVIDER_SOURCE_ID
    assert effective['sources'][0]['priority'] == 0
    assert effective['sources'][0]['ephemeral'] is True
    assert effective['sources'][1]['id'] == OFFICIAL_ID


def test_config_rejects_invalid_values():
    with pytest.raises(pluginMarketAPI.MarketError):
        pluginMarketAPI.validate_and_normalize_market_config({'download_mode': 'weird'})
    with pytest.raises(pluginMarketAPI.MarketError):
        pluginMarketAPI.validate_and_normalize_market_config({
            'sources': [{'id': OFFICIAL_ID, 'url': 'http://insecure.example/feed.json'}],
        })
    with pytest.raises(pluginMarketAPI.MarketError):
        pluginMarketAPI.validate_and_normalize_market_config({
            'sources': [
                {'id': OFFICIAL_ID, 'url': OFFICIAL_URL},
                {'id': 'dup', 'url': 'https://a.example/feed.json'},
                {'id': 'dup', 'url': 'https://b.example/feed.json'},
            ],
        })
    with pytest.raises(pluginMarketAPI.MarketError):
        pluginMarketAPI.validate_and_normalize_market_config({
            'sources': [{'id': 'only-custom', 'url': 'https://a.example/feed.json'}],
        })
    with pytest.raises(pluginMarketAPI.MarketError):
        pluginMarketAPI.validate_and_normalize_market_config({
            'sources': [pluginMarketAPI.BUILTIN_OFFICIAL_SOURCE],
            'backend_network': {'proxy_mode': 'custom', 'custom_proxy': ''},
        })


@pytest.mark.parametrize('overrides', [
    {'backend_network': {'custom_proxy': 'http://proxy.example:bad'}},
    {'backend_network': {'custom_proxy': 'http://[broken'}},
    {'mirror': {'custom_mirrors': [{'id': 'custom', 'type': 'template', 'name': 'Mirror',
                                    'template': 'https://mirror.example/{url_typo}'}]}},
    {'default_target_dir': 'C:/plugins'},
    {'default_target_dir': '/plugins'},
    {'default_target_dir': 'foo/../plugins'},
])
def test_market_invalid_settings_do_not_change_revision(client, overrides):
    path = '/api/plugins/market/config'
    initial = client.get(path).json
    config = dict(initial['persisted_config'], **overrides)
    response = client.put(path, json={'revision': initial['revision'], 'config': config})
    assert response.status_code == 400
    assert response.json['code'] == 'market_error'
    assert client.get(path).json['revision'] == initial['revision']


def test_config_put_revision_conflict_and_backup(host, client, manager):
    initial = client.get('/api/plugins/market/config')
    assert initial.status_code == 200
    revision = initial.json['revision']
    payload = copy.deepcopy(initial.json['persisted_config'])
    payload['download_mode'] = 'backend'
    saved = client.put('/api/plugins/market/config', json={'revision': revision, 'config': payload})
    assert saved.status_code == 200
    assert saved.json['persisted_config']['download_mode'] == 'backend'
    assert saved.json['revision'] != revision

    stale = client.put('/api/plugins/market/config', json={'revision': revision, 'config': payload})
    assert stale.status_code == 409
    assert stale.json['conflict'] is True

    config_path = host.root / 'conf/plugin_market.json'
    assert config_path.is_file()

    # 第二次保存才会把旧文件留作 .webui-backup 备份
    payload2 = copy.deepcopy(saved.json['persisted_config'])
    payload2['download_mode'] = 'frontend'
    saved2 = client.put('/api/plugins/market/config', json={'revision': saved.json['revision'], 'config': payload2})
    assert saved2.status_code == 200
    backup = host.root / 'conf/plugin_market.json.webui-backup'
    assert backup.is_file()
    assert json.loads(backup.read_text(encoding='utf-8'))['download_mode'] == 'backend'

    bad = client.put('/api/plugins/market/config', json={
        'revision': saved2.json['revision'],
        'config': {'download_mode': 'bogus'},
    })
    assert bad.status_code == 400


def test_config_get_recovers_corrupted_file(host, client):
    path = host.root / 'conf/plugin_market.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{not json', encoding='utf-8')
    response = client.get('/api/plugins/market/config')
    assert response.status_code == 200
    assert response.json['config_error']
    assert response.json['config']['download_mode'] == 'frontend'


# ---------------------------------------------------------------------------
# 目录 / 多源 / 缓存
# ---------------------------------------------------------------------------

def make_source(source_id, name, url, priority, *, fallback=None):
    return {
        'id': source_id,
        'name': name,
        'url': url,
        'fallback_urls': fallback or [],
        'builtin': False,
        'enabled': True,
        'priority': priority,
        'allow_private_network': False,
    }


def write_config(host, sources, **rest):
    builtin = copy.deepcopy(pluginMarketAPI.BUILTIN_OFFICIAL_SOURCE)
    if not any(item['id'] == OFFICIAL_ID for item in sources):
        # 持久化配置缺失内置源时会被恢复；这里显式带上并禁用，保证测试只走自定义源。
        builtin['enabled'] = False
        sources = [builtin, *sources]
    config = {
        'schema_version': 1,
        'download_mode': 'frontend',
        'sources': sources,
        'mirror': {'strategy': 'auto', 'selected_id': '', 'custom_mirrors': []},
        'backend_network': {'proxy_mode': 'direct', 'custom_proxy': '', 'timeout_seconds': 15},
    }
    config.update(rest)
    pluginMarketAPI.save_market_config_document(host.root, config)
    return config


def test_catalog_single_source_conditional_request_and_304(host, manager, monkeypatch):
    asset = market_asset(zip_bytes(plugin_members()))
    body = index_raw([entry_raw(asset=asset)])
    responses = [
        FakeResponse(200, body, headers={'ETag': '"v1"', 'Last-Modified': 'Wed, 17 Dec 2026 00:00:00 GMT'}),
        FakeResponse(304, b''),
    ]
    sessions = install_fake_network(monkeypatch, {
        OFFICIAL_URL: lambda session, method, url, headers: responses.pop(0),
    })

    first = manager.get_catalog(refresh=False)
    assert first['ok'] is True
    assert first['source_id'] == OFFICIAL_ID
    assert first['generated_at'] == '2026-12-17T00:00:00Z'
    assert first['fetched_at']
    assert first['stale'] is False
    assert [item['namespace'] for item in first['plugins']] == [NAMESPACE]
    assert sessions[0].calls[0]['headers'].get('If-None-Match') is None

    # TTL 命中时不发请求
    second = manager.get_catalog(refresh=False)
    assert second['fetched_at'] == first['fetched_at']
    assert len(sessions) == 1

    # refresh 强制重验证，带条件请求头，304 只更新时间
    third = manager.get_catalog(refresh=True)
    assert third['ok'] is True
    assert sessions[-1].calls[0]['headers']['If-None-Match'] == '"v1"'
    assert sessions[-1].calls[0]['headers']['If-Modified-Since'] == 'Wed, 17 Dec 2026 00:00:00 GMT'
    assert third['plugins'][0]['latest']['version'] == '1.0'
    assert third['stale'] is False


def test_catalog_falls_back_to_fallback_url_and_keeps_stale_cache(host, manager, monkeypatch):
    asset = market_asset(zip_bytes(plugin_members()))
    body = index_raw([entry_raw(asset=asset)])
    source = make_source('custom', 'Custom', 'https://primary.example/feed.json', 1,
                         fallback=['https://fallback.example/feed.json'])
    write_config(host, [source])
    state = {'calls': 0}

    def primary(session, method, url, headers):
        state['calls'] += 1
        raise requests.ConnectionError('primary down')

    def fallback(session, method, url, headers):
        state['calls'] += 1
        return FakeResponse(200, body, headers={'ETag': '"fb"'})

    sessions = install_fake_network(monkeypatch, {
        'https://primary.example/': primary,
        'https://fallback.example/': fallback,
    })
    catalog = manager.get_catalog()
    assert catalog['source_id'] == 'custom'
    urls = [call['url'] for call in sessions[0].calls]
    assert urls[0].startswith('https://primary.example/')
    assert urls[1].startswith('https://fallback.example/')
    assert catalog['stale'] is False

    # 源失败且已有缓存：保留旧缓存并标记 stale + 记录错误
    for prefix in list(sessions[0].routes):
        sessions[0].routes[prefix] = FakeResponse(500, b'error')
    stale = manager.get_catalog(refresh=True)
    assert stale['stale'] is True
    assert stale['errors']
    assert stale['plugins'][0]['namespace'] == NAMESPACE
    assert state['calls'] >= 2


def test_catalog_does_not_reuse_fallback_validator_for_primary(manager, monkeypatch):
    primary = [FakeResponse(503), FakeResponse(200, index_raw([entry_raw(version='2')]))]
    sessions = install_fake_network(monkeypatch, {
        OFFICIAL_URL: primary,
        pluginMarketAPI.OFFICIAL_FALLBACK_URL: FakeResponse(200, index_raw([entry_raw()]), headers={'ETag': 'v1'}),
    })
    assert manager.get_catalog()['plugins'][0]['latest']['version'] == '1.0'
    assert manager.get_catalog(refresh=True)['plugins'][0]['latest']['version'] == '2'
    assert 'If-None-Match' not in sessions[-1].calls[0]['headers']


@pytest.mark.parametrize('failure', ['oversize', 'disconnect'])
def test_catalog_stream_failure_uses_fallback(manager, monkeypatch, failure):
    monkeypatch.setattr(pluginMarketAPI, 'MAX_INDEX_BYTES', 4096)
    chunk = b'x' * 4097 if failure == 'oversize' else requests.ConnectionError('disconnected')
    bad = FakeResponse(chunks=[chunk])
    sessions = install_fake_network(monkeypatch, {
        OFFICIAL_URL: bad,
        pluginMarketAPI.OFFICIAL_FALLBACK_URL: FakeResponse(200, index_raw([entry_raw()])),
    })
    assert manager.get_catalog()['plugins'][0]['namespace'] == NAMESPACE
    assert bad.closed and all(call['stream'] for call in sessions[0].calls)


def test_source_replacement_excludes_old_catalog_detail_and_mirrors(host, manager, monkeypatch):
    old = make_source('same', 'Old', 'https://old.example/feed', 1)
    new = make_source('same', 'New', 'https://new.example/feed', 1)
    write_config(host, [old])
    old_entry = entry_raw(detail_url='https://old.example/detail', asset=market_asset(b'old'))
    new_entry = entry_raw(detail_url='https://new.example/detail', asset=market_asset(b'new'))
    doc = copy.deepcopy(pluginMarketAPI.BUILTIN_MIRRORS_DOC)
    doc['mirrors'][0]['name'] = 'Old mirror'
    install_fake_network(monkeypatch, {
        old['url']: FakeResponse(200, index_raw([old_entry], mirrors_url='https://old.example/mirrors')),
        new['url']: FakeResponse(200, index_raw([new_entry])),
        old_entry['detail_url']: FakeResponse(200, {'description': 'Old'}),
        new_entry['detail_url']: FakeResponse(200, {'description': 'New'}),
        'https://old.example/mirrors': FakeResponse(200, doc),
    })
    assert manager.get_catalog()['mirrors']['mirrors'][0]['name'] == 'Old mirror'
    assert manager.get_detail(NAMESPACE)['description'] == 'Old'
    write_config(host, [new])
    spec = manager._resolve_install_spec({'namespace': NAMESPACE, 'source_id': 'same'})
    assert spec['asset']['sha256'] == hashlib.sha256(b'new').hexdigest()
    assert manager.get_detail(NAMESPACE)['description'] == 'New'
    assert manager.get_catalog()['mirrors']['mirrors'][0]['name'] != 'Old mirror'


def test_detail_stream_disconnect_returns_upstream_error(client, monkeypatch):
    entry = entry_raw()
    detail = FakeResponse(chunks=[requests.ConnectionError('interrupted')])
    sessions = install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, index_raw([entry])), entry['detail_url']: detail,
    })
    response = client.get('/api/plugins/market/detail', query_string={'namespace': NAMESPACE})
    assert response.status_code == 502 and response.json['code'] == 'market_upstream_error'
    assert detail.closed and sessions[-1].calls[0]['stream']


def test_catalog_failure_without_cache_returns_502(manager, monkeypatch):
    install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(503, b'busy'),
    })
    with pytest.raises(pluginMarketAPI.MarketUpstreamError):
        manager.get_catalog()


def test_catalog_merges_multiple_sources_by_priority_with_available_sources(host, manager, monkeypatch):
    raw_a = zip_bytes(plugin_members(version='1.0', svn=1))
    raw_b = zip_bytes(plugin_members(version='2.0', svn=2))
    source_a = make_source('source-a', 'Source A', 'https://a.example/feed.json', 20)
    source_b = make_source('source-b', 'Source B', 'https://b.example/feed.json', 5)
    write_config(host, [source_a, source_b])

    doc_a = index_raw(
        [entry_raw(asset=market_asset(raw_a, version='1.0', svn=1), version='1.0', svn=1,
                   detail_url='https://a.example/details/MarketFixture.json',
                   trust_tier='community')],
        source_id='source-a', name='Source A',
    )
    doc_b = index_raw(
        [entry_raw(asset=market_asset(raw_b, version='2.0', svn=2), version='2.0', svn=2,
                   detail_url='https://b.example/details/MarketFixture.json',
                   trust_tier='verified')],
        source_id='source-b', name='Source B',
    )
    install_fake_network(monkeypatch, {
        'https://a.example/': FakeResponse(200, doc_a),
        'https://b.example/': FakeResponse(200, doc_b),
    })

    catalog = manager.get_catalog()
    assert [item['id'] for item in catalog['sources']] == ['source-b', 'source-a']
    plugin = catalog['plugins'][0]
    assert plugin['source_id'] == 'source-b'
    assert plugin['trust_tier'] == 'verified'
    assert plugin['latest']['version'] == '2.0'
    variants = plugin['available_sources']
    assert [item['source_id'] for item in variants] == ['source-b', 'source-a']
    assert variants[0]['trust_tier'] == 'verified'
    assert variants[1]['trust_tier'] == 'community'
    assert variants[1]['latest']['version'] == '1.0'


def test_catalog_skips_broken_source_but_keeps_others(host, manager, monkeypatch):
    raw = zip_bytes(plugin_members())
    source_ok = make_source('ok', 'OK', 'https://ok.example/feed.json', 10)
    source_bad = make_source('bad', 'Bad', 'https://bad.example/feed.json', 1)
    write_config(host, [source_bad, source_ok])
    doc = index_raw([entry_raw(asset=market_asset(raw))], source_id='ok', name='OK')
    install_fake_network(monkeypatch, {
        'https://bad.example/': FakeResponse(500, b'broken'),
        'https://ok.example/': FakeResponse(200, doc),
    })

    catalog = manager.get_catalog()
    assert catalog['ok'] is True
    errors = catalog['errors']
    assert [item['source_id'] for item in errors] == ['bad']
    assert catalog['plugins'][0]['namespace'] == NAMESPACE


@pytest.mark.parametrize('available', [True, False])
def test_catalog_single_flight_coalesces_concurrent_refreshes(manager, monkeypatch, available):
    from concurrent.futures import ThreadPoolExecutor

    started, waiting = threading.Event(), threading.Event()
    condition = manager._source_condition(OFFICIAL_ID)
    wait = condition.wait

    def wait_for_peer(timeout=None):
        waiting.set()
        return wait(timeout)

    def slow(session, method, url, headers):
        started.set()
        assert waiting.wait(3)
        return FakeResponse(200, index_raw([entry_raw()])) if available else FakeResponse(503)

    monkeypatch.setattr(condition, 'wait', wait_for_peer)
    sessions = install_fake_network(monkeypatch, {OFFICIAL_URL: slow})
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(manager.get_catalog, refresh=True)
        assert started.wait(3)
        second = pool.submit(manager.get_catalog, refresh=True)
        for result in (first, second):
            if available:
                assert result.result(timeout=5)['plugins'][0]['namespace'] == NAMESPACE
            else:
                with pytest.raises(pluginMarketAPI.MarketUpstreamError):
                    result.result(timeout=5)
    assert sum(call['url'] == OFFICIAL_URL for session in sessions for call in session.calls) == 1


def test_mirrors_follow_source_priority_not_completion_order(host, manager, monkeypatch):
    sources = [make_source(key, key, f'https://{key}.example/feed', rank)
               for rank, key in enumerate(('primary', 'secondary'))]
    write_config(host, sources)
    routes = {}
    for src in sources:
        mirror_url = src['url'] + '/mirrors'
        doc = copy.deepcopy(pluginMarketAPI.BUILTIN_MIRRORS_DOC)
        doc['mirrors'][0]['name'] = src['name']
        routes[mirror_url] = FakeResponse(200, doc)
        routes[src['url']] = FakeResponse(200, index_raw([], mirrors_url=mirror_url))
    install_fake_network(monkeypatch, routes)
    for src in sources:
        manager.fetch_source(src)
    assert manager.get_catalog()['mirrors']['mirrors'][0]['name'] == 'primary'


# ---------------------------------------------------------------------------
# 详情 / 白名单 / 跨源
# ---------------------------------------------------------------------------

def test_detail_allows_only_cached_catalog_url(host, manager, monkeypatch):
    raw = zip_bytes(plugin_members())
    detail_url = 'https://plugin.olivos.run/api/v1/feed/details/MarketFixture.json'
    body = index_raw([entry_raw(asset=market_asset(raw))])
    detail = {
        'namespace': NAMESPACE,
        'description': 'Long description',
        'maintainers': [{'name': 'OlivOS-Team', 'github': 'OlivOS-Team'}],
        'latest': entry_raw(asset=market_asset(raw))['latest'],
    }
    install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, body),
        detail_url: FakeResponse(200, detail),
    })

    manager.get_catalog()
    result = manager.get_detail(NAMESPACE)
    assert result['description'] == 'Long description'
    assert result['maintainers'][0]['name'] == 'OlivOS-Team'

    with pytest.raises(pluginMarketAPI.MarketNotFoundError):
        manager.get_detail('NotExisting')
    with pytest.raises(pluginMarketAPI.MarketError):
        manager.get_detail('../escape')
    with pytest.raises(pluginMarketAPI.MarketError):
        manager.get_detail(NAMESPACE, source_id='bad id!')


def test_detail_rejects_url_outside_source_origin(host, manager, monkeypatch):
    raw = zip_bytes(plugin_members())
    detail_url = 'https://evil.example/details.json'
    body = index_raw([entry_raw(asset=market_asset(raw), detail_url=detail_url)])
    install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, body),
        detail_url: FakeResponse(200, {'namespace': NAMESPACE}),
    })
    manager.get_catalog()
    with pytest.raises(pluginMarketAPI.MarketSecurityError):
        manager.get_detail(NAMESPACE)


def test_detail_and_install_source_lock_prevents_mixing_sources(host, manager, monkeypatch):
    raw_a = zip_bytes(plugin_members(version='1.0', svn=1))
    raw_b = zip_bytes(plugin_members(version='2.0', svn=2))
    write_config(host, [
        make_source('source-a', 'Source A', 'https://a.example/feed.json', 10),
        make_source('source-b', 'Source B', 'https://b.example/feed.json', 5),
    ])
    doc_a = index_raw(
        [entry_raw(asset=market_asset(raw_a, version='1.0', svn=1), version='1.0', svn=1,
                   detail_url='https://a.example/details/MarketFixture.json')],
        source_id='source-a', name='Source A',
    )
    doc_b = index_raw(
        [entry_raw(asset=market_asset(raw_b, version='2.0', svn=2), version='2.0', svn=2,
                   detail_url='https://b.example/details/MarketFixture.json')],
        source_id='source-b', name='Source B',
    )
    install_fake_network(monkeypatch, {
        'https://a.example/': FakeResponse(200, doc_a),
        'https://b.example/': FakeResponse(200, doc_b),
    })
    manager.get_catalog()

    spec_default = manager._resolve_install_spec({'namespace': NAMESPACE})
    assert spec_default['source_id'] == 'source-b'
    assert spec_default['version'] == '2.0'
    assert spec_default['market_meta']['sha256'] == hashlib.sha256(raw_b).hexdigest()

    spec_a = manager._resolve_install_spec({'namespace': NAMESPACE, 'source_id': 'source-a'})
    assert spec_a['source_id'] == 'source-a'
    assert spec_a['version'] == '1.0'
    assert spec_a['market_meta']['sha256'] == hashlib.sha256(raw_a).hexdigest()

    # 伪造 sha256 / size 会被拒绝
    with pytest.raises(pluginMarketAPI.MarketSecurityError):
        manager._resolve_install_spec({'namespace': NAMESPACE, 'sha256': '0' * 64})
    with pytest.raises(pluginMarketAPI.MarketSecurityError):
        manager._resolve_install_spec({'namespace': NAMESPACE, 'size': 1})


# ---------------------------------------------------------------------------
# 下载候选 / 镜像 / RTT / 熔断
# ---------------------------------------------------------------------------

def test_candidate_order_direct_urls_then_mirrors_then_origin():
    asset = {
        'origin_url': 'https://github.com/OlivOS-Team/Demo/releases/download/v1/Demo.opk',
        'direct_urls': ['https://cos.example.com/Demo.opk'],
        'allow_proxy_rewrite': True,
    }
    mirror_config = {'strategy': 'auto', 'selected_id': '', 'custom_mirrors': []}
    probes = {
        'gh-proxy-com': {'ok': True, 'rtt_ms': 40},
        'ghfast-top': {'ok': True, 'rtt_ms': 30},
        'direct': {'ok': False, 'rtt_ms': None},
    }
    candidates = pluginMarketAPI.assemble_download_candidates(
        asset,
        mode='backend',
        mirror_config=mirror_config,
        probe_results=probes,
    )
    urls = [item['url'] for item in candidates]
    assert urls[0] == 'https://cos.example.com/Demo.opk'
    # 30ms 与 40ms 在 80ms 带宽内，按 priority 小的 gh-proxy-com(10) 优先于 ghfast-top(20)
    assert urls[1] == 'https://gh-proxy.com/https://github.com/OlivOS-Team/Demo/releases/download/v1/Demo.opk'
    assert urls[2] == 'https://ghfast.top/https://github.com/OlivOS-Team/Demo/releases/download/v1/Demo.opk'
    assert urls[-1] == asset['origin_url']


def test_candidate_direct_strategy_never_uses_mirrors():
    asset = {
        'origin_url': 'https://github.com/OlivOS-Team/Demo/releases/download/v1/Demo.opk',
        'direct_urls': [],
        'allow_proxy_rewrite': True,
    }
    candidates = pluginMarketAPI.assemble_download_candidates(
        asset,
        mode='backend',
        mirror_config={'strategy': 'direct', 'selected_id': '', 'custom_mirrors': []},
    )
    assert [item['url'] for item in candidates] == [asset['origin_url']]
    assert candidates[0]['mirror_id'] == 'direct'


def test_candidate_frontend_skips_cors_blocked_origin_and_respects_allow_proxy_rewrite():
    asset = {
        'origin_url': 'https://github.com/OlivOS-Team/Demo/releases/download/v1/Demo.opk',
        'direct_urls': [],
        'allow_proxy_rewrite': False,
    }
    frontend = pluginMarketAPI.assemble_download_candidates(
        asset,
        mode='frontend',
        mirror_config={'strategy': 'auto', 'selected_id': '', 'custom_mirrors': []},
    )
    # 不允许代理改写且直连被 CORS 阻塞 -> 无候选
    assert frontend == []

    backend = pluginMarketAPI.assemble_download_candidates(
        asset,
        mode='backend',
        mirror_config={'strategy': 'auto', 'selected_id': '', 'custom_mirrors': []},
    )
    assert [item['url'] for item in backend] == [asset['origin_url']]


def test_candidate_auto_manual_selection_and_breaker():
    asset = {
        'origin_url': 'https://github.com/OlivOS-Team/Demo/releases/download/v1/Demo.opk',
        'direct_urls': [],
        'allow_proxy_rewrite': True,
    }
    probes = {
        'gh-proxy-com': {'ok': True, 'rtt_ms': 120},
        'ghfast-top': {'ok': True, 'rtt_ms': 60},
    }
    # RTT 差超过 80ms 时严格按 RTT；差距在 80ms 内按 priority 小的优先
    candidates = pluginMarketAPI.assemble_download_candidates(
        asset, mode='backend',
        mirror_config={'strategy': 'auto', 'selected_id': '', 'custom_mirrors': []},
        probe_results=probes,
    )
    mirror_ids = [item['mirror_id'] for item in candidates]
    assert mirror_ids.index('gh-proxy-com') < mirror_ids.index('ghfast-top')

    manual = pluginMarketAPI.assemble_download_candidates(
        asset, mode='backend',
        mirror_config={'strategy': 'manual', 'selected_id': 'ghfast-top', 'custom_mirrors': []},
        probe_results=probes,
    )
    assert manual[0]['mirror_id'] == 'ghfast-top'

    broken = pluginMarketAPI.assemble_download_candidates(
        asset, mode='backend',
        mirror_config={'strategy': 'auto', 'selected_id': '', 'custom_mirrors': []},
        probe_results=probes,
        is_broken=lambda key: key == 'mirror:ghfast-top',
    )
    assert [item['mirror_id'] for item in broken] == ['gh-proxy-com', 'direct']


def test_circuit_breaker_trips_and_expires(host, manager):
    key = 'mirror:gh-proxy-com'
    assert manager.is_node_broken(key) is False
    manager.trip_node(key)
    assert manager.is_node_broken(key) is True
    manager.clear_node(key)
    assert manager.is_node_broken(key) is False
    manager.trip_node(key)
    manager.circuit_breaker[key] = time.monotonic() - 1
    assert manager.is_node_broken(key) is False


# ---------------------------------------------------------------------------
# SSRF / 重定向 / URL 安全
# ---------------------------------------------------------------------------

def test_https_url_validation_and_credentials():
    url = 'https://plugin.olivos.run/feed.json'
    assert pluginMarketAPI.validate_https_url(url) == url
    for bad in ('http://example.com/x', 'ftp://example.com/x', 'https://user:pass@example.com/x',
                'https://example.com/a b', '', None):
        with pytest.raises(pluginMarketAPI.MarketError):
            pluginMarketAPI.validate_https_url(bad)


@pytest.mark.parametrize('address', [
    '127.0.0.1', '10.0.0.4', '192.168.1.20', '172.16.0.9', '169.254.169.254',
    '::1', 'fe80::1', 'fc00::1', '0.0.0.0', '::ffff:127.0.0.1',
])
def test_ssrf_blocks_private_loopback_and_link_local(address):
    with pytest.raises(pluginMarketAPI.MarketSecurityError):
        pluginMarketAPI.verify_url_target('https://internal.example/a.opk', resolver=lambda host, port: [address])


def test_ssrf_allows_public_and_private_when_explicit():
    resolved = pluginMarketAPI.verify_url_target(
        'https://public.example/a.opk', resolver=lambda host, port: ['93.184.216.34'])
    assert resolved == 'https://public.example/a.opk'
    # 显式 allow_private_network 才放行回环/私网
    assert pluginMarketAPI.verify_url_target(
        'https://127.0.0.1/a.opk', allow_private_network=True) == 'https://127.0.0.1/a.opk'


def test_redirect_limit_and_hop_by_hop_validation(monkeypatch):
    hops = []

    def handler(session, method, url, headers):
        hops.append(url)
        index = len(hops) - 1
        return FakeResponse(302, b'', headers={'Location': f'https://hop{index + 1}.example/a'})

    routes = {'https://start.example/': handler}
    for index in range(1, 6):
        routes[f'https://hop{index}.example/'] = handler
    session = FakeSession(routes)
    with pytest.raises(pluginMarketAPI.MarketSecurityError):
        pluginMarketAPI.request_with_redirects(
            session, 'GET', 'https://start.example/a', resolver=lambda h, p: ['93.184.216.34'],
            max_redirects=3)
    assert len(hops) == 4

    # 重定向到私网地址会被拦截
    private_hops = []

    def private_handler(session, method, url, headers):
        private_hops.append(url)
        return FakeResponse(302, b'', headers={'Location': 'https://private.example/secret'})

    def resolver(hostname, port=443):
        return ['10.0.0.8'] if hostname == 'private.example' else ['93.184.216.34']

    session2 = FakeSession({'https://public.example/': private_handler})
    with pytest.raises(pluginMarketAPI.MarketSecurityError):
        pluginMarketAPI.request_with_redirects(session2, 'GET', 'https://public.example/a', resolver=resolver)
    assert private_hops == ['https://public.example/a']


def test_connected_peer_policy_closes_rejected_response():
    from types import SimpleNamespace

    response = FakeResponse()
    sock = SimpleNamespace(getpeername=lambda: ('127.0.0.1', 443))
    response.raw = SimpleNamespace(connection=SimpleNamespace(sock=sock))
    session = FakeSession({OFFICIAL_URL: response})
    with pytest.raises(pluginMarketAPI.MarketSecurityError):
        pluginMarketAPI.request_with_redirects(session, 'GET', OFFICIAL_URL, resolver=lambda h, p: ['93.184.216.34'])
    assert response.closed


def test_mirror_probe_uses_rtt_and_sha_verification(host, manager, monkeypatch):
    probe_body = b'hello world'
    probe_sha = hashlib.sha256(probe_body).hexdigest()
    doc = copy.deepcopy(pluginMarketAPI.BUILTIN_MIRRORS_DOC)
    doc['probe']['expected_sha256'] = probe_sha
    manager.mirrors_doc = doc
    install_fake_network(monkeypatch, {
        'https://raw.githubusercontent.com/': FakeResponse(200, probe_body),
        'https://gh-proxy.com/': FakeResponse(200, probe_body),
        'https://ghfast.top/': FakeResponse(200, b'tampered'),
    })
    result = manager.probe_mirrors()
    assert result['ok'] is True
    by_id = {item['id']: item for item in result['results']}
    assert by_id['gh-proxy-com']['ok'] is True
    assert by_id['gh-proxy-com']['rtt_ms'] is not None
    assert by_id['ghfast-top']['ok'] is False
    assert 'SHA-256' in by_id['ghfast-top']['error']


# ---------------------------------------------------------------------------
# 后端下载：Range / 校验 / 取消 / 暂存
# ---------------------------------------------------------------------------

def fake_index_for_asset(raw, **entry_overrides):
    asset = market_asset(raw)
    return index_raw([entry_raw(asset=asset, **entry_overrides)])


def test_backend_download_success_stages_and_publishes_events(host, client, manager, monkeypatch):
    raw = zip_bytes(plugin_members())
    body = fake_index_for_asset(raw)
    install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, body),
        'https://github.com/': FakeResponse(200, raw, chunks=[raw[:20], raw[20:]]),
    })
    manager.get_catalog()
    response = client.post('/api/plugins/market/install', json={'namespace': NAMESPACE})
    assert response.status_code == 202
    task_id = response.json['task_id']
    task = wait_for_task(manager, task_id)
    assert task['status'] == 'done'
    assert task['upload_id']
    assert (host.root / 'plugin/tmp/webui-stage' / task['upload_id'] / 'upload.opk').is_file()
    events = [item['type'] for item in host.snapshot('events')]
    assert 'market_task_progress' in events
    assert 'market_task_done' in events
    listed = client.get('/api/plugins/market/tasks').json['tasks']
    assert any(item['task_id'] == task_id and item['status'] == 'done' for item in listed)


def test_backend_download_resumes_partial_with_range_206(host, manager, monkeypatch):
    raw = zip_bytes(plugin_members())
    assert len(raw) > 64
    body = fake_index_for_asset(raw)
    split = 24
    requests_seen = []

    def proxy_download(session, method, url, headers):
        requests_seen.append(dict(headers))
        # 首个候选只发一部分后流中断，保留 .part
        return FakeResponse(200, b'', chunks=[raw[:split], requests.ConnectionError('stream cut')])

    def mirror_download(session, method, url, headers):
        requests_seen.append(dict(headers))
        # 下一个候选按 Range 续传，返回 206 + 正确 Content-Range
        return FakeResponse(
            206, b'',
            headers={
                'Content-Range': f'bytes {split}-{len(raw) - 1}/{len(raw)}',
                'Content-Length': str(len(raw) - split),
            },
            chunks=[raw[split:]],
        )

    install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, body),
        'https://gh-proxy.com/': proxy_download,
        'https://ghfast.top/': mirror_download,
        'https://github.com/': FakeResponse(500, b'none'),
    })
    manager.get_catalog()
    result = manager.enqueue_install({'namespace': NAMESPACE})
    task = wait_for_task(manager, result['task_id'])
    assert task['status'] == 'done', task
    assert task['resumed_from'] == split
    range_headers = [item.get('Range') for item in requests_seen if item.get('Range')]
    assert range_headers == [f'bytes={split}-']
    with (host.root / 'plugin/tmp/webui-stage' / task['upload_id'] / 'upload.opk').open('rb') as fp:
        assert fp.read() == raw


def test_backend_download_416_restarts_from_zero(host, manager, monkeypatch):
    raw = zip_bytes(plugin_members())
    body = fake_index_for_asset(raw)
    requests_seen = []

    def download(session, method, url, headers):
        requests_seen.append(dict(headers))
        if 'Range' in headers:
            return FakeResponse(416, b'')
        return FakeResponse(200, raw)

    # 第一个节点只返回前 10 字节，第二个节点拒绝续传后应从零重试。
    install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, body),
        'https://gh-proxy.com/': FakeResponse(200, raw[:10]),
        'https://ghfast.top/': download,
        'https://github.com/': FakeResponse(500, b'none'),
    })
    manager.get_catalog()
    result = manager.enqueue_install({'namespace': NAMESPACE})
    task = wait_for_task(manager, result['task_id'])
    assert task['status'] == 'done' and task['resumed_from'] == 0
    assert [headers.get('Range') for headers in requests_seen] == ['bytes=10-', None]
    assert (host.root / 'plugin/tmp/webui-stage' / task['upload_id'] / 'upload.opk').read_bytes() == raw


def test_market_404_does_not_disable_other_assets(manager, monkeypatch):
    raw = zip_bytes(plugin_members())
    asset = market_asset(raw, allow_proxy_rewrite=False)
    install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, index_raw([entry_raw(asset=asset)])),
        asset['origin_url']: [FakeResponse(404), FakeResponse(200, raw)],
    })
    first = wait_for_task(manager, manager.enqueue_install({'namespace': NAMESPACE})['task_id'])
    assert first['status'] == 'failed' and first['attempts'][0]['error'] == 'HTTP 404'
    second = wait_for_task(manager, manager.enqueue_install({'namespace': NAMESPACE})['task_id'])
    assert second['status'] == 'done'


@pytest.mark.parametrize('content_range', ['', 'bytes 1-9/10', 'bytes 10-20/*', 'bytes 10-20/999'])
def test_market_invalid_resume_skips_candidate(manager, monkeypatch, content_range):
    raw = zip_bytes(plugin_members())
    bad = FakeResponse(206, raw[10:], headers={'Content-Range': content_range})
    install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, fake_index_for_asset(raw)),
        'https://gh-proxy.com/': FakeResponse(200, raw[:10]),
        'https://ghfast.top/': bad,
        'https://github.com/': FakeResponse(200, raw),
    })
    task = wait_for_task(manager, manager.enqueue_install({'namespace': NAMESPACE})['task_id'])
    assert bad.closed and task['status'] == 'done' and task['mirror_id'] == 'direct'
    assert 'Invalid Content-Range' in task['attempts'][1]['error']


def test_market_batch_capacity_checked_before_enqueue(manager, monkeypatch):
    monkeypatch.setattr(pluginMarketAPI, 'MAX_RECENT_TASKS', 1)
    body = fake_index_for_asset(zip_bytes(plugin_members()))
    install_fake_network(monkeypatch, {OFFICIAL_URL: FakeResponse(200, body)})
    with pytest.raises(pluginMarketAPI.MarketError):
        manager.enqueue_install({'items': [{'namespace': NAMESPACE}, {'namespace': NAMESPACE}]})
    assert manager.list_tasks() == []


def test_market_cancel_while_waiting_for_stage(host, manager, monkeypatch):
    raw = zip_bytes(plugin_members())
    started, release, closed = threading.Event(), threading.Event(), threading.Event()

    class Download(FakeResponse):
        def close(self):
            super().close()
            closed.set()

    def download(session, method, url, headers):
        started.set()
        assert release.wait(3)
        return Download(200, raw)

    install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, fake_index_for_asset(raw)), 'https://gh-proxy.com/': download,
    })
    task_id = manager.enqueue_install({'namespace': NAMESPACE})['task_id']
    assert started.wait(3)
    with host.plugin_fs_lock:
        release.set()
        assert closed.wait(3)
        assert manager.cancel_task(task_id)['cancelled']
    task = wait_for_task(manager, task_id)
    assert task['status'] == 'cancelled' and task['upload_id'] is None
    assert not host.plugin_stage.active() and not list(manager.download_dir.glob('*.part'))


def test_market_release_uses_own_dependencies(manager, monkeypatch):
    historical = entry_raw(asset=market_asset(b'old'), dependencies={'plugins': [{'namespace': 'OldDep'}]})['latest']
    entry = entry_raw(version='2', versions=[historical], dependencies={'plugins': [{'namespace': 'NewDep'}]})
    install_fake_network(monkeypatch, {OFFICIAL_URL: FakeResponse(200, index_raw([entry]))})
    spec = manager._resolve_install_spec({'namespace': NAMESPACE, 'tag': historical['tag']})
    assert [dep['namespace'] for dep in spec['market_meta']['dependencies']['plugins']] == ['OldDep']


def test_runtime_skips_invalid_files_and_prefers_loaded_opk(client, host):
    root = host.root / 'plugin/app'
    (root / 'Broken.opk').write_bytes(b'not an archive')
    for svn in (1, 2):
        folder = root / f'v{svn}'
        folder.mkdir()
        (folder / f'{NAMESPACE}.opk').write_bytes(zip_bytes(plugin_members(svn=svn)))
    host.plugin_sources[NAMESPACE] = {'is_opk': True, 'path': f'v1/{NAMESPACE}.opk'}
    installed = client.get('/api/plugins/market/runtime').json['installed']
    assert 'Broken' not in installed
    assert installed[NAMESPACE]['svn'] == 1 and installed[NAMESPACE]['parent_dir'] == 'v1'
    assert len(installed[NAMESPACE]['opk_paths']) == 2


def test_backend_download_sha_mismatch_retries_from_scratch(host, manager, monkeypatch):
    raw = zip_bytes(plugin_members())
    body = fake_index_for_asset(raw)
    corrupt = bytearray(raw)
    corrupt[10] ^= 0xFF
    attempts = []

    def download(session, method, url, headers):
        attempts.append(url)
        return FakeResponse(200, bytes(corrupt) if len(attempts) == 1 else raw)

    install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, body),
        'https://gh-proxy.com/': download,
        'https://ghfast.top/': download,
        'https://github.com/': download,
    })
    manager.get_catalog()
    result = manager.enqueue_install({'namespace': NAMESPACE})
    task = wait_for_task(manager, result['task_id'], timeout=10)
    assert task['status'] == 'done', task
    assert len(attempts) >= 2


def test_backend_download_size_limit_and_oversized_response(host, manager, monkeypatch):
    raw = zip_bytes(plugin_members())
    body = fake_index_for_asset(raw, )
    install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, body),
        'https://gh-proxy.com/': FakeResponse(200, b'', chunks=[b'x' * (len(raw) + 100)]),
        'https://ghfast.top/': FakeResponse(200, b'', chunks=[b'x' * (len(raw) + 100)]),
        'https://github.com/': FakeResponse(200, b'', chunks=[b'x' * (len(raw) + 100)]),
    })
    manager.get_catalog()
    result = manager.enqueue_install({'namespace': NAMESPACE})
    task = wait_for_task(manager, result['task_id'])
    assert task['status'] == 'failed'
    assert not list(manager.download_dir.glob('*.part'))


def test_backend_download_cancel_cleans_temp_files_and_emits_event(host, client, manager, monkeypatch):
    raw = zip_bytes(plugin_members())
    body = fake_index_for_asset(raw)
    gate = threading.Event()

    def slow(session, method, url, headers):
        gate.wait(2)
        return FakeResponse(200, raw)

    install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, body),
        'https://gh-proxy.com/': slow,
        'https://ghfast.top/': slow,
        'https://github.com/': slow,
    })
    manager.get_catalog()
    result = manager.enqueue_install({'namespace': NAMESPACE})
    task_id = result['task_id']
    time.sleep(0.15)
    cancelled = client.post(f'/api/plugins/market/tasks/{task_id}/cancel')
    assert cancelled.status_code == 200
    gate.set()
    task = wait_for_task(manager, task_id)
    assert task['status'] == 'cancelled'
    assert task['cancelled'] is True
    assert not (manager.download_dir / f'{task_id}.part').exists()
    assert not (manager.download_dir / f'{task_id}.meta.json').exists()
    failed_events = [item for item in host.snapshot('events') if item['type'] == 'market_task_failed']
    assert any(item['task_id'] == task_id and item['cancelled'] for item in failed_events)


def test_install_rejects_blocked_and_unknown_plugin(host, manager, monkeypatch):
    raw = zip_bytes(plugin_members())
    body = index_raw([entry_raw(asset=market_asset(raw), status='blocked',
                                status_reason='security')])
    install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, body),
    })
    manager.get_catalog()
    with pytest.raises(pluginMarketAPI.MarketSecurityError):
        manager._resolve_install_spec({'namespace': NAMESPACE})
    with pytest.raises(pluginMarketAPI.MarketNotFoundError):
        manager._resolve_install_spec({'namespace': 'Unknown'})


def test_install_respects_staging_quota(host, manager, monkeypatch):
    raw = zip_bytes(plugin_members())
    body = fake_index_for_asset(raw)
    install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, body),
        'https://github.com/': FakeResponse(200, raw),
    })
    manager.get_catalog()
    # 填满暂存额度
    monkeypatch.setattr(pluginFileAPI, 'MAX_STAGE_BYTES', 1)
    result = manager.enqueue_install({'namespace': NAMESPACE})
    task = wait_for_task(manager, result['task_id'])
    assert task['status'] == 'failed'


# ---------------------------------------------------------------------------
# pluginFileAPI market_checks
# ---------------------------------------------------------------------------

def build_market_meta(raw, *, namespace=NAMESPACE, version='1.0', svn=1, **extra):
    meta = {
        'schema_version': 1,
        'source_id': OFFICIAL_ID,
        'source_name': 'OlivOS 官方源',
        'namespace': namespace,
        'name': 'Market fixture',
        'version': version,
        'svn': svn,
        'tag': f'{namespace}-v{version}-svn{svn}',
        'channel': 'stable',
        'sha256': hashlib.sha256(raw).hexdigest(),
        'size': len(raw),
        'asset_name': f'{namespace}.opk',
        'min_olivos_svn': 0,
        'dependencies': {
            'plugins': [],
            'optional_plugins': [],
            'conflicts': [],
            'python': [],
        },
    }
    meta.update(extra)
    return meta


def stage_market_opk(client, raw, meta, *, filename=None, target_dir=''):
    return client.post(
        '/api/plugins/upload/stage',
        data={
            'file': (io.BytesIO(raw), filename or f'{meta["namespace"]}.opk'),
            'target_dir': target_dir,
            'source': 'market',
            'market_meta': json.dumps(meta),
        },
        content_type='multipart/form-data',
    )


def inventory(client):
    response = client.get('/api/plugins/files')
    assert response.status_code == 200
    return response.json


def test_market_meta_requires_sha256_for_market_uploads(client):
    raw = zip_bytes(plugin_members())
    meta = build_market_meta(raw)
    meta.pop('sha256')
    response = stage_market_opk(client, raw, meta)
    assert response.status_code == 400
    assert 'sha256' in response.json['error']
    # manual 模式仍允许不带市场信息
    manual = client.post(
        '/api/plugins/upload/stage',
        data={'file': (io.BytesIO(raw), f'{NAMESPACE}.opk'), 'target_dir': ''},
        content_type='multipart/form-data',
    )
    assert manual.status_code == 200


def test_repeated_market_stage_reuses_upload_id(client):
    raw = zip_bytes(plugin_members())
    meta = build_market_meta(raw)
    first = stage_market_opk(client, raw, meta)
    second = stage_market_opk(client, raw, meta)
    assert first.status_code == 200 and second.status_code == 200
    assert second.json['upload_id'] == first.json['upload_id']
    assert len(inventory(client)['staged']) == 1


def test_market_validate_checks_sha256_and_detects_mismatch(client, host):
    raw = zip_bytes(plugin_members())
    meta = build_market_meta(raw)
    # feed 元数据中的 sha256 与实际 OPK 字节不一致（例如源被篡改）
    meta['sha256'] = hashlib.sha256(b'not this content').hexdigest()
    staged = stage_market_opk(client, raw, meta)
    assert staged.status_code == 200
    upload_id = staged.json['upload_id']
    body = {'revision': inventory(client)['revision'],
            'uploads': [{'upload_id': upload_id, 'target_dir': ''}], 'deletes': []}
    result = client.post('/api/plugins/batch/validate', json=body).json
    assert result['ok'] is False
    check = result['market_checks'][upload_id]
    assert check['sha256_ok'] is False
    assert any('SHA-256' in err for err in result['item_errors'][upload_id])


def test_market_validate_detects_staged_file_tampering(client, host):
    raw = zip_bytes(plugin_members())
    meta = build_market_meta(raw)
    staged = stage_market_opk(client, raw, meta)
    upload_id = staged.json['upload_id']
    staged_path = host.root / 'plugin/tmp/webui-stage' / upload_id / 'upload.opk'
    data = bytearray(staged_path.read_bytes())
    data[-1] ^= 0xFF
    staged_path.write_bytes(bytes(data))
    body = {'revision': inventory(client)['revision'],
            'uploads': [{'upload_id': upload_id, 'target_dir': ''}], 'deletes': []}
    result = client.post('/api/plugins/batch/validate', json=body).json
    assert result['ok'] is False
    check = result['market_checks'][upload_id]
    assert check['sha256_ok'] is False
    assert result['item_errors'][upload_id]


def test_market_validate_checks_manifest_consistency(client):
    raw = zip_bytes(plugin_members(version='1.0', svn=1))
    meta = build_market_meta(raw, version='9.9', svn=9)
    staged = stage_market_opk(client, raw, meta)
    assert staged.status_code == 200
    upload_id = staged.json['upload_id']
    body = {'revision': inventory(client)['revision'],
            'uploads': [{'upload_id': upload_id, 'target_dir': ''}], 'deletes': []}
    result = client.post('/api/plugins/batch/validate', json=body).json
    assert result['ok'] is False
    check = result['market_checks'][upload_id]
    assert check['manifest_ok'] is False
    errors = ' '.join(result['item_errors'][upload_id])
    assert 'version' in errors and 'svn' in errors


def test_market_validate_checks_min_olivos_svn_compatibility(client):
    raw = zip_bytes(plugin_members())
    meta = build_market_meta(raw, min_olivos_svn=infoAPI.OlivOS_SVN + 100)
    staged = stage_market_opk(client, raw, meta)
    upload_id = staged.json['upload_id']
    body = {'revision': inventory(client)['revision'],
            'uploads': [{'upload_id': upload_id, 'target_dir': ''}], 'deletes': []}
    result = client.post('/api/plugins/batch/validate', json=body).json
    assert result['ok'] is False
    check = result['market_checks'][upload_id]
    assert check['compatibility_ok'] is False


def test_market_dependency_graph_checks_projected_state_and_conflicts(client, host):
    main_raw = zip_bytes(plugin_members(NAMESPACE, version='1.0', svn=1))
    meta = build_market_meta(main_raw)
    meta['dependencies']['plugins'] = [{'namespace': 'RequiredDep', 'min_svn': 2}]
    staged = stage_market_opk(client, main_raw, meta)
    upload_id = staged.json['upload_id']
    body = {'revision': inventory(client)['revision'],
            'uploads': [{'upload_id': upload_id, 'target_dir': ''}], 'deletes': []}
    result = client.post('/api/plugins/batch/validate', json=body).json
    assert result['ok'] is False
    check = result['market_checks'][upload_id]
    assert check['dependencies_ok'] is False
    assert [dep['namespace'] for dep in check['missing_plugins']] == ['RequiredDep']

    # 同一批次中安装依赖插件后，项目态满足依赖
    dep_raw = zip_bytes(plugin_members('RequiredDep', version='2.0', svn=2))
    dep_meta = build_market_meta(dep_raw, namespace='RequiredDep', version='2.0', svn=2)
    dep_staged = stage_market_opk(client, dep_raw, dep_meta)
    dep_id = dep_staged.json['upload_id']
    body2 = {
        'revision': inventory(client)['revision'],
        'uploads': [
            {'upload_id': upload_id, 'target_dir': ''},
            {'upload_id': dep_id, 'target_dir': ''},
        ],
        'deletes': [],
    }
    result2 = client.post('/api/plugins/batch/validate', json=body2).json
    assert result2['ok'] is True, result2
    assert result2['market_checks'][upload_id]['dependencies_ok'] is True

    # 冲突插件：已安装同批次冲突插件时阻断
    conflict_meta = build_market_meta(main_raw)
    conflict_meta['dependencies']['conflicts'] = [{'namespace': 'ConflictDep', 'reason': 'mutually exclusive'}]
    staged2 = stage_market_opk(client, main_raw, conflict_meta)
    conflict_id = staged2.json['upload_id']
    conflict_raw = zip_bytes(plugin_members('ConflictDep', version='1.0', svn=1))
    conflict_dep_meta = build_market_meta(conflict_raw, namespace='ConflictDep', version='1.0', svn=1)
    conflict_dep = stage_market_opk(client, conflict_raw, conflict_dep_meta)
    body3 = {
        'revision': inventory(client)['revision'],
        'uploads': [
            {'upload_id': conflict_id, 'target_dir': ''},
            {'upload_id': conflict_dep.json['upload_id'], 'target_dir': ''},
        ],
        'deletes': [],
    }
    result3 = client.post('/api/plugins/batch/validate', json=body3).json
    assert result3['ok'] is False
    check3 = result3['market_checks'][conflict_id]
    assert check3['dependencies_ok'] is False
    assert check3['conflicts']


def test_market_dependency_graph_ignores_deleted_conflicting_opk(client, host):
    conflict_raw = zip_bytes(plugin_members('ConflictDep', version='1.0', svn=1))
    existing = host.root / 'plugin/app/ConflictDep.opk'
    existing.parent.mkdir(parents=True, exist_ok=True)
    existing.write_bytes(conflict_raw)
    main_raw = zip_bytes(plugin_members(NAMESPACE, version='1.0', svn=1))
    meta = build_market_meta(main_raw)
    meta['dependencies']['conflicts'] = [{'namespace': 'ConflictDep'}]
    staged = stage_market_opk(client, main_raw, meta)
    upload_id = staged.json['upload_id']
    body = {
        'revision': inventory(client)['revision'],
        'uploads': [{'upload_id': upload_id, 'target_dir': ''}],
        'deletes': ['ConflictDep.opk'],
    }
    result = client.post('/api/plugins/batch/validate', json=body).json
    assert result['ok'] is True, result
    assert result['market_checks'][upload_id]['conflicts'] == []


def test_market_python_dependency_required_missing_blocks_and_optional_warns(client):
    raw = zip_bytes(plugin_members())
    meta = build_market_meta(raw)
    meta['dependencies']['python'] = [
        {'package': 'definitely-missing-package-xyz', 'import_name': 'definitely_missing_module_xyz'},
        {'package': 'optional-missing-package-xyz', 'import_name': 'optional_missing_module_xyz', 'optional': True},
    ]
    staged = stage_market_opk(client, raw, meta)
    upload_id = staged.json['upload_id']
    body = {'revision': inventory(client)['revision'],
            'uploads': [{'upload_id': upload_id, 'target_dir': ''}], 'deletes': []}
    result = client.post('/api/plugins/batch/validate', json=body).json
    assert result['ok'] is False
    check = result['market_checks'][upload_id]
    assert check['python_ok'] is False
    assert [item['package'] for item in check['python_missing']] == ['definitely-missing-package-xyz']
    assert [item['package'] for item in check['python_optional_warnings']] == ['optional-missing-package-xyz']
    assert check['optional_plugin_warnings'] == []


def test_market_python_dependency_specifier_checked(client, monkeypatch):
    raw = zip_bytes(plugin_members())
    meta = build_market_meta(raw)
    meta['dependencies']['python'] = [
        {'package': 'pip', 'specifier': '>=9999', 'import_name': 'pip'},
    ]
    staged = stage_market_opk(client, raw, meta)
    upload_id = staged.json['upload_id']
    body = {'revision': inventory(client)['revision'],
            'uploads': [{'upload_id': upload_id, 'target_dir': ''}], 'deletes': []}
    result = client.post('/api/plugins/batch/validate', json=body).json
    assert result['ok'] is False
    check = result['market_checks'][upload_id]
    assert check['python_incompatible']


def test_market_optional_plugin_only_warns(client):
    raw = zip_bytes(plugin_members())
    meta = build_market_meta(raw)
    meta['dependencies']['optional_plugins'] = [{'namespace': 'OptionalDep', 'min_svn': 5}]
    staged = stage_market_opk(client, raw, meta)
    upload_id = staged.json['upload_id']
    body = {'revision': inventory(client)['revision'],
            'uploads': [{'upload_id': upload_id, 'target_dir': ''}], 'deletes': []}
    result = client.post('/api/plugins/batch/validate', json=body).json
    assert result['ok'] is True, result
    check = result['market_checks'][upload_id]
    assert check['optional_plugin_warnings']
    assert any('OptionalDep' in warning for warning in result['plan']['warnings'])


def test_market_binary_warning_requires_confirm(client):
    members = dict(plugin_members(), **{'bin/native.dll': b'fixture'})
    raw = zip_bytes(members)
    meta = build_market_meta(raw, has_binaries=True)
    staged = stage_market_opk(client, raw, meta)
    upload_id = staged.json['upload_id']
    assert staged.json['binary_warnings'] == ['bin/native.dll']
    body = {'revision': inventory(client)['revision'],
            'uploads': [{'upload_id': upload_id, 'target_dir': ''}], 'deletes': []}
    result = client.post('/api/plugins/batch/validate', json=body).json
    assert result['ok'] is False
    assert result['item_errors'][upload_id]
    assert any(('binary' in err.lower()) or ('二进制' in err) for err in result['item_errors'][upload_id])
    body['uploads'][0]['confirm_binaries'] = True
    result2 = client.post('/api/plugins/batch/validate', json=body).json
    assert result2['ok'] is True, result2


def validate_market_batch(client, *uploads):
    body = {'revision': inventory(client)['revision'],
            'uploads': [{'upload_id': upload_id} for upload_id in uploads]}
    response = client.post('/api/plugins/batch/validate', json=body)
    assert response.status_code == 200
    return response.json


def test_market_expired_upload_still_occupies_quota_until_cleanup(client, host, monkeypatch):
    raw = zip_bytes(plugin_members())
    meta = build_market_meta(raw)
    monkeypatch.setattr(pluginFileAPI, 'MAX_STAGE_BYTES', len(raw))
    store = host.plugin_stage
    first = stage_market_opk(client, raw, meta).json['upload_id']
    store.items[first]['deadline'] = 0

    def locked(upload_id):
        raise PermissionError('file in use')

    with monkeypatch.context() as patch:
        patch.setattr(store, '_cleanup', locked)
        assert stage_market_opk(client, raw, meta).status_code == 400
        assert not inventory(client)['staged']
    assert stage_market_opk(client, raw, meta).status_code == 200
    assert not (store.path / first).exists()


def test_market_invalid_opk_cannot_have_a_passing_market_report(client):
    raw = zip_bytes(plugin_members(extra_manifest={'compatible_svn': infoAPI.OlivOS_SVN_OldCompatible - 1}))
    staged = stage_market_opk(client, raw, build_market_meta(raw)).json
    upload_id = staged['upload_id']
    result = validate_market_batch(client, upload_id)
    check = result['market_checks'][upload_id]
    assert not result['ok'] and not check['ok']
    assert not check['compatibility_ok']
    assert staged['validation_errors'][0] in check['errors']


def test_market_namespace_must_come_from_manifest_not_upload_filename(client):
    members = plugin_members()
    manifest = json.loads(members['app.json'])
    del manifest['namespace']
    members['app.json'] = json.dumps(manifest)
    raw = zip_bytes(members)
    upload_id = stage_market_opk(client, raw, build_market_meta(raw)).json['upload_id']
    result = validate_market_batch(client, upload_id)
    assert not result['ok'] and not result['market_checks'][upload_id]['manifest_ok']
    assert 'namespace' in ' '.join(result['item_errors'][upload_id])


@pytest.mark.parametrize('on_path', [True, False], ids=['sys-path', 'plugin-lib'])
def test_market_dotted_python_dependency_does_not_import_parent(client, host, monkeypatch, on_path):
    lib = host.root / ('site' if on_path else 'lib/Lib')
    package = lib / 'market_probe_fixture'
    package.mkdir(parents=True)
    (package / '__init__.py').write_text('raise RuntimeError("unexpected package import")', encoding='utf-8')
    (package / 'child.py').touch()
    if on_path:
        monkeypatch.syspath_prepend(str(lib))
    raw = zip_bytes(plugin_members())
    meta = build_market_meta(raw)
    meta['dependencies']['python'] = [
        {'package': 'market-probe-fixture', 'import_name': 'market_probe_fixture.child'},
        {'package': 'market-probe-extra', 'import_name': 'market_probe_fixture.missing', 'optional': True},
    ]
    upload_id = stage_market_opk(client, raw, meta).json['upload_id']
    result = validate_market_batch(client, upload_id)
    assert result['ok'], result
    warning, = result['market_checks'][upload_id]['python_optional_warnings']
    assert warning['package'] == 'market-probe-extra'


@pytest.mark.parametrize('specifier', ['>=unknown', '~=1', '>=1.*'])
def test_market_invalid_python_version_requirement_cannot_pass(client, host, specifier):
    lib = host.root / 'lib/Lib'
    dist = lib / 'market_version_fixture-1.2.dist-info'
    dist.mkdir(parents=True)
    (dist / 'METADATA').write_text('Name: market-version-fixture\nVersion: 1.2\n', encoding='utf-8')
    (lib / 'market_version_fixture.py').touch()
    raw = zip_bytes(plugin_members())
    meta = build_market_meta(raw)
    meta['dependencies']['python'] = [
        {'package': 'market-version-fixture', 'import_name': 'market_version_fixture', 'specifier': specifier},
    ]
    upload_id = stage_market_opk(client, raw, meta).json['upload_id']
    result = validate_market_batch(client, upload_id)
    assert not result['ok']
    incompatible, = result['market_checks'][upload_id]['python_incompatible']
    assert incompatible['installed_version'] == '1.2'


def test_market_optional_plugin_min_version_only_warns(client, host):
    (host.root / 'plugin/app/OptionalDep.opk').write_bytes(zip_bytes(plugin_members('OptionalDep', '1.9')))
    raw = zip_bytes(plugin_members())
    meta = build_market_meta(raw)
    meta['dependencies']['optional_plugins'] = [{'namespace': 'OptionalDep', 'min_version': '1.10'}]
    upload_id = stage_market_opk(client, raw, meta).json['upload_id']
    result = validate_market_batch(client, upload_id)
    assert result['ok'], result
    warning, = result['market_checks'][upload_id]['optional_plugin_warnings']
    assert warning['status'] == 'version_mismatch' and warning['installed_version'] == '1.9'
    assert any('OptionalDep' in message for message in result['plan']['warnings'])


def test_market_dependency_uses_loaded_duplicate_not_highest_svn(client, host):
    for svn in (1, 2):
        path = host.root / f'plugin/app/v{svn}/RequiredDep.opk'
        path.parent.mkdir()
        path.write_bytes(zip_bytes(plugin_members('RequiredDep', svn=svn)))
    host.plugin_sources['RequiredDep'] = {'is_opk': True, 'path': 'v1/RequiredDep.opk'}
    raw = zip_bytes(plugin_members())
    meta = build_market_meta(raw)
    meta['dependencies']['plugins'] = [{'namespace': 'RequiredDep', 'min_svn': 2}]
    upload_id = stage_market_opk(client, raw, meta).json['upload_id']
    result = validate_market_batch(client, upload_id)
    assert not result['ok']
    outdated, = result['market_checks'][upload_id]['outdated_plugins']
    assert outdated['installed_svn'] == 1


def test_market_rejected_write_does_not_satisfy_dependency(client):
    raw = zip_bytes(plugin_members())
    meta = build_market_meta(raw)
    meta['dependencies']['plugins'] = [{'namespace': 'RequiredDep'}]
    upload_id = stage_market_opk(client, raw, meta).json['upload_id']
    dep = zip_bytes(plugin_members('RequiredDep'))
    dep_meta = build_market_meta(dep, namespace='RequiredDep', min_olivos_svn=infoAPI.OlivOS_SVN + 1)
    dep_id = stage_market_opk(client, dep, dep_meta).json['upload_id']
    result = validate_market_batch(client, upload_id, dep_id)
    assert not result['market_checks'][dep_id]['compatibility_ok']
    missing, = result['market_checks'][upload_id]['missing_plugins']
    assert missing['namespace'] == 'RequiredDep'
    assert not result['plan']['will_write']


# ---------------------------------------------------------------------------
# CSP
# ---------------------------------------------------------------------------

def test_host_csp_allows_https_connect_but_keeps_script_style_locks(client):
    page = client.get('/')
    assert page.status_code == 200
    csp = page.headers['Content-Security-Policy']
    assert "connect-src 'self' https:" in csp
    assert "script-src 'self'" in csp
    assert "style-src 'self'" in csp
    assert "object-src 'none'" in csp
    assert "base-uri 'none'" in csp
    assert "frame-ancestors 'none'" in csp


def test_plugin_sandbox_csp_still_blocks_connect(client, host):
    root = host.root / 'plugin/app/demo'
    (root / 'webui').mkdir(parents=True)
    (root / 'webui/index.html').write_text('<h1>demo</h1>', encoding='utf-8')
    (root / 'app.json').write_text('{}', encoding='utf-8')
    host.plugin_roots = {'demo': str(root)}
    host.plugin_webui_paths['demo'] = ['webui/']
    session = client.post('/api/login').json['session']
    page = client.get('/plugin/demo/webui/index.html')
    assert page.status_code == 200
    csp = page.headers['Content-Security-Policy']
    assert "connect-src 'none'" in csp
    assert "allow-same-origin" not in csp
    assert session


# ---------------------------------------------------------------------------
# 市场 API 路由鉴权
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('method,path', [
    ('GET', '/api/plugins/market/config'),
    ('PUT', '/api/plugins/market/config'),
    ('GET', '/api/plugins/market/runtime'),
    ('GET', '/api/plugins/market/catalog'),
    ('GET', '/api/plugins/market/detail?namespace=MarketFixture'),
    ('POST', '/api/plugins/market/mirrors/probe'),
    ('POST', '/api/plugins/market/install'),
    ('GET', '/api/plugins/market/tasks'),
    ('POST', '/api/plugins/market/tasks/abc/cancel'),
])
def test_market_routes_require_webui_login(host, method, path):
    response = host.app.test_client().open(path, method=method)
    assert response.status_code == 401


# ---------------------------------------------------------------------------
# runtime 快照
# ---------------------------------------------------------------------------

def test_runtime_snapshot_reports_installed_plugins_and_versions(client, host, manager):
    raw = zip_bytes(plugin_members(NAMESPACE, version='1.0', svn=3))
    opk_path = host.root / 'plugin/app/分类' / f'{NAMESPACE}.opk'
    opk_path.parent.mkdir(parents=True, exist_ok=True)
    opk_path.write_bytes(raw)
    response = client.get('/api/plugins/market/runtime')
    assert response.status_code == 200
    data = response.json
    assert data['ok'] is True
    assert data['olivos_svn'] == infoAPI.OlivOS_SVN
    assert data['installed'][NAMESPACE]['version'] == '1.0'
    assert data['installed'][NAMESPACE]['svn'] == 3
    assert data['installed'][NAMESPACE]['is_source'] is False
    assert f'{NAMESPACE}.opk' in data['installed'][NAMESPACE]['opk_paths'][0]
    assert data['folders']


# ---------------------------------------------------------------------------
# 前端市场逻辑（Node VM 离线测试，不依赖浏览器）
# ---------------------------------------------------------------------------

def run_market_frontend(script_body):
    from test_plugin_accounts import run_frontend_scenario
    return run_frontend_scenario(script_body)


def test_market_filtered_source_persists_through_install():
    result = run_market_frontend(r"""
const { ctx } = createHarness();
const m = ctx.state.market;
const variant = id => ({source_id: id, name: id, status:'active', category:'utility', trust_tier:'official',
  latest:{version:id, asset:{sha256:id, size:5}}, tags:[]});
const raw = {...variant('a'), namespace:'Demo', available_sources:[variant('a'), variant('b')]};
m.selectedSourceByPlugin.set('Demo', 'a');
m.filters.sourceId = 'b';
const [plugin] = ctx.filterAndSortMarketPlugins([raw]);
const card = ctx.renderMarketPluginCard(plugin);
let sent;
ctx.executeMarketInstallSpecs = async specs => { sent = specs[0]; };
await ctx.installMarketPluginVersion(plugin);
console.log(JSON.stringify([card.querySelector('.market-card-title-btn').textContent, sent.source_id, sent.sha256]));
""")
    assert result == ['b', 'b', 'b']


def test_market_offline_about_shows_forum_link():
    result = run_market_frontend(r"""
const { ctx, getEl } = createHarness();
ctx.state.market.error = 'offline';
ctx.state.market.view = 'about';
ctx.renderMarketPage();
const links = getEl('market-about-content').querySelectorAll('.button-link').map(a => a.getAttribute('href'));
console.log(JSON.stringify({hidden: getEl('market-view-about').hidden, links}));
""")
    assert not result['hidden'] and 'https://forum.olivos.run/' in result['links']


def test_market_featured_rotation_changes_members():
    result = run_market_frontend(r"""
const { ctx, getEl } = createHarness();
const m = ctx.state.market;
m.catalog = {plugins: Array.from({length:7}, (_, i) => ({name:'Demo'+i, namespace:'Demo'+i, status:'active',
  category:'utility', latest:{}, trust_tier:'official'}))};
const titles = () => getEl('market-featured-grid').querySelectorAll('.market-card-title-btn').map(b => b.textContent);
ctx.renderMarketHomeView();
const before = titles();
getEl('market-featured-refresh').click();
console.log(JSON.stringify([before, titles()]));
""")
    before, after = result
    assert len(set(before)) == len(set(after)) == 6
    assert len(set(before + after)) == 7


def test_market_release_visibility_and_svn_limit():
    result = run_market_frontend(r"""
const { ctx, getEl } = createHarness();
const m = ctx.state.market;
m.config = {allow_prerelease:false};
m.runtime = {olivos_svn:50};
m.detailNamespace = 'Demo';
m.catalog = {plugins:[{namespace:'Demo',name:'Demo',status:'active',trust_tier:'official',category:'utility',
  latest:{max_olivos_svn:20,asset:{}},versions:[{version:'2',channel:'beta'},{version:'1',channel:'stable'}]}]};
function versions() {
  ctx.renderMarketDetailView();
  return getEl('market-detail-content').querySelectorAll('.market-version-item').map(n =>
    n.querySelector('.market-version-head').children[0].textContent);
}
const stable = versions();
const warning = getEl('market-detail-content').querySelector('.is-danger')?.textContent;
m.config.allow_prerelease = true;
console.log(JSON.stringify({stable, all:versions(), warning}));
""")
    assert result['stable'] == ['v1'] and result['all'] == ['v2', 'v1']
    assert '20' in result['warning']


def test_market_settings_keep_fallback_urls_and_use_selected_probe_mode():
    result = run_market_frontend(r"""
const { ctx, getEl } = createHarness();
const m = ctx.state.market;
m.settingsDraftSources = [{id:'alt', fallback_urls:['https://a.example/x,y','https://b.example/']}];
ctx.renderMarketSettingsSourcesRows();
const card = getEl('market-cfg-sources-rows').children[0];
const fb = card.children[2].children[1];
const initial = fb.value;
fb.value = 'https://a.example/x,y\n\n https://c.example/ ';
fb.dispatchEvent({type:'input'});
let path;
ctx.api = async url => { path = url; return {results:[]}; };
m.config = {download_mode:'frontend'};
getEl('market-cfg-download-mode').value = 'backend';
getEl('market-cfg-probe-btn').click();
await Promise.resolve();
console.log(JSON.stringify({path, initial, urls:m.settingsDraftSources[0].fallback_urls}));
""")
    assert result['initial'] == 'https://a.example/x,y\nhttps://b.example/'
    assert result['urls'] == ['https://a.example/x,y', 'https://c.example/']
    assert result['path'] == '/api/plugins/market/mirrors/probe'


def test_frontend_sha256_fallback_and_webcrypto_match_python():
    # 覆盖 0/1/55/56/64/1000 字节边界（SHA-256 填充的分块边界）
    lengths = [0, 1, 55, 56, 64, 1000]
    payloads = [bytes((i * 37) % 256 for i in range(n)) for n in lengths]
    result = run_market_frontend(r"""
const h = createHarness();
const { ctx } = h;
const lengths = [0, 1, 55, 56, 64, 1000];
const vectors = lengths.map((n) => Uint8Array.from(
  Array.from({ length: n }, (_, i) => (i * 37) % 256)));
(async () => {
  const fallback = [];
  const webcrypto = [];
  for (const bytes of vectors) {
    fallback.push(ctx.sha256FallbackHex(bytes));
    const expected = await ctx.computeSha256Hex(bytes);
    webcrypto.push(expected);
  }
  // 显式注入 WebCrypto 验证与回退一致
  ctx.crypto = require('crypto').webcrypto;
  const withSubtle = [];
  for (const bytes of vectors) withSubtle.push(await ctx.computeSha256Hex(bytes));
  console.log(JSON.stringify({ fallback, webcrypto, withSubtle }));
})();
""")
    import hashlib
    expected = [hashlib.sha256(data).hexdigest() for data in payloads]
    assert result['fallback'] == expected
    assert result['webcrypto'] == expected
    assert result['withSubtle'] == expected


def test_frontend_content_range_parser_and_mirror_sorting():
    result = run_market_frontend(r"""
const h = createHarness();
const { ctx } = h;
const parse = ctx.parseContentRangeHeader;
const parsed = {
  ok: parse('bytes 24-499/500'),
  star: parse('bytes 0-0/*'),
  reversed: parse('bytes 24-499/400'),
  bad: parse('bytes x-y/z'),
  empty: parse(''),
  object: parse(null),
};
// 30ms(rtt) 与 40ms 在 80ms 带宽内按 priority 排序；120ms 超出带宽后独立
const mirrors = [
  { id: 'gh-proxy-com', priority: 10 },
  { id: 'ghfast-top', priority: 20 },
  { id: 'slow-mirror', priority: 1 },
];
const probes = {
  'slow-mirror': { ok: true, rtt_ms: 120 },
  'ghfast-top': { ok: true, rtt_ms: 40 },
  'gh-proxy-com': { ok: true, rtt_ms: 30 },
};
const sortedIds = ctx.sortMarketMirrors(mirrors, probes).map((m) => m.id);
const noProbes = ctx.sortMarketMirrors(mirrors, {}).map((m) => m.id);
console.log(JSON.stringify({ parsed, sortedIds, noProbes }));
""")
    assert result['parsed']['ok'] == {'start': 24, 'end': 499, 'total': 500}
    assert result['parsed']['star'] is None
    assert result['parsed']['reversed'] == {'start': 24, 'end': 499, 'total': 400}
    assert result['parsed']['bad'] is None
    assert result['parsed']['empty'] is None
    assert result['parsed']['object'] is None
    # 30/40ms 同带宽 → priority 10 < 20；120ms 慢于带宽 → 排后
    assert result['sortedIds'] == ['gh-proxy-com', 'ghfast-top', 'slow-mirror']
    assert result['noProbes'] == ['slow-mirror', 'gh-proxy-com', 'ghfast-top']


def test_frontend_market_candidates_without_network():
    result = run_market_frontend(r"""
const h = createHarness();
const { ctx } = h;
const asset = {
  origin_url: 'https://github.com/OlivOS-Team/Demo/releases/download/v1/Demo.opk',
  direct_urls: ['https://cos.example.com/Demo.opk'],
  allow_proxy_rewrite: true,
};
ctx.state.market.catalog = {
  mirrors: {
    probe: {},
    mirrors: [
      { id: 'gh-proxy-com', type: 'prefix', base_url: 'https://gh-proxy.com/',
        priority: 10, applies_to: ['github.com'], enabled: true },
      { id: 'ghfast-top', type: 'prefix', base_url: 'https://ghfast.top/', priority: 20,
        applies_to: ['github.com'], enabled: true, cors_hint: 'blocked' },
    ],
  },
};
ctx.state.market.config = { mirror: { strategy: 'auto', selected_id: '' }, download_mode: 'frontend' };
const auto = ctx.assembleMarketFrontendCandidates(asset).map((c) => c.url);

ctx.state.market.config.mirror.strategy = 'direct';
const direct = ctx.assembleMarketFrontendCandidates(asset).map((c) => c.url);

ctx.state.market.config.mirror.strategy = 'auto';
const noRewrite = ctx.assembleMarketFrontendCandidates({ ...asset, allow_proxy_rewrite: false }).map((c) => c.url);

ctx.state.market.config.mirror.strategy = 'auto';
ctx.tripFrontendNode('mirror:gh-proxy-com');
const broken = ctx.assembleMarketFrontendCandidates(asset).map((c) => c.url);
console.log(JSON.stringify({ auto, direct, noRewrite, broken }));
""")
    origin = 'https://github.com/OlivOS-Team/Demo/releases/download/v1/Demo.opk'
    assert result['auto'][0] == 'https://cos.example.com/Demo.opk'
    assert result['auto'][1] == 'https://gh-proxy.com/' + origin
    # 前端模式跳过 CORS 被封的 ghfast.top 与 github.com 原始直链
    assert result['auto'] == ['https://cos.example.com/Demo.opk', 'https://gh-proxy.com/' + origin]
    assert result['direct'] == ['https://cos.example.com/Demo.opk', origin]
    assert result['noRewrite'] == ['https://cos.example.com/Demo.opk']
    # 熔断后跳过 gh-proxy.com，但仍不会用 CORS 不可读的 github.com
    assert result['broken'] == ['https://cos.example.com/Demo.opk']


def test_frontend_unknown_market_enum_values_warn_and_render_raw():
    result = run_market_frontend(r"""
const h = createHarness();
const { ctx } = h;
const warnings = [];
const origWarn = console.warn;
console.warn = (...args) => warnings.push(args.join(' '));
const out = {
  category: ctx.marketCategoryLabel('new-category'),
  trust: ctx.marketTrustLabel('unknown-tier'),
  status: ctx.marketStatusLabel('archived'),
  tag: ctx.marketTagLabel('custom-tag'),
  knownCategory: ctx.marketCategoryLabel('utility'),
  knownTag: ctx.marketTagLabel('olivadice'),
};
console.warn = origWarn;
console.log(JSON.stringify({ out, warnings }));
""")
    assert result['out']['category'] == 'new-category'
    assert result['out']['trust'] == 'unknown-tier'
    assert result['out']['status'] == 'archived'
    assert result['out']['tag'] == 'custom-tag'
    assert result['out']['knownCategory']
    assert result['out']['knownTag']
    assert any('new-category' in w for w in result['warnings'])
    assert any('unknown-tier' in w for w in result['warnings'])
    assert any('archived' in w for w in result['warnings'])


def test_frontend_market_task_events_update_state_and_render():
    result = run_market_frontend(r"""
const h = createHarness();
const { ctx } = h;
h.setFetch(async (url) => {
  if (url === '/api/plugins/files') {
    return {
      ok: true, status: 200,
      json: async () => ({
        revision: 'rev', folders: [], source_plugins: [], opks: [], staged: [],
        duplicates: [], reload_required: false,
      }),
    };
  }
  return { ok: true, status: 200, json: async () => ({}) };
});
async function run() {
  const donePayload = {
    type: 'market_task_done', task_id: 't1', namespace: 'Demo', tag: 'Demo-v1-svn1',
    upload_id: 'u1',
    stage_summary: {
      upload_id: 'u1', filename: 'Demo.opk', target_dir: '', source: 'market', can_commit: true,
      namespace: 'Demo', name: 'Demo', version: '1.0', svn: 1, warnings: [], validation_errors: [],
      binary_warnings: [], existing_opks: [], placement_options: [], same_dir_overwrite: false,
      market_meta: { namespace: 'Demo', version: '1.0', svn: 1, source_id: 'olivos-official' },
    },
  };
  await ctx.handleMarketTaskEvent({ type: 'market_task_progress', task_id: 't1', namespace: 'Demo',
    downloaded: 50, total: 100, percent: 50, speed_bps: 10, mirror_id: 'gh-proxy-com', resumed_from: 20 });
  const afterProgress = ctx.state.market.tasks.get('t1');
  await ctx.handleMarketTaskEvent(donePayload);
  const afterDone = ctx.state.market.tasks.get('t1');
  await ctx.handleMarketTaskEvent({ type: 'market_task_failed', task_id: 't2', namespace: 'Bad',
    cancelled: true, error: 'cancelled', attempts: [{ host: 'x', error: 'e' }] });
  const failed = ctx.state.market.tasks.get('t2');
  console.log(JSON.stringify({
    progress: { status: afterProgress.status, percent: afterProgress.percent,
      resumed_from: afterProgress.resumed_from },
    done: { status: afterDone.status, upload_id: afterDone.upload_id, percent: afterDone.percent },
    failed: { status: failed.status, cancelled: failed.cancelled, attempts: failed.attempts.length },
  }));
}
run();
""")
    assert result['progress'] == {'status': 'downloading', 'percent': 50, 'resumed_from': 20}
    assert result['done'] == {'status': 'done', 'upload_id': 'u1', 'percent': 100}
    assert result['failed'] == {'status': 'cancelled', 'cancelled': True, 'attempts': 1}


_FRONTEND_DOWNLOAD = r"""
const { ctx, setFetch, getEl } = createHarness();
Object.assign(ctx, { AbortController, Blob, FormData });
const { createHash } = require('crypto');
const payload = 'abcdef';
const spec = {
  namespace: 'Demo', target_dir: 'tools', tag: 'v1', size: payload.length,
  sha256: createHash('sha256').update(payload).digest('hex'),
  market_meta: { asset_name: 'Demo.opk', namespace: 'Demo' },
  asset: { direct_urls: ['https://a.example/file', 'https://b.example/file'] },
};
const uploads = [], requests = [];
const summary = {
  upload_id: 'u', namespace: 'Demo', target_dir: 'tools', filename: 'Demo.opk',
  warnings: [], binary_warnings: [], validation_errors: [],
};
function downloadWith(reply) {
  setFetch(async (url, opts) => {
    if (url === '/api/plugins/upload/stage') {
      const file = opts.body.get('file');
      uploads.push([file.name, await file.text(), opts.body.get('target_dir'), opts.body.get('source'),
                    JSON.parse(opts.body.get('market_meta')).namespace, opts.headers['Content-Type'] || null]);
      return { ok: true, json: async () => summary };
    }
    if (url === '/api/plugins/files') {
      return { ok: true, json: async () => ({ folders: [{ path: 'tools' }], opks: [], staged: [summary] }) };
    }
    requests.push([new URL(url).hostname, opts.headers.Range || null]);
    return reply(requests.length);
  });
  return ctx.runFrontendMarketDownload(spec);
}
const partial = (data, range) => new Response(data, { status: 206, headers: { 'Content-Range': range } });
const current = () => [...ctx.state.market.tasks.values()].at(-1);
"""


def test_frontend_market_resumes_only_exact_ranges_and_stages_named_blob():
    result = run_market_frontend(_FRONTEND_DOWNLOAD + r"""
spec.asset.direct_urls.push('https://c.example/file');
let discarded = false;
const invalid = new ReadableStream({ cancel() { discarded = true; } });
await downloadWith((i) => {
  if (i === 1) return new Response('ab');
  if (i === 2) return partial(invalid, 'bytes 2-4/6');
  return partial('cdef', 'bytes 2-5/6');
});
console.log(JSON.stringify({ requests, discarded, uploads, offset: current().resumed_from, status: current().status }));
""")
    assert result['requests'] == [['a.example', None], ['b.example', 'bytes=2-'], ['c.example', 'bytes=2-']]
    assert result['discarded'] is True
    assert result['uploads'] == [['Demo.opk', 'abcdef', 'tools', 'market', 'Demo', None]]
    assert (result['offset'], result['status']) == (2, 'done')


@pytest.mark.parametrize('resume', ['416', 'ignored', 'bad_prefix'])
def test_frontend_market_restarts_with_full_file_on_unusable_range(resume):
    result = run_market_frontend(_FRONTEND_DOWNLOAD + "const resume = '" + resume + "';" + r"""
await downloadWith((i) => {
  if (i === 1) return new Response(resume === 'bad_prefix' ? 'xy' : 'ab');
  if (i === 2 && resume === '416') return new Response(null, { status: 416 });
  if (i === 2 && resume === 'bad_prefix') return partial('cdef', 'bytes 2-5/6');
  return new Response(payload);
});
console.log(JSON.stringify({ requests, uploads, offset: current().resumed_from }));
""")
    expected = [['a.example', None], ['b.example', 'bytes=2-']]
    if resume != 'ignored':
        expected.append(['b.example', None])
    assert result['requests'] == expected
    assert result['uploads'] == [['Demo.opk', 'abcdef', 'tools', 'market', 'Demo', None]]
    assert result['offset'] == 0


def test_frontend_market_resource_404_leaves_other_assets_available():
    result = run_market_frontend(_FRONTEND_DOWNLOAD + r"""
spec.asset.direct_urls = ['https://a.example/missing'];
await downloadWith(() => new Response(null, { status: 404 }));
const error = current().attempts[0].error;
spec.asset.direct_urls = ['https://a.example/other'];
await downloadWith(() => new Response(payload));
console.log(JSON.stringify({ error, uploads }));
""")
    assert result['error'] == 'HTTP 404'
    assert result['uploads'] == [['Demo.opk', 'abcdef', 'tools', 'market', 'Demo', None]]


def test_frontend_market_cancellation_during_digest_never_stages():
    result = run_market_frontend(_FRONTEND_DOWNLOAD + r"""
ctx.crypto = { subtle: { async digest(algorithm, bytes) {
  await ctx.cancelMarketTask(current().task_id);
  return require('crypto').webcrypto.subtle.digest(algorithm, bytes);
} } };
await downloadWith(() => new Response(payload));
console.log(JSON.stringify({ status: current().status, uploads, rows: getEl('market-tasks-list').children
  .map((row) => row.className) }));
""")
    assert result['status'] == 'cancelled'
    assert result['uploads'] == []
    assert result['rows'] == ['market-task-card is-cancelled']


def test_frontend_market_limits_asset_and_probe_while_streaming():
    result = run_market_frontend(_FRONTEND_DOWNLOAD + r"""
let cancelled = 0;
function oversized() {
  return new Response(new ReadableStream({
    start(ctrl) { ctrl.enqueue(new Uint8Array(1024)); },
    cancel() { cancelled++; },
  }));
}
spec.asset.direct_urls = ['https://a.example/large'];
await downloadWith(oversized);
ctx.state.market.catalog = { mirrors: {
  probe: { github_raw_target: 'https://a.example/probe', max_bytes: 64 },
  mirrors: [{ id: 'test', type: 'direct' }],
} };
setFetch(oversized);
const probes = await ctx.probeMarketMirrorsFrontend();
console.log(JSON.stringify({ cancelled, status: current().status, probe: probes.test.ok, uploads }));
""")
    assert result == {'cancelled': 2, 'status': 'failed', 'probe': False, 'uploads': []}


def test_frontend_market_ws_terminal_beats_delayed_install_poll_and_cancel():
    result = run_market_frontend(r"""
const { ctx, getEl, setFetch } = createHarness();
ctx.state.token = 'token';
const task = { task_id: 't', namespace: 'Demo', tag: 'v1', status: 'queued', percent: 0 };
const pending = new Map();
setFetch((url) => new Promise((resolve) => pending.set(url.split('/').pop(),
  (body) => resolve({ ok: true, json: async () => body }))));
const install = ctx.runBackendMarketDownload([task]);
const progress = { ...task, type: 'market_task_progress', percent: 80, downloaded: 8, total: 10 };
await ctx.handleMarketTaskEvent(progress);
const poll = ctx.recoverMarketTasks();
const cancel = ctx.cancelMarketTask('t');
pending.get('install')({ tasks: [task] });
await install;
const percent = ctx.state.market.tasks.get('t').percent;
await ctx.handleMarketTaskEvent({ ...task, type: 'market_task_failed', cancelled: true, error: 'stopped' });
pending.get('tasks')({ tasks: [{ ...task, status: 'downloading' }] });
pending.get('cancel')({ task: { ...task, status: 'downloading' } });
await Promise.all([cancel, poll]);
await ctx.handleMarketTaskEvent(progress);
const row = getEl('market-tasks-list').firstElementChild.className;
getEl('market-tasks-clear').click();
const replay = ctx.recoverMarketTasks();
pending.get('tasks')({ tasks: [{ ...task, status: 'cancelled' }] });
await replay;
console.log(JSON.stringify({ percent, row, hidden: getEl('market-tasks-panel').hidden }));
""")
    assert result == {'percent': 80, 'row': 'market-task-card is-cancelled', 'hidden': True}


def test_frontend_market_recovery_invalidates_preview_without_resurrecting_removed_upload():
    result = run_market_frontend(_FRONTEND_DOWNLOAD + r"""
ctx.state.token = 'token';
const draft = ctx.state.opk;
draft.plan = { body: { uploads: [], revision: 'rev' } };
const done = { task_id: 't', status: 'done', upload_id: 'u', stage_summary: summary };
let staged = [summary];
setFetch(async (url) => ({ ok: true, json: async () => url.endsWith('/tasks') ? { tasks: [done] } :
  { revision: 'rev', staged, folders: [{ path: 'tools' }], opks: [] } }));
await ctx.recoverMarketTasks();
const preview = draft.plan;
const target = draft.uploads.get('u').target;
staged = [];
await ctx.loadOpkFiles();
await ctx.handleMarketTaskEvent({ ...done, type: 'market_task_done' });
await ctx.recoverMarketTasks();
console.log(JSON.stringify({ preview, target, uploads: draft.uploads.size,
  hidden: getEl('market-tasks-panel').hidden }));
""")
    assert result == {'preview': None, 'target': 'tools', 'uploads': 0, 'hidden': True}


def test_frontend_market_refresh_replaces_same_tag_detail_and_discards_old_response():
    result = run_market_frontend(r"""
const { ctx, setFetch, getEl } = createHarness();
const m = ctx.state.market;
const plugin = { namespace: 'Demo', source_id: 's', name: 'Demo', status: 'active', latest: { tag: 'v1' } };
m.catalog = { plugins: [plugin] };
m.config = { sources: [{ id: 's', url: 'https://old.example/' }] };
m.view = 'detail';
let release;
setFetch(async (url) => ({ ok: true, json: async () => {
  if (url.includes('/catalog')) return m.catalog;
  if (url.includes('/config')) return { config: { sources: [{ id: 's', url: 'https://new.example/' }] } };
  if (url.includes('/detail')) {
    if (url.includes('refresh=1')) return { description: '<i>new</i>' };
    return new Promise((resolve) => { release = resolve; });
  }
  return {};
} }));
const stale = ctx.loadMarketDetail('Demo');
await new Promise(setImmediate);
await ctx.loadMarketCatalog({ refresh: true });
await new Promise(setImmediate);
release({ description: 'old' });
await stale;
const description = getEl('market-detail-content').querySelector('.market-detail-description');
await ctx.loadMarketConfig();
console.log(JSON.stringify({ text: description.textContent, hidden: getEl('market-view-detail').hidden,
  cached: m.detailCache.size }));
""")
    assert result == {'text': '<i>new</i>', 'hidden': True, 'cached': 0}


def test_frontend_market_update_targets_loaded_opk_and_ignores_parse_errors():
    result = run_market_frontend(r"""
const { ctx } = createHarness();
const plugin = { namespace: 'Demo', latest: { svn: 4, asset: {} } };
ctx.state.opk.inventory = {
  source_plugins: [{ namespace: 'Demo', parse_error: 'invalid' }],
  opks: [
    { namespace: 'Demo', svn: 8, parent_dir: 'old', path: 'old/Demo.opk' },
    { namespace: 'Demo', svn: 1, parent_dir: '', path: 'Demo.opk', loaded: true },
    { namespace: 'Demo', svn: 9, parent_dir: 'other', path: 'other/Demo.opk' },
    { namespace: 'Bad', parse_error: 'invalid' },
  ],
};
console.log(JSON.stringify({ update: ctx.marketLocalPluginState(plugin).isUpdatable,
  dir: ctx.buildMarketInstallSpec(plugin).target_dir, invalid: ctx.getMarketInstalledMap().has('Bad') }));
""")
    assert result == {'update': True, 'dir': '', 'invalid': False}


def test_frontend_has_separate_market_check_update_button_and_copy():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    html = (root / 'OlivOS/webUI/static/index.html').read_text(encoding='utf-8')
    app = (root / 'OlivOS/webUI/static/app.js').read_text(encoding='utf-8')
    i18n = (root / 'OlivOS/webUI/static/i18n.js').read_text(encoding='utf-8')
    assert 'id="market-check-update-btn"' in html
    assert 'data-i18n="market_check_updates"' in html
    assert "bind('market-check-update-btn', () => checkMarketUpdates())" in app
    assert 'async function checkMarketUpdates()' in app
    for key in ('market_check_updates', 'market_update_check_none',
                'market_update_check_found', 'market_update_check_failed'):
        assert i18n.count(f"'{key}'") == 2


def test_config_keeps_only_known_source_preferences():
    config = pluginMarketAPI.validate_and_normalize_market_config({
        'sources': [
            pluginMarketAPI.BUILTIN_OFFICIAL_SOURCE,
            {'id': 'alt', 'url': 'https://alt.example/feed.json'},
        ],
        'source_preferences': {
            'Demo': 'alt',
            'MissingSource': 'gone',
            '../Bad': 'alt',
        },
    })
    assert config['source_preferences'] == {'Demo': 'alt'}


def test_frontend_dependency_links_and_persistent_source_preferences_are_wired():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    app = (root / 'OlivOS/webUI/static/app.js').read_text(encoding='utf-8')
    css = (root / 'OlivOS/webUI/static/style.css').read_text(encoding='utf-8')
    assert "appendDependencyName" in app
    assert "setMarketView('detail', { namespace: target.namespace, sourceId: target.source_id })" in app
    assert 'persistMarketSourcePreferences()' in app
    assert 'updated.source_preferences = Object.fromEntries(m.selectedSourceByPlugin)' in app
    assert '.market-dep-link' in css
    assert "flex-basis: 100%;" in css
    assert "margin-left: auto;" in css
    assert 'scrollToMarketPendingChanges' in app
    assert 'revealMarketTasksPanel' not in app
    assert "button('market_in_draft_review', () => scrollToMarketPendingChanges()" in app
    assert "button('market_in_draft_review', () => openOpkBatch(), 'primary')" not in app
    html = (root / 'OlivOS/webUI/static/index.html').read_text(encoding='utf-8')
    assert 'id="market-tasks-review"' in html
    assert "bind('market-tasks-review', () => openOpkBatch())" in app
    assert '.market-stats-grid' in css and 'margin: 16px 0;' in css
