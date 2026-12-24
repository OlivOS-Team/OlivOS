'use strict';

// 战术终端的 HUD、状态条、纸面扩展面板与装饰全部由本模块创建、更新和销毁；
// 宿主只提供页面结构，不感知这些主题自有元素。
(window.OlivOSThemeBehaviors = window.OlivOSThemeBehaviors || {})['tactical-terminal'] = (() => {
  const pageCodes = {
    dashboard: 'DASHBOARD / 07',
    accounts: 'OPERATORS / 02',
    logs: 'EVENT LOG / 03',
    notifications: 'SIGNALS / 04',
    performance: 'TELEMETRY / 05',
    themes: 'VISUAL / 06',
    terminals: 'TERMINAL / 07',
    plugins: 'MODULES / 08',
    settings: 'SETTINGS / 09',
    'plugin-page': 'EXTERNAL / 10',
  };
  const copy = {
    tag: { 'zh-CN': 'STATUS', 'en-US': 'STATUS' },
    alert: {
      'zh-CN': 'ALL SYSTEMS NOMINAL // 部署状态正常，等待下一步指令。',
      'en-US': 'ALL SYSTEMS NOMINAL // DEPLOYMENT NOMINAL. AWAITING NEXT ORDER.',
    },
    eventLog: { 'zh-CN': '事件日志', 'en-US': 'EVENT LOG' },
    themeModules: { 'zh-CN': '主题模块', 'en-US': 'THEME MODULES' },
    command: { 'zh-CN': '命令台', 'en-US': 'COMMAND CONSOLE' },
    emptyLog: { 'zh-CN': 'NO SIGNAL // 等待日志流', 'en-US': 'NO SIGNAL // WAITING FOR LOG STREAM' },
    errorLog: { 'zh-CN': 'LOG LINK LOST // 日志读取失败', 'en-US': 'LOG LINK LOST // UNABLE TO READ LOGS' },
    commandPlaceholder: { 'zh-CN': '输入终端指令', 'en-US': 'Enter a terminal command' },
    openTerminal: { 'zh-CN': '打开终端', 'en-US': 'Open terminal' },
    checkUpdate: { 'zh-CN': '检查更新', 'en-US': 'Check updates' },
    access: { 'zh-CN': '访问级别 // 03 · 操作员', 'en-US': 'ACCESS LEVEL // 03 · OPERATOR' },
  };
  const footerPages = new Set(['dashboard', 'accounts', 'notifications', 'themes', 'plugins', 'settings']);
  const levelNames = {
    '-1': 'TRACE', 0: 'DEBUG', 1: 'NOTE', 2: 'INFO',
    3: 'WARN', 4: 'ERROR', 5: 'FATAL',
  };

  let atmosphere = null;
  let topHud = null;
  let statusHost = null;
  let statusLabel = null;
  let statusClock = null;
  let alertStrip = null;
  let alertTag = null;
  let alertMessage = null;
  let pageTitle = null;
  let eyebrow = null;
  let pageFooter = null;
  let connectionSource = null;
  let dashboardExtra = null;
  let logList = null;
  let logTimer = null;
  let logRequest = 0;
  let logLoading = false;
  let logState = 'empty';
  let logItems = [];
  let eventTitle = null;
  let themesTitle = null;
  let commandTitle = null;
  let commandInput = null;
  let commandSubmit = null;
  let commandUpdate = null;
  let commandNote = null;
  let commandTimer = null;
  let currentContext = null;
  let cardObserver = null;
  let cardFrame = null;
  let currentPage = null;
  let ticker = null;

  function clockText() {
    return new Date().toLocaleTimeString('en-GB', { hour12: false });
  }

  function uplink() {
    const text = connectionSource?.textContent?.trim() || '';
    if (text === '已连接' || text === 'Connected') {
      return ['UPLINK NOMINAL', 'nominal'];
    }
    if (text.includes('断开') || text.includes('失败') ||
        /disconnect|failed|offline/i.test(text)) {
      return ['UPLINK LOST', 'lost'];
    }
    return ['UPLINK SYNC', 'sync'];
  }

  function refreshStatus() {
    if (!statusLabel || !statusHost) return;
    const [label, state] = uplink();
    statusLabel.textContent = label;
    statusHost.dataset.state = state;
    if (statusClock) statusClock.textContent = clockText();
  }

  function placeFooter(page) {
    if (!pageFooter) return;
    const host = page && footerPages.has(page) ? document.getElementById(page) : null;
    pageFooter.hidden = !host;
    if (host) host.append(pageFooter);
  }

  function localeText(key) {
    const value = copy[key];
    return currentContext ? currentContext.localize(value) : value['zh-CN'];
  }

  function extraHead(title, code) {
    const head = document.createElement('div');
    head.className = 'tt-extra-head';
    const name = document.createElement('strong');
    name.textContent = title;
    const tag = document.createElement('span');
    tag.textContent = code;
    head.append(name, tag);
    return head;
  }

  function logTime(value) {
    if (typeof value === 'string') {
      const match = value.match(/(\d{1,2}:\d{2}:\d{2})/);
      if (match) return match[1];
    }
    const number = Number(value);
    if (!Number.isFinite(number) || number <= 0) return '--:--:--';
    const date = new Date(number > 1e12 ? number : number * 1000);
    return date.toLocaleTimeString('en-GB', { hour12: false });
  }

  function renderLogs(items, state = 'items') {
    if (!logList) return;
    logState = state;
    logItems = Array.isArray(items) ? items : [];
    logList.replaceChildren();
    if (state === 'error' || !logItems.length) {
      const empty = document.createElement('div');
      empty.className = 'tt-log-empty';
      empty.textContent = localeText(state === 'error' ? 'errorLog' : 'emptyLog');
      logList.append(empty);
      return;
    }
    for (const item of logItems.slice(-6)) {
      const line = document.createElement('div');
      line.className = 'tt-log-line';
      line.dataset.level = String(item.level ?? '');
      const level = document.createElement('span');
      level.className = 'tt-log-level';
      level.textContent = levelNames[String(item.level)] || 'LOG';
      const time = document.createElement('span');
      time.className = 'tt-log-time';
      time.textContent = logTime(item.time);
      const message = document.createElement('span');
      message.className = 'tt-log-message';
      message.textContent = item.op_text || item.cq_text || item.text || '';
      line.append(level, time, message);
      logList.append(line);
    }
  }

  async function loadLogs() {
    if (currentPage !== 'dashboard' || !logList || logLoading ||
        typeof window.api !== 'function') return;
    const request = ++logRequest;
    logLoading = true;
    try {
      const result = await window.api('/api/logs?level=&tail=6');
      if (request !== logRequest || currentPage !== 'dashboard') return;
      renderLogs(Array.isArray(result?.items) ? result.items : []);
    } catch {
      if (request === logRequest && currentPage === 'dashboard') renderLogs([], 'error');
    } finally {
      if (request === logRequest) logLoading = false;
    }
  }

  function syncLogTimer(page) {
    if (page === 'dashboard' && dashboardExtra) {
      loadLogs();
      if (logTimer === null) logTimer = window.setInterval(loadLogs, 15000);
    } else if (logTimer !== null) {
      window.clearInterval(logTimer);
      logTimer = null;
    }
  }

  function decorateCards() {
    const cards = [...document.querySelectorAll('#status-cards .card')];
    if (cards.length < 4) return;
    const values = cards.map((card) => {
      const text = card.querySelector('strong')?.textContent || '';
      return Number(text.replace(/[^\d.-]/g, '')) || 0;
    });
    const total = values[1];
    const enabled = values[2];
    const online = values[3];
    const rows = [
      null,
      {
        label: 'OPERATORS',
        value: `${enabled}/${total}`,
        ratio: total > 0 ? enabled / total * 100 : 0,
      },
      {
        label: 'ONLINE',
        value: `${online}/${enabled}`,
        ratio: enabled > 0 ? online / enabled * 100 : 0,
      },
      {
        label: 'UPLINK',
        value: `${total > 0 ? Math.round(online / total * 100) : 0}%`,
        ratio: total > 0 ? online / total * 100 : 0,
      },
    ];
    for (let index = 1; index < cards.length; index += 1) {
      const card = cards[index];
      let meter = card.querySelector('.tt-card-meter');
      if (!meter) {
        meter = document.createElement('div');
        meter.className = 'tt-card-meter';
        const label = document.createElement('span');
        label.className = 'tt-card-meter-label';
        const name = document.createElement('span');
        const ratio = document.createElement('span');
        label.append(name, ratio);
        const rail = document.createElement('span');
        rail.className = 'tt-card-meter-rail';
        const fill = document.createElement('span');
        fill.className = 'tt-card-meter-fill';
        rail.append(fill);
        meter.append(label, rail);
        card.append(meter);
      }
      const row = rows[index];
      meter.querySelector('.tt-card-meter-label span:first-child').textContent = row.label;
      meter.querySelector('.tt-card-meter-label span:last-child').textContent = row.value;
      meter.querySelector('.tt-card-meter-fill').style.width = `${Math.max(0, Math.min(100, row.ratio))}%`;
    }
  }

  function observeCards() {
    const host = document.getElementById('status-cards');
    if (!host || cardObserver) return;
    cardObserver = new MutationObserver(() => {
      if (cardFrame !== null) cancelAnimationFrame(cardFrame);
      cardFrame = requestAnimationFrame(() => {
        cardFrame = null;
        decorateCards();
      });
    });
    cardObserver.observe(host, { childList: true });
    decorateCards();
  }

  function buildThemesPanel() {
    const panel = document.createElement('section');
    panel.className = 'tt-theme-panel';
    panel.append(extraHead('', '// 03 INSTALLED'));
    themesTitle = panel.querySelector('.tt-extra-head strong');
    const list = document.createElement('div');
    list.className = 'tt-theme-list';
    const themes = window.OlivOSThemes?.list?.() || [];
    const current = window.OlivOSThemes?.current?.();
    const ordered = [
      ...(current ? [current] : []),
      ...themes.filter((theme) => theme.id !== current?.id),
    ].slice(0, 3);
    for (const theme of ordered) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'tt-theme-chip';
      button.setAttribute('aria-pressed', String(theme.id === current?.id));
      button.title = theme.name;
      const preview = document.createElement('div');
      preview.className = 'tt-theme-preview';
      preview.setAttribute('aria-hidden', 'true');
      const name = document.createElement('b');
      name.textContent = theme.name;
      const description = document.createElement('span');
      description.textContent = theme.description;
      button.append(preview, name, description);
      button.addEventListener('click', () => {
        window.OlivOSThemes?.apply?.(theme.id);
      });
      list.append(button);
    }
    panel.append(list);
    return panel;
  }

  function buildCommandPanel() {
    const panel = document.createElement('section');
    panel.className = 'tt-command-panel';
    panel.append(extraHead('', '// COMMAND CONSOLE'));
    commandTitle = panel.querySelector('.tt-extra-head strong');
    const form = document.createElement('form');
    form.className = 'tt-command-form';
    const field = document.createElement('div');
    field.className = 'tt-command-field';
    commandInput = document.createElement('input');
    commandInput.type = 'text';
    commandInput.autocomplete = 'off';
    field.append(commandInput);
    const actions = document.createElement('div');
    actions.className = 'tt-command-actions';
    commandSubmit = document.createElement('button');
    commandSubmit.type = 'submit';
    commandSubmit.className = 'primary';
    commandUpdate = document.createElement('button');
    commandUpdate.type = 'button';
    commandUpdate.addEventListener('click', () => document.getElementById('check-update')?.click());
    commandNote = document.createElement('span');
    commandNote.className = 'tt-command-note';
    actions.append(commandSubmit, commandUpdate);
    form.append(field, actions, commandNote);
    form.addEventListener('submit', (event) => {
      event.preventDefault();
      const value = commandInput.value.trim();
      if (commandTimer !== null) window.clearTimeout(commandTimer);
      document.querySelector('[data-page="terminals"]')?.click();
      commandTimer = window.setTimeout(() => {
        commandTimer = null;
        if (!dashboardExtra) return;
        const terminal = document.getElementById('terminal-input');
        if (!terminal) return;
        if (value && !terminal.value.trim()) {
          terminal.value = value;
          terminal.dispatchEvent(new Event('input', { bubbles: true }));
          terminal.focus();
        } else if (!value && document.activeElement !== terminal) {
          terminal.focus();
        }
      }, 160);
    });
    panel.append(form);
    return panel;
  }

  function buildDashboardExtra() {
    const dashboard = document.getElementById('dashboard');
    if (!dashboard || dashboardExtra) return;
    dashboardExtra = document.createElement('div');
    dashboardExtra.className = 'tt-dashboard-extra';

    const logPanel = document.createElement('section');
    logPanel.className = 'tt-log-panel';
    logPanel.append(extraHead('', '// LIVE'));
    eventTitle = logPanel.querySelector('.tt-extra-head strong');
    logList = document.createElement('div');
    logList.className = 'tt-log-list';
    logPanel.append(logList);

    const lower = document.createElement('div');
    lower.className = 'tt-dashboard-lower';
    lower.append(buildThemesPanel(), buildCommandPanel());
    dashboardExtra.append(logPanel, lower);
    dashboard.append(dashboardExtra);
    renderLogs([], 'empty');
  }

  function localizeDashboard(context) {
    if (eventTitle) eventTitle.textContent = context.localize(copy.eventLog);
    if (themesTitle) themesTitle.textContent = context.localize(copy.themeModules);
    if (commandTitle) commandTitle.textContent = context.localize(copy.command);
    if (commandInput) {
      const label = context.localize(copy.commandPlaceholder);
      commandInput.placeholder = label;
      commandInput.setAttribute('aria-label', label);
    }
    if (commandSubmit) commandSubmit.textContent = context.localize(copy.openTerminal);
    if (commandUpdate) commandUpdate.textContent = context.localize(copy.checkUpdate);
    if (commandNote) commandNote.textContent = context.localize(copy.access);
    if (logState !== 'items') renderLogs([], logState);
  }

  function render(context) {
    currentPage = context.page;
    currentContext = context;
    if (pageTitle) {
      const code = `OPS / ${pageCodes[context.page] || 'TACTICAL / 00'}`;
      pageTitle.dataset.ttEyebrow = code;
      if (eyebrow) eyebrow.textContent = code;
    }
    refreshStatus();
    if (alertStrip) {
      alertTag.textContent = context.localize(copy.tag);
      alertMessage.textContent = context.localize(copy.alert);
    }
    localizeDashboard(context);
    syncLogTimer(context.page);
    placeFooter(context.page);
  }

  return {
    mount(context) {
      pageTitle = document.getElementById('page-title');
      connectionSource = document.getElementById('connection');
      const heading = pageTitle?.closest('.page-heading');
      if (heading) {
        eyebrow = document.createElement('span');
        eyebrow.className = 'tt-eyebrow';
        eyebrow.setAttribute('aria-hidden', 'true');
        heading.append(eyebrow);
      }

      atmosphere = document.createElement('div');
      atmosphere.className = 'tt-atmosphere';
      atmosphere.setAttribute('aria-hidden', 'true');
      for (const layer of ['tt-atmo-bands', 'tt-atmo-grid']) {
        const span = document.createElement('span');
        span.className = layer;
        atmosphere.append(span);
      }
      context.body.prepend(atmosphere);

      const header = document.querySelector('#shell > main > header');
      if (header) {
        topHud = document.createElement('div');
        topHud.className = 'tt-top-hud';
        const badge = document.createElement('span');
        badge.className = 'tt-level-badge';
        badge.setAttribute('aria-hidden', 'true');
        const badgeValue = document.createElement('b');
        badgeValue.textContent = '07';
        const badgeLabel = document.createElement('span');
        badgeLabel.textContent = 'OPS';
        badge.append(badgeValue, badgeLabel);
        statusHost = document.createElement('span');
        statusHost.className = 'tt-top-status';
        const dot = document.createElement('i');
        dot.className = 'tt-status-dot';
        dot.setAttribute('aria-hidden', 'true');
        statusLabel = document.createElement('span');
        statusClock = document.createElement('span');
        statusHost.append(dot, statusLabel, ' · ', statusClock);
        topHud.append(badge, statusHost);
        header.insertBefore(topHud, connectionSource);
      }

      pageFooter = document.createElement('div');
      pageFooter.className = 'tt-page-footer';
      const footerLeft = document.createElement('span');
      footerLeft.textContent = 'OLIVOS TACTICAL TERMINAL // WEBUI';
      const footerRight = document.createElement('span');
      const now = new Date();
      const date = [
        now.getFullYear(),
        String(now.getMonth() + 1).padStart(2, '0'),
        String(now.getDate()).padStart(2, '0'),
      ].join('-');
      footerRight.textContent = `GRID 07 · ${date}`;
      pageFooter.append(footerLeft, footerRight);

      if (context.pageRoot) {
        alertStrip = document.createElement('div');
        alertStrip.className = 'tt-alert-strip';
        alertTag = document.createElement('span');
        alertTag.className = 'tt-alert-tag';
        alertMessage = document.createElement('span');
        alertMessage.className = 'tt-alert-message';
        alertStrip.append(alertTag, alertMessage);
        context.pageRoot.prepend(alertStrip);
      }

      buildDashboardExtra();
      observeCards();
      ticker = window.setInterval(refreshStatus, 1000);
      render(context);
    },
    update(context) {
      render(context);
    },
    unmount() {
      if (ticker !== null) {
        window.clearInterval(ticker);
        ticker = null;
      }
      if (logTimer !== null) {
        window.clearInterval(logTimer);
        logTimer = null;
      }
      if (commandTimer !== null) {
        window.clearTimeout(commandTimer);
        commandTimer = null;
      }
      logRequest += 1;
      logLoading = false;
      if (cardFrame !== null) {
        cancelAnimationFrame(cardFrame);
        cardFrame = null;
      }
      cardObserver?.disconnect();
      cardObserver = null;
      atmosphere?.remove();
      topHud?.remove();
      alertStrip?.remove();
      eyebrow?.remove();
      pageFooter?.remove();
      dashboardExtra?.remove();
      document.querySelectorAll('.tt-card-meter').forEach((node) => node.remove());
      if (pageTitle) delete pageTitle.dataset.ttEyebrow;
      atmosphere = null;
      topHud = null;
      statusHost = null;
      statusLabel = null;
      statusClock = null;
      alertStrip = null;
      alertTag = null;
      alertMessage = null;
      pageTitle = null;
      eyebrow = null;
      pageFooter = null;
      dashboardExtra = null;
      logList = null;
      eventTitle = null;
      themesTitle = null;
      commandTitle = null;
      commandInput = null;
      commandSubmit = null;
      commandUpdate = null;
      commandNote = null;
      currentContext = null;
      connectionSource = null;
      currentPage = null;
      logState = 'empty';
      logItems = [];
    },
  };
})();
