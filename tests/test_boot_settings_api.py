# -*- encoding: utf-8 -*-
'''bootSettingsAPI 核心注册表、四层校验、原子读写与回滚测试。'''

import copy
import hashlib
import json
from types import SimpleNamespace

import pytest

from OlivOS.core.boot import bootConfigAPI, bootDataAPI, bootSettingsAPI
from OlivOS.webUI import serverAPI


def _default_snapshot():
    return copy.deepcopy(bootDataAPI._DEFAULT_CONF_SNAPSHOT)


def test_clean_default_conf_and_minimal_patch_validate_cleanly():
    snapshot = _default_snapshot()
    result = bootSettingsAPI.validate_patch_document({'system': {'name': 'OlivOS'}}, basic_conf=snapshot)
    assert result['ok'] is True
    assert result['errors'] == []
    assert result['warnings'] == []
    assert result['dangerous_changes'] == []
    assert result['has_sensitive_fields'] is False


def test_default_conf_onebotv12_spelling_and_duplicate_account_config_pass():
    snapshot = _default_snapshot()
    assert snapshot['models']['OlivOS_onebotV12_link']['rx_queue'] == 'OlivOS_onebotv12_queue'
    assert snapshot['system']['init'].count('OlivOS_account_config') == 2
    result = bootSettingsAPI.validate_patch_document({}, basic_conf=snapshot)
    assert result['ok'] is True
    assert result['errors'] == []


def test_schema_defaults_match_default_conf_snapshot():
    snapshot = _default_snapshot()
    assert bootSettingsAPI.WEBUI_DEFAULT_SERVER == serverAPI.DEFAULT_SERVER
    assert len(bootSettingsAPI.SETTINGS_SCHEMA) == 23
    for entry in bootSettingsAPI.SETTINGS_SCHEMA:
        found, value = bootSettingsAPI._get_nested(snapshot, entry['path'])
        if entry['key'] == 'system.language':
            assert found is False
            assert entry['default'] is None
        else:
            assert found is True, entry['key']
            assert value == entry['default'], entry['key']
            assert type(value) is type(entry['default']), entry['key']


def test_mutated_default_conf_does_not_pollute_snapshot_validation(monkeypatch):
    mutated = _default_snapshot()
    mutated['models']['OlivOS_webUI']['server']['host'] = '0.0.0.0'
    monkeypatch.setattr(bootDataAPI, 'default_Conf', mutated)
    basic, basic_exists = bootSettingsAPI.load_basic_conf('./conf/nonexistent.json')
    assert basic_exists is False
    assert basic['models']['OlivOS_webUI']['server']['host'] == '127.0.0.1'


def test_form_save_writes_full_subobject_without_dropping_basic_keys(tmp_path):
    basic_path = tmp_path / 'basic.json'
    patch_path = tmp_path / 'config.json'
    basic = _default_snapshot()
    basic['models']['OlivOS_webUI']['server']['port'] = 23456
    basic_path.write_text(json.dumps(basic), encoding='utf-8')

    saved = bootSettingsAPI.save_form_changes(
        revision='missing',
        changes={'webui.host': '0.0.0.0'},
        basic_conf_path=basic_path,
        patch_conf_path=patch_path,
        root_path=tmp_path,
    )
    written = json.loads(patch_path.read_text(encoding='utf-8'))
    assert written['models']['OlivOS_webUI']['server']['host'] == '0.0.0.0'
    assert written['models']['OlivOS_webUI']['server']['port'] == 23456
    assert saved['warnings']
    assert any(w['code'] == 'non_loopback_host' for w in saved['warnings'])


def test_form_reset_deletes_key_and_prunes_empty_containers(tmp_path):
    patch_path = tmp_path / 'config.json'
    patch_path.write_text(json.dumps({
        'system': {'name': 'OlivOS'},
        'models': {'OlivOS_webUI': {'server': {'host': '0.0.0.0'}}},
        'custom_keep': {'flag': True},
    }), encoding='utf-8')
    rev = bootSettingsAPI.file_revision(patch_path)

    bootSettingsAPI.save_form_changes(
        revision=rev,
        reset=['webui.host'],
        patch_conf_path=patch_path,
        root_path=tmp_path,
    )
    written = json.loads(patch_path.read_text(encoding='utf-8'))
    assert written == {'system': {'name': 'OlivOS'}, 'custom_keep': {'flag': True}}


