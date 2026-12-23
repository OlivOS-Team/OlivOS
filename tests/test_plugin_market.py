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
        else f'https://plugin.olivos.run/api/v1/feed/plugins/{namespace}.json',
        'latest': latest,
        'versions': versions or [latest],
    }


def bundle_raw(bundle_id='olivadice-standard', *, name='OlivaDice 常规组件',
               summary='常用跑团组件组合包', tags=('olivadice', 'dice'), plugins=None,
               detail_url=None):
    return {
        'bundle_id': bundle_id,
        'name': name,
        'summary': summary,
        'tags': list(tags),
        'plugins': plugins if plugins is not None else [
            {'namespace': NAMESPACE, 'note': '核心组件', 'optional': False},
        ],
        'detail_url': (
            detail_url
            if detail_url is not None
            else f'https://plugin.olivos.run/api/v1/feed/bundles/{bundle_id}.json'
        ),
    }


def index_raw(plugins, *, source_id='olivos-official', name='OlivOS 官方源',
              generated_at='2026-12-17T00:00:00Z', ttl_seconds=3600, mirrors_url=None,
              schema_version=1, bundles=None):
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
    if bundles is not None:
        document['bundles'] = bundles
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

    def __init__(self, routes=None, *, proxies=None, trust_env=False):
        self.routes = routes or {}
        self.calls = []
        self.headers = {}
        self.proxies = dict(proxies or {})
        self.trust_env = trust_env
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


def wait_for_event(host, predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        events = host.snapshot('events')
        if any(predicate(item) for item in events):
            return events
        time.sleep(0.02)
    raise AssertionError(f'expected event not published within {timeout}s')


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


def test_config_frontend_timeout_and_official_fallback_defaults():
    official = pluginMarketAPI.BUILTIN_OFFICIAL_SOURCE
    assert official['fallback_urls'] == pluginMarketAPI.OFFICIAL_FALLBACK_URLS
    assert official['fallback_urls'][0].startswith('https://cdn.jsdelivr.net/gh/OlivOS-Team/OlivOSPluginHub@')
    assert official['fallback_urls'][1].startswith('https://raw.githubusercontent.com/OlivOS-Team/OlivOSPluginHub/')
    assert official['allow_proxy_rewrite'] is True
    normalized = pluginMarketAPI.validate_and_normalize_market_config({
        'sources': [copy.deepcopy(official)],
    })
    assert normalized['frontend_network'] == {'timeout_seconds': 30}
    assert normalized['sources'][0]['allow_proxy_rewrite'] is True
    # 旧配置缺失新字段时补默认值；自定义源默认不允许代理重写
    legacy = pluginMarketAPI.validate_and_normalize_market_config({
        'sources': [
            {'id': OFFICIAL_ID, 'url': OFFICIAL_URL, 'fallback_urls': []},
            {'id': 'custom', 'name': 'Custom', 'url': 'https://custom.example/feed.json'},
        ],
    })
    assert legacy['frontend_network']['timeout_seconds'] == 30
    assert legacy['sources'][0]['fallback_urls'] == pluginMarketAPI.OFFICIAL_FALLBACK_URLS
    assert legacy['sources'][0]['allow_proxy_rewrite'] is True
    assert legacy['sources'][1]['allow_proxy_rewrite'] is False
    # 显式值保留；整浮点归一化为整数
    explicit = pluginMarketAPI.validate_and_normalize_market_config({
        'sources': [
            dict(copy.deepcopy(official), allow_proxy_rewrite=False),
            {'id': 'custom', 'name': 'Custom', 'url': 'https://custom.example/feed.json',
             'allow_proxy_rewrite': True},
        ],
        'frontend_network': {'timeout_seconds': 12.0},
    })
    assert explicit['frontend_network']['timeout_seconds'] == 12
    assert type(explicit['frontend_network']['timeout_seconds']) is int
    assert explicit['sources'][0]['allow_proxy_rewrite'] is False
    assert explicit['sources'][1]['allow_proxy_rewrite'] is True


@pytest.mark.parametrize('value', [True, '30', 0, 301, -1, None])
def test_config_frontend_timeout_and_proxy_flag_reject_invalid_values(value):
    with pytest.raises(pluginMarketAPI.MarketError):
        pluginMarketAPI.validate_and_normalize_market_config({
            'sources': [copy.deepcopy(pluginMarketAPI.BUILTIN_OFFICIAL_SOURCE)],
            'frontend_network': {'timeout_seconds': value},
        })
    if isinstance(value, bool):
        return
    with pytest.raises(pluginMarketAPI.MarketError):
        pluginMarketAPI.validate_and_normalize_market_config({
            'sources': [
                {'id': OFFICIAL_ID, 'url': OFFICIAL_URL, 'allow_proxy_rewrite': value},
            ],
        })
    with pytest.raises(pluginMarketAPI.MarketError):
        pluginMarketAPI.validate_and_normalize_market_config({
            'sources': [
                {'id': OFFICIAL_ID, 'url': OFFICIAL_URL},
                {'id': 'custom', 'name': 'Custom', 'url': 'https://custom.example/feed.json',
                 'allow_proxy_rewrite': value},
            ],
        })
    with pytest.raises(pluginMarketAPI.MarketError):
        pluginMarketAPI.validate_and_normalize_market_config({
            'sources': [copy.deepcopy(pluginMarketAPI.BUILTIN_OFFICIAL_SOURCE)],
            'frontend_network': [],
        })


def test_config_migrates_legacy_official_fallback_and_preserves_custom():
    legacy = pluginMarketAPI.LEGACY_OFFICIAL_FALLBACK_URL
    normalized = pluginMarketAPI.validate_and_normalize_market_config({
        'sources': [{
            'id': OFFICIAL_ID,
            'url': OFFICIAL_URL,
            'fallback_urls': [legacy, 'https://custom.example/feed.json'],
        }],
    })
    assert normalized['sources'][0]['fallback_urls'] == [
        *pluginMarketAPI.OFFICIAL_FALLBACK_URLS,
        'https://custom.example/feed.json',
    ]
    reversed_order = pluginMarketAPI.validate_and_normalize_market_config({
        'sources': [{
            'id': OFFICIAL_ID,
            'url': OFFICIAL_URL,
            'fallback_urls': ['https://custom.example/feed.json', legacy, legacy],
        }],
    })
    assert reversed_order['sources'][0]['fallback_urls'] == [
        'https://custom.example/feed.json',
        *pluginMarketAPI.OFFICIAL_FALLBACK_URLS,
    ]


def test_config_roundtrip_persists_frontend_timeout_and_source_proxy(client, host):
    initial = client.get('/api/plugins/market/config').json
    payload = copy.deepcopy(initial['persisted_config'])
    payload['frontend_network'] = {'timeout_seconds': 45}
    payload['sources'][0]['allow_proxy_rewrite'] = False
    payload['sources'].append({
        'id': 'custom',
        'name': 'Custom',
        'url': 'https://custom.example/feed.json',
        'allow_proxy_rewrite': True,
    })
    saved = client.put('/api/plugins/market/config', json={
        'revision': initial['revision'],
        'config': payload,
    })
    assert saved.status_code == 200
    assert saved.json['config']['frontend_network']['timeout_seconds'] == 45
    assert saved.json['persisted_config']['sources'][0]['allow_proxy_rewrite'] is False
    assert saved.json['persisted_config']['sources'][1]['allow_proxy_rewrite'] is True
    persisted = json.loads((host.root / 'conf/plugin_market.json').read_text(encoding='utf-8'))
    assert persisted['frontend_network']['timeout_seconds'] == 45
    assert persisted['sources'][1]['allow_proxy_rewrite'] is True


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
    response = client.get('/api/plugins/market/plugin', query_string={'namespace': NAMESPACE})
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
                   detail_url='https://a.example/plugins/MarketFixture.json',
                   trust_tier='community')],
        source_id='source-a', name='Source A',
    )
    doc_b = index_raw(
        [entry_raw(asset=market_asset(raw_b, version='2.0', svn=2), version='2.0', svn=2,
                   detail_url='https://b.example/plugins/MarketFixture.json',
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
    detail_url = 'https://plugin.olivos.run/api/v1/feed/plugins/MarketFixture.json'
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
                   detail_url='https://a.example/plugins/MarketFixture.json')],
        source_id='source-a', name='Source A',
    )
    doc_b = index_raw(
        [entry_raw(asset=market_asset(raw_b, version='2.0', svn=2), version='2.0', svn=2,
                   detail_url='https://b.example/plugins/MarketFixture.json')],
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
# 前端模式：catalog cache / ingest / 详情与组合包 ingest
# ---------------------------------------------------------------------------

def index_body(plugins=None, **kwargs):
    raw = index_raw([entry_raw()] if plugins is None else plugins, **kwargs)
    return json.loads(raw.decode('utf-8'))


def catalog_ingest_item(source_id=OFFICIAL_ID, *, origin_url=OFFICIAL_URL, candidate_url=None,
                        final_url=None, mirror_id='', ok=True, body=None, mirrors_doc=None, error=''):
    item = {
        'source_id': source_id,
        'origin_url': origin_url,
        'candidate_url': candidate_url or origin_url,
        'final_url': final_url or candidate_url or origin_url,
        'mirror_id': mirror_id,
        'ok': ok,
        'error': error,
    }
    if body is not None:
        item['body'] = body
    if mirrors_doc is not None:
        item['mirrors_doc'] = mirrors_doc
    return item


def test_catalog_cache_is_read_only_and_requires_no_backend_network(client, monkeypatch):
    def fail_session(*args, **kwargs):
        raise AssertionError('catalog/cache must not open a network session')

    monkeypatch.setattr(pluginMarketAPI, 'create_http_session', fail_session)
    response = client.get('/api/plugins/market/catalog/cache')
    assert response.status_code == 200
    data = response.json
    assert data['ok'] is True
    assert data['fresh'] is False
    assert data['catalog'] is None
    assert data['needs_fetch'] == [OFFICIAL_ID]
    source = data['sources'][0]
    assert source['id'] == OFFICIAL_ID
    assert source['url'] == OFFICIAL_URL
    assert source['fallback_urls'] == pluginMarketAPI.OFFICIAL_FALLBACK_URLS
    assert source['allow_proxy_rewrite'] is True
    assert data['mirrors']['mirrors']
    assert any(item['id'] == 'gh-proxy-com' for item in data['mirrors']['mirrors'])


def test_catalog_cache_fresh_after_ingest_and_invalidated_by_source_change(host, client, manager, monkeypatch):
    payload = {
        'refresh': True,
        'sources': [catalog_ingest_item(body=index_body(bundles=[bundle_raw()]))],
    }
    ingested = client.post('/api/plugins/market/catalog/ingest', json=payload)
    assert ingested.status_code == 200
    catalog = ingested.json
    assert catalog['source_id'] == OFFICIAL_ID
    assert catalog['plugins'][0]['namespace'] == NAMESPACE
    assert catalog['bundles'][0]['bundle_id'] == 'olivadice-standard'

    def fail_session(*args, **kwargs):
        raise AssertionError('fresh cache must not open a network session')

    monkeypatch.setattr(pluginMarketAPI, 'create_http_session', fail_session)
    cache = client.get('/api/plugins/market/catalog/cache')
    assert cache.status_code == 200
    state = cache.json
    assert state['fresh'] is True
    assert state['needs_fetch'] == []
    assert state['catalog']['ok'] is True
    assert state['catalog']['plugins'][0]['namespace'] == NAMESPACE
    assert state['catalog']['bundles'][0]['bundle_id'] == 'olivadice-standard'

    # 修改源配置后旧缓存不再新鲜
    write_config(host, [make_source('custom', 'Custom', 'https://custom.example/feed.json', 1)])
    state_changed = client.get('/api/plugins/market/catalog/cache').json
    assert state_changed['fresh'] is False
    assert state_changed['needs_fetch'] == ['custom']


def test_catalog_ingest_accepts_mirror_rewrite_without_adding_mirror_origin(client, manager):
    raw_url = pluginMarketAPI.OFFICIAL_FALLBACK_URLS[1]
    mirror_url = 'https://gh-proxy.com/' + raw_url
    raw_detail = (
        'https://raw.githubusercontent.com/OlivOS-Team/OlivOSPluginHub/market-index/api/v1/feed/'
        'plugins/MarketFixture.json'
    )
    body = index_body([entry_raw(detail_url=raw_detail)])
    response = client.post('/api/plugins/market/catalog/ingest', json={
        'refresh': True,
        'sources': [catalog_ingest_item(
            origin_url=raw_url,
            candidate_url=mirror_url,
            final_url=mirror_url,
            mirror_id='gh-proxy-com',
            body=body,
        )],
    })
    assert response.status_code == 200
    entry = manager.source_caches[OFFICIAL_ID]
    assert entry['origin_url'] == raw_url
    assert entry['candidate_url'] == mirror_url
    assert entry['mirror_id'] == 'gh-proxy-com'
    assert 'https://gh-proxy.com' not in entry['allowed_origins']
    assert 'https://raw.githubusercontent.com' in entry['allowed_origins']
    assert entry['detail_urls'][NAMESPACE] == raw_detail
    assert response.json['plugins'][0]['namespace'] == NAMESPACE

    rejected = client.post('/api/plugins/market/catalog/ingest', json={
        'sources': [catalog_ingest_item(
            origin_url=raw_url,
            candidate_url='https://evil.example/feed.json',
            body=body,
        )],
    })
    assert rejected.status_code == 403
    assert rejected.json['code'] == 'market_security_error'


def test_catalog_ingest_rejects_mirror_rewrite_when_source_disallows_or_strategy_direct(host, client, manager):
    raw_url = 'https://raw.githubusercontent.com/OlivOS-Team/OlivOSPluginHub/market-index/api/v1/feed/index.html'
    mirror_url = 'https://gh-proxy.com/' + raw_url
    body = index_body([entry_raw(detail_url=(
        'https://raw.githubusercontent.com/OlivOS-Team/OlivOSPluginHub/market-index/api/v1/feed/'
        'plugins/MarketFixture.json'
    ))])
    write_config(host, [make_source('raw-source', 'Raw', raw_url, 1)], source_preferences={})
    response = client.post('/api/plugins/market/catalog/ingest', json={
        'sources': [catalog_ingest_item(
            source_id='raw-source',
            origin_url=raw_url,
            candidate_url=mirror_url,
            mirror_id='gh-proxy-com',
            body=body,
        )],
    })
    assert response.status_code == 403
    assert response.json['code'] == 'market_security_error'

    # 允许重写但镜像策略为 direct 时同样不接受改写 URL
    write_config(
        host,
        [dict(make_source('raw-source', 'Raw', raw_url, 1), allow_proxy_rewrite=True)],
        mirror={'strategy': 'direct', 'selected_id': '', 'custom_mirrors': []},
    )
    direct_response = client.post('/api/plugins/market/catalog/ingest', json={
        'sources': [catalog_ingest_item(
            source_id='raw-source',
            origin_url=raw_url,
            candidate_url=mirror_url,
            mirror_id='gh-proxy-com',
            body=body,
        )],
    })
    assert direct_response.status_code == 403


def test_catalog_ingest_partial_sources_merge_fresh_cache_and_ignore_unknown(host, client, manager):
    custom = dict(make_source('custom', 'Custom', 'https://custom.example/feed.json', 20),
                  allow_proxy_rewrite=False)
    write_config(host, [copy.deepcopy(pluginMarketAPI.BUILTIN_OFFICIAL_SOURCE), custom])
    custom_body = index_body(
        [entry_raw(detail_url='https://custom.example/plugins/MarketFixture.json')],
        source_id='custom',
        name='Custom',
    )
    official_resp = client.post('/api/plugins/market/catalog/ingest', json={
        'refresh': True,
        'sources': [
            catalog_ingest_item(body=index_body()),
            catalog_ingest_item(source_id='unknown', ok=True, body=index_body()),
        ],
    })
    assert official_resp.status_code == 200
    assert [item['id'] for item in official_resp.json['sources']] == [OFFICIAL_ID, 'custom']
    assert official_resp.json['errors'][0]['source_id'] == 'custom'

    second = client.post('/api/plugins/market/catalog/ingest', json={
        'refresh': False,
        'sources': [catalog_ingest_item(
            source_id='custom',
            origin_url='https://custom.example/feed.json',
            body=custom_body,
        )],
    })
    assert second.status_code == 200
    catalog = second.json
    assert catalog['errors'] == []
    plugin = catalog['plugins'][0]
    assert [variant['source_id'] for variant in plugin['available_sources']] == [OFFICIAL_ID, 'custom']
    assert OFFICIAL_ID in manager.source_caches


def test_catalog_ingest_failure_uses_stale_cache_or_reports_errors(host, client, manager, monkeypatch):
    ok_resp = client.post('/api/plugins/market/catalog/ingest', json={
        'sources': [catalog_ingest_item(body=index_body(ttl_seconds=0))],
    })
    assert ok_resp.status_code == 200

    stale = client.post('/api/plugins/market/catalog/ingest', json={
        'sources': [catalog_ingest_item(ok=False, error='browser CORS blocked')],
    })
    assert stale.status_code == 200
    data = stale.json
    assert data['stale'] is True
    assert data['plugins'][0]['namespace'] == NAMESPACE
    assert data['errors'][0]['source_id'] == OFFICIAL_ID
    assert data['errors'][0]['stale'] is True
    assert 'browser CORS blocked' in data['errors'][0]['error']

    manager.source_caches.clear()
    failed = client.post('/api/plugins/market/catalog/ingest', json={
        'sources': [catalog_ingest_item(ok=False, error='browser CORS blocked')],
    })
    assert failed.status_code == 502
    assert failed.json['code'] == 'market_upstream_error'


def test_catalog_ingest_invalid_body_and_duplicate_source_entries(client):
    malformed = client.post('/api/plugins/market/catalog/ingest', json={
        'sources': [catalog_ingest_item(body={'schema_version': 2, 'plugins': 'nope'})],
    })
    assert malformed.status_code == 502
    assert malformed.json['code'] == 'market_upstream_error'

    first_body = index_body([entry_raw(version='1.0')])
    second_body = index_body([entry_raw(version='2.0')])
    duplicate = client.post('/api/plugins/market/catalog/ingest', json={
        'sources': [
            catalog_ingest_item(body=first_body),
            catalog_ingest_item(body=second_body),
        ],
    })
    assert duplicate.status_code == 200
    assert duplicate.json['plugins'][0]['latest']['version'] == '1.0'


def test_catalog_ingest_rejects_oversized_body(monkeypatch, client):
    monkeypatch.setattr(pluginMarketAPI, 'MAX_INDEX_BYTES', 64)
    response = client.post('/api/plugins/market/catalog/ingest', json={
        'sources': [catalog_ingest_item(body=index_body())],
    })
    assert response.status_code == 502
    assert response.json['code'] == 'market_upstream_error'


def test_backend_detail_uses_mirror_candidates_for_raw_fallback_source(client, manager, monkeypatch):
    raw_base = 'https://raw.githubusercontent.com/OlivOS-Team/OlivOSPluginHub/market-index/api/v1/feed'
    raw_index = raw_base + '/index.html'
    raw_detail = raw_base + '/plugins/MarketFixture.json'
    detail = {'description': 'from raw fallback', 'maintainers': []}
    ingest = client.post('/api/plugins/market/catalog/ingest', json={
        'sources': [catalog_ingest_item(
            origin_url=raw_index,
            candidate_url='https://gh-proxy.com/' + raw_index,
            final_url='https://gh-proxy.com/' + raw_index,
            mirror_id='gh-proxy-com',
            body=index_body([entry_raw(detail_url=raw_detail)]),
        )],
    })
    assert ingest.status_code == 200

    sessions = install_fake_network(monkeypatch, {
        'https://gh-proxy.com/': FakeResponse(503, b'proxy busy'),
        raw_detail: FakeResponse(200, detail),
    })
    result = manager.get_detail(NAMESPACE)
    assert result['description'] == 'from raw fallback'
    calls = [call['url'] for call in sessions[-1].calls]
    assert calls[0].startswith('https://gh-proxy.com/')
    assert raw_detail in calls


def test_plugin_and_bundle_ingest_normalize_and_cache_without_network(client, manager, monkeypatch):
    detail_url = f'https://plugin.olivos.run/api/v1/feed/plugins/{NAMESPACE}.json'
    bundle_detail_url = 'https://plugin.olivos.run/api/v1/feed/bundles/olivadice-standard.json'
    catalog_resp = client.post('/api/plugins/market/catalog/ingest', json={
        'sources': [catalog_ingest_item(body=index_body(bundles=[bundle_raw()]))],
    })
    assert catalog_resp.status_code == 200

    def fail_session(*args, **kwargs):
        raise AssertionError('ingest endpoints must not open a network session')

    monkeypatch.setattr(pluginMarketAPI, 'create_http_session', fail_session)
    plugin_detail_body = {
        'namespace': NAMESPACE,
        'description': 'Browser fetched detail',
        'maintainers': [{'name': 'OlivOS-Team', 'github': 'OlivOS-Team'}],
    }
    plugin_resp = client.post('/api/plugins/market/plugin/ingest', json={
        'namespace': NAMESPACE,
        'source_id': OFFICIAL_ID,
        'final_url': detail_url,
        'body': plugin_detail_body,
    })
    assert plugin_resp.status_code == 200
    assert plugin_resp.json['description'] == 'Browser fetched detail'
    assert plugin_resp.json['namespace'] == NAMESPACE
    assert plugin_resp.json['source_id'] == OFFICIAL_ID
    cached = client.get('/api/plugins/market/plugin', query_string={'namespace': NAMESPACE})
    assert cached.status_code == 200
    assert cached.json['description'] == 'Browser fetched detail'

    bundle_body = {
        'schema_version': 1,
        'bundle_id': 'olivadice-standard',
        'description': 'Browser fetched bundle',
        'plugins': [{'namespace': NAMESPACE, 'note': '核心组件', 'optional': False}],
    }
    bundle_resp = client.post('/api/plugins/market/bundle/ingest', json={
        'bundle_id': 'olivadice-standard',
        'source_id': OFFICIAL_ID,
        'final_url': bundle_detail_url,
        'body': bundle_body,
    })
    assert bundle_resp.status_code == 200
    assert bundle_resp.json['description'] == 'Browser fetched bundle'
    assert bundle_resp.json['bundle_id'] == 'olivadice-standard'
    cached_bundle = client.get('/api/plugins/market/bundle', query_string={
        'bundle_id': 'olivadice-standard',
    })
    assert cached_bundle.status_code == 200
    assert cached_bundle.json['description'] == 'Browser fetched bundle'


def test_detail_ingest_errors_for_missing_catalog_bad_url_and_bad_body(client):
    missing = client.post('/api/plugins/market/plugin/ingest', json={
        'namespace': NAMESPACE,
        'source_id': OFFICIAL_ID,
        'final_url': 'https://plugin.olivos.run/api/v1/feed/plugins/MarketFixture.json',
        'body': {'description': 'x'},
    })
    assert missing.status_code == 404
    assert missing.json['code'] == 'market_not_found'

    client.post('/api/plugins/market/catalog/ingest', json={
        'sources': [catalog_ingest_item(body=index_body(bundles=[bundle_raw()]))],
    })
    bad_url = client.post('/api/plugins/market/plugin/ingest', json={
        'namespace': NAMESPACE,
        'source_id': OFFICIAL_ID,
        'final_url': 'https://evil.example/plugins/MarketFixture.json',
        'body': {'description': 'x'},
    })
    assert bad_url.status_code == 403
    assert bad_url.json['code'] == 'market_security_error'

    bad_body = client.post('/api/plugins/market/plugin/ingest', json={
        'namespace': NAMESPACE,
        'source_id': OFFICIAL_ID,
        'final_url': f'https://plugin.olivos.run/api/v1/feed/plugins/{NAMESPACE}.json',
        'body': ['not', 'an', 'object'],
    })
    assert bad_body.status_code == 502
    assert bad_body.json['code'] == 'market_upstream_error'

    bad_bundle_url = client.post('/api/plugins/market/bundle/ingest', json={
        'bundle_id': 'olivadice-standard',
        'source_id': OFFICIAL_ID,
        'final_url': 'https://evil.example/bundles/olivadice-standard.json',
        'body': {'schema_version': 1, 'bundle_id': 'olivadice-standard'},
    })
    assert bad_bundle_url.status_code == 403
    assert bad_bundle_url.json['code'] == 'market_security_error'


def test_detail_ingest_accepts_mirror_candidate_for_raw_detail_url(client):
    raw_base = 'https://raw.githubusercontent.com/OlivOS-Team/OlivOSPluginHub/market-index/api/v1/feed'
    raw_detail = raw_base + '/plugins/MarketFixture.json'
    mirror_detail = 'https://gh-proxy.com/' + raw_detail
    ingest = client.post('/api/plugins/market/catalog/ingest', json={
        'sources': [catalog_ingest_item(
            origin_url=raw_base + '/index.html',
            candidate_url='https://gh-proxy.com/' + raw_base + '/index.html',
            mirror_id='gh-proxy-com',
            body=index_body([entry_raw(detail_url=raw_detail)]),
        )],
    })
    assert ingest.status_code == 200
    response = client.post('/api/plugins/market/plugin/ingest', json={
        'namespace': NAMESPACE,
        'source_id': OFFICIAL_ID,
        'candidate_url': mirror_detail,
        'final_url': mirror_detail,
        'body': {'description': 'mirror detail'},
    })
    assert response.status_code == 200
    assert response.json['description'] == 'mirror detail'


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


def test_builtin_mirrors_doc_entries_are_valid_and_rewrite():
    doc = copy.deepcopy(pluginMarketAPI.BUILTIN_MIRRORS_DOC)
    normalized = pluginMarketAPI.normalize_mirrors_doc(doc)
    assert normalized is not None
    ids = [item['id'] for item in normalized['mirrors']]
    assert len(ids) == len(set(ids))
    origin = 'https://github.com/OlivOS-Team/Demo/releases/download/v1/Demo.opk'
    prefix_mirrors = [item for item in normalized['mirrors'] if item['type'] == 'prefix']
    assert prefix_mirrors
    for mirror in prefix_mirrors:
        assert mirror['base_url'].startswith('https://')
        assert mirror['base_url'].endswith('/')
        assert pluginMarketAPI.rewrite_url_with_mirror(origin, mirror) == mirror['base_url'] + origin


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
    broken_ids = [item['mirror_id'] for item in broken]
    assert broken_ids[0] == 'gh-proxy-com'
    assert 'ghfast-top' not in broken_ids
    assert broken_ids[-1] == 'direct'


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


@pytest.mark.parametrize('proxy_url,peer,proxy_resolver', [
    ('http://127.0.0.1:2080', ('127.0.0.1', 2080), None),
    ('http://user:pass@192.168.1.5:8080', ('192.168.1.5', 8080), None),
    ('http://[::1]:7890', ('::1', 7890, 0, 0), None),
    ('socks5h://127.0.0.1:1080', ('127.0.0.1', 1080), None),
    ('http://127.0.0.1', ('127.0.0.1', 80), None),
    ('http://127.0.0.1:2080', ('::ffff:127.0.0.1', 2080, 0, 0), None),
    ('http://proxy.local:7890', ('127.0.0.1', 7890), lambda h, p: ['127.0.0.1']),
])
def test_connected_peer_allows_configured_local_and_private_proxy(proxy_url, peer, proxy_resolver):
    from types import SimpleNamespace

    response = FakeResponse(200, b'{"ok": true}')
    sock = SimpleNamespace(getpeername=lambda: peer)
    response.raw = SimpleNamespace(_connection=SimpleNamespace(sock=sock))
    session = FakeSession({OFFICIAL_URL: response}, proxies={'http': proxy_url, 'https': proxy_url})
    got, final_url = pluginMarketAPI.request_with_redirects(
        session,
        'GET',
        OFFICIAL_URL,
        resolver=lambda h, p: ['93.184.216.34'],
        proxy_resolver=proxy_resolver,
    )
    assert got is response
    assert final_url == OFFICIAL_URL
    assert not response.closed


def test_connected_peer_allows_system_proxy_and_respects_no_proxy(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setenv('HTTPS_PROXY', 'http://127.0.0.1:2080')
    monkeypatch.setenv('HTTP_PROXY', 'http://127.0.0.1:2080')
    monkeypatch.delenv('ALL_PROXY', raising=False)
    monkeypatch.delenv('all_proxy', raising=False)
    monkeypatch.delenv('NO_PROXY', raising=False)
    monkeypatch.delenv('no_proxy', raising=False)

    def make_resp():
        resp = FakeResponse(200, b'{}')
        sock = SimpleNamespace(getpeername=lambda: ('127.0.0.1', 2080))
        resp.raw = SimpleNamespace(_connection=SimpleNamespace(sock=sock))
        return resp

    with pluginMarketAPI.create_http_session({'proxy_mode': 'system'}) as sys_session:
        resp_ok = make_resp()
        monkeypatch.setattr(sys_session, 'request', lambda *a, **kw: resp_ok)
        got, _ = pluginMarketAPI.request_with_redirects(
            sys_session, 'GET', OFFICIAL_URL, resolver=lambda h, p: ['93.184.216.34'])
        assert got is resp_ok
        assert not resp_ok.closed

        # 命中 NO_PROXY 时不走代理，回环对端仍必须被 SSRF 校验拦截
        monkeypatch.setenv('NO_PROXY', 'plugin.olivos.run')
        resp_bypassed = make_resp()
        monkeypatch.setattr(sys_session, 'request', lambda *a, **kw: resp_bypassed)
        with pytest.raises(pluginMarketAPI.MarketSecurityError):
            pluginMarketAPI.request_with_redirects(
                sys_session, 'GET', OFFICIAL_URL, resolver=lambda h, p: ['93.184.216.34'])
        assert resp_bypassed.closed

    # direct 模式忽略系统代理，回环对端仍必须被拦截
    monkeypatch.delenv('NO_PROXY', raising=False)
    with pluginMarketAPI.create_http_session({'proxy_mode': 'direct'}) as direct_session:
        resp_direct = make_resp()
        monkeypatch.setattr(direct_session, 'request', lambda *a, **kw: resp_direct)
        with pytest.raises(pluginMarketAPI.MarketSecurityError):
            pluginMarketAPI.request_with_redirects(
                direct_session, 'GET', OFFICIAL_URL, resolver=lambda h, p: ['93.184.216.34'])
        assert resp_direct.closed


@pytest.mark.parametrize('peer', [
    ('127.0.0.1', 443),
    ('10.0.0.8', 2080),
])
def test_connected_peer_still_blocks_mismatched_peer_under_proxy(peer):
    from types import SimpleNamespace

    response = FakeResponse(200, b'{}')
    sock = SimpleNamespace(getpeername=lambda: peer)
    response.raw = SimpleNamespace(_connection=SimpleNamespace(sock=sock))
    session = FakeSession(
        {OFFICIAL_URL: response},
        proxies={'http': 'http://127.0.0.1:2080', 'https': 'http://127.0.0.1:2080'},
    )
    with pytest.raises(pluginMarketAPI.MarketSecurityError):
        pluginMarketAPI.request_with_redirects(
            session, 'GET', OFFICIAL_URL, resolver=lambda h, p: ['93.184.216.34'])
    assert response.closed


def test_proxy_does_not_bypass_private_target_url_validation():
    session = FakeSession(
        {'https://private.example/': FakeResponse(200, b'{}')},
        proxies={'http': 'http://127.0.0.1:2080', 'https': 'http://127.0.0.1:2080'},
    )
    with pytest.raises(pluginMarketAPI.MarketSecurityError):
        pluginMarketAPI.request_with_redirects(
            session, 'GET', 'https://private.example/feed.json', resolver=lambda h, p: ['10.0.0.8'])
    assert session.calls == []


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
    # 后端先更新任务状态、释放锁后再发布 market_task_done，需等待事件落地避免竞态。
    events = [item['type'] for item in wait_for_event(
        host, lambda item: item['type'] == 'market_task_done' and item.get('task_id') == task_id)]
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


def test_stage_summary_exposes_sha256_and_enqueue_reuses_staged_draft(client, host, manager, monkeypatch):
    raw = zip_bytes(plugin_members())
    asset = market_asset(raw, allow_proxy_rewrite=False)
    download_hits = 0

    def download(session, method, url, headers):
        nonlocal download_hits
        download_hits += 1
        return FakeResponse(200, raw)

    install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, index_raw([entry_raw(asset=asset)])),
        asset['origin_url']: download,
    })

    first_res = manager.enqueue_install({'namespace': NAMESPACE})
    first = wait_for_task(manager, first_res['task_id'])
    assert first['status'] == 'done'
    assert first['stage_summary']['sha256'] == asset['sha256']
    assert download_hits == 1

    inventory = client.get('/api/plugins/files').json
    assert len(inventory['staged']) == 1
    assert inventory['staged'][0]['sha256'] == asset['sha256']

    # 同一版本已在暂存草稿中时，再次 enqueue 不得重复下载，也不得新建重复任务卡片
    second_res = manager.enqueue_install({'namespace': NAMESPACE})
    assert second_res['task_id'] == first['task_id']
    assert second_res['tasks'][0]['status'] == 'done'
    assert second_res['tasks'][0]['upload_id'] == first['upload_id']
    assert second_res['tasks'][0]['stage_summary']['sha256'] == asset['sha256']
    assert len(manager.list_tasks()) == 1
    assert download_hits == 1

    # 丢弃暂存草稿后，再次 enqueue 应重新下载
    assert client.delete(f"{pluginFileAPI.STAGE_URL}/{first['upload_id']}").status_code == 200
    third_res = manager.enqueue_install({'namespace': NAMESPACE})
    assert third_res['task_id'] != first['task_id']
    third = wait_for_task(manager, third_res['task_id'])
    assert third['status'] == 'done'
    assert download_hits == 2


