import io
import json
import queue
import socket
import stat
import threading
import zipfile
from pathlib import Path
from unittest.mock import Mock

import pytest

from OlivOS.core.web import updateAPI

ROOT = Path(__file__).resolve().parents[1]
PLATFORMS = {
    'windows-x64-gui': 'OlivOS-Win.zip',
    'windows-x64-cli': 'OlivOS-Win-CLI.zip',
    'windows-arm64-gui': 'OlivOS-Win-arm64.zip',
    'windows-arm64-cli': 'OlivOS-Win-CLI-arm64.zip',
    'linux-x64-cli': 'OlivOS-Linux.zip',
    'linux-arm64-cli': 'OlivOS-Linux-arm64.zip',
    'macos-x64-cli': 'OlivOS-MacOS.zip',
    'macos-arm64-cli': 'OlivOS-MacOS-arm64.zip',
}


@pytest.mark.parametrize('channel', ['latest', 'beta'])
@pytest.mark.parametrize('platform_key, asset', PLATFORMS.items())
def test_selects_exact_release_asset_for_installed_variant(channel, platform_key, asset):
    manifest = json.loads((ROOT / (channel + '.json')).read_text(encoding='utf-8'))
    artifact = updateAPI.select_artifact(manifest, channel, platform_key)
    assert artifact['platform'] == platform_key


@pytest.mark.parametrize('field,value', [
    ('schema', True), ('schema', 1), ('channel', 'beta'), ('svn', True),
    ('version', '1.0'), ('version', '1.0.08'), ('tag', 'invalid tag'), ('tag', ''), ('platforms', {}),
])
def test_invalid_source_cannot_offer_an_update(field, value):
    manifest = json.loads((ROOT / 'latest.json').read_text(encoding='utf-8'))
    with pytest.raises(ValueError):
        updateAPI.select_artifact(dict(manifest, **{field: value}), 'latest', 'linux-x64-cli')


@pytest.mark.parametrize('path', ['http://example.invalid/a.zip', 'https://example.invalid/other.zip',
                                  'https://user:pass@example.invalid/OlivOS-Linux.zip'])
def test_source_rejects_bad_mirror_before_downloading(path, monkeypatch):
    import OlivOS
    monkeypatch.setattr(OlivOS.L10NDataAPI, 'flagL10NSelection', 'en-US')
    manifest = json.loads((ROOT / 'latest.json').read_text(encoding='utf-8'))
    manifest['platforms']['linux-x64-cli']['mirrors'] = [path]
    with pytest.raises(ValueError, match='update URL'):
        updateAPI.select_artifact(manifest, 'latest', 'linux-x64-cli')


def zip_bytes(*members):
    with io.BytesIO() as stream:
        with zipfile.ZipFile(stream, 'w') as archive:
            for member in members:
                archive.writestr(member, b'executable')
        return stream.getvalue()


def response(body=b'', *, redirect=None):
    result = Mock()
    result.is_redirect = redirect is not None
    result.headers = {'Location': redirect}
    result.__enter__ = Mock(return_value=result)
    result.__exit__ = Mock(return_value=False)
    result.iter_content.return_value = [body]
    return result


def test_manifest_timeout_retries_once_within_check_budget(monkeypatch):
    manifest = (ROOT / 'beta.json').read_bytes()
    fetch = Mock(side_effect=[updateAPI.req.ReadTimeout(), response(manifest)])
    monkeypatch.setattr(updateAPI.req, 'get', fetch)
    assert updateAPI.fetch_artifact('beta', 'windows-x64-cli')['tag'] == json.loads(manifest)['tag']
    fetch.reset_mock()
    fetch.side_effect = updateAPI.req.ReadTimeout()
    with pytest.raises(updateAPI.req.ReadTimeout):
        updateAPI.fetch_artifact('beta', 'windows-x64-cli')
    assert fetch.call_count == 2


