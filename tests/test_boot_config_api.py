"""阶段 B1：配置装载器行为基线。"""

import copy
import json

import pytest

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
            'logger': {'name': 'logger', 'type': 'logger', 'enable': True},
            'm': {'name': 'm', 'type': 'custom', 'enable': True, 'value': 1},
        },
    }
    patch = {'system': {'name': 'Patched'}, 'models': {'m': {'enable': False}}}
    _write(tmp_path / 'basic.json', basic)
    _write(tmp_path / 'patch.json', patch)

    config = bootConfigAPI.load_boot_config('basic.json', 'patch.json')

    assert config['system']['name'] == 'Patched'
    assert config['models']['m']['enable'] is False
    assert config['models']['m']['value'] == 1


@pytest.mark.parametrize('initial', [{}, {'save_timeout': 45}])
@pytest.mark.parametrize('value,budget', [
    (300, 300), (0.5, 0.5), (0, 120), (-1, 120), (True, 120), ('300', 120), (None, 120),
])
def test_patch_overrides_instance_save_timeout_even_when_basic_key_is_missing(
    tmp_path, initial, value, budget
):
    from OlivOS.core.boot import bootLifecycleAPI

    basic = copy.deepcopy(OlivOS.bootDataAPI.default_Conf)
    basic['system'].pop('save_timeout', None)
    basic['system'].update(initial)
    _write(tmp_path / 'basic.json', basic)
    _write(tmp_path / 'config.json', {'system': {'save_timeout': value}})
    config = bootConfigAPI.load_boot_config(str(tmp_path / 'basic.json'), str(tmp_path / 'config.json'))

    assert config['system']['save_timeout'] == value
    assert bootLifecycleAPI.save_timeout(config) == budget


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


def test_model_option_reads_optional_fields_with_default():
    assert bootConfigAPI.model_option({'value': 1}, 'value', 0) == 1
    assert bootConfigAPI.model_option({}, 'value', 0) == 0
    assert bootConfigAPI.model_option(None, 'value', 0) == 0


def test_model_required_reports_model_name():
    with pytest.raises(ValueError) as result:
        bootConfigAPI.model_required({'name': 'demo'}, 'type')
    assert 'demo' in str(result.value)
    assert 'type' in str(result.value)


def test_default_conf_passes_validation():
    config = copy.deepcopy(OlivOS.bootDataAPI.default_Conf)
    assert bootConfigAPI.validate_boot_config(config) is config


def test_validate_rejects_model_missing_type():
    config = {
        'system': {'init': ['m'], 'control_queue': 'control'},
        'queue': ['control'],
        'models': {'m': {'name': 'm', 'enable': True}},
    }
    with pytest.raises(ValueError) as result:
        bootConfigAPI.validate_boot_config(config)
    assert '[m]' in str(result.value)
    assert 'type' in str(result.value)


def test_validate_rejects_missing_init_model():
    config = {
        'system': {'init': ['missing'], 'control_queue': 'control'},
        'queue': ['control'],
        'models': {},
    }
    with pytest.raises(ValueError) as result:
        bootConfigAPI.validate_boot_config(config)
    assert 'missing' in str(result.value)


def test_validate_rejects_control_queue_not_declared():
    config = {
        'system': {'init': [], 'control_queue': 'missing'},
        'queue': [],
        'models': {},
    }
    with pytest.raises(ValueError) as result:
        bootConfigAPI.validate_boot_config(config)
    assert 'control_queue' in str(result.value)


def test_validate_rejects_event_table_value_not_list():
    config = {
        'system': {'init': [], 'control_queue': 'control', 'event': {'ready': 'plugin'}},
        'queue': ['control'],
        'models': {},
    }
    with pytest.raises(ValueError) as result:
        bootConfigAPI.validate_boot_config(config)
    assert 'ready' in str(result.value)


def test_load_boot_config_validates_before_start(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _write(tmp_path / 'basic.json', {
        'system': {'init': ['m'], 'control_queue': 'control'},
        'queue': ['control'],
        'models': {'m': {'name': 'm', 'enable': True}},
    })
    _write(tmp_path / 'patch.json', {})

    with pytest.raises(ValueError) as result:
        bootConfigAPI.load_boot_config('basic.json', 'patch.json')
    assert 'type' in str(result.value)


def test_account_editor_type_list_has_mapping():
    from OlivOS.core.core import accountMetadataAPI

    metadata = accountMetadataAPI.getAccountEditorMetadata()
    assert set(metadata['type_list']) <= set(accountMetadataAPI.accountTypeMappingList)