def test_enqueue_install_reuses_frontend_staged_draft_without_redownload(client, manager, monkeypatch):
    raw = zip_bytes(plugin_members())
    asset = market_asset(raw, allow_proxy_rewrite=False)
    download_hits = 0

    def download(session, method, url, headers):
        nonlocal download_hits
        download_hits += 1
        return FakeResponse(200, raw)

    install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, index_raw([entry_raw(asset=asset)])),
        asset['origin_url']: download,
    })
    manager.get_catalog()

    # 模拟前端下载模式先通过 /api/plugins/files/stage 完成暂存（此时 manager.tasks 为空）
    spec = manager._resolve_install_spec({'namespace': NAMESPACE})
    staged = stage_market_opk(client, raw, spec['market_meta']).json
    assert staged['sha256'] == asset['sha256']

    first = manager.enqueue_install({'namespace': NAMESPACE})
    assert first['tasks'][0]['status'] == 'done'
    assert first['tasks'][0]['upload_id'] == staged['upload_id']
    assert download_hits == 0

    second = manager.enqueue_install({'namespace': NAMESPACE})
    assert second['task_id'] == first['task_id']
    assert len(manager.list_tasks()) == 1
    assert download_hits == 0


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
    failed_events = [
        item for item in wait_for_event(
            host,
            lambda item: item['type'] == 'market_task_failed' and item.get('task_id') == task_id,
        )
        if item['type'] == 'market_task_failed'
    ]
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
    ('GET', '/api/plugins/market/plugin?namespace=MarketFixture'),
    ('GET', '/api/plugins/market/bundle?bundle_id=olivadice-standard'),
    ('GET', '/api/plugins/market/catalog/cache'),
    ('POST', '/api/plugins/market/catalog/ingest'),
    ('POST', '/api/plugins/market/plugin/ingest'),
    ('POST', '/api/plugins/market/bundle/ingest'),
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


