"""主题源目录、生成 bundle 与宿主隔离的静态检查。"""

import json
import re
import subprocess
import sys
from pathlib import Path

import tinycss2

ROOT = Path(__file__).resolve().parents[1]
THEMES = ROOT / 'OlivOS/webUI/themes'
STATIC = ROOT / 'OlivOS/webUI/static'
sys.path.insert(0, str(ROOT / 'OlivOS/webUI'))
import themeBundleAPI  # noqa: E402
EXPECTED_IDS = [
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
    'arcaea',
]


def run_bundle(*args):
    return subprocess.run(
        [sys.executable, str(ROOT / 'tools/build/bundle_themes.py'), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding='utf-8',
    )


def test_theme_sources_are_complete_and_ordered():
    manifests = [json.loads((THEMES / theme_id / 'theme.json').read_text(encoding='utf-8'))
                 for theme_id in EXPECTED_IDS]
    assert [manifest['id'] for manifest in manifests] == EXPECTED_IDS
    assert [manifest['order'] for manifest in manifests] == sorted(
        manifest['order'] for manifest in manifests)
    for manifest in manifests:
        assert manifest['scheme'] in ('both', 'light', 'dark')
        assert set(manifest['name']) >= {'zh-CN', 'en-US'}
        assert set(manifest['description']) >= {'zh-CN', 'en-US'}
        for group in (manifest.get('tokens') or {}).values():
            for name, value in group.items():
                assert name.startswith('--')
                assert 'url(' not in value and '@import' not in value


def test_rendered_bundle_is_marked_and_complete():
    data, css, behaviors = themeBundleAPI.render_bundles()
    behavior_ids = [theme_id for theme_id in EXPECTED_IDS
                    if (THEMES / theme_id / 'theme.js').is_file()]
    for theme_id in EXPECTED_IDS:
        marker = f'/* ===== theme:{theme_id} ===== */'
        assert marker in data
        assert marker in css
    for theme_id in behavior_ids:
        assert f'/* ===== theme:{theme_id} ===== */' in behaviors
    assert data.count('/* ===== theme:') == len(EXPECTED_IDS)
    assert css.count('/* ===== theme:') == len(EXPECTED_IDS)
    assert behaviors.count('/* ===== theme:') == len(behavior_ids)
    assert 'window.OlivOSThemeBehaviors = window.OlivOSThemeBehaviors || {};' in behaviors


def test_generated_theme_assets_are_not_tracked():
    result = subprocess.run(
        ['git', 'ls-files', '--', 'OlivOS/webUI/static/themeData.js',
         'OlivOS/webUI/static/themes.css', 'OlivOS/webUI/static/themeBehaviors.js'],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding='utf-8',
    )
    assert result.returncode == 0
    assert result.stdout.strip() == ''


def test_theme_css_is_scoped_to_its_theme():
    for theme_id in EXPECTED_IDS:
        text = (THEMES / theme_id / 'theme.css').read_text(encoding='utf-8')
        for selector in _theme_selectors(text):
            assert (f"data-theme-id='{theme_id}'" in selector or
                    f"data-theme-preview='{theme_id}'" in selector), (theme_id, selector)


def test_theme_css_does_not_paint_other_theme_previews():
    """预览缩略图只能由各主题自己的 data-theme-preview 装饰。"""
    preview_class = re.compile(r'(?<![\w-])\.theme-preview(?:[\w-]*)')
    for theme_id in EXPECTED_IDS:
        text = (THEMES / theme_id / 'theme.css').read_text(encoding='utf-8')
        for selector in _theme_selectors(text):
            if not preview_class.search(selector):
                continue
            assert 'data-theme-id=' not in selector, (theme_id, selector)


def test_split_output_keeps_theme_markers(tmp_path):
    result = run_bundle('--split', str(tmp_path))
    assert result.returncode == 0, result.stdout + result.stderr
    for theme_id in EXPECTED_IDS:
        data = (tmp_path / f'theme-{theme_id}.js').read_text(encoding='utf-8')
        css = (tmp_path / f'theme-{theme_id}.css').read_text(encoding='utf-8')
        behavior = (tmp_path / f'theme-{theme_id}.behavior.js').read_text(encoding='utf-8')
        marker = f'/* ===== theme:{theme_id} ===== */'
        assert marker in data and marker in css and marker in behavior


def test_host_contains_no_theme_specific_payload():
    app = (STATIC / 'app.js').read_text(encoding='utf-8')
    index = (STATIC / 'index.html').read_text(encoding='utf-8')
    i18n = (STATIC / 'i18n.js').read_text(encoding='utf-8')
    style = (STATIC / 'style.css').read_text(encoding='utf-8')
    assert 'data-theme-id' not in style
    assert 'pageIntros' not in app
    assert 'theme-atmosphere' not in app and 'theme-intro' not in app
    assert 'theme-atmosphere' not in index and 'theme-intro' not in index
    for text in ('经典', '青果先锋', '浓郁智能', '青果新粗野派'):
        assert f"'{text}':" not in i18n


def _style_rules(text):
    return _theme_rules(text)


def test_host_style_defines_global_mono_and_warning_callout_without_theme_selector():
    style = (STATIC / 'style.css').read_text(encoding='utf-8')
    assert 'data-theme-id' not in style
    rules = _style_rules(style)
    assert any('.mono' in selectors and declarations.get('font-family') == 'var(--font-mono)'
               for selectors, declarations in rules), 'missing global .mono rule'
    assert 'color-mix(in srgb, var(--muted) 45%, var(--text))' in style
    assert '#page-scroll .opk-callout:is(.reload-callout, .opk-pending, .market-reload-callout)' in style
    assert "[data-queued='true']" in style
    assert "appearance: none;" in style
    assert '.market-guide' not in style and '.market-roadmap' not in style and '.market-actions' not in style


def test_theme_market_adaptation_contract_across_all_themes():
    style = (STATIC / 'style.css').read_text(encoding='utf-8')
    for dead in ('.market-guide', '.market-roadmap', '.market-actions'):
        assert dead not in style
    required = (
        '.market-bundle-preview',
        '.market-bundle-member-row',
        '.market-about-hero',
        '.market-about-title',
        '.market-quote',
        '.opk-batch-summary',
        '.opk-plan-group',
        '.opk-batch-empty',
        '.market-source-edit-card',
        '.market-tag',
        '.market-flag',
        '.market-badge',
        '.opk-badge',
        '.market-pagination',
    )
    for theme_id in EXPECTED_IDS:
        text = (THEMES / theme_id / 'theme.css').read_text(encoding='utf-8')
        for dead in ('.market-guide', '.market-roadmap', '.market-actions',
                     '#account-info-dialog', '#menu-dialog',
                     '#plugin-accounts-dialog', '#account-plugins-dialog'):
            assert dead not in text, (theme_id, dead)
        for selector in required:
            assert selector in text, (theme_id, selector)
        rules = _style_rules(text)
        assert any('market-card-title-btn' in selector
                   and declarations.get('font-family') == 'var(--font-display)'
                   for selectors, declarations in rules for selector in selectors), theme_id
        if theme_id in ('classic', 'fluent', 'dashboard', 'metro',
                        'golden-strawberry', 'delicious-fruit', 'lanota', 'arcaea'):
            assert '.opk-file-card.is-selected' in text, theme_id
        if theme_id in ('fluent', 'dashboard', 'olivos-tech', 'olivos-neo-brutalism', 'console', 'metro',
                        'golden-strawberry', 'delicious-fruit', 'lanota', 'arcaea'):
            assert '.metric-card' in text, theme_id
        if theme_id in ('fluent', 'olivos-tech', 'olivos-neo-brutalism', 'dashboard', 'console', 'olivos-avant-garde',
                        'golden-strawberry', 'delicious-fruit', 'lanota', 'arcaea'):
            assert 'dialog' in text, theme_id
    metro_tokens = json.loads((THEMES / 'metro' / 'theme.json').read_text(encoding='utf-8'))['tokens']['shared']
    assert metro_tokens['--nav-active-bg'] != 'transparent'
    assert metro_tokens['--nav-hover-bg'] != 'transparent'
    assert metro_tokens['--nav-indicator-width'] != '0'


def test_bundle_member_status_bars_share_notification_indicator_contract():
    style = (STATIC / 'style.css').read_text(encoding='utf-8')
    rules = _style_rules(style)
    indicator_declarations = {}
    pseudo_declarations = {}
    for selectors, declarations in rules:
        if '.notification-item' in selectors and '--notification-indicator-width' in declarations:
            assert '.market-bundle-member-row' in selectors
            indicator_declarations.update(declarations)
        if '.notification-item::before' in selectors:
            assert '.market-bundle-member-row::before' in selectors
            pseudo_declarations.update(declarations)
    assert indicator_declarations.get('--notification-indicator-card-radius') == 'var(--radius-surface)'
    assert pseudo_declarations.get('background') == 'var(--toast-color)'
    assert '--notification-indicator-card-radius' in pseudo_declarations.get('top', '')
    assert '--notification-indicator-card-radius' in pseudo_declarations.get('bottom', '')
    assert '--notification-indicator-card-radius' in pseudo_declarations.get('width', '')

    member_declarations = {}
    status_tokens = {
        'is-up_to_date': 'var(--toast-success)',
        'is-updatable': 'var(--accent)',
        'is-missing': 'var(--accent)',
        'is-unavailable': 'var(--toast-warning)',
        'is-source_occupied': 'var(--toast-warning)',
        'is-blocked': 'var(--toast-error)',
    }
    status_declarations = {status: [] for status in status_tokens}
    for selectors, declarations in rules:
        for selector in selectors:
            if selector == '.market-bundle-member-row':
                member_declarations.update(declarations)
            if selector.startswith('.market-bundle-member-row.is-'):
                assert 'border-inline-start' not in declarations, selector
            for status in status_tokens:
                if selector == f'.market-bundle-member-row.{status}':
                    status_declarations[status].append(declarations)
    assert member_declarations.get('position') == 'relative'
    assert member_declarations.get('--toast-color') == 'transparent'
    assert member_declarations.get('--notification-indicator-card-radius') == 'var(--radius-panel)'
    for status, token in status_tokens.items():
        matched = status_declarations[status]
        assert matched and all(decl.get('--toast-color') == token for decl in matched), (status, matched)


def test_prompt_boxes_do_not_render_left_indicator_bars():
    """提示框、警告卡和浮动操作条统一使用完整边框，不再用贯穿的左侧提示条。"""
    tokens = (
        '.opk-callout', '.opk-pending', '.opk-binary-warning',
        '#plugin-batch-dialog .opk-card.opk-batch-card.is-delete',
        '.opk-card.has-errors', '#account-info-note', '.floating-dirty-bar',
    )
    forbidden = (
        'border-left', 'border-inline-start', 'border-left-width',
        'border-left-color', 'border-inline-start-color',
    )

    def assert_clean(source, rules):
        for selectors, declarations in rules:
            for selector in selectors:
                if not any(token in selector for token in tokens):
                    continue
                hit = [name for name in forbidden if name in declarations]
                assert not hit, (source, selector, hit)

    assert_clean('style.css', _style_rules((STATIC / 'style.css').read_text(encoding='utf-8')))
    for theme_id in EXPECTED_IDS:
        text = (THEMES / theme_id / 'theme.css').read_text(encoding='utf-8')
        assert_clean(theme_id, _style_rules(text))
        assert '.floating-dirty-bar::before' not in text, theme_id


def test_market_filter_hover_does_not_override_selected_state():
    style = (STATIC / 'style.css').read_text(encoding='utf-8')
    hover_rules = []
    for selectors, declarations in _style_rules(style):
        for selector in selectors:
            if selector.startswith('.market-filter-row:hover'):
                hover_rules.append((selector, declarations))
    assert hover_rules, 'missing market filter hover rule'
    for selector, declarations in hover_rules:
        assert ':not(:disabled, .is-active)' in selector, selector
        assert declarations.get('background') == 'var(--hover)', selector
    active_hover = None
    for selectors, declarations in _style_rules(style):
        if '.market-filter-row.is-active:hover:not(:disabled)' in selectors:
            active_hover = declarations
            break
    assert active_hover is not None, 'missing active market filter hover rule'
    assert active_hover.get('background') == 'var(--selected-bg)', active_hover


def test_theme_market_hover_selectors_exclude_link_and_filter_controls():
    excluded = (
        'market-card-title-btn',
        'market-dep-link',
        'market-filter-row',
        'market-filter-group-toggle',
    )
    for theme_id in ('olivos-neo-brutalism', 'olivos-avant-garde'):
        text = (THEMES / theme_id / 'theme.css').read_text(encoding='utf-8')
        matched = []
        for selectors, declarations in _style_rules(text):
            if 'box-shadow' not in declarations:
                continue
            for selector in selectors:
                if '#page-scroll' in selector and 'button:not(' in selector:
                    matched.append(selector)
                    for cls in excluded:
                        assert f':not(.{cls})' in selector, (theme_id, cls, selector)
        assert matched, theme_id


def test_avant_garde_dashboard_action_buttons_are_themed():
    text = (THEMES / 'olivos-avant-garde' / 'theme.css').read_text(encoding='utf-8')
    base = ":root[data-theme-id='olivos-avant-garde'] #dashboard-restart"
    expected = {
        base: {
            'background': '#fff5dc',
            'border-color': 'transparent',
            'color': '#8a5a00',
        },
        f'{base}:hover:not(:disabled)': {
            'background': '#ffedbf',
            'border-color': 'transparent',
            'color': '#7a4f00',
        },
        f'{base}:active:not(:disabled)': {
            'background': '#ffe4a1',
            'border-color': 'transparent',
            'color': '#7a4f00',
        },
    }
    for selector, declarations in expected.items():
        actual = _theme_rule(text, selector)
        for name, value in declarations.items():
            assert actual.get(name) == value, (selector, name, actual)


def test_avant_garde_primary_buttons_use_white_text():
    text = (THEMES / 'olivos-avant-garde' / 'theme.css').read_text(encoding='utf-8')
    panel = ":root[data-theme-id='olivos-avant-garde'] .panel"
    dialog = ":root[data-theme-id='olivos-avant-garde'] dialog"
    found = False
    for selectors, declarations in _theme_rules(text):
        if declarations.get('--primary-text') == '#ffffff':
            found = True
            assert panel in selectors, selectors
            assert dialog in selectors, selectors
        assert declarations.get('--primary-text') != '#002b3e'
    assert found, 'white primary text token not found'


def test_avant_garde_switch_thumb_is_white():
    text = (THEMES / 'olivos-avant-garde' / 'theme.css').read_text(encoding='utf-8')
    switch = ":root[data-theme-id='olivos-avant-garde'] .switch:checked"
    assert _theme_rule(text, switch).get('--switch-thumb') == '#ffffff'
    for _, declarations in _theme_rules(text):
        assert declarations.get('--switch-thumb') != '#003044'


def test_avant_garde_account_select_all_matches_toolbar_buttons():
    text = (THEMES / 'olivos-avant-garde' / 'theme.css').read_text(encoding='utf-8')
    base = ":root[data-theme-id='olivos-avant-garde'] .account-select-all-control"
    normal = _theme_rule(text, base)
    assert normal.get('background') == '#ffffff'
    assert normal.get('border-color') == 'transparent'
    assert normal.get('box-shadow') == 'var(--button-glow)'

    hover = _theme_rule(text, f'{base}:has(input:not(:disabled)):hover')
    assert hover.get('background') == '#eaf9ff'
    assert hover.get('border-color') == 'transparent'
    assert hover.get('box-shadow') == 'var(--button-glow-hover)'

    active = _theme_rule(text, f'{base}:has(input:not(:disabled)):active')
    assert active.get('background') == '#d9f2ff'
    assert active.get('border-color') == 'transparent'
    assert active.get('transform') == 'translate(2px, 2px)'
    assert active.get('box-shadow') == 'var(--button-glow-active)'

    disabled = _theme_rule(text, f'{base}:has(input:disabled)')
    assert disabled.get('background') == '#ffffff'
    assert disabled.get('border-color') == 'transparent'
    assert disabled.get('box-shadow') == 'var(--button-glow)'
    assert disabled.get('transform') == 'none'
    assert disabled.get('cursor') == 'not-allowed'


def test_plugin_accounts_styles_preserve_selected_and_hover_states():
    """分账号弹窗样式不得出现选中态 hover 特异性反转，且悬停边框不可丢失。"""
    text = (STATIC / 'style.css').read_text(encoding='utf-8')
    rules = _theme_rules(text)

    account_hover_rules = [
        selector
        for selectors, _ in rules
        for selector in selectors
        if '.account-plugins-account-item' in selector and ':hover' in selector
    ]
    assert account_hover_rules, 'missing .account-plugins-account-item hover rule'
    for selector in account_hover_rules:
        assert "[aria-selected='true']" in selector and ':not(' in selector, selector

    disabled_index = None
    hover_index = None
    hover_declarations = None
    for index, (selectors, declarations) in enumerate(rules):
        if '.plugin-accounts-row.is-disabled' in selectors:
            disabled_index = index
        if '.plugin-accounts-row:hover' in selectors:
            hover_index = index
            hover_declarations = declarations
    assert disabled_index is not None, 'missing .plugin-accounts-row.is-disabled rule'
    assert hover_index is not None, 'missing .plugin-accounts-row:hover rule'
    assert disabled_index < hover_index, 'disabled row background overrides hover state'
    assert hover_declarations.get('border-color') != 'var(--primary-border)', hover_declarations


def test_theme_css_does_not_override_plugin_accounts_row_states():
    """所有内置主题给 .plugin-accounts-row 设底色时必须让出 :hover 与 .is-disabled 状态。"""
    row_ref = re.compile(r'\.plugin-accounts-row(?![\w-])')
    row_guarded = re.compile(
        r'\.plugin-accounts-row(?::not\(:hover\):not\(\.is-disabled\)|:not\(\.is-disabled\):not\(:hover\))'
    )
    for theme_id in EXPECTED_IDS:
        text = (THEMES / theme_id / 'theme.css').read_text(encoding='utf-8')
        for selectors, declarations in _theme_rules(text):
            if 'background' not in declarations and 'background-color' not in declarations:
                continue
            for selector in selectors:
                if not row_ref.search(selector):
                    continue
                assert len(row_ref.findall(selector)) == len(row_guarded.findall(selector)), (
                    theme_id, selector, declarations
                )


def test_theme_settings_adaptation_contract_across_all_themes():
    """所有内置主题与行为脚本均须适配设置中心，且提示框/向导/确认框不使用左侧提示条。"""
    required_selectors = (
        '.settings-mode-switch',
        '.settings-card',
        '.settings-subcard',
        '.settings-radio-card',
        '.settings-wizard',
        '.settings-island-card',
        '.settings-raw-panel',
        '.settings-raw-editor',
        '.settings-diag-item',
        '.settings-diff-panel',
        '.settings-status-badge',
        '.settings-chip',
        '.settings-banner',
        '.settings-proxy-notice',
        '.settings-status-proxy',
        '.settings-dirty-bar',
        '.settings-confirm-box',
        '.settings-restart-card',
    )
    prompt_tokens = (
        '.settings-banner',
        '.settings-proxy-notice',
        '.settings-wizard',
        '.settings-confirm-box',
        '.settings-dirty-bar',
    )
    forbidden_left_border = (
        'border-left',
        'border-inline-start',
        'border-left-width',
        'border-left-color',
        'border-inline-start-color',
    )

    def assert_no_left_bar(source, rules):
        for selectors, declarations in rules:
            for selector in selectors:
                if not any(token in selector for token in prompt_tokens):
                    continue
                hit = [name for name in forbidden_left_border if name in declarations]
                assert not hit, (source, selector, hit)

    style_text = (STATIC / 'style.css').read_text(encoding='utf-8')
    assert_no_left_bar('style.css', _style_rules(style_text))
    assert '.settings-dirty-bar::before' not in style_text
    assert '.settings-proxy-notice::before' not in style_text

    for theme_id in EXPECTED_IDS:
        text = (THEMES / theme_id / 'theme.css').read_text(encoding='utf-8')
        rules = _style_rules(text)
        for selector in required_selectors:
            assert selector in text, (theme_id, selector)
        assert_no_left_bar(theme_id, rules)
        assert '.settings-dirty-bar::before' not in text, theme_id
        assert '.settings-banner::before' not in text, theme_id
        assert '.settings-proxy-notice::before' not in text, theme_id
        assert '.settings-wizard::before' not in text, theme_id
        assert any(
            'settings-card-title' in selector
            and declarations.get('font-family') == 'var(--font-display)'
            for selectors, declarations in rules
            for selector in selectors
        ), theme_id

    for theme_id in ('olivos-neo-brutalism', 'olivos-avant-garde'):
        text = (THEMES / theme_id / 'theme.css').read_text(encoding='utf-8')
        for selectors, declarations in _style_rules(text):
            if 'box-shadow' not in declarations:
                continue
            for selector in selectors:
                if '#page-scroll' in selector and 'button:not(' in selector:
                    for cls in ('settings-chip-remove', 'settings-reset-btn', 'settings-diag-item'):
                        assert f':not(.{cls})' in selector, (theme_id, cls, selector)

    dense_plus_js = (THEMES / 'dense-ai-plus' / 'theme.js').read_text(encoding='utf-8')
    assert re.search(r'\bsettings\s*:', dense_plus_js), 'dense-ai-plus/theme.js missing settings intro'
    assert "'zh-CN':" in dense_plus_js and "'en-US':" in dense_plus_js

    prts_js = (THEMES / 'prts' / 'theme.js').read_text(encoding='utf-8')
    assert re.search(r"\bsettings\s*:\s*'09'", prts_js), 'prts/theme.js missing settings code 09'
    assert re.search(r"\bsettings\s*:\s*'(?:SETTINGS|CONFIG)'", prts_js), 'prts/theme.js missing settings name'
    assert "'settings'" in prts_js, 'prts/theme.js missing settings in footerPages'

    tt_js = (THEMES / 'tactical-terminal' / 'theme.js').read_text(encoding='utf-8')
    assert re.search(r"\bsettings\s*:\s*'SETTINGS / 09'", tt_js), 'tactical-terminal/theme.js missing settings code'
    assert "'settings'" in tt_js, 'tactical-terminal/theme.js missing settings in footerPages'


def test_golden_strawberry_and_delicious_fruit_static_contracts():
    expected = {
        'golden-strawberry': {
            'order': 130,
            'name': {'zh-CN': '金草莓', 'en-US': 'Golden Strawberry'},
            'description': {'zh-CN': '只需呼吸。', 'en-US': 'Just breathe.'},
            'preview_light_bg': '#fafafa',
            'preview_dark_bg': '#0a0a0a',
            'js_markers': ("'golden-strawberry'", 'crispEdges', 'unmount', 'gs-atmosphere', '"rainbow"'),
        },
        'delicious-fruit': {
            'order': 140,
            'name': {'zh-CN': '美味水果', 'en-US': 'Delicious Fruit'},
            'description': {
                'zh-CN': '哎，我真的是服了，大明星主题啊。',
                'en-US': 'Oh come on, seriously? A superstar theme?!',
            },
            'preview_light_bg': '#f0f0f0',
            'preview_dark_bg': '#292929',
            'js_markers': ("'delicious-fruit'", 'crispEdges', 'unmount', 'df-atmosphere', 'df-header-apple'),
        },
        'lanota': {
            'order': 150,
            'name': {'zh-CN': '调律诗篇', 'en-US': 'Lanota'},
            'description': {
                'zh-CN': '人类在神圣的沉默当中学会历史',
                'en-US': 'History is learned through sacred silence.',
            },
            'preview_light_bg': '#e4d2b0',
            'preview_dark_bg': '#15131c',
            'js_markers': (
                "'lanota'",
                'unmount',
                'ln-atmosphere',
                'ln-harmony-canvas',
                'ln-card-crystal',
                'Harmony!!',
            ),
        },
        'arcaea': {
            'order': 160,
            'name': {'zh-CN': '韵律源点', 'en-US': 'Arcaea'},
            'description': {
                'zh-CN': '两个少女前往探索一个支离破碎的世界。那里伴随着一个声音：一段尘封的过往即将被揭开……',
                'en-US': 'Two young girls explore a shattered world—filled with sound: a past to be uncovered',
            },
            'preview_light_bg': '#e7ebf8',
            'preview_dark_bg': '#110d1f',
            'js_markers': (
                "'arcaea'",
                'unmount',
                'arc-atmosphere',
                'arc-pure-canvas',
                'arc-card-diamond',
                'PURE',
            ),
        },
    }
    for theme_id, spec in expected.items():
        manifest = json.loads((THEMES / theme_id / 'theme.json').read_text(encoding='utf-8'))
        assert manifest['id'] == theme_id
        assert manifest['order'] == spec['order']
        assert manifest['apiVersion'] == 1
        assert manifest['scheme'] == 'both'
        assert manifest['name'] == spec['name']
        assert manifest['description'] == spec['description']
        assert manifest['tokens']['shared'].get('--motion-scale') == '1'
        assert manifest['tokens']['light'] and manifest['tokens']['dark']
        assert manifest['preview']['tokens']['--preview-bg'] == spec['preview_light_bg']
        assert manifest['preview']['dark']['--preview-bg'] == spec['preview_dark_bg']
        for group in (manifest.get('preview') or {}).values():
            for name, value in group.items():
                assert name.startswith('--')
                assert 'url(' not in value and '@import' not in value and 'expression(' not in value
        behavior = (THEMES / theme_id / 'theme.js').read_text(encoding='utf-8')
        behavior_code = re.sub(r'//[^\n]*|/\*.*?\*/', '', behavior, flags=re.S).lower()
        assert '<style' not in behavior_code and "createelement('style')" not in behavior_code, theme_id
        assert 'createelement("style")' not in behavior_code, theme_id
        assert 'mount(' in behavior and 'update(' in behavior and 'unmount' in behavior, theme_id
        for marker in spec['js_markers']:
            assert marker in behavior, (theme_id, marker)

    gs_manifest = json.loads((THEMES / 'golden-strawberry' / 'theme.json').read_text(encoding='utf-8'))
    gs_css = (THEMES / 'golden-strawberry' / 'theme.css').read_text(encoding='utf-8')
    gs_js = (THEMES / 'golden-strawberry' / 'theme.js').read_text(encoding='utf-8')
    assert gs_manifest['tokens']['shared']['--nav-indicator-width'] == '0'
    assert gs_manifest['tokens']['light']['--success'] == '#116932'
    assert gs_manifest['tokens']['light']['--gs-gm-green'] == '#116932'
    assert 'pruneDisconnectedBerries' in gs_js
    assert 'gs-dashboard-hero' not in gs_js and 'gs-dashboard-hero' not in gs_css
    assert 'gs-motion-toggle' not in gs_js and 'gs-motion-toggle' not in gs_css
    assert 'madeline_dash' in gs_js and 'badeline_hover' in gs_js
    assert 'theo_selfie' in gs_js and 'granny_laugh' in gs_js
    assert re.search(r'\.account-card:where\(\s*:not\(', gs_css)

    df_manifest = json.loads((THEMES / 'delicious-fruit' / 'theme.json').read_text(encoding='utf-8'))
    df_css = (THEMES / 'delicious-fruit' / 'theme.css').read_text(encoding='utf-8')
    df_js = (THEMES / 'delicious-fruit' / 'theme.js').read_text(encoding='utf-8')
    assert df_manifest['tokens']['shared']['--nav-indicator-width'] == '0'
    assert df_manifest['tokens']['dark']['--log-level-fatal'] == '#ff7a96'
    assert '#page-scroll' not in df_css
    assert ':is(#shell, #login, #loading)' in df_css
    assert 'kid_jump' in df_js and 'cloud_classic' in df_js
    assert 'tree_apple' in df_js and 'brick_grass' in df_js and 'spike_up' in df_js
    assert 'save_red' in df_js and 'save_green' in df_js
    assert 'df-page-footer' in df_js and 'df-page-footer' in df_css
    for removed in ('df-skin-tag', 'df-fx-toggle', 'df-spark-layer', 'df-spark'):
        assert removed not in df_js and removed not in df_css, removed

    ln_manifest = json.loads((THEMES / 'lanota' / 'theme.json').read_text(encoding='utf-8'))
    ln_css = (THEMES / 'lanota' / 'theme.css').read_text(encoding='utf-8')
    ln_js = (THEMES / 'lanota' / 'theme.js').read_text(encoding='utf-8')
    assert ln_manifest['tokens']['shared']['--nav-indicator-width'] == '0'
    assert ln_manifest['tokens']['shared']['--nav-indicator-radius'] == '0'
    assert ln_manifest['tokens']['shared']['--nav-indicator-glow'] == 'none'
    assert ln_manifest['tokens']['light']['--brand'] == '#600400'
    assert ln_manifest['tokens']['light']['--ln-info'] == '#185e91'
    assert ln_manifest['tokens']['light']['--log-level-warn'] == '#823800'
    assert ln_manifest['tokens']['light']['--toast-warning'] == '#823800'
    assert ln_manifest['tokens']['dark']['--ln-info'] == '#58c0f2'
    assert ln_manifest['tokens']['dark']['--log-level-warn'] == '#f6bd4c'
    assert '#page-scroll' not in ln_css
    assert ':is(#shell, #login, #loading)' in ln_css
    assert 'border-image-source' in ln_css
    assert '.panel:not(.output)::before' in ln_css
    assert '.ln-harmony-canvas[popover]' in ln_css
    assert '·' not in json.dumps(ln_manifest, ensure_ascii=False)
    for forbidden_label in ('WHISPER', 'ACOUSTIC', 'ULTRA', 'MASTER'):
        assert forbidden_label not in json.dumps(ln_manifest, ensure_ascii=False)
        assert forbidden_label not in ln_js

    arc_manifest = json.loads((THEMES / 'arcaea' / 'theme.json').read_text(encoding='utf-8'))
    arc_css = (THEMES / 'arcaea' / 'theme.css').read_text(encoding='utf-8')
    arc_js = (THEMES / 'arcaea' / 'theme.js').read_text(encoding='utf-8')
    assert arc_manifest['tokens']['shared']['--nav-indicator-width'] == '0'
    assert arc_manifest['tokens']['shared']['--nav-indicator-radius'] == '0'
    assert arc_manifest['tokens']['shared']['--nav-indicator-glow'] == 'none'
    assert arc_manifest['tokens']['light']['--brand'] == '#34333e'
    assert arc_manifest['tokens']['light']['--arc-info'] == '#1472a6'
    assert arc_manifest['tokens']['light']['--log-level-warn'] == '#8f4900'
    assert arc_manifest['tokens']['light']['--toast-warning'] == '#8f4900'
    assert arc_manifest['tokens']['dark']['--brand'] == '#f6e8ff'
    assert arc_manifest['tokens']['dark']['--arc-info'] == '#5cc8f2'
    assert arc_manifest['tokens']['dark']['--log-level-warn'] == '#f6bf4f'
    assert arc_manifest['tokens']['dark']['--toast-warning'] == '#f6bf4f'
    assert '#page-scroll' not in arc_css
    assert ':is(#shell, #login, #loading)' in arc_css
    assert 'border-image-source' in arc_css
    assert '.arc-pure-canvas[popover]' in arc_css
    assert '·' not in json.dumps(arc_manifest, ensure_ascii=False)
    for forbidden_label in ('PAST', 'PRESENT', 'FUTURE', 'BEYOND', 'ETERNAL'):
        assert forbidden_label not in json.dumps(arc_manifest, ensure_ascii=False)
        assert forbidden_label not in arc_js


_CONDITIONAL_AT_RULES = {'media', 'supports', 'container', 'layer', 'scope'}


def _canonical_selector(selector):
    return ' '.join(selector.replace('"', "'").split())


def _rule_selectors(rule):
    selectors = []
    current = []
    for token in rule.prelude:
        if token.type == 'literal' and token.value == ',':
            selector = tinycss2.serialize(current).strip()
            if selector:
                selectors.append(_canonical_selector(selector))
            current = []
        else:
            current.append(token)
    selector = tinycss2.serialize(current).strip()
    if selector:
        selectors.append(_canonical_selector(selector))
    return selectors


def _theme_rules(text):
    rules = []
    for rule in tinycss2.parse_stylesheet(text, skip_comments=True, skip_whitespace=True):
        if rule.type != 'qualified-rule':
            continue
        declarations = {}
        for item in tinycss2.parse_declaration_list(
                rule.content, skip_comments=True, skip_whitespace=True):
            if item.type == 'declaration':
                declarations[item.name.lower()] = tinycss2.serialize(item.value).strip()
        rules.append((_rule_selectors(rule), declarations))
    return rules


def _theme_selectors(text):
    selectors = []

    def walk(rules):
        for rule in rules:
            if rule.type == 'qualified-rule':
                selectors.extend(_rule_selectors(rule))
            elif rule.type == 'at-rule' and rule.lower_at_keyword in _CONDITIONAL_AT_RULES:
                if rule.content is not None:
                    walk(tinycss2.parse_rule_list(
                        rule.content, skip_comments=True, skip_whitespace=True))

    walk(tinycss2.parse_stylesheet(text, skip_comments=True, skip_whitespace=True))
    return selectors


def _theme_rule(text, selector):
    merged = None
    for selectors, declarations in _theme_rules(text):
        if selector in selectors:
            if merged is None:
                merged = {}
            merged.update(declarations)
    if merged is None:
        raise AssertionError(f'active theme rule not found: {selector}')
    return merged