def test_form_reset_single_required_subkey_keeps_other_custom_field_valid(tmp_path):
    patch_path = tmp_path / 'config.json'
    rev1 = bootSettingsAPI.save_form_changes(
        revision='missing',
        changes={'onebot_post.host': '0.0.0.0', 'onebot_post.port': 55099},
        patch_conf_path=patch_path,
        root_path=tmp_path,
    )['revision']

    bootSettingsAPI.save_form_changes(
        revision=rev1,
        reset=['onebot_post.host'],
        patch_conf_path=patch_path,
        root_path=tmp_path,
    )
    written = json.loads(patch_path.read_text(encoding='utf-8'))
    assert written['models']['OlivOS_flask_post_rx']['server']['host'] == '127.0.0.1'
    assert written['models']['OlivOS_flask_post_rx']['server']['port'] == 55099


@pytest.mark.parametrize('raw_text,expected_code', [
    ('\ufeff{"system": {"name": "OlivOS"}}', 'invalid_json'),
    ('{"a": 1, "a": 2}', 'duplicate_key'),
    ('{"system": {"save_timeout": NaN}}', 'invalid_json'),
    ('{"system": {"save_timeout": Infinity}}', 'invalid_json'),
    ('{"system": {"save_timeout": -Infinity}}', 'invalid_json'),
    ('{"system": null}', 'invalid_type'),
    ('{"system": []}', 'invalid_type'),
    ('{"models": null}', 'invalid_type'),
    ('{"models": {"OlivOS_webUI": "bad"}}', 'invalid_type'),
    ('{"queue": ["", "a"]}', 'invalid_queue'),
    ('[]', 'invalid_root'),
    ('{\n  "system": }\n', 'invalid_json'),
])
def test_layer1_rejects_malformed_json_and_skeleton(raw_text, expected_code):
    result = bootSettingsAPI.validate_patch_document(raw_text, basic_conf=_default_snapshot())
    assert result['ok'] is False
    assert any(err['code'] == expected_code for err in result['errors'])
    if raw_text.startswith('{\n'):
        assert result['errors'][0]['line'] == 2
        assert result['errors'][0]['column'] >= 1


@pytest.mark.parametrize('patch_doc,expected_code', [
    ({'system': {'interval': True}}, 'type_mismatch'),
    ({'system': {'name': 123}}, 'type_mismatch'),
    ({'system': {'language': None}}, 'type_mismatch'),
    ({'models': {'OlivOS_webUI': {'server': 'bad'}}}, 'type_mismatch'),
    ({'models': {'OlivOS_flask_post_rx': {'server': {'host': '127.0.0.1'}}}}, 'missing_required_subkey'),
    ({'models': {'OlivOS_qqGuildv2_webhook': {'server': {'host': '0.0.0.0', 'port': 8080}}}},
     'missing_required_subkey'),
    ({'models': {'OlivOS_account_config': {'data': {}}}}, 'missing_required_subkey'),
    ({'models': {'OlivOS_account_config_safe': {'data': {}}}}, 'missing_required_subkey'),
    ({'models': {'OlivOS_plugin': {'restart_gate': True}}}, 'type_mismatch'),
    ({'models': {'OlivOS_account_config_save': {'data': {}}}}, 'missing_required_subkey'),
])
def test_layer2_rejects_type_mismatch_and_missing_required_subkeys(patch_doc, expected_code):
    result = bootSettingsAPI.validate_patch_document(patch_doc, basic_conf=_default_snapshot())
    assert result['ok'] is False
    assert any(err['code'] == expected_code for err in result['errors'])


@pytest.mark.parametrize('patch_doc,expected_code', [
    ({'system': {'unknown_option': 1}}, 'unknown_system_key'),
    ({'models': {'UnknownModel': {'enable': True}}}, 'unknown_model'),
    ({'models': {'OlivOS_webUI': {'server': {'host': '127.0.0.1'}}}}, 'partial_subobject'),
])
def test_layer2_emits_warnings_for_ignored_or_partial_fields(patch_doc, expected_code):
    result = bootSettingsAPI.validate_patch_document(patch_doc, basic_conf=_default_snapshot())
    assert result['ok'] is True
    assert any(w['code'] == expected_code for w in result['warnings'])


@pytest.mark.parametrize('patch_doc,expected_code', [
    ({'system': {'name': '   '}}, 'invalid_system_name'),
    ({'system': {'control_queue': 'missing_queue'}}, 'boot_config_invalid'),
    ({'system': {'interval': 0}}, 'invalid_interval'),
    ({'system': {'proc_mode': 'invalid'}}, 'invalid_proc_mode'),
    ({'system': {'save_timeout': -5}}, 'invalid_save_timeout'),
    ({'system': {'save_timeout': True}}, 'invalid_save_timeout'),
    ({'system': {'language': 'fr-FR'}}, 'invalid_language'),
    ({'models': {'OlivOS_logger': {'rx_queue': 'no_such_queue'}}}, 'dangling_queue'),
    ({'models': {'OlivOS_gocqhttp_lib_exe_model': {'target_proc': 'missing_proc'}}}, 'dangling_target_proc'),
])
def test_layer3_rejects_startup_unsafe_merged_configs(patch_doc, expected_code):
    result = bootSettingsAPI.validate_patch_document(patch_doc, basic_conf=_default_snapshot())
    assert result['ok'] is False
    assert any(err['code'] == expected_code for err in result['errors'])


