'use strict';

// 主题契约：根元素使用 data-theme（light/dark）与 data-theme-id（主题标识）；
// 主题样式只覆盖 themes.css 中列出的设计令牌。主题页通过 OlivOSThemes 注册表读取主题，
// 未来插件主题可复用同一 list/get/apply 形状接入，不需要修改页面代码。
(() => {
  const storageKey = 'olivos.webui.theme';
  const themeIdStorageKey = 'olivos.webui.theme.id';
  const defaultThemeId = 'classic';
  const systemTheme = window.matchMedia('(prefers-color-scheme: dark)');
  const modes = ['system', 'light', 'dark'];
  const themes = [
    { id: 'classic', name: '经典', description: 'OlivOS 经典，梦开始的地方' },
    { id: 'olivos-avant-garde', name: '青果先锋', description: '加入光荣的进化', lightOnly: true },
    { id: 'fluent', name: 'Fluent', description: 'Fluent 原生，细腻，醒目' },
    { id: 'olivos-tech', name: '青果科技', description: '只需将技术方法应用' },
    { id: 'olivos-neo-brutalism', name: '青果新粗野派', description: '打破惯性，领先半步', lightOnly: true },
    { id: 'dashboard', name: '仪表', description: '深夜，仪表盘与监控室老大爷', darkOnly: true },
    { id: 'console', name: '终端', description: '直来直去，属于极客的终端', darkOnly: true },
    { id: 'dense-ai', name: '浓郁智能', description: '我去，一眼AI！', darkOnly: true },
    { id: 'dense-ai-plus', name: '真·浓郁智能', description: '听说浓郁智能 AI 味不足？' },
  ];
  let mode = 'system';
  let themeId = defaultThemeId;

  try {
    const saved = localStorage.getItem(storageKey);
    if (modes.includes(saved)) mode = saved;
    const savedTheme = localStorage.getItem(themeIdStorageKey);
    if (themes.some((theme) => theme.id === savedTheme)) themeId = savedTheme;
  } catch {
    // Theme switching still works when browser storage is unavailable.
  }

  function t(source) {
    return window.OlivOSI18N?.t(source) || source;
  }

  function themeById(id) {
    return themes.find((theme) => theme.id === id) || null;
  }

  function currentTheme() {
    return themeById(themeId) || themes[0];
  }

  function localizedTheme(theme) {
    return {
      ...theme,
      name: t(theme.name),
      description: t(theme.description),
      darkOnly: Boolean(theme.darkOnly),
      lightOnly: Boolean(theme.lightOnly),
    };
  }

  function effectiveScheme() {
    const theme = currentTheme();
    if (theme.darkOnly) return 'dark';
    if (theme.lightOnly) return 'light';
    return mode === 'system' ? (systemTheme.matches ? 'dark' : 'light') : mode;
  }

  function applyTheme() {
    const theme = currentTheme();
    const scheme = effectiveScheme();
    const dark = scheme === 'dark';
    const forced = Boolean(theme.darkOnly || theme.lightOnly);
    const label = theme.darkOnly ? t('深色专用')
      : theme.lightOnly ? t('浅色专用')
        : dark ? t('深色模式') : t('浅色模式');
    const action = theme.darkOnly ? t('此主题仅提供深色外观')
      : theme.lightOnly ? t('此主题仅提供浅色外观')
        : dark ? t('切换到浅色模式') : t('切换到深色模式');
    document.documentElement.dataset.theme = scheme;
    document.documentElement.dataset.themeId = themeId;
    document.querySelectorAll('[data-theme-toggle]').forEach((button) => {
      button.disabled = forced;
      button.setAttribute('aria-disabled', String(forced));
      button.setAttribute('aria-pressed', String(dark));
      button.setAttribute('aria-label', action);
      button.title = action;
      const text = button.querySelector('[data-theme-label]');
      if (text) text.textContent = label;
    });
    window.dispatchEvent(new CustomEvent('olivos:theme-applied', {
      detail: {
        themeId,
        mode,
        scheme,
        darkOnly: Boolean(theme.darkOnly),
        lightOnly: Boolean(theme.lightOnly),
      },
    }));
  }

  function setMode(next) {
    if (currentTheme().darkOnly || currentTheme().lightOnly) return;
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
    if (currentTheme().darkOnly || currentTheme().lightOnly) return;
    setMode(effectiveScheme() === 'dark' ? 'light' : 'dark');
  }

  window.OlivOSThemes = {
    list: () => themes.map(localizedTheme),
    get: (id) => {
      const theme = themeById(id);
      return theme ? localizedTheme(theme) : null;
    },
    apply: setTheme,
    current: () => ({
      ...localizedTheme(currentTheme()),
      mode,
      scheme: effectiveScheme(),
    }),
    setMode,
    modes: () => [...modes],
  };

  applyTheme();
  systemTheme.addEventListener('change', () => {
    if (mode === 'system' && !currentTheme().darkOnly && !currentTheme().lightOnly) applyTheme();
  });
  window.addEventListener('storage', (event) => {
    if (event.key !== storageKey && event.key !== themeIdStorageKey && event.key !== null) return;
    try {
      const saved = localStorage.getItem(storageKey);
      mode = modes.includes(saved) ? saved : 'system';
      const savedTheme = localStorage.getItem(themeIdStorageKey);
      themeId = themes.some((theme) => theme.id === savedTheme) ? savedTheme : defaultThemeId;
    } catch {
      mode = 'system';
      themeId = defaultThemeId;
    }
    applyTheme();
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
