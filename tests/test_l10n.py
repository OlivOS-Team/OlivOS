"""L10N 目录、语言选择与启动参数测试。"""

import os
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

import OlivOS
import main as main_module
from OlivOS.core.L10N import L10NAPI, L10NDataAPI
from OlivOS.core.boot import bootCLIAPI, bootConfigAPI


ROOT = Path(__file__).resolve().parents[1]
PLACEHOLDER = re.compile(r'\{(\d+)\}')


def test_catalog_keys_and_placeholders_match():
    languages = L10NAPI.available_languages()
    assert 'zh-CN' in languages
    assert 'en-US' in languages
    base = L10NDataAPI.dictL10NSTR[languages[0]]
    for language in languages:
        assert set(L10NDataAPI.dictL10NSTR[language]) == set(base)
        for key, value in L10NDataAPI.dictL10NSTR[language].items():
            assert set(PLACEHOLDER.findall(value)) == set(PLACEHOLDER.findall(base[key]))


def test_catalog_has_no_duplicate_default_source():
    values = list(L10NDataAPI.dictL10NSTR[L10NDataAPI.flagL10NSelectionDefault].values())
    assert len(values) == len(set(values))


def test_language_api_switches_and_validates(monkeypatch):
    assert L10NAPI.set_language('en-US') is True
    assert L10NAPI.get_language() == 'en-US'
    assert os.environ[L10NAPI.LANGUAGE_ENV] == 'en-US'
    assert L10NAPI.set_language('not-a-language') is False
    assert L10NAPI.get_language() == 'en-US'
    assert L10NAPI.set_language('zh-CN') is True
    assert L10NAPI.get_language() == 'zh-CN'


def test_t_uses_readable_source_text_and_falls_back():
    L10NAPI.set_language('zh-CN')
    assert L10NAPI.t('Welcome to OlivOS {0}', '1.0') == '欢迎使用 青果核心交互栈 OlivOS 1.0'
    L10NAPI.set_language('en-US')
    assert L10NAPI.t('Welcome to OlivOS {0}', '1.0') == 'Welcome to OlivOS 1.0'
    assert L10NAPI.t('Not in the catalog {0}', 'value') == 'Not in the catalog value'


def test_parser_help_follows_explicit_language():
    english = bootCLIAPI.build_parser(language='en-US').format_help()
    chinese = bootCLIAPI.build_parser(language='zh-CN').format_help()
    assert 'Base config path' in english
    assert '基础配置路径' in chinese
    assert 'Interface language' in english


def test_parser_help_localizes_argparse_builtins():
    chinese = bootCLIAPI.build_parser(version='1.0', language='zh-CN').format_help()
    english = bootCLIAPI.build_parser(version='1.0', language='en-US').format_help()
    for english_text in ('usage:', 'options:', 'show this help message and exit',
                         "show program's version number and exit"):
        assert english_text not in chinese
    for chinese_text in ('用法：', '选项：', '显示此帮助信息并退出', '显示程序版本号并退出'):
        assert chinese_text in chinese
    assert 'OlivOS - 见证联合' in chinese
    assert 'usage:' in english and 'options:' in english
    assert 'show this help message and exit' in english


def test_parse_startup_args_reads_language():
    options = bootCLIAPI.parse_startup_args(['--lang', 'en-US'])
    assert options.language == 'en-US'


def test_repeated_language_options_use_last(monkeypatch):
    options = bootCLIAPI.parse_startup_args(['--lang', 'zh-CN', '--lang', 'en-US'])
    assert options.language == 'en-US'
    assert bootCLIAPI.apply_language(['--lang', 'zh-CN', '--lang', 'en-US']) is True
    assert L10NAPI.get_language() == 'en-US'
    main_module._preselect_language(['--lang', 'en-US', '--lang', 'zh-CN'])
    assert os.environ[L10NAPI.LANGUAGE_ENV] == 'zh-CN'


def test_apply_language_sets_environment(monkeypatch):
    monkeypatch.delenv(L10NAPI.LANGUAGE_ENV, raising=False)
    assert bootCLIAPI.apply_language(['--lang=en-US']) is True
    assert L10NAPI.get_language() == 'en-US'
    assert os.environ[L10NAPI.LANGUAGE_ENV] == 'en-US'


def test_main_preselects_language_before_import(monkeypatch):
    monkeypatch.delenv(L10NAPI.LANGUAGE_ENV, raising=False)
    main_module._preselect_language(['--lang', 'en-US'])
    assert os.environ[L10NAPI.LANGUAGE_ENV] == 'en-US'