def test_market_sort_options_labels_default_and_order():
    result = run_market_frontend(r"""
const { ctx } = createHarness();
const options = vm.runInContext(
  'MARKET_SORT_OPTIONS.map((item) => [item.id, OlivOSI18N.t(item.key)])',
  ctx,
);
const defaultSort = ctx.defaultMarketFilters().sort;
const plugins = [
  { namespace: 'Zeta', name: 'Alpha', status: 'active', category: 'utility',
    trust_tier: 'community', latest: { published_at: '2026-01-01T00:00:00Z' }, tags: [] },
  { namespace: 'Alpha', name: 'Zeta', status: 'active', category: 'utility',
    trust_tier: 'official', latest: { published_at: '2026-03-01T00:00:00Z' }, tags: [] },
  { namespace: 'Mid', name: 'Mid', status: 'active', category: 'utility',
    trust_tier: 'verified', latest: { published_at: '2026-02-01T00:00:00Z' }, tags: [] },
];
const m = ctx.state.market;
m.filters = ctx.defaultMarketFilters();
const byDefault = ctx.filterAndSortMarketPlugins(plugins).map((p) => p.namespace);
m.filters.sort = 'name';
const byName = ctx.filterAndSortMarketPlugins(plugins).map((p) => p.name);
m.filters.sort = 'namespace';
const byNamespace = ctx.filterAndSortMarketPlugins(plugins).map((p) => p.namespace);
m.filters.sort = 'trust';
const byTrust = ctx.filterAndSortMarketPlugins(plugins).map((p) => p.trust_tier);
console.log(JSON.stringify({ options, defaultSort, byDefault, byName, byNamespace, byTrust }));
""")
    assert result['options'] == [
        ['published_at', '最近更新'],
        ['name', '名称 A-Z'],
        ['namespace', '包名 A-Z'],
        ['trust', '信任等级'],
    ]
    assert result['defaultSort'] == 'published_at'
    assert result['byDefault'] == ['Alpha', 'Mid', 'Zeta']
    assert result['byName'] == ['Alpha', 'Mid', 'Zeta']
    assert result['byNamespace'] == ['Alpha', 'Mid', 'Zeta']
    assert result['byTrust'] == ['official', 'verified', 'community']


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


def test_opk_version_format_omits_redundant_svn_label():
    result = run_market_frontend(r"""
const { ctx } = createHarness();
console.log(JSON.stringify({
  normal: ctx.opkVersion({ version: '3.0.18', svn: 26 }),
  missing: ctx.opkVersion({}),
}));
""")
    assert result == {'normal': '3.0.18 / 26', 'missing': '— / —'}


def test_market_home_showcase_shows_single_random_item_and_refreshes():
    result = run_market_frontend(r"""
const { ctx, getEl } = createHarness();
const m = ctx.state.market;
m.catalog = {
  plugins: Array.from({length:7}, (_, i) => ({
    name:'Demo'+i, namespace:'Demo'+i, status:'active', category:'utility',
    latest:{}, trust_tier:'official',
  })),
  bundles: Array.from({length:4}, (_, i) => ({
    bundle_id:'b'+i, source_id:'s1', name:'Bundle'+i, summary:'', tags:[],
    plugins:[], available_sources:[],
  })),
};
const pluginTitles = () => getEl('market-featured-grid')
  .querySelectorAll('.market-card-title-btn').map(b => b.textContent);
const bundleTitles = () => getEl('market-home-bundles-grid')
  .querySelectorAll('.market-card-title-btn').map(b => b.textContent);
ctx.renderMarketHomeView();
const initial = { plugins: pluginTitles(), bundles: bundleTitles() };
const refreshDisabled = {
  plugins: getEl('market-featured-refresh').disabled,
  bundles: getEl('market-home-bundles-refresh').disabled,
};
getEl('market-featured-refresh').click();
const afterPlugin = { plugins: pluginTitles(), bundles: bundleTitles() };
getEl('market-home-bundles-refresh').click();
const afterBundle = { plugins: pluginTitles(), bundles: bundleTitles() };
m.catalog.bundles = [];
ctx.renderMarketHomeView();
const emptyBundles = {
  hidden: getEl('market-home-bundles-section').hidden,
  single: getEl('market-home-showcase').classList.contains('is-single'),
};
console.log(JSON.stringify({ initial, refreshDisabled, afterPlugin, afterBundle, emptyBundles }));
""")
    assert len(result['initial']['plugins']) == 1
    assert len(result['initial']['bundles']) == 1
    assert result['refreshDisabled'] == {'plugins': False, 'bundles': False}
    assert result['afterPlugin']['plugins'][0] != result['initial']['plugins'][0]
    assert result['afterPlugin']['bundles'] == result['initial']['bundles']
    assert result['afterBundle']['bundles'][0] != result['initial']['bundles'][0]
    assert result['afterBundle']['plugins'] == result['afterPlugin']['plugins']
    assert result['emptyBundles'] == {'hidden': True, 'single': True}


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
const warning = getEl('market-detail-content').querySelector('.market-svn-warning')?.textContent;
const warningClass = getEl('market-detail-content').querySelector('.market-svn-warning')?.className || '';
m.runtime = {olivos_svn: 10};
const compatibleHidden = versions() && !getEl('market-detail-content').querySelector('.market-svn-warning');
m.runtime = {olivos_svn: 50};
m.config.allow_prerelease = true;
console.log(JSON.stringify({stable, all:versions(), warning, warningClass, compatibleHidden}));
""")
    assert result['stable'] == ['v1'] and result['all'] == ['v2', 'v1']
    assert '20' in result['warning']
    assert 'is-warning' in result['warningClass']
    assert result['compatibleHidden'] is True


def test_frontend_market_svn_warning_only_shows_when_current_version_is_lower():
    result = run_market_frontend(r"""
const { ctx, getEl } = createHarness();
const m = ctx.state.market;
m.config = { allow_prerelease: false };
m.detailNamespace = 'Demo';
m.catalog = { plugins: [{
  namespace: 'Demo', name: 'Demo', status: 'active', trust_tier: 'official', category: 'utility',
  latest: { min_olivos_svn: 190, asset: {}, versions: [] },
  versions: [],
}] };
function renderAt(svn) {
  m.runtime = svn === null ? null : { olivos_svn: svn };
  ctx.renderMarketDetailView();
  const badge = getEl('market-detail-content').querySelector('.market-svn-warning');
  return badge ? { text: badge.textContent, className: badge.className } : null;
}
console.log(JSON.stringify({
  lower: renderAt(189),
  equal: renderAt(190),
  higher: renderAt(200),
  unknown: renderAt(null),
}));
""")
    assert result['lower'] is not None
    assert '190' in result['lower']['text']
    assert 'is-warning' in result['lower']['className']
    assert result['equal'] is None
    assert result['higher'] is None
    assert result['unknown'] is None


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
m.config = { download_mode: 'backend', sources: [{ id: 's', url: 'https://old.example/' }] };
m.view = 'detail';
let release;
setFetch(async (url) => ({ ok: true, json: async () => {
  if (url.includes('/catalog')) return m.catalog;
  if (url.includes('/config')) return { config: { sources: [{ id: 's', url: 'https://new.example/' }] } };
  if (url.startsWith('/api/plugins/market/plugin')) {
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
    assert '.market-hero .market-search-bar' in css
    assert 'flex-wrap: nowrap;' in css
    assert '.market-more-actions-menu' in css
    assert 'scrollToMarketPendingChanges' in app
    assert 'revealMarketTasksPanel' not in app
    assert "button('market_in_draft_review', () => scrollToMarketPendingChanges()" in app
    assert "button('market_in_draft_review', () => openOpkBatch(), 'primary')" not in app
    html = (root / 'OlivOS/webUI/static/index.html').read_text(encoding='utf-8')
    assert 'id="market-tasks-review"' in html
    assert "bind('market-tasks-review', () => openOpkBatch())" in app
    assert '.market-stats-grid' in css and 'margin: 16px 0;' in css


# ---------------------------------------------------------------------------
# 组合包（bundles）后端回归测试
# ---------------------------------------------------------------------------

def test_bundle_summary_and_detail_normalization_and_sanitization():
    assert pluginMarketAPI.normalize_bundle_summary(None) is None
    assert pluginMarketAPI.normalize_bundle_summary({'bundle_id': 'Bad_ID'}) is None
    assert pluginMarketAPI.normalize_bundle_summary({'bundle_id': 'a'}) is None
    assert pluginMarketAPI.normalize_bundle_summary({'bundle_id': '../escape'}) is None

    summary = pluginMarketAPI.normalize_bundle_summary({
        'bundle_id': 'olivadice-standard',
        'name': '  OlivaDice 常规组件  ',
        'summary': '常用组件',
        'tags': ['olivadice', 'dice', 'olivadice', '', 123,
                 't3', 't4', 't5', 't6', 't7', 't8', 't9-overflow'],
        'plugins': [
            {'namespace': 'OlivaDiceCore', 'note': '   '},
            {'namespace': 'OlivaDiceCore', 'note': 'dup'},
            {'namespace': '../BadNs', 'note': 'escape'},
            {'namespace': 'OlivaDiceJoy', 'note': '  趣味扩展  ', 'optional': True},
            {'namespace': 'BadOpt', 'note': 123, 'optional': 'true'},
        ],
        'detail_url': 'javascript:alert(1)',
    })
    assert summary['bundle_id'] == 'olivadice-standard'
    assert summary['name'] == 'OlivaDice 常规组件'
    assert summary['tags'] == ['olivadice', 'dice', 't3', 't4', 't5', 't6', 't7', 't8']
    assert len(summary['tags']) == pluginMarketAPI.MAX_BUNDLE_TAGS
    assert summary['detail_url'] == ''
    assert summary['plugins'] == [
        {'namespace': 'OlivaDiceCore', 'note': '', 'optional': False},
        {'namespace': 'OlivaDiceJoy', 'note': '趣味扩展', 'optional': True},
        {'namespace': 'BadOpt', 'note': '', 'optional': False},
    ]

    # plugins 数量上限保护，避免异常超大列表拖垮前端
    many_plugins = [{'namespace': f'PackPlugin{i}', 'note': ''} for i in range(pluginMarketAPI.MAX_BUNDLE_PLUGINS + 15)]
    capped_summary = pluginMarketAPI.normalize_bundle_summary({
        'bundle_id': 'large-pack',
        'plugins': many_plugins,
    })
    assert len(capped_summary['plugins']) == pluginMarketAPI.MAX_BUNDLE_PLUGINS

    safe_detail_url = 'https://plugin.olivos.run/api/v1/feed/bundles/olivadice-standard.json'
    extra_links = {f'extra_{i}': f'https://plugin.olivos.run/ext/{i}' for i in range(15)}
    extra_maintainers = [{'name': f'Maint{i}', 'github': f'user{i}'} for i in range(25)]
    detail = pluginMarketAPI.normalize_bundle_detail({
        'schema_version': 1,
        'bundle_id': 'olivadice-standard',
        'name': 'OlivaDice 常规组件',
        'summary': '常用组件',
        'description': '详细说明内容',
        'detail_url': 'https://evil.example/tampered.json',
        'tags': ['olivadice'],
        'maintainers': [
            {'name': '   ', 'github': 'foo/bar', 'url': 'javascript:void(0)'},
            {'name': '  Team  ', 'github': '  OlivOS-Team  ', 'url': 'javascript:void(0)'},
            {'name': 'BadGh', 'github': '-invalid-', 'url': 'https://plugin.olivos.run/'},
            '  MaintainerTwo  ',
            '   ',
            *extra_maintainers,
        ],
        'links': {
            'homepage': 'https://plugin.olivos.run/',
            'repository': 'http://insecure.example/repo',
            'docs': 'javascript:alert(1)',
            **extra_links,
        },
        'plugins': [{'namespace': 'OlivaDiceCore', 'note': '  核心  ', 'optional': False}],
        'generated_at': '2026-12-18T00:00:00Z',
    }, dict(summary, detail_url=safe_detail_url, source_id=OFFICIAL_ID, source_name='官方源'))
    assert detail['source_id'] == OFFICIAL_ID
    assert detail['description'] == '详细说明内容'
    # 详情响应体不得覆盖已白名单校验的 detail_url
    assert detail['detail_url'] == safe_detail_url
    assert detail['plugins'] == [{'namespace': 'OlivaDiceCore', 'note': '核心', 'optional': False}]
    assert detail['maintainers'][0] == {'name': 'Team', 'github': 'OlivOS-Team', 'url': ''}
    assert detail['maintainers'][1] == {'name': 'BadGh', 'github': '', 'url': 'https://plugin.olivos.run/'}
    assert detail['maintainers'][2] == {'name': 'MaintainerTwo', 'github': '', 'url': ''}
    assert len(detail['maintainers']) == pluginMarketAPI.MAX_BUNDLE_MAINTAINERS
    assert detail['links']['homepage'] == 'https://plugin.olivos.run/'
    assert detail['links']['repository'] == ''
    assert detail['links']['docs'] == ''
    extra_keys = [k for k in detail['links'] if k.startswith('extra_')]
    assert len(extra_keys) == pluginMarketAPI.MAX_BUNDLE_EXTRA_LINKS

    for bad_detail in (
        None,
        {'bundle_id': 'olivadice-standard'},
        {'schema_version': True, 'bundle_id': 'olivadice-standard'},
        {'schema_version': '1', 'bundle_id': 'olivadice-standard'},
        {'schema_version': 2, 'bundle_id': 'olivadice-standard'},
        {'schema_version': 1, 'bundle_id': 'other-bundle'},
        {'schema_version': 1, 'bundle_id': 'olivadice-standard', 'plugins': 'not-a-list'},
    ):
        with pytest.raises(pluginMarketAPI.MarketUpstreamError):
            pluginMarketAPI.normalize_bundle_detail(bad_detail, summary)

    idx_no_bundles = pluginMarketAPI.normalize_market_index({'schema_version': 1, 'plugins': []})
    assert idx_no_bundles['bundles'] == []

    idx_dedup = pluginMarketAPI.normalize_market_index({
        'schema_version': 1,
        'plugins': [],
        'bundles': [
            bundle_raw('demo-pack', name='First'),
            bundle_raw('demo-pack', name='Second'),
            {'bundle_id': 'INVALID'},
            'not-dict',
        ],
    })
    assert [b['name'] for b in idx_dedup['bundles']] == ['First']


def test_catalog_bundles_merge_by_priority_and_empty_sources(host, manager, monkeypatch):
    source_a = make_source('source-a', 'Source A', 'https://a.example/feed.json', 20)
    source_b = make_source('source-b', 'Source B', 'https://b.example/feed.json', 5)
    write_config(host, [source_a, source_b])

    b_a = bundle_raw(
        'shared-pack', name='Pack From A', summary='from a',
        plugins=[{'namespace': 'PluginA', 'note': 'A', 'optional': False}],
        detail_url='https://a.example/bundles/shared-pack.json',
    )
    b_b = bundle_raw(
        'shared-pack', name='Pack From B', summary='from b',
        plugins=[{'namespace': 'PluginB', 'note': 'B', 'optional': False}],
        detail_url='https://b.example/bundles/shared-pack.json',
    )
    b_only_a = bundle_raw(
        'extra-pack', name='Extra A',
        detail_url='https://a.example/bundles/extra-pack.json',
    )
    install_fake_network(monkeypatch, {
        'https://a.example/': FakeResponse(200, index_raw([], source_id='source-a', name='Source A',
                                                          bundles=[b_a, b_only_a])),
        'https://b.example/': FakeResponse(200, index_raw([], source_id='source-b', name='Source B',
                                                          bundles=[b_b])),
    })

    catalog = manager.get_catalog()
    assert [b['bundle_id'] for b in catalog['bundles']] == ['shared-pack', 'extra-pack']
    counts_by_src = {s['id']: s['bundle_count'] for s in catalog['sources']}
    assert counts_by_src == {'source-b': 1, 'source-a': 2}
    shared = catalog['bundles'][0]
    assert shared['source_id'] == 'source-b'
    assert shared['name'] == 'Pack From B'
    assert [v['source_id'] for v in shared['available_sources']] == ['source-b', 'source-a']
    assert shared['available_sources'][1]['detail_url'] == 'https://a.example/bundles/shared-pack.json'
    assert shared['available_sources'][1]['plugins'][0]['namespace'] == 'PluginA'

    # 空启用源时 bundles 返回 []
    write_config(host, [])
    empty_catalog = manager.get_catalog()
    assert empty_catalog['bundles'] == []
    assert empty_catalog['plugins'] == []


def test_bundle_detail_route_caching_refresh_and_validation(client, manager, monkeypatch):
    detail_url = 'https://plugin.olivos.run/api/v1/feed/bundles/olivadice-standard.json'
    bundle = bundle_raw('olivadice-standard', detail_url=detail_url)
    calls = {'detail': 0}

    def detail_handler(session, method, url, headers):
        calls['detail'] += 1
        return FakeResponse(200, {
            'schema_version': 1,
            'bundle_id': 'olivadice-standard',
            'name': 'OlivaDice 常规组件',
            'summary': '常用组件',
            'description': f'desc-{calls["detail"]}',
            'tags': ['olivadice'],
            'maintainers': [{'name': 'OlivOS-Team', 'github': 'OlivOS-Team'}],
            'links': {'homepage': 'https://plugin.olivos.run/'},
            'plugins': [{'namespace': NAMESPACE, 'note': '核心', 'optional': False}],
            'generated_at': '2026-12-18T00:00:00Z',
        })

    install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, index_raw([entry_raw()], bundles=[bundle])),
        detail_url: detail_handler,
    })

    first = client.get('/api/plugins/market/bundle', query_string={'bundle_id': 'olivadice-standard'})
    assert first.status_code == 200
    assert first.json['source_id'] == OFFICIAL_ID
    assert first.json['description'] == 'desc-1'
    assert calls['detail'] == 1

    # 缓存命中不发二次请求
    second = client.get('/api/plugins/market/bundle', query_string={'bundle_id': 'olivadice-standard'})
    assert second.status_code == 200
    assert second.json['description'] == 'desc-1'
    assert calls['detail'] == 1

    # refresh=1 强制重拉
    refreshed = client.get('/api/plugins/market/bundle', query_string={
        'bundle_id': 'olivadice-standard', 'refresh': '1',
    })
    assert refreshed.status_code == 200
    assert refreshed.json['description'] == 'desc-2'
    assert calls['detail'] == 2

    assert client.get('/api/plugins/market/bundle', query_string={'bundle_id': 'Bad_ID'}).status_code == 400
    assert client.get('/api/plugins/market/bundle', query_string={
        'bundle_id': 'olivadice-standard', 'source_id': 'bad source!',
    }).status_code == 400
    assert client.get('/api/plugins/market/bundle', query_string={'bundle_id': 'missing-pack'}).status_code == 404


def test_bundle_detail_rejects_cross_origin_redirect_and_missing_url(client, host, manager, monkeypatch):
    evil_url = 'https://evil.example/bundles/evil-pack.json'
    redir_url = 'https://plugin.olivos.run/api/v1/feed/bundles/redir-pack.json'
    bundles = [
        bundle_raw('evil-pack', detail_url=evil_url),
        bundle_raw('redir-pack', detail_url=redir_url),
        bundle_raw('no-url-pack', detail_url=''),
    ]
    sessions = install_fake_network(monkeypatch, {
        OFFICIAL_URL: FakeResponse(200, index_raw([], bundles=bundles)),
        evil_url: FakeResponse(200, {'schema_version': 1, 'bundle_id': 'evil-pack'}),
        redir_url: FakeResponse(302, b'', headers={'Location': evil_url}),
    })
    manager.get_catalog()
    with pytest.raises(pluginMarketAPI.MarketSecurityError):
        manager.get_bundle_detail('evil-pack')
    assert not any(call['url'] == evil_url for s in sessions for call in s.calls)

    # 路由层对跨源详情和跨源重定向应返回 403，缺失 detail_url 返回 400
    evil_resp = client.get('/api/plugins/market/bundle', query_string={'bundle_id': 'evil-pack'})
    assert evil_resp.status_code == 403 and evil_resp.json['code'] == 'market_security_error'
    redir_resp = client.get('/api/plugins/market/bundle', query_string={'bundle_id': 'redir-pack'})
    assert redir_resp.status_code == 403 and redir_resp.json['code'] == 'market_security_error'
    no_url_resp = client.get('/api/plugins/market/bundle', query_string={'bundle_id': 'no-url-pack'})
    assert no_url_resp.status_code == 400 and no_url_resp.json['code'] == 'market_error'

    with pytest.raises(pluginMarketAPI.MarketSecurityError):
        manager.get_bundle_detail('redir-pack')
    with pytest.raises(pluginMarketAPI.MarketError):
        manager.get_bundle_detail('no-url-pack')


def test_bundle_detail_oversize_upstream_errors_offline_source_and_expired_refresh(client, host, manager, monkeypatch):
    oversize_url = 'https://plugin.olivos.run/api/v1/feed/bundles/oversize-pack.json'
    err500_url = 'https://plugin.olivos.run/api/v1/feed/bundles/err500-pack.json'
    timeout_url = 'https://plugin.olivos.run/api/v1/feed/bundles/timeout-pack.json'
    tamper_url = 'https://plugin.olivos.run/api/v1/feed/bundles/tamper-pack.json'
    new_url = 'https://plugin.olivos.run/api/v1/feed/bundles/newly-published.json'

    bundles = [
        bundle_raw('oversize-pack', detail_url=oversize_url),
        bundle_raw('err500-pack', detail_url=err500_url),
        bundle_raw('timeout-pack', detail_url=timeout_url),
        bundle_raw('tamper-pack', detail_url=tamper_url),
    ]
    feed_state = {'bundles': list(bundles)}

    def official_feed(session, method, url, headers):
        return FakeResponse(200, index_raw([], bundles=feed_state['bundles']))

    def timeout_handler(session, method, url, headers):
        raise requests.Timeout('read timed out')

    oversize_chunks = [b'x' * (1024 * 1024)] * 5
    offline_source = make_source('offline-src', 'Offline Source', 'https://offline.example/feed.json', 30)
    write_config(host, [copy.deepcopy(pluginMarketAPI.BUILTIN_OFFICIAL_SOURCE), offline_source])

    install_fake_network(monkeypatch, {
        OFFICIAL_URL: official_feed,
        oversize_url: lambda *_: FakeResponse(200, b'', chunks=oversize_chunks),
        err500_url: FakeResponse(500, b'internal error'),
        timeout_url: timeout_handler,
        tamper_url: FakeResponse(200, {
            'schema_version': 1,
            'bundle_id': 'tamper-pack',
            'detail_url': 'https://evil.example/hijack.json',
            'description': 'safe body',
        }),
        new_url: FakeResponse(200, {
            'schema_version': 1,
            'bundle_id': 'newly-published',
            'description': 'freshly published',
        }),
        'https://offline.example/feed.json': timeout_handler,
    })

    # 超 4 MiB 必须保留 MarketError（400），不得被误吞降级为 502 格式错误
    oversize_resp = client.get('/api/plugins/market/bundle', query_string={'bundle_id': 'oversize-pack'})
    assert oversize_resp.status_code == 400
    assert oversize_resp.json['code'] == 'market_error'

    # 上游 500 与超时均返回 502
    assert client.get('/api/plugins/market/bundle', query_string={'bundle_id': 'err500-pack'}).status_code == 502
    assert client.get('/api/plugins/market/bundle', query_string={'bundle_id': 'timeout-pack'}).status_code == 502

    # 详情响应体篡改 detail_url 不得生效
    tamper_resp = client.get('/api/plugins/market/bundle', query_string={'bundle_id': 'tamper-pack'})
    assert tamper_resp.status_code == 200
    assert tamper_resp.json['detail_url'] == tamper_url

    # 指定离线源时应返回 502 MarketUpstreamError 而非误报 404
    offline_resp = client.get('/api/plugins/market/bundle', query_string={
        'bundle_id': 'oversize-pack', 'source_id': 'offline-src',
    })
    assert offline_resp.status_code == 502
    assert offline_resp.json['code'] == 'market_upstream_error'

    # 无 source_id 且缓存过 TTL 时应刷新目录并识别新上线组合包
    feed_state['bundles'].append(bundle_raw('newly-published', detail_url=new_url))
    with manager.lock:
        manager.source_caches[OFFICIAL_ID]['expires_at'] = 0.0
    new_resp = client.get('/api/plugins/market/bundle', query_string={'bundle_id': 'newly-published'})
    assert new_resp.status_code == 200
    assert new_resp.json['description'] == 'freshly published'


def test_bundle_detail_source_lock_and_mismatched_body_rejection(host, manager, monkeypatch):
    source_a = make_source('source-a', 'Source A', 'https://a.example/feed.json', 20)
    source_b = make_source('source-b', 'Source B', 'https://b.example/feed.json', 5)
    write_config(host, [source_a, source_b])

    b_a = bundle_raw('shared-pack', detail_url='https://a.example/bundles/shared-pack.json')
    b_b = bundle_raw('shared-pack', detail_url='https://b.example/bundles/shared-pack.json')
    b_only_a = bundle_raw('only-a-pack', detail_url='https://a.example/bundles/only-a-pack.json')
    b_mismatch = bundle_raw('bad-body-pack', detail_url='https://b.example/bundles/bad-body-pack.json')

    install_fake_network(monkeypatch, {
        'https://a.example/feed.json': FakeResponse(200, index_raw([], source_id='source-a', name='Source A',
                                                                   bundles=[b_a, b_only_a])),
        'https://b.example/feed.json': FakeResponse(200, index_raw([], source_id='source-b', name='Source B',
                                                                   bundles=[b_b, b_mismatch])),
        'https://a.example/bundles/shared-pack.json': FakeResponse(200, {
            'schema_version': 1, 'bundle_id': 'shared-pack', 'description': 'from-a',
        }),
        'https://b.example/bundles/shared-pack.json': FakeResponse(200, {
            'schema_version': 1, 'bundle_id': 'shared-pack', 'description': 'from-b',
        }),
        'https://b.example/bundles/bad-body-pack.json': FakeResponse(200, {
            'schema_version': 1, 'bundle_id': 'spoofed-id', 'description': 'wrong',
        }),
    })
    manager.get_catalog()

    assert manager.get_bundle_detail('shared-pack')['description'] == 'from-b'
    assert manager.get_bundle_detail('shared-pack', source_id='source-a')['description'] == 'from-a'
    # source_id 锁定，不跨源回退
    with pytest.raises(pluginMarketAPI.MarketNotFoundError):
        manager.get_bundle_detail('only-a-pack', source_id='source-b')
    # 返回体 bundle_id 与请求不一致时拒绝
    with pytest.raises(pluginMarketAPI.MarketUpstreamError):
        manager.get_bundle_detail('bad-body-pack', source_id='source-b')


def test_bundle_detail_invalidated_when_source_replaced(host, manager, monkeypatch):
    old = make_source('same', 'Old', 'https://old.example/feed.json', 1)
    new = make_source('same', 'New', 'https://new.example/feed.json', 1)
    write_config(host, [old])
    old_b = bundle_raw('demo-pack', detail_url='https://old.example/bundles/demo-pack.json')
    new_b = bundle_raw('demo-pack', detail_url='https://new.example/bundles/demo-pack.json')
    install_fake_network(monkeypatch, {
        old['url']: FakeResponse(200, index_raw([], bundles=[old_b])),
        new['url']: FakeResponse(200, index_raw([], bundles=[new_b])),
        old_b['detail_url']: FakeResponse(200, {
            'schema_version': 1, 'bundle_id': 'demo-pack', 'description': 'old-desc',
        }),
        new_b['detail_url']: FakeResponse(200, {
            'schema_version': 1, 'bundle_id': 'demo-pack', 'description': 'new-desc',
        }),
    })
    assert manager.get_bundle_detail('demo-pack')['description'] == 'old-desc'
    write_config(host, [new])
    assert manager.get_bundle_detail('demo-pack')['description'] == 'new-desc'


# ---------------------------------------------------------------------------
# 组合包前端逻辑与布局回归测试
# ---------------------------------------------------------------------------

def test_frontend_bundles_view_detail_and_source_switch():
    result = run_market_frontend(r"""
