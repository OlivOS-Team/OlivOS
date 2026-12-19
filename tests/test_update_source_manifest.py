# -*- encoding: utf-8 -*-
r'''
@File      :   tests/test_update_source_manifest.py
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   更新源 manifest、版本门禁与构建产物校验测试
'''

import importlib.util
import json
import stat
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'tools/release/sync_update_source.py'
SPEC = importlib.util.spec_from_file_location('sync_update_source', SCRIPT)
sync_update_source = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sync_update_source)


def manifest_data(name):
    return json.loads((ROOT / name).read_text(encoding='utf-8'))


def release_assets(manifest):
    return {item['asset'] for item in manifest['platforms'].values()}


def run_gate(manifest, assets=None, **overrides):
    # tag、version、svn 全部取自仓库内 manifest，避免测试绑定某个具体版本号
    arguments = {
        'release_tag': manifest['tag'],
        'prerelease': manifest['channel'] == 'beta',
        'code_version': manifest['version'],
        'code_svn': manifest['svn'],
    }
    arguments.update(overrides)
    return sync_update_source.check_release(
        manifest,
        arguments['release_tag'],
        arguments['prerelease'],
        release_assets(manifest) if assets is None else assets,
        arguments['code_version'],
        arguments['code_svn'],
    )


@pytest.mark.parametrize('name', ['latest.json', 'beta.json'])
def test_repository_manifests_are_valid(name):
    manifest = sync_update_source.load_manifest(ROOT / name)
    assert manifest['schema'] == 2
    assert set(manifest['platforms']) == set(sync_update_source.PLATFORM_KEYS)
    for key in sync_update_source.PLATFORM_KEYS:
        item = manifest['platforms'][key]
        assert item['mirrors']
        assert len(item['mirrors']) <= 8
        assert item['url'].endswith('/' + item['asset'])
        for mirror in item['mirrors']:
            assert mirror.endswith('/' + item['asset'])


@pytest.mark.parametrize('name', ['latest.json', 'beta.json'])
def test_repository_manifests_use_proxy_primary_with_cos_and_github_fallbacks(name):
    manifest = sync_update_source.load_manifest(ROOT / name)
    channel = manifest['channel']
    tag = manifest['tag']
    proxy_prefixes = [
        'https://gh-proxy.org/',
        'https://ghproxy.net/',
        'https://githubproxy.cc/',
        'https://fastgit.cc/',
    ]
    for item in manifest['platforms'].values():
        asset = item['asset']
        github = 'https://github.com/OlivOS-Team/OlivOS/releases/download/%s/%s' % (tag, asset)
        cos = sync_update_source.DEFAULT_PUBLIC_BASE + '/' + channel + '/' + asset
        assert item['url'] == 'https://gh-proxy.com/' + github
        assert item['mirrors'] == [prefix + github for prefix in proxy_prefixes] + [cos, github]


def test_publish_address_may_be_a_mirror():
    manifest = sync_update_source.load_manifest(ROOT / 'latest.json')
    publisher = SimpleNamespace(
        public_url=lambda name: (
            sync_update_source.DEFAULT_PUBLIC_BASE + '/latest/' + name
        )
    )
    sync_update_source.check_publish_addresses(manifest, publisher)


def test_missing_publish_address_is_rejected():
    manifest = sync_update_source.load_manifest(ROOT / 'latest.json')
    item = manifest['platforms']['windows-x64-gui']
    item['mirrors'] = [mirror for mirror in item['mirrors'] if 'myqcloud.com' not in mirror]
    publisher = SimpleNamespace(public_url=lambda name: 'https://cos.example.test/latest/' + name)
    with pytest.raises(sync_update_source.SyncError, match='发布目标地址'):
        sync_update_source.check_publish_addresses(manifest, publisher)


def test_missing_platform_key_is_rejected():
    data = manifest_data('latest.json')
    data['platforms'].pop('macos-arm64-cli')
    with pytest.raises(sync_update_source.SyncError, match='平台键不完整'):
        sync_update_source.parse_manifest(data)