def test_layer3_rejects_null_control_queue_in_base():
    basic = _default_snapshot()
    basic['system']['control_queue'] = None
    result = bootSettingsAPI.validate_patch_document({}, basic_conf=basic)
    assert result['ok'] is False
    assert any(err['code'] == 'missing_control_queue' for err in result['errors'])


@pytest.mark.parametrize('host', ['[::]', '[::1]', 'http://127.0.0.1', '127.0.0.1/path', 'bad host', '999.999.1.1'])
def test_layer4_rejects_invalid_listen_hosts(host):
    patch = {'models': {'OlivOS_webUI': {'server': dict(bootSettingsAPI.WEBUI_DEFAULT_SERVER, host=host)}}}
    result = bootSettingsAPI.validate_patch_document(patch, basic_conf=_default_snapshot())
    assert result['ok'] is False
    assert any(err['code'] == 'invalid_host' for err in result['errors'])


@pytest.mark.parametrize('host', ['127.0.0.1', '0.0.0.0', '::', '::1', 'localhost', 'example.local'])
def test_layer4_accepts_valid_listen_hosts(host):
    patch = {'models': {'OlivOS_webUI': {'server': dict(bootSettingsAPI.WEBUI_DEFAULT_SERVER, host=host)}}}
    result = bootSettingsAPI.validate_patch_document(patch, basic_conf=_default_snapshot())
    assert result['ok'] is True


@pytest.mark.parametrize('patch_doc,expected_code', [
    ({'models': {'OlivOS_webUI': {'server': dict(bootSettingsAPI.WEBUI_DEFAULT_SERVER, port=65536)}}},
     'invalid_port'),
    ({'models': {'OlivOS_webUI': {'server': dict(bootSettingsAPI.WEBUI_DEFAULT_SERVER, buffer_limit=7)}}},
     'invalid_range'),
    ({'models': {'OlivOS_webUI': {'server': dict(bootSettingsAPI.WEBUI_DEFAULT_SERVER, buffer_limit=4097)}}},
     'invalid_range'),
    ({'models': {'OlivOS_webUI': {'server': dict(bootSettingsAPI.WEBUI_DEFAULT_SERVER, plugin_page_cache=0)}}},
     'invalid_range'),
    ({'models': {'OlivOS_webUI': {'server': dict(bootSettingsAPI.WEBUI_DEFAULT_SERVER, plugin_page_cache=21)}}},
     'invalid_range'),
    ({'models': {'OlivOS_flask_post_rx': {'server': {'auto': True, 'host': '127.0.0.1', 'port': 0}}}},
     'invalid_port'),
    ({'models': {'OlivOS_qqGuildv2_webhook': {'server': {'host': '0.0.0.0', 'port': 0, 'xpath': '/hook'}}}},
     'invalid_port'),
    ({'models': {'OlivOS_qqGuildv2_webhook': {'server': {'host': '0.0.0.0', 'port': 8080, 'xpath': 'hook'}}}},
     'invalid_xpath'),
    ({'models': {'OlivOS_qqGuildv2_webhook': {'server': {'host': '0.0.0.0', 'port': 8080, 'xpath': '/a?b=1'}}}},
     'invalid_xpath'),
    ({'models': {'OlivOS_plugin': {'restart_gate': -1}}}, 'invalid_range'),
    ({'models': {'OlivOS_plugin': {'restart_at': ['24:00']}}}, 'invalid_restart_at'),
    ({'models': {'OlivOS_plugin': {'restart_at': ['3:00']}}}, 'invalid_restart_at'),
    ({'models': {'OlivOS_plugin': {'restart_interval_minutes': 3}}}, 'invalid_restart_interval'),
    ({'models': {'OlivOS_plugin': {'treading_mode': 'invalid'}}}, 'invalid_treading_mode'),
    ({'models': {'OlivOS_logger': {'fliter': [6]}}}, 'invalid_logger_filter'),
    ({'models': {'OlivOS_logger': {'fliter': [True]}}}, 'invalid_logger_filter'),
    ({'models': {'OlivOS_logger': {'mode': ['invalid_mode']}}}, 'invalid_logger_mode'),
])
def test_layer4_rejects_semantic_violations(patch_doc, expected_code):
    result = bootSettingsAPI.validate_patch_document(patch_doc, basic_conf=_default_snapshot())
    assert result['ok'] is False
    assert any(err['code'] == expected_code for err in result['errors'])