const { ctx, getEl, setFetch } = createHarness();
const m = ctx.state.market;
m.config = { download_mode: 'backend' };
const mkVariant = (ns, sourceId, sourceName, svn = 2) => ({
  source_id: sourceId, source_name: sourceName, status: 'active', category: 'trpg',
  trust_tier: 'official', tags: [], name: `${ns} (${sourceName})`,
  detail_url: `https://${sourceId}.example/plugins/${ns}.json`,
  latest: { version: '1.0', svn, tag: `${ns}-${sourceId}-v1`, asset: { sha256: 'a'.repeat(64), size: 10 } },
});
const mkPlugin = (ns, variants) => ({
  namespace: ns,
  ...variants[0],
  available_sources: variants,
});

// 老索引无 bundles 字段时显示空状态，不报错
m.catalog = { plugins: [mkPlugin('P1', [mkVariant('P1', 's1', 'Source 1')])] };
ctx.setMarketView('bundles');
const emptyHidden = getEl('market-bundles-empty').hidden;

// 多源组合包 + 5 成员预览 + 双源 P1 与跨源回退 P2
const bVar1 = {
  source_id: 's1', source_name: 'Source 1', priority: 10, bundle_id: 'dice-pack',
  name: 'Dice Pack S1', summary: 'Summary 1', tags: ['dice'],
  plugins: [
    { namespace: 'P1', note: '核心', optional: false },
    { namespace: 'P2', note: '仅 S1 提供', optional: true },
    { namespace: 'P3', note: '', optional: false },
    { namespace: 'P4', note: '', optional: false },
    { namespace: 'P5', note: '', optional: true },
  ],
  detail_url: 'https://s1.example/bundles/dice-pack.json',
};
const bVar2 = {
  ...bVar1, source_id: 's2', source_name: 'Source 2', priority: 20,
  name: 'Dice Pack S2', detail_url: 'https://s2.example/bundles/dice-pack.json',
};
const noDetailBundle = {
  source_id: 's1', source_name: 'Source 1', priority: 10, bundle_id: 'summary-only',
  name: 'Summary Only', summary: 'No detail url', tags: ['dice'],
  plugins: [{ namespace: 'P1', note: '摘要成员', optional: false }],
  detail_url: '',
  available_sources: [],
};
const catalogPayload = {
  plugins: [
    mkPlugin('P1', [mkVariant('P1', 's1', 'Source 1'), mkVariant('P1', 's2', 'Source 2')]),
    mkPlugin('P2', [mkVariant('P2', 's1', 'Source 1')]),
    mkPlugin('P3', [mkVariant('P3', 's1', 'Source 1')]),
    mkPlugin('P4', [mkVariant('P4', 's1', 'Source 1')]),
  ],
  bundles: [{ ...bVar1, available_sources: [bVar1, bVar2] }, noDetailBundle],
};
m.catalog = catalogPayload;

const fetched = [];
let failS1Once = true;
setFetch(async (url) => {
  fetched.push(url);
  if (url.startsWith('/api/plugins/market/catalog')) {
    return { ok: true, status: 200, json: async () => catalogPayload };
  }
  if (url.startsWith('/api/plugins/market/runtime')) {
    return { ok: true, status: 200, json: async () => ({ ok: true, installed: {}, folders: [{ path: '' }] }) };
  }
  if (url.startsWith('/api/plugins/market/plugin')) {
    return { ok: true, status: 200, json: async () => ({ namespace: 'P1', description: 'detail' }) };
  }
  if (url.includes('source_id=s1') && failS1Once) {
    failS1Once = false;
    return { ok: false, status: 502, json: async () => ({ error: 's1 temp failure' }) };
  }
  const srcId = url.includes('source_id=s1') ? 's1' : 's2';
  return {
    ok: true, status: 200,
    json: async () => ({
      schema_version: 1, bundle_id: 'dice-pack', source_id: srcId,
      source_name: srcId === 's1' ? 'Source 1' : 'Source 2',
      name: srcId === 's1' ? 'Dice Pack S1' : 'Dice Pack S2',
      summary: `Summary ${srcId}`, description: `Long ${srcId} desc`,
      tags: ['dice'], maintainers: [], links: {}, plugins: bVar2.plugins,
    }),
  };
});

ctx.renderMarketBundlesView();
const previewMore = getEl('market-bundles-grid').querySelector('.market-bundle-preview-more')?.textContent;
const srcSelect = getEl('market-bundles-grid').querySelector('.market-bundle-source-select');
const selectEnhanced = Boolean(
  srcSelect && srcSelect.dataset.customSelectReady === '1'
  && getEl('market-bundles-grid').querySelector('.select-shell'),
);

// 切到 s2 查看详情并真实点击渲染出的成员按钮
m.selectedSourceByBundle.set('dice-pack', 's2');
ctx.setMarketView('bundle', { bundleId: 'dice-pack' });
await new Promise(setImmediate);
const detailTitle = getEl('market-bundle-content').querySelector('.market-detail-title-wrap')?.children[0]?.textContent;
const memberRows = getEl('market-bundle-content').querySelectorAll('.market-bundle-member-row');
const fallbackSourceBadges = getEl('market-bundle-content').querySelectorAll('.market-bundle-member-source')
  .map((el) => el.textContent);

// 真实点击 P1 成员链接，验证进入 s2 同源详情
const p1Link = memberRows[0].querySelector('.market-bundle-member-link');
p1Link.click();
await new Promise(setImmediate);
const afterMemberClick = {
  view: m.view,
  namespace: m.detailNamespace,
  sourceId: m.detailSourceId,
  originView: m.lastDetailOrigin?.view,
  originSourceId: m.lastDetailOrigin?.sourceId,
};

// 从成员详情再跳依赖详情，应保留 lastDetailOrigin；点击返回按钮应回到 s2 bundle 且命中缓存不重发请求
ctx.setMarketView('detail', { namespace: 'P2', sourceId: 's1' });
await new Promise(setImmediate);
const originPreservedAfterDep = m.lastDetailOrigin?.view === 'bundle' && m.lastDetailOrigin?.sourceId === 's2';
const fetchCountBeforeBack = fetched.filter((u) => u.startsWith('/api/plugins/market/bundle')).length;
getEl('market-detail-back').click();
await new Promise(setImmediate);
const afterBackToBundle = {
  view: m.view,
  bundleId: m.bundleId,
  sourceId: m.bundleSourceId,
  bundleFetchCountUnchanged:
    fetched.filter((u) => u.startsWith('/api/plugins/market/bundle')).length === fetchCountBeforeBack,
};

// 切到 s1 触发加载失败，再真实点击重试按钮发 refresh=1
await ctx.loadMarketBundleDetail('dice-pack', 's1');
const errorShown = m.bundleError;
const retryBtn = getEl('market-bundle-content').querySelectorAll('.market-detail-section')
  .flatMap((sec) => sec.children)
  .flatMap((el) => el.children || [])
  .find((el) => el.tagName === 'BUTTON');
retryBtn.click();
await new Promise(setImmediate);
const retryFetchedRefresh = fetched.some(
  (u) => u.includes('bundle_id=dice-pack') && u.includes('source_id=s1') && u.includes('refresh=1'),
);
const errorClearedAfterRetry = m.bundleError === '';

// catalog refresh=true 联动当前 bundle 详情重拉
const fetchedBeforeCatalogRefresh = fetched.length;
await ctx.loadMarketCatalog({ refresh: true });
await new Promise(setImmediate);
const catalogTriggeredBundleRefresh = fetched.slice(fetchedBeforeCatalogRefresh).some(
  (u) => u.startsWith('/api/plugins/market/bundle') && u.includes('refresh=1'),
);

// 缺 detail_url 的组合包直接用 summary 渲染，不请求详情、无红框
const fetchedBeforeNoDetail = fetched.length;
ctx.setMarketView('bundle', { bundleId: 'summary-only', sourceId: 's1' });
await new Promise(setImmediate);
const noDetailResult = {
  didNotFetch: fetched.length === fetchedBeforeNoDetail,
  errorEmpty: m.bundleError === '',
  loadingFalse: m.bundleLoading === false,
  memberCount: getEl('market-bundle-content').querySelectorAll('.market-bundle-member-row').length,
};

// detail 显式 plugins: [] 不得回退 summary 成员
const explicitEmptyEval = ctx.evaluateMarketBundle(bVar1, { plugins: [] }).members.length;

// home -> bundle 返回按钮文案与返回目标
ctx.setMarketView('home');
ctx.setMarketView('bundle', { bundleId: 'summary-only', sourceId: 's1' });
const backFromHomeLabel = getEl('market-bundle-back').textContent;
getEl('market-bundle-back').click();
const backFromHomeView = m.view;