def test_unknown_platform_key_is_rejected():
    data = manifest_data('latest.json')
    data['platforms']['windows-x86-gui'] = data['platforms']['windows-x64-gui']
    with pytest.raises(sync_update_source.SyncError, match='未知'):
        sync_update_source.parse_manifest(data)


@pytest.mark.parametrize('mirror', [
    '',
    'http://example.test/OlivOS-Win.zip',
    'https://example.test/other.zip',
])
def test_invalid_mirror_is_rejected(mirror):
    data = manifest_data('latest.json')
    data['platforms']['windows-x64-gui']['mirrors'] = [mirror]
    with pytest.raises(sync_update_source.SyncError):
        sync_update_source.parse_manifest(data)


def test_empty_mirrors_are_rejected():
    data = manifest_data('latest.json')
    data['platforms']['windows-x64-gui']['mirrors'] = []
    with pytest.raises(sync_update_source.SyncError, match='非空数组'):
        sync_update_source.parse_manifest(data)


def test_asset_must_be_a_file_name():
    data = manifest_data('latest.json')
    data['platforms']['windows-x64-gui']['asset'] = '../OlivOS-Win.zip'
    with pytest.raises(sync_update_source.SyncError, match='文件名'):
        sync_update_source.parse_manifest(data)


@pytest.mark.parametrize('name,tag', [('latest.json', 'v1.0.8'), ('beta.json', 'preview-2')])
def test_release_gate_matches_exact_tag_and_independent_code_version(name, tag):
    manifest = sync_update_source.parse_manifest(dict(manifest_data(name), tag=tag))
    run_gate(manifest)


@pytest.mark.parametrize('name', ['latest.json', 'beta.json'])
def test_latest_and_beta_gates_pass_for_matching_release(name):
    manifest = sync_update_source.load_manifest(ROOT / name)
    run_gate(manifest)


@pytest.mark.parametrize('name,field,reason', [
    ('latest.json', 'release_tag', 'release tag'),
    ('latest.json', 'prerelease', 'latest manifest'),
    ('latest.json', 'code_version', 'version'),
    ('latest.json', 'code_svn', 'svn'),
    ('beta.json', 'prerelease', 'beta manifest'),
    ('beta.json', 'release_tag', 'release tag'),
])
def test_release_gate_skips_mismatch(name, field, reason):
    manifest = sync_update_source.load_manifest(ROOT / name)
    mismatched = {
        'release_tag': manifest['tag'] + '-other',
        'prerelease': manifest['channel'] != 'beta',
        'code_version': manifest['version'] + '.999',
        'code_svn': manifest['svn'] + 1,
    }
    with pytest.raises(sync_update_source.SkipSync, match=reason):
        run_gate(manifest, **{field: mismatched[field]})


def test_missing_release_asset_is_hard_failure():
    manifest = sync_update_source.load_manifest(ROOT / 'latest.json')
    assets = release_assets(manifest) - {manifest['platforms']['windows-x64-gui']['asset']}
    with pytest.raises(sync_update_source.SyncError, match='缺少资产'):
        run_gate(manifest, assets=assets)


def make_zip(path, entries):
    with zipfile.ZipFile(path, 'w') as archive:
        for name, data in entries:
            archive.writestr(name, data)


@pytest.mark.parametrize('key,executable', [
    ('windows-x64-gui', 'OlivOS.exe'),
    ('windows-x64-cli', 'OlivOS_debug.exe'),
    ('linux-x64-cli', 'OlivOS'),
    ('macos-arm64-cli', 'OlivOS.bin'),
])
def test_platform_zip_executables_are_accepted(tmp_path, key, executable):
    path = tmp_path / 'artifact.zip'
    make_zip(path, [(executable, b'fixture')])
    sync_update_source.validate_zip(path, key)


@pytest.mark.parametrize('key,names', [
    ('windows-x64-gui', [('OlivOS.exe', b'a'), ('OlivOS_debug.exe', b'b')]),
    ('windows-x64-gui', [('OlivOS', b'a')]),
    ('linux-x64-cli', [('OlivOS.exe', b'a')]),
    ('linux-x64-cli', []),
])
def test_invalid_platform_zip_executables_are_rejected(tmp_path, key, names):
    path = tmp_path / 'artifact.zip'
    make_zip(path, names)
    with pytest.raises(sync_update_source.SyncError):
        sync_update_source.validate_zip(path, key)


