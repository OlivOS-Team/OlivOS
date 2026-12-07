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
  const layoutTags = new Set([
    'div', 'span', 'section', 'header', 'footer', 'h1', 'h2', 'h3',
    'p', 'small', 'strong', 'em', 'b', 'i', 'ul', 'li', 'figure', 'figcaption',
  ]);
  const themes = [];
  const injectedThemes = new Set();
  const pendingRules = [];
  let mode = 'system';
  let themeId = defaultThemeId;
  let tokenSheet = null;
  let mountedNodes = [];
  let mountedTextNodes = [];
  let mountedThemeId = null;
  let pageIntro = null;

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
    return {
      ...raw,
      id,
      order: Number(raw.order),
      scheme,
      builtin,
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
    themes.sort((left, right) => left.order - right.order || left.id.localeCompare(right.id));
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

  function allowedAttribute(name) {
    return name === 'id' || name === 'class' || name === 'role' || name === 'hidden' ||
      name.startsWith('aria-') || name.startsWith('data-');
  }

  function layoutNode(spec, textNodes = []) {
    if (!spec || typeof spec !== 'object') return null;
    const tag = String(spec.tag || '').toLowerCase();
    if (!layoutTags.has(tag)) return null;
    const node = document.createElement(tag);
    if (typeof spec.class === 'string') node.className = spec.class;
    if (typeof spec.id === 'string' && /^[a-z0-9][a-z0-9-]*$/i.test(spec.id)) node.id = spec.id;
    if (spec.role) node.setAttribute('role', String(spec.role));
    if (spec.ariaHidden) node.setAttribute('aria-hidden', 'true');
    if (spec.hidden) node.hidden = true;
    for (const [name, value] of Object.entries(spec.attrs || {})) {
      if (allowedAttribute(name)) node.setAttribute(name, String(value));
    }
    if (spec.data && typeof spec.data === 'object') {
      for (const [name, value] of Object.entries(spec.data)) {
        if (/^[a-z0-9-]+$/i.test(name)) node.dataset[name] = String(value);
      }
    }
    if (spec.bind) {
      const bind = String(spec.bind).split('.').pop();
      if (bind === 'title' || bind === 'description') node.dataset.themeBind = bind;
    }
    if (spec.text !== undefined) {
      node.textContent = localizedValue(spec.text);
      textNodes.push({ node, value: spec.text });
    }
    for (const child of spec.children || []) {
      const built = layoutNode(child, textNodes);
      if (built) node.append(built);
    }
    return node;
  }

  function insertNode(target, node, position) {
    if (position === 'before') {
      target.parentNode?.insertBefore(node, target);
    } else if (position === 'after') {
      target.parentNode?.insertBefore(node, target.nextSibling);
    } else if (position === 'append') {
      target.append(node);
    } else {
      target.prepend(node);
    }
    mountedNodes.push(node);
  }

  function clearLayout() {
    for (const node of mountedNodes) node.remove();
    mountedNodes = [];
    mountedTextNodes = [];
    mountedThemeId = null;
    pageIntro = null;
  }

  function updateLayoutTexts() {
    for (const entry of mountedTextNodes) {
      entry.node.textContent = localizedValue(entry.value);
    }
  }

  function currentPage() {
    const page = document.querySelector('.page:not([hidden])');
    return page?.id || null;
  }

  function updatePageIntro(page = currentPage()) {
    if (!pageIntro) return;
    const data = pageIntro.pages?.[page];
    pageIntro.node.hidden = !data;
    const bindings = pageIntro.node.querySelectorAll('[data-theme-bind]');
    for (const node of bindings) {
      const value = data?.[node.dataset.themeBind];
      node.textContent = value === undefined ? '' : localizedValue(value);
    }
  }

  function mountLayout(theme) {
    if (!document.body || !theme?.layout) return;
    for (const region of theme.layout.regions || []) {
      if (!region || typeof region.target !== 'string') continue;
      const target = document.querySelector(region.target);
      if (!target) continue;
      const node = layoutNode(region, mountedTextNodes);
      if (node) insertNode(target, node, region.position || 'prepend');
    }
    const intro = theme.layout.pageIntro;
    if (!intro || typeof intro !== 'object') {
      mountedThemeId = theme.id;
      return;
    }
    const target = document.querySelector(intro.target || '#page-scroll');
    if (!target) {
      mountedThemeId = theme.id;
      return;
    }
    const node = layoutNode(intro, mountedTextNodes);
    if (!node) {
      mountedThemeId = theme.id;
      return;
    }
    insertNode(target, node, intro.position || 'prepend');
    pageIntro = { node, pages: intro.pages || {} };
    updatePageIntro();
    mountedThemeId = theme.id;
  }

  function syncLayout(theme) {
    if (!document.body || !theme?.layout) {
      clearLayout();
      return;
    }
    if (mountedThemeId === theme.id) {
      updateLayoutTexts();
      updatePageIntro();
      return;
    }
    clearLayout();
    mountLayout(theme);
  }

  function applyTheme() {
    const theme = currentTheme();
    if (!theme) return;
    const scheme = effectiveScheme();
    const dark = scheme === 'dark';
    const forced = theme.scheme !== 'both';
    const label = theme.scheme === 'dark' ? t('深色专用')
      : theme.scheme === 'light' ? t('浅色专用')
        : dark ? t('深色模式') : t('浅色模式');
    const action = theme.scheme === 'dark' ? t('此主题仅提供深色外观')
      : theme.scheme === 'light' ? t('此主题仅提供浅色外观')
        : dark ? t('切换到浅色模式') : t('切换到深色模式');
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
    syncLayout(theme);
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
    updatePageIntro(event.detail?.page || currentPage());
  });  document.addEventListener('DOMContentLoaded', flushPendingRules);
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
