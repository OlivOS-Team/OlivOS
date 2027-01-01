"""Plugin theme library install/update/uninstall API and bundle merge tests."""

import json
import os
import queue
from pathlib import Path
from types import SimpleNamespace

import pytest

import OlivOS
from OlivOS.webUI import themeAPI, themeBundleAPI
from webui_test_support import make_host


@pytest.fixture(autouse=True)
def english_messages(monkeypatch):
    monkeypatch.setattr(OlivOS.L10NDataAPI, 'flagL10NSelection', 'en-US')


def manifest(theme_id='demo-theme', **overrides):
    data = {
        'id': theme_id,
        'apiVersion': 1,
        'order': 200,
        'scheme': 'both',
        'name': {'zh-CN': '演示主题', 'en-US': 'Demo Theme'},
        'description': {'zh-CN': '演示用主题', 'en-US': 'A demo theme'},
        'tokens': {
            'shared': {'--radius-panel': '6px'},
            'light': {'--bg': '#ffffff'},
            'dark': {'--bg': '#111111'},
        },
        'preview': {
            'tokens': {'--preview-bg': '#ffffff'},
            'dark': {'--preview-bg': '#111111'},
        },
    }
    data.update(overrides)
    return data


def write_theme_source(directory, theme_id='demo-theme',
                       css="[data-theme-id='demo-theme'] .panel { --x: 1; }",
                       behavior='', **overrides):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / 'theme.json').write_text(
        json.dumps(manifest(theme_id, **overrides), ensure_ascii=False), encoding='utf-8')
    if css is not None:
        (directory / 'theme.css').write_text(css, encoding='utf-8')
    if behavior:
        (directory / 'theme.js').write_text(behavior, encoding='utf-8')
    return directory


class FakeProc:
    def __init__(self):
        self.events = []

    def sendControlEvent(self, action, data):
        self.events.append((action, data))


def plugin_event(namespace='MyPlugin', name='My Plugin'):
    return SimpleNamespace(plugin_info={'namespace': namespace, 'name': name})


def test_builtin_theme_ids_match_expected():
    assert themeBundleAPI.builtin_theme_ids() == (
        'classic',
        'olivos-avant-garde',
        'fluent',
        'olivos-tech',
        'olivos-neo-brutalism',
        'dashboard',
        'console',
        'dense-ai',
        'dense-ai-plus',
        'tactical-terminal',
        'prts',
        'metro',
        'golden-strawberry',
        'delicious-fruit',
        'lanota',
    )


def test_install_directory_writes_library_metadata_and_notifies(tmp_path):
    source = write_theme_source(
        tmp_path / 'src' / 'demo-theme',
        version='1.2.0',
        behavior="window.OlivOSThemeBehaviors['demo-theme'] = { mount() {} };",
    )
    proc = FakeProc()
    result = themeAPI.install(source, plugin_event=plugin_event(), proc=proc)
    assert result == {
        'theme_id': 'demo-theme',
        'status': 'installed',
        'namespace': 'MyPlugin',
        'apiVersion': 1,
        'version': '1.2.0',
    }
    library = Path.cwd() / 'themes' / 'demo-theme'
    assert (library / 'theme.json').is_file()
    assert (library / 'theme.css').read_text(encoding='utf-8') == "[data-theme-id='demo-theme'] .panel { --x: 1; }"
    assert 'OlivOSThemeBehaviors' in (library / 'theme.js').read_text(encoding='utf-8')
    meta = json.loads((library / 'install.json').read_text(encoding='utf-8'))
    assert meta['source'] == {'namespace': 'MyPlugin', 'name': 'My Plugin'}
    assert meta['apiVersion'] == 1
    assert meta['theme_version'] == '1.2.0'
    assert meta['installed_at'] and meta['updated_at']
    assert proc.events == [(
        'send',
        {
            'target': {'type': 'webUI'},
            'data': {
                'action': 'themes_changed',
                'data': {'operation': 'installed', 'theme_id': 'demo-theme', 'namespace': 'MyPlugin'},
            },
        },
    )]
    listed = themeAPI.list('MyPlugin')
    assert [entry['theme_id'] for entry in listed] == ['demo-theme']
    assert listed[0]['origin'] == 'plugin'
    assert listed[0]['source'] == {'namespace': 'MyPlugin', 'name': 'My Plugin'}
    assert listed[0]['version'] == '1.2.0'
    assert themeAPI.list('OtherPlugin') == []
    assert themeAPI.get('demo-theme')['theme_id'] == 'demo-theme'


