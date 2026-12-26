'use strict';

// PRTS 终端的 HUD、状态条与系统标记全部由本模块创建、更新和销毁；
// 宿主只提供页面结构，不感知这些主题自有元素。
(window.OlivOSThemeBehaviors = window.OlivOSThemeBehaviors || {})['prts'] = (() => {
  const pageCodes = {
    dashboard: '01',
    accounts: '02',
    logs: '03',
    notifications: '04',
    performance: '05',
    themes: '06',
    terminals: '07',
    plugins: '08',
    settings: '09',
    'plugin-page': '10',
  };
  const pageNames = {
    dashboard: 'DASHBOARD',
    accounts: 'OPERATORS',
    logs: 'EVENT LOG',
    notifications: 'SIGNALS',
    performance: 'TELEMETRY',
    themes: 'VISUAL',
    terminals: 'TERMINAL',
    plugins: 'MODULES',
    settings: 'SETTINGS',
    'plugin-page': 'EXTERNAL',
  };
  const copy = {
    tag: 'PRTS',
    // PRTS 系统装饰文案保持英文大写，不随界面语言变化。
    alert: 'SYSTEM ONLINE · DOCTOR AUTHORIZATION VERIFIED · AWAITING COMMAND',
    footer: 'RHODES ISLAND // PRTS SYSTEM',
  };
  // 插件页由 #plugin-page 横向承载 iframe，不能追加页脚，否则会挤压 iframe。
  const footerPages = new Set([
    'dashboard', 'accounts', 'logs', 'notifications', 'performance',
    'themes', 'terminals', 'plugins', 'settings',
  ]);

  let atmosphere = null;
  let topHud = null;
  let statusHost = null;
  let uplinkLabel = null;
  let clockLabel = null;
  let alertStrip = null;
  let alertTag = null;
  let alertMessage = null;
  let pageTitle = null;
  let eyebrow = null;
  let pageFooter = null;
  let connectionSource = null;
  let currentPage = null;
  let ticker = null;

  function clockText() {
    return new Date().toLocaleTimeString('en-GB', { hour12: false });
  }

  function dateText() {
    const now = new Date();
    return [
      now.getFullYear(),
      String(now.getMonth() + 1).padStart(2, '0'),
      String(now.getDate()).padStart(2, '0'),
    ].join('-');
  }

  function uplink() {
    const text = connectionSource?.textContent?.trim() || '';
    if (text === '已连接' || text === 'Connected') {
      return ['online', 'nominal'];
    }
    if (text.includes('断开') || text.includes('失败') ||
        /disconnect|failed|offline/i.test(text)) {
      return ['offline', 'lost'];
    }
    return ['sync', 'sync'];
  }

  function refreshStatus(context) {
    if (!statusHost) return;
    const [key, state] = uplink();
    statusHost.dataset.state = state;
    if (uplinkLabel) {
      uplinkLabel.textContent = key === 'online'
        ? 'ONLINE' : key === 'offline' ? 'LINK LOST' : 'SYNCING';
    }
    if (clockLabel) clockLabel.textContent = clockText();
  }

  function placeAlert(page) {
    if (!alertStrip) return;
    alertStrip.hidden = page !== 'dashboard';
  }

  function placeFooter(page) {
    if (!pageFooter) return;
    const visible = page && footerPages.has(page);
    pageFooter.hidden = !visible;
    if (!visible) return;
    const host = document.getElementById(page);
    if (host) host.append(pageFooter);
  }

  function render(context) {
    currentPage = context.page;
    const code = pageCodes[context.page] || '00';
    const name = pageNames[context.page] || 'SYSTEM';
    if (eyebrow) eyebrow.textContent = `PRTS / ${code} // ${name}`;
    if (alertStrip) {
      alertTag.textContent = copy.tag;
      alertMessage.textContent = copy.alert;
    }
    if (pageFooter) {
      const left = pageFooter.querySelector('.prts-footer-left');
      if (left) left.textContent = copy.footer;
      const right = pageFooter.querySelector('.prts-footer-right');
      if (right) right.textContent = `SECTOR ${code} · ${dateText()}`;
    }
    placeAlert(context.page);
    placeFooter(context.page);
    refreshStatus(context);
  }

  return {
    mount(context) {
      pageTitle = document.getElementById('page-title');
      connectionSource = document.getElementById('connection');
      const heading = pageTitle?.closest('.page-heading');
      if (heading) {
        eyebrow = document.createElement('span');
        eyebrow.className = 'prts-eyebrow';
        eyebrow.setAttribute('aria-hidden', 'true');
        heading.append(eyebrow);
      }

      atmosphere = document.createElement('div');
      atmosphere.className = 'prts-atmosphere';
      atmosphere.setAttribute('aria-hidden', 'true');
      context.body.prepend(atmosphere);

      const header = document.querySelector('#shell > main > header');
      if (header) {
        topHud = document.createElement('div');
        topHud.className = 'prts-top-hud';
        statusHost = document.createElement('span');
        statusHost.className = 'prts-top-hud-status';
        const dot = document.createElement('i');
        dot.className = 'prts-status-dot';
        dot.setAttribute('aria-hidden', 'true');
        uplinkLabel = document.createElement('span');
        statusHost.append(dot, uplinkLabel);
        const brand = document.createElement('b');
        brand.textContent = 'PRTS';
        clockLabel = document.createElement('span');
        clockLabel.className = 'prts-clock';
        topHud.append(brand, '//', statusHost, '·', clockLabel);
        header.insertBefore(topHud, connectionSource || header.firstChild);
      }

      if (context.pageRoot) {
        alertStrip = document.createElement('div');
        alertStrip.className = 'prts-alert-strip';
        alertTag = document.createElement('span');
        alertTag.className = 'prts-alert-tag';
        alertMessage = document.createElement('span');
        alertMessage.className = 'prts-alert-message';
        alertStrip.append(alertTag, alertMessage);
        context.pageRoot.prepend(alertStrip);
      }

      pageFooter = document.createElement('div');
      pageFooter.className = 'prts-page-footer';
      const footerLeft = document.createElement('span');
      footerLeft.className = 'prts-footer-left';
      const footerRight = document.createElement('span');
      footerRight.className = 'prts-footer-right';
      pageFooter.append(footerLeft, footerRight);

      ticker = window.setInterval(() => refreshStatus(context), 1000);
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
      atmosphere?.remove();
      topHud?.remove();
      eyebrow?.remove();
      alertStrip?.remove();
      pageFooter?.remove();
      atmosphere = null;
      topHud = null;
      statusHost = null;
      uplinkLabel = null;
      clockLabel = null;
      alertStrip = null;
      alertTag = null;
      alertMessage = null;
      pageTitle = null;
      eyebrow = null;
      pageFooter = null;
      connectionSource = null;
      currentPage = null;
    },
  };
})();