console.log(JSON.stringify({
  emptyHidden, previewMore, selectEnhanced, detailTitle, memberCount: memberRows.length,
  fallbackSourceBadges, afterMemberClick, originPreservedAfterDep, afterBackToBundle,
  errorShown, retryFetchedRefresh, errorClearedAfterRetry, catalogTriggeredBundleRefresh,
  noDetailResult, explicitEmptyEval, backFromHomeLabel, backFromHomeView,
}));
""")
    assert result['emptyHidden'] is False
    assert result['previewMore'] == '+1'
    assert result['selectEnhanced'] is True
    assert result['detailTitle'] == 'Dice Pack S2'
    assert result['memberCount'] == 5
    assert result['fallbackSourceBadges'] == ['Source 1', 'Source 1', 'Source 1']
    assert result['afterMemberClick'] == {
        'view': 'detail',
        'namespace': 'P1',
        'sourceId': 's2',
        'originView': 'bundle',
        'originSourceId': 's2',
    }
    assert result['originPreservedAfterDep'] is True
    assert result['afterBackToBundle'] == {
        'view': 'bundle',
        'bundleId': 'dice-pack',
        'sourceId': 's2',
        'bundleFetchCountUnchanged': True,
    }
    assert 's1 temp failure' in result['errorShown']
    assert result['retryFetchedRefresh'] is True
    assert result['errorClearedAfterRetry'] is True
    assert result['catalogTriggeredBundleRefresh'] is True
    assert result['noDetailResult'] == {
        'didNotFetch': True,
        'errorEmpty': True,
        'loadingFalse': True,
        'memberCount': 1,
    }
    assert result['explicitEmptyEval'] == 0
    assert '首页' in result['backFromHomeLabel']
    assert result['backFromHomeView'] == 'home'


def test_frontend_bundle_one_click_download_semantics():
    result = run_market_frontend(r"""
const { ctx, getEl, setFetch } = createHarness();
const m = ctx.state.market;
const mkPlugin = (ns, { svn = 5, status = 'active', deps = [], tag = null, sha256 = null } = {}) => ({
  namespace: ns, name: ns, source_id: 's1', source_name: 'S1',
  status, category: 'utility', trust_tier: 'official', tags: [],
  latest: {
    version: `${svn}.0`, svn,
    tag: tag !== null ? tag : `${ns}-v${svn}`,
    asset: {
      sha256: sha256 !== null ? sha256 : ns.padEnd(64, '0').slice(0, 64),
      size: 100,
    },
    dependencies: { plugins: deps, optional_plugins: [], conflicts: [], python: [] },
  },
});

const stagedSha = 'AlreadyStaged'.padEnd(64, '0').slice(0, 64);
m.config = { download_mode: 'frontend' };
m.catalog = {
  plugins: [
    mkPlugin('SharedCore', { svn: 3 }),
    mkPlugin('MissingMain', {
      svn: 2,
      deps: [
        { namespace: 'SharedCore', min_svn: 2 },
        { namespace: 'NoAssetDep', min_svn: 1 },
      ],
    }),
    mkPlugin('NoAssetDep', { svn: 1, tag: '', sha256: '' }),
    mkPlugin('UpdatableOpt', { svn: 4, deps: [{ namespace: 'SharedCore', min_svn: 2 }] }),
    mkPlugin('AlreadyStaged', { svn: 2, sha256: stagedSha }),
    mkPlugin('NoReleaseMember', { svn: 2, tag: '', sha256: '' }),
    mkPlugin('UpToDate', { svn: 5 }),
    mkPlugin('BlockedOne', { svn: 2, status: 'blocked' }),
    mkPlugin('SourceOccupied', { svn: 2 }),
  ],
  bundles: [],
};
ctx.state.opk.inventory = {
  folders: [{ path: '' }],
  source_plugins: [{ namespace: 'SourceOccupied', name: 'SourceOccupied', svn: 1, path: 'SourceOccupied' }],
  opks: [
    {
      namespace: 'UpdatableOpt', name: 'UpdatableOpt', version: '1.0', svn: 1,
      path: 'UpdatableOpt.opk', parent_dir: '',
    },
    {
      namespace: 'UpToDate', name: 'UpToDate', version: '5.0', svn: 5,
      path: 'UpToDate.opk', parent_dir: '',
    },
  ],
  staged: [],
};
ctx.state.opk.uploads.set('up-staged', {
  target: '',
  summary: { upload_id: 'up-staged', namespace: 'AlreadyStaged', name: 'AlreadyStaged', sha256: stagedSha },
});

const notifications = [];
ctx.notify = (msg, opts) => { notifications.push({ msg, kind: opts?.kind || 'info' }); };

let openOpkBatchCalls = 0;
ctx.openOpkBatch = async () => { openOpkBatchCalls += 1; };

// 保留真实 executeMarketInstallSpecs 和 runBackendMarketDownload，只在下载边界打桩
const frontendDownloaded = [];
let downloadingDuringRun = false;
let failNamespaces = new Set();
let pauseNextDownload = null;
ctx.runFrontendMarketDownload = async (spec) => {
  if (m.downloadingBundles.has('mixed-pack')) downloadingDuringRun = true;
  if (pauseNextDownload) {
    const wait = pauseNextDownload;
    pauseNextDownload = null;
    await wait;
  }
  frontendDownloaded.push(spec.namespace);
  if (failNamespaces.has(spec.namespace)) return null;
  return { namespace: spec.namespace, name: spec.name, sha256: spec.sha256 };
};

const mixedBundle = {
  bundle_id: 'mixed-pack', source_id: 's1', name: 'Mixed Pack',
  plugins: [
    { namespace: 'MissingMain', note: '', optional: false },
    { namespace: 'UpdatableOpt', note: '可选也应下载', optional: true },
    { namespace: 'AlreadyStaged', note: '已暂存不重复下载', optional: false },
    { namespace: 'NoReleaseMember', note: '无发布包应跳过', optional: false },
    { namespace: 'UpToDate', note: '', optional: false },
    { namespace: 'BlockedOne', note: '', optional: false },
    { namespace: 'SourceOccupied', note: '', optional: false },
    { namespace: 'NotInCatalog', note: '', optional: true },
  ],
};
const mixedRes = await ctx.installMarketBundle(mixedBundle);

// 前端部分失败与全部失败分支
frontendDownloaded.length = 0;
failNamespaces = new Set(['UpdatableOpt']);
await ctx.installMarketBundle({
  bundle_id: 'partial-fail', source_id: 's1', name: 'Partial Fail',
  plugins: [
    { namespace: 'SharedCore', optional: false },
    { namespace: 'UpdatableOpt', optional: false },
  ],
});
const partialFailNotice = notifications[notifications.length - 1];

failNamespaces = new Set(['SharedCore']);
await ctx.installMarketBundle({
  bundle_id: 'all-fail', source_id: 's1', name: 'All Fail',
  plugins: [{ namespace: 'SharedCore', optional: false }],
});
const allFailNotice = notifications[notifications.length - 1];
failNamespaces = new Set();

// 无可下载（空 / 全最新 / 全不可用 / 最新+不可用）均不触发下载
const dlBeforeNoop = frontendDownloaded.length;
await ctx.installMarketBundle({ bundle_id: 'empty-pack', source_id: 's1', name: 'Empty', plugins: [] });
await ctx.installMarketBundle({
  bundle_id: 'latest-only', source_id: 's1', name: 'Latest Only',
  plugins: [{ namespace: 'UpToDate', optional: false }],
});
await ctx.installMarketBundle({
  bundle_id: 'unavail-only', source_id: 's1', name: 'Unavailable Only',
  plugins: [{ namespace: 'NotInCatalog', optional: false }, { namespace: 'NoReleaseMember', optional: false }],
});
await ctx.installMarketBundle({
  bundle_id: 'latest-and-unavail', source_id: 's1', name: 'Latest Plus Unavail',
  plugins: [{ namespace: 'UpToDate', optional: false }, { namespace: 'BlockedOne', optional: false }],
});
const noopTriggered = frontendDownloaded.length !== dlBeforeNoop;

// 并发防重入 + 会话重置守卫（market !== state.market）
let releasePaused;
pauseNextDownload = new Promise((resolve) => { releasePaused = resolve; });
const firstRun = ctx.installMarketBundle({
  bundle_id: 'reentrant-pack', source_id: 's1', name: 'Reentrant',
  plugins: [{ namespace: 'SharedCore', optional: false }],
});
const secondRun = await ctx.installMarketBundle({
  bundle_id: 'reentrant-pack', source_id: 's1', name: 'Reentrant',
  plugins: [{ namespace: 'SharedCore', optional: false }],
});
const oldMarket = ctx.state.market;
const noticesBeforeAbort = notifications.length;
ctx.state.market = { ...oldMarket, downloadingBundles: new Set(), tasks: new Map() };
releasePaused();
const firstRunRes = await firstRun;
const abortedSilently = notifications.length === noticesBeforeAbort
  && !oldMarket.downloadingBundles.has('reentrant-pack');
ctx.state.market = oldMarket;

// 英文模式下不应混入全角中文标点
ctx.CustomEvent = class extends ctx.Event {
  constructor(type, opts) { super(type); this.detail = opts?.detail; }
};
ctx.dispatchEvent = () => {};
ctx.window.OlivOSI18N.setLanguage('en-US');
await ctx.installMarketBundle({
  bundle_id: 'en-punct', source_id: 's1', name: 'En Pack',
  plugins: [
    { namespace: 'SharedCore', optional: false },
    { namespace: 'NotInCatalog', optional: false },
    { namespace: 'UpToDate', optional: false },
  ],
});
const enNoticeMsg = notifications[notifications.length - 1].msg;
ctx.window.OlivOSI18N.setLanguage('zh-CN');

console.log(JSON.stringify({
  mixedSpecs: mixedRes.specs.map((s) => s.namespace),
  mixedUnresolvable: mixedRes.unresolvableDeps,
  frontendDownloadedInitial: mixedRes.result.pending.map((s) => s.namespace),
  existingDeduped: mixedRes.result.existing.map((e) => e.namespace),
  downloadingDuringRun,
  downloadingAfter: m.downloadingBundles.size,
  mixedNotice: notifications[0],
  partialFailNotice,
  allFailNotice,
  noopTriggered,
  secondRunAlreadyDownloading: secondRun.alreadyDownloading === true,
  firstRunAborted: firstRunRes.aborted === true,
  abortedSilently,
  enNoticeMsg,
  openOpkBatchCalls,
}));
""")
    assert result['mixedSpecs'] == ['SharedCore', 'MissingMain', 'UpdatableOpt', 'AlreadyStaged']
    # AlreadyStaged 已暂存，不进入 pending 重新下载；NoReleaseMember 不可下载不进 specs
    assert result['frontendDownloadedInitial'] == ['SharedCore', 'MissingMain', 'UpdatableOpt']
    assert result['existingDeduped'] == ['AlreadyStaged']
    assert any('NoAssetDep' in item for item in result['mixedUnresolvable'])
    assert result['downloadingDuringRun'] is True
    assert result['downloadingAfter'] == 0
    assert 'SharedCore' in result['mixedNotice']['msg']
    assert 'NoReleaseMember' in result['mixedNotice']['msg']
    assert 'NoAssetDep' in result['mixedNotice']['msg']
    assert result['partialFailNotice']['kind'] == 'warning'
    assert 'SharedCore' in result['partialFailNotice']['msg'] and 'UpdatableOpt' in result['partialFailNotice']['msg']
    assert result['allFailNotice']['kind'] == 'error'
    assert result['noopTriggered'] is False
    assert result['secondRunAlreadyDownloading'] is True
    assert result['firstRunAborted'] is True
    assert result['abortedSilently'] is True
    assert all(ch not in result['enNoticeMsg'] for ch in ('、', '；', '（', '）'))
    assert result['openOpkBatchCalls'] == 0


def test_frontend_bundle_backend_batching_partial_failure_and_staged_dedup():
    result = run_market_frontend(r"""
const { ctx, getEl, setFetch } = createHarness();
ctx.state.token = 'tok';
ctx.state.page = 'plugins';
const m = ctx.state.market;
m.config = { download_mode: 'backend' };

const plugins = [];
const members = [];
for (let i = 1; i <= 35; i += 1) {
  const ns = `BatchMod${i}`;
  const sha = String(i).padStart(64, '0');
  plugins.push({
    namespace: ns, name: ns, source_id: 's1', source_name: 'S1',
    status: 'active', category: 'utility', trust_tier: 'official', tags: [],
    latest: {
      version: '1.0', svn: 1, tag: `${ns}-v1`,
      asset: { sha256: sha, size: 128 },
      dependencies: { plugins: [], optional_plugins: [], conflicts: [], python: [] },
    },
  });
  members.push({ namespace: ns, note: '', optional: false });
}
m.catalog = { plugins, bundles: [] };
ctx.state.opk.inventory = { folders: [{ path: '' }], source_plugins: [], opks: [], staged: [] };

const notifications = [];
ctx.notify = (msg, opts) => { notifications.push({ msg, kind: opts?.kind || 'info' }); };
let openOpkBatchCalls = 0;
ctx.openOpkBatch = async () => { openOpkBatchCalls += 1; };

// 1) 35 项分 2 批 POST（32 + 3）全部成功
const postSizesSuccess = [];
setFetch(async (url, opts) => {
  if (url === '/api/plugins/market/install' && opts?.method === 'POST') {
    const body = JSON.parse(opts.body);
    const items = body.items || [body];
    postSizesSuccess.push(items.length);
    return {
      ok: true, status: 202,
      json: async () => ({
        ok: true,
        tasks: items.map((it, idx) => ({
          task_id: `ok-${postSizesSuccess.length}-${idx}`,
          namespace: it.namespace, name: it.namespace, tag: it.tag, status: 'queued', percent: 0,
        })),
      }),
    };
  }
  return { ok: true, status: 200, json: async () => ({}) };
});

await ctx.installMarketBundle({ bundle_id: 'big-35', source_id: 's1', name: 'Big 35', plugins: members });
const tasksAfterSuccess = m.tasks.size;
const successNotice = notifications[notifications.length - 1];

// 2) 35 项第 1 批（32 项）成功、第 2 批（3 项）HTTP 400 失败：已入队面板必须刷新，且汇总部分成功/失败
m.tasks.clear();
const postSizesPartial = [];
let callIdx = 0;
setFetch(async (url, opts) => {
  if (url === '/api/plugins/market/install' && opts?.method === 'POST') {
    callIdx += 1;
    const body = JSON.parse(opts.body);
    const items = body.items || [body];
    postSizesPartial.push(items.length);
    if (callIdx === 2) {
      return { ok: false, status: 400, json: async () => ({ error: 'active task limit reached' }) };
    }
    return {
      ok: true, status: 202,
      json: async () => ({
        ok: true,
        tasks: items.map((it, idx) => ({
          task_id: `p1-${idx}`,
          namespace: it.namespace, name: it.namespace, tag: it.tag, status: 'queued', percent: 0,
        })),
      }),
    };
  }
  return { ok: true, status: 200, json: async () => ({}) };
});

await ctx.installMarketBundle({ bundle_id: 'big-35-fail2', source_id: 's1', name: 'Big 35 Fail2', plugins: members });
const tasksAfterPartialFail = m.tasks.size;
const tasksPanelVisibleAfterPartialFail = getEl('market-tasks-panel').hidden === false;
const partialFailNotice = notifications[notifications.length - 1];

// 3) backend 模式下成员全部已在待执行变更中（pending=[] && existing>0）：不 POST 且不误报“已提交下载”
m.tasks.clear();
let postsWhenStaged = 0;
setFetch(async (url, opts) => {
  if (url === '/api/plugins/market/install') postsWhenStaged += 1;
  return { ok: true, status: 200, json: async () => ({}) };
});
ctx.state.opk.uploads.set('staged-1', {
  target: '',
  summary: { upload_id: 'staged-1', namespace: 'BatchMod1', name: 'BatchMod1', sha256: '1'.padStart(64, '0') },
});
await ctx.installMarketBundle({
  bundle_id: 'staged-only', source_id: 's1', name: 'Staged Only',
  plugins: [{ namespace: 'BatchMod1', optional: false }],
});
const stagedOnlyNotice = notifications[notifications.length - 1];

console.log(JSON.stringify({
  postSizesSuccess,
  tasksAfterSuccess,
  successNotice,
  postSizesPartial,
  tasksAfterPartialFail,
  tasksPanelVisibleAfterPartialFail,
  partialFailNotice,
  postsWhenStaged,
  stagedOnlyNotice,
  openOpkBatchCalls,
}));
""")
    assert result['postSizesSuccess'] == [32, 3]
    assert result['tasksAfterSuccess'] == 35
    assert result['successNotice']['kind'] == 'success'
    assert result['postSizesPartial'] == [32, 3]
    assert result['tasksAfterPartialFail'] == 32
    assert result['tasksPanelVisibleAfterPartialFail'] is True
    assert result['partialFailNotice']['kind'] == 'warning'
    assert 'BatchMod1' in result['partialFailNotice']['msg']
    assert 'BatchMod33' in result['partialFailNotice']['msg']
    assert result['postsWhenStaged'] == 0
    assert result['stagedOnlyNotice']['kind'] == 'success'
    assert '已提交下载' not in result['stagedOnlyNotice']['msg']
    assert '待执行变更' in result['stagedOnlyNotice']['msg']
    assert result['openOpkBatchCalls'] == 0


def test_frontend_bundles_and_batch_layout_wiring():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    html = (root / 'OlivOS/webUI/static/index.html').read_text(encoding='utf-8')
    app = (root / 'OlivOS/webUI/static/app.js').read_text(encoding='utf-8')
    css = (root / 'OlivOS/webUI/static/style.css').read_text(encoding='utf-8')
    i18n = (root / 'OlivOS/webUI/static/i18n.js').read_text(encoding='utf-8')

    assert 'data-market-view="bundles"' in html
    assert 'id="market-view-bundles"' in html
    assert 'id="market-view-bundle"' in html
    assert 'selectedSourceByBundle' in app
    assert 'async function installMarketBundle(' in app
    assert 'function evaluateMarketBundle(' in app
    assert 'function renderMarketBundlesView(' in app
    assert 'function renderMarketBundleDetailView(' in app
    assert '.market-bundle-preview' in css
    assert '.market-bundle-member-row' in css
    assert '.opk-batch-card' in css
    for key in (
        'market_bundles', 'market_bundle_download_one_click', 'market_bundle_download_full',
        'market_bundles_empty', 'market_bundle_all_up_to_date', 'market_bundle_status_staged',
        'opk_source_market', 'opk_status_ready', 'opk_batch_summary_counts',
    ):
        assert i18n.count(f"'{key}'") == 2, key


# ---------------------------------------------------------------------------
# 市场源跟随前后端模式（前端 Node VM 测试）
# ---------------------------------------------------------------------------

def test_frontend_catalog_fetches_sources_with_fallback_mirrors_and_ingest():
    result = run_market_frontend(r"""
