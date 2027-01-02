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
    # --hardcoded 会多次全仓 AST 扫描，慢速 CI runner（macos-26-intel）上可能超过 30 秒。
    result = subprocess.run(
        [sys.executable, str(ROOT / 'tools' / 'lint' / 'l10n_check.py'), '--hardcoded'],
        cwd=ROOT, capture_output=True, text=True, encoding='utf-8', timeout=120,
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


@pytest.mark.parametrize('raw,expected', [
    ('zh_CN.UTF-8', 'zh-CN'),
    ('zh-TW', 'zh-CN'),
    ('en_GB.UTF-8', 'en-US'),
    ('en-AU', 'en-US'),
    ('ja_JP.UTF-8', 'en-US'),
    ('fr-FR', 'en-US'),
    ('C', None),
    ('POSIX', None),
    ('', None),
])
def test_normalize_language_tag_falls_back_to_english_for_other_locales(raw, expected):
    assert L10NAPI.normalize_language_tag(raw) == expected
    assert main_module._normalize_language_tag(raw) == expected


def test_detect_system_language_uses_locale_env_and_defaults_english(monkeypatch):
    monkeypatch.setenv('LC_ALL', 'ja_JP.UTF-8')
    assert L10NAPI.detect_system_language() == 'en-US'
    assert main_module._detect_system_language() == 'en-US'
    monkeypatch.setenv('LC_ALL', 'zh_CN.UTF-8')
    assert L10NAPI.detect_system_language() == 'zh-CN'
    assert main_module._detect_system_language() == 'zh-CN'


def test_startup_message_follows_os_language_when_env_unset(monkeypatch):
    monkeypatch.delenv('OLIVOS_LANGUAGE', raising=False)
    monkeypatch.setenv('LC_ALL', 'ja_JP.UTF-8')
    assert main_module._startup_message('中文', 'English') == 'English'
    monkeypatch.setenv('LC_ALL', 'zh_CN.UTF-8')
    assert main_module._startup_message('中文', 'English') == '中文'


def test_account_metadata_l10n_uses_unified_catalog():
    from OlivOS.core.core import accountMetadataL10N
    assert accountMetadataL10N.ACCOUNT_METADATA_EN['QQ/NapCat/默认'] == 'QQ/NapCat/Default'
    assert accountMetadataL10N.get_label('QQ/NapCat/默认', 'en-US') == 'QQ/NapCat/Default'
    assert accountMetadataL10N.get_label('QQ/NapCat/默认', 'zh-CN') == 'QQ/NapCat/默认'
    assert 'QQ/NapCat/Default' in L10NDataAPI.dictL10NSTR['en-US'].values()


def test_metadata_event_templates_follow_language():
    patch = {'nickname': 'Alice', 'user_id': '42', 'message': 'hi'}
    group_patch = {'host_id': 'guild-1', 'group_id': 'chan-2', 'nickname': 'Alice', 'user_id': '42', 'message': 'hi'}
    L10NAPI.set_language('en-US')
    assert OlivOS.metadataAPI.getTextByMetaTableFormat(
        OlivOS.metadataAPI.globalMetaTable, 'event_private_message_log', patch
    ) == 'User[Alice](42) : hi'
    assert OlivOS.metadataAPI.getTextByMetaTableFormat(
        OlivOS.metadataAPI.globalMetaTable, 'event_group_message_log', group_patch
    ) == 'Host(guild-1) Group(chan-2) User[Alice](42) : hi'
    L10NAPI.set_language('zh-CN')
    assert OlivOS.metadataAPI.getTextByMetaTableFormat(
        OlivOS.metadataAPI.globalMetaTable, 'event_private_message_log', patch
    ) == '用户[Alice](42)：hi'
    assert OlivOS.metadataAPI.getTextByMetaTableFormat(
        OlivOS.metadataAPI.globalMetaTable, 'event_group_message_log', group_patch
    ) == '社区(guild-1) 群组(chan-2) 用户[Alice](42)：hi'
    for key in ('metadataAPI_0003', 'metadataAPI_0006', 'metadataAPI_0012', 'metadataAPI_0019'):
        text = L10NDataAPI.dictL10NSTR['zh-CN'][key]
        assert '社区({host_id})' in text
        assert '宿主({host_id})' not in text


def test_version_slogan_and_market_metadata_follow_language():
    L10NAPI.set_language('en-US')
    assert OlivOS.webUI.pageAPI._version_fields()['version_slogan'] == 'Contingency Protocol'
    mirrors_en = OlivOS.webUI.pluginMarketAPI.merge_mirrors_list(None, [])
    direct_en = next(item for item in mirrors_en if item['id'] == 'direct')
    assert direct_en['name'] == 'GitHub Direct'
    assert OlivOS.webUI.pluginMarketAPI._localize_builtin_source_name(
        'olivos-official', 'OlivOS 官方插件源'
    ) == 'OlivOS Official Plugin Source'

    L10NAPI.set_language('zh-CN')
    assert OlivOS.webUI.pageAPI._version_fields()['version_slogan'] == '肃正协议'
    mirrors_zh = OlivOS.webUI.pluginMarketAPI.merge_mirrors_list(None, [])
    direct_zh = next(item for item in mirrors_zh if item['id'] == 'direct')
    assert direct_zh['name'] == 'GitHub 直连'


def test_webui_manifest_uses_accept_language_and_defaults_english(tmp_path):
    from webui_test_support import make_host

    host = make_host(tmp_path)
    client = host.app.test_client()
    ja = client.get('/manifest.webmanifest', headers={'Accept-Language': 'ja-JP,ja;q=0.9'})
    assert ja.status_code == 200
    assert json.loads(ja.get_data(as_text=True))['lang'] == 'en-US'
    assert json.loads(ja.get_data(as_text=True))['description'] == 'OlivOS Core Interaction Stack WebUI'
    zh = client.get('/manifest.webmanifest', headers={'Accept-Language': 'zh-TW,zh;q=0.9'})
    assert zh.status_code == 200
    assert json.loads(zh.get_data(as_text=True))['lang'] == 'zh-CN'
    assert json.loads(zh.get_data(as_text=True))['description'] == 'OlivOS 青果核心交互栈 WebUI'


def test_theme_bundle_api_works_without_olivos_package(tmp_path):
    script = (
        'import sys\n'
        'from pathlib import Path\n'
        f'sys.path.insert(0, {str(ROOT / "OlivOS/webUI")!r})\n'
        'import themeBundleAPI\n'
        'assert "OlivOS" not in sys.modules\n'
        f'themeBundleAPI.SOURCE = Path({str(tmp_path)!r})\n'
        'sub = themeBundleAPI.SOURCE / "broken"\n'
        'sub.mkdir()\n'
        'try:\n'
        '    themeBundleAPI.load_themes()\n'
        'except ValueError as exc:\n'
        '    assert "theme.json missing:" in str(exc) and "broken" in str(exc), str(exc)\n'
        'else:\n'
        '    raise AssertionError("expected ValueError")\n'
        'assert "OlivOS" not in sys.modules\n'
    )
    result = subprocess.run(
        [sys.executable, '-I', '-c', script],
        cwd=tmp_path, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr

    # 进程内已加载 OlivOS 时仍应使用真实 L10NAPI 翻译
    from OlivOS.webUI import themeBundleAPI
    L10NAPI.set_language('zh-CN')
    original_source = themeBundleAPI.SOURCE
    try:
        themeBundleAPI.SOURCE = tmp_path / 'nonexistent'
        with pytest.raises(ValueError, match='缺少主题源码目录'):
            themeBundleAPI.load_themes()
    finally:
        themeBundleAPI.SOURCE = original_source


def test_opk_warnings_and_errors_follow_active_language():
    from OlivOS.core.core import opkAPI
    manifest = {
        'name': 'Demo',
        'namespace': 'DemoPlugin',
        'priority': 1000,
        'support': ['all'],
        'compatible_svn': 100,
    }
    L10NAPI.set_language('zh-CN')
    _, warnings_zh = opkAPI.validate_manifest(manifest, 'DemoPlugin')
    assert warnings_zh == ['app.json 的 compatible_svn 100 面向旧版 OlivOS']
    L10NAPI.set_language('en-US')
    _, warnings_en = opkAPI.validate_manifest(manifest, 'DemoPlugin')
    assert warnings_en == ['app.json compatible_svn 100 targets an old OlivOS version']


def test_config_propagated_language_does_not_trigger_env_override():
    from OlivOS.core.boot import bootSettingsAPI
    applied = bootConfigAPI.apply_config_language({'system': {'language': 'zh-CN'}})
    assert applied == 'zh-CN'
    assert os.environ[L10NAPI.LANGUAGE_ENV] == 'zh-CN'
    assert L10NAPI.is_env_language_override() is False
    assert bootSettingsAPI.resolve_env_override('system.language') is None

    # 同一进程内再次按新配置加载时，不应被自身传播出的环境变量锁死
    applied_again = bootConfigAPI.apply_config_language({'system': {'language': 'en-US'}})
    assert applied_again == 'en-US'
    assert L10NAPI.get_language() == 'en-US'
    assert bootSettingsAPI.resolve_env_override('system.language') is None

    # 外部环境变量覆盖仍应被正确识别
    os.environ[L10NAPI.LANGUAGE_ENV] = 'zh-CN'
    assert L10NAPI.is_env_language_override() is True
    assert bootSettingsAPI.resolve_env_override('system.language') == L10NAPI.LANGUAGE_ENV