def test_cancel_during_manifest_timeout_prevents_retry(monkeypatch):
    cancelled = threading.Event()

    def timeout(*args, **kwargs):
        cancelled.set()
        raise updateAPI.req.ReadTimeout()

    fetch = Mock(side_effect=timeout)
    monkeypatch.setattr(updateAPI.req, 'get', fetch)
    with pytest.raises(updateAPI.olivos_booter.UpdateCancelled):
        updateAPI.fetch_artifact('beta', 'windows-x64-cli', cancelled)
    assert fetch.call_count == 1


def test_download_timeout_leaves_time_for_slow_mirror(tmp_path, monkeypatch):
    clock = Mock()
    clock.monotonic.return_value = 1
    monkeypatch.setattr(updateAPI, 'time', clock)

    def transfer(elapsed, data):
        clock.monotonic.return_value += elapsed
        yield data

    primary, mirror = response(), response()
    primary.iter_content.return_value = transfer(updateAPI.DOWNLOAD_TIMEOUT + 1, b'incomplete')
    mirror.iter_content.return_value = transfer(12 * 60, zip_bytes('OlivOS.exe'))
    monkeypatch.setattr(updateAPI.req, 'get', Mock(side_effect=[primary, mirror]))
    urls = ('https://primary.invalid/package.zip', 'https://mirror.invalid/package.zip')
    target = updateAPI.download_artifact({'platform': 'windows-x64-cli', 'urls': urls}, tmp_path)
    assert Path(target).read_bytes() == b'executable'


@pytest.mark.parametrize('platform_key, filename', [
    ('windows-x64-gui', 'OlivOS.exe'), ('windows-arm64-cli', './OlivOS.exe'),
    ('linux-x64-cli', 'OlivOS'), ('macos-arm64-cli', './OlivOS.bin'),
])
def test_wrong_or_unreachable_primary_falls_back_to_the_platform_mirror(tmp_path, monkeypatch, platform_key, filename):
    primary = 'https://primary.invalid/package.zip'
    mirror = 'https://mirror.invalid/package.zip'
    fetch = Mock(side_effect=[response(b'not a zip'), response(zip_bytes(filename))])
    monkeypatch.setattr(updateAPI.req, 'get', fetch)
    target = Path(updateAPI.download_artifact({'platform': platform_key, 'urls': (primary, mirror)}, tmp_path))
    assert target.name == Path(filename).name and target.read_bytes() == b'executable'
    assert [call.args[0] for call in fetch.call_args_list] == [primary, mirror]
    assert list(tmp_path.iterdir()) == [target]