const { ctx, setFetch } = createHarness();
Object.assign(ctx, { AbortController, TextDecoder, TextEncoder });
const m = ctx.state.market;
m.config = {
  download_mode: 'frontend',
  frontend_network: { timeout_seconds: 45 },
  mirror: { strategy: 'auto', selected_id: '', custom_mirrors: [] },
};
const rawIndex = 'https://raw.githubusercontent.com/OlivOS-Team/OlivOSPluginHub/market-index/api/v1/feed/index.html';
const mirrorsDoc = {
  schema_version: 1,
  probe: {},
  tested_at: '',
  mirrors: [
    { id: 'gh-proxy-com', name: 'GH Proxy', type: 'prefix', base_url: 'https://gh-proxy.com/',
      applies_to: ['raw.githubusercontent.com'], cors_hint: 'supported', priority: 10, enabled: true },
    { id: 'ghfast-top', name: 'GHFast', type: 'prefix', base_url: 'https://ghfast.top/',
      applies_to: ['raw.githubusercontent.com'], cors_hint: 'supported', priority: 20, enabled: true },
  ],
};
const cache = {
  ok: true, fresh: false, catalog: null, needs_fetch: ['s1'],
  sources: [{
    id: 's1', name: '官方源', url: 'https://plugin.olivos.run/api/v1/feed/index.html',
    fallback_urls: [rawIndex], priority: 10, builtin: true, allow_proxy_rewrite: true,
  }],
  mirrors: mirrorsDoc,
};
const calls = [];
let ingestBody = null;
const catalog = {
  ok: true, plugins: [{ namespace: 'Demo', source_id: 's1' }],
  sources: [], errors: [], mirrors: mirrorsDoc,
};
setFetch(async (url, opts = {}) => {
  calls.push({ url, opts });
  if (url === '/api/plugins/market/catalog/cache') {
    return { ok: true, status: 200, json: async () => cache };
  }
  if (url === '/api/plugins/market/runtime') {
    return { ok: true, status: 200, json: async () => ({ ok: true, installed: {}, folders: [] }) };
  }
  if (url === '/api/plugins/market/catalog/ingest') {
    ingestBody = JSON.parse(opts.body);
    return { ok: true, status: 200, json: async () => catalog };
  }
  if (url.startsWith('/api/plugins/market/catalog')) {
    throw new Error('frontend mode must not call backend catalog');
  }
  if (url === 'https://plugin.olivos.run/api/v1/feed/index.html') {
    throw new TypeError('Failed to fetch');
  }
  if (url === 'https://gh-proxy.com/' + rawIndex) {
    return { ok: false, status: 503, json: async () => ({}) };
  }
  if (url === 'https://ghfast.top/' + rawIndex) {
    return { ok: false, status: 502, json: async () => ({}) };
  }
  if (url === rawIndex) {
    return { ok: true, status: 200, url: rawIndex, json: async () => ({ schema_version: 1, plugins: [] }) };
  }
  throw new Error('unexpected url ' + url);
});
const ok = await ctx.loadMarketCatalog({ refresh: false });
const external = calls.filter((c) => c.url.startsWith('https://'));
const ingest = ingestBody;
const item = ingest.sources[0];
console.log(JSON.stringify({
  ok,
  loaded: Boolean(m.catalog && m.catalog.plugins[0].namespace === 'Demo'),
  externalUrls: external.map((c) => c.url),
  externalOptsOk: external.every((c) => c.opts.credentials === 'omit' && c.opts.cache === 'no-store'
    && c.opts.headers?.Accept === 'application/json' && Boolean(c.opts.signal)),
  cacheCalled: calls.some((c) => c.url === '/api/plugins/market/catalog/cache'),
  backendCatalogCalled: calls.some((c) => c.url.startsWith('/api/plugins/market/catalog?')),
  ingest: {
    refresh: ingest.refresh,
    sourceId: item.source_id,
    originUrl: item.origin_url,
    candidateUrl: item.candidate_url,
    finalUrl: item.final_url,
    mirrorId: item.mirror_id,
    ok: item.ok,
    hasBody: Boolean(item.body),
  },
}));
""")
    raw_index = (
        'https://raw.githubusercontent.com/OlivOS-Team/OlivOSPluginHub/market-index/api/v1/feed/index.html'
    )
    assert result['ok'] is True
    assert result['loaded'] is True
    assert result['externalUrls'] == [
        'https://plugin.olivos.run/api/v1/feed/index.html',
        'https://gh-proxy.com/' + raw_index,
        'https://ghfast.top/' + raw_index,
        raw_index,
    ]
    assert result['externalOptsOk'] is True
    assert result['cacheCalled'] is True
    assert result['backendCatalogCalled'] is False
    assert result['ingest'] == {
        'refresh': False,
        'sourceId': 's1',
        'originUrl': raw_index,
        'candidateUrl': raw_index,
        'finalUrl': raw_index,
        'mirrorId': 'direct',
        'ok': True,
        'hasBody': True,
    }


def test_frontend_catalog_fresh_cache_skips_fetch_and_refresh_fetches_all_sources():
    result = run_market_frontend(r"""
const { ctx, setFetch } = createHarness();
Object.assign(ctx, { AbortController });
const m = ctx.state.market;
m.config = {
  download_mode: 'frontend',
  frontend_network: { timeout_seconds: 30 },
  mirror: { strategy: 'auto', selected_id: '', custom_mirrors: [] },
};
const mirrors = { schema_version: 1, probe: {}, tested_at: '', mirrors: [] };
const sources = [
  { id: 's1', name: 'S1', url: 'https://s1.example/feed.json', fallback_urls: [], allow_proxy_rewrite: false },
  { id: 's2', name: 'S2', url: 'https://s2.example/feed.json', fallback_urls: [], allow_proxy_rewrite: false },
];
const catalog = { ok: true, plugins: [{ namespace: 'Demo' }], sources: [], errors: [], mirrors };
const fetched = [];
let ingestCount = 0;
setFetch(async (url, opts = {}) => {
  fetched.push(url);
  if (url === '/api/plugins/market/catalog/cache') {
    return {
      ok: true, status: 200,
      json: async () => ({ ok: true, fresh: true, catalog, needs_fetch: [], sources, mirrors }),
    };
  }
  if (url === '/api/plugins/market/runtime') {
    return { ok: true, status: 200, json: async () => ({ ok: true, installed: {}, folders: [] }) };
  }
  if (url === '/api/plugins/market/catalog/ingest') {
    ingestCount += 1;
    return { ok: true, status: 200, json: async () => catalog };
  }
  return { ok: true, status: 200, json: async () => ({ schema_version: 1, plugins: [] }) };
});
const freshOk = await ctx.loadMarketCatalog({ refresh: false });
const afterFresh = { fetched: [...fetched], ingestCount, loaded: Boolean(m.catalog) };

// 真正刷新时必须重新抓取所有 enabled 源，即使缓存仍新鲜
m.catalog = null;
ingestCount = 0;
fetched.length = 0;
setFetch(async (url, opts = {}) => {
  fetched.push(url);
  if (url === '/api/plugins/market/catalog/cache') {
    return {
      ok: true, status: 200,
      json: async () => ({ ok: true, fresh: true, catalog, needs_fetch: [], sources, mirrors }),
    };
  }
  if (url === '/api/plugins/market/runtime') {
    return { ok: true, status: 200, json: async () => ({ ok: true, installed: {}, folders: [] }) };
  }
  if (url === '/api/plugins/market/catalog/ingest') {
    ingestCount += 1;
    return { ok: true, status: 200, json: async () => catalog };
  }
  return { ok: true, status: 200, json: async () => ({ schema_version: 1, plugins: [] }) };
});
const refreshOk = await ctx.loadMarketCatalog({ refresh: true });
const afterRefresh = {
  external: fetched.filter((u) => u.startsWith('https://')),
  ingestCount,
  ok: refreshOk,
};
console.log(JSON.stringify({ freshOk, afterFresh, afterRefresh }));
""")
    assert result['freshOk'] is True
    assert result['afterFresh']['loaded'] is True
    assert result['afterFresh']['ingestCount'] == 0
    assert not any(url.startswith('https://') for url in result['afterFresh']['fetched'])
    assert result['afterRefresh']['ok'] is True
    assert result['afterRefresh']['external'] == [
        'https://s1.example/feed.json',
        'https://s2.example/feed.json',
    ]
    assert result['afterRefresh']['ingestCount'] == 1


def test_frontend_backend_mode_uses_backend_catalog_only():
    result = run_market_frontend(r"""
const { ctx, setFetch } = createHarness();
const m = ctx.state.market;
m.config = { download_mode: 'backend' };
const fetched = [];
setFetch(async (url) => {
  fetched.push(url);
  if (url.startsWith('/api/plugins/market/catalog?')) {
    return { ok: true, status: 200, json: async () => ({ ok: true, plugins: [{ namespace: 'Demo' }] }) };
  }
  if (url === '/api/plugins/market/runtime') {
    return { ok: true, status: 200, json: async () => ({ ok: true, installed: {}, folders: [] }) };
  }
  throw new Error('unexpected ' + url);
});
const ok = await ctx.loadMarketCatalog({ refresh: true });
console.log(JSON.stringify({ ok, fetched, loaded: m.catalog?.plugins?.[0]?.namespace }));
""")
    assert result['ok'] is True
    assert result['loaded'] == 'Demo'
    assert '/api/plugins/market/catalog?refresh=1' in result['fetched']
    assert not any('/catalog/cache' in url or '/ingest' in url for url in result['fetched'])
    assert not any(url.startswith('https://') for url in result['fetched'])


def test_frontend_source_fetch_candidates_mirrors_doc_and_errors():
    result = run_market_frontend(r"""
const { ctx, setFetch } = createHarness();
Object.assign(ctx, { AbortController, TextDecoder });
const m = ctx.state.market;
m.config = { mirror: { strategy: 'auto', selected_id: '', custom_mirrors: [] } };
const mirrorsDoc = {
  schema_version: 1, probe: {}, tested_at: '',
  mirrors: [
    { id: 'gh-proxy-com', name: 'GH Proxy', type: 'prefix', base_url: 'https://gh-proxy.com/',
      applies_to: ['raw.githubusercontent.com'], cors_hint: 'supported', priority: 10, enabled: true },
    { id: 'ghfast-top', name: 'GHFast', type: 'prefix', base_url: 'https://ghfast.top/',
      applies_to: ['raw.githubusercontent.com'], cors_hint: 'supported', priority: 20, enabled: true },
  ],
};
const rawUrl = 'https://raw.githubusercontent.com/OlivOS-Team/OlivOSPluginHub/market-index/api/v1/feed/index.html';
const source = {
  id: 's1', name: '官方源', url: 'https://plugin.olivos.run/api/v1/feed/index.html',
  fallback_urls: [rawUrl], allow_proxy_rewrite: true,
};
let calls = [];
let mode = 'ghfast-ok';
setFetch(async (url) => {
  calls.push(url);
  if (mode === 'ghfast-ok') {
    if (url.startsWith('https://gh-proxy.com/')) return { ok: false, status: 503 };
    if (url.startsWith('https://ghfast.top/')) {
      return {
        ok: true, status: 200, url,
        json: async () => ({
          schema_version: 1, plugins: [],
          mirrors_url: 'https://raw.githubusercontent.com/OlivOS-Team/OlivOSPluginHub/'
            + 'market-index/api/v1/feed/mirrors.json',
        }),
      };
    }
    if (url === 'https://raw.githubusercontent.com/OlivOS-Team/OlivOSPluginHub/market-index/api/v1/feed/mirrors.json') {
      return { ok: true, status: 200, url, json: async () => ({ schema_version: 1, mirrors: [] }) };
    }
  }
  if (mode === 'mirrors-fail') {
    if (url === 'https://plugin.olivos.run/api/v1/feed/index.html') {
      return {
        ok: true, status: 200, url,
        json: async () => ({ schema_version: 1, plugins: [], mirrors_url: 'https://plugin.olivos.run/mirrors.json' }),
      };
    }
    if (url.endsWith('/mirrors.json')) return { ok: false, status: 500 };
  }
  if (mode === 'mirrors-evil') {
    if (url === 'https://plugin.olivos.run/api/v1/feed/index.html') {
      return {
        ok: true, status: 200, url,
        json: async () => ({ schema_version: 1, plugins: [], mirrors_url: 'https://evil.example/mirrors.json' }),
      };
    }
  }
  if (mode === 'network-fail') throw new TypeError('Failed to fetch');
  if (mode === 'format-fail') return { ok: true, status: 200, url, json: async () => [] };
  if (mode === 'direct-only') {
    if (url === 'https://plugin.olivos.run/api/v1/feed/index.html') {
      return { ok: true, status: 200, url, json: async () => ({ schema_version: 1, plugins: [] }) };
    }
  }
  return { ok: false, status: 404 };
});
const ghfast = await ctx.fetchMarketSourceFrontend(source, 30, mirrorsDoc);
const ghCalls = [...calls];

calls = [];
mode = 'mirrors-fail';
const mirrorsFail = await ctx.fetchMarketSourceFrontend({
  id: 's2', name: 'S2', url: 'https://plugin.olivos.run/api/v1/feed/index.html',
  fallback_urls: [], allow_proxy_rewrite: true,
}, 30, mirrorsDoc);

calls = [];
mode = 'mirrors-evil';
const mirrorsEvil = await ctx.fetchMarketSourceFrontend({
  id: 's3', name: 'S3', url: 'https://plugin.olivos.run/api/v1/feed/index.html',
  fallback_urls: [], allow_proxy_rewrite: true,
}, 30, mirrorsDoc);
const evilCalls = [...calls];

calls = [];
mode = 'network-fail';
const networkFail = await ctx.fetchMarketSourceFrontend({
  id: 's4', name: 'S4', url: 'https://blocked.example/feed.json',
  fallback_urls: [], allow_proxy_rewrite: false,
}, 30, mirrorsDoc);

calls = [];
mode = 'format-fail';
const formatFail = await ctx.fetchMarketSourceFrontend({
  id: 's5', name: 'S5', url: 'https://format.example/feed.json',
  fallback_urls: [], allow_proxy_rewrite: false,
}, 30, mirrorsDoc);

calls = [];
mode = 'direct-only';
m.config.mirror.strategy = 'direct';
const directOnly = await ctx.fetchMarketSourceFrontend({
  id: 's6', name: 'S6', url: 'https://plugin.olivos.run/api/v1/feed/index.html',
  fallback_urls: [rawUrl], allow_proxy_rewrite: true,
}, 30, mirrorsDoc);
const directCalls = [...calls];

calls = [];
m.config.mirror.strategy = 'auto';
const noRewrite = await ctx.fetchMarketSourceFrontend({
  id: 's7', name: 'S7', url: 'https://plugin.olivos.run/api/v1/feed/index.html',
  fallback_urls: [], allow_proxy_rewrite: false,
}, 30, mirrorsDoc);

console.log(JSON.stringify({
  ghfast: {
    ok: ghfast.ok, origin: ghfast.origin_url, candidate: ghfast.candidate_url,
    mirror: ghfast.mirror_id, mirrorsOk: ghfast.mirrors_doc?.ok,
  },
  ghCalls,
  mirrorsFail: { ok: mirrorsFail.ok, mirrorsOk: mirrorsFail.mirrors_doc?.ok, error: mirrorsFail.mirrors_doc?.error },
  mirrorsEvil: { ok: mirrorsEvil.ok, hasMirrorsDoc: Object.hasOwn(mirrorsEvil, 'mirrors_doc') },
  evilCalls,
  networkFail: { ok: networkFail.ok, error: networkFail.error },
  formatFail: { ok: formatFail.ok, error: formatFail.error },
  directOnly: { ok: directOnly.ok, mirror: directOnly.mirror_id },
  directCalls,
  noRewrite: { ok: noRewrite.ok, mirror: noRewrite.mirror_id },
}));
""")
    raw_url = (
        'https://raw.githubusercontent.com/OlivOS-Team/OlivOSPluginHub/market-index/api/v1/feed/index.html'
    )
    assert result['ghfast']['ok'] is True
    assert result['ghfast']['origin'] == raw_url
    assert result['ghfast']['candidate'] == 'https://ghfast.top/' + raw_url
    assert result['ghfast']['mirror'] == 'ghfast-top'
    assert result['ghfast']['mirrorsOk'] is True
    assert result['ghCalls'][0] == 'https://plugin.olivos.run/api/v1/feed/index.html'
    assert result['ghCalls'][1] == 'https://gh-proxy.com/' + raw_url
    assert result['ghCalls'][2] == 'https://ghfast.top/' + raw_url
    mirrors_url = (
        'https://raw.githubusercontent.com/OlivOS-Team/OlivOSPluginHub/'
        'market-index/api/v1/feed/mirrors.json'
    )
    assert mirrors_url in result['ghCalls']
    assert result['mirrorsFail']['ok'] is True
    assert result['mirrorsFail']['mirrorsOk'] is False
    assert '500' in result['mirrorsFail']['error']
    assert result['mirrorsEvil']['ok'] is True
    assert result['mirrorsEvil']['hasMirrorsDoc'] is False
    assert 'https://evil.example/mirrors.json' not in result['evilCalls']
    assert result['networkFail']['ok'] is False
    assert 'blocked.example' in result['networkFail']['error']
    assert '后端下载' in result['networkFail']['error']
    assert result['formatFail']['ok'] is False
    assert 'format.example' in result['formatFail']['error']
    assert '后端下载' not in result['formatFail']['error']
    assert result['directOnly']['ok'] is True
    assert result['directOnly']['mirror'] == 'direct'
    assert result['directCalls'] == ['https://plugin.olivos.run/api/v1/feed/index.html']
    assert result['noRewrite']['ok'] is True
    assert result['noRewrite']['mirror'] == 'direct'


def test_frontend_source_fetch_timeout_and_size_limits():
    result = run_market_frontend(r"""