def test_layer4_allows_restart_gate_zero():
    result = bootSettingsAPI.validate_patch_document(
        {'models': {'OlivOS_plugin': {'restart_gate': 0}}},
        basic_conf=_default_snapshot(),
    )
    assert result['ok'] is True
    assert result['errors'] == []


def test_layer4_rejects_bool_restart_gate_in_base():
    basic = _default_snapshot()
    basic['models']['OlivOS_plugin']['restart_gate'] = True
    result = bootSettingsAPI.validate_patch_document({}, basic_conf=basic)
    assert result['ok'] is False
    assert any(err['code'] == 'invalid_range' for err in result['errors'])


def test_layer4_warns_port_conflict_and_logger_mode_and_sensitive_token():
    patch = {
        'models': {
            'OlivOS_flask_post_rx': {'server': {'auto': True, 'host': '0.0.0.0', 'port': 20480}},
            'OlivOS_logger': {'mode': ['console_color']},
            'OlivOS_astralqsign_lib_exe_model': {
                'server': {'auto': True, 'host': '127.0.0.1', 'port': 55666, 'token': 'super-secret'},
            },
            'OlivOS_qqGuildv2_webhook': {
                'server': {
                    'auto': False, 'host': '0.0.0.0', 'port': 8080,
                    'xpath': '/OlivOSQQGuildv2Webhook',
                    'certdir': './conf/ssl', 'cert': './conf/ssl/custom-missing.pem',
                    'key': './conf/ssl/custom-missing.key',
                },
            },
        },
    }
    result = bootSettingsAPI.validate_patch_document(patch, basic_conf=_default_snapshot())
    assert result['ok'] is True
    assert result['has_sensitive_fields'] is True
    assert result['patch_document']['models']['OlivOS_astralqsign_lib_exe_model']['server']['token'] == 'super-secret'
    codes = {w['code'] for w in result['warnings']}
    assert {'port_conflict', 'logger_web_disabled', 'sensitive_token_present', 'ssl_file_missing'}.issubset(codes)


def test_dangerous_changes_only_trigger_when_modified_relative_to_disk():
    snapshot = _default_snapshot()
    base_merged = bootSettingsAPI._merge_config_copy(snapshot, {'system': {'name': 'OlivOS'}})
    disable_patch = {'models': {'OlivOS_webUI': {'enable': False}}}
    result = bootSettingsAPI.validate_patch_document(disable_patch, basic_conf=snapshot, current_merged=base_merged)
    assert result['ok'] is True
    assert [c['code'] for c in result['dangerous_changes']] == ['webui_disabled']
    assert 'models.OlivOS_webUI.enable=true' in result['dangerous_changes'][0]['recovery_hint']

    already_disabled = bootSettingsAPI._merge_config_copy(snapshot, disable_patch)
    repeat = bootSettingsAPI.validate_patch_document(
        disable_patch, basic_conf=snapshot, current_merged=already_disabled,
    )
    assert repeat['dangerous_changes'] == []


def test_revision_conflict_corrupt_form_reject_and_raw_repair_with_backup(tmp_path):
    patch_path = tmp_path / 'config.json'
    corrupt_text = '{"system": {"name": "bad",}'
    patch_path.write_text(corrupt_text, encoding='utf-8')
    corrupt_rev = hashlib.sha256(corrupt_text.encode('utf-8')).hexdigest()

    with pytest.raises(bootSettingsAPI.SettingsCorruptError):
        bootSettingsAPI.save_form_changes(
            revision=corrupt_rev,
            changes={'system.name': 'OlivOS'},
            patch_conf_path=patch_path,
            root_path=tmp_path,
        )

    with pytest.raises(bootSettingsAPI.SettingsConflictError):
        bootSettingsAPI.save_raw_text(
            text='{"system": {"name": "OlivOS"}}',
            revision='wrong-rev',
            patch_conf_path=patch_path,
            root_path=tmp_path,
        )

    saved = bootSettingsAPI.save_raw_text(
        text='{"system": {"name": "Fixed"}, "custom_note": "keep"}',
        revision=corrupt_rev,
        patch_conf_path=patch_path,
        root_path=tmp_path,
    )
    assert saved['revision'] == bootSettingsAPI.file_revision(patch_path)
    backup_path = tmp_path / 'config.json.webui-backup'
    assert backup_path.read_text(encoding='utf-8') == corrupt_text
    assert json.loads(patch_path.read_text(encoding='utf-8')) == {
        'system': {'name': 'Fixed'},
        'custom_note': 'keep',
    }