def test_corrupt_deflate_stream_falls_back_to_platform_mirror(tmp_path, monkeypatch):
    with io.BytesIO() as stream:
        with zipfile.ZipFile(stream, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('OlivOS', b'old executable')
        corrupt = bytearray(stream.getvalue())
    # The only entry has no extra fields; mark the first deflate block as invalid.
    corrupt[30 + len('OlivOS')] |= 0b110
    fetch = Mock(side_effect=[response(corrupt), response(zip_bytes('OlivOS'))])
    monkeypatch.setattr(updateAPI.req, 'get', fetch)
    urls = ('https://primary.invalid/OlivOS-Linux.zip', 'https://mirror.invalid/OlivOS-Linux.zip')
    executable = updateAPI.download_artifact({'platform': 'linux-x64-cli', 'urls': urls}, tmp_path)
    assert Path(executable).read_bytes() == b'executable'
    assert [call.args[0] for call in fetch.call_args_list] == list(urls)


def test_http_redirect_is_never_requested_and_falls_back(monkeypatch, tmp_path):
    fetch = Mock(side_effect=[response(redirect='http://insecure.invalid/OlivOS-Linux.zip'),
                              response(zip_bytes('OlivOS'))])
    monkeypatch.setattr(updateAPI.req, 'get', fetch)
    urls = ('https://primary.invalid/OlivOS-Linux.zip', 'https://mirror.invalid/OlivOS-Linux.zip')
    updateAPI.download_artifact({'platform': 'linux-x64-cli', 'urls': urls}, tmp_path)
    assert [call.args[0] for call in fetch.call_args_list] == list(urls)
    assert all(call.kwargs['allow_redirects'] is False for call in fetch.call_args_list)


@pytest.mark.parametrize('filename', ['../outside', '/absolute', 'OlivOS.bin', 'symlink'])
def test_invalid_archive_does_not_leave_an_executable(tmp_path, monkeypatch, filename):
    from OlivOS.core.L10N import L10NDataAPI
    monkeypatch.setattr(L10NDataAPI, 'flagL10NSelection', 'en-US')
    if filename == 'symlink':
        link = zipfile.ZipInfo('OlivOS')
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        body = zip_bytes(link)
    else:
        body = zip_bytes('OlivOS', filename)
    monkeypatch.setattr(updateAPI.req, 'get', Mock(return_value=response(body)))
    with pytest.raises(ValueError, match='download locations failed'):
        updateAPI.download_artifact({'platform': 'linux-x64-cli', 'urls': ('https://example.invalid/c.zip',)}, tmp_path)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize('headers', [
    {}, {'Content-Length': 'invalid'}, {'Content-Length': '-1'}, {'Content-Length': '0'},
    {'Content-Length': '9' * 5000}, {'Content-Length': '2'}, {'Content-Length': '12'},
    {'Content-Length': '6', 'Content-Encoding': 'gzip'}, {'Content-Length': '6', 'Transfer-Encoding': 'chunked'},
])
def test_unreliable_download_size_keeps_actual_bytes(headers):
    reply = response(b'abcdef')
    reply.headers = headers
    output = bytearray()
    progress = Mock()
    updateAPI.read_update(reply, float('inf'), 12, output.extend, progress)
    assert output == b'abcdef'
    assert progress.call_args.kwargs == {'attempt': 1, 'downloaded': 6, 'total': None}


def test_download_progress_throttles_bursts_but_flushes_final_bytes(monkeypatch):
    clock = Mock()
    monkeypatch.setattr(updateAPI, 'time', clock)
    reply = response()
    reply.headers['Content-Length'] = '100'

    def chunks():
        for i in range(100):
            clock.monotonic.return_value = 10 + i // 50
            yield b'x'

    reply.iter_content.return_value = chunks()
    progress = Mock()
    updateAPI.read_update(reply, 12, 100, bytearray().extend, progress)
    assert [(call.kwargs['downloaded'], call.kwargs['total']) for call in progress.call_args_list] == [
        (1, 100), (51, 100), (100, 100),
    ]
    assert [call.kwargs.get('speed_bps') for call in progress.call_args_list] == [None, 50, 50]


@pytest.fixture
def updater(monkeypatch):
    current = {'tag': '1.0.8-beta.1', 'svn': 308, 'platform': 'linux-x64-cli'}
    control = queue.Queue()
    monkeypatch.setattr(updateAPI, '_offer', None)
    monkeypatch.setattr(updateAPI.olivos_booter, 'release_identity', lambda: current)
    monkeypatch.setattr(updateAPI.olivos_booter, 'release_channel', lambda: 'beta')
    monkeypatch.setattr(updateAPI.olivos_booter, 'runtime_info', lambda: {'update_supported': True, 'ready': True})
    monkeypatch.setattr(updateAPI.OlivOS.infoAPI, 'OlivOS_Version', '1.0.8')
    return current, control


def check(control, **request):
    updateAPI.check_update(request, control)
    message = control.get_nowait().key['data']
    control.get_nowait()  # same result addressed to the tray
    return message


def prepare(control, candidate, cancelled=None):
    updateAPI.prepare_install({'candidate_id': candidate, 'request_id': 'fixture'}, control, cancelled)
    packet = control.get_nowait()
    while packet.action == 'send':
        assert packet.key['data']['action'] == 'update_progress'
        packet = control.get_nowait()
    assert packet.action == 'update_prepare_done'
    return packet.key


def test_unsupported_check_warns_without_contacting_update_server(monkeypatch, updater):
    _, control = updater
    log = Mock()
    monkeypatch.setattr(updateAPI.olivos_booter, 'runtime_info', lambda: {'update_supported': False})
    monkeypatch.setattr(updateAPI.OlivOS.bootAPI, 'logG', log)
    monkeypatch.setattr(updateAPI.req, 'get', lambda *a, **kw: pytest.fail('contacted update server'))
    assert check(control)['status'] == 'unsupported'
    assert [call.args[0] for call in log.call_args_list] == [3]


@pytest.mark.parametrize('drop_progress', [False, True])
def test_install_progress_resets_on_mirror_and_never_blocks_preparation(tmp_path, monkeypatch, updater, drop_progress):
    current, control = updater
    urls = ('https://primary.invalid/private.zip?token=secret', 'https://mirror.invalid/private.zip')
    artifact = dict(current, tag='1.0.9-beta.1', version='1.0.9', urls=urls)
    monkeypatch.setattr(updateAPI, 'fetch_artifact', lambda *args: artifact)
    candidate = check(control)['candidate_id']
    request = {'candidate_id': candidate, 'request_id': 'install', 'started_at': 123.5}
    archive = zip_bytes('OlivOS')
    mirror = response(archive)
    mirror.headers['Content-Length'] = str(len(archive))
    monkeypatch.setattr(updateAPI.req, 'get', Mock(side_effect=[response(b'bad'), mirror]))
    monkeypatch.setattr(updateAPI.olivos_booter, 'new_update_directory', lambda: str(tmp_path))
    preflight = Mock()
    monkeypatch.setattr(updateAPI.olivos_booter, 'prepare_update', preflight)
    events = []
    put = control.put

    def deliver(packet, block):
        if packet.action == 'send':
            if packet.key['target']['type'] == 'webUI':
                events.append(packet.key['data'])
            if drop_progress:
                raise queue.Full
        else:
            put(packet, block=block)

    monkeypatch.setattr(control, 'put', deliver)
    updateAPI.prepare_install(request, control)
    assert preflight.call_args.args == (str(tmp_path / 'OlivOS'),)
    assert preflight.call_args.kwargs['request_id'] == 'install'
    done = control.get_nowait()
    assert done.action == 'update_prepare_done' and done.key['status'] == 'prepared'
    assert control.empty()
    common = {'action': 'update_progress', 'request_id': 'install', 'started_at': 123.5,
              'install_tag': '1.0.9-beta.1', 'channel': 'beta'}
    assert events == [
        dict(common, status='checking'),
        dict(common, status='downloading', attempt=1, downloaded=0, total=None),
        dict(common, status='downloading', attempt=1, downloaded=3, total=None),
        dict(common, status='extracting'),
        dict(common, status='downloading', attempt=2, downloaded=0, total=None),
        dict(common, status='downloading', attempt=2, downloaded=len(archive), total=len(archive)),
        dict(common, status='extracting'),
        dict(common, status='preparing'),
    ]


@pytest.mark.parametrize('tag, version, svn, status', [
    ('v1.0.8-beta.10', '1.0.8', 308, 'available'),
    ('1.0.8-beta.1', '1.0.8', 308, 'latest'),
    ('1.0.8-beta.1', '1.0.8', 309, 'latest'),
    ('1.0.9-beta.1', '1.0.9', 307, 'ahead'),
    ('preview-december', '1.0.9', 308, 'available'),
    ('preview-december', '1.0.8', 308, 'latest'),
    ('preview-december', '1.0.8', 309, 'available'),
    ('v99.0.0-beta.10', '1.0.7', 309, 'ahead'),
])
def test_check_orders_by_version_without_installing(monkeypatch, updater, tag, version, svn, status):
    current, control = updater
    manifest = json.loads((ROOT / 'beta.json').read_text(encoding='utf-8'))
    artifact = updateAPI.select_artifact(dict(manifest, tag=tag, version=version, svn=svn), 'beta', current['platform'])
    monkeypatch.setattr(updateAPI, 'fetch_artifact', lambda *args: artifact)
    monkeypatch.setattr(updateAPI.olivos_booter, 'new_update_directory', lambda: pytest.fail('download before consent'))
    assert check(control)['status'] == status


@pytest.mark.parametrize('installed, source, target, version, svn, status', [
    ('1.0.8-ci', 'beta', '1.0.8-beta.1', '1.0.8', 308, 'available'),
    ('1.0.8-beta.10', 'latest', '1.0.8-rc.1', '1.0.8', 308, 'available'),
    ('1.0.8-rc.1', 'beta', '1.0.8-beta.10', '1.0.8', 309, 'ahead'),
    ('1.0.8-rc.2', 'latest', 'v1.0.8-rc.10', '1.0.8', 308, 'available'),
    ('1.0.8-rc.10', 'latest', '1.0.8-rc.2', '1.0.8', 309, 'ahead'),
    ('v1.0.8-rc.10', 'latest', '1.0.8', '1.0.8', 308, 'available'),
    ('1.0.8', 'latest', '1.0.8-rc.3', '1.0.8', 309, 'ahead'),
    ('1.0.8', 'beta', '1.0.9-beta.1', '1.0.9', 308, 'available'),
    ('1.0.8-rc.1', 'latest', '1.0.7', '1.0.7', 309, 'ahead'),
    ('1.0.8', 'latest', '1.0.9', '1.0.9', 308, 'available'),
    ('1.0.8', 'latest', '1.0.8', '1.0.8', 309, 'latest'),
    ('1.0.8', 'latest', 'v1.0.8', '1.0.8', 309, 'available'),
])
def test_check_release_stages_only_break_version_ties(
        monkeypatch, updater, installed, source, target, version, svn, status):
    current, control = updater
    current['tag'] = installed
    channel = 'ci' if installed.endswith('-ci') else 'beta' if '-beta.' in installed else 'latest'
    monkeypatch.setattr(updateAPI.olivos_booter, 'release_channel', lambda: channel)
    manifest = json.loads((ROOT / (source + '.json')).read_text(encoding='utf-8'))
    artifact = updateAPI.select_artifact(dict(manifest, tag=target, version=version, svn=svn), source,
                                         current['platform'])
    monkeypatch.setattr(updateAPI, 'fetch_artifact', lambda *args: artifact)
    result = check(control, channel=source)
    assert result['status'] == status and result['current_tag'] == installed
    assert result.get('install_tag') == (target if status == 'available' else None)


def test_channel_is_saved_and_stable_does_not_downgrade(monkeypatch, updater):
    current, control = updater
    current['tag'] = '1.0.9-beta.1'
    monkeypatch.setattr(updateAPI.OlivOS.infoAPI, 'OlivOS_Version', '1.0.9')
    fetch = Mock(return_value=dict(current, tag='v1.0.8', version='1.0.8'))
    monkeypatch.setattr(updateAPI, 'fetch_artifact', fetch)
    assert updateAPI.update_settings()['channel'] == 'beta'
    report = check(control, channel='latest')
    assert report['status'] == 'ahead' and 'candidate_id' not in report
    assert updateAPI.update_settings()['channel'] == 'latest'
    fetch.assert_called_once_with('latest', 'linux-x64-cli')


def test_unwritable_settings_keep_previous_channel(monkeypatch, updater):
    _, control = updater
    updateAPI.save_channel('beta')

    def denied(*args):
        raise PermissionError('fixture')

    monkeypatch.setattr(updateAPI.os, 'replace', denied)
    monkeypatch.setattr(updateAPI, 'fetch_artifact', lambda *args: pytest.fail('checked an unsaved channel'))
    report = check(control, channel='latest')
    assert report['status'] == 'settings_error' and report['error']
    assert updateAPI.update_settings()['channel'] == 'beta'


def test_broken_channel_config_does_not_fall_through_to_default_source(monkeypatch, updater):
    _, control = updater
    updateAPI.save_channel('beta')
    path = Path('conf/update.json')
    path.write_text('{"channel": []}', encoding='utf-8')
    monkeypatch.setattr(updateAPI, 'fetch_artifact', lambda *args: pytest.fail('used fallback source'))
    assert check(control)['status'] == 'settings_error'
    assert json.loads(path.read_text(encoding='utf-8')) == {'channel': []}


@pytest.mark.parametrize('transient_error', [False, True])
def test_later_check_does_not_invalidate_an_unchanged_confirmation(tmp_path, transient_error, monkeypatch, updater):
    current, control = updater
    artifact = dict(current, tag='1.0.8-beta.2', version='1.0.8')
    recheck = ValueError('fixture unavailable') if transient_error else artifact
    monkeypatch.setattr(updateAPI, 'fetch_artifact', Mock(side_effect=[artifact, recheck, artifact]))
    monkeypatch.setattr(updateAPI.olivos_booter, 'new_update_directory', lambda: str(tmp_path))
    monkeypatch.setattr(updateAPI, 'download_artifact', lambda *args: 'candidate')
    monkeypatch.setattr(updateAPI.olivos_booter, 'prepare_update', lambda *args, **kwargs: None)
    web_confirmation = check(control, request_id='web')['candidate_id']
    check(control, source='tray')
    result = prepare(control, web_confirmation)
    assert (result['status'], result['install_tag']) == ('prepared', '1.0.8-beta.2')


@pytest.mark.parametrize('change', ['channel', 'artifact', 'version', 'expired'])
def test_confirmation_rejects_a_stale_offer(change, monkeypatch, updater):
    current, control = updater
    artifact = dict(current, tag='1.0.9-beta.1', version='1.0.9')
    monkeypatch.setattr(updateAPI, 'fetch_artifact', lambda *args: artifact)
    offer = check(control)
    if change == 'channel':
        updateAPI.save_channel('latest')
    elif change == 'artifact':
        artifact = dict(artifact, tag='1.0.10-beta.1')
    elif change == 'version':
        artifact = dict(artifact, version='1.0.10')
    else:
        monkeypatch.setattr(updateAPI.time, 'monotonic', lambda: float('inf'))
    monkeypatch.setattr(updateAPI.olivos_booter, 'new_update_directory', lambda: pytest.fail('accepted stale offer'))
    assert prepare(control, offer['candidate_id'])['status'] == 'stale'


@pytest.mark.parametrize('channel, tag, version, svn, status', [
    ('latest', 'v1.0.8', '1.0.8', 308, 'available'),
    ('beta', 'preview-1', '1.0.8', 308, 'available'),
    ('latest', 'release-7', '1.0.7', 308, 'ahead'),
    ('latest', '1.0.9', '1.0.9', 307, 'ahead'),
])
def test_ci_binary_can_upgrade_without_allowing_downgrades(monkeypatch, updater, channel, tag, version, svn, status):
    current, control = updater
    current['tag'] = '1.0.8-ci'
    monkeypatch.setattr(updateAPI.olivos_booter, 'release_channel', lambda: 'ci')
    fetch = Mock(return_value=dict(current, tag=tag, version=version, svn=svn))
    monkeypatch.setattr(updateAPI, 'fetch_artifact', fetch)
    assert updateAPI.update_settings()['channel'] == 'latest'
    result = check(control, channel=channel)
    assert result['status'] == status and result['current_tag'] == '1.0.8-ci'
    assert result.get('install_tag') == (tag if status == 'available' else None)
    fetch.assert_called_once_with(channel, current['platform'])


def test_update_source_cannot_offer_ci_artifact(monkeypatch):
    import OlivOS
    monkeypatch.setattr(OlivOS.L10NDataAPI, 'flagL10NSelection', 'en-US')
    manifest = json.loads((ROOT / 'latest.json').read_text(encoding='utf-8'))
    manifest['tag'] = manifest['version'] + '-ci'
    with pytest.raises(ValueError, match='invalid release tag'):
        updateAPI.select_artifact(manifest, 'latest', 'windows-x64-gui')


def test_managed_install_while_core_initializes_does_not_consume_offer(monkeypatch, updater):
    current, control = updater
    monkeypatch.setattr(updateAPI, 'fetch_artifact', lambda *args: dict(current, tag='1.0.8-beta.2', version='1.0.8'))
    offer = check(control)['candidate_id']
    runtime = {'update_supported': True, 'ready': False}
    monkeypatch.setattr(updateAPI.olivos_booter, 'runtime_info', lambda: runtime)
    with pytest.MonkeyPatch.context() as blocked:
        blocked.setattr(updateAPI.olivos_booter, 'new_update_directory',
                        lambda: pytest.fail('started while initializing'))
        assert prepare(control, offer)['status'] == 'initializing'
    runtime['ready'] = True
    assert check(control)['candidate_id'] == offer


def test_cancelled_windows_prompt_does_not_request_shutdown(tmp_path, monkeypatch, updater):
    current, control = updater
    monkeypatch.setattr(updateAPI, 'fetch_artifact', lambda *args: dict(current, tag='1.0.8-beta.2', version='1.0.8'))
    offer = check(control)['candidate_id']
    monkeypatch.setattr(updateAPI.olivos_booter, 'new_update_directory', lambda: str(tmp_path))
    monkeypatch.setattr(updateAPI, 'download_artifact', lambda *args: 'candidate')

    def cancel(candidate, request_id, on_elevation, cancelled):
        on_elevation()
        raise updateAPI.olivos_booter.UpdateCancelled('cancelled')

    monkeypatch.setattr(updateAPI.olivos_booter, 'prepare_update', cancel)
    assert prepare(control, offer)['status'] == 'uac_cancelled'
    assert check(control)['status'] == 'available'


def test_install_reports_permission_denial_before_download(monkeypatch, updater):
    current, control = updater
    monkeypatch.setattr(updateAPI, 'fetch_artifact', lambda *args: dict(current, tag='1.0.8-beta.2', version='1.0.8'))
    offer = check(control)['candidate_id']
    monkeypatch.setattr(updateAPI.olivos_booter, 'new_update_directory',
                        Mock(side_effect=updateAPI.olivos_booter.UpdatePermissionError('denied')))
    assert prepare(control, offer)['status'] == 'permission_denied'


@pytest.mark.parametrize('phase', ['reading', 'extracting', 'authorizing'])
def test_user_stop_interrupts_install_without_retry_or_error(tmp_path, monkeypatch, updater, phase):
    current, control = updater
    urls = ('https://primary.invalid/OlivOS-Linux.zip', 'https://mirror.invalid/OlivOS-Linux.zip')
    artifact = dict(current, tag='1.0.9-beta.1', version='1.0.9', urls=urls)
    monkeypatch.setattr(updateAPI, 'fetch_artifact', lambda *args: artifact)
    offer = check(control)['candidate_id']
    cancelled = threading.Event()
    stage = tmp_path / 'stage'
    stage.mkdir()
    monkeypatch.setattr(updateAPI.olivos_booter, 'new_update_directory', lambda: str(stage))
    log = Mock()
    monkeypatch.setattr(updateAPI.OlivOS.bootAPI, 'logG', log)
    reply = response(zip_bytes('OlivOS'))
    fetch = Mock(return_value=reply)
    monkeypatch.setattr(updateAPI.req, 'get', fetch)

    def preflight(candidate, request_id, on_elevation, cancelled):
        assert phase == 'authorizing'
        on_elevation()
        cancelled.set()
        raise updateAPI.olivos_booter.UpdateCancelled('stopped')

    monkeypatch.setattr(updateAPI.olivos_booter, 'prepare_update', preflight)
    if phase == 'reading':
        reader, writer = socket.socketpair()
        with reader, writer, reader.makefile('rb') as stream:
            reader.settimeout(2)
            reply.raw.connection.sock = reader

            def chunks():
                yield b'partial'
                cancelled.set()
                try:
                    stream.read(1)
                except socket.timeout:
                    pytest.fail('stop did not interrupt the pending read')
                yield b'late chunk'
                pytest.fail('read another chunk after cancellation')

            reply.iter_content.return_value = chunks()
            result = prepare(control, offer, cancelled)
    else:
        if phase == 'extracting':
            read = zipfile.ZipExtFile.read

            def interrupt(source, size):
                assert not cancelled.is_set(), 'kept extracting after cancellation'
                cancelled.set()
                return read(source, size)

            monkeypatch.setattr(zipfile.ZipExtFile, 'read', interrupt)
        result = prepare(control, offer, cancelled)
    assert result['status'] == 'cancelled' and cancelled.is_set()
    assert fetch.call_count == 1
    if phase != 'authorizing':
        assert not stage.exists()
    log.assert_not_called()


def test_stop_after_download_discards_stage_without_executing_candidate(tmp_path, monkeypatch, updater):
    current, control = updater
    monkeypatch.setattr(updateAPI, 'fetch_artifact', lambda *args: dict(current, tag='1.0.8-beta.2', version='1.0.8'))
    offer = check(control)['candidate_id']
    cancelled = threading.Event()
    stage = tmp_path / 'stage'
    stage.mkdir()
    monkeypatch.setattr(updateAPI.olivos_booter, 'new_update_directory', lambda: str(stage))
    preflight = Mock(side_effect=AssertionError('started candidate'))
    monkeypatch.setattr(updateAPI.olivos_booter, 'prepare_update', preflight)

    def download(artifact, directory, progress, cancelled):
        candidate = Path(directory) / 'OlivOS'
        candidate.write_bytes(b'candidate')
        cancelled.set()
        return str(candidate)

    monkeypatch.setattr(updateAPI, 'download_artifact', download)
    assert prepare(control, offer, cancelled)['status'] == 'cancelled'
    preflight.assert_not_called()
    assert not stage.exists()


def test_unpublished_update_reports_both_http_failures_and_keeps_old_core(tmp_path, monkeypatch, updater):
    current, control = updater
    urls = ('https://primary.invalid/OlivOS-Linux.zip?private=fixture', 'https://mirror.invalid/OlivOS-Linux.zip')
    artifact = dict(current, tag='release-new', version='1.0.9', urls=urls)
    monkeypatch.setattr(updateAPI, 'fetch_artifact', lambda *args: artifact)

    def not_found(url, **kwargs):
        reply = response()
        failure = updateAPI.req.Response()
        failure.status_code = 404
        failure.url = url
        reply.raise_for_status = failure.raise_for_status
        return reply

    monkeypatch.setattr(updateAPI.req, 'get', not_found)
    stage = tmp_path / 'stage'
    stage.mkdir()
    monkeypatch.setattr(updateAPI.olivos_booter, 'new_update_directory', lambda: str(stage))
    preflight = Mock(side_effect=AssertionError('started candidate'))
    monkeypatch.setattr(updateAPI.olivos_booter, 'prepare_update', preflight)
    log = Mock()
    monkeypatch.setattr(updateAPI.OlivOS.bootAPI, 'logG', log)

    offer = check(control)
    assert prepare(control, offer['candidate_id'])['status'] == 'download_failed'
    detail = log.call_args.args[1]
    assert 'primary.invalid: HTTP 404; mirror.invalid: HTTP 404' in detail
    assert 'private=fixture' not in detail
    preflight.assert_not_called()
    assert not stage.exists()
