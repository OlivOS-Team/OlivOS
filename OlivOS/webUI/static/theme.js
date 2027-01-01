'use strict';

// 主题扩展基座：根元素使用 data-theme（light/dark）与 data-theme-id（主题标识）。
// 主题定义由 themeData.js 提供（源目录 OlivOS/webUI/themes/<id>/），
// 这里只负责注册、校验、令牌注入、CSS/布局挂载、持久化与回退。
(() => {
  const storageKey = 'olivos.webui.theme';
  const themeIdStorageKey = 'olivos.webui.theme.id';
  const defaultThemeId = 'classic';
  const systemTheme = window.matchMedia('(prefers-color-scheme: dark)');
  const modes = ['system', 'light', 'dark'];
  const themeIdPattern = /^[a-z0-9][a-z0-9-]{1,31}$/;
  const tokenNamePattern = /^--[a-z0-9-]+$/;
  const themes = [];
  const injectedThemes = new Set();
  const pendingRules = [];
  let mode = 'system';
  let themeId = defaultThemeId;
  let tokenSheet = null;
  let activeBehavior = null;

  function t(source) {
    return window.OlivOSI18N?.t(source) || source;
  }

  function language() {
    return window.OlivOSI18N?.getLanguage?.() || document.documentElement.lang || 'zh-CN';
  }

  function localized(value) {
    if (typeof value === 'string') return t(value);
    if (value && typeof value === 'object') {
      const current = language();
      return value[current] || value['zh-CN'] || Object.values(value).find((item) => (
        typeof item === 'string' && item
      )) || '';
    }
    return '';
  }

  function localizedValue(value) {
    return value && typeof value === 'object' ? localized(value) : String(value ?? '');
  }

  function validTokens(group) {
    if (!group || typeof group !== 'object') return {};
    const result = {};
    for (const [name, value] of Object.entries(group)) {
      if (!tokenNamePattern.test(name) || typeof value !== 'string') continue;
      if (/url\s*\(|@import|expression\s*\(/i.test(value)) continue;
      result[name] = value;
    }
    return result;
  }

  function normalizeDefinition(raw, { builtin = true } = {}) {
    if (!raw || typeof raw !== 'object') return null;
    const id = String(raw.id || '');
    if (!themeIdPattern.test(id)) return null;
    if (!Number.isFinite(raw.order)) return null;
    const scheme = ['both', 'light', 'dark'].includes(raw.scheme) ? raw.scheme : 'both';
    if (!raw.name || !raw.description) return null;
    const origin = raw.origin === 'plugin' || raw.origin === 'user'
      ? raw.origin
      : (builtin ? 'builtin' : 'plugin');
    return {
      ...raw,
      id,
      order: Number(raw.order),
      scheme,
      origin,
      builtin: origin === 'builtin',
      tokens: {
        shared: validTokens(raw.tokens?.shared),
        light: validTokens(raw.tokens?.light),
        dark: validTokens(raw.tokens?.dark),
      },
      preview: {
        tokens: validTokens(raw.preview?.tokens),
        light: validTokens(raw.preview?.light),
        dark: validTokens(raw.preview?.dark),
      },
    };
  }

  function themeById(id) {
    return themes.find((theme) => theme.id === id) || null;
  }

  function currentTheme() {
    return themeById(themeId) || themes[0] || null;
  }

  function localizedTheme(theme) {
    if (!theme) return null;
    return {
      ...theme,
      name: localized(theme.name),
      description: localized(theme.description),
      darkOnly: theme.scheme === 'dark',
      lightOnly: theme.scheme === 'light',
    };
  }

  function effectiveScheme() {
    const theme = currentTheme();
    if (!theme) return 'light';
    if (theme.scheme === 'dark') return 'dark';
    if (theme.scheme === 'light') return 'light';
    return mode === 'system' ? (systemTheme.matches ? 'dark' : 'light') : mode;
  }

  function tokenDeclarations(group) {
    return Object.entries(group || {})
      .map(([name, value]) => `${name}: ${value};`)
      .join(' ');
  }

  function themeRules(theme) {
    const rules = [];
    const add = (selector, group) => {
      const declarations = tokenDeclarations(group);
      if (declarations) rules.push(`${selector} { ${declarations} }`);
    };
    add(`:root[data-theme-id='${theme.id}']`, theme.tokens.shared);
    for (const scheme of ['light', 'dark']) {
      add(`:root[data-theme-id='${theme.id}'][data-theme='${scheme}']`, theme.tokens[scheme]);
    }
    add(`[data-theme-preview='${theme.id}']`, theme.preview.tokens);
    for (const scheme of ['light', 'dark']) {
      add(`[data-theme-preview='${theme.id}'][data-preview-scheme='${scheme}']`, theme.preview[scheme]);
    }
    return rules;
  }

  function findTokenSheet() {
    if (tokenSheet) return tokenSheet;
    for (const sheet of document.styleSheets) {
      if ((sheet.href || '').includes('/static/theme-tokens.css')) {
        tokenSheet = sheet;
        return tokenSheet;
      }
    }
    return null;
  }

  function ensureTokenSheet() {
    const sheet = findTokenSheet();
    if (sheet) return sheet;
    const existing = document.querySelector(
      'link[href*="/static/theme-tokens.css"], link[data-theme-tokens]');
    if (existing) {
      if (!existing.dataset.themeTokens) {
        existing.dataset.themeTokens = '';
        existing.addEventListener('load', () => {
          tokenSheet = null;
          flushPendingRules();
        });
      }
      return null;
    }
    const link = document.createElement('link');
    link.rel = 'stylesheet';
    link.href = '/static/theme-tokens.css';
    link.dataset.themeTokens = '';
    link.addEventListener('load', () => {
      tokenSheet = null;
      flushPendingRules();
    });
    document.head.append(link);
    return null;
  }

  function flushPendingRules() {
    const sheet = findTokenSheet();
    if (!sheet) return;
    while (pendingRules.length) {
      const item = pendingRules.shift();
      insertRules(item.theme, item.rules, sheet);
    }
  }

  function insertRules(theme, rules, sheet) {
    try {
      for (const rule of rules) sheet.insertRule(rule, sheet.cssRules.length);
      injectedThemes.add(theme.id);
    } catch (error) {
      // A malformed external theme must not break the rest of the registry.
      console.warn('theme token injection failed:', theme.id, error);
    }
  }

  function injectThemeRules(theme) {
    if (injectedThemes.has(theme.id)) return;
    const rules = themeRules(theme);
    if (!rules.length) {
      injectedThemes.add(theme.id);
      return;
    }
    const sheet = ensureTokenSheet();
    if (!sheet) {
      pendingRules.push({ theme, rules });
      return;
    }
    insertRules(theme, rules, sheet);
  }

  function removeThemeRules(id) {
    const sheet = findTokenSheet();
    if (!sheet) return;
    const themePattern = new RegExp(`data-theme-id=['"]${id}['"]`);
    const previewPattern = new RegExp(`data-theme-preview=['"]${id}['"]`);
    for (let index = sheet.cssRules.length - 1; index >= 0; index -= 1) {
      const text = sheet.cssRules[index].cssText || '';
      if (themePattern.test(text) || previewPattern.test(text)) sheet.deleteRule(index);
    }
    injectedThemes.delete(id);
  }

  function registerDefinition(raw, options = {}) {
    const theme = normalizeDefinition(raw, options);
    if (!theme || themeById(theme.id)) return false;
    themes.push(theme);
    themes.sort((left, right) => {
      if (left.builtin !== right.builtin) return left.builtin ? -1 : 1;
      return left.order - right.order || left.id.localeCompare(right.id);
    });
    injectThemeRules(theme);
    window.dispatchEvent(new CustomEvent('olivos:themes-changed', {
      detail: { themeId: theme.id, registered: true },
    }));
    return true;
  }

  function unregisterTheme(id) {
    const index = themes.findIndex((theme) => theme.id === id);
    if (index < 0 || themes[index].builtin) return false;
    themes.splice(index, 1);
    for (let pending = pendingRules.length - 1; pending >= 0; pending -= 1) {
      if (pendingRules[pending].theme.id === id) pendingRules.splice(pending, 1);
    }
    removeThemeRules(id);
    if (themeId === id) {
      themeId = defaultThemeId;
      try {
        localStorage.setItem(themeIdStorageKey, themeId);
      } catch {
        // Keep the fallback in memory when storage is unavailable.
      }
      applyTheme();
    }
    window.dispatchEvent(new CustomEvent('olivos:themes-changed', {
      detail: { themeId: id, registered: false },
    }));
    return true;
  }

  function currentPage() {
    const page = document.querySelector('.page:not([hidden])');
    return page?.id || null;
  }

  function clickPoint(event) {
    const target = event.target;
    if (!(target instanceof Element) || target.closest(':disabled, [aria-disabled="true"]')) return null;
    // 按压在标签原位反馈；键盘、脚本激活则等 label 转发给控件，避免重复。
    const control = target.closest('label')?.control;
    if (control && !control.contains(target) && !target.closest('a[href], button')) {
      if (event.type === 'click' || control.matches(':disabled, [aria-disabled="true"]')) return null;
    }

    const { clientX: x, clientY: y } = event;
    if (event.type === 'pointerdown') return { x, y };
    if (Number.isFinite(x) && Number.isFinite(y) && (event.detail > 0 || x || y)) return { x, y };
    // 键盘激活没有指针坐标；隐藏的文件选择器等没有可绘制的目标。
    const rect = target.getBoundingClientRect();
    if (!rect.width || !rect.height) return null;
    return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
  }

  function onThemePress(event) {
    // 真触控的非主指在部分浏览器上 button 为 -1；按 pointerType 判断，不能丢掉第四指。
    if (event.type === 'pointerdown') {
      if (event.pointerType !== 'touch' && event.pointerType !== 'pen' && event.button !== 0) return;
    } else if (event.button !== 0) {
      return;
    }
    // 每根手指都产生 pointerdown，只有主指可能再合成 click。不要按时间去重或拦截原生手势。
    if (event.type === 'click' && window.PointerEvent && (event.pointerType || event.detail > 0)) return;
    const point = clickPoint(event);
    if (point) activeBehavior.behavior.press(point.x, point.y, event.target);
  }

  function behaviorContext(theme, page = currentPage()) {
    return {
      themeId: theme.id,
      page,
      language: language(),
      t,
      localize: localizedValue,
      body: document.body,
      pageRoot: document.getElementById('page-scroll'),
      root: document,
    };
  }

  function themeBehavior(theme) {
    const behavior = window.OlivOSThemeBehaviors?.[theme.id];
    return behavior && typeof behavior === 'object' ? behavior : null;
  }

  function stopBehavior() {
    if (!activeBehavior) return;
    const current = activeBehavior;
    activeBehavior = null;
    if (current.behavior.press) {
      document.removeEventListener('pointerdown', onThemePress, true);
      document.removeEventListener('click', onThemePress, true);
    }
    try {
      if (typeof current.behavior.unmount === 'function') current.behavior.unmount();
      else if (typeof current.cleanup === 'function') current.cleanup();
    } catch (error) {
      console.warn('theme behavior cleanup failed:', current.themeId, error);
    }
  }

  function mountBehavior(theme) {
    stopBehavior();
    if (!document.body) return;
    const behavior = themeBehavior(theme);
    if (!behavior || typeof behavior.mount !== 'function') return;
    try {
      const cleanup = behavior.mount(behaviorContext(theme));
      activeBehavior = { themeId: theme.id, behavior, cleanup };
      if (typeof behavior.press === 'function') {
        const options = { capture: true, passive: true };
        document.addEventListener('pointerdown', onThemePress, options);
        document.addEventListener('click', onThemePress, options);
      }
    } catch (error) {
      console.warn('theme behavior mount failed:', theme.id, error);
    }
  }

  function updateBehavior(theme, page = currentPage()) {
    if (!activeBehavior || activeBehavior.themeId !== theme.id) return;
    const behavior = activeBehavior.behavior;
    if (typeof behavior.update !== 'function') return;
    try {
      behavior.update(behaviorContext(theme, page));
    } catch (error) {
      console.warn('theme behavior update failed:', theme.id, error);
    }
  }

  function syncBehavior(theme) {
    if (!document.body) {
      stopBehavior();
      return;
    }
    if (activeBehavior?.themeId === theme.id) {
      updateBehavior(theme);
      return;
    }
    mountBehavior(theme);
  }

  function applyTheme() {
    const theme = currentTheme();
    if (!theme) return;
    const scheme = effectiveScheme();
    const dark = scheme === 'dark';
    const forced = theme.scheme !== 'both';
    const label = theme.scheme === 'dark' ? t('dark_only')
      : theme.scheme === 'light' ? t('light_only')
        : dark ? t('dark_mode') : t('light_mode');
    const action = theme.scheme === 'dark' ? t('this_theme_only_provides_a_dark_appearance')
      : theme.scheme === 'light' ? t('this_theme_only_provides_a_light_appearance')
        : dark ? t('switch_to_light_mode') : t('switch_to_dark_mode');
    document.documentElement.dataset.theme = scheme;
    document.documentElement.dataset.themeId = theme.id;
    document.querySelectorAll('[data-theme-toggle]').forEach((button) => {
      button.disabled = forced;
      button.setAttribute('aria-disabled', String(forced));
      button.setAttribute('aria-pressed', String(dark));
      button.setAttribute('aria-label', action);
      button.title = action;
      const text = button.querySelector('[data-theme-label]');
      if (text) text.textContent = label;
    });
    syncBehavior(theme);
    window.dispatchEvent(new CustomEvent('olivos:theme-applied', {
      detail: {
        themeId: theme.id,
        mode,
        scheme,
        darkOnly: theme.scheme === 'dark',
        lightOnly: theme.scheme === 'light',
      },
    }));
  }

  function setMode(next) {
    const theme = currentTheme();
    if (theme?.scheme !== 'both') return;
    if (!modes.includes(next) || next === mode) return;
    mode = next;
    try {
      localStorage.setItem(storageKey, mode);
    } catch {
      // Keep the chosen mode for this page even if persistence is blocked.
    }
    applyTheme();
  }

  function setTheme(next) {
    if (!themeById(next) || next === themeId) return;
    themeId = next;
    try {
      localStorage.setItem(themeIdStorageKey, themeId);
    } catch {
      // Keep the chosen theme for this page even if persistence is blocked.
    }
    applyTheme();
  }

  function toggleTheme() {
    if (currentTheme()?.scheme !== 'both') return;
    setMode(effectiveScheme() === 'dark' ? 'light' : 'dark');
  }

  function loadSavedState() {
    try {
      const saved = localStorage.getItem(storageKey);
      if (modes.includes(saved)) mode = saved;
      const savedTheme = localStorage.getItem(themeIdStorageKey);
      if (themeById(savedTheme)) themeId = savedTheme;
      else if (savedTheme !== null) localStorage.removeItem(themeIdStorageKey);
    } catch {
      // Theme switching still works when browser storage is unavailable.
    }
  }

  function syncStateFromStorage() {
    try {
      const saved = localStorage.getItem(storageKey);
      mode = modes.includes(saved) ? saved : 'system';
      const savedTheme = localStorage.getItem(themeIdStorageKey);
      themeId = themeById(savedTheme) ? savedTheme : defaultThemeId;
    } catch {
      mode = 'system';
      themeId = defaultThemeId;
    }
    applyTheme();
  }

  const rawDefinitions = Array.isArray(window.OlivOSThemeDefinitions)
    ? window.OlivOSThemeDefinitions : [];
  for (const definition of rawDefinitions) registerDefinition(definition, { builtin: true });
  if (!themes.length) {
    registerDefinition({
      id: 'classic',
      order: 10,
      scheme: 'both',
      name: { 'zh-CN': '经典', 'en-US': 'Classic' },
      description: {
        'zh-CN': 'OlivOS 经典，梦开始的地方',
        'en-US': 'Classic OlivOS, where the dream began.',
      },
    }, { builtin: true });
  }
  loadSavedState();

  window.OlivOSThemes = {
    list: () => themes.map(localizedTheme),
    get: (id) => localizedTheme(themeById(id)),
    apply: setTheme,
    current: () => ({
      ...localizedTheme(currentTheme()),
      mode,
      scheme: effectiveScheme(),
    }),
    setMode,
    modes: () => [...modes],
    register: (definition) => registerDefinition(definition, { builtin: false }),
    unregister: unregisterTheme,
  };

  applyTheme();
  window.addEventListener('olivos:page-changed', (event) => {
    const theme = currentTheme();
    if (theme) updateBehavior(theme, event.detail?.page || currentPage());
  });
  document.addEventListener('DOMContentLoaded', flushPendingRules);
  window.addEventListener('load', flushPendingRules);
  systemTheme.addEventListener('change', () => {
    if (mode === 'system' && currentTheme()?.scheme === 'both') applyTheme();
  });
  window.addEventListener('storage', (event) => {
    if (event.key !== storageKey && event.key !== themeIdStorageKey && event.key !== null) return;
    syncStateFromStorage();
  });
  window.addEventListener('olivos:language-changed', applyTheme);

  document.addEventListener('DOMContentLoaded', () => {
    applyTheme();
    document.querySelectorAll('[data-theme-toggle]').forEach((button) => {
      button.addEventListener('click', toggleTheme);
    });
    // theme.js 在 i18n.js 之前执行，等本轮 DOMContentLoaded 的 i18n 初始化完成后再写一次文案。
    queueMicrotask(applyTheme);
  });
})();