def test_post_write_verification_failure_rolls_back_backup(tmp_path, monkeypatch):
    patch_path = tmp_path / 'config.json'
    original = json.dumps({'system': {'name': 'Original'}}, indent=4) + '\n'
    patch_path.write_text(original, encoding='utf-8')
    rev = bootSettingsAPI.file_revision(patch_path)

    real_validate = bootConfigAPI.validate_boot_config
    calls = {'count': 0}

    def fail_on_readback(config):
        calls['count'] += 1
        if calls['count'] >= 2:
            raise ValueError('simulated post-write failure')
        return real_validate(config)

    monkeypatch.setattr(bootConfigAPI, 'validate_boot_config', fail_on_readback)
    with pytest.raises(bootSettingsAPI.SettingsRollbackError):
        bootSettingsAPI.save_raw_text(
            text='{"system": {"name": "New"}}',
            revision=rev,
            patch_conf_path=patch_path,
            root_path=tmp_path,
        )
    assert patch_path.read_text(encoding='utf-8') == original


def test_fill_partial_subobjects_and_changes_summary():
    partial = {'models': {'OlivOS_flask_post_rx': {'server': {'host': '0.0.0.0'}}}}
    filled, changed = bootSettingsAPI.fill_partial_subobjects(partial, _default_snapshot())
    assert changed is True
    assert filled['models']['OlivOS_flask_post_rx']['server'] == {
        'host': '0.0.0.0',
        'auto': True,
        'port': 55001,
    }
    diffs = bootSettingsAPI.build_changes_summary(partial, filled)
    assert {d['path'] for d in diffs} == {
        'models.OlivOS_flask_post_rx.server.auto',
        'models.OlivOS_flask_post_rx.server.port',
    }


def test_detect_network_addresses_filters_special_addresses(monkeypatch):
    fake_addrs = {
        'lo': [SimpleNamespace(address='127.0.0.1'), SimpleNamespace(address='::1')],
        'link': [SimpleNamespace(address='169.254.1.2'), SimpleNamespace(address='fe80::1%eth0')],
        'unspec': [SimpleNamespace(address='0.0.0.0'), SimpleNamespace(address='::')],
        'eth0': [
            SimpleNamespace(address='2001:db8::10'),
            SimpleNamespace(address='2606:4700:4700::1111'),
            SimpleNamespace(address='192.168.1.50'),
            SimpleNamespace(address='1.1.1.1'),
            SimpleNamespace(address='10.0.0.5'),
            SimpleNamespace(address='192.168.1.50'),
        ],
    }
    monkeypatch.setattr(bootSettingsAPI.psutil, 'net_if_addrs', lambda: fake_addrs)
    assert bootSettingsAPI.detect_network_addresses() == {
        'addresses': ['1.1.1.1', '10.0.0.5', '192.168.1.50', '2001:db8::10', '2606:4700:4700::1111'],
        'public_addresses': ['1.1.1.1', '2606:4700:4700::1111'],
        'lan_addresses': ['10.0.0.5', '192.168.1.50', '2001:db8::10'],
    }


@pytest.mark.parametrize('viewer,old_host,new_host,old_en,new_en,expected', [
    ('192.168.1.23', '0.0.0.0', '127.0.0.1', True, True, True),
    ('127.0.0.1', '127.0.0.1', '192.168.1.25', True, True, True),
    ('127.0.0.1', '0.0.0.0', '::', True, True, True),
    ('::1', '::', '0.0.0.0', True, True, True),
    ('192.168.1.23', '0.0.0.0', '192.168.1.25', True, True, True),
    ('127.0.0.1', '127.0.0.1', '0.0.0.0', True, True, False),
    ('127.0.0.1', '127.0.0.1', '127.0.0.1', True, False, True),
])
def test_would_lose_current_access_matrix(viewer, old_host, new_host, old_en, new_en, expected):
    assert bootSettingsAPI.would_lose_current_access(
        viewer, old_host, new_host, old_enable=old_en, new_enable=new_en,
    ) is expected


def test_pending_restart_compares_runtime_configured_port_not_ephemeral_port(tmp_path):
    basic_path = tmp_path / 'basic.json'
    basic = _default_snapshot()
    basic['models']['OlivOS_webUI']['server']['port'] = 0
    basic_path.write_text(json.dumps(basic), encoding='utf-8')

    state_auto = bootSettingsAPI.read_settings_state(
        basic_conf_path=basic_path,
        patch_conf_path=tmp_path / 'missing.json',
        root_path=tmp_path,
        runtime_webui={'host': '127.0.0.1', 'port': 54321},
        runtime_webui_configured_port=0,
    )
    assert state_auto['items']['webui.port']['effective'] == 54321
    assert state_auto['items']['webui.port']['pending_restart'] is False

    basic['models']['OlivOS_webUI']['server']['port'] = 20480
    basic_path.write_text(json.dumps(basic), encoding='utf-8')
    state_shifted = bootSettingsAPI.read_settings_state(
        basic_conf_path=basic_path,
        patch_conf_path=tmp_path / 'missing.json',
        root_path=tmp_path,
        runtime_webui={'host': '127.0.0.1', 'port': 20481},
        runtime_webui_configured_port=20480,
    )
    assert state_shifted['items']['webui.port']['effective'] == 20481
    assert state_shifted['items']['webui.port']['pending_restart'] is False

    patch_path = tmp_path / 'config.json'
    patch_path.write_text(json.dumps({
        'system': {'name': 'OlivOS'},
        'models': {'OlivOS_webUI': {'server': dict(bootSettingsAPI.WEBUI_DEFAULT_SERVER, port=20488)}},
    }), encoding='utf-8')
    state_changed = bootSettingsAPI.read_settings_state(
        basic_conf_path=basic_path,
        patch_conf_path=patch_path,
        root_path=tmp_path,
        runtime_webui={'host': '127.0.0.1', 'port': 20481},
        runtime_webui_configured_port=20480,
    )
    assert state_changed['items']['webui.port']['pending_restart'] is True


