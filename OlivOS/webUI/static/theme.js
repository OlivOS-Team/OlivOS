'use strict';

(() => {
  const storageKey = 'olivos.webui.theme';
  const systemTheme = window.matchMedia('(prefers-color-scheme: dark)');
  const modes = ['system', 'light', 'dark'];
  let mode = 'system';

  try {
    const saved = localStorage.getItem(storageKey);
    if (modes.includes(saved)) mode = saved;
  } catch {
    // Theme switching still works when browser storage is unavailable.
  }

  function t(source) {
    return window.OlivOSI18N?.t(source) || source;
  }

  function effectiveTheme() {
    return mode === 'system' ? (systemTheme.matches ? 'dark' : 'light') : mode;
  }

  function applyTheme() {
    const theme = effectiveTheme();
    const dark = theme === 'dark';
    const label = dark ? t('深色模式') : t('浅色模式');
    const action = dark ? t('切换到浅色模式') : t('切换到深色模式');
    document.documentElement.dataset.theme = theme;
    document.querySelectorAll('[data-theme-toggle]').forEach((button) => {
      button.setAttribute('aria-pressed', String(dark));
      button.setAttribute('aria-label', action);
      button.title = action;
      const text = button.querySelector('[data-theme-label]');
      if (text) text.textContent = label;
    });
  }

  function toggleTheme() {
    mode = effectiveTheme() === 'dark' ? 'light' : 'dark';
    applyTheme();
    try {
      localStorage.setItem(storageKey, mode);
    } catch {
      // Keep the chosen theme for this page even if persistence is blocked.
    }
  }

  applyTheme();
  systemTheme.addEventListener('change', () => {
    if (mode === 'system') applyTheme();
  });
  window.addEventListener('storage', (event) => {
    if (event.key !== storageKey && event.key !== null) return;
    mode = modes.includes(event.newValue) ? event.newValue : 'system';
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
