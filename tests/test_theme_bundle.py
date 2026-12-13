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
        for selector in _selectors(text):
            assert (f"data-theme-id='{theme_id}'" in selector or
                    f'data-theme-preview="{theme_id}"' in selector or
                    f"data-theme-preview='{theme_id}'" in selector), (theme_id, selector)


def test_theme_css_does_not_paint_other_theme_previews():
    """预览缩略图只能由各主题自己的 data-theme-preview 装饰。"""
    preview_class = re.compile(r'(?<![\w-])\.theme-preview(?:[\w-]*)')
    for theme_id in EXPECTED_IDS:
        text = (THEMES / theme_id / 'theme.css').read_text(encoding='utf-8')
        text = re.sub(r'/\*.*?\*/', '', text, flags=re.S)
        for selector in _selectors(text):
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
    assert 'pageIntros' not in app
    assert 'theme-atmosphere' not in app and 'theme-intro' not in app
    assert 'theme-atmosphere' not in index and 'theme-intro' not in index
    for text in ('经典', '青果先锋', '浓郁智能', '青果新粗野派'):
        assert f"'{text}':" not in i18n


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


def _canonical_selector(selector):
    return ' '.join(selector.replace('"', "'").split())


def _theme_rules(text):
    rules = []
    for rule in tinycss2.parse_stylesheet(text, skip_comments=True, skip_whitespace=True):
        if rule.type != 'qualified-rule':
            continue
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
        declarations = {}
        for item in tinycss2.parse_declaration_list(
                rule.content, skip_comments=True, skip_whitespace=True):
            if item.type == 'declaration':
                declarations[item.name.lower()] = tinycss2.serialize(item.value).strip()
        rules.append((selectors, declarations))
    return rules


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


def _selectors(text):
    selectors = []
    for block in text.split('}'):
        if '{' not in block:
            continue
        selector = block.rsplit('{', 1)[0].strip()
        if selector.startswith('@'):
            continue
        selectors.extend(_split_selector(selector))
    return selectors


def _split_selector(selector):
    parts, depth, quote, start = [], 0, None, 0
    for index, char in enumerate(selector):
        if quote:
            if char == quote and selector[index - 1] != '\\':
                quote = None
        elif char in ('"', "'"):
            quote = char
        elif char in '([':
            depth += 1
        elif char in ')]':
            depth -= 1
        elif char == ',' and depth == 0:
            parts.append(selector[start:index].strip())
            start = index + 1
    parts.append(selector[start:].strip())
    return [part for part in parts if part]