def test_compute_restart_redirect_covers_auto_shifted_ipv6_and_proxied():
    assert bootSettingsAPI.compute_restart_redirect(
        viewer_host='127.0.0.1',
        viewer_port=54321,
        old_host='127.0.0.1',
        new_host='0.0.0.0',
        effective_port=54321,
        configured_port=0,
        runtime_configured_port=0,
        network_addresses=['192.168.1.10'],
    ) == {
        'mode': 'same',
        'host': '127.0.0.1',
        'port': 54321,
        'lan_urls': ['http://192.168.1.10:54321'],
    }
    assert bootSettingsAPI.compute_restart_redirect(
        viewer_host='127.0.0.1',
        viewer_port=20481,
        effective_port=20481,
        configured_port=20480,
        runtime_configured_port=20480,
    ) == {'mode': 'same', 'host': '127.0.0.1', 'port': 20481}
    assert bootSettingsAPI.compute_restart_redirect(
        viewer_host='127.0.0.1',
        viewer_port=20480,
        effective_port=20480,
        configured_port=0,
        runtime_configured_port=20480,
    ) == {'mode': 'auto_port', 'host': '127.0.0.1', 'port': 0}
    assert bootSettingsAPI.compute_restart_redirect(
        viewer_host='::1',
        viewer_port=20480,
        effective_port=20480,
        configured_port=20488,
        runtime_configured_port=20480,
    ) == {
        'mode': 'redirect',
        'host': '::1',
        'port': 20488,
        'url': 'http://[::1]:20488',
    }
    assert bootSettingsAPI.compute_restart_redirect(
        viewer_host='example.com',
        viewer_port=443,
        viewer_scheme='https',
        proxied=True,
        effective_port=20480,
        configured_port=20488,
        runtime_configured_port=20480,
    ) == {'mode': 'proxied', 'host': 'example.com', 'port': 20488}
    assert bootSettingsAPI.compute_restart_redirect(
        viewer_host='127.0.0.1',
        viewer_port=20480,
        effective_port=20480,
        configured_port=20480,
    ) == {'mode': 'same', 'host': '127.0.0.1', 'port': 20480}


def test_compute_restart_redirect_lan_urls_always_use_http():
    redirect = bootSettingsAPI.compute_restart_redirect(
        viewer_host='127.0.0.1',
        viewer_port=20480,
        viewer_scheme='https',
        old_host='127.0.0.1',
        new_host='0.0.0.0',
        effective_port=20480,
        configured_port=20480,
        runtime_configured_port=20480,
        network_addresses=['192.168.1.10', '2001:db8::10'],
    )
    assert redirect['lan_urls'] == [
        'http://192.168.1.10:20480',
        'http://[2001:db8::10]:20480',
    ]


def test_read_settings_state_exposes_base_and_base_is_custom(tmp_path):
    missing_state = bootSettingsAPI.read_settings_state(
        basic_conf_path=tmp_path / 'nonexistent_basic.json',
        patch_conf_path=tmp_path / 'missing_patch.json',
        root_path=tmp_path,
    )
    assert missing_state['items']['webui.port']['base'] == 20480
    assert missing_state['items']['webui.port']['base_is_custom'] is False

    basic_path = tmp_path / 'basic.json'
    basic = _default_snapshot()
    basic['models']['OlivOS_webUI']['server']['port'] = 23456
    basic_path.write_text(json.dumps(basic), encoding='utf-8')

    state = bootSettingsAPI.read_settings_state(
        basic_conf_path=basic_path,
        patch_conf_path=tmp_path / 'missing_patch.json',
        root_path=tmp_path,
    )
    assert state['items']['webui.port']['base'] == 23456
    assert state['items']['webui.port']['base_is_custom'] is True
    assert state['items']['webui.host']['base'] == '127.0.0.1'
    assert state['items']['webui.host']['base_is_custom'] is False


