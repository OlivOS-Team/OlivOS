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
  let denseAiPlusDecorations = null;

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

  function syncDenseAiPlusDecorations() {
    if (themeId !== 'dense-ai-plus') {
      if (denseAiPlusDecorations) {
        denseAiPlusDecorations.observer.disconnect();
        denseAiPlusDecorations.intro.remove();
        denseAiPlusDecorations.atmosphere.remove();
        denseAiPlusDecorations = null;
      }
      return;
    }
    const pageHost = document.getElementById('page-scroll');
    if (!pageHost) return;
    if (!denseAiPlusDecorations) {
      const pageIntros = {
        dashboard: ['每一次连接，都有无限可能。', '运行状态、消息与性能，在此汇聚。'],
        performance: ['洞察每一刻，掌握每一程。', '从实时指标到历史趋势，看见系统的每一次脉动。'],
        accounts: ['连接你的世界。', '在一个工作空间，管理每一个平台与账号。'],
        logs: ['每一个事件，都有迹可循。', '筛选、检索与追踪，让运行细节清晰可见。'],
        terminals: ['从一行指令，到无限可能。', '查看实时输出，与正在运行的服务保持对话。'],
        plugins: ['让灵感，成为能力。', '发现、配置与管理插件，拓展你的 OlivOS。'],
        notifications: ['重要的事，不错过。', '更新、提醒与操作反馈，尽在此处。'],
        themes: ['为工作空间，注入灵感。', '从晨光到夜色，找到属于你的界面。'],
      };
      const atmosphere = document.createElement('div');
      atmosphere.className = 'theme-atmosphere';
      atmosphere.setAttribute('aria-hidden', 'true');
      const watermark = document.createElement('span');
      watermark.textContent = 'OLIVOS';
      atmosphere.append(watermark);
      const intro = document.createElement('div');
      intro.className = 'theme-intro';
      const eyebrow = document.createElement('span');
      eyebrow.className = 'theme-intro-eyebrow';
      const divider = document.createElement('span');
      divider.setAttribute('aria-hidden', 'true');
      divider.textContent = '·';
      const workspace = document.createElement('span');
      workspace.dataset.i18n = '工作空间';
      eyebrow.append('OlivOS ', divider, ' ', workspace);
      const title = document.createElement('h2');
      title.id = 'theme-intro-title';
      const description = document.createElement('p');
      description.id = 'theme-intro-description';
      intro.append(eyebrow, title, description);
      const render = () => {
        const page = pageHost.querySelector(':scope > .page:not([hidden])');
        const copy = pageIntros[page?.id];
        intro.hidden = !copy;
        workspace.textContent = t('工作空间');
        title.textContent = copy ? t(copy[0]) : '';
        description.textContent = copy ? t(copy[1]) : '';
      };
      const observer = new MutationObserver(render);
      // 只观察页面显隐，不让日志流或统计刷新触发主题布局更新。
      pageHost.querySelectorAll(':scope > .page').forEach((page) => {
        observer.observe(page, { attributes: true, attributeFilter: ['hidden'] });
      });
      document.body.prepend(atmosphere);
      pageHost.prepend(intro);
      denseAiPlusDecorations = { intro, atmosphere, observer, render };
    }
    denseAiPlusDecorations.render();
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
    syncDenseAiPlusDecorations();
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
