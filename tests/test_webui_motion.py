# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   tests/test_webui_motion.py
@Author    :   Desom-fu
@Contact   :   desom233@outlook.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   WebUI 轻量动效令牌、异步状态保护与样式契约测试
'''

import json
import re
from pathlib import Path

import pytest

from test_plugin_accounts import run_frontend_scenario

REPO_ROOT = Path(__file__).resolve().parents[1]
WEBUI_STATIC = REPO_ROOT / 'OlivOS/webUI/static'
STYLE_CSS = WEBUI_STATIC / 'style.css'
CONSOLE_THEME_JSON = REPO_ROOT / 'OlivOS/webUI/themes/console/theme.json'

_MOTION_CLOCK_JS = r"""
function installMotionClock(h, { scale = '1', reduced = false, hasGetComputedStyle = true } = {}) {
  const { ctx } = h;
  let now = 0;
  let nextId = 1;
  const timers = new Map();
  ctx.matchMedia = (query) => ({
    matches: reduced && String(query).includes('prefers-reduced-motion'),
    addEventListener() {},
  });
  if (hasGetComputedStyle) {
    ctx.getComputedStyle = () => ({
      getPropertyValue: (name) => (name === '--motion-scale' ? scale : ''),
    });
  }
  ctx.setTimeout = (fn, delay = 0) => {
    const id = nextId++;
    timers.set(id, { at: now + Math.max(0, Number(delay) || 0), fn });
    return id;
  };
  ctx.clearTimeout = (id) => {
    timers.delete(id);
  };
  return {
    pendingCount: () => timers.size,
    advance(ms) {
      const target = now + ms;
      while (true) {
        let pickId = null;
        let pickAt = Infinity;
        for (const [id, entry] of timers.entries()) {
          if (entry.at <= target && entry.at < pickAt) {
            pickId = id;
            pickAt = entry.at;
          }
        }
        if (pickId === null) break;
        const entry = timers.get(pickId);
        timers.delete(pickId);
        now = entry.at;
        entry.fn();
      }
      now = target;
    },
  };
}
"""

_ANIMATION_KEYWORDS = {
    'none', 'infinite', 'normal', 'reverse', 'alternate', 'alternate-reverse',
    'forwards', 'backwards', 'both', 'running', 'paused',
    'linear', 'ease', 'ease-in', 'ease-out', 'ease-in-out', 'step-start', 'step-end',
}


def _strip_css_comments(css_text):
    return re.sub(r'/\*.*?\*/', '', css_text, flags=re.S)


def test_app_js_boots_without_get_computed_style():
    result = run_frontend_scenario(r"""
const h = createHarness();
console.log(JSON.stringify({
  hasGcs: typeof h.ctx.getComputedStyle,
  scale: h.ctx.motionScale(),
  ms: h.ctx.motionMs(200),
}));
""")
    assert result == {'hasGcs': 'undefined', 'scale': 0, 'ms': 0}


@pytest.mark.parametrize(
    ('reduced', 'token', 'has_gcs', 'expected'),
    [
        (True, '1', True, 0),
        (False, '0', True, 0),
        (False, '1', True, 1),
        (False, '1.5', True, 1.5),
        (False, '-2', True, 0),
        (False, 'invalid', True, 1),
        (False, '1', False, 0),
    ],
)
def test_motion_scale_boundaries(reduced, token, has_gcs, expected):
    payload = json.dumps({'reduced': reduced, 'token': token, 'hasGcs': has_gcs})
    result = run_frontend_scenario(
        f"""
const cfg = {payload};
const h = createHarness();
const env = {{
  window: null,
  document: h.doc,
  navigator: {{}},
  location: {{
    hash: '', pathname: '/', search: '', host: '127.0.0.1', protocol: 'http:', origin: 'http://127.0.0.1',
  }},
  history: {{ replaceState() {{}}, state: null }},
  localStorage: {{ getItem: () => null, setItem() {{}}, removeItem() {{}} }},
  matchMedia: (query) => ({{
    matches: cfg.reduced && String(query).includes('prefers-reduced-motion'),
    addEventListener() {{}},
  }}),
  CSS: {{ supports: () => true }},
  fetch: async () => ({{ ok: true, status: 200, json: async () => ({{}}) }}),
  AbortSignal: {{ timeout: () => ({{}}) }},
  Event: class {{ constructor(type) {{ this.type = type; }} }},
  FormData: class {{}},
  URLSearchParams,
  URL,
  setTimeout: () => 1,
  clearTimeout: () => {{}},
  setInterval: () => 1,
  clearInterval: () => {{}},
  requestAnimationFrame: () => 0,
  cancelAnimationFrame: () => {{}},
  performance: {{ now: () => Date.now() }},
  Element: class {{}},
  WebSocket: {{ OPEN: 1 }},
  console,
}};
if (cfg.hasGcs) {{
  env.getComputedStyle = () => ({{
    getPropertyValue: (name) => (name === '--motion-scale' ? cfg.token : ''),
  }});
}}
env.window = env;
env.addEventListener = () => {{}};
env.removeEventListener = () => {{}};
const ctx = vm.createContext(env);
vm.runInContext(i18nCode, ctx);
vm.runInContext(appCode, ctx);
console.log(JSON.stringify({{ scale: ctx.motionScale() }}));
"""
    )
    assert result['scale'] == expected


def test_open_dialog_smooth_reopens_while_closing_without_close_event():
    result = run_frontend_scenario(
        _MOTION_CLOCK_JS
        + r"""
const h = createHarness();
const clock = installMotionClock(h, { scale: '1' });
const dialog = h.getEl('account-dialog');
h.ctx.openDialogSmooth(dialog);
const opened = dialog.open;
h.ctx.closeDialogSmooth(dialog);
const midClose = {
  open: dialog.open,
  closing: dialog.classList.contains('is-closing'),
};
h.ctx.openDialogSmooth(dialog);
const reopened = {
  open: dialog.open,
  closing: dialog.classList.contains('is-closing'),
  reopening: dialog.classList.contains('is-reopening'),
};
clock.advance(400);
console.log(JSON.stringify({
  opened,
  midClose,
  reopened,
  afterClockOpen: dialog.open,
  afterClockReopening: dialog.classList.contains('is-reopening'),
}));
"""
    )
    assert result == {
        'opened': True,
        'midClose': {'open': True, 'closing': True},
        'reopened': {'open': True, 'closing': False, 'reopening': True},
        'afterClockOpen': True,
        'afterClockReopening': False,
    }


def test_repeated_motion_updates_keep_class_cleanup_timers():
    result = run_frontend_scenario(
        _MOTION_CLOCK_JS
        + r"""
const h = createHarness();
const clock = installMotionClock(h, { scale: '1' });
const node = h.doc.createElement('div');
node.hidden = true;
h.ctx.showWithMotion(node, { durationMs: 200 });
h.ctx.showWithMotion(node, { durationMs: 200 });
clock.advance(300);
const enterCleared = !node.classList.contains('is-entering');
const badge = h.doc.createElement('span');
badge.hidden = true;
h.ctx.updateAnimatedBadge(badge, '1', true);
h.ctx.updateAnimatedBadge(badge, '1', true);
clock.advance(300);
const popCleared = !badge.classList.contains('is-pop-in');
h.ctx.updateAnimatedBadge(badge, '2', true);
h.ctx.updateAnimatedBadge(badge, '2', true);
clock.advance(300);
const bumpCleared = !badge.classList.contains('is-bumping');
console.log(JSON.stringify({ enterCleared, popCleared, bumpCleared }));
"""
    )
    assert result == {'enterCleared': True, 'popCleared': True, 'bumpCleared': True}


def test_clear_notifications_ignores_mid_clear_rerender_and_keeps_newer_item():
    result = run_frontend_scenario(
        _MOTION_CLOCK_JS
        + r"""
const h = createHarness();
const clock = installMotionClock(h, { scale: '1' });
h.ctx.confirm = () => true;
h.ctx.state.notifications = [
  { id: 1, kind: 'info', message: 'old', time: Date.now() - 1000, page: 'status', read: true },
];
h.ctx.renderNotifications();
h.ctx.clearNotifications();
const newAt = Date.now() + 50;
const list = h.getEl('notification-list');
const clearBtn = h.getEl('notification-clear');
const midClear = {
  clearing: list.classList.contains('is-clearing'),
  disabled: clearBtn.disabled,
  count: list.children.length,
};
h.ctx.state.notifications.push(
  { id: 2, kind: 'info', message: 'new', time: newAt, page: 'status', read: false },
);
h.ctx.renderNotifications();
const duringClearRerender = {
  clearing: list.classList.contains('is-clearing'),
  count: list.children.length,
};
clock.advance(260);
console.log(JSON.stringify({
  midClear,
  duringClearRerender,
  afterClear: {
    clearing: list.classList.contains('is-clearing'),
    ids: h.ctx.state.notifications.map((item) => item.id),
    renderedCount: list.children.length,
  },
}));
"""
    )
    assert result == {
        'midClear': {'clearing': True, 'disabled': True, 'count': 1},
        'duringClearRerender': {'clearing': True, 'count': 1},
        'afterClear': {'clearing': False, 'ids': [2], 'renderedCount': 1},
    }


def test_update_stop_hides_synchronously_with_disabled_ghost():
    result = run_frontend_scenario(
        _MOTION_CLOCK_JS
        + r"""
const h = createHarness();
const clock = installMotionClock(h, { scale: '1' });
const split = h.getEl('update-split');
const checkBtn = h.getEl('check-update');
const toggleBtn = h.getEl('update-channel-toggle');
const stop = h.getEl('update-stop');
split.append(checkBtn, toggleBtn, stop);
stop.hidden = true;
h.ctx.state.updateSettings = { channel: 'release' };
h.ctx.state.instance = { operation: { phase: 'idle' } };
h.ctx.state.actions = {
  update: {
    offer: { version: '1.0' },
    startedAt: 1000,
    stopRequested: true,
    progress: { stage: 'cancelling' },
  },
};
h.ctx.renderUpdateStatus();
const shown = { hidden: stop.hidden, disabled: stop.disabled, entering: stop.classList.contains('is-entering') };
h.ctx.state.actions.update = null;
h.ctx.renderUpdateStatus();
const ghost = split.children.find((child) => (child.className || '').includes('update-stop-ghost'));
const immediate = {
  stopHidden: stop.hidden,
  ghostPresent: Boolean(ghost),
  ghostClass: ghost ? ghost.className : '',
  checkReturning: checkBtn.classList.contains('is-returning'),
  toggleReturning: toggleBtn.classList.contains('is-returning'),
};
clock.advance(250);
const ghostAfter = split.children.some((child) => (child.className || '').includes('update-stop-ghost'));
console.log(JSON.stringify({ shown, immediate, ghostAfter }));
"""
    )
    assert result == {
        'shown': {'hidden': False, 'disabled': True, 'entering': True},
        'immediate': {
            'stopHidden': True,
            'ghostPresent': True,
            'ghostClass': 'update-stop-ghost is-disabled',
            'checkReturning': True,
            'toggleReturning': True,
        },
        'ghostAfter': False,
    }


def test_theme_mode_switch_reuses_buttons_in_order():
    result = run_frontend_scenario(r"""
const h = createHarness();
const rawCreateElement = h.doc.createElement;
h.doc.createElement = (tag) => {
  const node = rawCreateElement(tag);
  const rawSetAttr = node.setAttribute.bind(node);
  node.setAttribute = (key, value) => {
    rawSetAttr(key, value);
    if (key === 'data-theme-mode') node.dataset.themeMode = String(value);
    if (key === 'class') {
      node.classList._s.clear();
      String(value).split(/\s+/).filter(Boolean).forEach((cls) => node.classList.add(cls));
    }
  };
  return node;
};
let currentMode = 'system';
h.ctx.OlivOSThemes = {
  list: () => [],
  current: () => ({ id: 'classic', name: 'Classic', mode: currentMode, darkOnly: false, lightOnly: false }),
  setMode: (mode) => { currentMode = mode; },
};
h.ctx.renderThemes();
const modeHost = h.getEl('theme-mode-switch');
const firstNodes = [...modeHost.children];
currentMode = 'dark';
h.ctx.renderThemes();
const secondNodes = [...modeHost.children];
console.log(JSON.stringify({
  modes: secondNodes.map((btn) => btn.getAttribute('data-theme-mode')),
  reused: firstNodes.length === secondNodes.length && firstNodes.every((btn, idx) => btn === secondNodes[idx]),
  activeFlags: secondNodes.map((btn) => btn.classList.contains('active')),
  pressedFlags: secondNodes.map((btn) => btn.getAttribute('aria-pressed')),
}));
""")
    assert result == {
        'modes': ['system', 'light', 'dark'],
        'reused': True,
        'activeFlags': [False, False, True],
        'pressedFlags': ['false', 'false', 'true'],
    }


@pytest.mark.parametrize(
    ('scale', 'expected_mid_hidden', 'expected_mid_items'),
    [
        ('1', False, 1),
        ('0', True, 0),
    ],
)
def test_market_tasks_panel_clears_list_only_after_exit(scale, expected_mid_hidden, expected_mid_items):
    payload = json.dumps({'scale': scale})
    result = run_frontend_scenario(
        _MOTION_CLOCK_JS
        + f"""
const cfg = {payload};
const h = createHarness();
const clock = installMotionClock(h, {{ scale: cfg.scale }});
const panel = h.getEl('market-tasks-panel');
const list = h.getEl('market-tasks-list');
panel.hidden = true;
h.ctx.state.market.tasks = new Map([
  ['task-1', {{
    task_id: 'task-1',
    name: 'Demo',
    namespace: 'demo',
    tag: 'v1.0.0',
    mode: 'backend',
    status: 'downloading',
    downloaded: 10,
    total: 100,
    resumed_from: 0,
  }}],
]);
h.ctx.renderMarketTasksPanel();
const initialItems = list.children.length;
h.ctx.state.market.tasks.clear();
h.ctx.renderMarketTasksPanel();
const mid = {{ hidden: panel.hidden, closing: panel.classList.contains('is-closing'), items: list.children.length }};
clock.advance(220);
const after = {{ hidden: panel.hidden, closing: panel.classList.contains('is-closing'), items: list.children.length }};
console.log(JSON.stringify({{ initialItems, mid, after }}));
"""
    )
    assert result['initialItems'] == 1
    assert result['mid']['hidden'] is expected_mid_hidden
    assert result['mid']['items'] == expected_mid_items
    assert result['after'] == {'hidden': True, 'closing': False, 'items': 0}


def test_terminal_options_immediate_close_cancels_pending_timer():
    result = run_frontend_scenario(
        _MOTION_CLOCK_JS
        + r"""
const h = createHarness();
const clock = installMotionClock(h, { scale: '1' });
const details = h.getEl('terminal-options');
details.open = true;
h.ctx.closeDetailsSmooth(details);
const closingStarted = details.classList.contains('is-closing');
h.ctx.updateTerminalOptions({ model: 'onebot' });
const closedImmediately = {
  open: details.open,
  closing: details.classList.contains('is-closing'),
};
details.open = true;
clock.advance(250);
console.log(JSON.stringify({
  closingStarted,
  closedImmediately,
  reopenedStillOpen: details.open,
}));
"""
    )
    assert result == {
        'closingStarted': True,
        'closedImmediately': {'open': False, 'closing': False},
        'reopenedStillOpen': True,
    }


def test_account_search_focuses_synchronously_and_reopens_while_closing():
    result = run_frontend_scenario(
        _MOTION_CLOCK_JS
        + r"""
const h = createHarness();
const clock = installMotionClock(h, { scale: '1' });
const search = h.getEl('account-search');
search.hidden = true;
h.ctx.toggleAccountSearch(true);
const opened = {
  hidden: search.hidden,
  focused: h.doc.activeElement === search,
  entering: search.classList.contains('is-entering'),
};
h.ctx.toggleAccountSearch(false);
const closing = {
  hidden: search.hidden,
  closing: search.classList.contains('is-closing'),
};
h.ctx.toggleAccountSearch(true);
const reopened = {
  hidden: search.hidden,
  focused: h.doc.activeElement === search,
  closing: search.classList.contains('is-closing'),
  entering: search.classList.contains('is-entering'),
};
clock.advance(300);
console.log(JSON.stringify({
  opened,
  closing,
  reopened,
  afterClockHidden: search.hidden,
}));
"""
    )
    assert result == {
        'opened': {'hidden': False, 'focused': True, 'entering': True},
        'closing': {'hidden': False, 'closing': True},
        'reopened': {'hidden': False, 'focused': True, 'closing': False, 'entering': True},
        'afterClockHidden': False,
    }


def test_style_css_no_theme_id_and_balanced_braces():
    css = _strip_css_comments(STYLE_CSS.read_text(encoding='utf-8'))
    assert 'data-theme-id' not in css
    assert css.count('{') == css.count('}')


def test_style_css_all_animation_names_defined():
    css = _strip_css_comments(STYLE_CSS.read_text(encoding='utf-8'))
    defined = set(re.findall(r'@keyframes\s+([A-Za-z0-9_-]+)', css))
    referenced = set()
    for match in re.finditer(r'animation-name\s*:\s*([^;}{]+)', css):
        for token in match.group(1).split(','):
            name = token.strip()
            if name and name not in _ANIMATION_KEYWORDS:
                referenced.add(name)
    for match in re.finditer(r'(?<!-)\banimation\s*:\s*([^;}{]+)', css):
        for part in match.group(1).split(','):
            cleaned = part
            while re.search(r'\([^()]*\)', cleaned):
                cleaned = re.sub(r'[A-Za-z0-9_-]*\([^()]*\)', '', cleaned)
            for token in cleaned.split():
                if re.fullmatch(r'[A-Za-z_-][A-Za-z0-9_-]*', token) and token not in _ANIMATION_KEYWORDS:
                    referenced.add(token)
    missing = sorted(referenced - defined)
    assert not missing, f'Undefined @keyframes referenced in style.css: {missing}'


def test_style_css_account_select_all_and_check_update_idle_contracts():
    css = _strip_css_comments(STYLE_CSS.read_text(encoding='utf-8'))
    select_all = re.search(r'label\.check\.account-select-all-control\s*\{([^}]*)\}', css)
    assert select_all is not None
    assert 'min-width: 96px' in select_all.group(1)
    assert 'min-height:' not in select_all.group(1)
    assert 'padding: 7px 16px' in select_all.group(1)
    assert 'line-height: 1.6' in select_all.group(1)
    assert 'padding-block: 7px;' in css
    check_before = re.search(r'#check-update::before\s*\{([^}]*)\}', css)
    assert check_before is not None
    assert 'border: 0 solid transparent' in check_before.group(1)
    console_theme = json.loads(CONSOLE_THEME_JSON.read_text(encoding='utf-8'))
    assert console_theme['tokens']['shared']['--motion-scale'] == '0'


def test_style_css_account_title_row_keeps_badge_inline():
    css = _strip_css_comments(STYLE_CSS.read_text(encoding='utf-8'))
    title_row = re.search(r'\.account-card-title-row\s*\{([^}]*)\}', css)
    name = re.search(r'\.account-card-name\s*\{([^}]*)\}', css)
    nickname = re.search(r'\.account-nickname\s*\{([^}]*)\}', css)
    badge = re.search(r'\.account-status-badge\s*\{([^}]*)\}', css)
    assert title_row is not None and 'display: block' in title_row.group(1)
    assert name is not None and 'display: inline' in name.group(1)
    assert nickname is not None and 'display: inline' in nickname.group(1)
    assert badge is not None
    assert 'display: inline-flex' in badge.group(1)
    assert 'vertical-align: middle' in badge.group(1)


@pytest.mark.parametrize(
    'name',
    [
        'select-menu-in',
        'select-menu-out',
        'select-menu-in-up',
        'select-menu-out-up',
        'ui-pop-up-in',
        'ui-pop-up-out',
        'ui-disclosure-in',
        'ui-search-in',
        'ui-search-out',
        'ui-search-in-y',
        'ui-search-out-y',
    ],
)
def test_style_css_dropdown_keyframes_unfold_with_clip_path(name):
    css = _strip_css_comments(STYLE_CSS.read_text(encoding='utf-8'))
    match = re.search(rf'@keyframes\s+{re.escape(name)}\s*\{{(.*?)\n\}}', css, flags=re.S)
    assert match is not None, f'Missing @keyframes {name}'
    body = match.group(1)
    assert 'clip-path: inset(' in body
    assert 'opacity: 0' not in body


def test_opk_search_focuses_synchronously_and_filters_selection():
    result = run_frontend_scenario(
        _MOTION_CLOCK_JS
        + r"""
const h = createHarness();
const clock = installMotionClock(h, { scale: '1' });
const search = h.getEl('plugin-files-search');
const toggle = h.getEl('plugin-files-search-toggle');
const selectAll = h.getEl('plugin-files-select-all');
const status = h.getEl('plugin-files-status');
const deleteBtn = h.getEl('plugin-files-delete-selected');
search.hidden = true;
h.ctx.state.opk.inventory = {
  opks: [
    { path: 'Alpha.opk', filename: 'Alpha.opk', name: 'Alpha Tool', namespace: 'alpha', parent_dir: '' },
    { path: 'Beta.opk', filename: 'Beta.opk', name: 'Beta Helper', namespace: 'beta', parent_dir: '' },
  ],
  source_plugins: [],
  folders: [],
  duplicates: [],
};
h.ctx.state.opk.selected.add('Alpha.opk');
h.ctx.state.opk.selected.add('Beta.opk');
h.ctx.toggleOpkSearch(true);
const opened = {
  hidden: search.hidden,
  expanded: toggle.getAttribute('aria-expanded'),
  focused: h.doc.activeElement === search,
};
h.ctx.state.opk.search = 'alpha tool';
h.ctx.renderOpkFiles();
const filtered = {
  count: h.getEl('plugin-file-rows').children.length,
  selectAllChecked: selectAll.checked,
  selectAllIndeterminate: selectAll.indeterminate,
  deleteText: deleteBtn.textContent,
};
h.ctx.state.opk.search = 'missing-plugin';
h.ctx.renderOpkFiles();
const empty = {
  count: h.getEl('plugin-file-rows').children.length,
  selectAllDisabled: selectAll.disabled,
  statusText: status.textContent,
};
h.ctx.toggleOpkSearch(false);
const closing = {
  hidden: search.hidden,
  closing: search.classList.contains('is-closing'),
  search: h.ctx.state.opk.search,
};
clock.advance(220);
console.log(JSON.stringify({
  opened,
  filtered,
  empty,
  closing,
  closedHidden: search.hidden,
}));
"""
    )
    assert result == {
        'opened': {'hidden': False, 'expanded': 'true', 'focused': True},
        'filtered': {
            'count': 1,
            'selectAllChecked': True,
            'selectAllIndeterminate': False,
            'deleteText': '删除所选 OPK（1）',
        },
        'empty': {
            'count': 0,
            'selectAllDisabled': True,
            'statusText': '没有符合条件的插件。',
        },
        'closing': {'hidden': False, 'closing': True, 'search': ''},
        'closedHidden': True,
    }


def test_opk_select_all_skips_queued_deletes_and_tracks_indeterminate():
    result = run_frontend_scenario(r"""
const h = createHarness();
const selectAll = h.getEl('plugin-files-select-all');
h.ctx.state.opk.inventory = {
  opks: [
    { path: 'A.opk', filename: 'A.opk', name: 'A', namespace: 'a', parent_dir: '' },
    { path: 'B.opk', filename: 'B.opk', name: 'B', namespace: 'b', parent_dir: '' },
    { path: 'C.opk', filename: 'C.opk', name: 'C', namespace: 'c', parent_dir: '' },
  ],
  source_plugins: [],
  folders: [],
  duplicates: [],
};
h.ctx.state.opk.deletes.add('B.opk');
h.ctx.state.opk.selected.add('A.opk');
h.ctx.renderOpkFiles();
const partial = {
  disabled: selectAll.disabled,
  checked: selectAll.checked,
  indeterminate: selectAll.indeterminate,
};
h.ctx.state.opk.selected.add('C.opk');
h.ctx.renderOpkSelection();
const full = {
  disabled: selectAll.disabled,
  checked: selectAll.checked,
  indeterminate: selectAll.indeterminate,
  selectedPaths: h.ctx.selectedOpks().map((item) => item.path),
};
console.log(JSON.stringify({ partial, full }));
""")
    assert result == {
        'partial': {'disabled': False, 'checked': False, 'indeterminate': True},
        'full': {
            'disabled': False,
            'checked': True,
            'indeterminate': False,
            'selectedPaths': ['A.opk', 'C.opk'],
        },
    }


def test_log_scroll_glide_eases_upward_and_cancels_on_user_input():
    result = run_frontend_scenario(
        _MOTION_CLOCK_JS
        + r"""
const h = createHarness();
installMotionClock(h, { scale: '1' });
let now = 0;
let nextRaf = 1;
const rafs = new Map();
h.ctx.performance = { now: () => now };
h.ctx.requestAnimationFrame = (fn) => {
  const id = nextRaf++;
  rafs.set(id, fn);
  return id;
};
h.ctx.cancelAnimationFrame = (id) => {
  rafs.delete(id);
};
const stepRaf = (ts) => {
  now = ts;
  const entries = [...rafs.entries()];
  rafs.clear();
  for (const [, fn] of entries) fn(ts);
};
const container = h.doc.createElement('div');
container.scrollTop = 100;
h.ctx.glideScrollToBottom(container, 100, 200, 240);
stepRaf(120);
const midTop = container.scrollTop;
stepRaf(240);
const endTop = container.scrollTop;
const listenersAfterFinish = rafs.size;
container.scrollTop = 50;
now = 0;
h.ctx.glideScrollToBottom(container, 50, 150, 240);
container.dispatchEvent({ type: 'wheel' });
const cancelledPending = rafs.size;
console.log(JSON.stringify({ midTop, endTop, listenersAfterFinish, cancelledPending }));
"""
    )
    assert 180 < result['midTop'] < 195
    assert result['endTop'] == 200
    assert result['listenersAfterFinish'] == 0
    assert result['cancelledPending'] == 0


def test_style_css_opk_toolbar_mobile_and_log_enter_contracts():
    css = _strip_css_comments(STYLE_CSS.read_text(encoding='utf-8'))
    assert '.opk-filter-controls > input.is-entering' in css
    assert 'animation-name: ui-search-in-y;' in css
    assert 'animation-name: ui-search-out-y;' in css
    log_kf = re.search(r'@keyframes\s+ui-log-in\s*\{(.*?)\n\}', css, flags=re.S)
    assert log_kf is not None and 'translateY(10px)' in log_kf.group(1)
    log_enter = re.search(r':is\(\.log-line,\s*\.log-card\)\.is-entering\s*\{([^}]*)\}', css)
    assert log_enter is not None and 'both' in log_enter.group(1)


def test_style_css_log_level_partial_has_no_gray_bar():
    css = _strip_css_comments(STYLE_CSS.read_text(encoding='utf-8'))
    partial = re.search(
        r"#log-level-filter\s+\[data-log-level='all'\]\[data-partial='true'\]\s*\{([^}]*)\}",
        css,
    )
    assert partial is not None
    assert 'box-shadow: none' in partial.group(1)
    assert 'var(--line)' not in partial.group(1)


def test_filter_controls_omit_redundant_labels_and_right_align_search_on_mobile():
    html = (WEBUI_STATIC / 'index.html').read_text(encoding='utf-8')
    assert '<label for="plugin-files-filter"' not in html
    assert '<select id="plugin-files-filter" aria-label="目录" data-i18n-aria-label="directory">' in html
    assert '<span data-i18n="category">分类</span>' not in html
    assert '<select id="account-category" aria-label="分类" data-i18n-aria-label="category">' in html
    css = _strip_css_comments(STYLE_CSS.read_text(encoding='utf-8'))
    assert '.account-filters > #account-search-toggle' in css
    assert '.opk-filter-controls > #plugin-files-search-toggle' in css
    assert 'margin-inline-start: auto;' in css


def test_account_mobile_toolbar_and_filter_spacing_contracts():
    css = _strip_css_comments(STYLE_CSS.read_text(encoding='utf-8'))
    dirty_empty = re.search(r'#accounts-dirty:empty\s*\{([^}]*)\}', css)
    assert dirty_empty is not None
    assert 'display: none' in dirty_empty.group(1)
    mobile_block = css.split('@media (max-width: 800px), (orientation: portrait)', 1)[1]
    mobile_toolbar = re.search(r'\.account-toolbar\s*\{([^}]*)\}', mobile_block)
    mobile_filters = re.search(r'\.account-filters\s*\{([^}]*)\}', mobile_block)
    assert mobile_toolbar is not None
    assert 'gap: 8px' in mobile_toolbar.group(1)
    assert 'margin-bottom: 8px' in mobile_toolbar.group(1)
    assert mobile_filters is not None
    assert 'gap: 8px' in mobile_filters.group(1)


@pytest.mark.parametrize(
    ('host', 'port', 'expected_endpoint'),
    [
        ('NONEED', 0, ''),
        ('noneed', '0', ''),
        ('NONEED', 9873, ''),
        ('http://127.0.0.1', 9873, 'http://127.0.0.1:9873'),
        ('', 9873, ':9873'),
    ],
)
def test_account_card_hides_noneed_connection_endpoint(host, port, expected_endpoint):
    payload = json.dumps({'host': host, 'port': port})
    result = run_frontend_scenario(
        f"""
const h = createHarness();
console.log(JSON.stringify({{ endpoint: h.ctx.formatAccountEndpoint({payload}) }}));
"""
    )
    assert result['endpoint'] == expected_endpoint


def test_opk_batch_dialog_accepts_page_wide_file_drop():
    result = run_frontend_scenario(r"""
const h = createHarness();
const docListeners = new Map();
h.doc.addEventListener = (type, fn) => {
  if (!docListeners.has(type)) docListeners.set(type, []);
  docListeners.get(type).push(fn);
};
const ctx = vm.createContext({
  window: null,
  document: h.doc,
  navigator: {},
  location: {
    hash: '', pathname: '/', search: '', host: '127.0.0.1', protocol: 'http:', origin: 'http://127.0.0.1',
  },
  history: { replaceState() {}, state: null },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  matchMedia: () => ({ matches: false, addEventListener() {} }),
  CSS: { supports: () => true },
  fetch: async () => ({ ok: true, status: 200, json: async () => ({}) }),
  AbortSignal: { timeout: () => ({}) },
  Event: class { constructor(type) { this.type = type; } },
  FormData: class {},
  URLSearchParams,
  URL,
  setTimeout: () => 1,
  clearTimeout: () => {},
  setInterval: () => 1,
  clearInterval: () => {},
  requestAnimationFrame: () => 0,
  cancelAnimationFrame: () => {},
  performance: { now: () => Date.now() },
  Element: class {},
  WebSocket: { OPEN: 1 },
  console,
});
ctx.window = ctx;
ctx.addEventListener = () => {};
ctx.removeEventListener = () => {};
vm.runInContext(i18nCode, ctx);
vm.runInContext(appCode, ctx);
const staged = [];
let renderedBatch = 0;
ctx.stageOpkFiles = (files) => { staged.push(...files); };
ctx.renderOpkBatch = () => { renderedBatch += 1; };
let otherDialogOpen = false;
h.doc.querySelector = (sel) => (
  sel === 'dialog[open]:not(#plugin-batch-dialog)' && otherDialogOpen ? {} : null
);
const emit = (type, event) => {
  for (const fn of docListeners.get(type) || []) fn(event);
};
const shell = h.getEl('shell');
const pluginsPage = h.getEl('plugins');
const dialog = h.getEl('plugin-batch-dialog');
const dropZone = h.getEl('plugin-batch-drop');
const makeEvent = (types, files = []) => ({
  dataTransfer: { types, files, dropEffect: '' },
  prevented: false,
  preventDefault() { this.prevented = true; },
});
dialog.open = false;
shell.hidden = false;
vm.runInContext("state.page = 'accounts'", ctx);
const closedDrop = makeEvent(['Files'], [{ name: 'ignored.opk' }]);
emit('drop', closedDrop);
const closedStaged = staged.length;

vm.runInContext("state.page = 'plugins'", ctx);
shell.hidden = true;
const loggedOutDrop = makeEvent(['Files'], [{ name: 'logged-out.opk' }]);
emit('drop', loggedOutDrop);
const loggedOutStaged = staged.length;
shell.hidden = false;

otherDialogOpen = true;
const blockedDrop = makeEvent(['Files'], [{ name: 'blocked.opk' }]);
emit('drop', blockedDrop);
const blockedStaged = staged.length;
otherDialogOpen = false;

const pluginEnter = makeEvent(['Files']);
emit('dragenter', pluginEnter);
const pluginHighlightDuringDrag = {
  page: pluginsPage.classList.contains('is-file-dragover'),
  dialog: dialog.classList.contains('is-file-dragover'),
};
const pluginDrop = makeEvent(['Files'], [{ name: 'direct.opk' }]);
emit('drop', pluginDrop);
const afterPluginDrop = {
  prevented: pluginDrop.prevented,
  dialogOpen: dialog.open,
  renderedBatch,
  pageHighlight: pluginsPage.classList.contains('is-file-dragover'),
  stagedNames: staged.map((item) => item.name),
};

staged.length = 0;
dialog.open = true;
const textDrag = makeEvent(['text/plain']);
emit('dragenter', textDrag);
const afterTextDrag = dialog.classList.contains('is-file-dragover');

const enter1 = makeEvent(['Files']);
const enter2 = makeEvent(['Files']);
emit('dragenter', enter1);
emit('dragenter', enter2);
emit('dragleave', makeEvent(['Files']));
const stillActiveAfterNestedLeave = {
  dialog: dialog.classList.contains('is-file-dragover'),
  dropZone: dropZone.classList.contains('dragging'),
};
const over = makeEvent(['Files']);
emit('dragover', over);
const drop = makeEvent(['Files'], [{ name: 'demo.opk' }]);
emit('drop', drop);
console.log(JSON.stringify({
  closedPrevented: closedDrop.prevented,
  closedStaged,
  loggedOutPrevented: loggedOutDrop.prevented,
  loggedOutStaged,
  blockedPrevented: blockedDrop.prevented,
  blockedStaged,
  pluginEnterPrevented: pluginEnter.prevented,
  pluginHighlightDuringDrag,
  afterPluginDrop,
  afterTextDrag,
  enterPrevented: enter1.prevented,
  stillActiveAfterNestedLeave,
  dropEffect: over.dataTransfer.dropEffect,
  dropPrevented: drop.prevented,
  afterDropDialog: dialog.classList.contains('is-file-dragover'),
  afterDropZone: dropZone.classList.contains('dragging'),
  stagedNames: staged.map((item) => item.name),
}));
""")
    assert result == {
        'closedPrevented': False,
        'closedStaged': 0,
        'loggedOutPrevented': False,
        'loggedOutStaged': 0,
        'blockedPrevented': False,
        'blockedStaged': 0,
        'pluginEnterPrevented': True,
        'pluginHighlightDuringDrag': {'page': True, 'dialog': False},
        'afterPluginDrop': {
            'prevented': True,
            'dialogOpen': True,
            'renderedBatch': 1,
            'pageHighlight': False,
            'stagedNames': ['direct.opk'],
        },
        'afterTextDrag': False,
        'enterPrevented': True,
        'stillActiveAfterNestedLeave': {'dialog': True, 'dropZone': True},
        'dropEffect': 'copy',
        'dropPrevented': True,
        'afterDropDialog': False,
        'afterDropZone': False,
        'stagedNames': ['demo.opk'],
    }


def test_plugin_page_drag_outline_is_drawn_outside_tab_strip():
    css = _strip_css_comments(STYLE_CSS.read_text(encoding='utf-8'))
    rule = re.search(r'#plugins\.is-file-dragover\s*\{([^}]*)\}', css)
    assert rule is not None
    body = rule.group(1)
    assert 'outline: 2px dashed var(--accent);' in body
    offset = re.search(r'outline-offset:\s*([^;]+);', body)
    assert offset is not None and not offset.group(1).strip().startswith('-')
    html = (WEBUI_STATIC / 'index.html').read_text(encoding='utf-8')
    plugins = html.split('<section id="plugins"', 1)[1].split('id="plugin-pane-loaded"', 1)[0]
    assert '<div class="plugin-tabs"' in plugins


def test_upload_plugin_lives_in_manage_tab_with_mobile_layout_contracts():
    html = (WEBUI_STATIC / 'index.html').read_text(encoding='utf-8')
    loaded_pane = html.split('id="plugin-pane-loaded"', 1)[1].split('id="plugin-pane-files"', 1)[0]
    files_pane = html.split('id="plugin-pane-files"', 1)[1].split('id="plugin-pane-market"', 1)[0]
    toolbar_actions = files_pane.split('class="opk-toolbar-actions"', 1)[1].split('</div>', 1)[0]
    assert 'id="plugin-files" class="opk-management"' in html
    assert 'id="plugin-files" class="panel opk-management"' not in html
    assert 'id="upload-plugin"' not in loaded_pane
    assert 'id="plugin-files-delete-selected"' in toolbar_actions
    assert 'id="plugin-files-review"' in toolbar_actions
    assert 'id="upload-plugin"' in toolbar_actions
    assert 'id="plugin-files-reload"' in toolbar_actions
    assert toolbar_actions.index('id="plugin-files-review"') < toolbar_actions.index('id="upload-plugin"')
    assert toolbar_actions.index('id="upload-plugin"') < toolbar_actions.index('id="plugin-files-reload"')
    app_js = (WEBUI_STATIC / 'app.js').read_text(encoding='utf-8')
    expected_buttons = (
        "return ['reload-plugins', 'dashboard-reload-plugins', "
        "'reload-plugin-files', 'plugin-files-reload', 'market-reload-plugins'];"
    )
    assert expected_buttons in app_js
    assert "for (const id of ['reload-plugins', 'dashboard-reload-plugins', 'plugin-files-reload'])" in app_js
    css = _strip_css_comments(STYLE_CSS.read_text(encoding='utf-8'))
    mgmt = re.search(r'\.opk-management\s*\{([^}]*)\}', css)
    assert mgmt is not None
    assert 'border: 0' in mgmt.group(1)
    assert 'padding: 0' in mgmt.group(1)
    assert 'background: transparent' in mgmt.group(1)
    callout = re.search(r'(?<![\w-])\.opk-callout\s*\{([^}]*)\}', css)
    assert callout is not None
    assert 'padding: 14px 16px' in callout.group(1)
    assert 'border: 1px var(--border-style) var(--line)' in callout.group(1)
    assert 'border-radius: var(--control-radius)' in callout.group(1)
    warning = re.search(
        r'#page-scroll \.opk-callout:is\(\.reload-callout, \.opk-pending, \.market-reload-callout\)'
        r'\s*\{([^}]*)\}', css)
    assert warning is not None
    assert 'border-inline-start' not in warning.group(1)
    assert 'border-left' not in warning.group(1)
    assert 'border-color: color-mix(in srgb, var(--toast-warning) 55%, var(--line))' in warning.group(1)
    for theme_css in (REPO_ROOT / 'OlivOS/webUI/themes').glob('*/theme.css'):
        assert '.opk-management' not in theme_css.read_text(encoding='utf-8'), theme_css
    assert '#plugins.is-file-dragover' in css
    actions = re.search(r'\.opk-toolbar-actions\s*\{([^}]*)\}', css)
    assert actions is not None
    assert 'margin-inline-start: auto' in actions.group(1)
    mobile_block = css.split('@media (max-width: 800px), (orientation: portrait)', 1)[1]
    assert '.plugin-toolbar > #reload-plugins' in mobile_block
    mobile_actions = re.search(r'\.opk-toolbar-actions\s*\{([^}]*)\}', mobile_block)
    assert mobile_actions is not None
    assert 'repeat(2, minmax(0, 1fr))' in mobile_actions.group(1)
    assert 'margin-inline-start: 0' in mobile_actions.group(1)
    assert '.opk-toolbar-actions > #plugin-files-review' not in mobile_block