const { ctx, setFetch } = createHarness();
const m = ctx.state.market;
m.config = { mirror: { strategy: 'auto', selected_id: '', custom_mirrors: [] } };
let aborted = false;
ctx.AbortController = class {
  constructor() { this.signal = { get aborted() { return aborted; } }; }
  abort() { aborted = true; }
};
const delays = [];
let immediate = false;
ctx.setTimeout = (fn, ms) => {
  delays.push(ms);
  if (immediate) fn();
  return 1;
};
ctx.clearTimeout = () => {};
setFetch(async (url, opts = {}) => {
  if (opts.signal?.aborted) {
    const err = new Error('aborted');
    err.name = 'AbortError';
    throw err;
  }
  if (url === 'https://timeout.example/feed.json') {
    return { ok: true, status: 200, url, text: async () => JSON.stringify({ schema_version: 1, plugins: [] }) };
  }
  if (url === 'https://stream.example/feed.json') {
    return {
      ok: true, status: 200, url,
      body: {
        getReader() {
          let done = false;
          return {
            async read() {
              if (done) return { done: true, value: undefined };
              done = true;
              return { done: false, value: new TextEncoder().encode('{"schema_version":1,"plugins":[]}') };
            },
            async cancel() {},
          };
        },
      },
    };
  }
  throw new Error('unexpected ' + url);
});
const textOk = await ctx.fetchMarketSourceFrontend({
  id: 't1', name: 'T1', url: 'https://timeout.example/feed.json',
  fallback_urls: [], allow_proxy_rewrite: false,
}, 45, null);
const streamOk = await ctx.fetchMarketSourceFrontend({
  id: 't2', name: 'T2', url: 'https://stream.example/feed.json',
  fallback_urls: [], allow_proxy_rewrite: false,
}, 45, null);
const recordedDelay = delays[0];

let limitError = '';
setFetch(async () => ({ ok: true, status: 200, text: async () => '{"schema_version":1,"plugins":[]}' }));
try {
  await ctx.fetchMarketJsonFrontend('https://big.example/feed.json', 30, 5);
} catch (err) {
  limitError = err.marketErrorKind + ':' + err.message;
}

aborted = false;
immediate = true;
setFetch(async (url, opts = {}) => {
  if (opts.signal?.aborted) {
    const err = new Error('aborted');
    err.name = 'AbortError';
    throw err;
  }
  return { ok: true, status: 200, json: async () => ({}) };
});
const timeoutFail = await ctx.fetchMarketSourceFrontend({
  id: 't3', name: 'T3', url: 'https://timeout.example/feed.json',
  fallback_urls: [], allow_proxy_rewrite: false,
}, 12, null);
console.log(JSON.stringify({
  textOk: { ok: textOk.ok, candidate: textOk.candidate_url },
  streamOk: { ok: streamOk.ok, candidate: streamOk.candidate_url },
  recordedDelay,
  limitError,
  timeoutFail: { ok: timeoutFail.ok, error: timeoutFail.error },
}));
""")
    assert result['textOk']['ok'] is True
    assert result['streamOk']['ok'] is True
    assert result['recordedDelay'] == 45000
    assert result['limitError'].startswith('format:')
    assert result['timeoutFail']['ok'] is False
    assert '请求超时（12 秒）' in result['timeoutFail']['error']
    assert '后端下载' in result['timeoutFail']['error']


def test_frontend_source_failure_and_partial_ingest_ui_state():
    result = run_market_frontend(r"""
const { ctx, setFetch } = createHarness();
Object.assign(ctx, { AbortController });
const m = ctx.state.market;
m.config = {
  download_mode: 'frontend',
  frontend_network: { timeout_seconds: 30 },
  mirror: { strategy: 'auto', selected_id: '', custom_mirrors: [] },
};
const mirrors = { schema_version: 1, probe: {}, tested_at: '', mirrors: [] };
const sources = [
  { id: 's1', name: 'S1', url: 'https://bad.example/feed.json', fallback_urls: [], allow_proxy_rewrite: false },
  { id: 's2', name: 'S2', url: 'https://ok.example/feed.json', fallback_urls: [], allow_proxy_rewrite: false },
];
const okCatalog = {
  ok: true, plugins: [{ namespace: 'Demo', source_id: 's2' }], sources: [], errors: [
    { source_id: 's1', source_name: 'S1', error: 'source failed' },
  ], mirrors,
};
let ingestBody = null;
let failAll = false;
setFetch(async (url, opts = {}) => {
  if (url === '/api/plugins/market/catalog/cache') {
    return {
      ok: true, status: 200,
      json: async () => ({ ok: true, fresh: false, catalog: null, needs_fetch: ['s1', 's2'], sources, mirrors }),
    };
  }
  if (url === '/api/plugins/market/runtime') {
    return { ok: true, status: 200, json: async () => ({ ok: true, installed: {}, folders: [] }) };
  }
  if (url === '/api/plugins/market/catalog/ingest') {
    ingestBody = JSON.parse(opts.body);
    if (failAll) {
      return {
        ok: false, status: 502,
        json: async () => ({
          ok: false, code: 'market_upstream_error',
          error: '无法加载任何启用的插件市场源',
          errors: [{ source_id: 's1', source_name: 'S1', error: ingestBody.sources[0].error }],
        }),
      };
    }
    return { ok: true, status: 200, json: async () => okCatalog };
  }
  if (url === 'https://bad.example/feed.json') throw new TypeError('Failed to fetch');
  if (url === 'https://ok.example/feed.json') {
    return { ok: true, status: 200, url, json: async () => ({ schema_version: 1, plugins: [] }) };
  }
  throw new Error('unexpected ' + url);
});
const partialOk = await ctx.loadMarketCatalog({ refresh: false });
const partial = { ok: partialOk, catalogLoaded: Boolean(m.catalog), error: m.error, ingestBody };
m.catalog = null;
failAll = true;
const allFailOk = await ctx.loadMarketCatalog({ refresh: false });
const allFail = { ok: allFailOk, error: m.error, details: m.errorDetails, catalog: m.catalog };
console.log(JSON.stringify({ partial, allFail }));
""")
    assert result['partial']['ok'] is True
    assert result['partial']['catalogLoaded'] is True
    assert result['partial']['error'] == ''
    sources_payload = result['partial']['ingestBody']['sources']
    assert sources_payload[0]['ok'] is False
    assert 'bad.example' in sources_payload[0]['error']
    assert '后端下载' in sources_payload[0]['error']
    assert sources_payload[1]['ok'] is True
    assert result['allFail']['ok'] is False
    assert result['allFail']['catalog'] is None
    assert result['allFail']['error']
    all_fail_details = '; '.join(result['allFail']['details'])
    assert 'bad.example' in all_fail_details
    assert '后端下载' in all_fail_details


def test_frontend_detail_and_bundle_fetch_and_ingest_with_timeout():
    result = run_market_frontend(r"""
const { ctx, setFetch } = createHarness();
Object.assign(ctx, { AbortController, TextDecoder, TextEncoder });
const m = ctx.state.market;
m.config = {
  download_mode: 'frontend',
  frontend_network: { timeout_seconds: 12 },
  mirror: { strategy: 'auto', selected_id: '', custom_mirrors: [] },
};
const plugin = {
  namespace: 'Demo', source_id: 's1', name: 'Demo', status: 'active', latest: { tag: 'v1' },
  detail_url: 'https://s1.example/plugins/Demo.json',
};
const bundle = {
  bundle_id: 'pack', source_id: 's1', name: 'Pack', summary: 'Pack', tags: [],
  plugins: [{ namespace: 'Demo', note: '', optional: false }],
  detail_url: 'https://s1.example/bundles/pack.json',
  available_sources: [],
};
m.catalog = { plugins: [plugin], bundles: [bundle], mirrors: { mirrors: [] } };
const calls = [];
const ingestBodies = [];
const delays = [];
ctx.setTimeout = (fn, ms) => { delays.push(ms); return 1; };
ctx.clearTimeout = () => {};
setFetch(async (url, opts = {}) => {
  calls.push({ url, opts });
  if (url === '/api/plugins/market/plugin/ingest' || url === '/api/plugins/market/bundle/ingest') {
    const body = JSON.parse(opts.body);
    ingestBodies.push({ url, body });
    return {
      ok: true, status: 200,
      json: async () => url.includes('/bundle/')
        ? { bundle_id: 'pack', description: body.body.description, plugins: body.body.plugins }
        : { namespace: 'Demo', description: body.body.description },
    };
  }
  if (url === plugin.detail_url) {
    return {
      ok: true, status: 200, url,
      text: async () => JSON.stringify({ description: 'plugin detail', maintainers: [] }),
    };
  }
  if (url === bundle.detail_url) {
    return {
      ok: true, status: 200, url,
      json: async () => ({
        schema_version: 1, bundle_id: 'pack', description: 'bundle detail',
        plugins: [{ namespace: 'Demo', note: '', optional: false }],
      }),
    };
  }
  throw new Error('unexpected ' + url);
});
const detail = await ctx.loadMarketDetail('Demo');
const bundleDetail = await ctx.loadMarketBundleDetail('pack', 's1');
const cachedDetail = await ctx.loadMarketDetail('Demo');
const forcedDetail = await ctx.loadMarketDetail('Demo', '', { force: true });
const bundleCached = await ctx.loadMarketBundleDetail('pack', 's1');
const externalCalls = calls.filter((c) => c.url.startsWith('https://'));
const optionsOk = externalCalls.every((c) => c.opts.credentials === 'omit'
  && c.opts.cache === 'no-store' && c.opts.headers?.Accept === 'application/json');
const timeoutMs = delays.filter((ms) => ms === 12000).length;
m.catalog.plugins.push({ ...plugin, namespace: 'NoUrl', detail_url: '' });
const missing = await ctx.loadMarketDetail('NoUrl', '', { force: true });
console.log(JSON.stringify({
  detail: detail?.description,
  bundleDetail: bundleDetail?.description,
  cachedDetail: cachedDetail?.description,
  forcedDetail: forcedDetail?.description,
  bundleCached: bundleCached?.description,
  externalUrls: externalCalls.map((c) => c.url),
  optionsOk,
  timeoutMs,
  ingestBodies,
  missing,
  detailError: m.detailError,
}));
""")
    assert result['detail'] == 'plugin detail'
    assert result['bundleDetail'] == 'bundle detail'
    assert result['cachedDetail'] == 'plugin detail'
    assert result['forcedDetail'] == 'plugin detail'
    assert result['bundleCached'] == 'bundle detail'
    assert result['externalUrls'].count('https://s1.example/plugins/Demo.json') == 2
    assert result['externalUrls'].count('https://s1.example/bundles/pack.json') == 1
    assert result['optionsOk'] is True
    assert result['timeoutMs'] >= 3
    plugin_ingest = [entry for entry in result['ingestBodies'] if entry['url'].endswith('/plugin/ingest')]
    bundle_ingest = [entry for entry in result['ingestBodies'] if entry['url'].endswith('/bundle/ingest')]
    assert len(plugin_ingest) == 2
    assert plugin_ingest[0]['body']['namespace'] == 'Demo'
    assert plugin_ingest[0]['body']['source_id'] == 's1'
    assert plugin_ingest[0]['body']['final_url'] == 'https://s1.example/plugins/Demo.json'
    assert plugin_ingest[0]['body']['body']['description'] == 'plugin detail'
    assert len(bundle_ingest) == 1
    assert bundle_ingest[0]['body']['bundle_id'] == 'pack'
    assert bundle_ingest[0]['body']['body']['description'] == 'bundle detail'
    assert result['missing'] is None
    assert result['detailError']


def test_frontend_settings_frontend_timeout_and_source_proxy_rewrite():
    result = run_market_frontend(r"""
const { ctx, getEl, setFetch } = createHarness();
const m = ctx.state.market;
m.configRevision = 'rev1';
m.selectedSourceByPlugin = new Map();
const persisted = {
  schema_version: 1,
  download_mode: 'frontend',
  allow_prerelease: false,
  auto_suggest_fallback: true,
  default_target_dir: '',
  sources: [
    { id: 'olivos-official', name: 'Official', url: 'https://official.example/feed.json',
      fallback_urls: [], builtin: true, enabled: true, priority: 10,
      allow_private_network: false, allow_proxy_rewrite: true },
    { id: 'custom', name: 'Custom', url: 'https://custom.example/feed.json',
      fallback_urls: [], builtin: false, enabled: true, priority: 20,
      allow_private_network: false, allow_proxy_rewrite: false },
  ],
  source_preferences: {},
  mirror: { strategy: 'auto', selected_id: '', custom_mirrors: [] },
  backend_network: { proxy_mode: 'system', custom_proxy: '', timeout_seconds: 30 },
  frontend_network: { timeout_seconds: 45 },
};
m.persistedConfig = persisted;
m.config = persisted;
m.settingsDraftSources = JSON.parse(JSON.stringify(persisted.sources));
ctx.renderMarketSettingsDialog();
const renderedTimeout = getEl('market-cfg-frontend-timeout').value;
const rows = getEl('market-cfg-sources-rows').children;
const findProxyCheck = (card) => {
  const stack = [...(card.children || [])];
  while (stack.length) {
    const node = stack.shift();
    if (node.tagName === 'LABEL' && node.children[1]?.textContent === ctx.OlivOSI18N.t('market_allow_proxy_rewrite')) {
      return node.children[0];
    }
    stack.push(...(node.children || []));
  }
  return null;
};
const proxyCheckboxes = rows.map(findProxyCheck);
const initialChecks = proxyCheckboxes.map((c) => Boolean(c?.checked));
proxyCheckboxes[1].checked = true;
proxyCheckboxes[1].dispatchEvent({ type: 'change' });
proxyCheckboxes[0].checked = false;
proxyCheckboxes[0].dispatchEvent({ type: 'change' });

let putBody = null;
setFetch(async (url, opts = {}) => {
  if (url === '/api/plugins/market/config' && opts.method === 'PUT') {
    putBody = JSON.parse(opts.body);
    return { ok: true, status: 200, json: async () => ({
      ok: true, config: putBody.config, persisted_config: putBody.config,
      revision: 'rev2', overrides: {}, config_error: null,
    }) };
  }
  if (url === '/api/plugins/market/catalog/cache') {
    return { ok: true, status: 200, json: async () => ({
      ok: true, fresh: true, catalog: { ok: true, plugins: [], sources: [], errors: [], mirrors: { mirrors: [] } },
      needs_fetch: [], sources: [], mirrors: { mirrors: [] },
    }) };
  }
  if (url === '/api/plugins/market/runtime') {
    return { ok: true, status: 200, json: async () => ({ ok: true, installed: {}, folders: [] }) };
  }
  throw new Error('unexpected ' + url);
});
await ctx.saveMarketSettingsDialog();
const saved = Boolean(putBody);
const savedPayload = {
  downloadMode: putBody.config.download_mode,
  timeout: putBody.config.frontend_network?.timeout_seconds,
  sources: putBody.config.sources.map((s) => ({ id: s.id, allow: s.allow_proxy_rewrite })),
};

const errorEl = getEl('market-settings-error');
getEl('market-cfg-frontend-timeout').value = '0';
const errorBefore = { hidden: errorEl.hidden, text: errorEl.textContent };
putBody = null;
await ctx.saveMarketSettingsDialog();
const invalid = { putBody, hidden: errorEl.hidden, text: errorEl.textContent };
console.log(JSON.stringify({ renderedTimeout, initialChecks, saved, savedPayload, errorBefore, invalid }));
""")
    assert result['renderedTimeout'] == '45'
    assert result['initialChecks'] == [True, False]
    assert result['saved'] is True
    assert result['savedPayload'] == {
        'downloadMode': 'frontend',
        'timeout': 45,
        'sources': [
            {'id': 'olivos-official', 'allow': False},
            {'id': 'custom', 'allow': True},
        ],
    }
    assert result['invalid']['putBody'] is None
    assert result['invalid']['hidden'] is False
    assert '1 到 300' in result['invalid']['text']


def test_frontend_market_catalog_failure_displays_source_error_details():
    result = run_market_frontend(r"""
const { ctx, getEl, setFetch } = createHarness();
const m = ctx.state.market;

let mode = 'fail-with-details';
setFetch(async (url) => {
  if (url.startsWith('/api/plugins/market/runtime')) {
    return { ok: true, status: 200, json: async () => ({ ok: true, installed: {}, folders: [{ path: '' }] }) };
  }
  if (url.startsWith('/api/plugins/market/catalog')) {
    if (mode === 'fail-with-details') {
      return {
        ok: false,
        status: 502,
        json: async () => ({
          ok: false,
          code: 'market_upstream_error',
          error: '无法加载任何已启用的插件市场源',
          errors: [
            {
              source_id: 'olivos-official',
              source_name: 'OlivOS 官方插件源',
              error: 'plugin.olivos.run: 市场请求被拦截 (127.0.0.1)',
              stale: false,
            },
            {
              source_id: 'olivos-official',
              source_name: 'OlivOS 官方插件源',
              error: 'plugin.olivos.run: 市场请求被拦截 (127.0.0.1)',
              stale: false,
            },
          ],
        }),
      };
    }
    if (mode === 'fail-plain') {
      return {
        ok: false,
        status: 502,
        json: async () => ({ ok: false, error: 'plain failure' }),
      };
    }
    return {
      ok: true,
      status: 200,
      json: async () => ({
        ok: true,
        source_id: 'olivos-official',
        name: 'OlivOS 官方插件源',
        plugins: [],
        bundles: [],
        sources: [],
        errors: [],
      }),
    };
  }
  return { ok: true, status: 200, json: async () => ({}) };
});

// 1) 首次加载失败带 errors 数组时，失败卡片应展示分源明细并去重
await ctx.loadMarketCatalog();
const stateBox = getEl('market-state-box');
const firstSummary = stateBox.children.find((el) => el.tagName === 'P')?.textContent || '';
const firstDetails = (stateBox.querySelector('.market-error-details')?.children || []).map((el) => el.textContent);

// 2) 无 errors 数组的普通失败不渲染空明细列表
mode = 'fail-plain';
await ctx.loadMarketCatalog({ refresh: true });
const plainSummary = stateBox.children.find((el) => el.tagName === 'P')?.textContent || '';
const plainDetailsCount = (stateBox.querySelector('.market-error-details')?.children || []).length;

// 3) 重试成功后清空 error 与 errorDetails
mode = 'ok';
await ctx.loadMarketCatalog({ refresh: true });
const clearedAfterSuccess = m.error === '' && Array.isArray(m.errorDetails) && m.errorDetails.length === 0;

// 4) 已有缓存目录时刷新失败，顶部告警条也展示分源明细
mode = 'fail-with-details';
await ctx.loadMarketCatalog({ refresh: true, silent: true });
const bannerItems = (getEl('market-alert-banner').querySelector('.opk-messages')?.children || [])
  .map((el) => el.textContent);