def test_form_reset_optional_subkeys_do_not_leave_partial_subobject(tmp_path):
    patch_path = tmp_path / 'config.json'
    rev1 = bootSettingsAPI.save_form_changes(
        revision='missing',
        changes={'webui.host': '0.0.0.0', 'webui.buffer_limit': 1024},
        patch_conf_path=patch_path,
        root_path=tmp_path,
    )['revision']
    bootSettingsAPI.save_form_changes(
        revision=rev1,
        reset=['webui.host'],
        patch_conf_path=patch_path,
        root_path=tmp_path,
    )
    written = json.loads(patch_path.read_text(encoding='utf-8'))
    assert written['models']['OlivOS_webUI']['server']['host'] == '127.0.0.1'
    assert written['models']['OlivOS_webUI']['server']['buffer_limit'] == 1024
    check = bootSettingsAPI.validate_patch_document(written, basic_conf=_default_snapshot())
    assert not any(w['code'] == 'partial_subobject' for w in check['warnings'])

    basic = _default_snapshot()
    basic['models']['OlivOS_account_config']['data']['extra'] = 'keep'
    basic_doc = {'system': {'name': 'OlivOS'}, 'models': {'OlivOS_account_config': {
        'data': {'path': './conf/account_custom.json', 'extra': 'custom'},
    }}}
    mutated = bootSettingsAPI._apply_form_mutations(
        basic_doc, basic, {}, ['models.OlivOS_account_config.data.extra'],
    )
    assert mutated['models']['OlivOS_account_config']['data'] == {
        'path': './conf/account_custom.json',
        'extra': 'keep',
    }


@pytest.mark.parametrize('server_override,expected_code', [
    ({'auth_path': 123}, 'invalid_path'),
    ({'token_path': '   '}, 'invalid_path'),
    ({'static_path': ''}, 'invalid_path'),
    ({'auth_path': './conf/shared.json', 'token_path': 'conf/shared.json'}, 'same_auth_and_token_path'),
])
def test_layer4_validates_webui_paths_and_auth_token_distinct(tmp_path, server_override, expected_code):
    server = dict(bootSettingsAPI.WEBUI_DEFAULT_SERVER, **server_override)
    patch = {'models': {'OlivOS_webUI': {'server': server}}}
    result = bootSettingsAPI.validate_patch_document(patch, basic_conf=_default_snapshot(), root_path=tmp_path)
    assert result['ok'] is False
    assert any(err['code'] == expected_code for err in result['errors'])


@pytest.mark.parametrize('bad_content', [
    '{"system": {"save_timeout": NaN}}',
    '{"system": {"save_timeout": Infinity}}',
])
def test_load_basic_conf_rejects_nan_and_infinity(tmp_path, bad_content):
    basic_path = tmp_path / 'basic.json'
    basic_path.write_text(bad_content, encoding='utf-8')
    doc, exists = bootSettingsAPI.load_basic_conf(basic_path, root_path=tmp_path)
    assert exists is False
    assert doc['models']['OlivOS_webUI']['server']['port'] == 20480


def test_post_write_rollback_failure_reports_manual_restore(tmp_path, monkeypatch):
    patch_path = tmp_path / 'config.json'
    original = json.dumps({'system': {'name': 'Original'}}, indent=4) + '\n'
    patch_path.write_text(original, encoding='utf-8')
    rev = bootSettingsAPI.file_revision(patch_path)

    real_validate = bootConfigAPI.validate_boot_config
    calls = {'count': 0}

    def fail_on_readback(config):
        calls['count'] += 1
        if calls['count'] >= 2:
            raise ValueError('simulated post-write failure')
        return real_validate(config)

    real_atomic = bootSettingsAPI._atomic_write_bytes

    def fail_on_rollback(target, data, prefix='.config-'):
        if prefix == '.config-rollback-':
            raise OSError('disk full during rollback')
        return real_atomic(target, data, prefix=prefix)

    monkeypatch.setattr(bootConfigAPI, 'validate_boot_config', fail_on_readback)
    monkeypatch.setattr(bootSettingsAPI, '_atomic_write_bytes', fail_on_rollback)
    with pytest.raises(bootSettingsAPI.SettingsRollbackError) as exc_info:
        bootSettingsAPI.save_raw_text(
            text='{"system": {"name": "New"}}',
            revision=rev,
            patch_conf_path=patch_path,
            root_path=tmp_path,
        )
    message = str(exc_info.value)
    assert '.webui-backup' in message
    assert 'disk full during rollback' in message
    assert '已回滚' not in message and 'was rolled back' not in message