def test_symlink_executable_is_rejected(tmp_path):
    path = tmp_path / 'artifact.zip'
    with zipfile.ZipFile(path, 'w') as archive:
        info = zipfile.ZipInfo('OlivOS.exe')
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(info, 'target')
    with pytest.raises(sync_update_source.SyncError, match='符号链接'):
        sync_update_source.validate_zip(path, 'windows-x64-gui')


def test_cos_publisher_public_url(monkeypatch):
    monkeypatch.setenv('COS_SECRET_ID', 'fixture-id')
    monkeypatch.setenv('COS_SECRET_KEY', 'fixture-key')
    monkeypatch.delenv('OLIVOS_PUBLISH_PUBLIC_BASE', raising=False)
    monkeypatch.setitem(sys.modules, 'qcloud_cos', SimpleNamespace(
        CosConfig=lambda **kwargs: kwargs,
        CosS3Client=lambda config: SimpleNamespace(),
    ))
    publisher = sync_update_source.CosPublisher('latest')
    assert publisher.public_url('OlivOS-Win.zip') == (
        sync_update_source.DEFAULT_PUBLIC_BASE + '/latest/OlivOS-Win.zip'
    )


def test_cos_publisher_uses_multipart_upload(monkeypatch, tmp_path):
    calls = []
    configs = []

    class Client(object):
        def upload_file(self, **kwargs):
            calls.append(kwargs)
            return {'ETag': 'fixture-etag'}

    def config(**kwargs):
        configs.append(kwargs)
        return kwargs

    monkeypatch.setenv('COS_SECRET_ID', 'fixture-id')
    monkeypatch.setenv('COS_SECRET_KEY', 'fixture-key')
    monkeypatch.setenv('OLIVOS_COS_DOMAIN', 'cos.example.test')
    monkeypatch.setitem(sys.modules, 'qcloud_cos', SimpleNamespace(
        CosConfig=config,
        CosS3Client=lambda config: Client(),
    ))
    path = tmp_path / 'OlivOS-Win.zip'
    path.write_bytes(b'fixture')
    publisher = sync_update_source.CosPublisher('beta')
    publisher.put('OlivOS-Win.zip', path)

    call = calls[0]
    assert call['Bucket'] == sync_update_source.COS_BUCKET
    assert call['Key'] == 'beta/OlivOS-Win.zip'
    assert call['LocalFilePath'] == str(path)
    assert call['PartSize'] == sync_update_source.UPLOAD_PART_SIZE
    assert call['MAXThread'] == sync_update_source.UPLOAD_THREADS
    assert call['EnableMD5'] is True
    assert call['ContentType'] == 'application/zip'
    assert call['CacheControl'] == 'no-cache'
    assert callable(call['progress_callback'])
    assert configs[0]['Timeout'] == sync_update_source.COS_TIMEOUT
    assert configs[0]['Domain'] == 'cos.example.test'


def test_upload_budget_uses_probe_rate_and_caps():
    fast = sync_update_source.UploadBudget(100 * 1024 * 1024, 10 * 1024 * 1024)
    assert fast.deadline - fast.start == pytest.approx(sync_update_source.MIN_UPLOAD_WAIT)
    slow = sync_update_source.UploadBudget(100 * 1024 * 1024, 1)
    assert slow.deadline - slow.start == pytest.approx(sync_update_source.MAX_UPLOAD_WAIT)
    slow.extend(50 * 1024 * 1024)
    assert slow.deadline <= slow.max_deadline