console.log(JSON.stringify({
  firstSummary,
  firstDetails,
  plainSummary,
  plainDetailsCount,
  clearedAfterSuccess,
  bannerItems,
}));
""")
    assert result['firstSummary'] == '无法加载任何已启用的插件市场源'
    assert result['firstDetails'] == ['OlivOS 官方插件源: plugin.olivos.run: 市场请求被拦截 (127.0.0.1)']
    assert result['plainSummary'] == 'plain failure'
    assert result['plainDetailsCount'] == 0
    assert result['clearedAfterSuccess'] is True
    assert '无法加载任何已启用的插件市场源' in result['bannerItems']
    assert 'OlivOS 官方插件源: plugin.olivos.run: 市场请求被拦截 (127.0.0.1)' in result['bannerItems']


def test_frontend_bundle_staged_dedup_real_summary_and_button_state():
    result = run_market_frontend(r"""
const { ctx, getEl, setFetch } = createHarness();
ctx.state.token = 'tok';
ctx.state.page = 'plugins';
const m = ctx.state.market;
const latestSha = 'a'.repeat(64);
const olderSha = 'b'.repeat(64);

const webuiPlugin = {
  namespace: 'OlivaDiceWebUI',
  name: 'OlivaDice WebUI',
  source_id: 's1',
  source_name: 'S1',
  status: 'active',
  category: 'webui',
  trust_tier: 'official',
  tags: [],
  latest: {
    version: '26.1217.04',
    svn: 4,
    tag: 'v26.1217.04',
    asset: { sha256: latestSha, size: 256, filename: 'OlivaDiceWebUI.opk' },
    dependencies: { plugins: [], optional_plugins: [], conflicts: [], python: [] },
  },
};
const corePlugin = {
  namespace: 'OlivaDiceCore',
  name: 'OlivaDice 核心',
  source_id: 's1',
  source_name: 'S1',
  status: 'active',
  category: 'core',
  trust_tier: 'official',
  tags: [],
  latest: {
    version: '3.0',
    svn: 10,
    tag: 'v3.0',
    asset: { sha256: 'c'.repeat(64), size: 128, filename: 'OlivaDiceCore.opk' },
    dependencies: { plugins: [], optional_plugins: [], conflicts: [], python: [] },
  },
};
const bundle = {
  bundle_id: 'olivadice-standard',
  source_id: 's1',
  source_name: 'S1',
  name: 'OlivaDice 基础包',
  summary: '基础组件',
  tags: ['trpg'],
  plugins: [
    { namespace: 'OlivaDiceCore', optional: false },
    { namespace: 'OlivaDiceWebUI', optional: false },
  ],
  detail_url: '',
};

m.config = { download_mode: 'backend' };
m.catalog = { plugins: [corePlugin, webuiPlugin], bundles: [bundle] };
ctx.state.opk.inventory = {
  folders: [{ path: '' }],
  source_plugins: [],
  opks: [
    {
      namespace: 'OlivaDiceCore', name: 'OlivaDice 核心', version: '3.0', svn: 10,
      path: 'OlivaDiceCore.opk', parent_dir: '',
    },
    {
      namespace: 'OlivaDiceWebUI', name: 'OlivaDice WebUI', version: '26.1217.01', svn: 1,
      path: 'OlivaDiceWebUI.opk', parent_dir: '',
    },
  ],
  staged: [],
};

const notices = [];
ctx.notify = (msg, opts) => { notices.push({ msg, kind: opts?.kind || 'info' }); };
let installPosts = 0;
let frontendDlCalls = 0;
ctx.runFrontendMarketDownload = async () => { frontendDlCalls += 1; return null; };
setFetch(async (url, opts) => {
  if (url === '/api/plugins/market/install' && opts?.method === 'POST') {
    installPosts += 1;
    return {
      ok: true,
      status: 202,
      json: async () => ({
        ok: true,
        tasks: [{
          task_id: 'done-from-backend',
          namespace: 'OlivaDiceWebUI',
          name: 'OlivaDice WebUI',
          tag: 'v26.1217.04',
          status: 'done',
          percent: 100,
          upload_id: 'up-from-backend',
          stage_summary: {
            upload_id: 'up-from-backend',
            filename: 'OlivaDiceWebUI.opk',
            namespace: 'OlivaDiceWebUI',
            name: 'OlivaDice WebUI',
            version: '26.1217.04',
            svn: 4,
            target_dir: '',
            source: 'market',
            sha256: latestSha,
            errors: [],
            warnings: [],
            binary_warnings: [],
            existing_opks: [],
            placement_options: [],
            can_commit: true,
          },
        }],
      }),
    };
  }
  if (url === '/api/plugins/files') {
    return {
      ok: true,
      status: 200,
      json: async () => ({
        revision: 'rev-1',
        folders: [{ path: '' }],
        source_plugins: [],
        duplicates: [],
        opks: ctx.state.opk.inventory.opks,
        staged: [...ctx.state.opk.uploads.values()].map((u) => u.summary),
      }),
    };
  }
  return { ok: true, status: 200, json: async () => ({}) };
});

// 1) 未暂存前：按钮为“一键下载（1）”，状态为可更新 1
ctx.setMarketView('bundles');
const beforeCard = getEl('market-bundles-grid').querySelector('.market-bundle-card');
const beforeBtnText = beforeCard.querySelector('.plugin-card-actions').children[0].textContent;
const beforeFlags = beforeCard.querySelector('.market-flags-row').children.map((el) => el.textContent);

// 2) 仅带 market_meta.sha256（无顶层 summary.sha256，复现真实旧返回结构）的暂存记录也必须命中去重
ctx.state.opk.uploads.set('up-real', {
  target: '',
  summary: {
    upload_id: 'up-real',
    namespace: 'OlivaDiceWebUI',
    name: 'OlivaDice WebUI',
    version: '26.1217.04',
    svn: 4,
    market_meta: { sha256: latestSha },
  },
});
ctx.renderMarketBundlesView();
const afterCard = getEl('market-bundles-grid').querySelector('.market-bundle-card');
const afterBtnText = afterCard.querySelector('.plugin-card-actions').children[0].textContent;
const afterFlags = afterCard.querySelector('.market-flags-row').children.map((el) => el.textContent);

// 组合包详情页主按钮也切换为“待执行变更中”
ctx.setMarketView('bundle', { bundleId: 'olivadice-standard', sourceId: 's1' });
const detailBtnText = getEl('market-bundle-content').querySelector('.market-detail-actions').children[0].textContent;

// 无论 backend 还是 frontend 模式，调用 installMarketBundle 都不得重复下载
await ctx.installMarketBundle(bundle);
const backendNotice = notices[notices.length - 1];
m.config = { download_mode: 'frontend' };
await ctx.installMarketBundle(bundle);
const frontendNotice = notices[notices.length - 1];

// 3) 若后端本身返回已暂存的 done 任务（竞态兜底），前端不得误报“已提交下载”
m.config = { download_mode: 'backend' };
ctx.state.opk.uploads.clear();
await ctx.installMarketBundle(bundle);
const backendDoneFallbackNotice = notices[notices.length - 1];
const syncedUploadId = ctx.state.opk.uploads.has('up-from-backend');

// 4) 若暂存的是旧版本（sha256 不匹配 latest），仍应显示可更新并允许下载新版
ctx.state.opk.uploads.clear();
ctx.state.opk.uploads.set('up-old', {
  target: '',
  summary: {
    upload_id: 'up-old',
    namespace: 'OlivaDiceWebUI',
    name: 'OlivaDice WebUI',
    version: '26.1217.02',
    svn: 2,
    sha256: olderSha,
  },
});
const oldStagedEval = ctx.evaluateMarketBundle(bundle).counts;

console.log(JSON.stringify({
  beforeBtnText,
  beforeFlags,
  afterBtnText,
  afterFlags,
  detailBtnText,
  installPosts,
  frontendDlCalls,
  backendNotice,
  frontendNotice,
  backendDoneFallbackNotice,
  syncedUploadId,
  oldStagedEval,
}));
""")
    assert '1' in result['beforeBtnText']
    assert any('可更新 1' in flag for flag in result['beforeFlags'])
    assert result['afterBtnText'] == '待执行变更中'
    assert any('待执行变更中 1' in flag for flag in result['afterFlags'])
    assert not any('可更新' in flag for flag in result['afterFlags'])
    assert result['detailBtnText'] == '待执行变更中'
    assert result['frontendDlCalls'] == 0
    # 前两次调用都在前端命中去重（0 POST），只有第 3 步清空 uploads 后走竞态兜底发了 1 次 POST
    assert result['installPosts'] == 1
    assert '待执行变更' in result['backendNotice']['msg']
    assert '已提交下载' not in result['backendNotice']['msg']
    assert '待执行变更' in result['frontendNotice']['msg']
    assert '已下载' not in result['frontendNotice']['msg']
    assert '待执行变更' in result['backendDoneFallbackNotice']['msg']
    assert '已提交下载' not in result['backendDoneFallbackNotice']['msg']
    assert result['syncedUploadId'] is True
    assert result['oldStagedEval']['updatable'] == 1
    assert result['oldStagedEval']['staged'] == 0
    assert result['oldStagedEval']['actionable'] == 1


def test_protocol_category_is_merged_into_adapter_bridge_category():
    normalized = pluginMarketAPI.normalize_plugin_entry({
        'namespace': 'ProtocolDemo',
        'name': 'Protocol Demo',
        'category': 'protocol',
        'tags': ['协议供应'],
    })
    assert normalized['category'] == 'protocol'
    assert normalized['categories'] == ['adapter']
    assert pluginMarketAPI._resolve_categories('协议供应', []) == ['adapter']

    result = run_market_frontend(r"""
const { ctx } = createHarness();
const m = ctx.state.market;
const plugins = [{
  namespace: 'Proto', name: 'Proto', status: 'active', trust_tier: 'official',
  category: 'protocol', tags: [], latest: {},
}];
m.filters = { ...ctx.defaultMarketFilters(), categories: ['adapter'] };
const filtered = ctx.filterAndSortMarketPlugins(plugins).map((p) => p.namespace);
const variant = ctx.resolveMarketPluginVariant({
  ...plugins[0], categories: ['protocol', 'platform'],
}, '');
console.log(JSON.stringify({
  categories: ctx.resolveMarketCategories('protocol', []),
  label: ctx.marketCategoryLabel('adapter'),
  filtered,
  variantCategories: variant.categories,
}));
""")
    assert result['categories'] == ['adapter']
    assert result['label'] == '平台与桥接'
    assert result['filtered'] == ['Proto']
    assert result['variantCategories'] == ['adapter', 'platform']


def test_frontend_market_topbar_links_to_external_site_in_new_page():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    html = (root / 'OlivOS/webUI/static/index.html').read_text(encoding='utf-8')
    i18n = (root / 'OlivOS/webUI/static/i18n.js').read_text(encoding='utf-8')
    assert 'id="market-open-site"' in html
    assert 'href="https://plugin.olivos.run/"' in html
    assert 'target="_blank"' in html and 'rel="noopener noreferrer"' in html
    assert 'data-i18n="market_open_site">前往插件市场站</a>' in html
    assert i18n.count("'market_open_site'") == 2


def test_market_filter_scroll_area_caps_ten_rows():
    from pathlib import Path

    css = (Path(__file__).resolve().parents[1] / 'OlivOS/webUI/static/style.css').read_text(
        encoding='utf-8'
    )
    rules = css.split('.market-filter-list.is-scrollable {', 1)[1].split('}', 1)[0]
    assert 'max-height: calc(var(--control-height-sm) * 10 + 30px);' in rules
    assert 'overflow-y: auto;' in rules
    assert 'overscroll-behavior: contain;' in rules
    assert 'scrollbar-width: thin;' in rules


def test_market_results_search_controls_stay_inline():
    from pathlib import Path

    css = (Path(__file__).resolve().parents[1] / 'OlivOS/webUI/static/style.css').read_text(
        encoding='utf-8'
    )
    bar = css.split('.market-results-toolbar .market-search-bar {', 1)[1].split('}', 1)[0]
    assert 'flex-wrap: nowrap;' in bar
    field = css.split('.market-results-toolbar .market-search-bar > input {', 1)[1].split('}', 1)[0]
    assert 'flex: 1 1 0;' in field and 'min-width: 0;' in field
    button = css.split('.market-results-toolbar .market-search-bar > button {', 1)[1].split('}', 1)[0]
    assert 'flex: 0 0 auto;' in button


def test_market_page_total_vertical_alignment():
    from pathlib import Path

    css = (Path(__file__).resolve().parents[1] / 'OlivOS/webUI/static/style.css').read_text(
        encoding='utf-8'
    )
    total = css.split('.market-page-total {', 1)[1].split('}', 1)[0]
    assert 'display: inline-flex;' in total
    assert 'align-items: center;' in total
    assert 'min-height: var(--control-height-sm);' in total
    assert 'margin: 0;' in total


def test_mobile_filter_button_is_hidden_by_desktop_media_rule():
    from pathlib import Path

    css = (Path(__file__).resolve().parents[1] / 'OlivOS/webUI/static/style.css').read_text(
        encoding='utf-8'
    )
    mobile_rule = '.market-mobile-filter-btn {\n  display: inline-flex;'
    desktop_rule = '  .market-mobile-filter-btn {\n    display: none;'
    assert css.index(mobile_rule) < css.rindex(desktop_rule)


def test_mobile_filter_group_scroll_chains_while_desktop_stays_contained():
    from pathlib import Path

    css = (Path(__file__).resolve().parents[1] / 'OlivOS/webUI/static/style.css').read_text(
        encoding='utf-8'
    )
    assert '.market-filter-list.is-scrollable {\n  max-height:' in css
    assert '  overscroll-behavior: contain;\n  scrollbar-width: thin;' in css
    assert (
        '@media (max-width: 900px) {\n'
        '  .market-filters-dialog,\n'
        '  .market-filters-dialog .market-filters,\n'
        '  .market-filter-list.is-scrollable {\n'
        '    overscroll-behavior: auto;\n'
        '  }\n'
        '}'
    ) in css


def test_market_filter_group_marks_scroll_only_when_over_ten_options():
    result = run_market_frontend(r"""
const { ctx, getEl } = createHarness();
const m = ctx.state.market;
m.catalog = {
  sources: [],
  bundles: [],
  plugins: Array.from({length: 12}, (_, i) => ({
    namespace: 'Demo' + i,
    name: 'Demo ' + i,
    status: 'active',
    trust_tier: 'official',
    category: 'utility',
    tags: ['tag-' + i],
    latest: {},
  })),
};
ctx.renderMarketBrowseView();
const groups = getEl('market-filter-groups').querySelectorAll('.market-filter-group');
const result = groups.map((group) => {
  const list = group.querySelector('.market-filter-list');
  return {
    scrollable: Boolean(list && String(list.className || '').split(/\s+/).includes('is-scrollable')),
    options: list ? list.children.length : 0,
  };
});
console.log(JSON.stringify(result));
""")
    assert any(item['scrollable'] and item['options'] == 12 for item in result), result
    assert all(not item['scrollable'] or item['options'] > 10 for item in result), result


def test_frontend_market_stat_card_shows_plugin_and_bundle_counts():
    result = run_market_frontend(r"""
const { ctx, getEl } = createHarness();
ctx.state.market.catalog = {
  generated_at: '2026-12-18T00:00:00Z',
  plugins: [
    { namespace: 'DemoA', status: 'active', trust_tier: 'official', latest: {} },
    { namespace: 'DemoB', status: 'active', trust_tier: 'community', latest: {} },
  ],
  bundles: [{ bundle_id: 'demo-pack', name: 'Demo Pack' }],
};
ctx.renderMarketHomeView();
const cards = getEl('market-stats-grid').children.map((card) => ({
  value: card.children[0].textContent,
  label: card.children[1].textContent,
}));
console.log(JSON.stringify(cards[0]));
""")
    assert result == {'value': '2 / 1', 'label': '插件 / 组合包'}


@pytest.mark.parametrize(
    ('tz', 'expected'),
    [
        (
            'Asia/Shanghai',
            {
                'date_utc': '2026-12-22',
                'dt_utc': '2026-12-22 07:01:56',
                'dt_frac': '2026-12-22 07:01:56',
                'dt_offset': '2026-12-22 07:00:00',
                'dt_space': '2026-12-22 07:01:56',
                'date_only': '2026-12-14',
                'dt_date_only': '2026-12-14',
                'invalid': 'not-a-date',
                'empty': '未知',
                'blank': '未知',
                'home_stat_date': '2026-12-22',
            },
        ),
        (
            'America/New_York',
            {
                'date_utc': '2026-12-21',
                'dt_utc': '2026-12-21 18:01:56',
                'dt_frac': '2026-12-21 18:01:56',
                'dt_offset': '2026-12-21 18:00:00',
                'dt_space': '2026-12-21 18:01:56',
                'date_only': '2026-12-14',
                'dt_date_only': '2026-12-14',
                'invalid': 'not-a-date',
                'empty': '未知',
                'blank': '未知',
                'home_stat_date': '2026-12-21',
            },
        ),
    ],
    ids=['utc_plus_8', 'utc_minus_5'],
)
def test_frontend_market_dates_follow_user_timezone(monkeypatch, tz, expected):
    monkeypatch.setenv('TZ', tz)
    result = run_market_frontend(r"""
const { ctx, getEl } = createHarness();
ctx.state.market.catalog = {
  generated_at: '2026-12-21T23:01:56Z',
  plugins: [],
  bundles: [],
};
ctx.renderMarketHomeView();
const cards = getEl('market-stats-grid').children;
console.log(JSON.stringify({
  date_utc: ctx.formatMarketDate('2026-12-21T23:01:56Z'),
  dt_utc: ctx.formatMarketDateTime('2026-12-21T23:01:56Z'),
  dt_frac: ctx.formatMarketDateTime('2026-12-21T23:01:56.789123Z'),
  dt_offset: ctx.formatMarketDateTime('2026-12-22T01:00:00+02:00'),
  dt_space: ctx.formatMarketDateTime('2026-12-21 23:01:56Z'),
  date_only: ctx.formatMarketDate('2026-12-14'),
  dt_date_only: ctx.formatMarketDateTime('2026-12-14'),
  invalid: ctx.formatMarketDateTime('not-a-date'),
  empty: ctx.formatMarketDateTime(''),
  blank: ctx.formatMarketDate('   '),
  home_stat_date: cards[3].children[0].textContent,
}));
""")
    assert result == expected