def test_install_requires_namespace(monkeypatch):
    source = write_theme_source(Path.cwd() / 'src' / 'demo-theme')
    with pytest.raises(themeAPI.ThemeAPIError, match='namespace'):
        themeAPI.install(source)


def test_install_from_package_dictionary():
    package = {
        'manifest': manifest('dict-theme'),
        'css': "[data-theme-id='dict-theme'] .panel { color: red; }",
        'behavior': "window.OlivOSThemeBehaviors['dict-theme'] = { mount() {} };",
    }
    result = themeAPI.install(package, namespace='DictPlugin')
    assert result['theme_id'] == 'dict-theme' and result['status'] == 'installed'
    library = Path.cwd() / 'themes' / 'dict-theme'
    assert (library / 'theme.css').is_file()
    assert (library / 'theme.js').is_file()
    meta = json.loads((library / 'install.json').read_text(encoding='utf-8'))
    assert meta['source']['namespace'] == 'DictPlugin'
    assert meta['source']['name'] == 'DictPlugin'


@pytest.mark.parametrize('overrides', [
    {'id': 'Bad_ID'},
    {'id': 'classic'},
    {'apiVersion': 2},
    {'apiVersion': None},
    {'order': '10'},
    {'scheme': 'auto'},
    {'name': {}},
    {'description': {'zh-CN': ''}},
    {'tokens': {'shared': {'--bad': 'url(https://example.invalid/x.png)'}}},
    {'preview': {'tokens': {'bad-name': '#fff'}}},
    {'version': ''},
    {'min_olivos_svn': -1},
    {'min_olivos_svn': 10, 'max_olivos_svn': 5},
])
def test_install_validation_rejects_bad_manifest(overrides):
    theme_id = overrides.get('id', 'demo-theme')
    source = {
        'manifest': manifest(theme_id, **{k: v for k, v in overrides.items() if k != 'id'}),
        'css': '',
        'behavior': '',
    }
    with pytest.raises(themeAPI.ThemeAPIError):
        themeAPI.install(source, namespace='MyPlugin')
    assert not (Path.cwd() / 'themes' / str(theme_id)).exists()


def test_install_rejects_incompatible_svn():
    source = write_theme_source(Path.cwd() / 'src' / 'future-theme', 'future-theme',
                                min_olivos_svn=10 ** 6)
    with pytest.raises(themeAPI.ThemeAPIError, match='compatible'):
        themeAPI.install(source, namespace='MyPlugin')


def test_install_rejects_user_placed_theme_and_plugin_cannot_uninstall_it(tmp_path):
    manual = Path.cwd() / 'themes' / 'manual-theme'
    write_theme_source(manual, 'manual-theme')
    with pytest.raises(themeAPI.ThemeAPIError, match='not managed by a plugin'):
        themeAPI.install(write_theme_source(tmp_path / 'src' / 'manual-theme', 'manual-theme'),
                         namespace='MyPlugin')
    assert (manual / 'theme.json').is_file()
    with pytest.raises(themeAPI.ThemeAPIError, match='cannot be uninstalled'):
        themeAPI.uninstall('manual-theme', namespace='MyPlugin')
    assert manual.is_dir()
    listed = themeAPI.list()
    assert [(entry['theme_id'], entry['origin']) for entry in listed] == [('manual-theme', 'user')]
    assert themeAPI.uninstall('manual-theme', force=True) == {
        'theme_id': 'manual-theme', 'status': 'uninstalled'}
    assert not manual.exists()