def test_cos_publisher_probe_uploads_and_cleans(monkeypatch):
    uploads = []
    deletes = []

    class Client(object):
        def upload_file(self, **kwargs):
            uploads.append(kwargs)
            return {'ETag': 'probe-etag'}

        def delete_object(self, **kwargs):
            deletes.append(kwargs)
            return {}

    monkeypatch.setenv('COS_SECRET_ID', 'fixture-id')
    monkeypatch.setenv('COS_SECRET_KEY', 'fixture-key')
    monkeypatch.delenv('OLIVOS_COS_DOMAIN', raising=False)
    monkeypatch.setitem(sys.modules, 'qcloud_cos', SimpleNamespace(
        CosConfig=lambda **kwargs: kwargs,
        CosS3Client=lambda config: Client(),
    ))
    publisher = sync_update_source.CosPublisher('beta')
    rate = publisher.probe()

    call = uploads[0]
    assert call['Key'] == 'beta/.probe'
    assert call['PartSize'] == sync_update_source.PROBE_PART_SIZE
    assert call['MAXThread'] == sync_update_source.PROBE_THREADS
    assert call['ContentType'] == 'application/octet-stream'
    assert call['CacheControl'] == 'no-store'
    assert deletes[0]['Key'] == call['Key']
    assert rate > 0


