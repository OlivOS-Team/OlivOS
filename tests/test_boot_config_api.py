"""阶段 B1：配置装载器行为基线。"""

import json

import OlivOS
from OlivOS.core.boot import bootConfigAPI


def _write(path, data):
    path.write_text(json.dumps(data), encoding='utf-8')


def test_missing_basic_uses_default_conf_reference_and_releases_patch(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    messages = []

    config = bootConfigAPI.load_boot_config(
        'basic.json', 'patch.json', preload_print=messages.append)

    assert config is OlivOS.bootDataAPI.default_Conf
    patch = json.loads((tmp_path / 'patch.json').read_text(encoding='utf-8'))
    assert patch == {'system': {'name': 'OlivOS'}}
    assert any('init config from [basic.json] ... not hit' in item for item in messages)
    assert any('release default [patch.json] ... done' in item for item in messages)


def test_invalid_basic_json_falls_back_to_default_conf(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'basic.json').write_text('{invalid', encoding='utf-8')

    config = bootConfigAPI.load_boot_config('basic.json', 'patch.json')

    assert config is OlivOS.bootDataAPI.default_Conf


def test_patch_merges_in_place_and_keeps_unrelated_model_fields(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    basic = {
        'system': {
            'name': 'Original',
            'init': ['logger'],
            'event': {},
            'type_event': {},
            'control_queue': 'control',
            'interval': 1,
            'proc_mode': 'auto',
        },
        'queue': ['control'],
        'models': {
            'logger': {'type': 'logger', 'enable': True},
            'm': {'type': 'custom', 'enable': True, 'value': 1},
        },
    }
    patch = {'system': {'name': 'Patched'}, 'models': {'m': {'enable': False}}}
    _write(tmp_path / 'basic.json', basic)
    _write(tmp_path / 'patch.json', patch)

    config = bootConfigAPI.load_boot_config('basic.json', 'patch.json')

    assert config['system']['name'] == 'Patched'
    assert config['models']['m']['enable'] is False
    assert config['models']['m']['value'] == 1


def test_patch_parent_directory_is_created_for_nested_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    nested = tmp_path / 'conf' / 'nested' / 'patch.json'

    bootConfigAPI.load_boot_config('missing-basic.json', str(nested))

    assert nested.parent.is_dir()
    assert nested.is_file()


def test_ensure_statistics_model_wrapper_delegates_to_config_module():
    config = {
        'system': {'init': ['webui']},
        'models': {'webui': {'type': 'webUI'}},
    }

    result = OlivOS.bootAPI.ensure_statistics_model(config)

    assert result['system']['init'] == ['OlivOS_statistics', 'webui']
    assert 'OlivOS_statistics' in result['models']


def test_get_patch_config_wrapper_delegates_to_config_module():
    basic = {'system': {'name': 'A'}, 'models': {}}
    result = OlivOS.bootAPI.get_patch_config(basic, {'system': {'name': 'B'}})
    assert result is basic
    assert result['system']['name'] == 'B'