def test_cross_plugin_conflict_and_update_rules(tmp_path):
    first = write_theme_source(tmp_path / 'src' / 'first' / 'demo-theme',
                               css="[data-theme-id='demo-theme'] .panel { color: red; }")
    second = write_theme_source(tmp_path / 'src' / 'second' / 'demo-theme',
                                css="[data-theme-id='demo-theme'] .panel { color: blue; }")
    assert themeAPI.install(first, namespace='PluginA')['status'] == 'installed'
    with pytest.raises(themeAPI.ThemeAPIError, match='another plugin'):
        themeAPI.install(second, namespace='PluginB')
    with pytest.raises(themeAPI.ThemeAPIError, match='already installed'):
        themeAPI.install(first, namespace='PluginA', replace=False)
    with pytest.raises(themeAPI.ThemeAPIError, match='another plugin'):
        themeAPI.update(second, namespace='PluginB')
    updated = themeAPI.update(second, namespace='PluginA')
    assert updated['status'] == 'updated'
    assert 'blue' in (Path.cwd() / 'themes' / 'demo-theme' / 'theme.css').read_text(encoding='utf-8')
    with pytest.raises(themeAPI.ThemeAPIError, match='another plugin'):
        themeAPI.uninstall('demo-theme', namespace='PluginB')
    assert themeAPI.uninstall('demo-theme', namespace='PluginA')['status'] == 'uninstalled'
    assert not (Path.cwd() / 'themes' / 'demo-theme').exists()
    with pytest.raises(themeAPI.ThemeAPIError, match='not installed'):
        themeAPI.update(first, namespace='PluginA')


def test_update_validation_failure_keeps_previous_version(tmp_path):
    source = write_theme_source(tmp_path / 'src' / 'good' / 'demo-theme',
                                css="[data-theme-id='demo-theme'] .panel { color: green; }")
    themeAPI.install(source, namespace='MyPlugin')
    bad = {
        'manifest': manifest('demo-theme', tokens={'shared': {'--x': 'url(https://example.invalid/x)'}}),
        'css': 'broken',
        'behavior': '',
    }
    with pytest.raises(themeAPI.ThemeAPIError):
        themeAPI.update(bad, namespace='MyPlugin')
    target = Path.cwd() / 'themes' / 'demo-theme'
    assert 'green' in (target / 'theme.css').read_text(encoding='utf-8')
    meta = json.loads((target / 'install.json').read_text(encoding='utf-8'))
    assert meta['source']['namespace'] == 'MyPlugin'


def test_uninstall_builtin_and_missing_theme_rejected():
    with pytest.raises(themeAPI.ThemeAPIError, match='built-in'):
        themeAPI.uninstall('classic', force=True)
    with pytest.raises(themeAPI.ThemeAPIError, match='built-in'):
        themeAPI.uninstall('classic', namespace='MyPlugin')
    with pytest.raises(themeAPI.ThemeAPIError, match='not installed'):
        themeAPI.uninstall('missing-theme', namespace='MyPlugin')
    assert themeAPI.uninstall('missing-theme', force=True) == {
        'theme_id': 'missing-theme', 'status': 'uninstalled'}


def test_proc_theme_wrapper_notifies_and_delegates():
    proc = FakeProc()
    wrapper = themeAPI.ProcThemeAPI(proc)
    result = wrapper.install({'manifest': manifest('wrap-theme'), 'css': '', 'behavior': ''},
                             namespace='WrapPlugin')
    assert result['status'] == 'installed'
    assert proc.events[0][0] == 'send'
    assert proc.events[0][1]['data']['action'] == 'themes_changed'
    assert proc.events[0][1]['data']['data']['operation'] == 'installed'
    assert [entry['theme_id'] for entry in wrapper.list('WrapPlugin')] == ['wrap-theme']
    assert wrapper.get('wrap-theme')['origin'] == 'plugin'
    updated = wrapper.update({'manifest': manifest('wrap-theme', version='2'), 'css': '', 'behavior': ''},
                             namespace='WrapPlugin')
    assert updated['status'] == 'updated'
    assert proc.events[-1][1]['data']['data']['operation'] == 'updated'
    assert wrapper.uninstall('wrap-theme', namespace='WrapPlugin')['status'] == 'uninstalled'
    assert proc.events[-1][1]['data']['data']['operation'] == 'uninstall'


