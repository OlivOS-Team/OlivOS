import io
import stat
import zipfile
from pathlib import Path
from unittest.mock import Mock

import pytest

from OlivOS.core.web import updateAPI


def artifact():
    return {'svn': 308, 'version': '1.0.8', 'path': 'https://example.test/OlivOS.zip'}


def test_legacy_update_index_is_used_without_extra_metadata():
    candidate = artifact()
    source = {'version': {'OlivOS': {'64bit': candidate}}}
    assert updateAPI.select_artifact(source, '64bit') is candidate


@pytest.mark.parametrize('source', [None, {}, {'version': {'OlivOS': {}}}])
def test_invalid_update_index_is_reported(source):
    with pytest.raises(ValueError, match='update index'):
        updateAPI.select_artifact(source, '64bit')


@pytest.mark.parametrize('value', [None, True, '308'])
def test_update_version_must_be_integer(value):
    candidate = dict(artifact(), svn=value)
    with pytest.raises(ValueError, match='update version'):
        updateAPI.select_artifact({'version': {'OlivOS': {'64bit': candidate}}}, '64bit')


@pytest.mark.parametrize('path', ['', 'http://example.test/app.zip', 'https://user:password@example.test/app.zip'])
def test_update_transport_rejects_invalid_url(path):
    with pytest.raises(ValueError, match='update URL'):
        updateAPI.validate_artifact(dict(artifact(), path=path))


@pytest.mark.parametrize('system,executable', [
    ('Windows', 'OlivOS.exe'), ('Windows', './OlivOS.exe'), ('Windows', 'OlivOS_debug.exe'),
    ('Linux', 'OlivOS'), ('Darwin', './OlivOS.bin'),
])
def test_download_extracts_only_executable_without_extra_metadata(tmp_path, monkeypatch, system, executable):
    data = b'fixture executable'
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as archive:
        archive.writestr(executable, data)
        archive.writestr('../do-not-write', b'foreign data')
    response = Mock()
    response.url = 'https://example.test/app.zip'
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    response.iter_content.return_value = [stream.getvalue()]
    monkeypatch.setattr(updateAPI.req, 'get', lambda *args, **kwargs: response)
    monkeypatch.setattr(updateAPI.platform, 'system', lambda: system)
    path = updateAPI.download_artifact(artifact(), tmp_path)
    assert Path(path).read_bytes() == data
    assert not (tmp_path.parent / 'do-not-write').exists()


def test_download_rejects_executable_symlink(tmp_path, monkeypatch):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as archive:
        entry = zipfile.ZipInfo('OlivOS.exe')
        entry.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(entry, 'foreign')
    response = Mock()
    response.url = 'https://example.test/app.zip'
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    response.iter_content.return_value = [stream.getvalue()]
    monkeypatch.setattr(updateAPI.req, 'get', lambda *args, **kwargs: response)
    monkeypatch.setattr(updateAPI.platform, 'system', lambda: 'Windows')
    with pytest.raises(ValueError, match='symbolic link'):
        updateAPI.download_artifact(artifact(), tmp_path)


def test_invalid_download_does_not_start_update_booter(tmp_path, monkeypatch):
    response = Mock()
    response.url = 'https://example.test/app.zip'
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    response.iter_content.return_value = [b'not a zip archive']
    monkeypatch.setattr(updateAPI.req, 'get', lambda *args, **kwargs: response)
    with pytest.raises(zipfile.BadZipFile):
        updateAPI.download_artifact(artifact(), tmp_path)