def follow_args(**overrides):
    values = {
        'channel': 'beta',
        'tag': 'latest',
        'manifest': None,
        'follow_manifest': True,
        'manifest_url': None,
        'state': None,
        'force': False,
        'dry_run': True,
        'debug': False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_load_main_manifest_uses_github_api(monkeypatch):
    manifest = manifest_data('beta.json')
    calls = []

    class Response(object):
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return manifest

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return Response()

    monkeypatch.setattr(sync_update_source.SESSION, 'get', fake_get)
    loaded = sync_update_source.load_main_manifest('beta')
    assert loaded['tag'] == manifest['tag']
    assert calls[0][0].endswith('/contents/beta.json?ref=main')
    assert calls[0][1]['headers']['Accept'] == 'application/vnd.github.raw'


def test_load_manifest_url_parses_manifest_without_auth(monkeypatch):
    manifest = manifest_data('beta.json')
    calls = []

    class Response(object):
        status_code = 200
        url = 'https://raw.githubusercontent.com/OlivOS-Team/OlivOS/main/beta.json'

        def raise_for_status(self):
            pass

        def json(self):
            return manifest

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return Response()

    monkeypatch.setattr(sync_update_source.requests, 'get', fake_get)
    loaded = sync_update_source.load_manifest_url(
        'https://raw.githubusercontent.com/OlivOS-Team/OlivOS/main/beta.json')
    assert loaded['tag'] == manifest['tag']
    assert 'Authorization' not in calls[0][1]['headers']


def test_follow_manifest_uses_manifest_tag_without_code_version(monkeypatch):
    manifest = sync_update_source.parse_manifest(manifest_data('beta.json'))
    manifest['version'] = '9.9.9'
    manifest['svn'] = 999
    calls = []

    def fail_read():
        raise AssertionError('read_code_version should not be called')

    def fake_resolve(tag, require_published=False):
        calls.append((tag, require_published))
        return tag, True, release_assets(manifest)

    def fake_download(url, path):
        path.write_bytes(b'fixture')

    monkeypatch.setattr(sync_update_source, 'load_main_manifest', lambda channel: manifest)
    monkeypatch.setattr(sync_update_source, 'read_code_version', fail_read)
    monkeypatch.setattr(sync_update_source, 'resolve_release', fake_resolve)
    monkeypatch.setattr(sync_update_source, 'download', fake_download)
    monkeypatch.setattr(sync_update_source, 'validate_zip', lambda path, key: None)
    monkeypatch.setattr(sync_update_source, 'set_output', lambda *args: None)
    monkeypatch.setattr(sync_update_source, 'write_summary', lambda *args: None)

    assert sync_update_source.run(follow_args()) == 0
    assert calls == [(manifest['tag'], True)]


def test_follow_manifest_rejects_channel_mismatch(monkeypatch):
    manifest = sync_update_source.parse_manifest(manifest_data('beta.json'))
    monkeypatch.setattr(sync_update_source, 'load_main_manifest', lambda channel: manifest)
    with pytest.raises(sync_update_source.SyncError, match='channel'):
        sync_update_source.run(follow_args(channel='latest'))


def test_follow_manifest_missing_asset_is_hard_failure():
    manifest = sync_update_source.parse_manifest(manifest_data('beta.json'))
    assets = release_assets(manifest) - {manifest['platforms']['windows-x64-gui']['asset']}
    with pytest.raises(sync_update_source.SyncError, match='缺少资产'):
        sync_update_source.check_follow_release(manifest, manifest['tag'], assets)


def test_follow_manifest_state_skips_same_tag(monkeypatch, tmp_path):
    manifest = sync_update_source.parse_manifest(manifest_data('beta.json'))
    state_path = tmp_path / 'beta.state.json'
    state_path.write_text(json.dumps({
        'channel': manifest['channel'],
        'tag': manifest['tag'],
    }), encoding='utf-8')

    def fail_resolve(*args, **kwargs):
        raise AssertionError('resolve_release should not be called')

    monkeypatch.setattr(sync_update_source, 'load_main_manifest', lambda channel: manifest)
    monkeypatch.setattr(sync_update_source, 'resolve_release', fail_resolve)
    monkeypatch.setattr(sync_update_source, 'set_output', lambda *args: None)
    monkeypatch.setattr(sync_update_source, 'write_summary', lambda *args: None)

    assert sync_update_source.run(follow_args(state=str(state_path), dry_run=False)) == 0


def test_follow_manifest_writes_state_after_upload(monkeypatch, tmp_path):
    manifest = sync_update_source.parse_manifest(manifest_data('beta.json'))
    state_path = tmp_path / 'beta.state.json'
    urls = {item['asset']: item['url'] for item in manifest['platforms'].values()}

    class Publisher(object):
        def __init__(self, channel):
            self.channel = channel

        def public_url(self, name):
            return urls[name]

        def probe(self):
            return 1024 * 1024

        def put(self, name, path, budget=None, uploaded_before=0):
            pass

    def fake_download(url, path):
        path.write_bytes(b'fixture')

    monkeypatch.setattr(sync_update_source, 'load_main_manifest', lambda channel: manifest)
    monkeypatch.setattr(sync_update_source, 'resolve_release', lambda tag, require_published=False: (
        tag, True, release_assets(manifest)))
    monkeypatch.setattr(sync_update_source, 'download', fake_download)
    monkeypatch.setattr(sync_update_source, 'validate_zip', lambda path, key: None)
    monkeypatch.setattr(sync_update_source, 'CosPublisher', Publisher)
    monkeypatch.setattr(sync_update_source, 'set_output', lambda *args: None)
    monkeypatch.setattr(sync_update_source, 'write_summary', lambda *args: None)

    assert sync_update_source.run(follow_args(state=str(state_path), dry_run=False)) == 0
    data = json.loads(state_path.read_text(encoding='utf-8'))
    assert data['channel'] == manifest['channel']
    assert data['tag'] == manifest['tag']


def test_write_state_records_manifest_tag(tmp_path):
    manifest = sync_update_source.parse_manifest(manifest_data('beta.json'))
    path = tmp_path / 'state' / 'beta.json'
    sync_update_source.write_state(path, manifest, manifest['tag'])
    data = json.loads(path.read_text(encoding='utf-8'))
    assert data['channel'] == 'beta'
    assert data['tag'] == manifest['tag']
    assert data['version'] == manifest['version']
    assert data['svn'] == manifest['svn']


def test_manifest_url_requires_https():
    with pytest.raises(sync_update_source.SyncError, match='https'):
        sync_update_source.load_manifest_url('http://example.test/beta.json')


def test_resolve_release_can_require_published(monkeypatch):
    monkeypatch.setattr(sync_update_source, 'api_json', lambda url: {
        'tag_name': '1.0.8-beta.7',
        'draft': True,
        'prerelease': True,
        'assets': [],
    })
    with pytest.raises(sync_update_source.SyncError, match='draft'):
        sync_update_source.resolve_release('1.0.8-beta.7', require_published=True)


def test_state_requires_follow_manifest():
    with pytest.raises(SystemExit):
        sync_update_source.main(['--channel', 'beta', '--state', '/tmp/beta.state'])
