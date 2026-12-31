import pytest

from tools.release import resolve_publish_version as rpv


@pytest.mark.parametrize('project_version,tag,expected', [
    ('1.1.0', '1.1.0', '1.1.0'),
    ('1.1.0', '1.1.0-beta.1', '1.1.0b1'),
    ('1.1.0', '1.1.0-rc.1', '1.1.0rc1'),
    ('1.1.0b1', '1.1.0-beta.1', '1.1.0b1'),
])
def test_resolve_publish_version_maps_tag_to_pep440(project_version, tag, expected):
    assert rpv.resolve_publish_version(project_version, tag, 'pypi') == expected


def test_resolve_publish_version_rejects_mismatched_release_tag():
    with pytest.raises(ValueError):
        rpv.resolve_publish_version('1.1.0', '1.0.9-beta.1', 'pypi')


def test_resolve_publish_version_requires_tag_for_pypi():
    with pytest.raises(ValueError):
        rpv.resolve_publish_version('1.1.0', '', 'pypi')
    assert rpv.resolve_publish_version('1.1.0', '', 'testpypi') == '1.1.0'


def test_resolve_publish_version_rejects_invalid_tag():
    with pytest.raises(ValueError):
        rpv.resolve_publish_version('1.1.0', 'not-a-version', 'pypi')


def test_write_project_version_only_rewrites_project_section(tmp_path):
    path = tmp_path / 'pyproject.toml'
    path.write_text(
        '[build-system]\n'
        'requires = ["setuptools>=77"]\n'
        '\n'
        '[project]\n'
        'name = "olivos"\n'
        'version = "1.1.0"\n'
        '\n'
        '[tool.example]\n'
        'version = "9.9.9"\n',
        encoding='utf-8',
    )
    rpv.write_project_version(path, '1.1.0b1')
    text = path.read_text(encoding='utf-8')
    assert 'version = "1.1.0b1"' in text
    assert 'version = "9.9.9"' in text
    assert rpv.read_project_version(path) == '1.1.0b1'


def test_main_applies_prerelease_tag_to_pyproject(tmp_path):
    path = tmp_path / 'pyproject.toml'
    path.write_text('[project]\nname = "olivos"\nversion = "1.1.0"\n', encoding='utf-8')
    assert rpv.main(['--pyproject', str(path), '--tag', '1.1.0-beta.1', '--target', 'pypi', '--apply']) == 0
    assert rpv.read_project_version(path) == '1.1.0b1'


def test_main_rejects_pypi_dispatch_without_tag(tmp_path):
    path = tmp_path / 'pyproject.toml'
    path.write_text('[project]\nname = "olivos"\nversion = "1.1.0"\n', encoding='utf-8')
    assert rpv.main(['--pyproject', str(path), '--tag', '', '--target', 'pypi', '--apply']) == 1
    assert rpv.read_project_version(path) == '1.1.0'