@pytest.mark.parametrize('host,expected', [
    ('::ffff:127.0.0.1', True),
    ('[::ffff:127.0.0.1]', True),
    ('::ffff:7f00:1', True),
    ('localhost.', True),
    ('::ffff:192.168.1.10', False),
])
def test_is_loopback_host_handles_ipv4_mapped_ipv6_and_fqdn_localhost(host, expected):
    assert bootSettingsAPI.is_loopback_host(host) is expected


@pytest.mark.parametrize('viewer,old_host,new_host,expected_lose', [
    ('::ffff:127.0.0.1', '::', '127.0.0.1', False),
    ('::ffff:127.0.0.1', '::', '0.0.0.0', False),
    ('::ffff:127.0.0.1', '127.0.0.1', '192.168.1.50', True),
    ('localhost.', '0.0.0.0', '127.0.0.1', False),
])
def test_would_lose_current_access_unwraps_ipv4_mapped_ipv6_and_fqdn_localhost(
    viewer, old_host, new_host, expected_lose,
):
    assert bootSettingsAPI.would_lose_current_access(viewer, old_host, new_host) is expected_lose


def test_onebot_post_auto_startup_snapshot_avoids_false_pending_restart(tmp_path):
    startup_conf = _default_snapshot()
    runtime_conf = _default_snapshot()
    # 模拟 accountFix 在 server.auto=True 时原地改写 host 与 port
    runtime_conf['models']['OlivOS_flask_post_rx']['server']['host'] = '0.0.0.0'
    runtime_conf['models']['OlivOS_flask_post_rx']['server']['port'] = 55099

    state = bootSettingsAPI.read_settings_state(
        patch_conf_path=tmp_path / 'config.json',
        root_path=tmp_path,
        runtime_boot_config=runtime_conf,
        runtime_startup_boot_config=startup_conf,
    )
    host_item = state['items']['onebot_post.host']
    port_item = state['items']['onebot_post.port']
    assert host_item['effective'] == '0.0.0.0'
    assert host_item['configured'] == '127.0.0.1'
    assert host_item['auto_managed'] is True
    assert host_item['pending_restart'] is False
    assert port_item['effective'] == 55099
    assert port_item['auto_managed'] is True
    assert port_item['pending_restart'] is False


def test_onebot_post_manual_edit_disables_auto_and_reset_prunes_cleanly(tmp_path):
    patch_path = tmp_path / 'config.json'
    startup_conf = _default_snapshot()
    runtime_conf = _default_snapshot()
    runtime_conf['models']['OlivOS_flask_post_rx']['server']['host'] = '0.0.0.0'

    saved = bootSettingsAPI.save_form_changes(
        revision='missing',
        changes={'onebot_post.host': '192.168.1.50'},
        patch_conf_path=patch_path,
        root_path=tmp_path,
    )
    disk = json.loads(patch_path.read_text(encoding='utf-8'))
    assert disk['models']['OlivOS_flask_post_rx']['server'] == {
        'auto': False,
        'host': '192.168.1.50',
        'port': 55001,
    }

    state_after = bootSettingsAPI.read_settings_state(
        patch_conf_path=patch_path,
        root_path=tmp_path,
        runtime_boot_config=runtime_conf,
        runtime_startup_boot_config=startup_conf,
    )
    assert state_after['items']['onebot_post.host']['auto_managed'] is False
    assert state_after['items']['onebot_post.host']['pending_restart'] is True

    bootSettingsAPI.save_form_changes(
        revision=saved['revision'],
        reset=['onebot_post.host'],
        patch_conf_path=patch_path,
        root_path=tmp_path,
    )
    disk_reset = json.loads(patch_path.read_text(encoding='utf-8'))
    assert 'models' not in disk_reset


def test_detect_public_ip_validates_global_unicast_and_handles_failures(monkeypatch):
    import http.client

    class FakeResp:
        def __init__(self, body):
            self._body = body

        def read(self, _limit=-1):
            return self._body

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    calls = {'n': 0}

    def fake_open(req, timeout=3.0):
        idx = calls['n']
        calls['n'] += 1
        if idx == 0:
            raise http.client.RemoteDisconnected('remote dropped')
        bodies = [b'<html>bad</html>', b'192.168.1.10\n', b'1.1.1.1\n']
        return FakeResp(bodies[idx - 1])

    monkeypatch.setattr(bootSettingsAPI.urllib.request, 'urlopen', fake_open)
    res = bootSettingsAPI.detect_public_ip(urls=('https://d', 'https://a', 'https://b', 'https://c'))
    assert res == {'ip': '1.1.1.1', 'version': 4, 'error': None}

    def fail_open(req, timeout=3.0):
        raise OSError('offline')

    monkeypatch.setattr(bootSettingsAPI.urllib.request, 'urlopen', fail_open)
    failed = bootSettingsAPI.detect_public_ip(urls=('https://a',))
    assert failed['ip'] is None
    assert failed['version'] is None
    assert failed['error']