def test_library_merge_renders_after_builtin_and_skips_invalid():
    builtin = themeBundleAPI.render_bundles()
    assert themeBundleAPI.render_bundles_with_library() == builtin

    themeAPI.install({
        'manifest': manifest('plugin-theme', order=210),
        'css': "[data-theme-id='plugin-theme'] .panel { color: teal; }",
        'behavior': "window.OlivOSThemeBehaviors['plugin-theme'] = { mount() {} };",
    }, namespace='MyPlugin')
    write_theme_source(Path.cwd() / 'themes' / 'user-theme', 'user-theme', order=190,
                       css="[data-theme-id='user-theme'] .panel { color: purple; }")
    broken = Path.cwd() / 'themes' / 'broken-theme'
    broken.mkdir(parents=True, exist_ok=True)
    (broken / 'theme.json').write_text('{"id": "broken-theme"}', encoding='utf-8')

    errors = []
    loaded = themeBundleAPI.load_library_themes(errors=errors)
    assert [theme['id'] for theme, _css, _behavior in loaded] == ['user-theme', 'plugin-theme']
    assert loaded[0][0]['origin'] == 'user'
    assert loaded[1][0]['origin'] == 'plugin'
    assert loaded[1][0]['source'] == {'namespace': 'MyPlugin', 'name': 'MyPlugin'}
    assert any(entry[0] == 'broken-theme' for entry in errors)

    data, css, behaviors = themeBundleAPI.render_bundles_with_library(
        themeBundleAPI.render_bundles(), errors=errors)
    assert data.index('theme:classic') < data.index('theme:user-theme') < data.index('theme:plugin-theme')
    assert '"origin": "plugin"' in data and '"origin": "user"' in data
    assert 'theme:broken-theme' not in data
    assert 'theme:user-theme' in css and 'theme:plugin-theme' in css
    assert 'OlivOSThemeBehaviors' in behaviors and 'theme:plugin-theme' in behaviors


def test_library_signature_changes_with_library_content():
    assert themeBundleAPI.library_signature() == ()
    themeBundleAPI.ensure_library()
    assert themeBundleAPI.library_signature() == ()
    themeAPI.install({'manifest': manifest('sig-theme'), 'css': '', 'behavior': ''}, namespace='SigPlugin')
    first = themeBundleAPI.library_signature()
    assert first
    themeAPI.update({'manifest': manifest('sig-theme', version='2'), 'css': '.x{}', 'behavior': ''},
                    namespace='SigPlugin')
    second = themeBundleAPI.library_signature()
    assert second != first
    themeAPI.uninstall('sig-theme', namespace='SigPlugin')
    assert themeBundleAPI.library_signature() == ()


def test_ensure_library_creates_missing_directory():
    library = Path.cwd() / 'themes'
    assert not library.exists()
    themeBundleAPI.ensure_library()
    assert library.is_dir()
    assert themeBundleAPI.library_signature() == ()