def test_config_language_must_be_string():
    with pytest.raises(ValueError, match='system.language'):
        bootConfigAPI.validate_boot_config({
            'system': {'language': 1},
            'models': {},
            'queue': [],
        })


def test_language_environment_is_read_at_import(tmp_path):
    env = dict(os.environ)
    env['OLIVOS_LANGUAGE'] = 'en-US'
    result = subprocess.run(
        [sys.executable, '-c', 'from OlivOS.core.L10N import L10NAPI; print(L10NAPI.get_language())'],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == 'en-US'


def test_l10n_check_passes():
    result = subprocess.run(
        [sys.executable, str(ROOT / 'tools' / 'lint' / 'l10n_check.py')],
        cwd=ROOT, capture_output=True, text=True, encoding='utf-8', timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'L10N 检查通过' in result.stdout
    assert '动态翻译源已登记' in result.stdout


def test_l10n_check_reports_hardcoded_candidates():
    result = subprocess.run(
        [sys.executable, str(ROOT / 'tools' / 'lint' / 'l10n_check.py'), '--hardcoded'],
        cwd=ROOT, capture_output=True, text=True, encoding='utf-8', timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert '硬编码扫描（警告）' in result.stdout
    assert 'WebUI 硬编码扫描（警告）' in result.stdout


def test_account_metadata_keeps_ids_and_adds_labels():
    metadata = OlivOS.accountMetadataAPI.getAccountEditorMetadata('en-US')
    assert 'QQ/NapCat/默认' in metadata['type_list']
    assert metadata['type_label_list']['QQ/NapCat/默认'] == 'QQ/NapCat/Default'
    assert metadata['type_mapping_list_Entry_slot_label']['onebotV11/正向WS']['账号'] == 'Account'
    assert metadata['type_note_label_list']['QQ/NapCat/默认'] == 'Requires QQ 9.9.22 or later'


def test_all_account_presets_have_english_labels():
    labels = OlivOS.accountMetadataAPI.getAccountEditorMetadata('en-US')['type_label_list']
    missing = [name for name in OlivOS.accountMetadataAPI.accountTypeList if not labels.get(name)]
    assert missing == []
    assert all(not re.search(r'[\u4e00-\u9fff]', labels[name])
               for name in OlivOS.accountMetadataAPI.accountTypeList)


def test_account_schema_exposes_display_labels():
    L10NAPI.set_language('en-US')
    schema = OlivOS.webUI.pageAPI.account_schema()
    preset = next(item for item in schema['presets'] if item['title'] == 'QQ/NapCat/默认')
    assert preset['label'] == 'QQ/NapCat/Default'
    field = next(item for item in preset['fields'] if item['name'] == 'id')
    assert field['label'] == 'QQ number'


def test_account_schema_translates_extended_field_labels():
    L10NAPI.set_language('en-US')
    schema = OlivOS.webUI.pageAPI.account_schema()
    preset = next(item for item in schema['presets'] if item['title'] == 'Hack.Chat/私有')
    field = next(item for item in preset['extends'] if item['name'] == 'ws_path')
    assert field['label'] == 'WS address'


def test_config_validation_uses_configured_language(tmp_path):
    basic = tmp_path / 'basic.json'
    patch = tmp_path / 'patch.json'
    basic.write_text(json.dumps({
        'system': {'language': 'en-US', 'init': ['broken']},
        'models': {'broken': {'name': 'broken'}},
        'queue': [],
    }), encoding='utf-8')
    patch.write_text('{}', encoding='utf-8')

    with pytest.raises(ValueError) as error:
        bootConfigAPI.load_boot_config(str(basic), str(patch))

    assert 'Configuration error' in str(error.value)


def test_patch_can_add_optional_language():
    basic = {'system': {}, 'models': {}, 'queue': []}
    patch = {'system': {'language': 'en-US'}}

    merged = bootConfigAPI.get_patch_config(basic, patch)

    assert merged['system']['language'] == 'en-US'


def test_concurrent_entity_start_is_rejected():
    assert OlivOS.bootAPI._start_guard.acquire(blocking=False)
    try:
        with pytest.raises(RuntimeError, match='Concurrent Entity.start'):
            OlivOS.bootAPI.Entity.start(object())
    finally:
        OlivOS.bootAPI._start_guard.release()
