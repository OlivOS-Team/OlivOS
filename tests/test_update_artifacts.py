import hashlib
import io
import zipfile
from pathlib import Path
from unittest.mock import Mock

import pytest

from OlivOS.core.web import updateAPI


def build(**extra):
    return dict(protocol=1, os='Windows', arch='x86_64', variant='cli', packager='pyinstaller',
                python_implementation='CPython', python_version='3.11', debug=False,
                layout='onefile', version='1.0.8', svn=308, **extra)


def artifact():
    return {'build': build(), 'path': 'https://example.test/OlivOS.zip', 'sha256': 'a' * 64,
            'executable': 'OlivOS.exe', 'executable_sha256': 'b' * 64}


def test_artifact_selection_requires_full_build_identity():
    candidate = artifact()
    source = {'version': {'OlivOS': {'artifacts': [candidate]}}}
    assert updateAPI.select_artifact(source, build()) is candidate
    other = build()
    other['arch'] = 'arm64'
    assert updateAPI.select_artifact(source, other) is None
    other = build()
    other['variant'] = 'gui'
    assert updateAPI.select_artifact(source, other) is None
    candidate['build']['svn'] = 306
    assert updateAPI.select_artifact(source, build()) is candidate


def test_legacy_bit_only_index_is_not_used_for_cli_or_arm():
    source = {'version': {'OlivOS': {'64bit': {'svn': 999, 'path': 'https://example.test/gui.zip'}}}}
    assert updateAPI.select_artifact(source, build()) is None


@pytest.mark.parametrize('field,value', [
    ('sha256', ''), ('path', 'http://example.test/app.zip'),
    ('executable', '../OlivOS.exe'), ('executable_sha256', 'not-a-hash'),
])
def test_executable_metadata_requires_trusted_integrity(field, value):
    candidate = artifact()
    candidate[field] = value
    with pytest.raises(ValueError):
        updateAPI.validate_artifact(candidate)


@pytest.mark.parametrize('executable', ['OlivOS.exe', './OlivOS.exe'])
def test_download_extracts_only_selected_executable_and_checks_hash(tmp_path, monkeypatch, executable):
    data = b'validated executable'
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as archive:
        archive.writestr(executable, data)
        archive.writestr('../do-not-write', b'foreign data')
    body = stream.getvalue()
    response = Mock()
    response.url = 'https://example.test/app.zip'
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    response.iter_content.return_value = [body]
    monkeypatch.setattr(updateAPI.req, 'get', lambda *args, **kwargs: response)
    candidate = artifact()
    candidate['sha256'] = hashlib.sha256(body).hexdigest()
    candidate['executable_sha256'] = hashlib.sha256(data).hexdigest()
    path = updateAPI.download_artifact(candidate, tmp_path)
    assert Path(path).read_bytes() == data
    assert not (tmp_path.parent / 'do-not-write').exists()


def test_failed_download_does_not_start_update_booter(tmp_path, monkeypatch):
    response = Mock()
    response.url = 'https://example.test/app.zip'
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    response.iter_content.return_value = [b'damaged']
    monkeypatch.setattr(updateAPI.req, 'get', lambda *args, **kwargs: response)
    with pytest.raises(ValueError):
        updateAPI.download_artifact(artifact(), tmp_path)