def create_dir_link(link, target):
    if os.name == 'nt':
        import _winapi
        _winapi.CreateJunction(str(Path(target).resolve()), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


def create_asset_link(link, secret, outside_dir):
    if os.name == 'nt':
        outside_dir.mkdir(parents=True, exist_ok=True)
        import _winapi
        _winapi.CreateJunction(str(outside_dir.resolve()), str(link))
    else:
        link.symlink_to(secret)


def test_linked_library_entries_are_rejected(tmp_path):
    outside = write_theme_source(tmp_path / 'outside' / 'linked-theme', 'linked-theme')
    themes = Path.cwd() / 'themes'
    themes.mkdir(parents=True, exist_ok=True)
    create_dir_link(themes / 'linked-theme', outside)
    real = write_theme_source(themes / 'asset-theme', 'asset-theme', css=None)
    secret = tmp_path / 'secret.css'
    secret.write_text("[data-theme-id='asset-theme'] .panel { color: red; }", encoding='utf-8')
    create_asset_link(real / 'theme.css', secret, tmp_path / 'outside-css')
    errors = []
    assert themeBundleAPI.load_library_themes(errors=errors) == []
    assert len(errors) == 2
    assert all('symlink' in reason for _name, reason in errors)
    assert themeAPI.list() == []
    with pytest.raises(themeAPI.ThemeAPIError, match='symlink'):
        themeAPI.install(themes / 'linked-theme', namespace='MyPlugin')
    with pytest.raises(themeAPI.ThemeAPIError, match='not installed'):
        themeAPI.get('asset-theme')
    with pytest.raises(themeAPI.ThemeAPIError, match='not installed'):
        themeAPI.uninstall('linked-theme', force=True)
    source = write_theme_source(tmp_path / 'src' / 'source-theme', 'source-theme', css=None)
    create_asset_link(source / 'theme.css', secret, tmp_path / 'outside-source-css')
    with pytest.raises(themeAPI.ThemeAPIError, match='symlink'):
        themeAPI.install(source, namespace='MyPlugin')
    assert outside.is_dir() and secret.is_file()


def test_invalid_install_meta_can_be_recovered(tmp_path):
    source = write_theme_source(tmp_path / 'src' / 'demo-theme')
    themeAPI.install(source, namespace='MyPlugin')
    target = Path.cwd() / 'themes' / 'demo-theme'
    (target / 'install.json').write_text('{broken', encoding='utf-8')
    with pytest.raises(themeAPI.ThemeAPIError):
        themeAPI.uninstall('demo-theme', namespace='MyPlugin')
    with pytest.raises(themeAPI.ThemeAPIError):
        themeAPI.get('demo-theme')
    assert themeAPI.list() == []
    assert themeAPI.list(namespace='MyPlugin') == []
    with pytest.raises(themeAPI.ThemeAPIError, match='already installed'):
        themeAPI.install({'manifest': manifest('demo-theme'), 'css': '', 'behavior': ''},
                         namespace='MyPlugin', replace=False)
    updated = themeAPI.update(
        {'manifest': manifest('demo-theme', version='2'), 'css': '.x{}', 'behavior': ''},
        namespace='MyPlugin')
    assert updated['status'] == 'updated'
    meta = json.loads((target / 'install.json').read_text(encoding='utf-8'))
    assert meta['source'] == {'namespace': 'MyPlugin', 'name': 'MyPlugin'}
    assert meta['theme_version'] == '2'
    (target / 'install.json').write_text('[]', encoding='utf-8')
    assert themeAPI.list() == []
    assert themeAPI.uninstall('demo-theme', force=True) == {
        'theme_id': 'demo-theme', 'status': 'uninstalled'}
    assert not target.exists()


def test_manifest_size_limit_applies_to_loader_and_source(monkeypatch, tmp_path):
    monkeypatch.setattr(themeBundleAPI, 'MAX_THEME_MANIFEST_BYTES', 32)
    write_theme_source(Path.cwd() / 'themes' / 'big-manifest', 'big-manifest')
    errors = []
    assert themeBundleAPI.load_library_themes(errors=errors) == []
    assert any('too large' in reason for _name, reason in errors)
    source = write_theme_source(tmp_path / 'src' / 'big-manifest', 'big-manifest')
    with pytest.raises(themeAPI.ThemeAPIError, match='too large'):
        themeAPI.install(source, namespace='MyPlugin')


def test_asset_size_limits_applied_before_read(monkeypatch, tmp_path):
    monkeypatch.setattr(themeBundleAPI, 'MAX_THEME_CSS_BYTES', 8)
    manual = write_theme_source(Path.cwd() / 'themes' / 'big-css', 'big-css', css='x' * 64)
    errors = []
    assert themeBundleAPI.load_library_themes(errors=errors) == []
    assert any('theme.css is too large' in reason for _name, reason in errors)
    with pytest.raises(themeAPI.ThemeAPIError, match='too large'):
        themeAPI.install(manual, namespace='MyPlugin')
    monkeypatch.setattr(themeBundleAPI, 'MAX_THEME_CSS_BYTES', 10 ** 6)
    monkeypatch.setattr(themeBundleAPI, 'MAX_THEME_BEHAVIOR_BYTES', 8)
    source = write_theme_source(tmp_path / 'src' / 'big-js', 'big-js', behavior='x' * 64)
    with pytest.raises(themeAPI.ThemeAPIError, match='too large'):
        themeAPI.install(source, namespace='MyPlugin')


def test_incompatible_manual_theme_excluded_from_list_and_get():
    write_theme_source(Path.cwd() / 'themes' / 'future-theme', 'future-theme',
                       min_olivos_svn=10 ** 6)
    errors = []
    assert themeBundleAPI.load_library_themes(errors=errors) == []
    assert any(name == 'future-theme' for name, _reason in errors)
    assert themeAPI.list() == []
    assert themeAPI.list(namespace='MyPlugin') == []
    with pytest.raises(themeAPI.ThemeAPIError, match='compatible'):
        themeAPI.get('future-theme')


def test_plugin_shallow_run_attaches_theme_facade(monkeypatch):
    loader = OlivOS.pluginAPI.shallow(
        control_queue=queue.Queue(), rx_queue=queue.Queue(), bot_info_dict={}, enable_gui=False)

    class StopRun(Exception):
        pass

    monkeypatch.setattr(loader, 'sendPluginList', lambda *args, **kwargs: None)
    monkeypatch.setattr(OlivOS.pluginAPI, 'releaseDir', lambda *args, **kwargs: None)
    monkeypatch.setattr(OlivOS.pluginAPI.time, 'sleep', lambda *args, **kwargs: None)
    monkeypatch.setattr(
        OlivOS.userModule.UserConfDB, 'DataBaseAPI',
        lambda *args, **kwargs: SimpleNamespace())

    def stop_after_setup():
        raise StopRun()

    monkeypatch.setattr(loader, 'load_plugin_list', stop_after_setup)
    with pytest.raises(StopRun):
        loader.run()
    assert isinstance(loader.theme, themeAPI.ProcThemeAPI)
    assert loader.theme._proc is loader


def test_theme_asset_merges_library_and_delete_route(tmp_path):
    host = make_host(root_path=tmp_path, rx_queue=queue.Queue(), control_queue=queue.Queue())
    try:
        client = host.app.test_client()
        client.environ_base['HTTP_X_AUTH_TOKEN'] = host.test_token
        themeAPI.install({
            'manifest': manifest('live-theme', order=220),
            'css': "[data-theme-id='live-theme'] .panel { color: coral; }",
            'behavior': "window.OlivOSThemeBehaviors['live-theme'] = { mount() {} };",
        }, namespace='MyPlugin')
        for name, marker in (('/static/themeData.js', 'theme:live-theme'),
                             ('/static/themes.css', 'theme:live-theme'),
                             ('/static/themeBehaviors.js', 'theme:live-theme')):
            response = client.get(name)
            assert response.status_code == 200
            assert marker in response.get_data(as_text=True)

        response = client.delete('/api/themes/live-theme')
        assert response.status_code == 200
        assert response.json == {'ok': True, 'theme_id': 'live-theme'}
        assert not (Path.cwd() / 'themes' / 'live-theme').exists()
        events = host.snapshot('events')
        assert any(item.get('type') == 'themes' and item.get('operation') == 'delete'
                   and item.get('theme_id') == 'live-theme' for item in events)
        response = client.get('/static/themeData.js')
        assert response.status_code == 200
        assert 'theme:live-theme' not in response.get_data(as_text=True)

        again = client.delete('/api/themes/live-theme')
        assert again.status_code == 200
        assert again.json == {'ok': True, 'theme_id': 'live-theme'}

        builtin = client.delete('/api/themes/classic')
        assert builtin.status_code == 400
        assert 'built-in' in builtin.json['error']
        missing = client.delete('/api/themes/missing-theme')
        assert missing.status_code == 200
        assert missing.json == {'ok': True, 'theme_id': 'missing-theme'}
    finally:
        host.on_terminate()


def test_theme_asset_skips_invalid_library_entry(tmp_path):
    host = make_host(root_path=tmp_path, rx_queue=queue.Queue(), control_queue=queue.Queue())
    try:
        client = host.app.test_client()
        client.environ_base['HTTP_X_AUTH_TOKEN'] = host.test_token
        broken = Path.cwd() / 'themes' / 'broken-theme'
        broken.mkdir(parents=True, exist_ok=True)
        (broken / 'theme.json').write_text('{"id": "broken-theme"}', encoding='utf-8')
        response = client.get('/static/themeData.js')
        assert response.status_code == 200
        assert 'theme:broken-theme' not in response.get_data(as_text=True)
        assert 'theme:classic' in response.get_data(as_text=True)
    finally:
        host.on_terminate()


def test_consume_themes_changed_publishes_event(tmp_path):
    host = make_host(root_path=tmp_path, rx_queue=queue.Queue(), control_queue=queue.Queue())
    try:
        host.consume(OlivOS.API.Control.packet('send', {
            'data': {
                'action': 'themes_changed',
                'data': {'operation': 'installed', 'theme_id': 'demo-theme'},
            },
        }))
        events = host.snapshot('events')
        assert events[-1] == {
            'type': 'themes',
            'operation': 'installed',
            'theme_id': 'demo-theme',
            'sequence': events[-1]['sequence'],
        }
    finally:
        host.on_terminate()
